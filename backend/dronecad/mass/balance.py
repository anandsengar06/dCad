"""Centre of gravity (CG), total mass and moments of inertia of a design, checked against the balance rules
(balance.yaml: BAL-CG-001 CG envelope in % MAC, BAL-MASS-001 all-up mass).

RULE CHECKS ONLY. The CG is compared with a configured envelope; nothing here is a stability, structural, flutter or
airworthiness analysis, and the envelope values are PLACEHOLDER until engineers release them.

Pure, deterministic functions: no I/O, no randomness, items are summed in the order given (parts in database order, point
masses in the order the user entered them). SI internally (kg, m, kg m^2); *_mm / *_g only in the returned display values.

Coordinate frame (ARCHITECTURE section 5, geometry/analysis.py, generate/joint_wf.py) - the assumptions this module makes:
  * Aircraft frame: X aft (chordwise), Y starboard (spanwise), Z up.
  * A confirmed lifting-surface upload is normalised so its ROOT LEADING EDGE is at the origin, span along +Y, chord along +X.
    Every part a wing design stores (DesignPart.centroid_m, .bbox_mm) is in that frame.
  * Wing designs model ONE panel (the starboard one, y >= 0). The port panel is its mirror image about the centre plane
    Y = 0 (design summary mirror_factor = 2). The balance check adds the mirror copy of every mirrored part explicitly, so
    mass, CG and inertia are for the complete aircraft as modelled.
  * Wing + fuselage assemblies: the fuselage forward end is at X = 0, centred on Y = 0 and not mirrored; the wing panel is
    moved by summary.wing_offset_mm = [wing root LE x, seat-plane y, z] and mirrored about Y = 0.
  * Point masses (battery, payload, motor, ...) are entered in the same frame as the design, in mm, and are NOT mirrored:
    enter every physical item once, at its own position.
  * MAC: trapezoidal planform from the confirmed geometry (semispan, root/tip chord, LE sweep). The mirrored full wing has the
    same MAC length and MAC leading-edge x as one panel; its spanwise station lies at +/- y_mac on each panel.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

DISCLAIMER = ("Rule checks only: the computed CG is compared with the configured envelope. This is not a stability, structural or "
              "airworthiness analysis. Rule values marked PLACEHOLDER are examples, not approved engineering data.")
FRAME_NOTE = ("Aircraft frame X aft, Y starboard, Z up; the modelled wing panel is mirrored about Y = 0 (port panel added), "
              "point masses are not mirrored.")

MAX_POINT_MASSES = 200
MAX_POINT_MASS_G = 100_000.0           # 100 kg: sanity limit for a typing error, not an engineering rule
MAX_COORD_MM = 100_000.0
MAX_BOX_MM = 10_000.0


class BalanceError(Exception):
    """The balance cannot be computed from these inputs. Always actionable: code + message + fix hint."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


# ------------------------------------------------------------------ inputs
@dataclass(frozen=True)
class MassItem:
    """One mass in the balance: a part (or its mirror copy) or a user point mass. SI."""
    name: str
    mass_kg: float
    pos_m: tuple[float, float, float]
    box_m: Optional[tuple[float, float, float]] = None     # full box dimensions along X, Y, Z for its own inertia (uniform box)
    source: str = "part"                                    # part | mirror | point_mass
    part_no: Optional[str] = None


@dataclass(frozen=True)
class PointMass:
    """A mass the CAD does not model (battery, payload, motor, fuselage contents ...), entered by the user."""
    name: str
    mass_kg: float
    pos_m: tuple[float, float, float]
    box_m: Optional[tuple[float, float, float]] = None

    def to_dict(self) -> dict:
        d = {"name": self.name, "mass_g": _r(self.mass_kg * 1000, 3),
             "x_mm": _r(self.pos_m[0] * 1000, 3), "y_mm": _r(self.pos_m[1] * 1000, 3), "z_mm": _r(self.pos_m[2] * 1000, 3)}
        if self.box_m:
            d["box_mm"] = [_r(v * 1000, 3) for v in self.box_m]
        return d

    def item(self) -> MassItem:
        return MassItem(self.name, self.mass_kg, self.pos_m, self.box_m, "point_mass")


