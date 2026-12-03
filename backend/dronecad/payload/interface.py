"""The user's own payload interface definition and named payload options (validation and normalisation, pure).

The interface is the USER'S definition, per project: nothing here invents a payload datasheet or a standard. `protocol_tag` /
`bus_tag` are metadata tags only (nothing implements a protocol). Rule files supply only the allowed mounting pattern kinds
(PIF-DEF-001), the connector catalogue (CON-*) and optional starting templates (PIF-IFC-*).

Units: mm, kg at this boundary (the API and UI); the swap check converts to SI. The defaults 0.2-5 kg payload and 5-35 kg UAV
class are EDITABLE initial values of the form (payload_bays.yaml ui_defaults), never limits enforced by a rule.
Frame: aircraft frame X aft, Y starboard, Z up, in mm (the same frame as the balance point masses).
"""
from __future__ import annotations

import math
import re

DEFAULT_PAYLOAD_RANGE_KG = (0.2, 5.0)
DEFAULT_UAV_CLASS_KG = (5.0, 35.0)
MAX_OPTIONS = 50
MAX_SLOTS = 12
MAX_COORD_MM = 100_000.0
MAX_MASS_KG = 1000.0
ROLES = ("power", "data", "power_data")
FACES = ("+x", "-x", "+y", "-y", "+z", "-z")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_ .()\-]{0,63}$")
_TAG = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")


