"""Checks a file before agents can read it (issue #11), with no outside service.

1. The type must be one we accept and the bytes must match the extension.
2. Malware signals: executables, the EICAR test file, PDFs with JavaScript,
   launch actions or embedded files, Office files with macros or external
   links, and zip bombs.
3. The text is extracted (agents only ever get text, never the file) and
   checked for credentials, personal data and prompt injection.

Result: `blocked` (agents never see it), `needs_confirmation` (personal data
in a public project: the NGO confirms or removes it) or `clean`.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
import zlib
from xml.etree import ElementTree

from . import classify, security

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_UNZIPPED_BYTES = 50 * 1024 * 1024
MAX_ZIP_RATIO = 100

TEXT_TYPES = {"txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "json": "application/json"}
ZIP_TYPES = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
ACCEPTED = {**TEXT_TYPES, **ZIP_TYPES, "pdf": "application/pdf"}

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!"
_EXEC_MAGIC = [(b"MZ", "windows_executable"), (b"\x7fELF", "linux_executable"),
               (b"\xcf\xfa\xed\xfe", "mac_executable"), (b"\xca\xfe\xba\xbe", "mac_executable"),
               (b"#!", "script")]
_PDF_DANGER = [(re.compile(rb"/JavaScript\b|/JS\b"), "pdf_javascript"), (re.compile(rb"/Launch\b"), "pdf_launch"),
               (re.compile(rb"/EmbeddedFiles?\b"), "pdf_embedded_file"), (re.compile(rb"/RichMedia\b"), "pdf_rich_media"),
               (re.compile(rb"/XFA\b"), "pdf_xfa_form")]
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class ScanResult(dict):
    """{"status", "kind", "content_type", "findings": [...], "text"}."""


def safe_filename(name: str) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[^\w.\- ]", "_", base).strip(" .")[:120]
    return base or "archivo"


def content_disposition(name: str) -> str:
    """attachment header that survives any file name (ASCII fallback plus RFC 5987)."""
    from urllib.parse import quote
    fallback = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


def extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _zip_checks(data: bytes, kind: str) -> tuple[list[str], zipfile.ZipFile | None]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return ["type_mismatch"], None
    names = zf.namelist()
    findings = []
    total = sum(i.file_size for i in zf.infolist())
    if total > MAX_UNZIPPED_BYTES or total > MAX_ZIP_RATIO * max(len(data), 1):
        findings.append("zip_bomb")
    if any(n.startswith("/") or ".." in n.split("/") for n in names):
        findings.append("zip_path_traversal")
    if "[Content_Types].xml" not in names or not any(n.startswith({"docx": "word/", "xlsx": "xl/"}[kind])
                                                     for n in names):
        findings.append("type_mismatch")
    if any(n.lower().endswith(("vbaproject.bin", ".bin")) and "vba" in n.lower() for n in names):
        findings.append("office_macros")
    if any(n.lower().endswith((".exe", ".dll", ".js", ".vbs", ".ps1", ".bat", ".cmd", ".scr", ".jar"))
           or n.lower().startswith("word/embeddings/") or n.lower().startswith("xl/embeddings/") for n in names):
        findings.append("office_embedded_object")
    if "zip_bomb" not in findings:
        for n in names:
            if n.endswith(".rels"):
                rels = zf.read(n)
                if b'TargetMode="External"' in rels and (b"attachedTemplate" in rels or b"oleObject" in rels
                                                          or b"frame" in rels):
                    findings.append("office_external_link")
                    break
    return findings, zf


def _docx_text(zf: zipfile.ZipFile) -> str:
    root = ElementTree.fromstring(zf.read("word/document.xml"))
    paras = []
    for p in root.iter(f"{_W}p"):
        paras.append("".join(t.text or "" for t in p.iter(f"{_W}t")))
    return "\n".join(paras)


def _xlsx_text(zf: zipfile.ZipFile) -> str:
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        for si in ElementTree.fromstring(zf.read("xl/sharedStrings.xml")).iter(f"{_S}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{_S}t")))
    out = io.StringIO()
    writer = csv.writer(out)
    sheets = sorted(n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    for n in sheets:
        out.write(f"# {n.rsplit('/', 1)[-1][:-4]}\n")
        for row in ElementTree.fromstring(zf.read(n)).iter(f"{_S}row"):
            values = []
            for cell in row.iter(f"{_S}c"):
                v = cell.find(f"{_S}v")
                inline = cell.find(f"{_S}is")
                if cell.get("t") == "s" and v is not None and v.text and v.text.isdigit() \
                        and int(v.text) < len(shared):
                    values.append(shared[int(v.text)])
                elif inline is not None:
                    values.append("".join(t.text or "" for t in inline.iter(f"{_S}t")))
                else:
                    values.append(v.text if v is not None and v.text else "")
            writer.writerow(values)
    return out.getvalue()


_PDF_STREAM = re.compile(rb"<<(.{0,400}?)>>\s*stream\r?\n(.*?)\r?\nendstream", re.S)
_PDF_STRING = re.compile(rb"\((?:\\.|[^\\)])*\)\s*(?:Tj|')|\[(?:[^\]]*)\]\s*TJ", re.S)


def _pdf_unescape(s: bytes) -> str:
    s = re.sub(rb"\\([nrtbf()\\])", lambda m: {b"n": b"\n", b"r": b"", b"t": b"\t", b"b": b"", b"f": b"",
                                              b"(": b"(", b")": b")", b"\\": b"\\"}[m.group(1)], s)
    s = re.sub(rb"\\([0-7]{1,3})", lambda m: bytes([int(m.group(1), 8) & 0xFF]), s)
    return s.decode("latin-1")


def _pdf_text(data: bytes) -> str:
    """Best effort: text operators in plain and Flate streams. Scanned PDFs give no text."""
    chunks = []
    for m in _PDF_STREAM.finditer(data):
        head, body = m.group(1), m.group(2)
        if b"/FlateDecode" in head:
            try:
                body = zlib.decompressobj().decompress(body, MAX_TEXT_CHARS * 4)
            except zlib.error:
                continue
        elif b"/Filter" in head:
            continue
        for op in _PDF_STRING.finditer(body):
            parts = re.findall(rb"\((?:\\.|[^\\)])*\)", op.group(0))
            chunks.append("".join(_pdf_unescape(p[1:-1]) for p in parts))
        if sum(map(len, chunks)) > MAX_TEXT_CHARS:
            break
    return "\n".join(c for c in chunks if c.strip())


def scan(filename: str, data: bytes, *, sensitivity: str = "public") -> ScanResult:
    name = safe_filename(filename)
    kind = extension(name)
    findings: list[str] = []
    text = ""
    if kind not in ACCEPTED:
        return ScanResult(status="blocked", kind=kind, content_type="application/octet-stream",
                          findings=["type_not_accepted"], text="")
    if len(data) > MAX_FILE_BYTES:
        return ScanResult(status="blocked", kind=kind, content_type=ACCEPTED[kind], findings=["too_large"], text="")
    if EICAR in data:
        findings.append("malware_test_signature")
    for magic, label in _EXEC_MAGIC:
        if data.startswith(magic):
            findings.append(label)
    try:
        if kind in TEXT_TYPES:
            if b"\x00" in data[:4096]:
                findings.append("type_mismatch")
            text = _decode(data)
            if kind == "json":
                try:
                    json.loads(text)
                except ValueError:
                    findings.append("type_mismatch")
        elif kind == "pdf":
            if not data.lstrip()[:5] == b"%PDF-":
                findings.append("type_mismatch")
            findings += [label for pat, label in _PDF_DANGER if pat.search(data)]
            text = _pdf_text(data)
        else:
            zip_findings, zf = _zip_checks(data, kind)
            findings += zip_findings
            if zf is not None and not zip_findings:
                text = _docx_text(zf) if kind == "docx" else _xlsx_text(zf)
    except (KeyError, ElementTree.ParseError, zipfile.BadZipFile, ValueError):
        findings.append("unreadable")
    text = text[:MAX_TEXT_CHARS]
    secrets = security.scan_for_secrets(text)
    findings += [f"credential:{s}" for s in secrets]
    status = "blocked" if findings else "clean"
    if status == "clean":
        pii = classify.pii_kinds(text)
        if pii:
            findings += [f"personal_data:{k}" for k in pii]
            if sensitivity == "public":
                status = "needs_confirmation"
        injection = classify.detect_injection(text)
        findings += [f"injection:{s}" for s in injection]
        if not text.strip():
            findings.append("no_text")
    return ScanResult(status=status, kind=kind, content_type=ACCEPTED[kind], findings=findings,
                      text=text if status != "blocked" else "")