def _r(v: float, n: int = 2) -> float:
    v = round(float(v), n)
    return 0.0 if v == 0 else v                     # no "-0.0" in reports


def _num(v, what: str, idx: int, field_: str, lo: float, hi: float, strict_lo: bool = False) -> float:
    where = f"point_masses[{idx}].{field_}"
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise BalanceError("POINT_MASS_INVALID", f"{where} of '{what}' must be a number, got {v!r}.",
                           f"Enter {field_} as a plain number ({'g' if field_ == 'mass_g' else 'mm'}).")
    v = float(v)
    if not math.isfinite(v) or v > hi or (v <= lo if strict_lo else v < lo):
        rng = f"{'>' if strict_lo else '>='} {lo:g} and <= {hi:g}"
        raise BalanceError("POINT_MASS_INVALID", f"{where} of '{what}' is {v:g}; it must be {rng}.",
                           "Check the value and its unit: masses are in grams, positions and sizes in millimetres.")
    return v


def parse_point_masses(raw) -> list[PointMass]:
    """Validate user point masses: [{name, mass_g, x_mm, y_mm, z_mm, box_mm?: [dx, dy, dz]}]. Raises BalanceError naming
    the exact entry and field. Display units in, SI out."""
    if not isinstance(raw, list):
        raise BalanceError("POINT_MASS_INVALID", "point_masses must be a list.", "Send point_masses: [] to clear the list.")
    if len(raw) > MAX_POINT_MASSES:
        raise BalanceError("POINT_MASS_INVALID", f"{len(raw)} point masses given; at most {MAX_POINT_MASSES} are allowed.",
                           "Combine small items into one point mass at their common centre.")
    out: list[PointMass] = []
    seen: set[str] = set()
    allowed = {"name", "mass_g", "x_mm", "y_mm", "z_mm", "box_mm"}
    for i, e in enumerate(raw):
        if not isinstance(e, dict):
            raise BalanceError("POINT_MASS_INVALID", f"point_masses[{i}] must be an object with name, mass_g, x_mm, y_mm, z_mm.", "")
        extra = sorted(set(e) - allowed)
        if extra:
            raise BalanceError("POINT_MASS_INVALID", f"point_masses[{i}] has unknown field(s) {', '.join(extra)}.",
                               "Allowed: name, mass_g, x_mm, y_mm, z_mm and optional box_mm [dx, dy, dz]. Units are in the names.")
        name = e.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            raise BalanceError("POINT_MASS_INVALID", f"point_masses[{i}].name must be 1-80 characters.", "Give every mass a short name, e.g. 'Battery'.")
        name = name.strip()
        if name.lower() in seen:
            raise BalanceError("POINT_MASS_INVALID", f"point_masses[{i}].name '{name}' is used twice.",
                               "Names must be unique (they select the mass to move in the suggestion); e.g. 'Servo left', 'Servo right'.")
        seen.add(name.lower())
        for k in ("mass_g", "x_mm", "y_mm", "z_mm"):
            if k not in e:
                raise BalanceError("POINT_MASS_INVALID", f"point_masses[{i}] ('{name}') is missing {k}.", "Every point mass needs mass_g, x_mm, y_mm and z_mm.")
        m = _num(e["mass_g"], name, i, "mass_g", 0.0, MAX_POINT_MASS_G, strict_lo=True)
        p = tuple(_num(e[k], name, i, k, -MAX_COORD_MM, MAX_COORD_MM) * 1e-3 for k in ("x_mm", "y_mm", "z_mm"))
        box = None
        if e.get("box_mm") is not None:
            b = e["box_mm"]
            if not isinstance(b, list) or len(b) != 3:
                raise BalanceError("POINT_MASS_INVALID", f"point_masses[{i}].box_mm of '{name}' must be [dx, dy, dz] in mm.",
                                   "Leave box_mm out to treat the item as a point.")
            box = tuple(_num(v, name, i, f"box_mm[{j}]", 0.0, MAX_BOX_MM, strict_lo=True) * 1e-3 for j, v in enumerate(b))
        out.append(PointMass(name, m * 1e-3, p, box))  # type: ignore[arg-type]
    return out


