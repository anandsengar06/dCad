"""Jig and fixture definitions and the parametric fixture CAD that can be generated robustly from the part geometry.

Generated (WI-FIX-CRADLE / WI-FIX-FUS): a saddle cradle - N flat saddles, each cut to the lower envelope of the parts' section at a
span (wing) or length (fuselage) station, lowered by the liner clearance (vertical offset), standing in slots of a flat base plate
with two locating-pin holes. Because the saddles copy the aircraft-frame geometry, the base plate top face (datum A) is a horizontal
plane of the aircraft frame and the part sits at its design incidence and dihedral. Output: one DXF flat pattern per saddle (CUT /
REF / ENGRAVE layers, kerf compensated like export/dxf.py), the base plate DXF and one STEP of the whole cradle.
Generated (WI-FIX-DRILL): a drilling template strip for quick-release / pin holes in a spar tube (end stop + holes).
Everything else (tail alignment, master jig, hinge alignment, test stand) is a DEFINITION ONLY: purpose, datums with aircraft-frame
coordinates, clamp points, material suggestion and quantity - marked as such. Nothing here changes the part geometry."""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Optional

import numpy as np

from .sequence import fixtures_in_loop

STATION_FIXTURE = {"wing_right": "FX-WR-CRADLE", "wing_left": "FX-WL-CRADLE", "fuselage": "FX-FUS-CLAMP", "tail": "FX-TAIL-ALIGN",
                   "final": "FX-FAS-MASTER", "test": "FX-TEST"}
EXCLUDE_FROM_PROFILE = {"component", "control_horn", "horn_pushrod"}


def _r(v, n=2):
    return None if v is None else round(float(v), n)


# ------------------------------------------------------------------ section profiles
def section_envelopes(meshes: list, axis: str, at: float, samples: int) -> Optional[dict]:
    """Lower and upper envelope of the parts' section in the plane <axis> = at. Wing: axis 'y', u = x. Fuselage: axis 'x',
    u = y. Returns {u, lower, upper} (mm, aircraft frame) sampled at `samples` points between the section's ends, or None."""
    import trimesh
    n = np.array([0.0, 1.0, 0.0]) if axis == "y" else np.array([1.0, 0.0, 0.0])
    o = n * at
    ui = 0 if axis == "y" else 1
    segs = []
    for m in meshes:
        b = m.bounds
        k = 1 if axis == "y" else 0
        if not (b[0][k] - 1e-9 <= at <= b[1][k] + 1e-9):
            continue
        s = trimesh.intersections.mesh_plane(m, n, o)
        if len(s):
            segs.append(s)
    if not segs:
        return None
    S = np.concatenate(segs)
    P = np.stack([S[:, 0, ui], S[:, 0, 2]], 1)
    Q = np.stack([S[:, 1, ui], S[:, 1, 2]], 1)
    umin, umax = float(min(P[:, 0].min(), Q[:, 0].min())), float(max(P[:, 0].max(), Q[:, 0].max()))
    if umax - umin < 1e-6:
        return None
    eps = (umax - umin) * 1e-4
    us = np.linspace(umin + eps, umax - eps, samples)
    lo_u, hi_u = np.minimum(P[:, 0], Q[:, 0]), np.maximum(P[:, 0], Q[:, 0])
    du = Q[:, 0] - P[:, 0]
    lower = np.full(samples, np.inf)
    upper = np.full(samples, -np.inf)
    for i in range(0, samples, 64):                       # bounded memory: 64 sample columns at a time
        uu = us[i:i + 64][:, None]
        inside = (uu >= lo_u[None, :]) & (uu <= hi_u[None, :]) & (np.abs(du)[None, :] > 1e-12)
        t = np.where(np.abs(du) > 1e-12, (uu - P[None, :, 0]) / np.where(np.abs(du) > 1e-12, du, 1.0)[None, :], 0.0)
        z = P[None, :, 1] + t * (Q[None, :, 1] - P[None, :, 1])
        lower[i:i + 64] = np.where(inside, z, np.inf).min(1)
        upper[i:i + 64] = np.where(inside, z, -np.inf).max(1)
    ok = np.isfinite(lower) & np.isfinite(upper)
    if ok.sum() < 3:
        return None
    return {"u": us[ok], "lower": lower[ok], "upper": upper[ok], "u_min": umin, "u_max": umax}


def _stations(lo: float, hi: float, pcts: list[float], root_at_low: bool) -> list[tuple[float, float]]:
    root, tip = (lo, hi) if root_at_low else (hi, lo)
    return [(p, root + p / 100.0 * (tip - root)) for p in pcts]


