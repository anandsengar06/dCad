"""Parse and validate a mounts request (display units in: mm, g, deg). Unknown fields are refused; every error names its field.

Request keys: items [motor | gear], obstacles, use_design_parts, ground_z_mm, printer_id, dfm, volume_per_month.
Item (motor): id, label, kind='motor', position_mm (centre of the mount's host face), thrust_dir (from the host toward the propeller,
default [0,0,1]), arm_dir (along the arm, from the motor toward the body; needed for a tube clamp), mirror_y, material_id,
motor {can_diameter_mm, can_height_mm, shaft_diameter_mm, bolt_pattern {type: circle|rect, pcd_mm,count | a_mm,b_mm}, bolt_rotation_deg,
screw, screw_length_mm?, thread_depth_mm?, center_bore_mm?, mass_g}, prop {diameter_mm | diameter_in, mass_g, plane_height_mm?},
attach {type: tube_clamp, tube_od_mm | flange, host_pattern, host_screw, host_thickness_mm?}.
Item (gear): id, label, kind='gear', position_mm (centre of the pad's host face), leg_dir (away from the host, default [0,0,-1]),
leg {od_mm, mass_g, length_mm?}, wheel {radius_mm, width_mm?, mass_g?, axle_dir?}, contact_below_pad_mm, compression_mm, host_pattern, host_screw,
host_thickness_mm?, mirror_y, material_id.
"""
from __future__ import annotations

import copy
import json

import numpy as np

from dronecad.rules.cr_common import require_mounts

from . import MountError
from .inputs import box, err, integer, num, only_keys, text, vec3

KINDS = ("motor", "gear")
OBSTACLE_KINDS = ("fuselage", "wing", "canopy", "tail", "antenna", "payload", "other")
TOP_KEYS = {"items", "obstacles", "use_design_parts", "ground_z_mm", "printer_id", "dfm", "volume_per_month"}
MOTOR_KEYS = {"id", "label", "kind", "position_mm", "thrust_dir", "arm_dir", "mirror_y", "material_id", "motor", "prop", "attach"}
GEAR_KEYS = {"id", "label", "kind", "position_mm", "leg_dir", "mirror_y", "material_id", "leg", "wheel", "contact_below_pad_mm", "compression_mm",
             "host_pattern", "host_screw", "host_thickness_mm"}
INCH_MM = 25.4


def _pattern(raw, path: str, *, minp: float = 4.0):
    only_keys(raw, {"type", "pcd_mm", "count", "a_mm", "b_mm"}, path)
    t = raw.get("type")
    if t == "circle":
        return {"type": "circle", "pcd_mm": num(raw, "pcd_mm", path, minp, 600, strict_lo=True), "count": integer(raw, "count", path, 2, 12)}
    if t == "rect":
        return {"type": "rect", "a_mm": num(raw, "a_mm", path, minp, 600, strict_lo=True), "b_mm": num(raw, "b_mm", path, minp, 600, strict_lo=True)}
    raise err(f"{path}.type", f"is {t!r}; it must be 'circle' (pcd_mm + count) or 'rect' (a_mm x b_mm, four holes).")


def _screw(raw: dict, key: str, path: str, mf):
    sid = raw.get(key)
    if not isinstance(sid, str) or mf.fastener(sid) is None:
        raise err(f"{path}.{key}", f"screw size {sid!r} is not in the rule table.", f"Use one of: {', '.join(f.id for f in mf.fasteners)}.", "MOUNT_SCREW_UNKNOWN")
    return sid