# ------------------------------------------------------------------ MAC
@dataclass(frozen=True)
class WingPlan:
    """Trapezoidal planform of ONE wing panel in the design frame. root_le_m = position of the panel's root leading edge."""
    semispan_m: float
    root_chord_m: float
    tip_chord_m: float
    le_sweep_deg: float
    root_le_m: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Mac:
    length_m: float
    le_x_m: float                 # MAC leading edge x (design frame); %MAC datum
    y_from_root_m: float          # spanwise station of the MAC on the panel, from the panel root
    station_y_m: float            # the same station in the design frame (starboard panel; the port one is at -station_y_m)
    z_m: float

    def x_at_pct(self, pct: float) -> float:
        return self.le_x_m + pct / 100.0 * self.length_m

    def pct_at_x(self, x_m: float) -> float:
        return (x_m - self.le_x_m) / self.length_m * 100.0


def mean_aerodynamic_chord(plan: WingPlan) -> Mac:
    """Standard trapezoid MAC:  MAC = 2/3 Cr (1 + l + l^2) / (1 + l) = 2/3 (Cr + Ct - Cr Ct / (Cr + Ct)),  l = Ct / Cr;
    station y_mac = s/3 (1 + 2 l) / (1 + l) from the root (s = semispan); MAC LE x = root LE x + y_mac tan(LE sweep)."""
    s, cr, ct, sw = plan.semispan_m, plan.root_chord_m, plan.tip_chord_m, plan.le_sweep_deg
    for v, nm in ((s, "semispan"), (cr, "root chord"), (ct, "tip chord"), (sw, "LE sweep")):
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            raise BalanceError("WING_PLAN_INVALID", f"The wing {nm} is missing or not a number.", "Re-confirm the wing geometry so its planform is measured.")
    if s <= 0 or cr <= 0 or ct < 0:
        raise BalanceError("WING_PLAN_INVALID", f"Wing planform semispan {s * 1000:g} mm, root chord {cr * 1000:g} mm, tip chord {ct * 1000:g} mm is not a valid trapezoid.",
                           "Semispan and root chord must be positive and the tip chord not negative; re-confirm the wing geometry.")
    if abs(sw) >= 80:
        raise BalanceError("WING_PLAN_INVALID", f"LE sweep {sw:g} deg is outside +/-80 deg.", "Check the wing orientation on the Geometry Confirmation page.")
    lam = ct / cr
    mac = (2.0 / 3.0) * cr * (1 + lam + lam * lam) / (1 + lam)
    y_mac = s / 3.0 * (1 + 2 * lam) / (1 + lam)
    x0, y0, z0 = plan.root_le_m
    return Mac(mac, x0 + y_mac * math.tan(math.radians(sw)), y_mac, y0 + y_mac, z0)


# ------------------------------------------------------------------ mass properties
def box_inertia(mass_kg: float, dims_m: Optional[tuple[float, float, float]]) -> tuple[float, float, float]:
    """Uniform solid box about its own centre, axes along X/Y/Z: Ixx = m (b^2 + c^2) / 12 etc. A point mass has none."""
    if not dims_m:
        return (0.0, 0.0, 0.0)
    a, b, c = dims_m
    k = mass_kg / 12.0
    return (k * (b * b + c * c), k * (a * a + c * c), k * (a * a + b * b))


@dataclass(frozen=True)
class MassProperties:
    total_kg: float
    cg_m: tuple[float, float, float]
    ixx: float
    iyy: float
    izz: float
    ixy: float           # products of inertia, aerospace convention: Ixy = sum m (x - xcg)(y - ycg); tensor off-diagonals are -Ixy
    ixz: float
    iyz: float

    def tensor(self) -> list[list[float]]:
        return [[self.ixx, -self.ixy, -self.ixz], [-self.ixy, self.iyy, -self.iyz], [-self.ixz, -self.iyz, self.izz]]


