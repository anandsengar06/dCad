"""Keep-out check (KOZ-*): boxes, zones, overlaps. Pure and deterministic.

Boxes are axis-aligned [min, max] in mm in the design frame. For an antenna box A of kind K and a source box S of kind T:
    zone      = A grown by d on every axis, d = KOZ-DST-001 distance(K, T)
    gap       = L-infinity distance between the boxes = max over axes of the axis gap (0 when they touch or overlap)
    intrusion = d - gap;   flagged when intrusion > overlap_tolerance (KOZ-CHK-001), status = overlap_status
Antenna-antenna: gap < min_antenna_gap (KOZ-SEP-001) is flagged. A wing panel is modelled once and mirrored about y = 0 (the mirror copy is checked
as '<id>/mirror'). No RF analysis.
"""
from __future__ import annotations

from . import DISCLAIMER

ORDER = {"PASS": 0, "INFO": 1, "WARN": 2, "FAIL": 3}


def _r(v, n=2):
    v = round(float(v), n)
    return 0.0 if v == 0 else v


def box_from(center, size) -> dict:
    return {"min": [_r(center[k] - size[k] / 2.0, 3) for k in range(3)], "max": [_r(center[k] + size[k] / 2.0, 3) for k in range(3)]}


def grow(b: dict, d: float) -> dict:
    return {"min": [_r(v - d, 3) for v in b["min"]], "max": [_r(v + d, 3) for v in b["max"]]}


def gap(a: dict, b: dict) -> float:
    return max(0.0, max(max(a["min"][k] - b["max"][k], b["min"][k] - a["max"][k]) for k in range(3)))


def mirror_y(b: dict) -> dict:
    return {"min": [b["min"][0], _r(-b["max"][1], 3), b["min"][2]], "max": [b["max"][0], _r(-b["min"][1], 3), b["max"][2]]}


def _bbox(bb):
    if not bb or len(bb) != 6:
        return None
    return {"min": [float(v) for v in bb[:3]], "max": [float(v) for v in bb[3:]]}


def _f(rule_id, status, code, subject, message, hint=""):
    return {"rule_id": rule_id, "status": status, "code": code, "subject": subject, "message": message, "hint": hint}


def classify_parts(parts: list[dict], rs, mirrored) -> tuple[list[dict], list[dict], list[dict]]:
    """parts: [{part_no, name, kind, material_id, bbox_mm, component_id}] -> (sources, antennas, notes).  Carbon by material id, metal by family,
    battery by component type; antenna components become antennas (their own box)."""
    kf = rs.keepout
    src, ants, notes = [], [], []
    for p in sorted(parts, key=lambda x: x["part_no"]):
        box = _bbox(p.get("bbox_mm"))
        cid = p.get("component_id")
        cf = rs.components.get(cid) if cid else None
        ctype = cf.component.component_type if cf is not None else None
        if ctype == "antenna":
            if box is not None:
                ants.append({"id": "cmp_" + p["part_no"], "name": p["name"], "origin": "installed component", "part_no": p["part_no"], "box": box, "mirrored": False})
            continue
        kind = None
        if ctype is not None:
            kind = kf.sources.kind_for_component_type(ctype)
        if kind is None and p["material_id"] in kf.sources.carbon_material_ids:
            kind = "carbon"
        if kind is None:
            try:
                fam = rs.material(p["material_id"]).family
            except StopIteration:
                fam = None
            if fam in kf.sources.metal_material_families:
                kind = "metal"
        if kind is None:
            continue
        if box is None:
            notes.append(_f(kf.sources.rule_id, "INFO", "SOURCE_NO_BOX", p["part_no"], f"Part {p['part_no']} counts as {kind} but has no bounding box: it cannot be checked.", "Regenerate the design."))
            continue
        src.append({"id": p["part_no"], "name": p["name"], "kind": kind, "origin": "design part", "box": box})
        if mirrored(p["part_no"]) and kf.check.mirror_wing_panel:
            src.append({"id": p["part_no"] + "/mirror", "name": p["name"] + " (mirror)", "kind": kind, "origin": "design part, mirrored panel", "box": mirror_y(box)})
    return src, ants, notes