def _basis(z, x_hint):
    """Orthonormal frame (x, y, z) with z the thrust / leg direction and x the projection of x_hint (a stable default when it is missing or parallel)."""
    z = np.asarray(z, float)
    x = None
    if x_hint is not None:
        h = np.asarray(x_hint, float)
        h = h - (h @ z) * z
        if np.linalg.norm(h) > 1e-6:
            x = h / np.linalg.norm(h)
    if x is None:
        for cand in ([0, 1, 0], [1, 0, 0], [0, 0, 1]):                   # first world axis that is not parallel to z
            h = np.asarray(cand, float) - (np.asarray(cand, float) @ z) * z
            if np.linalg.norm(h) > 0.3:
                x = h / np.linalg.norm(h)
                break
    y = np.cross(z, x)
    return x, y / np.linalg.norm(y), z


def frame_of(item: dict):
    z = item["thrust_dir"] if item["kind"] == "motor" else item["leg_dir"]
    return _basis(z, item.get("arm_dir"))


def _motor_item(raw: dict, i: int, mf, printer) -> dict:
    p = f"items[{i}]"
    only_keys(raw, MOTOR_KEYS, p)
    m, pr, at = raw.get("motor"), raw.get("prop"), raw.get("attach")
    only_keys(m, {"can_diameter_mm", "can_height_mm", "shaft_diameter_mm", "bolt_pattern", "bolt_rotation_deg", "screw", "screw_length_mm",
                  "thread_depth_mm", "center_bore_mm", "mass_g"}, p + ".motor")
    only_keys(pr, {"diameter_mm", "diameter_in", "mass_g", "plane_height_mm"}, p + ".prop")
    only_keys(at, {"type", "tube_od_mm", "host_pattern", "host_screw", "host_thickness_mm"}, p + ".attach")
    can_d = num(m, "can_diameter_mm", p + ".motor", 5, 400, strict_lo=True)
    motor = {"can_diameter_mm": can_d, "can_height_mm": num(m, "can_height_mm", p + ".motor", 2, 400, strict_lo=True),
             "shaft_diameter_mm": num(m, "shaft_diameter_mm", p + ".motor", 0.5, 60, strict_lo=True),
             "bolt_pattern": _pattern(m.get("bolt_pattern"), p + ".motor.bolt_pattern"), "bolt_rotation_deg": num(m, "bolt_rotation_deg", p + ".motor", -360, 360, required=False, default=0.0),
             "screw": _screw(m, "screw", p + ".motor", mf), "screw_length_mm": num(m, "screw_length_mm", p + ".motor", 2, 200, required=False, strict_lo=True),
             "thread_depth_mm": num(m, "thread_depth_mm", p + ".motor", 0.5, 100, required=False, strict_lo=True),
             "center_bore_mm": num(m, "center_bore_mm", p + ".motor", 1, 400, required=False, strict_lo=True),
             "mass_g": num(m, "mass_g", p + ".motor", 0, 50000, strict_lo=True)}
    if "diameter_in" in pr and "diameter_mm" in pr:
        raise err(p + ".prop", "give either diameter_mm or diameter_in, not both.")
    dia = num(pr, "diameter_mm", p + ".prop", 20, 3000, required=False, strict_lo=True)
    if dia is None:
        dia = num(pr, "diameter_in", p + ".prop", 0.8, 120, strict_lo=True) * INCH_MM
    prop = {"diameter_mm": dia, "mass_g": num(pr, "mass_g", p + ".prop", 0, 20000, strict_lo=True),
            "plane_height_mm": num(pr, "plane_height_mm", p + ".prop", 0.1, 800, required=False, strict_lo=True)}
    t = at.get("type")
    if t == "tube_clamp":
        attach = {"type": "tube_clamp", "tube_od_mm": num(at, "tube_od_mm", p + ".attach", 3, 150, strict_lo=True)}
        if raw.get("arm_dir") is None:
            raise err(p + ".arm_dir", "is required for a tube clamp.", "arm_dir points along the arm from the motor toward the body, e.g. [1, 0, 0].")
    elif t == "flange":
        attach = {"type": "flange", "host_pattern": _pattern(at.get("host_pattern"), p + ".attach.host_pattern"), "host_screw": _screw(at, "host_screw", p + ".attach", mf),
                  "host_thickness_mm": num(at, "host_thickness_mm", p + ".attach", 0.3, 300, required=False, strict_lo=True)}
    else:
        raise err(p + ".attach.type", f"is {t!r}; it must be 'tube_clamp' or 'flange'.")
    return {"kind": "motor", "thrust_dir": vec3(raw.get("thrust_dir", [0, 0, 1]), p + ".thrust_dir", unit=True), "arm_dir": vec3(raw.get("arm_dir"), p + ".arm_dir", unit=True, required=False),
            "motor": motor, "prop": prop, "attach": attach}