def mass_properties(items: Iterable[MassItem]) -> MassProperties:
    """Total mass, CG and inertia about the CG (aircraft axes). Each item is a point mass at its position plus, when it
    has box dimensions, the uniform-box inertia about its own centre (parallel-axis theorem for the transfer)."""
    items = list(items)
    M = sum(i.mass_kg for i in items)
    if not items or M <= 0:
        raise BalanceError("NO_MASS", "Nothing with a known mass and position to balance.",
                           "The design has no parts with mass and centroid; add point masses or regenerate the design.")
    cg = tuple(sum(i.mass_kg * i.pos_m[k] for i in items) / M for k in range(3))
    ixx = iyy = izz = ixy = ixz = iyz = 0.0
    for i in items:
        rx, ry, rz = (i.pos_m[k] - cg[k] for k in range(3))
        ox, oy, oz = box_inertia(i.mass_kg, i.box_m)
        m = i.mass_kg
        ixx += ox + m * (ry * ry + rz * rz)
        iyy += oy + m * (rx * rx + rz * rz)
        izz += oz + m * (rx * rx + ry * ry)
        ixy += m * rx * ry
        ixz += m * rx * rz
        iyz += m * ry * rz
    return MassProperties(M, cg, ixx, iyy, izz, ixy, ixz, iyz)  # type: ignore[arg-type]


def part_items(parts: Iterable, mirrored: Callable[[str], bool], mirror_plane_y_m: float = 0.0) -> tuple[list[MassItem], list[dict]]:
    """Mass items from stored design parts (objects with part_no, name, mass_kg, qty, centroid_m, bbox_mm).
    mass = mass_kg x qty at the stored centroid (for qty > 1 the stored shape is one instance: an approximation);
    box = the part's bounding box (uniform-box inertia, an approximation for hollow parts). Mirrored parts get a copy with
    y -> 2 y_plane - y. Parts without mass or centroid are returned in `excluded` with the reason."""
    items: list[MassItem] = []
    excluded: list[dict] = []
    for p in parts:
        if p.mass_kg is None or not p.centroid_m:
            excluded.append({"part_no": p.part_no, "name": p.name, "reason": "no mass" if p.mass_kg is None else "no centroid"})
            continue
        m = float(p.mass_kg) * int(p.qty or 1)
        pos = tuple(float(v) for v in p.centroid_m)
        box = None
        if p.bbox_mm and len(p.bbox_mm) == 6:
            b = p.bbox_mm
            box = tuple(max(float(b[k + 3]) - float(b[k]), 0.0) * 1e-3 for k in range(3))
        items.append(MassItem(p.name, m, pos, box, "part", p.part_no))  # type: ignore[arg-type]
        if mirrored(p.part_no):
            items.append(MassItem(p.name + " (mirror)", m, (pos[0], 2 * mirror_plane_y_m - pos[1], pos[2]), box, "mirror", p.part_no))
    return items, excluded


# ------------------------------------------------------------------ envelope + findings
@dataclass(frozen=True)
class Envelope:
    rule_id: str
    version: int
    forward_pct: float
    aft_pct: float
    margin_pct: float
    lateral_mm: Optional[float]
    mass_rule_id: str
    mass_version: int
    max_total_g: float
    mass_warn_pct: float
    severity_on_fail: str = "FAIL"             # from the cg_envelope check (AWC-CGE-001) when present
    check_rule_id: Optional[str] = None
    check_enabled: bool = True

    @staticmethod
    def from_rules(balance, check=None) -> "Envelope":
        c, m = balance.cg_limits, balance.mass_limits
        return Envelope(c.rule_id, c.version, c.forward_limit_pct_mac, c.aft_limit_pct_mac, c.warn_margin_pct_mac, c.max_lateral_offset_mm,
                        m.rule_id, m.version, m.max_total_mass_g, m.warn_margin_pct,
                        check.severity_on_fail if check else "FAIL", check.rule_id if check else None, bool(check.enabled) if check else True)


