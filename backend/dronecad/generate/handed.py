"""Left / right handed parts (workinst.yaml handedness, WI-HAND-001).

A wing design models ONE panel (starboard, y >= 0); the port panel is its mirror image and is not stored. Until now the port copy of
every mirrored part was counted as quantity x 2 under the starboard part number, so a left wing skin and a right wing skin had one
part number although they are different parts. This module decides, per mirrored part and by the rule only, whether the port copy is

  * HANDED    - its own part: own part number <part_no>-<port_suffix> (the same <part_no>-<suffix> form as variants.yaml part_suffix),
                own BOM line, own kit pocket, own batch-board row; or
  * IDENTICAL - the same part used on both sides (a bought tube, a dowel, a flat laser-cut rib turned over): one part number, qty x 2.

It never changes a stored part or its geometry: the port part is the mirror image of the stored starboard part, listed with
`model_part_no` pointing at it (its mass and measured geometry are the starboard part's). Deterministic: same parts + rule -> same rows.
Without the rule (no workinst.yaml / no handedness section) every mirrored part stays as before (one number, qty x 2) and each row
says why (`rule_id` None, `basis`)."""
from __future__ import annotations

import re
from typing import Callable, Iterable, Optional

NO_RULE = ("no handedness rule (workinst.yaml handedness, WI-HAND-001): the port copy keeps the starboard part number with quantity 2")


def rule_of(rs) -> Optional[object]:
    w = getattr(rs, "workinst", None)
    return getattr(w, "handedness", None) if w is not None else None


def _features(p) -> list:
    return list(getattr(p, "features", None) or [])


def hand_of(p, rule) -> tuple[str, str]:
    """('handed' | 'identical', basis) for a mirrored part, by the first matching rule entry, else the rule default."""
    if rule is None:
        return "identical", NO_RULE
    kind = getattr(p, "kind", "") or ""
    source = getattr(p, "source", None)              # WiPart has source design | upload; stored design parts have none (design)
    for e in rule.entries:
        hit = False
        if e.source == "part_no_regex":
            hit = re.search(e.value, p.part_no) is not None
        elif e.source == "design_kind":
            hit = source in (None, "design") and kind == e.value
        elif e.source == "design_feature":
            hit = any((f.get("kind") if isinstance(f, dict) else getattr(f, "kind", None)) == e.value for f in _features(p))
        elif e.source == "standard_part":
            hit = bool(getattr(p, "standard", False)) == (e.value == "true")
        elif e.source == "upload_role":
            hit = source == "upload" and kind == e.value
        if hit:
            return e.hand, f"{e.source} {e.value} -> {e.hand} ({rule.rule_id})"
    return rule.default, f"no entry matches -> default {rule.default} ({rule.rule_id})"


def port_part_no(part_no: str, rule) -> str:
    return f"{part_no}-{rule.port_suffix}"


def aircraft_rows(parts: Iterable, mirrored: Callable[[str], bool], rule) -> list[dict]:
    """Every part of ONE aircraft, in stored order, each handed port part right after its starboard part. Row keys:
    part_no, model_part_no (stored part it is made from / measured on), side (starboard | port | both | centre), qty (per aircraft),
    qty_modelled (stored qty), hand (handed | identical | None = not mirrored), mirror_of (port rows: the starboard part no),
    port_part_no (starboard rows of a handed pair), rule_id, basis."""
    out = []
    for p in parts:
        q = int(getattr(p, "qty", 1) or 1)
        if not mirrored(p.part_no):
            out.append({"part_no": p.part_no, "model_part_no": p.part_no, "side": "centre", "qty": q, "qty_modelled": q, "hand": None,
                        "mirror_of": None, "port_part_no": None, "rule_id": None, "basis": "not mirrored"})
            continue
        hand, basis = hand_of(p, rule)
        rid = rule.rule_id if rule is not None else None
        if hand == "identical":
            out.append({"part_no": p.part_no, "model_part_no": p.part_no, "side": "both", "qty": 2 * q, "qty_modelled": q, "hand": "identical",
                        "mirror_of": None, "port_part_no": None, "rule_id": rid, "basis": basis})
            continue
        pn = port_part_no(p.part_no, rule)
        out.append({"part_no": p.part_no, "model_part_no": p.part_no, "side": "starboard", "qty": q, "qty_modelled": q, "hand": "handed",
                    "mirror_of": None, "port_part_no": pn, "rule_id": rid, "basis": basis})
        out.append({"part_no": pn, "model_part_no": p.part_no, "side": "port", "qty": q, "qty_modelled": q, "hand": "handed",
                    "mirror_of": p.part_no, "port_part_no": None, "rule_id": rid, "basis": basis})
    return out


def port_map(rows: list[dict]) -> dict[str, str]:
    """{port part no: starboard part no} of the handed pairs in `rows` (for naming.describe)."""
    return {r["part_no"]: r["mirror_of"] for r in rows if r["side"] == "port"}


def port_name(name: str) -> str:
    return f"{name} - port (left), mirror image"


def mirror_bbox(b: Optional[list]) -> Optional[list]:
    """Bounding box [xmin, ymin, zmin, xmax, ymax, zmax] mirrored about Y = 0 (the port copy of a starboard part)."""
    if not b:
        return b
    return [b[0], -b[4], b[2], b[3], -b[1], b[5]]


def result_mirrored(summary: Optional[dict], method: Optional[str] = None) -> Callable[[str], bool]:
    """Which generated parts have an unmodelled port mirror twin, from a generator result summary (same convention as
    app/balance_service.mirrored_fn): a wing + fuselage assembly mirrors the parts numbered under its wing (summary.wing_part_no),
    single designs follow summary.mirror_factor; an assembly Make (method 'assembly') models every body it has, so nothing is mirrored."""
    s = summary or {}
    if method == "assembly":
        return lambda no: False
    if s.get("assembly"):
        pre = s.get("wing_part_no") or "\0"
        return lambda no: no == pre or no.startswith(pre + "-")
    if int(s.get("mirror_factor") or 1) == 2:
        return lambda no: True
    return lambda no: False


AIRCRAFT_BOM_COLUMNS = ["part_no", "name", "qty_per_aircraft", "side", "mirror_of", "hand_rule_id", "kind", "material", "process", "mass_each_g",
                        "mass_total_g"]


def aircraft_bom(result, rs, meta: Optional[dict] = None) -> list[list]:
    """Rows of bom_aircraft.csv / the 'Per aircraft' BOM sheet: every part of one aircraft with handed port parts on their own line."""
    by_no = {p.part_no: p for p in result.parts}
    rows = []
    for r in aircraft_rows(result.parts, result_mirrored(result.summary, (meta or {}).get("method")), rule_of(rs)):
        p = by_no[r["model_part_no"]]
        m = None if p.mass_kg is None else p.mass_kg * 1000
        rows.append([r["part_no"], port_name(p.name) if r["side"] == "port" else p.name, r["qty"], r["side"], r["mirror_of"] or "", r["rule_id"] or "",
                     p.kind, p.material_id, p.process, "" if m is None else f"{m:.2f}", "" if m is None else f"{m * r['qty']:.2f}"])
    return rows