def cradle_geometry(meshes: list, axis: str, rule, root_at_low: bool = True) -> Optional[dict]:
    """Saddle outlines (u, z), base plate (x, y) and datums for a cradle. None when no station cuts the geometry."""
    if not meshes:
        return None
    k = 1 if axis == "y" else 0
    lo = min(float(m.bounds[0][k]) for m in meshes)
    hi = max(float(m.bounds[1][k]) for m in meshes)
    saddles = []
    for pct, at in _stations(lo, hi, list(rule.stations_pct), root_at_low):
        env = section_envelopes(meshes, axis, at, rule.profile_samples_count)
        if env is None:
            continue
        top = env["lower"] - rule.liner_clearance_mm
        saddles.append({"station_pct": pct, "at_mm": at, "u": env["u"], "top": top, "upper": env["upper"], "lower": env["lower"]})
    if not saddles:
        return None
    zb = min(float(s["top"].min()) for s in saddles) - rule.saddle_min_height_mm
    t, tw, T = rule.saddle_thickness_mm, rule.tab_width_mm, rule.base_thickness_mm
    out_saddles = []
    for i, s in enumerate(saddles, 1):
        u, top = s["u"], s["top"]
        u0, u1 = float(u[0]) - rule.chord_margin_mm, float(u[-1]) + rule.chord_margin_mm
        w = u1 - u0
        tabs = [u0 + 0.25 * w - tw / 2, u0 + 0.75 * w - tw / 2]
        bottom = [(u0, zb)]
        for a in tabs:
            bottom += [(a, zb), (a, zb - T), (a + tw, zb - T), (a + tw, zb)]
        bottom += [(u1, zb), (u1, float(top[-1]))]
        prof = [(float(x), float(z)) for x, z in zip(u[::-1], top[::-1])]
        outline = bottom + prof + [(u0, float(top[0]))]
        ci = int(np.argmin(np.abs(u - (u[0] + 0.3 * (u[-1] - u[0])))))
        clamp_uz = (float(u[ci]), float(s["upper"][ci]))
        out_saddles.append({"no": i, "station_pct": s["station_pct"], "at_mm": _r(s["at_mm"], 3), "outline_uz": [(_r(a, 3), _r(b, 3)) for a, b in outline],
                            "profile_uz": [(_r(a, 3), _r(b, 3)) for a, b in zip(u, top)], "u_range_mm": [_r(u0, 3), _r(u1, 3)],
                            "tabs_u_mm": [_r(a, 3) for a in tabs], "clamp_uz": [_r(clamp_uz[0], 3), _r(clamp_uz[1], 3)],
                            "height_mm": _r(float(top.max()) - zb, 2)})
    st = [s["at_mm"] for s in out_saddles]
    umin = min(s["u_range_mm"][0] for s in out_saddles) - rule.base_margin_mm
    umax = max(s["u_range_mm"][1] for s in out_saddles) + rule.base_margin_mm
    smin, smax = min(st) - rule.base_margin_mm - t / 2, max(st) + rule.base_margin_mm + t / 2

    def xy(s_, u_):                    # (station coordinate, profile coordinate) -> aircraft (x, y)
        return (u_, s_) if axis == "y" else (s_, u_)
    rect = [xy(smin, umin), xy(smin, umax), xy(smax, umax), xy(smax, umin)]
    slots = []
    for s in out_saddles:
        for a in s["tabs_u_mm"]:
            c = [xy(s["at_mm"] - t / 2 - 0.1, a - 0.1), xy(s["at_mm"] + t / 2 + 0.1, a + tw + 0.1)]
            slots.append({"saddle": s["no"], "x_mm": sorted([_r(c[0][0], 3), _r(c[1][0], 3)]), "y_mm": sorted([_r(c[0][1], 3), _r(c[1][1], 3)])})
    inset = rule.base_margin_mm / 2
    holes = [{"datum": "B", "xy_mm": [_r(v, 3) for v in xy(smin + inset, umin + inset)], "diameter_mm": rule.locating_pin_diameter_mm},
             {"datum": "C", "xy_mm": [_r(v, 3) for v in xy(smax - inset, umax - inset)], "diameter_mm": rule.locating_pin_diameter_mm,
              "note": "slotted along the line B-C in practice (one round + one slotted pin)"}]
    xs = [p[0] for p in rect]
    ys = [p[1] for p in rect]
    return {"axis": axis, "z_base_mm": _r(zb, 3), "saddles": out_saddles,
            "base_plate": {"x_mm": [_r(min(xs), 3), _r(max(xs), 3)], "y_mm": [_r(min(ys), 3), _r(max(ys), 3)], "thickness_mm": T,
                           "top_z_mm": _r(zb, 3), "slots": slots, "holes": holes},
            "saddle_thickness_mm": t}