def _f(check: str, status: str, message: str, rule_id: str | None, version: int | None, loc_mm=None, fix: str = "", part_no=None) -> dict:
    return {"check": check, "status": status, "message": message, "rule_id": rule_id, "rule_version": version,
            "part_no": part_no, "location_mm": loc_mm, "suggested_fix": fix}


def evaluate(props: MassProperties, mac: Optional[Mac], env: Envelope, n_point_masses: int, excluded: list[dict],
             no_mac_reason: str = "", suggestion_text: str = "") -> list[dict]:
    """PASS/WARN/FAIL findings, each traced to BAL-CG-001 or BAL-MASS-001."""
    F: list[dict] = []
    cg_mm = [_r(v * 1000) for v in props.cg_m]
    rid, rv = env.rule_id, env.version
    if n_point_masses == 0:
        F.append(_f("balance.point_masses", "WARN",
                    "No point masses entered: the CG and mass are for the modelled structure and installed components only "
                    "(no battery, motor, payload or other unmodelled items), so they do not describe the aircraft as flown.",
                    rid, rv, cg_mm, "Enter the battery, motor, payload and every other unmodelled item as point masses (Balance tab)."))
    if excluded:
        F.append(_f("balance.incomplete_parts", "WARN",
                    f"{len(excluded)} part(s) have no mass or centroid and are left out of the CG: "
                    + ", ".join(f"{e['part_no']} ({e['reason']})" for e in excluded[:8]) + (" ..." if len(excluded) > 8 else "") + ".",
                    rid, rv, cg_mm, "Regenerate the design, or enter the missing items as point masses."))
    sev = env.severity_on_fail
    if mac is None:
        F.append(_f("balance.cg_envelope", "WARN",
                    f"CG at x {cg_mm[0]:.1f} mm cannot be checked in % MAC: {no_mac_reason or 'no wing reference'}. {FRAME_NOTE}",
                    rid, rv, cg_mm, "Check the balance on a wing design or a wing + fuselage assembly."))
    else:
        pct = mac.pct_at_x(props.cg_m[0])
        lo, hi, mg = env.forward_pct, env.aft_pct, env.margin_pct
        where = (f"CG at {pct:.1f}% MAC (x {cg_mm[0]:.1f} mm; MAC {mac.length_m * 1000:.1f} mm, LE at x {mac.le_x_m * 1000:.1f} mm), "
                 f"allowed {lo:g}-{hi:g}% MAC")
        if pct < lo or pct > hi:
            status = sev if env.check_enabled else "WARN"
            side = f"{lo - pct:.1f}% MAC forward of the forward limit" if pct < lo else f"{pct - hi:.1f}% MAC aft of the aft limit"
            msg = f"{where}: {side}."
        elif pct < lo + mg or pct > hi - mg:
            status = "WARN"
            msg = f"{where}: inside, but within the {mg:g}% MAC warn margin of the {'forward' if pct < lo + mg else 'aft'} limit."
        else:
            status, msg = "PASS", f"{where}: inside the envelope."
        if not env.check_enabled and status != "PASS":
            msg += f" The CG envelope check {env.check_rule_id} is disabled in airworthiness_checks.yaml, so this is reported as WARN only."
        F.append(_f("balance.cg_envelope", status, f"{msg} {FRAME_NOTE}", rid, rv, cg_mm,
                    (suggestion_text or "Move a heavy point mass along the chord, or add ballast; see the suggestion.") if status != "PASS" else ""))
    if env.lateral_mm is not None:
        off = abs(props.cg_m[1]) * 1000
        F.append(_f("balance.cg_lateral", "PASS" if off <= env.lateral_mm else sev,
                    f"CG {off:.1f} mm from the centre plane (Y = 0); allowed {env.lateral_mm:g} mm.", rid, rv, cg_mm,
                    "" if off <= env.lateral_mm else "Move point masses toward Y = 0 or balance them left and right."))
    g = props.total_kg * 1000
    lim, wm = env.max_total_g, env.mass_warn_pct
    if g > lim:
        st, msg = sev, f"All-up mass {g:.1f} g exceeds the maximum {lim:g} g by {g - lim:.1f} g."
    elif g > lim * (1 - wm / 100.0):
        st, msg = "WARN", f"All-up mass {g:.1f} g is within {wm:g}% of the maximum {lim:g} g."
    else:
        st, msg = "PASS", f"All-up mass {g:.1f} g <= maximum {lim:g} g."
    if n_point_masses == 0:
        msg += " Structure and installed components only; no point masses entered."
    F.append(_f("balance.total_mass", st, msg, env.mass_rule_id, env.mass_version, cg_mm,
                "" if st == "PASS" else "Reduce structural mass within the rules or lighten the point masses (battery, payload)."))
    return F


