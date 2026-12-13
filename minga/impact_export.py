"""Impact report as CSV or PDF (issue #12), for a company's CSR report.

The PDF is written by hand (one font, plain text, A4) so it needs no library.
"""
from __future__ import annotations

import csv
import io

STATUS_ES = {"draft": "Borrador", "planning": "Planificando", "plan_review": "Plan en revisión",
             "in_progress": "En curso", "awaiting_approval": "Esperando aprobación", "approved": "Aprobado",
             "published": "Publicado", "cancelled": "Cancelado"}


def _period(report: dict) -> str:
    since, until = report.get("since"), report.get("until")
    if since and until:
        return f"del {since[:10]} al {until[:10]}"
    if since:
        return f"desde el {since[:10]}"
    if until:
        return f"hasta el {until[:10]}"
    return "todo el período"


def _summary_rows(report: dict) -> list[tuple[str, str]]:
    rows = [("Período", _period(report))]
    if report.get("sponsor"):
        rows.insert(0, ("Empresa", report["sponsor"]["name"]))
        rows.append(("Personas que donan", str(report.get("members", 0))))
    rows += [("Créditos donados usados (USD)", f"{report['cost_usd']:.2f}"),
             ("Tareas aprobadas", str(report["tasks_accepted"])),
             ("Proyectos apoyados", str(len(report["projects"]))),
             ("Organizaciones apoyadas", str(report.get("organizations", 0))),
             ("Entregas publicadas", str(report.get("published", 0)))]
    return rows


def _safe_cell(value) -> str:
    """Spreadsheets run cells that start with = + - @ as formulas; neutralise them."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(report: dict) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Indicador", "Valor"])
    for k, v in _summary_rows(report):
        w.writerow([_safe_cell(k), _safe_cell(v)])
    w.writerow([])
    w.writerow(["Proyecto", "Organización", "Estado", "Tareas aprobadas"])
    for p in report["projects"]:
        w.writerow([_safe_cell(p["title"]), _safe_cell(p["organization"]),
                    _safe_cell(STATUS_ES.get(p["status"], p["status"])), p.get("tasks_accepted", "")])
    return out.getvalue().encode("utf-8-sig")


def _pdf_text(s: str) -> str:
    b = s.encode("cp1252", errors="replace").decode("latin-1")
    return b.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text: str, width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width and line:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return lines + [line] if line else lines or [""]


def to_pdf(report: dict, *, generated_at: str = "") -> bytes:
    title = "Reporte de impacto"
    if report.get("sponsor"):
        title += f" de {report['sponsor']['name']}"
    lines: list[tuple[int, str]] = [(16, title), (10, f"Minga · {_period(report)}"), (10, "")]
    for k, v in _summary_rows(report):
        lines.append((11, f"{k}: {v}"))
    lines += [(10, ""), (13, "Proyectos")]
    if not report["projects"]:
        lines.append((10, "Todavía no hay proyectos en este período."))
    for p in report["projects"]:
        text = (f"- {p['title']} ({p['organization']}). {STATUS_ES.get(p['status'], p['status'])}. "
                f"Tareas aprobadas: {p.get('tasks_accepted', 0)}.")
        lines += [(10, part) for part in _wrap(text, 95)]
    lines += [(10, ""), (8, "Contenido producido con agentes de IA y revisado por personas. Los montos son los "
                         "créditos que los donantes reportaron."), (8, f"Generado {generated_at[:16]} UTC")]

    pages, current, y = [], [], 800
    for size, text in lines:
        step = size + 6
        if y - step < 50:
            pages.append(current)
            current, y = [], 800
        y -= step
        current.append(f"BT /F1 {size} Tf 50 {y} Td ({_pdf_text(text)}) Tj ET")
    pages.append(current)

    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               "/Encoding /WinAnsiEncoding >>"]
    kids = []
    for ops in pages:
        stream = "\n".join(ops).encode("latin-1")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n" + stream.decode("latin-1") + "\nendstream")
        content_ref = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R "
                       f">> >> /Contents {content_ref} 0 R >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()
