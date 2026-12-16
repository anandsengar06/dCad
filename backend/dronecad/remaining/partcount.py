"""Part-count report (rule RMN-PCT-001) - screening for fewer, simpler parts (owner roadmap item 11).

Three read-only checks on a design's stored parts (volume, bounding box, centroid; no geometry is changed):
  1. NEAR-IDENTICAL parts: same kind / material / process, volume within `volume_tol_pct` and every sorted bbox side within `dim_tol_mm`.
     They could share one part number (one tool, one stock line). Standard (bought) parts are left to check 3.
  2. HANDED parts that may be symmetric: a part the handedness rule (WI-HAND-001) makes left/right whose centroid lies within `symmetry_tol_pct`
     of its Y extent from its own bbox mid-plane. A centroid test is NECESSARY, not sufficient - the shape must be checked before one mould is used.
  3. VARIANT families: more than `max_variants_per_family_count` distinct standard parts of one kind (fasteners, components...) -> consolidate.
Deterministic: same parts + rule -> same report. Advice only: nothing is merged for the user."""
from __future__ import annotations

from dronecad.generate import handed as handed_mod
from dronecad.remaining import DISCLAIMER, RemainingError


def _sorted_dims(b):
    return sorted([abs(b[3] - b[0]), abs(b[4] - b[1]), abs(b[5] - b[2])]) if b and len(b) == 6 else None


def analyse(parts: list, rule, handedness=None, mirrored=None) -> dict:
    """`parts`: objects with part_no, name, kind, material_id, process, standard, qty, volume_m3, centroid_m, bbox_mm. `rule`: RmnPartCount."""
    if rule is None:
        raise RemainingError("PART_COUNT_RULE_MISSING", "This rule set has no part_count section in remaining.yaml (RMN-PCT-001).",
                             "Add the part_count section to config/rules/remaining.yaml through the rule approval flow.", 409)
    rid = rule.rule_id
    groups: list[dict] = []
    used: set[str] = set()
    cand = [p for p in parts if not p.standard and p.volume_m3 and _sorted_dims(p.bbox_mm)]
    for i, a in enumerate(cand):
        if a.part_no in used:
            continue
        g = [a]
        for b in cand[i + 1:]:
            if b.part_no in used or (b.kind, b.material_id, b.process) != (a.kind, a.material_id, a.process):
                continue
            va, vb = a.volume_m3, b.volume_m3
            if abs(va - vb) / max(va, vb) * 100 > rule.volume_tol_pct:
                continue
            if any(abs(x - y) > rule.dim_tol_mm for x, y in zip(_sorted_dims(a.bbox_mm), _sorted_dims(b.bbox_mm))):
                continue
            g.append(b)
        if len(g) > 1:
            used.update(x.part_no for x in g)
            groups.append({"rule_id": rid, "kind": a.kind, "material_id": a.material_id, "process": a.process,
                           "part_nos": [x.part_no for x in g], "names": [x.name for x in g],
                           "message": f"{len(g)} {a.kind} parts agree within {rule.volume_tol_pct:g}% volume and {rule.dim_tol_mm:g} mm: "
                                      f"they could share one part number.",
                           "saves_part_numbers": len(g) - 1})
    sym: list[dict] = []
    for p in parts:
        if p.standard or not p.centroid_m or not p.bbox_mm or len(p.bbox_mm) != 6:
            continue
        if mirrored is not None and not mirrored(p.part_no):
            continue
        hand = handed_mod.hand_of(p, handedness)[0] if handedness is not None else "handed"
        if hand != "handed":
            continue
        ext = abs(p.bbox_mm[4] - p.bbox_mm[1])
        if ext <= 0:
            continue
        off = abs(p.centroid_m[1] * 1000.0 - (p.bbox_mm[1] + p.bbox_mm[4]) / 2.0)
        pct = off / ext * 100.0
        if pct <= rule.symmetry_tol_pct:
            sym.append({"rule_id": rid, "part_no": p.part_no, "name": p.name, "centroid_offset_pct": round(pct, 2),
                        "message": f"{p.part_no} is left/right handed but its centroid is within {rule.symmetry_tol_pct:g}% of its mid-plane: "
                                   "check whether it can be made symmetric so one part (one mould) serves both sides. Centroid test only - "
                                   "the shape must be checked."})
    fam: dict[str, dict] = {}
    for p in parts:
        if p.standard:
            f = fam.setdefault(p.kind, {"kind": p.kind, "part_nos": [], "names": []})
            f["part_nos"].append(p.part_no)
            f["names"].append(p.name)
    families = [{"rule_id": rid, **f, "variants": len(f["part_nos"]),
                 "message": f"{len(f['part_nos'])} different {f['kind']} parts (limit {rule.max_variants_per_family_count}): consolidate sizes or types."}
                for f in (fam[k] for k in sorted(fam)) if len(f["part_nos"]) > rule.max_variants_per_family_count]
    lim = rule.max_listed_groups_count
    total = len(parts)
    saves = sum(g["saves_part_numbers"] for g in groups)
    verdict = "WARN" if (groups or sym or families) else "PASS"
    return {"rule_id": rid, "disclaimer": DISCLAIMER, "verdict": verdict, "part_numbers": total,
            "merge_candidates": groups[:lim], "symmetry_candidates": sym[:lim], "variant_families": families[:lim],
            "part_numbers_saved_if_merged": saves,
            "note": "Advice only: DroneCAD never merges parts or changes geometry for you."}