# ------------------------------------------------------------------ suggestion (never moves anything)
def target_pct(pct: float, env: Envelope, target: str) -> Optional[float]:
    """'middle' = envelope centre; 'nearest' = nearest limit moved inward by the warn margin, None when already clear of both."""
    lo, hi, mg = env.forward_pct, env.aft_pct, env.margin_pct
    if target == "middle":
        return (lo + hi) / 2.0
    if target != "nearest":
        raise BalanceError("SUGGESTION_TARGET_INVALID", f"Unknown suggestion target '{target}'.", "Use target=nearest or target=middle.")
    if pct < lo + mg:
        return lo + mg
    if pct > hi - mg:
        return hi - mg
    return None


def suggest(props: MassProperties, mac: Optional[Mac], env: Envelope, point_masses: list[PointMass], *, movable: Optional[str] = None,
            target: str = "nearest", ballast_x_m: Optional[float] = None, extent_x_m: Optional[tuple[float, float]] = None) -> dict:
    """The smallest chordwise shift of ONE point mass (default the heaviest; or the one named `movable`) that puts the CG at the
    target, and alternatively the ballast mass needed at arm `ballast_x_m` (default: the front-most or aft-most modelled point,
    whichever side helps). It only suggests: no geometry or stored point mass is changed.

    Shift (total mass unchanged):   dx = (x_target - x_cg) M / m
    Ballast at arm x_b:             M x_cg + m_b x_b = (M + m_b) x_target   ->   m_b = M (x_target - x_cg) / (x_b - x_target)"""
    out = {"target": target, "needed": False, "move": None, "ballast": None, "text": "",
           "note": "Suggestion only: nothing is moved or saved. Check that the item physically fits at the new position, then update the point mass yourself."}
    named = None
    if movable is not None:
        named = next((p for p in point_masses if p.name.lower() == movable.strip().lower()), None)
        if named is None:
            raise BalanceError("POINT_MASS_UNKNOWN", f"No point mass named '{movable}'.",
                               "Choose one of: " + (", ".join(p.name for p in point_masses) or "(none entered yet)") + ".")
    if mac is None:
        out["text"] = "No wing MAC reference, so no CG correction can be suggested."
        return out
    M, xcg = props.total_kg, props.cg_m[0]
    pct = mac.pct_at_x(xcg)
    t = target_pct(pct, env, target)
    out["cg_pct_mac"] = _r(pct)
    if t is None:
        out["text"] = f"CG at {pct:.1f}% MAC is inside the envelope and clear of the warn margins; no change needed."
        return out
    xt = mac.x_at_pct(t)
    out.update({"needed": abs(xt - xcg) > 1e-9, "target_pct_mac": _r(t), "target_x_mm": _r(xt * 1000)})
    if not out["needed"]:
        out["text"] = f"CG is already at the target {t:.1f}% MAC."
        return out
    direction = "forward" if xt < xcg else "aft"
    texts = []
    mover = named or (max(point_masses, key=lambda p: p.mass_kg) if point_masses else None)   # max() keeps the first of equal masses
    if mover is not None:
        dx = (xt - xcg) * M / mover.mass_kg
        x0 = mover.pos_m[0]
        out["move"] = {"name": mover.name, "mass_g": _r(mover.mass_kg * 1000), "from_x_mm": _r(x0 * 1000), "to_x_mm": _r((x0 + dx) * 1000),
                       "shift_x_mm": _r(dx * 1000), "direction": direction, "chosen": "named" if named else "heaviest point mass"}
        texts.append(f"Move '{mover.name}' ({mover.mass_kg * 1000:.0f} g) {abs(dx) * 1000:.1f} mm {direction} "
                     f"(x {x0 * 1000:.1f} -> {(x0 + dx) * 1000:.1f} mm) to bring the CG from {pct:.1f}% to {t:.1f}% MAC")
    arm_src = "given"
    xb = ballast_x_m
    if xb is None and extent_x_m is not None:
        xb, arm_src = (extent_x_m[0], "front-most modelled point") if direction == "forward" else (extent_x_m[1], "aft-most modelled point")
    if xb is not None:
        den = xb - xt
        if den == 0 or (den > 0) != (xt > xcg):
            out["ballast"] = {"arm_x_mm": _r(xb * 1000), "arm_source": arm_src, "mass_g": None,
                              "reason": f"ballast at x {xb * 1000:.1f} mm cannot move the CG {direction}; it must be {direction} of x {xt * 1000:.1f} mm"}
        else:
            mb = M * (xt - xcg) / den
            new_g = (M + mb) * 1000
            out["ballast"] = {"arm_x_mm": _r(xb * 1000), "arm_source": arm_src, "mass_g": _r(mb * 1000), "new_total_mass_g": _r(new_g),
                              "exceeds_mass_limit": new_g > env.max_total_g}
            texts.append(f"{'or ' if texts else ''}add {mb * 1000:.1f} g ballast at x {xb * 1000:.1f} mm ({arm_src})"
                         + (f"; that would exceed the {env.max_total_g:g} g mass limit ({env.mass_rule_id})" if new_g > env.max_total_g else ""))
    which = "envelope middle" if target == "middle" else ("forward limit + margin" if t > pct else "aft limit - margin")
    out["text"] = ("; ".join(texts) + f" (target {t:.1f}% MAC = {which}). " if texts else "Enter a point mass to move or a ballast position. ") + out["note"]
    return out