class PayloadError(Exception):
    """A payload definition or check cannot proceed. Always actionable: CODE + message + hint (+ HTTP status for the API)."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


def _num(v, what: str, lo: float, hi: float, code: str = "PAYLOAD_VALUE_INVALID", strict_lo: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise PayloadError(code, f"{what} must be a finite number, got {v!r}.", "Enter a plain number (mm for lengths, kg for mass, A for current).")
    v = float(v)
    if v < lo or v > hi or (strict_lo and v <= lo):
        raise PayloadError(code, f"{what} {v:g} is outside {'>' if strict_lo else ''}{lo:g} .. {hi:g}.", "Check the value and its unit (mm, kg, A).")
    return v


def _vec(v, what: str, n: int = 3) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what} must be a list of {n} numbers, got {v!r}.", f"Give {what} as [x, y, z] in mm." if n == 3 else f"Give {what} as {n} numbers.")
    return [_num(x, f"{what}[{i}]", -MAX_COORD_MM, MAX_COORD_MM) for i, x in enumerate(v)]


def _dims(v, what: str) -> dict:
    if not isinstance(v, dict) or set(v) - {"length_mm", "width_mm", "height_mm"} or set(v) != {"length_mm", "width_mm", "height_mm"}:
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what} must be {{length_mm, width_mm, height_mm}}, got {v!r}.", "All three sizes are needed (X, Y, Z extents in mm).")
    return {k: _num(v[k], f"{what}.{k}", 0, MAX_COORD_MM, strict_lo=True) for k in ("length_mm", "width_mm", "height_mm")}


def _text(v, what: str, maxlen: int, required: bool = True) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what} must be text.", "Enter text.")
    v = v.strip()
    if required and not v:
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what} is required.", "Give it a short name.")
    if len(v) > maxlen:
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what} is longer than {maxlen} characters.", "Shorten it.")
    return v


def _tag(v, what: str):
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not _TAG.match(v):
        raise PayloadError("PAYLOAD_TAG_INVALID", f"{what} {v!r} is not a valid tag.", "Use lower-case letters, digits and underscores, e.g. my_gimbal_link. Tags are metadata only: nothing implements a protocol.")
    return v


def _extra(raw: dict, allowed: set, what: str):
    extra = sorted(set(raw) - allowed)
    if extra:
        raise PayloadError("PAYLOAD_FIELD_UNKNOWN", f"Unknown field(s) in {what}: {', '.join(extra)}.", f"Allowed: {', '.join(sorted(allowed))}.")


def _slot(raw, what: str, connectors, role_required: bool = True) -> dict:
    if not isinstance(raw, dict):
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what} must be an object {{slot_id, connector_id, role}}.", "See GET payload-interface for the shape.")
    _extra(raw, {"slot_id", "connector_id", "role", "blind_mate_required", "current_a"}, what)
    sid = _text(raw.get("slot_id"), f"{what}.slot_id", 40)
    cid = _text(raw.get("connector_id"), f"{what}.connector_id", 64)
    if connectors is not None and connectors.connector(cid) is None:
        raise PayloadError("CONNECTOR_UNKNOWN", f"{what}: connector '{cid}' is not in the connector catalogue (connectors.yaml).",
                           "Pick an id from the catalogue list (e.g. xt60, xt90s, molex_microfit_3) or ask engineering to add the connector.")
    role = raw.get("role")
    if role not in ROLES:
        raise PayloadError("PAYLOAD_SLOT_ROLE_INVALID", f"{what}.role {role!r} is not valid.", f"Use one of: {', '.join(ROLES)}.")
    bm = raw.get("blind_mate_required", False)
    if not isinstance(bm, bool):
        raise PayloadError("PAYLOAD_VALUE_INVALID", f"{what}.blind_mate_required must be true or false.", "Use a boolean.")
    out = {"slot_id": sid, "connector_id": cid, "role": role, "blind_mate_required": bm}
    if raw.get("current_a") is not None:
        out["current_a"] = _num(raw["current_a"], f"{what}.current_a", 0, 10_000, "PAYLOAD_CURRENT_INVALID", strict_lo=True)
    return out


def _slots(raw, what: str, connectors, min_len: int) -> list[dict]:
    if not isinstance(raw, list) or len(raw) < min_len or len(raw) > MAX_SLOTS:
        raise PayloadError("PAYLOAD_SLOTS_INVALID", f"{what} must be a list of {min_len} to {MAX_SLOTS} connector slots.",
                           "List every connector of the payload mount (power, data); the aircraft side lists what it offers.")
    out = [_slot(s, f"{what}[{i}]", connectors) for i, s in enumerate(raw)]
    ids = [s["slot_id"] for s in out]
    if len(set(ids)) != len(ids):
        raise PayloadError("PAYLOAD_SLOTS_INVALID", f"{what} slot_id values must be unique.", "Rename the duplicated slot.")
    return out


def parse_interface(raw, rules=None) -> dict:
    """Validate and normalise the user's interface. `rules` = (PayloadInterfacesFile, ConnectorsFile) or None (no catalogue checks).
    Raises PayloadError(CODE, message, hint); never silently drops or coerces a value."""
    pif, cf = (rules if rules else (None, None))
    if not isinstance(raw, dict):
        raise PayloadError("PAYLOAD_INTERFACE_INVALID", "The payload interface must be an object.", "Send {name, mounting_pattern, mount_position_mm, connector_slots, mass_range_kg, ...}.")
    allowed = {"name", "from_template", "mounting_pattern", "mount_position_mm", "connector_slots", "aircraft_connector_slots", "mass_range_kg",
               "cg_offset_mm", "keepout_mm", "bay_envelope_mm", "protocol_tag", "bus_tag", "uav_class_mass_range_kg", "replace_point_mass",
               "tray_travel_limit_mm", "ballast_arm_x_mm", "battery_point_mass", "notes"}
    _extra(raw, allowed, "the payload interface")
    name = _text(raw.get("name"), "name", 80)
    tpl = raw.get("from_template")
    if tpl is not None:
        if pif is not None and pif.interface(tpl) is None:
            raise PayloadError("PAYLOAD_TEMPLATE_UNKNOWN", f"from_template '{tpl}' is not a PIF-IFC template in payload_interfaces.yaml.", "Use a template id from GET payload-interface, or leave it out.")
        tpl = _text(tpl, "from_template", 64)
    mp = raw.get("mounting_pattern")
    if not isinstance(mp, dict):
        raise PayloadError("PAYLOAD_MOUNT_INVALID", "mounting_pattern is required: {kind, face?, plate_length_mm?, plate_width_mm?, holes?}.", "Say how the payload mounts (e.g. kind bolt_plate).")
    _extra(mp, {"kind", "face", "plate_length_mm", "plate_width_mm", "holes"}, "mounting_pattern")
    kind = mp.get("kind")
    if pif is not None:
        enabled = [k.id for k in pif.definition.mounting_pattern_kinds if k.enabled]
        if kind not in enabled:
            raise PayloadError("PAYLOAD_MOUNT_KIND_INVALID", f"mounting_pattern.kind {kind!r} is not an enabled kind (PIF-DEF-001).", f"Use one of: {', '.join(enabled)}.")
    elif not isinstance(kind, str) or not kind:
        raise PayloadError("PAYLOAD_MOUNT_KIND_INVALID", "mounting_pattern.kind is required.", "Give the kind, e.g. bolt_plate.")
    pattern = {"kind": kind}
    if mp.get("face") is not None:
        if mp["face"] not in FACES:
            raise PayloadError("PAYLOAD_MOUNT_INVALID", f"mounting_pattern.face {mp['face']!r} is not valid.", f"Use one of: {', '.join(FACES)}.")
        pattern["face"] = mp["face"]
    for k in ("plate_length_mm", "plate_width_mm"):
        if mp.get(k) is not None:
            pattern[k] = _num(mp[k], f"mounting_pattern.{k}", 0, MAX_COORD_MM, strict_lo=True)
    if mp.get("holes") is not None:
        h = mp["holes"]
        if not isinstance(h, list) or len(h) > 64:
            raise PayloadError("PAYLOAD_MOUNT_INVALID", "mounting_pattern.holes must be a list of at most 64 holes.", "Each hole: {u_mm, v_mm, diameter_mm}.")
        pattern["holes"] = [{"u_mm": _num(x.get("u_mm") if isinstance(x, dict) else None, f"holes[{i}].u_mm", -MAX_COORD_MM, MAX_COORD_MM),
                             "v_mm": _num(x.get("v_mm"), f"holes[{i}].v_mm", -MAX_COORD_MM, MAX_COORD_MM),
                             "diameter_mm": _num(x.get("diameter_mm"), f"holes[{i}].diameter_mm", 0, 1000, strict_lo=True)} for i, x in enumerate(h)]
    if "mount_position_mm" not in raw:
        raise PayloadError("PAYLOAD_MOUNT_POSITION_MISSING", "mount_position_mm is required: where the payload mount sits in the aircraft frame.",
                           "Give [x, y, z] in mm (X aft, Y starboard, Z up, the balance point-mass frame). The check never moves anything; it needs the position to compute the CG.")
    mount = _vec(raw["mount_position_mm"], "mount_position_mm")
    slots = _slots(raw.get("connector_slots"), "connector_slots", cf, 1)
    ac_slots = _slots(raw.get("aircraft_connector_slots", []), "aircraft_connector_slots", cf, 0) if raw.get("aircraft_connector_slots") else []
    mr = raw.get("mass_range_kg", list(DEFAULT_PAYLOAD_RANGE_KG))
    if isinstance(mr, dict):
        mr = [mr.get("min"), mr.get("max")]
    mr = [_num(x, f"mass_range_kg[{i}]", 0, MAX_MASS_KG, "PAYLOAD_MASS_RANGE_INVALID", strict_lo=True) for i, x in enumerate(mr if isinstance(mr, (list, tuple)) and len(mr) == 2 else [None, None])]
    if mr[0] > mr[1]:
        raise PayloadError("PAYLOAD_MASS_RANGE_INVALID", f"mass_range_kg minimum {mr[0]:g} is above the maximum {mr[1]:g}.", "Swap the two values or correct them.")
    uc = raw.get("uav_class_mass_range_kg", list(DEFAULT_UAV_CLASS_KG))
    uc = [_num(x, f"uav_class_mass_range_kg[{i}]", 0, 1_000_000, "PAYLOAD_VALUE_INVALID", strict_lo=True) for i, x in enumerate(uc if isinstance(uc, (list, tuple)) and len(uc) == 2 else [None, None])]
    if uc[0] > uc[1]:
        raise PayloadError("PAYLOAD_VALUE_INVALID", "uav_class_mass_range_kg minimum is above the maximum.", "Swap the two values.")
    out = {"name": name, "from_template": tpl, "mounting_pattern": pattern, "mount_position_mm": mount, "connector_slots": slots,
           "aircraft_connector_slots": ac_slots, "mass_range_kg": mr, "uav_class_mass_range_kg": uc,
           "cg_offset_mm": _vec(raw.get("cg_offset_mm", [0, 0, 0]), "cg_offset_mm"),
           "keepout_mm": _dims(raw["keepout_mm"], "keepout_mm") if raw.get("keepout_mm") is not None else None,
           "bay_envelope_mm": _dims(raw["bay_envelope_mm"], "bay_envelope_mm") if raw.get("bay_envelope_mm") is not None else None,
           "protocol_tag": _tag(raw.get("protocol_tag"), "protocol_tag"), "bus_tag": _tag(raw.get("bus_tag"), "bus_tag"),
           "replace_point_mass": _text(raw.get("replace_point_mass"), "replace_point_mass", 80, required=False) or None,
           "tray_travel_limit_mm": None if raw.get("tray_travel_limit_mm") is None else _num(raw["tray_travel_limit_mm"], "tray_travel_limit_mm", 0, MAX_COORD_MM, "PAYLOAD_VALUE_INVALID"),
           "ballast_arm_x_mm": None if raw.get("ballast_arm_x_mm") is None else _num(raw["ballast_arm_x_mm"], "ballast_arm_x_mm", -MAX_COORD_MM, MAX_COORD_MM),
           "battery_point_mass": _text(raw.get("battery_point_mass"), "battery_point_mass", 80, required=False) or None,
           "notes": _text(raw.get("notes"), "notes", 500, required=False)}
    return out


def parse_options(raw, iface: dict, rules=None) -> list[dict]:
    """Named payload options, e.g. 'EO camera' 0.3 kg: mass, CG offset from the mount (default: the interface's), envelope, current.
    Names are unique. An option outside the interface mass range is accepted here and reported as FAIL by the swap check (PIF-SWP-001)."""
    _, cf = (rules if rules else (None, None))
    if not isinstance(raw, list) or len(raw) > MAX_OPTIONS:
        raise PayloadError("PAYLOAD_OPTIONS_INVALID", f"options must be a list of at most {MAX_OPTIONS} named payloads.", "Send [{name, mass_kg, cg_offset_mm?, envelope_mm?, current_a?}, ...].")
    out, seen = [], set()
    for i, o in enumerate(raw):
        what = f"options[{i}]"
        if not isinstance(o, dict):
            raise PayloadError("PAYLOAD_OPTIONS_INVALID", f"{what} must be an object.", "Each option: {name, mass_kg, cg_offset_mm?, envelope_mm?, current_a?}.")
        _extra(o, {"name", "mass_kg", "cg_offset_mm", "envelope_mm", "current_a", "notes"}, what)
        name = _text(o.get("name"), f"{what}.name", 60)
        if not _ID.match(name):
            raise PayloadError("PAYLOAD_OPTION_NAME_INVALID", f"{what}.name {name!r} has unsupported characters.", "Use letters, digits, space, '_', '.', '-', '(' and ')' (up to 64 characters).")
        if name.lower() in seen:
            raise PayloadError("PAYLOAD_OPTION_DUPLICATE", f"Option name '{name}' is used twice.", "Option names must be unique (case-insensitive).")
        seen.add(name.lower())
        opt = {"name": name, "mass_kg": _num(o.get("mass_kg"), f"{what}.mass_kg", 0, MAX_MASS_KG, "PAYLOAD_MASS_INVALID", strict_lo=True),
               "cg_offset_mm": _vec(o["cg_offset_mm"], f"{what}.cg_offset_mm") if o.get("cg_offset_mm") is not None else None,
               "envelope_mm": _dims(o["envelope_mm"], f"{what}.envelope_mm") if o.get("envelope_mm") is not None else None,
               "current_a": None if o.get("current_a") is None else _num(o["current_a"], f"{what}.current_a", 0, 10_000, "PAYLOAD_CURRENT_INVALID", strict_lo=True),
               "notes": _text(o.get("notes"), f"{what}.notes", 300, required=False)}
        out.append(opt)
    return out
