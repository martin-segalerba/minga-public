"""Deliverable formats (issue #8).

Agents write Markdown, or CSV/JSON when the NGO asked for data. Minga turns
the approved content into the format the NGO asked for when it publishes, and
the volunteer can download any draft in the format they prefer to review it.
Standard library only: the .docx writer emits a minimal, valid WordprocessingML
package (headings, paragraphs, lists, bold/italic, code, tables as text).
"""
from __future__ import annotations

import csv
import html
import io
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape

from .errors import Invalid

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# name: (extension, mime). google_doc is a .docx that Google Drive converts.
FORMATS = {
    "markdown": (".md", "text/markdown; charset=utf-8"),
    "text": (".txt", "text/plain; charset=utf-8"),
    "html": (".html", "text/html; charset=utf-8"),
    "docx": (".docx", DOCX_MIME),
    "google_doc": (".docx", DOCX_MIME),
    "csv": (".csv", "text/csv; charset=utf-8"),
    "json": (".json", "application/json"),
}
DATA_FORMATS = {"csv", "json"}
REVIEW_FORMATS = ("markdown", "html", "docx", "text")

AGENT_HINT = {
    "csv": "CSV only: a header row, then one row per record, comma-separated, no commentary.",
    "json": "Valid JSON only, no commentary or code fences.",
}


def agent_hint(fmt: str) -> str:
    if fmt in AGENT_HINT:
        return AGENT_HINT[fmt]
    return f"Markdown (headings, lists, tables). Minga converts it to {fmt} for the NGO."


def check_format(fmt: str) -> str:
    if fmt not in FORMATS:
        raise Invalid(f"unknown format '{fmt}' (use one of: {', '.join(FORMATS)})")
    return fmt


@dataclass
class Rendered:
    data: bytes
    ext: str
    mime: str


def render(content: str, fmt: str, *, title: str = "", disclosure: str = "") -> Rendered:
    """Convert `content` to `fmt`. Raises Invalid when content cannot be that
    format (for example, prose asked to become CSV)."""
    check_format(fmt)
    ext, mime = FORMATS[fmt]
    if fmt == "json":
        try:
            data = json.loads(_strip_fence(content))
        except ValueError as e:
            raise Invalid(f"the deliverable is not valid JSON: {e}") from e
        return Rendered(json.dumps(data, indent=2, ensure_ascii=False).encode() + b"\n", ext, mime)
    if fmt == "csv":
        return Rendered(_to_csv(content).encode("utf-8"), ext, mime)
    body = content.rstrip() + ("\n\n---\n" + disclosure + "\n" if disclosure else "\n")
    if fmt == "markdown":
        return Rendered(body.encode("utf-8"), ext, mime)
    if fmt == "text":
        return Rendered(_plain(body).encode("utf-8"), ext, mime)
    blocks = parse_markdown(body)
    if fmt == "html":
        return Rendered(to_html(blocks, title).encode("utf-8"), ext, mime)
    return Rendered(to_docx(blocks, title), ext, mime)


# ----------------------------------------------------------------- markdown
def _strip_fence(text: str) -> str:
    m = re.fullmatch(r"\s*```[a-zA-Z]*\n(.*?)\n```\s*", text, re.S)
    return m.group(1) if m else text


