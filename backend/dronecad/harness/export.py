"""Drawing-style table exports of a harness report: CSV, XLSX, a plain SVG table sheet and a markdown section for design_document.md.
Deterministic (no clock). The SVG is a table, not a wiring drawing."""
from __future__ import annotations

import csv
import io
from xml.sax.saxutils import escape

from . import DISCLAIMER

BEGIN, END = "<!-- HARNESS-BEGIN -->", "<!-- HARNESS-END -->"
LINK_COLS = ("link", "name", "kind", "from", "to", "current_a", "voltage_v", "conductors", "wire_class", "length_mm", "drop_pct", "mass_g", "status")
PIN_COLS = ("connector", "pin", "signal", "link", "note")
BOM_COLS = ("item", "description", "qty", "unit", "make_buy", "basis", "rule_id")
FIND_COLS = ("status", "rule_id", "code", "subject", "message", "hint")


def _end(e: dict) -> str:
    return e["node"] + (("/" + e["connector"]) if e["connector"] else "")


def link_rows(rep: dict) -> list[list]:
    out = []
    for l in rep["links"]:
        vd = l.get("voltage_drop") or {}
        out.append([l["id"], l["name"], l["kind"], _end(l["from"]), _end(l["to"]), "" if l["current_a"] is None else l["current_a"], "" if l["voltage_v"] is None else l["voltage_v"],
                    l["conductors_count"], (l["wire"] or {}).get("class_id", ""), "" if l["length"]["length_mm"] is None else l["length"]["length_mm"], vd.get("drop_pct", ""),
                    "" if l["mass_g"] is None else l["mass_g"], l["status"]])
    return out


def pin_rows(rep: dict) -> list[list]:
    out = []
    for p in rep["pinouts"]:
        if not p["pins"]:
            out.append([p["key"], "", "(no pinout entered)", "", ""])
        for r in p["pins"]:
            out.append([p["key"], r["pin"], r["signal"], r["link"] or "", r["note"]])
    return out


def find_rows(rep: dict) -> list[list]:
    return [[f["status"], f["rule_id"], f["code"], f["subject"], f["message"], f["hint"]] for f in rep["findings"]] + \
           [[f["status"], f["rule_id"], "FLAG_" + f["topic"].upper(), "harness", f["text"], "Engineer sign-off: " + f["required_signoff_role"]] for f in rep["flags"]]


def bom_rows(rep: dict) -> list[list]:
    return [[b[c] for c in BOM_COLS] for b in rep["bom"]]


def csv_text(rep: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    out.write("# " + DISCLAIMER + "\n")
    for title, cols, rows in (("LINKS", LINK_COLS, link_rows(rep)), ("PINOUTS", PIN_COLS, pin_rows(rep)), ("BOM", BOM_COLS, bom_rows(rep)), ("FINDINGS", FIND_COLS, find_rows(rep))):
        w.writerow([])
        out.write("# " + title + "\n")
        w.writerow(list(cols))
        w.writerows(rows)
    return out.getvalue()


def xlsx_bytes(rep: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    for title, cols, rows in (("Links", LINK_COLS, link_rows(rep)), ("Pinouts", PIN_COLS, pin_rows(rep)), ("BOM", BOM_COLS, bom_rows(rep)), ("Findings", FIND_COLS, find_rows(rep))):
        ws = wb.create_sheet(title)
        ws.append(list(cols))
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937")
        for r in rows:
            ws.append(r)
        for i, c in enumerate(cols, start=1):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 60 if c in ("message", "hint", "basis") else 16
        ws.freeze_panes = "A2"
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    ws = wb.create_sheet("Notes")
    ws.append([DISCLAIMER])
    wb.properties.creator = wb.properties.lastModifiedBy = "DroneCAD"
    from datetime import datetime
    wb.properties.created = wb.properties.modified = datetime(2000, 1, 1)           # fixed: the package must be byte-stable
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def svg_text(rep: dict) -> str:
    """A table sheet (links, then pinouts) as plain SVG: text only, light background, no scripts. Not a wiring drawing."""
    lines = [("Wiring harness table (planning estimate, placeholder rules)", True)]
    lines.append(("  ".join(LINK_COLS[:5] + LINK_COLS[5:]), True))
    for r in link_rows(rep):
        lines.append(("  ".join(str(x) for x in r), False))
    lines.append(("", False))
    lines.append(("  ".join(PIN_COLS), True))
    for r in pin_rows(rep):
        lines.append(("  ".join(str(x) for x in r), False))
    h = 24 + 16 * (len(lines) + 2)
    w = max(640, 8 * max(len(t) for t, _ in lines) + 24)
    body = "".join(f'<text x="12" y="{34 + 16 * i}" font-family="monospace" font-size="12" font-weight="{"700" if b else "400"}" fill="#111827">{escape(t)}</text>' for i, (t, b) in enumerate(lines))
    foot = f'<text x="12" y="{34 + 16 * len(lines)}" font-family="monospace" font-size="10" fill="#6b7280">{escape(DISCLAIMER[:150])}</text>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><rect width="100%" height="100%" fill="#ffffff"/>{body}{foot}</svg>\n'


def _md_table(cols, rows) -> list[str]:
    esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")
    return ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(esc(v) for v in r) + " |" for r in rows]


def markdown(rep: dict | None, error: dict | None = None) -> list[str]:
    L = [BEGIN, "", "## Wiring harness (planning estimate)", "", f"> {DISCLAIMER}", ""]
    if rep is None:
        L += [f"Not computed: {(error or {}).get('code', '')} {(error or {}).get('message', '')} {(error or {}).get('hint', '')}".strip(), "", END]
        return L
    t = rep["totals"]
    L += [f"Status: **{rep['status']}** (sign-off required). {t['links_count']} links, {t['nodes_count']} nodes, wire {t['wire_length_mm']:.0f} mm, {t['wire_mass_g']:.1f} g (estimates).", ""]
    if rep["links"]:
        L += ["### Links", ""] + _md_table(LINK_COLS, link_rows(rep)) + [""]
    L += ["### Pinouts", ""] + (_md_table(PIN_COLS, pin_rows(rep)) if rep["pinouts"] else ["No connectors entered."]) + [""]
    if rep["bom"]:
        L += ["### Harness bill of materials", ""] + _md_table(BOM_COLS, bom_rows(rep)) + [""]
    L += ["### Findings and checklist", ""] + _md_table(FIND_COLS, find_rows(rep)) + ["", END]
    return L