def mirror_cradle(g: dict) -> dict:
    """Port-side copy of a starboard wing cradle: y -> -y (identical saddle flat patterns, mirrored base plate)."""
    import copy
    m = copy.deepcopy(g)
    for s in m["saddles"]:
        s["at_mm"] = -s["at_mm"]
    bp = m["base_plate"]
    bp["y_mm"] = sorted([-bp["y_mm"][0], -bp["y_mm"][1]])
    for sl in bp["slots"]:
        sl["y_mm"] = sorted([-sl["y_mm"][0], -sl["y_mm"][1]])
    for h in bp["holes"]:
        h["xy_mm"] = [h["xy_mm"][0], -h["xy_mm"][1]]
    return m


# ------------------------------------------------------------------ files
class _fixed_dxf_meta:
    """ezdxf writes creation times and random GUIDs into the header; pin them so identical geometry gives identical bytes."""
    def __enter__(self):
        import ezdxf
        self.old = ezdxf.options.write_fixed_meta_data_for_testing
        ezdxf.options.write_fixed_meta_data_for_testing = True

    def __exit__(self, *a):
        import ezdxf
        ezdxf.options.write_fixed_meta_data_for_testing = self.old


def _dxf_doc():
    from dronecad.export.dxf import _doc
    return _doc()


