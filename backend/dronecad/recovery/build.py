"""Recovery bay shell and hatch, in a LOCAL frame and moved to the aircraft frame (mm).

Local frame: origin = centre of the hatch plane, +Z = deployment direction (out of the aircraft), bay extends to -Z. The bay is a closed tube
(bore = packed parachute + radial clearance) with a flange ring on which the hatch sits; the hatch is a disc with a plug lip that locates in
the bore and holes / pockets for the latch. Rim ledge, fit clearance and latch data come from the CANOPY rules (CNP-RIM-001, CNP-CAN-001,
CNP-LAT-*) when `hatch.use_canopy_rules` and canopy.yaml exist, else from RCV-HAT-001 (the rule id used is always recorded).
"""
from __future__ import annotations

import math

import cadquery as cq
import numpy as np

from dronecad.generate import geom
from dronecad.generate.design import solid_mass
from dronecad.generate.model import Feature
from dronecad.mounts.build import to_world
from dronecad.mounts.inputs import r1, rl
from dronecad.mounts.request import _basis

from . import RecoveryError

AXES = {"up": (0, 0, 1), "down": (0, 0, -1), "forward": (-1, 0, 0), "aft": (1, 0, 0), "port": (0, -1, 0), "starboard": (0, 1, 0)}


def hatch_params(rs, latch_type: str | None):
    rf = rs.recovery
    h = rf.hatch
    cn = rs.canopy if (h.use_canopy_rules and rs.canopy is not None) else None
    if cn is not None:
        src = {"ledge_width_mm": cn.rim.ledge_width_mm, "ledge_depth_mm": cn.rim.ledge_depth_mm, "fit_clearance_mm": cn.canopy.fit_clearance_mm, "corner_radius_mm": cn.opening.corner_radius_mm,
               "rule_ids": [cn.rim.rule_id, cn.canopy.rule_id, cn.opening.rule_id]}
    else:
        src = {"ledge_width_mm": h.ledge_width_mm, "ledge_depth_mm": h.ledge_depth_mm, "fit_clearance_mm": h.fit_clearance_mm, "corner_radius_mm": h.corner_radius_mm, "rule_ids": [h.rule_id]}
    lt = latch_type or h.default_latch_type
    latch = cn.latch(lt) if cn is not None else None
    if latch is not None and not latch.enabled:
        raise RecoveryError("RECOVERY_LATCH_DISABLED", f"Latch type '{lt}' is switched off in canopy.yaml ({latch.rule_id}).", f"Use one of: {', '.join(cn.enabled_latch_types())}.")
    if latch is not None:
        L = {"type": lt, "rule_id": latch.rule_id, "hardware_mass_g": latch.hardware_mass_g, "fastener": latch.fastener, "count": latch.fastener_count, "magnet_diameter_mm": latch.magnet_diameter_mm,
             "magnet_count": latch.magnet_count, "peg_diameter_mm": latch.peg_diameter_mm, "pocket_clearance_mm": latch.pocket_clearance_mm}
    else:
        L = {"type": lt, "rule_id": h.rule_id, "hardware_mass_g": None, "fastener": h.fallback_fastener_id if lt == "screws" else None, "count": h.fallback_fastener_count if lt == "screws" else None,
             "magnet_diameter_mm": None, "magnet_count": None, "peg_diameter_mm": None, "pocket_clearance_mm": None}
    return src, L


