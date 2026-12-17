"""A small text PDF writer, standard library only (issue #84).

Enough for a one or two page document: headings, paragraphs, small print and
thin rules, in the PDF base fonts (Helvetica), A4, wrapped and paginated.
Text is encoded as WinAnsi (cp1252), which covers Spanish; anything else
becomes '?'. No images, no links, no compression: the file stays readable and
the same input always gives the same bytes.
"""
from __future__ import annotations

PAGE_W, PAGE_H = 595, 842
MARGIN = 56
WIDTH = PAGE_W - 2 * MARGIN

# style: (font, size, leading, space before)
STYLES = {
    "h1": ("F2", 22, 28, 0),
    "h2": ("F2", 13, 18, 14),
    "p": ("F1", 10.5, 15, 4),
    "b": ("F2", 10.5, 15, 4),
    "small": ("F1", 8.5, 12, 2),
}
# Helvetica's average glyph width is about half its size; a little less
# keeps wrapping close to the real width without measuring every glyph.
_AVG = 0.5


def _enc(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _wrap(text: str, size: float) -> list[str]:
    limit = max(10, int(WIDTH / (size * _AVG)))
    lines: list[str] = []
    for para in text.split("\n"):
        words, cur = para.split(), ""
        for w in words:
            while len(w) > limit:  # a very long word (a code, a URL): cut it
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(w[:limit])
                w = w[limit:]
            if not cur:
                cur = w
            elif len(cur) + 1 + len(w) <= limit:
                cur += " " + w
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def build(blocks: list[tuple[str, str]], *, title: str = "", footer: str = "") -> bytes:
    """blocks: (style, text) with style in STYLES, or ("rule", "")."""
    pages: list[list[bytes]] = [[]]
    y = PAGE_H - MARGIN

    def new_page():
        nonlocal y
        pages.append([])
        y = PAGE_H - MARGIN

    for style, text in blocks:
        if style == "rule":
            if y - 10 < MARGIN + 20:
                new_page()
            y -= 8
            pages[-1].append(f"0.6 w {MARGIN} {y:.1f} m {PAGE_W - MARGIN} {y:.1f} l S".encode())
            y -= 6
            continue
        font, size, leading, before = STYLES[style]
        y -= before
        for line in _wrap(text, size):
            if y - leading < MARGIN + 20:
                new_page()
            y -= leading
            pages[-1].append(b"BT /" + font.encode() + f" {size} Tf {MARGIN} {y:.1f} Td (".encode()
                             + _enc(line) + b") Tj ET")
    total = len(pages)
    if footer or total > 1:
        for i, ops in enumerate(pages, 1):
            label = f"{footer}   ·   {i}/{total}" if footer else f"{i}/{total}"
            ops.append(b"BT /F1 7.5 Tf " + f"{MARGIN} {MARGIN - 18}".encode() + b" Td (" + _enc(label)
                       + b") Tj ET")

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # filled in below, once the pages object exists
    pages_id = add(b"")
    f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    for ops in pages:
        stream = b"\n".join(ops)
        content = add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                        f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> /Contents {content} 0 R >>"
                        .encode()))
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
    objects[pages_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
                             .encode())
    info = add(b"<< /Title (" + _enc(title) + b") /Producer (Minga) >>")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)