def _gear_item(raw: dict, i: int, mf) -> dict:
    p = f"items[{i}]"
    only_keys(raw, GEAR_KEYS, p)
    lg, wh = raw.get("leg"), raw.get("wheel") or {}
    only_keys(lg, {"od_mm", "mass_g", "length_mm"}, p + ".leg")
    only_keys(wh, {"radius_mm", "width_mm", "mass_g", "axle_dir"}, p + ".wheel")
    leg = {"od_mm": num(lg, "od_mm", p + ".leg", 2, 150, strict_lo=True), "mass_g": num(lg, "mass_g", p + ".leg", 0, 50000, strict_lo=True),
           "length_mm": num(lg, "length_mm", p + ".leg", 5, 3000, required=False, strict_lo=True)}
    wheel = None
    if wh:
        wheel = {"radius_mm": num(wh, "radius_mm", p + ".wheel", 3, 600, strict_lo=True), "width_mm": num(wh, "width_mm", p + ".wheel", 1, 600, required=False, strict_lo=True),
                 "mass_g": num(wh, "mass_g", p + ".wheel", 0, 50000, required=False, default=0.0), "axle_dir": vec3(wh.get("axle_dir", [0, 1, 0]), p + ".wheel.axle_dir", unit=True)}
    return {"kind": "gear", "leg_dir": vec3(raw.get("leg_dir", [0, 0, -1]), p + ".leg_dir", unit=True), "arm_dir": None, "leg": leg, "wheel": wheel,
            "contact_below_pad_mm": num(raw, "contact_below_pad_mm", p, 5, 5000, strict_lo=True),
            "compression_mm": num(raw, "compression_mm", p, 0, 1000, required=False, default=0.0),
            "host_pattern": _pattern(raw.get("host_pattern"), p + ".host_pattern"), "host_screw": _screw(raw, "host_screw", p, mf),
            "host_thickness_mm": num(raw, "host_thickness_mm", p, 0.3, 300, required=False, strict_lo=True)}


def mirror_item(it: dict) -> dict:
    """The port / starboard copy: Y of the position and of every direction is negated, the bolt rotation flips sign, the id gets an 'R' suffix."""
    m = copy.deepcopy(it)
    flip = lambda v: None if v is None else [v[0], -v[1], v[2]]
    m["id"] = it["id"] + "R"
    m["label"] = (it["label"] + " (mirror)").strip()
    m["position_mm"] = flip(it["position_mm"])
    for k in ("thrust_dir", "arm_dir", "leg_dir"):
        if k in m:
            m[k] = flip(m[k])
    if m["kind"] == "motor":
        m["motor"]["bolt_rotation_deg"] = -m["motor"]["bolt_rotation_deg"]
    elif m.get("wheel"):
        m["wheel"]["axle_dir"] = flip(m["wheel"]["axle_dir"])
    m["mirror_y"] = False
    m["mirrored_from"] = it["id"]
    return m