def build(req: dict, rs, proc) -> dict:
    rf = rs.recovery
    bay, h = rf.bay, rf.hatch
    par = req["parachute"]
    mat = rs.material(req["material_id"])
    src, L = hatch_params(rs, req["latch_type"])
    contrib, findings, feats_h, feats_b, hardware = [], [], [], [], []
    wall = max(bay.bay_wall_mm, proc.min_wall_thickness_mm)
    contrib.append({"what": f"bay wall {wall:g} mm = max(bay wall {bay.bay_wall_mm:g}, printed minimum wall {proc.min_wall_thickness_mm:g}) mm", "rule_id": bay.rule_id, "mm": r1(wall)})
    Do = par["packed_diameter_mm"] + h.opening_margin_mm
    Rin = max(par["packed_diameter_mm"] / 2 + bay.pack_radial_clearance_mm, Do / 2)
    contrib.append({"what": f"hatch opening diameter {Do:g} mm = packed {par['packed_diameter_mm']:g} + margin {h.opening_margin_mm:g} mm", "rule_id": h.rule_id, "mm": r1(Do)})
    contrib.append({"what": f"bay bore {2 * Rin:g} mm = max(packed {par['packed_diameter_mm']:g} + 2 x radial clearance {bay.pack_radial_clearance_mm:g}, opening) mm", "rule_id": bay.rule_id, "mm": r1(2 * Rin)})
    Lb = par["packed_length_mm"] + bay.pack_length_clearance_mm
    contrib.append({"what": f"bay length {Lb:g} mm = packed length {par['packed_length_mm']:g} + {bay.pack_length_clearance_mm:g} mm", "rule_id": bay.rule_id, "mm": r1(Lb)})
    # ---- latch geometry sizing
    holes = []                                        # (kind, radius, depth/through)
    lt = L["type"]
    fast_h_r = 0.0
    if lt == "screws":
        f = rs.fastener(L["fastener"])
        fast_h_r = f.thread_diameter_mm / 2 + proc.hole_clearance_mm
    elif lt == "magnet_pin":
        fast_h_r = (L["magnet_diameter_mm"] + 2 * L["pocket_clearance_mm"]) / 2
    ring_w = max(src["ledge_width_mm"], 2 * fast_h_r + 2 * proc.min_wall_thickness_mm) if lt in ("screws", "magnet_pin") else src["ledge_width_mm"]
    contrib.append({"what": f"flange / hatch ring width {ring_w:g} mm = max(ledge {src['ledge_width_mm']:g}, latch hole + 2 walls) mm", "rule_id": src["rule_ids"][0], "mm": r1(ring_w)})
    Rf = Rin + wall + ring_w
    t_h = max(h.hatch_thickness_mm, proc.min_wall_thickness_mm)
    contrib.append({"what": f"hatch thickness {t_h:g} mm = max(RCV-HAT-001 {h.hatch_thickness_mm:g}, printed wall {proc.min_wall_thickness_mm:g}) mm", "rule_id": h.rule_id, "mm": r1(t_h)})
    ld = src["ledge_depth_mm"]
    fit = src["fit_clearance_mm"]
    # ---- bay shell (z from -Lb-wall to 0)
    Rt = Rin + wall
    shell = cq.Solid.makeCylinder(Rt, Lb + wall, cq.Vector(0, 0, -(Lb + wall)))
    flange = cq.Solid.makeCylinder(Rf, ld + wall, cq.Vector(0, 0, -(ld + wall)))
    shell = shell.fuse(flange).clean()
    shell = shell.cut(cq.Solid.makeCylinder(Rin, Lb + 1.0, cq.Vector(0, 0, -Lb)))
    r_hole = (Rin + wall + Rf) / 2 if lt in ("screws", "magnet_pin") else 0
    n = L["count"] if lt == "screws" else (L["magnet_count"] if lt == "magnet_pin" else 0)
    n = int(n or 0)
    ang = [2 * math.pi * k / n for k in range(n)] if n else []
    hatch = cq.Solid.makeCylinder(Rf, t_h, cq.Vector(0, 0, 0))
    plug = cq.Solid.makeCylinder(Rin - fit, ld, cq.Vector(0, 0, -ld))
    hatch = hatch.fuse(plug).clean()
    if n:
        hole_pitch = 2 * r_hole * math.sin(math.pi / n) if n > 1 else 1e9
        ed = next((e for e in rs.joints.edge_distance_rules if e.material == req["material_id"]), None)
        need_sp = (ed.min_spacing_diameters if ed else 3.0) * 2 * fast_h_r
        if hole_pitch < need_sp:
            findings.append({"check": "hatch.latch_spacing", "status": "FAIL", "rule_id": src["rule_ids"][0], "rule_version": None,
                             "message": f"{n} latch positions on a {2 * r_hole:g} mm circle are {hole_pitch:.1f} mm apart; {need_sp:.1f} mm is the minimum spacing.", "suggested_fix": "Use fewer latch points or a larger parachute pack.", "details": {}})
        for a in ang:
            x, y = r_hole * math.cos(a), r_hole * math.sin(a)
            if lt == "screws":
                hatch = hatch.cut(cq.Solid.makeCylinder(fast_h_r, t_h + ld + 1.0, cq.Vector(x, y, -ld - 0.5)))
                shell = shell.cut(cq.Solid.makeCylinder(fast_h_r, ld + wall + 1.0, cq.Vector(x, y, -ld - wall - 0.5)))
                feats_h.append(Feature("latch_hole", L["rule_id"], 1, {"diameter_mm": r1(2 * fast_h_r), "fastener": L["fastener"]}, [r1(x), r1(y), 0.0]))
            else:
                pk = cq.Solid.makeCylinder(fast_h_r, min(t_h - proc.min_wall_thickness_mm * 0.5, t_h * 0.6), cq.Vector(x, y, 0))
                hatch = hatch.cut(pk)
                shell = shell.cut(cq.Solid.makeCylinder(fast_h_r, ld, cq.Vector(x, y, -ld)))
                feats_h.append(Feature("magnet_pocket", L["rule_id"], 1, {"diameter_mm": r1(2 * fast_h_r)}, [r1(x), r1(y), 0.0]))
    if lt not in ("screws", "magnet_pin"):
        findings.append({"check": "hatch.latch", "status": "WARN", "rule_id": L["rule_id"], "rule_version": None,
                         "message": f"Latch type '{lt}': its hardware mass and rule are listed but no latch geometry is generated for this type.", "suggested_fix": "Add the latch features in CAD, or choose screws or magnet_pin.", "details": {"latch_type": lt}})
    feats_h += [Feature("plug_lip", src["rule_ids"][0], 1, {"radius_mm": r1(Rin - fit), "depth_mm": ld, "fit_clearance_mm": fit}, [0.0, 0.0, r1(-ld / 2)]),
                Feature("hatch_disc", h.rule_id, h.version, {"radius_mm": r1(Rf), "thickness_mm": r1(t_h)}, [0.0, 0.0, r1(t_h / 2)])]
    feats_b += [Feature("bay_tube", bay.rule_id, bay.version, {"bore_diameter_mm": r1(2 * Rin), "wall_mm": r1(wall), "length_mm": r1(Lb)}, [0.0, 0.0, r1(-Lb / 2)]),
                Feature("flange", src["rule_ids"][0], 1, {"radius_mm": r1(Rf), "depth_mm": r1(ld + wall)}, [0.0, 0.0, r1(-(ld + wall) / 2)])]
    # ---- hardware
    if lt == "screws":
        f = rs.fastener(L["fastener"])
        hardware.append({"name": f"{f.standard} {f.id}", "qty": n, "mass_g_each": f.mass_g, "rule_id": f.rule_id, "note": "hatch retention screw into the flange (insert or tapped, engineers' choice)", "role": "screw"})
    elif lt == "magnet_pin":
        hardware.append({"name": f"Magnet {L['magnet_diameter_mm']:g} mm (pull force is the engineers' value)", "qty": n * 2, "mass_g_each": None, "rule_id": L["rule_id"], "note": "magnets in hatch and flange pockets", "role": "magnet"})
    if L["hardware_mass_g"]:
        hardware.append({"name": f"Latch hardware set '{lt}' (rule total)", "qty": 1, "mass_g_each": L["hardware_mass_g"], "rule_id": L["rule_id"], "note": "total latch hardware mass from the canopy rule; replaces the per-item mass above", "role": "latch_set"})
        for hw in hardware[:-1]:
            hw["mass_g_each"] = 0.0 if hw["mass_g_each"] is not None else None
    # ---- world
    dir_ = req["direction"]
    z = np.asarray(AXES[dir_], float)
    x, y, z = _basis(z, req.get("x_hint"))
    o = np.asarray(req["position_mm"], float)
    out = {}
    for name, shp, feats in (("hatch", hatch, feats_h), ("bay", shell, feats_b)):
        shp = geom.largest_solid(shp)
        w = to_world(shp, o, x, z)
        m, note = solid_mass(w, mat)
        out[name] = {"shape_local": shp, "shape": w, "mass_kg": m, "mass_note": note, "features": feats}
    return {"parts": out, "frame": (x, y, z, o), "contributions": contrib, "findings": findings, "hardware": hardware, "latch": L, "src": src,
            "dims": {"opening_diameter_mm": r1(Do), "bore_diameter_mm": r1(2 * Rin), "bay_length_mm": r1(Lb), "flange_radius_mm": r1(Rf), "hatch_thickness_mm": r1(t_h), "wall_mm": r1(wall), "latch_circle_radius_mm": r1(r_hole)}}
