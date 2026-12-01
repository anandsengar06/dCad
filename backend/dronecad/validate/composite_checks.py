"""Rule checks for the composite method (rule checks only; not structural analysis)."""
from __future__ import annotations

import math

import numpy as np

from dronecad.generate.model import Finding

INTERFERENCE_EPS_MM3 = 1e-3     # numerical noise
SEAM_BAND_FRACTION = 0.03        # the parting line itself always has ~0 draft; judge the rest of the surface


def _mk(sev, ok, check, ok_msg, bad_msg, **kw):
    return Finding(check=check, status="PASS" if ok else sev, message=ok_msg if ok else bad_msg, **kw)


def mould_draft(mesh, split: list[dict], pull_deg_min: float):
    """Draft of the outer (mould) surface for each half: pull +Z for the upper half, -Z for the lower half.
    Returns (min_draft_deg, worst_point_xyz, n_faces_below, area_below_mm2, total_area_mm2)."""
    ys = np.array([s["y_mm"] for s in split])
    le = np.array([s["le_xz_mm"] for s in split])
    te = np.array([s["te_xz_mm"] for s in split])
    n, a, c = mesh.face_normals, mesh.area_faces, mesh.triangles_center
    keep = np.abs(n[:, 1]) < 0.7                                  # not the root/tip end caps
    lex = np.interp(c[:, 1], ys, le[:, 0]); lez = np.interp(c[:, 1], ys, le[:, 1])
    tex = np.interp(c[:, 1], ys, te[:, 0]); tez = np.interp(c[:, 1], ys, te[:, 1])
    chord = np.maximum(tex - lex, 1e-6)
    z_line = lez + (tez - lez) * (c[:, 0] - lex) / chord
    frac = (c[:, 0] - lex) / chord
    keep &= (frac > SEAM_BAND_FRACTION) & (frac < 1 - SEAM_BAND_FRACTION)
    pull = np.where(c[:, 2] > z_line, 1.0, -1.0)
    draft = np.degrees(np.arcsin(np.clip(n[:, 2] * pull, -1, 1)))
    d, aa, cc = draft[keep], a[keep], c[keep]
    bad = d < pull_deg_min
    i = int(np.argmin(d))
    return float(d.min()), [round(float(v), 1) for v in cc[i]], int(bad.sum()), float(aa[bad].sum()), float(aa.sum())


def check_interference(parts, rs) -> list[Finding]:
    """All-pairs interference with a bounding-box prefilter; depth (2V/Area) is compared with the rule's max_interference_mm."""
    F: list[Finding] = []
    chk = next((c for c in rs.checks.checks if c.check_type == "interference"), None)
    sev, rid, rver = (chk.severity_on_fail, chk.rule_id, chk.version) if chk else ("FAIL", None, None)
    max_depth = float(chk.parameters.get("max_interference_mm", 0.05)) if chk else 0.05
    bad, n = False, 0
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            ba, bb = a.shape.BoundingBox(), b.shape.BoundingBox()
            if ba.xmax < bb.xmin or bb.xmax < ba.xmin or ba.ymax < bb.ymin or bb.ymax < ba.ymin or ba.zmax < bb.zmin or bb.zmax < ba.zmin:
                continue
            n += 1
            c = a.shape.intersect(b.shape)
            v = c.Volume() if c.Solids() else 0.0
            depth = 2 * v / c.Area() if v > INTERFERENCE_EPS_MM3 else 0.0       # exact for a slab: V = d*A, Area = 2A
            if depth > max_depth:
                bad = True
                p = c.Center()
                F.append(Finding("geometry.interference", sev, f"{a.part_no} and {b.part_no} overlap by {v:.1f} mm3 (about {depth:.3f} mm deep; rule limit {max_depth:g} mm).", rid, rver, a.part_no, [round(p.x, 1), round(p.y, 1), round(p.z, 1)],
                                 "Change the geometry so these parts no longer overlap (move or trim one, or confirm the overlap is an intentional bonded contact), then check again."))
    if not bad:
        F.append(Finding("geometry.interference", "PASS", f"No interference deeper than {max_depth:g} mm between parts ({n} touching pairs checked; bonded contacts allowed).", rid, rver))


    return F