def build(inp: dict, rs, *, parts: list[dict], point_masses: list[dict], mirrored=lambda n: False) -> dict:
    """point_masses: [{name, center_mm, size_mm|None}]."""
    kf = rs.keepout
    findings: list[dict] = []
    s_parts, a_parts, notes = classify_parts(parts, rs, mirrored)
    findings += notes
    antennas = []
    for a in a_parts:
        k = inp["antenna_kinds"].get(a["part_no"], kf.antennas.component_default_kind)
        antennas.append({**a, "kind": k})
    for a in inp["antennas"]:
        antennas.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "origin": "entered", "box": box_from(a["center_mm"], a["size_mm"]), "mirrored": False, "note": a["note"]})
    sources = list(s_parts)
    for s_ in inp["sources"]:
        sources.append({"id": s_["id"], "name": s_["name"], "kind": s_["kind"], "origin": "entered", "box": box_from(s_["center_mm"], s_["size_mm"])})
    unclassified = []
    for pm in sorted(point_masses, key=lambda x: x["name"]):
        k = inp["point_mass_kinds"].get(pm["name"])
        if k == "ignore":
            continue
        if k is None:
            unclassified.append(pm["name"])
            continue
        size = pm.get("size_mm") or [1.0, 1.0, 1.0]
        sources.append({"id": "pm_" + pm["name"], "name": pm["name"], "kind": k, "origin": "point mass", "box": box_from(pm["center_mm"], size),
                        "box_note": None if pm.get("size_mm") else "no box entered: a 1 mm box at the centre is used"})
    if unclassified:
        findings.append(_f(kf.sources.rule_id, "INFO", "POINT_MASS_UNCLASSIFIED", "point masses", f"Point mass(es) not classified as a source, so not checked: {', '.join(unclassified)}.",
                           "Set a source kind (battery, motor, esc, carbon, metal) or 'ignore' for each on the Keep-out tab; keyword proposals are offered there."))
    antennas.sort(key=lambda x: x["id"])
    sources.sort(key=lambda x: x["id"])
    if not antennas:
        findings.append(_f(kf.antennas.rule_id, "WARN", "NO_ANTENNA", "keep-out", "No antenna or GPS item is entered or installed: no keep-out zone was built, nothing was checked.",
                           "Add an antenna / GPS item with its position and size on the Keep-out tab, or install an antenna component."))
    tol = kf.check.overlap_tolerance_mm
    zones, overlaps = [], []
    for a in antennas:
        row = kf.distances.row(a["kind"])
        z = {"antenna": a["id"], "antenna_kind": a["kind"], "rule_id": kf.distances.rule_id, "distances_mm": {k: row.distance(k) for k in ("carbon", "metal", "battery", "motor", "esc")},
             "boxes": {k: grow(a["box"], row.distance(k)) for k in ("carbon", "metal", "battery", "motor", "esc")}, "overlaps_count": 0}
        for s_ in sources:
            d = row.distance(s_["kind"])
            g = gap(a["box"], s_["box"])
            intr = d - g
            if intr > tol + 1e-9:
                z["overlaps_count"] += 1
                o = {"antenna": a["id"], "source": s_["id"], "source_name": s_["name"], "source_kind": s_["kind"], "origin": s_["origin"], "required_mm": d, "gap_mm": _r(g), "intrusion_mm": _r(intr)}
                overlaps.append(o)
                findings.append(_f(kf.check.rule_id, kf.check.overlap_status, "KEEPOUT_OVERLAP", f"{a['id']} / {s_['id']}",
                                   f"{s_['kind']} item '{s_['name']}' is {g:.1f} mm from antenna '{a['name']}' ({a['kind']}); the zone distance is {d:g} mm ({kf.distances.rule_id}), intrusion {intr:.1f} mm.",
                                   "Move the item or the antenna, or have an engineer assess it. This is a geometry flag, not an RF result."))
        zones.append(z)
    seps = []
    if kf.separation.enabled:
        for i, a in enumerate(antennas):
            for b in antennas[i + 1:]:
                g = gap(a["box"], b["box"])
                if g < kf.separation.min_antenna_gap_mm - 1e-9:
                    seps.append({"a": a["id"], "b": b["id"], "gap_mm": _r(g), "required_mm": kf.separation.min_antenna_gap_mm})
                    findings.append(_f(kf.separation.rule_id, "WARN", "ANTENNA_TOO_CLOSE", f"{a['id']} / {b['id']}", f"Antennas '{a['name']}' and '{b['name']}' are {g:.1f} mm apart; the minimum is {kf.separation.min_antenna_gap_mm:g} mm ({kf.separation.rule_id}).",
                                       "Move them apart. No RF analysis was done."))
    flags = [{"rule_id": f.rule_id, "rule_version": f.version, "topic": f.topic, "status": f.status_emitted, "text": f.text, "required_signoff_role": f.required_signoff_role} for f in kf.flags]
    checks_status = max((f["status"] for f in findings), key=lambda s: ORDER[s], default="PASS")
    status = max([checks_status] + [f["status"] for f in flags], key=lambda s: ORDER[s])          # the flags are WARN: the overall result is never PASS
    return {"checks_status": checks_status, **{"rule_ids": {"antennas": kf.antennas.rule_id, "distances": kf.distances.rule_id, "sources": kf.sources.rule_id, "check": kf.check.rule_id, "separation": kf.separation.rule_id},
            "placeholder_rules": True, "disclaimer": DISCLAIMER, "rf_analysis": False, "status": status, "signoff_required": True,
            "totals": {"antennas_count": len(antennas), "sources_count": len(sources), "overlaps_count": len(overlaps)},
            "antennas": antennas, "sources": sources, "zones": zones, "overlaps": overlaps, "separations": seps, "findings": findings, "flags": flags,
            "unclassified_point_masses": unclassified,
            "formulas": {"zone": "antenna box grown by d on every axis, d = KOZ-DST-001 per (antenna kind, source kind)", "gap": "max over axes of the axis gap between the two boxes (0 if they touch)",
                         "flag": f"intrusion = d - gap > {tol:g} mm"}}}


def propose_kinds(names: list[str], rs) -> list[dict]:
    """Keyword proposals (KOZ-SRC-001) for point masses; only proposals, a person confirms."""
    kf = rs.keepout
    out = []
    for n in sorted(names):
        low = n.lower()
        hit = next(((pk.source_kind, kw) for pk in kf.sources.proposal_keywords for kw in pk.keywords if kw.lower() in low), None)
        out.append({"name": n, "proposed_kind": hit[0] if hit else None, "keyword": hit[1] if hit else None, "rule_id": kf.sources.rule_id})
    return out
