"""Injection gating and flow, clamp force / press; bead-foam fill guns and wall checks. Mesh in mm. Deterministic.

Injection (MLD-INJ-001 + MLD-MAT-*):
* Flow length = straight-line distance from a gate to the farthest surface point it fills (each point fills from its nearest
  gate). It is a LOWER BOUND of the real flow path; no flow simulation is run.
* Gate count N = the smallest N (up to max_gates_count) for which every gate's flow length / nominal wall <= the material's
  max_flow_length_ratio. N = 1: the thickest wall within gate_search_radius_ratio x part length of the centroid, on the gate
  side. N > 1: gates at the centres of N equal segments of the part's longest axis (sequential valve gates), each snapped to the
  nearest surface point on the gate side.
* Weld lines: where the fronts of two neighbouring gates meet (half-way between them) and behind every through hole.
* Clamp force [N] = projected area [mm2] x cavity pressure [MPa] x cavities x clamp_safety_factor; tonnes = N / 9806.65.
* Shot weight = cavities x part mass x (1 + runner allowance).
"""
from __future__ import annotations

import math

import numpy as np

from dronecad.dfm.geometry import AXES, GeoConfig, axis_first_hits, first_hits, frame, stratified_points

from .parting import perp_axes

TONNE_N = 9806.65


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def nominal_wall(geo: dict) -> float | None:
    if geo["plate"]["is_plate"]:
        return float(geo["plate"]["thickness_mm"])
    if geo["tube"]["is_tube"]:
        return float(geo["tube"]["wall_mm"])
    return geo["wall"].get("median_mm")