def parse_markdown(text: str) -> list[tuple]:
    """Blocks: ("h", level, text) ("p", text) ("ul", [items]) ("ol", [items])
    ("code", text) ("table", [[cells]]) ("hr",)."""
    blocks: list[tuple] = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    para: list[str] = []

    def flush():
        if para:
            blocks.append(("p", " ".join(s.strip() for s in para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            blocks.append(("code", "\n".join(lines[i + 1:j])))
            i = j + 1
            continue
        m = re.match(r"(#{1,6})\s+(.*)", s)
        if m:
            flush()
            blocks.append(("h", len(m.group(1)), m.group(2).strip()))
        elif re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            flush()
            blocks.append(("hr",))
        elif re.match(r"[-*+]\s+", s) or re.match(r"\d+[.)]\s+", s):
            flush()
            kind = "ul" if re.match(r"[-*+]\s+", s) else "ol"
            items = []
            while i < len(lines) and re.match(r"\s*([-*+]|\d+[.)])\s+", lines[i]):
                items.append(re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", lines[i]).strip())
                i += 1
            blocks.append((kind, items))
            continue
        elif s.startswith("|") and s.endswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            blocks.append(("table", rows))
            continue
        elif not s:
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return blocks


_INLINE = re.compile(r"(\*\*(?P<b>.+?)\*\*|`(?P<c>[^`]+)`|\[(?P<lt>[^\]]+)\]\((?P<lu>[^)\s]+)\)"
                     r"|(?<![\w*])\*(?P<i>[^*\n]+)\*(?!\w)|(?<!\w)_(?P<i2>[^_\n]+)_(?!\w))")


def _spans(text: str) -> list[tuple[str, str, str]]:
    """Inline runs: (style, text, url) with style in '', b, i, c, a."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append(("", text[pos:m.start()], ""))
        if m.group("b"):
            out.append(("b", m.group("b"), ""))
        elif m.group("c"):
            out.append(("c", m.group("c"), ""))
        elif m.group("lt"):
            out.append(("a", m.group("lt"), m.group("lu")))
        else:
            out.append(("i", m.group("i") or m.group("i2"), ""))
        pos = m.end()
    if pos < len(text):
        out.append(("", text[pos:], ""))
    return out


def _safe_url(url: str) -> bool:
    return bool(re.match(r"(https?://|mailto:)", url, re.I))


def _plain(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = "".join(t if st != "a" else f"{t} ({u})" for st, t, u in _spans(line))
        lines.append(line)
    return "\n".join(lines)


# --------------------------------------------------------------------- html
def _inline_html(text: str, local_links: bool = False) -> str:
    parts = []
    for st, t, u in _spans(text):
        e = html.escape(t)
        if st == "b":
            parts.append(f"<strong>{e}</strong>")
        elif st == "i":
            parts.append(f"<em>{e}</em>")
        elif st == "c":
            parts.append(f"<code>{e}</code>")
        elif st == "a":
            local = local_links and re.fullmatch(r"/[a-z0-9/#-]*", u) is not None
            parts.append(f'<a href="{html.escape(u)}" rel="noopener noreferrer">{e}</a>' if _safe_url(u) or local
                         else f"{e} ({html.escape(u)})")
        else:
            parts.append(e)
    return "".join(parts)


def to_html(blocks: list[tuple], title: str = "") -> str:
    return ("<!doctype html>\n<html lang=\"es\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title>"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            "<style>body{font-family:sans-serif;max-width:46rem;margin:2rem auto;line-height:1.5}"
            "table{border-collapse:collapse}td,th{border:1px solid #999;padding:.3rem}</style></head>\n<body>\n"
            + blocks_html(blocks) + "\n</body></html>\n")


def blocks_html(blocks: list[tuple], local_links: bool = False) -> str:
    """The body of to_html, for pages that bring their own layout.
    `local_links` also links site paths like /privacidad (Minga's own
    pages only, never text written by agents)."""
    out = []

    def _inline(t):
        return _inline_html(t, local_links)

    for b in blocks:
        if b[0] == "h":
            out.append(f"<h{b[1]}>{_inline(b[2])}</h{b[1]}>")
        elif b[0] == "p":
            out.append(f"<p>{_inline(b[1])}</p>")
        elif b[0] in ("ul", "ol"):
            out.append(f"<{b[0]}>" + "".join(f"<li>{_inline(x)}</li>" for x in b[1]) + f"</{b[0]}>")
        elif b[0] == "code":
            out.append(f"<pre><code>{html.escape(b[1])}</code></pre>")
        elif b[0] == "table":
            rows = b[1]
            head = "".join(f"<th>{_inline(c)}</th>" for c in rows[0]) if rows else ""
            body = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
        elif b[0] == "hr":
            out.append("<hr>")
    return "\n".join(out)


# --------------------------------------------------------------------- docx
_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _run(text: str, *, b=False, i=False, mono=False) -> str:
    props = ("<w:b/>" if b else "") + ("<w:i/>" if i else "") + (
        '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/>' if mono else "")
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return f'<w:r>{rpr}<w:t xml:space="preserve">{xml_escape(clean)}</w:t></w:r>'


def _runs(text: str) -> str:
    out = []
    for st, t, u in _spans(text):
        if st == "a":
            out.append(_run(f"{t} ({u})"))
        else:
            out.append(_run(t, b=st == "b", i=st == "i", mono=st == "c"))
    return "".join(out)


def _para(runs: str, style: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}{runs}</w:p>"


def to_docx(blocks: list[tuple], title: str = "") -> bytes:
    body = []
    for b in blocks:
        if b[0] == "h":
            body.append(_para(_runs(b[2]), f"Heading{min(b[1], 3)}"))
        elif b[0] == "p":
            body.append(_para(_runs(b[1])))
        elif b[0] in ("ul", "ol"):
            for n, item in enumerate(b[1], 1):
                mark = "• " if b[0] == "ul" else f"{n}. "
                body.append(_para(_run(mark) + _runs(item), "ListParagraph"))
        elif b[0] == "code":
            for line in b[1].split("\n") or [""]:
                body.append(_para(_run(line, mono=True)))
        elif b[0] == "table":
            for r in b[1]:
                body.append(_para(_runs(" | ".join(r))))
        elif b[0] == "hr":
            body.append(_para(_run("")))
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {_W}><w:body>'
                + "".join(body) + "<w:sectPr/></w:body></w:document>")
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:styles {_W}>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              + "".join(f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/>'
                        f'<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:outlineLvl w:val="{n - 1}"/>'
                        f'</w:pPr><w:rPr><w:b/><w:sz w:val="{36 - 4 * n}"/></w:rPr></w:style>' for n in (1, 2, 3))
              + '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/>'
                '<w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="720"/></w:pPr></w:style></w:styles>')
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{xml_escape(title)}</dc:title><dc:creator>Minga</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created></cp:coreProperties>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
             'wordprocessingml.document.main+xml"/>'
             '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
             'wordprocessingml.styles+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.'
             'core-properties+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/'
            'core-properties" Target="docProps/core.xml"/></Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'styles" Target="styles.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", styles)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()


# ---------------------------------------------------------------------- csv
def _to_csv(content: str) -> str:
    text = _strip_fence(content).strip()
    tables = [b[1] for b in parse_markdown(text) if b[0] == "table"]
    if tables:
        rows = tables[0]
    else:
        try:
            rows = list(csv.reader(io.StringIO(text)))
        except csv.Error as e:
            raise Invalid(f"the deliverable is not a table: {e}") from e
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 2 or len(rows[0]) < 2 or any(len(r) != len(rows[0]) for r in rows):
        raise Invalid("the deliverable is not a table: CSV needs a header and rows with the same number of columns")
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    for r in rows:
        # A cell starting with = + - @ runs as a formula in spreadsheets.
        w.writerow(["'" + c if c[:1] in ("=", "+", "-", "@") and not re.fullmatch(r"-?\d+([.,]\d+)?", c) else c
                    for c in r])
    return out.getvalue()
