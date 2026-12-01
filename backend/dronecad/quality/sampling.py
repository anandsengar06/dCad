"""Deterministic sample-size lookup in the ISO 2859-1 / ANSI Z1.4-LIKE single-sampling table stored in quality.yaml.

1. Code letter: the first row of sampling.code_letters whose lot_max_count >= lot size, column = inspection level (QLT-SMP-001).
2. Plan: the row of sampling.single_normal for that letter, column = the AQL (an AQL between two columns uses the next LOWER
   column, i.e. the more stringent plan, and says so). A cell 'up' / 'down' means: use the first plan above / below the arrow in
   the same column, WITH ITS SAMPLE SIZE (QLT-SMP-002).
3. When the sample size reaches the lot size, the whole lot is inspected (100 %).

No interpolation, no randomness. The table is PLACEHOLDER example data; verify it against the standard.
"""
from __future__ import annotations

import math


class SamplingError(Exception):
    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint


def resolve_cell(sn, row: int, col: int) -> tuple[int, int, int, int]:
    """(row used, accept, reject, arrow steps) after following arrows from plans[row].cells[col]."""
    r, steps = row, 0
    while True:
        if not (0 <= r < len(sn.plans)):
            raise SamplingError("SAMPLING_TABLE_GAP", f"Following the arrows from code letter {sn.plans[row].code_letter} at AQL "
                                f"{sn.aql_columns_pct[col]:g} % leaves the sampling table.",
                                "Complete the table in quality.yaml (sampling.single_normal) or choose another AQL / inspection level.")
        cell = sn.plans[r].cells[col]
        if cell == "up":
            r -= 1
        elif cell == "down":
            r += 1
        else:
            a, re_ = (int(x) for x in cell.split("/"))
            return r, a, re_, steps
        steps += 1
        if steps > len(sn.plans):
            raise SamplingError("SAMPLING_TABLE_LOOP", f"The arrows from code letter {sn.plans[row].code_letter} at AQL "
                                f"{sn.aql_columns_pct[col]:g} % point back and forth.", "Fix sampling.single_normal in quality.yaml.")


def code_letter(cl, lot_size: int, level: str) -> str:
    if lot_size < 1:
        raise SamplingError("BAD_LOT_SIZE", f"Lot size {lot_size} is not usable.", "Give a lot size of at least 1.")
    if level not in cl.levels:
        raise SamplingError("UNKNOWN_INSPECTION_LEVEL", f"Inspection level '{level}' is not a column of the code-letter table.",
                            f"Use one of: {', '.join(cl.levels)}.")
    row = next((r for r in cl.rows if r.lot_max_count >= lot_size), None)
    if row is None:
        raise SamplingError("LOT_TOO_LARGE", f"Lot size {lot_size} exceeds the largest row of the code-letter table "
                            f"({cl.rows[-1].lot_max_count}).", "Add a larger row to sampling.code_letters in quality.yaml.")
    return row.letters[cl.levels.index(level)]


def sample_plan(sampling, lot_size: int, level: str, aql_pct: float) -> dict:
    """The single-sampling plan for one lot: code letter, sample size, Ac/Re, whether 100 % applies. Rule ids attached."""
    cl, sn = sampling.code_letters, sampling.single_normal
    lot_size = int(lot_size)
    letter = code_letter(cl, lot_size, level)
    cols = list(sn.aql_columns_pct)
    if aql_pct < cols[0] - 1e-12:
        raise SamplingError("AQL_NOT_IN_TABLE", f"AQL {aql_pct:g} % is below the smallest AQL column ({cols[0]:g} %).",
                            "Use 100 % inspection for this class, or add a column to sampling.single_normal.")
    col = max(i for i, c in enumerate(cols) if c <= aql_pct + 1e-12)
    notes = []
    if abs(cols[col] - aql_pct) > 1e-12:
        notes.append(f"AQL {aql_pct:g} % is not a table column; the next lower column {cols[col]:g} % is used (more stringent).")
    row = [p.code_letter for p in sn.plans].index(letter)
    r, ac, re_, steps = resolve_cell(sn, row, col)
    used = sn.plans[r].code_letter
    n = next(s.sample_count for s in sn.sample_sizes if s.code_letter == used)
    if steps:
        notes.append(f"Code letter {letter} has an arrow at AQL {cols[col]:g} %; the plan of letter {used} is used (n = {n}).")
    full = n >= lot_size
    if full:
        notes.append(f"Sample size {n} >= lot size {lot_size}: inspect the whole lot (100 %).")
    return {"lot_size": lot_size, "inspection_level": level, "aql_pct": aql_pct, "aql_column_pct": cols[col], "code_letter": letter,
            "plan_letter": used, "sample_size": min(n, lot_size), "table_sample_size": n, "accept": ac, "reject": re_,
            "hundred_percent": full, "notes": notes, "rule_ids": [cl.rule_id, sn.rule_id]}


def lot_size(qty_per_aircraft: float, aircraft_per_month: float, lots_per_month: int) -> int:
    """Pieces per lot = ceil(qty x aircraft per month / lots per month), at least 1."""
    return max(1, int(math.ceil(qty_per_aircraft * aircraft_per_month / lots_per_month - 1e-9)))