def _surface_points(mesh, n=2000):
    """Vertices (the convex-hull vertices on big meshes: they hold every extreme point) + area-stratified samples."""
    pts, idx = stratified_points(mesh, n)
    V = np.asarray(mesh.vertices, float)
    if len(V) > 20000:
        try:
            V = np.asarray(mesh.convex_hull.vertices, float)
        except Exception:  # noqa: BLE001
            V = V[:: max(1, len(V) // 20000)]
    return np.vstack([V, pts]), np.concatenate([-np.ones(len(V), int), idx])


def gate_candidates(mesh, part: dict, gate_side: str, n=1500):
    """Surface sample points on faces of the gate half that face away from the part along the pull (where a gate can enter)."""
    pts, idx = stratified_points(mesh, n)
    h, e = part["_h"], part["_e"]
    want = -e if gate_side == "cavity" else e
    d = AXES[part["axis"]]
    nd = mesh.face_normals[idx] @ d
    ok = (h[idx] == want) & (want * nd > math.sin(math.radians(5)))
    if not ok.any():
        ok = h[idx] == want
    if not ok.any():
        ok = np.ones(len(idx), bool)
    return pts[ok], idx[ok]


def _local_thickness(mesh, pts, idx):
    scale = float(np.linalg.norm(mesh.extents)) or 1.0
    t = first_hits(pts, -mesh.face_normals[idx], mesh.triangles, scale * 1e-7, GeoConfig().chunk_elems)
    return np.where(np.isfinite(t), t, 0.0)


def place_gates(mesh, part: dict, n: int, rules, cand, cidx) -> list[dict]:
    axes, ext, _ = frame(mesh)
    k = int(np.argmax(ext))
    a = axes[k]
    proj = mesh.vertices @ a
    lo, L = float(proj.min()), float(proj.max() - proj.min())
    cen = np.asarray(mesh.centroid if mesh.is_watertight else mesh.bounds.mean(0), float)
    gates = []
    if n == 1:
        dist = np.linalg.norm(cand - cen, axis=1)
        near = dist <= dist.min() + rules.injection.gate_search_radius_ratio * L
        ids = np.nonzero(near)[0]
        if len(ids) > 300:
            ids = ids[np.argsort(dist[ids], kind="stable")[:300]]
        th = _local_thickness(mesh, cand[ids], cidx[ids])
        order = np.lexsort((ids, np.round(dist[ids], 6), -np.round(th, 6)))
        j = ids[order[0]]
        gates.append({"id": "G1", "location_mm": [_r(v, 2) for v in cand[j]], "local_wall_mm": _r(th[order[0]], 3),
                      "placement": "thickest wall near the centroid"})
        return gates
    for i in range(n):
        s = lo + (i + 0.5) * L / n
        target = cen + (s - float(cen @ a)) * a
        dist = np.linalg.norm(cand - target, axis=1)
        j = int(np.lexsort((np.arange(len(dist)), np.round(dist, 6)))[0])
        gates.append({"id": f"G{i + 1}", "location_mm": [_r(v, 2) for v in cand[j]], "segment_centre_mm": [_r(v, 2) for v in target],
                      "placement": f"centre of segment {i + 1}/{n} along the part's long axis (valve gate)"})
    return gates


def flow_lengths(mesh, gates: list[dict], pts=None) -> tuple[list[float], np.ndarray]:
    if pts is None:
        pts, _ = _surface_points(mesh)
    G = np.array([g["location_mm"] for g in gates], float)
    D = np.linalg.norm(pts[:, None, :] - G[None, :, :], axis=2)
    nearest = np.argmin(D, axis=1)
    dmin = D[np.arange(len(pts)), nearest]
    per = [float(dmin[nearest == i].max()) if (nearest == i).any() else 0.0 for i in range(len(gates))]
    return per, nearest


def injection(mesh, part: dict, geo: dict, rules, mat_rule, density_kg_m3: float, area_mm2: float) -> dict:
    I = rules.injection
    t = nominal_wall(geo)
    findings = []
    out = {"rule_id": I.rule_id, "rule_version": I.version, "material_rule_id": mat_rule.rule_id if mat_rule else None,
           "nominal_wall_mm": _r(t, 3), "max_flow_length_ratio": mat_rule.max_flow_length_ratio if mat_rule else None}
    cand, cidx = gate_candidates(mesh, part, I.gate_side)
    pts, _ = _surface_points(mesh)
    limit = mat_rule.max_flow_length_ratio if mat_rule else None
    chosen = None
    tried = []
    for n in range(1, I.max_gates_count + 1):
        gates = place_gates(mesh, part, n, rules, cand, cidx)
        per, nearest = flow_lengths(mesh, gates, pts)
        worst = max(per) / t if t else None
        tried.append({"gates": n, "max_flow_length_mm": _r(max(per), 1), "max_ratio": _r(worst, 1)})
        chosen = (n, gates, per, nearest)
        if limit is None or t is None or worst <= limit + 1e-9:
            break
    n, gates, per, nearest = chosen
    for g, fl in zip(gates, per):
        g["flow_length_mm"] = _r(fl, 1)
        g["flow_ratio"] = _r(fl / t, 1) if t else None
        g["within_limit"] = None if (limit is None or not t) else bool(fl / t <= limit + 1e-9)
    worst = max(per) / t if t else None
    if t is None:
        findings.append(("mould.flow", "WARN", "Nominal wall unknown (open mesh?), so the flow-length ratio cannot be checked.", I,
                         "Repair the mesh and re-run.", None))
    elif limit is not None and worst > limit + 1e-9:
        findings.append(("mould.flow", "FAIL", f"Even {n} gates leave a flow length / wall of {worst:.0f}:1, above the {limit:g}:1 limit of "
                         f"{mat_rule.material} ({mat_rule.rule_id}).", mat_rule,
                         "Thicken the wall, split the part, or use more / cascaded valve gates (raise max_gates_count only with a flow study).",
                         gates[int(np.argmax(per))]["location_mm"]))
    elif limit is None:
        findings.append(("mould.flow", "WARN", f"{n} gate(s), worst flow length / wall {worst:.0f}:1, but there is no flow-length limit for "
                         "this material (no moulding material rule).", I, "Add the material to moulding.yaml or choose a listed material.", None))
    else:
        findings.append(("mould.flow", "PASS", f"{n} gate(s): worst flow length / wall {worst:.0f}:1 <= {limit:g}:1 ({mat_rule.rule_id}).",
                         mat_rule, "", None))
    welds = []
    if n > 1:
        axes, ext, _ = frame(mesh)
        a = axes[int(np.argmax(ext))]
        for i in range(n - 1):
            p = (np.array(gates[i]["location_mm"]) + np.array(gates[i + 1]["location_mm"])) / 2
            welds.append({"id": f"W{len(welds) + 1}", "kind": "gate_to_gate", "location_mm": [_r(v, 1) for v in p],
                          "between": [gates[i]["id"], gates[i + 1]["id"]], "front_normal": [_r(v, 4) for v in a]})
    holes = {so["id"] for so in part["shut_offs"] if so["kind"] == "through_hole_shut_off"}
    for L in part["loops"]:
        if L["id"] not in holes:
            continue
        c = np.array(L["centre_mm"], float)
        G = np.array([g["location_mm"] for g in gates], float)
        gi = int(np.argmin(np.linalg.norm(G - c, axis=1)))
        v = c - G[gi]
        iu, iv = perp_axes(part["axis"])
        v[[i for i in range(3) if i not in (iu, iv)][0]] = 0.0
        nv = np.linalg.norm(v)
        bb = L["bbox_mm"]
        rad = max(bb[3 + iu] - bb[iu], bb[3 + iv] - bb[iv]) / 2
        p = c + (v / nv * rad if nv > 1e-9 else np.zeros(3))
        welds.append({"id": f"W{len(welds) + 1}", "kind": "behind_hole", "location_mm": [_r(x, 1) for x in p], "between": [gates[gi]["id"]],
                      "hole": L["id"]})
    for w in welds:
        findings.append(("mould.weld_line", "WARN", f"Weld line expected at {w['location_mm']} mm ({'flow fronts of ' + ' and '.join(w['between']) + ' meet' if w['kind'] == 'gate_to_gate' else 'flow splits around hole ' + w['hole']}).",
                         I, "Keep weld lines away from loaded / cosmetic areas: move gates, add a flow leader, or vent there; confirm with a flow study.",
                         w["location_mm"]))
    vol_cm3 = float(mesh.volume) / 1000 if mesh.is_watertight else None
    part_g = vol_cm3 * density_kg_m3 / 1000 if vol_cm3 is not None else None
    out.update({"gates": gates, "gate_count": n, "gate_side": I.gate_side, "tried": tried, "worst_flow_ratio": _r(worst, 1),
                "weld_lines": welds, "fill_volume_cm3": _r(vol_cm3, 3), "part_mass_g": _r(part_g, 2),
                "projected_area_mm2": _r(area_mm2, 1), "cavity_pressure_mpa": I.cavity_pressure_mpa,
                "clamp_safety_factor": I.clamp_safety_factor, "runner_allowance_pct": I.runner_allowance_pct,
                "flow_method": "straight-line distance from the nearest gate (lower bound of the real flow path); no flow simulation"})
    return out, findings


def clamp_force_n(area_mm2: float, pressure_mpa: float, cavities: int, safety: float) -> float:
    return area_mm2 * pressure_mpa * cavities * safety


def shot_weight_g(part_g: float, cavities: int, runner_pct: float) -> float:
    return part_g * cavities * (1 + runner_pct / 100)


def pick_press(rules, force_n: float, shot_g: float, mould_lwh: tuple[float, float, float]):
    """Smallest press (by clamp force, then id) with enough clamp, shot capacity and tie-bar / height clearance."""
    I = rules.injection
    L, W, H = mould_lwh
    lw = sorted([L, W])
    rej = []
    for p in sorted(rules.presses, key=lambda p: (p.clamp_force_n, p.id)):
        tb = sorted(p.tie_bar_spacing_mm)
        why = []
        if p.clamp_force_n < force_n - 1e-6:
            why.append(f"clamp {p.clamp_force_n / TONNE_N:.0f} t < {force_n / TONNE_N:.1f} t")
        if shot_g > p.max_shot_weight_g * I.max_shot_usage_pct / 100 + 1e-9:
            why.append(f"shot {shot_g:.0f} g > {I.max_shot_usage_pct:g}% of {p.max_shot_weight_g:g} g")
        if lw[0] > tb[0] or lw[1] > tb[1]:
            why.append(f"mould {L:.0f} x {W:.0f} mm does not pass the tie bars {tb[0]:g} x {tb[1]:g} mm")
        if H > p.max_mould_height_mm:
            why.append(f"mould height {H:.0f} mm > {p.max_mould_height_mm:g} mm")
        if not why:
            return p, rej
        rej.append({"press": p.id, "rule_id": p.rule_id, "reasons": why})
    return None, rej


# ------------------------------------------------------------------ bead foam
def foam(mesh, part: dict, geo: dict, rules, outline) -> tuple[dict, list]:
    Fm = rules.foam
    w = geo["wall"]
    findings = []
    thin = geo["plate"]["thickness_mm"] if geo["plate"]["is_plate"] else w.get("p10_mm")
    thick = geo["plate"]["thickness_mm"] if geo["plate"]["is_plate"] else w.get("p90_mm")
    minw = Fm.min_wall_mm
    if thin is None:
        findings.append(("mould.foam_wall", "WARN", "Wall thickness unknown (open mesh?).", Fm, "Repair the mesh and re-run.", None))
    elif thin < minw - 1e-9:
        findings.append(("mould.foam_wall", "FAIL", f"Wall {thin:g} mm (10th percentile) is below the bead-foam minimum {minw:g} mm "
                         f"({Fm.min_bead_layers_count} bead layers x {Fm.bead_diameter_mm:g} mm, {Fm.rule_id}).", Fm,
                         f"Thicken to >= {minw:g} mm or use smaller beads (supplier data).", w.get("min_location_mm")))
    elif w.get("min_mm") is not None and w["min_mm"] < minw - 1e-9:
        findings.append(("mould.foam_wall", "WARN", f"Local thin spot {w['min_mm']:g} mm below {minw:g} mm (90% of the surface is thicker): "
                         "poor fill there.", Fm, "Blunt the edge or accept a trimmed edge.", w.get("min_location_mm")))
    if thick is not None and thick > Fm.max_thickness_mm + 1e-9:
        findings.append(("mould.foam_fusion", "WARN", f"Section {thick:g} mm (90th percentile) is thicker than {Fm.max_thickness_mm:g} mm: risk "
                         f"of poor bead fusion in the core and long cooling ({Fm.rule_id}).", Fm,
                         "Core out the section (pockets / ribs) or accept a longer cycle; confirm with the moulder.", None))
    ratio = (w["p90_mm"] / w["p10_mm"]) if (w.get("p10_mm") and w.get("p90_mm") and not geo["plate"]["is_plate"]) else 1.0
    if ratio > Fm.max_wall_variation_ratio + 1e-9:
        findings.append(("mould.foam_uniformity", "WARN", f"Wall varies {ratio:.2f}:1 (90th/10th percentile), above {Fm.max_wall_variation_ratio:g}:1: "
                         "uneven density and shrink.", Fm, "Make the wall more uniform.", None))
    # fill guns on a grid over the shadow, entering from the cavity half along the pull axis
    axis = part["axis"]
    iu, iv = perp_axes(axis)
    k = "xyz".index(axis)
    guns = []
    if not outline.is_empty:
        s = Fm.fill_gun_spacing_mm
        x0, y0, x1, y1 = outline.bounds
        inner = outline.buffer(-s / 4)
        from shapely.geometry import Point
        us = np.arange(x0 + s / 2, x1, s) if x1 - x0 > s else np.array([(x0 + x1) / 2])
        vs = np.arange(y0 + s / 2, y1, s) if y1 - y0 > s else np.array([(y0 + y1) / 2])
        pts2 = [(u, v) for v in vs for u in us if (inner if not inner.is_empty else outline).contains(Point(u, v))]
        if not pts2:
            rp = outline.representative_point()
            pts2 = [(rp.x, rp.y)]
        cav = -part["_e"]
        top = float((mesh.vertices[:, k]).max() if cav > 0 else (mesh.vertices[:, k]).min())
        scale = float(np.linalg.norm(mesh.extents)) or 1.0
        for i, (u, v) in enumerate(pts2[:200]):
            o = np.zeros(3)
            o[iu], o[iv], o[k] = u, v, top + cav * scale
            hit = axis_first_hits(o[None, :], k, -float(cav), mesh.triangles, 0.0, GeoConfig().chunk_elems)[0]
            p = o.copy()
            if np.isfinite(hit):
                p[k] = o[k] - cav * hit
            else:
                p[k] = top
            guns.append({"id": f"F{i + 1}", "location_mm": [_r(c, 1) for c in p], "direction": f"{'-' if cav > 0 else '+'}{axis}"})
    ext = sorted(((mesh.bounds[1] - mesh.bounds[0])[i], "xyz"[i]) for i in range(3))
    hints = [(f"{len(guns)} fill gun(s) on a {Fm.fill_gun_spacing_mm:g} mm grid over the projected area, entering from the cavity "
                f"(fixed) half against the pull axis ({Fm.rule_id}).")]
    if ext[0][1] != axis:
        hints.append(f"The pull axis {axis.upper()} is not the part's thinnest direction ({ext[0][1].upper()}, {ext[0][0]:.0f} mm): steam and fill "
                     "paths are shorter and the tool is flatter with the steam chest opening along the thin direction; check undercuts first.")
    else:
        hints.append(f"Pull axis {axis.upper()} is the thinnest direction: short steam paths through the part, flat steam chest.")
    hints.append("Place steam vents (core vents) evenly on both halves, denser in thick sections; vent layout is the toolmaker's design.")
    return {"rule_id": Fm.rule_id, "rule_version": Fm.version, "min_wall_mm": minw, "max_thickness_mm": Fm.max_thickness_mm,
            "wall_p10_mm": thin, "wall_p90_mm": thick, "wall_variation_ratio": _r(ratio, 2), "fill_guns": guns,
            "orientation_hints": hints}, findings
