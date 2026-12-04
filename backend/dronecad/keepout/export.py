"""Keep-out report as markdown for design_document.md (idempotent BEGIN/END section) and CSV. Deterministic."""
from __future__ import annotations

import csv
import io

from . import DISCLAIMER

BEGIN, END = "<!-- KEEPOUT-BEGIN -->", "<!-- KEEPOUT-END -->"
ANT_COLS = ("id", "name", "kind", "origin", "min_mm", "max_mm")
OVL_COLS = ("antenna", "source", "source_kind", "required_mm", "gap_mm", "intrusion_mm")
FIND_COLS = ("status", "rule_id", "code", "subject", "message", "hint")


def _row(d, cols):
    return [str(d[c]) if not isinstance(d[c], list) else "[" + ", ".join(f"{v:g}" for v in d[c]) + "]" for c in cols]


def ant_rows(rep):
    return [[a["id"], a["name"], a["kind"], a["origin"], str(a["box"]["min"]), str(a["box"]["max"])] for a in rep["antennas"]]


def find_rows(rep):
    return [[f["status"], f["rule_id"], f["code"], f["subject"], f["message"], f["hint"]] for f in rep["findings"]] + \
           [[f["status"], f["rule_id"], "FLAG_" + f["topic"].upper(), "keep-out", f["text"], "Engineer sign-off: " + f["required_signoff_role"]] for f in rep["flags"]]


def csv_text(rep: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    out.write("# " + DISCLAIMER + "\n")
    for title, cols, rows in (("ANTENNAS", ANT_COLS, ant_rows(rep)), ("OVERLAPS", OVL_COLS, [_row(o, OVL_COLS) for o in rep["overlaps"]]), ("FINDINGS", FIND_COLS, find_rows(rep))):
        w.writerow([])
        out.write("# " + title + "\n")
        w.writerow(list(cols))
        w.writerows(rows)
    return out.getvalue()


def _md(cols, rows):
    esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")
    return ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(esc(v) for v in r) + " |" for r in rows]


def markdown(rep: dict | None, error: dict | None = None) -> list[str]:
    L = [BEGIN, "", "## Antenna and GPS keep-out zones (geometry only)", "", f"> {DISCLAIMER}", ""]
    if rep is None:
        L += [f"Not computed: {(error or {}).get('code', '')} {(error or {}).get('message', '')} {(error or {}).get('hint', '')}".strip(), "", END]
        return L
    t = rep["totals"]
    L += [f"Status: **{rep['status']}** (sign-off required). {t['antennas_count']} antennas, {t['sources_count']} sources checked, {t['overlaps_count']} overlaps. No RF analysis.", ""]
    if rep["antennas"]:
        L += ["### Antennas", ""] + _md(ANT_COLS, ant_rows(rep)) + [""]
    if rep["overlaps"]:
        L += ["### Overlaps", ""] + _md(OVL_COLS, [_row(o, OVL_COLS) for o in rep["overlaps"]]) + [""]
    L += ["### Findings and checklist", ""] + _md(FIND_COLS, find_rows(rep)) + ["", END]
    return L