def _norm_step(path: Path) -> None:
    """STEP headers carry a timestamp; pin it so identical geometry gives identical bytes (manifest hashes stay stable)."""
    t = path.read_text(errors="replace", encoding="utf-8")
    t = re.sub(r"(FILE_NAME\('[^']*',')[^']*(')", r"\g<1>2000-01-01T00:00:00\g<2>", t, count=1)
    t = re.sub(r"(Open CASCADE STEP translator \d+\.\d+ )\d+", r"\g<1>1", t)     # per-session export counter
    n = iter(range(1, 10 ** 9))
    t = re.sub(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('\d+'", lambda m: f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('{next(n)}'", t)
    path.write_text(t, encoding="utf-8")


def write_cradle_files(g: dict, out: Path, fid: str, kerf: float) -> list[dict]:
    """One DXF per saddle, the base plate DXF and the cradle STEP. Returns [{name, kind, sha256}]."""
    with _fixed_dxf_meta():
        return _write_cradle_files(g, out, fid, kerf)


def _write_cradle_files(g: dict, out: Path, fid: str, kerf: float) -> list[dict]:
    import cadquery as cq
    from shapely.geometry import Polygon
    from dronecad.export.dxf import write_flat_pattern
    out.mkdir(parents=True, exist_ok=True)
    files = []
    solids = []
    t = g["saddle_thickness_mm"]
    for s in g["saddles"]:
        name = f"{fid}-S{s['no']}.dxf"
        poly = Polygon(s["outline_uz"])
        if not poly.is_valid:
            poly = poly.buffer(0)
            if poly.geom_type != "Polygon":
                raise ValueError(f"saddle {s['no']} outline is not a simple polygon")
        write_flat_pattern(out / name, {"outline": [tuple(p) for p in list(poly.exterior.coords)[:-1]], "holes": [], "kerf_mm": kerf,
                                        "part_no": f"{fid}-S{s['no']} @{s['station_pct']:g}%"})
        files.append({"name": name, "kind": "dxf", "what": f"saddle {s['no']} flat pattern (station {s['station_pct']:g} %, {g['axis']} = {s['at_mm']:g} mm)"})
        wp = cq.Workplane("XZ" if g["axis"] == "y" else "YZ").polyline([tuple(p) for p in list(poly.exterior.coords)[:-1]]).close().extrude(t)
        sol = wp.val()
        bb = sol.BoundingBox()
        if g["axis"] == "y":
            sol = sol.translate(cq.Vector(0, s["at_mm"] - (bb.ymin + bb.ymax) / 2, 0))
        else:
            sol = sol.translate(cq.Vector(s["at_mm"] - (bb.xmin + bb.xmax) / 2, 0, 0))
        solids.append(sol)
    bp = g["base_plate"]
    doc = _dxf_doc()
    msp = doc.modelspace()
    x0, x1 = bp["x_mm"]
    y0, y1 = bp["y_mm"]
    k = kerf / 2
    msp.add_lwpolyline([(x0 - k, y0 - k), (x1 + k, y0 - k), (x1 + k, y1 + k), (x0 - k, y1 + k)], close=True, dxfattribs={"layer": "CUT"})
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "REF"})
    for sl in bp["slots"]:
        a, b = sl["x_mm"]
        c, d = sl["y_mm"]
        msp.add_lwpolyline([(a + k, c + k), (b - k, c + k), (b - k, d - k), (a + k, d - k)], close=True, dxfattribs={"layer": "CUT"})
    for h in bp["holes"]:
        msp.add_circle(tuple(h["xy_mm"]), h["diameter_mm"] / 2 - k, dxfattribs={"layer": "CUT"})
        tx = msp.add_text(f"DATUM {h['datum']}", height=4.0, dxfattribs={"layer": "ENGRAVE"})
        tx.set_placement((h["xy_mm"][0] + h["diameter_mm"], h["xy_mm"][1]))
    tx = msp.add_text(f"{fid} BASE - DATUM A = TOP FACE z {bp['top_z_mm']:g} mm (aircraft frame)", height=5.0, dxfattribs={"layer": "ENGRAVE"})
    tx.set_placement((x0 + 10, y0 + 10))
    name = f"{fid}-BASE.dxf"
    doc.saveas(out / name)
    files.append({"name": name, "kind": "dxf", "what": "base plate flat pattern (aircraft-frame x / y, slots and datum holes)"})
    T = bp["thickness_mm"]
    plate = cq.Workplane("XY", origin=(0, 0, bp["top_z_mm"] - T)).center((x0 + x1) / 2, (y0 + y1) / 2).rect(x1 - x0, y1 - y0).extrude(T)
    for sl in bp["slots"]:
        a, b = sl["x_mm"]
        c, d = sl["y_mm"]
        plate = plate.cut(cq.Workplane("XY", origin=(0, 0, bp["top_z_mm"] - T - 1)).center((a + b) / 2, (c + d) / 2).rect(b - a, d - c).extrude(T + 2))
    for h in bp["holes"]:
        plate = plate.cut(cq.Workplane("XY", origin=(0, 0, bp["top_z_mm"] - T - 1)).center(*h["xy_mm"]).circle(h["diameter_mm"] / 2).extrude(T + 2))
    name = f"{fid}.step"
    cq.exporters.export(cq.Workplane(obj=cq.Compound.makeCompound(solids + [plate.val()])), str(out / name), exportType="STEP")
    _norm_step(out / name)
    files.append({"name": name, "kind": "step", "what": "cradle assembly (saddles + base plate), aircraft frame, mm"})
    for f in files:
        f["sha256"] = hashlib.sha256((out / f["name"]).read_bytes()).hexdigest()
    return files


def write_drill_template(tpl: dict, out: Path, fid: str, kerf: float) -> list[dict]:
    out.mkdir(parents=True, exist_ok=True)
    doc = _dxf_doc()
    msp = doc.modelspace()
    k = kerf / 2
    s0, s1 = tpl["strip_s_mm"]
    w = tpl["width_mm"]
    msp.add_lwpolyline([(s0 - k, -k), (s1 + k, -k), (s1 + k, w + k), (s0 - k, w + k)], close=True, dxfattribs={"layer": "CUT"})
    msp.add_lwpolyline([(s0, 0), (s1, 0), (s1, w), (s0, w)], close=True, dxfattribs={"layer": "REF"})
    for h in tpl["holes"]:
        msp.add_circle((h["s_mm"], w / 2), h["diameter_mm"] / 2 - k, dxfattribs={"layer": "CUT"})
        tx = msp.add_text(f"{h['for']} {h['s_mm']:g}", height=3.0, dxfattribs={"layer": "ENGRAVE"})
        tx.set_placement((h["s_mm"] + h["diameter_mm"], w * 0.75))
    tx = msp.add_text(f"{fid} - END STOP AT 0 = TUBE ROOT END", height=3.5, dxfattribs={"layer": "ENGRAVE"})
    tx.set_placement((s0 + 2, 2))
    name = f"{fid}.dxf"
    with _fixed_dxf_meta():
        doc.saveas(out / name)
    return [{"name": name, "kind": "dxf", "what": "drilling template strip (s along the tube from its root end)",
             "sha256": hashlib.sha256((out / name).read_bytes()).hexdigest()}]