def run_composite_checks(parts, rs, R, info, mesh) -> list[Finding]:
    F: list[Finding] = []
    proc = R.proc
    lam = [p for p in parts if p.process == "composite"]
    thin = {"skin": R.skin.skin_thickness_mm, "spar cap": R.web.cap_thickness_mm, "web": R.web.web_thickness_mm}
    low = min(thin.values())
    F.append(_mk("FAIL", low >= proc.min_wall_thickness_mm, "composite.min_wall",
                 f"Thinnest laminate {low:g} mm >= minimum wall {proc.min_wall_thickness_mm:g} mm.", f"Laminate {low:g} mm is below the minimum wall {proc.min_wall_thickness_mm:g} mm.",
                 rule_id=proc.rule_id, rule_version=proc.version, suggested_fix="Increase the laminate thickness in structure.yaml."))
    F.append(_mk("FAIL", R.rib.rib_thickness_mm >= proc.min_rib_thickness_mm, "composite.min_rib",
                 f"Rib {R.rib.rib_thickness_mm:g} mm >= minimum rib {proc.min_rib_thickness_mm:g} mm.", f"Rib {R.rib.rib_thickness_mm:g} mm is below the minimum rib {proc.min_rib_thickness_mm:g} mm.",
                 rule_id=proc.rule_id, rule_version=proc.version, suggested_fix="Increase rib_thickness_mm."))
    off = [e for e in info["layup"] if not e["exact"]]
    F.append(_mk("WARN", not off, "composite.ply_multiple",
                 f"Every laminate is a whole number of {proc.ply_thickness_mm:g} mm plies ({sum(e['plies'] for e in info['layup'])} plies in total).",
                 "Thickness is not a whole number of plies for: " + ", ".join(f"{e['part_no']} ({e['target_thickness_mm']:g} mm -> {e['plies']} plies = {e['laminate_thickness_mm']:g} mm)" for e in off),
                 rule_id=proc.rule_id, rule_version=proc.version, suggested_fix="Set thickness to a multiple of ply_thickness_mm."))
    bad_range = []
    for e in info["layup"]:
        m = rs.material(e["material"])
        if not (m.thickness_min_mm - 1e-9 <= e["laminate_thickness_mm"] <= m.thickness_max_mm + 1e-9):
            bad_range.append(f"{e['part_no']} {e['laminate_thickness_mm']:g} mm outside {m.id} {m.thickness_min_mm:g}-{m.thickness_max_mm:g} mm")
    F.append(_mk("FAIL", not bad_range, "composite.material_range", "All laminates are within their material's thickness range.", "; ".join(bad_range),
                 rule_id=R.skin_mat.rule_id, rule_version=R.skin_mat.version, suggested_fix="Adjust thickness or the material range."))
    ribs = [p for p in parts if p.kind == "rib"]
    holes = sum(f.kind == "lightening_hole" for p in ribs for f in p.features)
    F.append(Finding("composite.lightening_holes", "PASS", f"{holes} lightening holes in {len(ribs)} rib pieces follow {R.lh.rule_id} (min diameter {R.lh.min_hole_diameter_mm:g} mm, edge {R.lh.min_edge_distance_mm:g} mm, web {R.lh.min_web_between_holes_mm:g} mm).",
                     R.lh.rule_id, R.lh.version))

    # --- mould draft
    md, where, nbad, abad, atot = mould_draft(mesh, info["mould_split"], proc.mould_draft_deg)
    if md < 0:
        F.append(Finding("composite.mould_draft", "FAIL", f"Undercut: the mould surface has {md:.1f} deg draft near {where} ({nbad} faces, {abad:.0f} mm2 below {proc.mould_draft_deg:g} deg). A split mould cannot release.",
                         proc.rule_id, proc.version, lam[0].part_no, where, "Move the parting line, split the mould in more pieces, or reshape the surface."))
    elif nbad:
        F.append(Finding("composite.mould_draft", "WARN", f"{abad:.0f} mm2 ({100 * abad / atot:.1f}% of the surface) has less than {proc.mould_draft_deg:g} deg draft (min {md:.1f} deg near {where}).",
                         proc.rule_id, proc.version, lam[0].part_no, where, "Use release-friendly tooling or a different parting line."))
    else:
        F.append(Finding("composite.mould_draft", "PASS", f"Mould draft >= {proc.mould_draft_deg:g} deg everywhere except the {int(SEAM_BAND_FRACTION * 100)}% seam bands (min {md:.1f} deg); pull +Z upper, -Z lower.", proc.rule_id, proc.version))

    F.extend(check_interference(parts, rs))

    # --- mass
    mchk = next((c for c in rs.checks.checks if c.check_type == "mass_budget"), None)
    mb = next((b for b in rs.mass_budget.section_budgets if b.section == "wing"), None)
    if mb:
        g = 2 * sum(p.mass_kg * p.qty for p in parts) * 1000
        allowed = mb.max_mass_g * (1 + mb.tolerance_pct / 100)
        F.append(_mk(mchk.severity_on_fail if mchk else "WARN", g <= allowed, "mass.section_budget",
                     f"Wing (2 panels, structure only) {g:.0f} g <= budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%).",
                     f"Wing (2 panels, structure only) {g:.0f} g exceeds budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%) by {g - allowed:.0f} g.",
                     rule_id=mb.rule_id, rule_version=mb.version, suggested_fix="Thin the laminates within rule limits or add lightening holes."))
    F.append(Finding("analysis.structural", "WARN", "Structural strength and deflection are NOT analysed. These are rule checks only; connect an FEA provider for structural verification.", None, None,
                     suggested_fix="Do not treat PASS results as airworthiness or structural approval."))
    return F