# ------------------------------------------------------------------ the whole report
@dataclass
class BalanceInput:
    parts: list                                         # objects with part_no, name, mass_kg, qty, centroid_m, bbox_mm
    mirrored: Callable[[str], bool]
    point_masses: list[PointMass]
    plan: Optional[WingPlan]
    balance_rules: object                               # rules.models.BalanceFile
    check: object = None                                # the cg_envelope Check, if the rule set has one
    no_mac_reason: str = ""
    notes: list[str] = field(default_factory=list)


def balance_report(inp: BalanceInput, *, movable: Optional[str] = None, target: str = "nearest", ballast_x_mm: Optional[float] = None) -> dict:
    """Everything the API, the UI and the package documents show. Deterministic for identical inputs."""
    items, excluded = part_items(inp.parts, inp.mirrored)
    n_parts = sum(1 for i in items if i.source == "part")
    n_mirror = sum(1 for i in items if i.source == "mirror")
    items += [p.item() for p in inp.point_masses]
    props = mass_properties(items)
    mac = mean_aerodynamic_chord(inp.plan) if inp.plan is not None else None
    env = Envelope.from_rules(inp.balance_rules, inp.check)
    xs = [i.pos_m[0] - (i.box_m[0] / 2 if i.box_m else 0) for i in items] + [i.pos_m[0] + (i.box_m[0] / 2 if i.box_m else 0) for i in items]
    sug = suggest(props, mac, env, inp.point_masses, movable=movable, target=target,
                  ballast_x_m=None if ballast_x_mm is None else ballast_x_mm * 1e-3, extent_x_m=(min(xs), max(xs)))
    findings = evaluate(props, mac, env, len(inp.point_masses), excluded, inp.no_mac_reason, sug["text"] if sug.get("needed") else "")
    pct = mac.pct_at_x(props.cg_m[0]) if mac else None
    s_mass = sum(i.mass_kg for i in items if i.source in ("part", "mirror"))
    return {
        "disclaimer": DISCLAIMER,
        "frame": {"axes": "X aft, Y starboard, Z up (mm in this report)", "mirror_plane_y_mm": 0.0, "note": FRAME_NOTE,
                  "parts_modelled": n_parts, "mirror_copies_added": n_mirror},
        "total_mass_g": _r(props.total_kg * 1000), "structure_mass_g": _r(s_mass * 1000),
        "point_mass_total_g": _r(sum(p.mass_kg for p in inp.point_masses) * 1000),
        "cg_mm": [_r(v * 1000) for v in props.cg_m], "cg_pct_mac": None if pct is None else _r(pct),
        "mac": None if mac is None else {
            "length_mm": _r(mac.length_m * 1000), "le_x_mm": _r(mac.le_x_m * 1000), "te_x_mm": _r((mac.le_x_m + mac.length_m) * 1000),
            "y_from_root_mm": _r(mac.y_from_root_m * 1000), "station_y_mm": _r(mac.station_y_m * 1000), "z_mm": _r(mac.z_m * 1000),
            "semispan_mm": _r(inp.plan.semispan_m * 1000), "root_chord_mm": _r(inp.plan.root_chord_m * 1000),
            "tip_chord_mm": _r(inp.plan.tip_chord_m * 1000), "le_sweep_deg": _r(inp.plan.le_sweep_deg),
            "root_le_mm": [_r(v * 1000) for v in inp.plan.root_le_m],
            "formula": "MAC = 2/3 (Cr + Ct - Cr Ct / (Cr + Ct)); y_mac = s/3 (1 + 2 l) / (1 + l); x_le = x_root_le + y_mac tan(sweep)"},
        "no_mac_reason": None if mac else (inp.no_mac_reason or "no wing reference"),
        "envelope": {"rule_id": env.rule_id, "rule_version": env.version, "datum": "mac_leading_edge",
                     "forward_limit_pct_mac": env.forward_pct, "aft_limit_pct_mac": env.aft_pct, "warn_margin_pct_mac": env.margin_pct,
                     "forward_x_mm": None if mac is None else _r(mac.x_at_pct(env.forward_pct) * 1000),
                     "aft_x_mm": None if mac is None else _r(mac.x_at_pct(env.aft_pct) * 1000),
                     "max_lateral_offset_mm": env.lateral_mm, "mass_rule_id": env.mass_rule_id, "mass_rule_version": env.mass_version,
                     "max_total_mass_g": env.max_total_g, "mass_warn_margin_pct": env.mass_warn_pct,
                     "check_rule_id": env.check_rule_id, "check_enabled": env.check_enabled, "severity_on_fail": env.severity_on_fail},
        "inertia_kg_m2": {"ixx": _r(props.ixx, 7), "iyy": _r(props.iyy, 7), "izz": _r(props.izz, 7),
                          "ixy": _r(props.ixy, 7), "ixz": _r(props.ixz, 7), "iyz": _r(props.iyz, 7),
                          "about": "the CG, aircraft axes",
                          "convention": "Ixy = sum m (x - xcg)(y - ycg) (aerospace products; the inertia tensor's off-diagonal terms are -Ixy). "
                                        "Parts: point mass at the centroid + uniform box of the part's bounding box; point masses: point, or uniform box when box_mm is given."},
        "point_masses": [p.to_dict() for p in inp.point_masses],
        "excluded_parts": excluded,
        "findings": findings,
        "suggestion": sug,
        "notes": list(inp.notes),
    }