# ------------------------------------------------------------------ definitions
def _qty(station: Optional[dict], takt_s: Optional[float]) -> tuple[int, str]:
    if station is None:
        return 1, "one per line (no station work assigned)"
    par = (station.get("balance") or {}).get("parallel_stations") or 1
    clamp = station.get("max_fixture_clamp_s") or 0.0
    if not takt_s:
        return max(1, par), "takt unknown (no dfm_processes.yaml): one per parallel station; cure-driven count not computed"
    loop = fixtures_in_loop(clamp, takt_s)
    q = max(par, loop, 1)
    why = (f"max(parallel stations {par}, fixtures in the loop ceil({clamp / 60:g} min fixture-clamp time / {takt_s / 60:.2f} min takt) = {loop})"
           if clamp else f"parallel stations {par} (no adhesive cure in this station)")
    return q, why


def _bbox_of(parts) -> Optional[list]:
    bs = [p.bbox_mm for p in parts if p.bbox_mm]
    if not bs:
        return None
    return [_r(min(b[k] for b in bs), 2) for k in range(3)] + [_r(max(b[k + 3] for b in bs), 2) for k in range(3)]


def drill_templates(parts, hosts: dict, rs, rule) -> list[dict]:
    """One template per spar tube carrying quick-release or pin holes (hardware whose hosts include the spar)."""
    out = []
    spars = [p for p in parts if p.category == "spar" and p.bbox_mm]
    for sp in sorted(spars, key=lambda p: p.part_no):
        b = sp.bbox_mm
        ext = [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
        ax = int(np.argmax(ext))
        L = ext[ax]
        lo_end, hi_end = b[ax], b[ax + 3]
        root_low = abs(lo_end) <= abs(hi_end) if ax == 1 else True
        holes = []
        for h in parts:
            if h.category not in ("quick_release", "pin", "hinge_pin") or sp.part_no not in hosts.get(h.part_no, []) or not h.bbox_mm:
                continue
            c = h.centre[ax]
            s = (c - lo_end) if root_low else (hi_end - c)
            d = h.thread_diameter_mm(rs) or min(h.bbox_mm[k + 3] - h.bbox_mm[k] for k in range(3))
            holes.append({"for": h.part_no, "s_mm": _r(s, 2), "diameter_mm": _r(d + rule.drill_clearance_mm, 3),
                          "aircraft_mm": [_r(v, 2) for v in h.centre], "diameter_source": "fastener rule" if h.thread_diameter_mm(rs) else "bounding box (verify)"})
        if not holes:
            continue
        holes.sort(key=lambda x: (x["s_mm"], x["for"]))
        out.append({"spar": sp.part_no, "axis": "xyz"[ax], "length_mm": _r(L, 2), "root_end": "low" if root_low else "high",
                    "strip_s_mm": [-rule.end_stop_mm, _r(L, 2)], "width_mm": rule.strip_width_mm, "thickness_mm": rule.strip_thickness_mm,
                    "holes": holes})
    return out


def fixture_definitions(parts, stations: dict, hosts: dict, rs, w, takt_s: Optional[float], meshes: Optional[dict], mirrored_wing: bool,
                        balance: Optional[dict] = None) -> list[dict]:
    """All fixtures: id, kind, purpose, rule, datums (aircraft frame), clamp points, material, quantity (+ formula), generated or
    'definition only', and for generated ones the geometry (files are written by write_fixture_files)."""
    F = w.fixtures
    out: list[dict] = []
    by_zone: dict[str, list] = {}
    for p in parts:
        by_zone.setdefault(p.zone, []).append(p)

    def base(fid, kind, rule, station_id, purpose):
        q, why = _qty(stations.get(station_id), takt_s)
        return {"id": fid, "kind": kind, "rule_id": rule.rule_id, "rule_version": rule.version, "station": station_id, "purpose": purpose,
                "material": rule.material, "quantity": q, "quantity_basis": why, "generated": False, "datums": [], "clamp_points": [],
                "files": [], "geometry": None, "parts": []}

    for zone, side in (("wing_right", "starboard"), ("wing_left", "port")):
        if zone not in stations:
            continue
        rule = F.wing_cradle
        fx = base(STATION_FIXTURE[zone], "wing bonding / joining cradle", rule, zone,
                  f"Holds the {side} wing at its design incidence and dihedral (saddles copy the aircraft-frame lower surface) while the spar, "
                  "segments / cores / skins are joined and the bonds cure.")
        src = [p for p in by_zone.get(zone, []) if not p.hardware and p.category not in EXCLUDE_FROM_PROFILE]
        fx["parts"] = [p.part_no for p in src]
        geo = None
        if meshes is not None:
            ms = [meshes[p.part_no] for p in src if p.part_no in meshes]
            if ms:
                ys = [float(m.bounds[0][1]) for m in ms] + [float(m.bounds[1][1]) for m in ms]
                geo = cradle_geometry(ms, "y", rule, root_at_low=abs(min(ys)) <= abs(max(ys)))
            elif zone == "wing_left" and mirrored_wing and out and out[0].get("geometry"):
                geo = mirror_cradle(out[0]["geometry"])
                fx["mirror_of"] = out[0]["id"]
        _finish_cradle(fx, geo, "x")
        out.append(fx)
    if "fuselage" in stations:
        rule = F.fuselage_clamp
        fx = base("FX-FUS-CLAMP", "fuselage half-shell clamp", rule, "fuselage",
                  "Holds the lower fuselage shell on its datum while the internal parts are installed and the halves are joined; "
                  "padded straps or toggle clamps over the upper shell at the clamp points.")
        src = [p for p in by_zone.get("fuselage", []) if not p.hardware and p.category not in EXCLUDE_FROM_PROFILE]
        fx["parts"] = [p.part_no for p in src]
        geo = None
        if meshes is not None:
            ms = [meshes[p.part_no] for p in src if p.part_no in meshes]
            if ms:
                geo = cradle_geometry(ms, "x", rule, root_at_low=True)
        _finish_cradle(fx, geo, "y")
        out.append(fx)
    fus_bb = _bbox_of(by_zone.get("fuselage", []))
    if "tail" in stations:
        rule = F.tail_alignment
        fx = base("FX-TAIL-ALIGN", "tail alignment jig", rule, "tail",
                  "Holds the tail surfaces at their design incidence and the fin perpendicular to the fuselage datum while they are joined.")
        tb = _bbox_of(by_zone.get("tail", []))
        fx["parts"] = [p.part_no for p in by_zone.get("tail", [])]
        if fus_bb:
            fx["datums"].append({"datum": "A", "kind": "face", "what": "fuselage datum: underside plane", "z_mm": fus_bb[2], "x_range_mm": [fus_bb[0], fus_bb[3]]})
        if tb:
            fx["datums"].append({"datum": "B", "kind": "face", "what": "tail root / joint face (aft fuselage)", "x_mm": tb[0]})
            fx["clamp_points"] = [{"at_mm": [tb[0], tb[1], tb[5]], "what": "tail root, starboard"}, {"at_mm": [tb[0], tb[4], tb[5]], "what": "tail root, port"}]
        fx["definition_only"] = "Definition only: the jig needs the tail joint design (not generated)."
        out.append(fx)
    if "final" in stations:
        rule = F.tail_alignment
        fx = base("FX-FAS-MASTER", "master assembly jig", rule, "final",
                  "Holds the fuselage on its datum while the wings and tail are joined; wing incidence and dihedral come from the wing cradles "
                  "and the jig-drilled interface holes, not from the parts.")
        allb = _bbox_of(parts)
        if fus_bb:
            fx["datums"].append({"datum": "A", "kind": "face", "what": "fuselage datum: underside plane", "z_mm": fus_bb[2]})
            fx["datums"].append({"datum": "B", "kind": "point", "what": "nose datum", "at_mm": [fus_bb[0], 0.0, fus_bb[2]]})
        elif allb:
            fx["datums"].append({"datum": "A", "kind": "face", "what": "lowest point of the assembly", "z_mm": allb[2]})
        fx["definition_only"] = "Definition only: build from the fuselage clamp base plate plus wing cradles at their aircraft-frame positions."
        out.append(fx)
    pins = sorted([p for p in parts if p.category == "hinge_pin"], key=lambda p: p.part_no)
    for pn in pins:
        rule = F.hinge_alignment
        fx = base(f"FX-HINGE-{pn.part_no}", "control-surface hinge alignment", rule, pn.zone,
                  f"Keeps every hinge lug on one straight line while {pn.label or pn.name} is pushed through, and sets the hinge gap.")
        b = pn.bbox_mm
        if b:
            ext = [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
            ax = int(np.argmax(ext))
            c = list(pn.centre)
            e0, e1 = list(c), list(c)
            e0[ax], e1[ax] = b[ax], b[ax + 3]
            fx["datums"].append({"datum": "H", "kind": "axis", "what": "hinge line (pin axis)", "from_mm": [_r(v, 2) for v in e0], "to_mm": [_r(v, 2) for v in e1]})
        fx["parts"] = [pn.part_no] + sorted(hosts.get(pn.part_no, []))
        fx["definition_only"] = "Definition only: a ground rod and gap shims; no CAD needed."
        out.append(fx)
    for tpl in drill_templates(parts, hosts, rs, F.drill_template):
        rule = F.drill_template
        sp = next(p for p in parts if p.part_no == tpl["spar"])
        fx = base(f"FX-DRILL-{tpl['spar']}", "drilling template", rule, "kitting",
                  f"Drills the quick-release / pin holes in {sp.label or sp.name} at the design positions from its root end, so every tube is identical.")
        fx["quantity"], fx["quantity_basis"] = 1, "one per drilling station (cycle in seconds)"
        fx["datums"] = [{"datum": "A", "kind": "face", "what": "end stop = tube root end (s = 0)"},
                        {"datum": "B", "kind": "axis", "what": f"tube axis along {tpl['axis'].upper()} in the V-block"}]
        fx["geometry"] = tpl
        fx["generated"] = True
        fx["parts"] = [tpl["spar"]] + [h["for"] for h in tpl["holes"]]
        out.append(fx)
    sj = getattr(F, "sleeve_drill_jig", None)
    if sj is not None:
        from .shop_aids import sleeve_jig_geometry, sleeve_jig_id
        for g in sleeve_jig_geometry(parts, sj):
            fx = base(sleeve_jig_id(g), "sleeve drill jig", sj, "kitting",
                      f"Printed jig: drills the quick-release cross hole in {g['sleeve_label']} {g['hole_s_mm']:g} mm from its outboard end, square to its axis, "
                      "so every sleeve is identical (located from the generated sleeve geometry).")
            fx["quantity"], fx["quantity_basis"] = 1, "one per drilling station (cycle in seconds)"
            fx["datums"] = [{"datum": "A", "kind": "face", "what": "end stop = sleeve outboard end (s = 0)", "at_mm": None},
                            {"datum": "B", "kind": "axis", "what": f"sleeve axis along {g['axis'].upper()} (jig bore)"},
                            {"datum": "C", "kind": "axis", "what": f"drill axis along {g['drill_axis'].upper()} at s = {g['hole_s_mm']:g} mm", "at_mm": g["aircraft_mm"]}]
            fx["geometry"] = g
            fx["generated"] = True
            fx["printed"] = True
            fx["parts"] = [g["sleeve"]]
            out.append(fx)
    cg = getattr(F, "cut_gauge", None)
    if cg is not None:
        from .shop_aids import cut_gauge_geometry
        for g in cut_gauge_geometry(parts, cg):
            fx = base(g["id"], "cut gauge", cg, "kitting",
                      f"Printed stop gauge: cuts {g['stock']} {g['diameter_mm']:g} mm to {g['length_mm']:g} mm (from the generated part lengths) without measuring."
                      if g["printable"] else f"Cut {g['stock']} {g['diameter_mm']:g} mm to {g['length_mm']:g} mm with the saw's length stop: longer than a printable gauge "
                      f"({cg.max_gauge_length_mm:g} mm).")
            fx["quantity"], fx["quantity_basis"] = 1, "one per cutting station (cycle in seconds)"
            fx["datums"] = [{"datum": "A", "kind": "face", "what": "end stop (s = 0)"}, {"datum": "B", "kind": "face", "what": f"saw slot at s = {g['length_mm']:g} mm"}]
            fx["geometry"] = g
            fx["generated"] = bool(g["printable"])
            fx["printed"] = bool(g["printable"])
            if not g["printable"]:
                fx["definition_only"] = f"Definition only: {g['length_mm']:g} mm is longer than the printable gauge limit ({cg.max_gauge_length_mm:g} mm, {cg.rule_id})."
            fx["parts"] = [p_["part_no"] for p_ in g["parts"]]
            out.append(fx)
    rt = getattr(F, "router_template", None)
    if rt is not None:
        from .shop_aids import router_template_geometry
        for g in router_template_geometry(parts, rt):
            fx = base(g["id"], "router template", rt, "kitting",
                      f"Flat router template: cuts the component pocket(s) in {g['core_label']} after the hot-wire cut with a {rt.guide_bush_outer_diameter_mm:g} mm "
                      f"guide bush and a {rt.cutter_diameter_mm:g} mm cutter (openings from the generated pockets).")
            fx["quantity"], fx["quantity_basis"] = 1, "one per foam-core preparation station (cycle in minutes)"
            o = g["core_origin_mm"]
            fx["datums"] = [{"datum": "A", "kind": "face", "what": "fence on the core's root face (v = 0)", "at_mm": [o[0], o[1], None]},
                            {"datum": "B", "kind": "face", "what": "fence on the core's leading-edge side (u = 0)", "at_mm": [o[0], o[1], None]}]
            fx["geometry"] = g
            fx["generated"] = bool(g["pockets"])
            if g["refused"]:
                fx["definition_only"] = "Not routable with this cutter: " + "; ".join(g["refused"]) + " (cut by hand)."
            fx["parts"] = [g["core"]]
            out.append(fx)
    rule = F.test_fixture
    fx = base("FX-TEST", "end-of-line test stand", rule, "test",
              "Balance (CG) stand with supports at the CG limits, servo test box and control-surface travel gauges.")
    if balance and balance.get("mac") and balance.get("envelope"):
        m, e = balance["mac"], balance["envelope"]
        for lab, pct in (("forward CG limit", e.get("forward_limit_pct_mac")), ("aft CG limit", e.get("aft_limit_pct_mac"))):
            if pct is not None:
                fx["datums"].append({"datum": lab, "kind": "line", "what": f"{lab} {pct:g} % MAC ({e.get('rule_id')})",
                                     "x_mm": _r(m["le_x_mm"] + pct / 100 * m["length_mm"], 2)})
    fx["definition_only"] = "Definition only: CG support positions follow the balance rule; gauges per control surface."
    out.append(fx)
    return out


def _finish_cradle(fx: dict, geo: Optional[dict], other_axis: str) -> None:
    if geo is None:
        fx["definition_only"] = ("Definition only: no part geometry (meshes) available here to cut the saddles from; "
                                 "the fixture is generated when the model is available.")
        return
    fx["generated"] = True
    fx["geometry"] = geo
    bp = geo["base_plate"]
    fx["datums"] = [{"datum": "A", "kind": "face", "what": "base plate top face (horizontal plane of the aircraft frame)", "z_mm": bp["top_z_mm"]}]
    fx["datums"] += [{"datum": h["datum"], "kind": "hole", "what": f"locating pin hole {h['diameter_mm']:g} mm", "at_mm": [h["xy_mm"][0], h["xy_mm"][1], bp["top_z_mm"]]}
                     for h in bp["holes"]]
    ax = geo["axis"]
    for s in geo["saddles"]:
        u, z = s["clamp_uz"]
        at = [u, s["at_mm"], z] if ax == "y" else [s["at_mm"], u, z]
        fx["datums"].append({"datum": f"S{s['no']}", "kind": "profile", "what": f"saddle {s['no']} at {s['station_pct']:g} % ({ax} = {s['at_mm']:g} mm): "
                             "lower-surface profile minus liner clearance", "station_mm": s["at_mm"]})
        fx["clamp_points"].append({"at_mm": at, "what": f"padded toggle clamp / strap over saddle {s['no']} (30 % chord / width)"})


def write_fixture_files(fixtures: list[dict], out: Path, w) -> None:
    """Write the generated fixtures' DXF / STEP into out/<fixture id>/ and record the files (name, sha256) on each fixture."""
    for fx in fixtures:
        if not fx.get("generated") or not fx.get("geometry"):
            continue
        d = out / fx["id"]
        if fx["kind"] == "drilling template":
            fx["files"] = write_drill_template(fx["geometry"], d, fx["id"], w.fixtures.drill_template.kerf_mm)
        elif fx["kind"] == "router template":
            from .shop_aids import write_router_template
            fx["files"] = write_router_template(fx["geometry"], w.fixtures.router_template, d, fx["id"])
        elif fx["kind"] == "cut gauge":
            from .shop_aids import write_cut_gauge
            fx["files"] = write_cut_gauge(fx["geometry"], w.fixtures.cut_gauge, d, fx["id"])
        elif fx["kind"] == "sleeve drill jig":
            from .shop_aids import write_sleeve_jig
            fx["files"] = write_sleeve_jig(fx["geometry"], w.fixtures.sleeve_drill_jig, d, fx["id"])
        else:
            rule = w.fixtures.wing_cradle if fx["station"] in ("wing_right", "wing_left") else w.fixtures.fuselage_clamp
            fx["files"] = write_cradle_files(fx["geometry"], d, fx["id"], rule.kerf_mm)
        for f in fx["files"]:
            f["path"] = f"{fx['id']}/{f['name']}"