def parse_request(raw, rs) -> dict:
    mf = require_mounts(rs)
    only_keys(raw, TOP_KEYS, "request")
    items_raw = raw.get("items")
    if not isinstance(items_raw, list) or not items_raw:
        raise err("items", "must be a non-empty list of motor / gear items.", "Add at least one item, e.g. a motor mount.", "MOUNT_NO_ITEMS")
    if len(items_raw) > mf.defaults.max_items_count:
        raise err("items", f"{len(items_raw)} items given; at most {mf.defaults.max_items_count} (rule {mf.defaults.rule_id}).")
    printer_id = raw.get("printer_id") or rs.printers.default_printer
    try:
        printer = rs.printer(printer_id)
    except StopIteration:
        raise err("printer_id", f"printer {printer_id!r} is not in printers.yaml.", f"Use one of: {', '.join(p.id for p in rs.printers.printers)}.", "MOUNT_PRINTER_UNKNOWN")
    items, seen = [], set()
    for i, r in enumerate(items_raw):
        if not isinstance(r, dict):
            raise err(f"items[{i}]", "must be an object.")
        kind = r.get("kind")
        if kind not in KINDS:
            raise err(f"items[{i}].kind", f"is {kind!r}; it must be 'motor' or 'gear'.")
        it = _motor_item(r, i, mf, printer) if kind == "motor" else _gear_item(r, i, mf)
        iid = text(r, "id", f"items[{i}]", required=True, maxlen=12)
        if not iid.replace("-", "").replace("_", "").isalnum():
            raise err(f"items[{i}].id", f"{iid!r} may contain letters, digits, '-' and '_' only.")
        if iid.lower() in seen:
            raise err(f"items[{i}].id", f"'{iid}' is used twice.", "Ids must be unique; they build the part numbers (MNT-<id>).")
        seen.add(iid.lower())
        mid = r.get("material_id") or mf.defaults.material_id
        try:
            mat = rs.material(mid)
        except StopIteration:
            raise err(f"items[{i}].material_id", f"material {mid!r} is not in materials.yaml.", "", "MOUNT_MATERIAL_UNKNOWN")
        if mid not in printer.supported_materials or "print" not in mat.processes:
            raise err(f"items[{i}].material_id", f"material {mid!r} cannot be printed on printer {printer.id} (supports {', '.join(printer.supported_materials)}).",
                      "Choose a material the printer supports or another printer_id.", "MOUNT_MATERIAL_NOT_ON_PRINTER")
        it.update({"id": iid, "label": text(r, "label", f"items[{i}]", default=""), "position_mm": vec3(r.get("position_mm"), f"items[{i}].position_mm"),
                   "material_id": mid, "mirror_y": bool(r.get("mirror_y", False))})
        items.append(it)
    out = []
    for it in items:
        out.append(it)
        if it["mirror_y"]:
            mi = mirror_item(it)
            if mi["id"].lower() in seen:
                raise err(f"items[{it['id']}]", f"its mirror id '{mi['id']}' collides with another item id.", "Rename one of them.")
            seen.add(mi["id"].lower())
            out.append(mi)
    obstacles = []
    for j, o in enumerate(raw.get("obstacles") or []):
        only_keys(o, {"name", "kind", "box_mm"}, f"obstacles[{j}]")
        k = o.get("kind", "other")
        if k not in OBSTACLE_KINDS:
            raise err(f"obstacles[{j}].kind", f"is {k!r}; it must be one of {', '.join(OBSTACLE_KINDS)}.")
        obstacles.append({"name": text(o, "name", f"obstacles[{j}]", required=True), "kind": k, "box_mm": box(o.get("box_mm"), f"obstacles[{j}].box_mm")})
    return {"items": out, "obstacles": obstacles, "use_design_parts": bool(raw.get("use_design_parts", True)),
            "ground_z_mm": num(raw, "ground_z_mm", "request", -100000, 100000, required=False), "printer_id": printer.id, "dfm": bool(raw.get("dfm", True)),
            "volume_per_month": num(raw, "volume_per_month", "request", 0, 10_000_000, required=False, strict_lo=True)}


def canonical(req: dict) -> str:
    return json.dumps(req, sort_keys=True, separators=(",", ":"), default=float)
