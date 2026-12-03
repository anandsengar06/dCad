"""Required bay envelope of a battery or payload (WP-B1): pack body + swell + clearances + retention + connector / hot-swap zone.

Every number added to the envelope is listed with the rule that adds it (`contributions`), so the envelope can be re-added by hand.
Axes: the item's length is along X, width along Y, height along Z; `rotate_90` turns it 90 degrees about Z (length along Y). The wanted
position is the centre of the pack body in the aircraft frame (mm). Nothing is generated; the envelope is a pair of boxes.

Assumptions (stated so an engineer can overrule them):
  * swell (PBY-SWL-001): pouch swell thickness applies to the SMALLEST dimension, the pouch length swell to the other two; cylindrical
    swell diameter applies to the two cross-section dimensions, the cylindrical length swell to the LARGEST dimension (the cell axis).
    The pack grows equally on both faces of an axis. Packs with no cell format (payloads, user items) do not swell.
  * clearance (PBY-CLR-001) is added per face group (side = port and starboard); the process pocket allowance (print_pocket_clearance_mm)
    is added on every face. The EPP pocket clearance is refused while its status is needs_trial_part.
  * retention (PBY-RET-001): strap adds the strap thickness on top and bottom, strap_pad also the pad thickness on top; latch and screws
    add nothing (the rules give no latch or screw-boss size: a WARN says so); a swappable pack also carries the orientation key (bottom).
  * connector zone (PBY-CON-001): a box in front of the connector exit, depth along the exit axis, transverse sizes = access_zone_width_mm
    (or the connector housing, when larger). Swappable packs use access_zone_depth_mm; a fixed pack only needs the mate path.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from dronecad.rules.cr_common import connector_footprint, is_number, require_payload_bays

from . import BayError
from .clearance import box_dict, r2

FACE_AXIS = {"+x": (0, 1), "-x": (0, -1), "+y": (1, 1), "-y": (1, -1), "+z": (2, 1), "-z": (2, -1)}
AXIS_FACE = {(0, 1): "+x", (0, -1): "-x", (1, 1): "+y", (1, -1): "-y", (2, 1): "+z", (2, -1): "-z"}
FACE_NAME = {"-x": "fore", "+x": "aft", "-y": "port", "+y": "starboard", "-z": "bottom", "+z": "top"}
ROT90 = {"+x": "+y", "+y": "-x", "-x": "-y", "-y": "+x", "+z": "+z", "-z": "-z"}      # +90 degrees about Z: x -> y, y -> -x
FACE_UV = {0: (1, 2), 1: (0, 2), 2: (0, 1)}                                             # in-face (u, v) axes of a face normal to x / y / z
MAX_DIM_MM = 3000.0
MAX_MASS_G = 100_000.0
PROCESSES = ("none", "print", "epp")


@dataclass(frozen=True)
class BayItem:
    kind: str                                   # battery | payload
    name: str
    dims_mm: tuple[float, float, float]         # length (X), width (Y), height (Z) before rotation
    mass_g: float
    cg_offset_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    cell_format: str | None = None              # pouch | cylindrical | None
    exit: dict | None = None                    # {face, u_mm, v_mm, cable_diameter_mm, min_bend_radius_mm}
    connectors: tuple = ()                      # ({id, role, mate_clearance_mm | None}, ...)
    component_id: str | None = None
    rule_id: str | None = None
    rule_version: int | None = None
    mass_range_g: tuple[float, float] | None = None     # the component's own payload range, when numeric
    installable_in: tuple = ()
    user_defined: bool = False


def _num(v, what: str, lo: float, hi: float, strict_lo: bool = False) -> float:
    if isinstance(v, bool) or not is_number(v) or v != v or abs(v) == float("inf"):
        raise BayError("BAY_INPUT_INVALID", f"{what} must be a number, got {v!r}.", "Enter a plain number (millimetres for sizes, grams for masses).", 422)
    if (v <= lo if strict_lo else v < lo) or v > hi:
        raise BayError("BAY_INPUT_INVALID", f"{what} is {v:g}; it must be {'>' if strict_lo else '>='} {lo:g} and <= {hi:g}.",
                       "Check the value and its unit: sizes in millimetres, masses in grams.", 422)
    return float(v)


def item_from_component(rs, component_id: str) -> BayItem:
    cf = rs.components.get(component_id)
    if cf is None:
        raise BayError("COMPONENT_UNKNOWN", f"Component '{component_id}' is not in the rule set.", f"Known battery / payload components: {', '.join(sorted(i for i, c in rs.components.items() if c.component.component_type in ('battery', 'payload'))) or 'none'}.", 422)
    c = cf.component
    if c.component_type not in ("battery", "payload"):
        raise BayError("COMPONENT_NOT_BAY_ITEM", f"Component '{component_id}' is a {c.component_type}, not a battery or payload.",
                       "The bay check sizes batteries and payloads; use the type 'battery' or 'payload' components or a custom size.", 422)
    pay = c.payload
    rng = None
    if pay is not None and is_number(pay.mass_min_g) and is_number(pay.mass_max_g):
        rng = (float(pay.mass_min_g), float(pay.mass_max_g))
    conns = tuple({"id": k.id, "role": k.role, "mate_clearance_mm": float(k.mate_clearance_mm) if is_number(k.mate_clearance_mm) else None}
                  for k in (c.connectors or []))
    d = c.dimensions
    return BayItem(c.component_type, c.display_name, (d.length_mm, d.width_mm, d.height_mm), float(c.mass_g), tuple(float(v) for v in c.cg_offset_mm),
                   c.battery.cell_format if c.battery is not None else None,
                   {"face": c.connector_exit.face, "u_mm": float(c.connector_exit.u_mm), "v_mm": float(c.connector_exit.v_mm),
                    "cable_diameter_mm": float(c.connector_exit.cable_diameter_mm), "min_bend_radius_mm": float(c.connector_exit.min_bend_radius_mm)},
                   conns, component_id, c.rule_id, c.version, rng, tuple(c.installable_in_sections), False)


def item_from_custom(raw: dict) -> BayItem:
    """A user-typed battery / payload. Dimensions, mass, CG offset and connector are USER INPUTS (never presented as a datasheet)."""
    if not isinstance(raw, dict):
        raise BayError("BAY_INPUT_INVALID", "custom must be an object {kind, name, length_mm, width_mm, height_mm, mass_g, ...}.", "", 422)
    kind = raw.get("kind", "battery")
    if kind not in ("battery", "payload"):
        raise BayError("BAY_INPUT_INVALID", f"custom.kind '{kind}' is not valid.", "Use 'battery' or 'payload'.", 422)
    dims = tuple(_num(raw.get(k), f"custom.{k}", 0.0, MAX_DIM_MM, True) for k in ("length_mm", "width_mm", "height_mm"))
    mass = _num(raw.get("mass_g"), "custom.mass_g", 0.0, MAX_MASS_G, True)
    off = raw.get("cg_offset_mm", [0.0, 0.0, 0.0])
    if not isinstance(off, (list, tuple)) or len(off) != 3:
        raise BayError("BAY_INPUT_INVALID", "custom.cg_offset_mm must be [dx, dy, dz] in mm.", "Leave it out for a CG at the body centre.", 422)
    off = tuple(_num(v, f"custom.cg_offset_mm[{i}]", -MAX_DIM_MM, MAX_DIM_MM) for i, v in enumerate(off))
    cf = raw.get("cell_format")
    if cf not in (None, "pouch", "cylindrical"):
        raise BayError("BAY_INPUT_INVALID", f"custom.cell_format '{cf}' is not valid.", "Use 'pouch', 'cylindrical' or leave it out (no swell allowance).", 422)
    ex = raw.get("connector_exit")
    if ex is None:
        ex = {"face": "+x", "u_mm": 0.0, "v_mm": 0.0, "cable_diameter_mm": 5.0, "min_bend_radius_mm": 25.0} if raw.get("connector_exit_default", True) else None
        exit_note = True
    else:
        exit_note = False
    if ex is not None:
        if ex.get("face") not in FACE_AXIS:
            raise BayError("BAY_INPUT_INVALID", f"custom.connector_exit.face '{ex.get('face')}' is not valid.", "Use one of +x -x +y -y +z -z.", 422)
        ex = {"face": ex["face"], "u_mm": _num(ex.get("u_mm", 0.0), "custom.connector_exit.u_mm", -MAX_DIM_MM, MAX_DIM_MM),
              "v_mm": _num(ex.get("v_mm", 0.0), "custom.connector_exit.v_mm", -MAX_DIM_MM, MAX_DIM_MM),
              "cable_diameter_mm": _num(ex.get("cable_diameter_mm"), "custom.connector_exit.cable_diameter_mm", 0.0, 100.0, True),
              "min_bend_radius_mm": _num(ex.get("min_bend_radius_mm", 0.0), "custom.connector_exit.min_bend_radius_mm", 0.0, 1000.0), "assumed": exit_note}
    conns = []
    for key, role in (("connector_id", "power"), ("data_connector_id", "data")):
        if raw.get(key):
            conns.append({"id": str(raw[key]), "role": role, "mate_clearance_mm": None})
    name = str(raw.get("name") or f"Custom {kind}").strip()[:80] or f"Custom {kind}"
    rng = None
    if raw.get("mass_range_g") is not None:
        rng = _range(raw["mass_range_g"], "custom.mass_range_g")
    return BayItem(kind, name, dims, mass, off, cf, ex, tuple(conns), None, None, None, rng, (), True)


def _range(v, what: str) -> tuple[float, float]:
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise BayError("BAY_INPUT_INVALID", f"{what} must be [min, max] in grams.", "e.g. [200, 5000].", 422)
    lo, hi = _num(v[0], f"{what}[0]", 0.0, MAX_MASS_G, True), _num(v[1], f"{what}[1]", 0.0, MAX_MASS_G, True)
    if lo > hi:
        raise BayError("BAY_INPUT_INVALID", f"{what} min {lo:g} g is above max {hi:g} g.", "Give [min, max] with min <= max.", 422)
    return lo, hi


parse_range = _range


# ------------------------------------------------------------------ orientation
def oriented(item: BayItem, rotate_90: bool) -> dict:
    """Dimensions along X, Y, Z, the CG offset and the connector exit face after the optional 90 degree turn about Z."""
    L, W, H = item.dims_mm
    ox, oy, oz = item.cg_offset_mm
    ex = dict(item.exit) if item.exit else None
    if rotate_90:
        L, W = W, L
        ox, oy = -oy, ox
        if ex:
            ax0, _ = FACE_AXIS[item.exit["face"]]
            u0, v0 = FACE_UV[ax0]
            e = [0.0, 0.0, 0.0]
            e[u0], e[v0] = item.exit["u_mm"], item.exit["v_mm"]
            e = [-e[1], e[0], e[2]]                                        # +90 degrees about Z
            ex["face"] = ROT90[ex["face"]]
            ax1, _ = FACE_AXIS[ex["face"]]
            u1, v1 = FACE_UV[ax1]
            ex["u_mm"], ex["v_mm"] = e[u1], e[v1]
    return {"dims_mm": (L, W, H), "cg_offset_mm": (ox, oy, oz), "exit": ex}


def swollen_dims(item: BayItem, dims: tuple[float, float, float], pb) -> tuple[list[float], list[dict]]:
    """Pack dimensions with the PBY-SWL-001 allowance (see the module note for which axis gets which percentage)."""
    d = list(dims)
    rows: list[dict] = []
    if item.cell_format is None:
        return d, rows
    sw = pb.swell
    idx = sorted(range(3), key=lambda i: (d[i], i))
    if item.cell_format == "pouch":
        thick = idx[0]
        pct = {thick: sw.pouch_swell_thickness_pct, **{i: sw.pouch_swell_length_pct for i in range(3) if i != thick}}
        why = {thick: "pouch swell thickness (smallest dimension)", **{i: "pouch swell length" for i in range(3) if i != thick}}
    else:
        axis = idx[-1]
        pct = {axis: sw.cylindrical_swell_length_pct, **{i: sw.cylindrical_swell_diameter_pct for i in range(3) if i != axis}}
        why = {axis: "cylindrical swell length (cell axis = largest dimension)", **{i: "cylindrical swell diameter" for i in range(3) if i != axis}}
    out = []
    for i in range(3):
        add = d[i] * pct[i] / 100.0
        out.append(d[i] + add)
        rows.append({"axis": "XYZ"[i], "rule_id": sw.rule_id, "what": f"{why[i]}: {pct[i]:g} % of {d[i]:g} mm", "add_mm_total": r2(add), "flag_only": True})
    return out, rows


# ------------------------------------------------------------------ the envelope
def _exit_world(ex: dict, size: list[float], centre: list[float]) -> tuple[int, int, list[float]]:
    """(axis, sign, point on the pack face at the connector exit) in the aircraft frame."""
    ax, sg = FACE_AXIS[ex["face"]]
    u, v = FACE_UV[ax]
    p = list(centre)
    p[ax] += sg * size[ax] / 2.0
    p[u] += ex["u_mm"]
    p[v] += ex["v_mm"]
    return ax, sg, p


def resolve_connectors(rs, item: BayItem, *, footprint_override, check: str) -> dict:
    """Footprint of every connector the item carries. A missing (PLACEHOLDER) footprint refuses with CONNECTOR_FOOTPRINT_MISSING unless the
    user typed a measured size (`footprint_override`, used for the power connector) or explicitly chose check = 'skip' (then reported as
    not checked)."""
    rows, housing = [], None
    for k in item.connectors:
        row = {"id": k["id"], "role": k["role"], "footprint": None, "source": None, "rule_id": None, "verified": None, "checked": False}
        c = rs.connector(k["id"])
        if rs.connectors is not None and c is not None:
            row["rule_id"] = c.rule_id
        if footprint_override is not None and k["role"] == "power":
            row.update(footprint={"housing_mm": list(footprint_override), "panel_cutout_mm": None}, source="user_measured", checked=True, verified=False)
        elif check == "skip":
            row.update(source="skipped by the user (connector_check = skip)", checked=False)
            if c is None:                                          # still fail loudly for an id that does not exist at all
                connector_footprint(rs, k["id"])
        else:
            fp = connector_footprint(rs, k["id"])                   # raises CONNECTOR_UNKNOWN / CONNECTOR_FOOTPRINT_MISSING
            row.update(footprint={"housing_mm": fp["housing_mm"], "panel_cutout_mm": fp["panel_cutout_mm"]}, source=f"{fp['rule_id']} catalogue",
                       rule_id=fp["rule_id"], verified=fp["verified"], checked=True)
        row["mate_clearance_mm"] = k["mate_clearance_mm"]
        rows.append(row)
        if row["checked"] and k["role"] == "power" and housing is None:
            housing = row["footprint"]["housing_mm"]
    return {"connectors": rows, "power_housing_mm": housing}


def required_envelope(rs, item: BayItem, *, position_mm, rotate_90: bool, swappable: bool, retention: str | None, process: str,
                      connectors: dict, travel_x_mm: tuple[float, float] | None = None) -> dict:
    """The required bay envelope with every contribution listed. `travel_x_mm` = (lowest, highest) X of the tray positions
    (absolute pack-centre X); the swept envelope covers the pack and its connector zone at both ends."""
    pb = require_payload_bays(rs)
    if process not in PROCESSES:
        raise BayError("BAY_INPUT_INVALID", f"process '{process}' is not valid.", "Use none, print or epp.", 422)
    clr, ret, con = pb.clearance, pb.retention, pb.connector_zone
    if retention is None:
        retention = ret.default_retention if swappable else ("strap" if "strap" in ret.retention_choices else ret.retention_choices[0])
    if retention not in ret.retention_choices:
        raise BayError("BAY_INPUT_INVALID", f"retention '{retention}' is not allowed by {ret.rule_id}.", f"Allowed: {', '.join(ret.retention_choices)}.", 422)
    o = oriented(item, rotate_90)
    size, swell_rows = swollen_dims(item, o["dims_mm"], pb)
    c = [float(v) for v in position_mm]
    contrib: list[dict] = [*[{"face": "all", "rule_id": r["rule_id"], "what": r["what"], "mm": r["add_mm_total"], "kind": "swell"} for r in swell_rows]]
    add = {f: 0.0 for f in ("fore", "aft", "port", "starboard", "bottom", "top")}

    def put(face, rid, what, mm, kind):
        add[face] += mm
        contrib.append({"face": face, "rule_id": rid, "what": what, "mm": r2(mm), "kind": kind})

    for f, v in (("fore", clr.min_clearance_fore_mm), ("aft", clr.min_clearance_aft_mm), ("port", clr.min_clearance_side_mm),
                 ("starboard", clr.min_clearance_side_mm), ("bottom", clr.min_clearance_bottom_mm), ("top", clr.min_clearance_top_mm)):
        put(f, clr.rule_id, f"minimum clearance {FACE_LABEL_SHORT[f]}", v, "clearance")
    pocket = 0.0
    if process == "print":
        pocket = clr.print_pocket_clearance_mm
    elif process == "epp":
        if clr.epp_pocket_clearance_status == "needs_trial_part":
            raise BayError("EPP_POCKET_CLEARANCE_UNMEASURED",
                           f"The EPP pocket clearance {clr.rule_id}.epp_pocket_clearance_mm ({clr.epp_pocket_clearance_mm:g} mm) is a PLACEHOLDER that needs a trial part (status needs_trial_part).",
                           "Print a trial part, measure the fit, record the result as a fit-check record and set the value through the rule approval flow; "
                           "or run the check with process 'print' or 'none'.", 409)
        pocket = clr.epp_pocket_clearance_mm
    if pocket:
        for f in add:
            put(f, clr.rule_id, f"{process} pocket clearance", pocket, "pocket")
    notes: list[str] = []
    if retention in ("strap", "strap_pad"):
        for f in ("top", "bottom"):
            put(f, ret.rule_id, f"strap slot thickness ({retention})", ret.strap_slot_thickness_mm, "retention")
        if retention == "strap_pad":
            put("top", ret.rule_id, "pad thickness", ret.pad_thickness_mm, "retention")
    else:
        notes.append(f"{ret.rule_id}: retention '{retention}' adds nothing to the envelope because the rules give no {'latch' if retention == 'latch' else 'screw boss'} size; "
                     "the engineer sizes the hardware.")
    if swappable:
        put("bottom", ret.rule_id, "orientation key (swappable pack)", ret.orientation_key_size_mm, "retention")
    half = [s / 2.0 for s in size]
    lo = [c[0] - half[0] - add["fore"], c[1] - half[1] - add["port"], c[2] - half[2] - add["bottom"]]
    hi = [c[0] + half[0] + add["aft"], c[1] + half[1] + add["starboard"], c[2] + half[2] + add["top"]]
    body = box_dict(lo, hi)
    pack = box_dict([c[k] - half[k] for k in range(3)], [c[k] + half[k] for k in range(3)])

    zone, zone_rows = None, {}
    if o["exit"] is not None:
        ex = o["exit"]
        ax, sg, p0 = _exit_world(ex, size, c)
        u, v = FACE_UV[ax]
        hh = connectors["power_housing_mm"]
        mate = con.mate_path_clearance_mm
        for k in connectors["connectors"]:
            if k["checked"] and k["mate_clearance_mm"] is not None:
                mate = max(mate, k["mate_clearance_mm"])
        depth_rule = con.access_zone_depth_mm if swappable else 0.0
        h_len = hh[0] if hh else 0.0
        depth = max(depth_rule, h_len + mate)
        wu = max(con.access_zone_width_mm, hh[1] if hh else 0.0)
        wv = max(con.access_zone_width_mm, hh[2] if hh else 0.0)
        zlo, zhi = [0.0] * 3, [0.0] * 3
        zlo[ax], zhi[ax] = (p0[ax], p0[ax] + depth) if sg > 0 else (p0[ax] - depth, p0[ax])
        zlo[u], zhi[u] = p0[u] - wu / 2.0, p0[u] + wu / 2.0
        zlo[v], zhi[v] = p0[v] - wv / 2.0, p0[v] + wv / 2.0
        zone = box_dict(zlo, zhi)
        zone_rows = {"rule_id": con.rule_id, "exit_face": ex["face"], "exit_point_mm": [r2(x) for x in p0], "depth_mm": r2(depth),
                     "depth_basis": (f"{'swappable: access_zone_depth_mm' if swappable else 'fixed: mate path only'} {depth_rule:g} mm vs connector housing length "
                                     f"{h_len:g} mm + mate path {mate:g} mm, larger taken"),
                     "width_mm": [r2(wu), r2(wv)], "transverse_axes": ["XYZ"[u], "XYZ"[v]], "mate_path_clearance_mm": mate,
                     "exit_assumed": bool(ex.get("assumed"))}
        contrib.append({"face": FACE_NAME[ex["face"]], "rule_id": con.rule_id, "what": f"connector access zone depth {depth:g} mm (separate zone box)", "mm": r2(depth), "kind": "connector_zone"})
    boxes = [body] + ([zone] if zone else [])
    swept = None
    if travel_x_mm is not None:
        a, b = travel_x_mm[0] - c[0], travel_x_mm[1] - c[0]
        def sweep(bx):
            return box_dict([bx["min"][0] + min(0.0, a), bx["min"][1], bx["min"][2]], [bx["max"][0] + max(0.0, b), bx["max"][1], bx["max"][2]])
        swept = {"body": sweep(body), "zone": sweep(zone) if zone else None, "travel_mm": [r2(travel_x_mm[0]), r2(travel_x_mm[1])]}
    union = None
    allb = boxes if swept is None else [swept["body"]] + ([swept["zone"]] if swept["zone"] else [])
    union = {"min": [r2(min(b["min"][k] for b in allb)) for k in range(3)], "max": [r2(max(b["max"][k] for b in allb)) for k in range(3)]}
    return {"rule_ids": [clr.rule_id, pb.swell.rule_id, ret.rule_id, con.rule_id], "retention": retention, "process": process, "swappable": swappable,
            "rotate_90": rotate_90, "position_mm": [r2(v) for v in c], "pack_mm": [r2(s) for s in size], "pack_box": pack, "body": body, "zone": zone,
            "zone_info": zone_rows, "swept": swept, "union": union, "union_size_mm": [r2(union["max"][k] - union["min"][k]) for k in range(3)],
            "contributions": contrib, "swell": swell_rows, "notes": notes, "oriented": {"dims_mm": list(o["dims_mm"]), "cg_offset_mm": list(o["cg_offset_mm"]),
            "connector_exit": o["exit"]}, "margins_added_mm": {f: r2(v) for f, v in add.items()}}


FACE_LABEL_SHORT = {"fore": "fore (-X)", "aft": "aft (+X)", "port": "port (-Y)", "starboard": "starboard (+Y)", "bottom": "bottom (-Z)", "top": "top (+Z)"}
