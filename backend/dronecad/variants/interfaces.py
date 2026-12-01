"""Interface identity across variants (VAR-IFC-001..005).

Interchangeability means a composite wing and a foam wing of the same set fit the same fuselage and use the same servos. The
interfaces are read from what each stored design recorded (design summary + part features), all in the design frame (mm,
X aft, Y starboard, Z up, root leading edge of the confirmed upload at the origin), and compared with the REFERENCE variant:

  root_joint         root station y (smallest y of the made parts) and the X/Z envelope of the made parts touching the root
  spar               spar axis x/z at the two common span stations (summary.spar_axis_mm) and the tube outer diameter
  component_pockets  installed components (summary.components): same component id, span station, chord position, rotation
  hinge_lines        control surfaces (summary.control_surfaces): span range and hinge line chord positions
  mounting_holes     generated features of the configured kinds (feature_kinds) with their positions and diameters

Pure functions; deterministic (sorted, rounded). A missing interface counts as "not modelled" (severity_when_not_modelled) for
root_joint / spar / mounting_holes, whose presence depends on the generator, and as a MISMATCH for component pockets and hinge
lines, which every generator builds from the same shared inputs.
"""
from __future__ import annotations

import math
import re

from . import finding

ROOT_BAND_MM = 1.0            # a made part "touches the root" when its smallest y is within this of the root station
_TUBE = re.compile(r"spar tube\s+([0-9.]+)\s*x\s*([0-9.]+)\s*x\s*([0-9.]+)", re.I)
_DIA_KEYS = ("diameter_mm", "hole_diameter_mm", "bore_diameter_mm", "d_mm", "pin_diameter_mm", "clearance_diameter_mm")


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def _made(parts):
    return [p for p in parts if (p.get("process") or "") != "purchased" and p.get("bbox_mm")]


def tube_spec(parts) -> dict | None:
    """Outer diameter / wall / length of the spar tube: from the od_mm feature when recorded, else the generated name
    'Spar tube <od> x <wall> x <length> mm' (all three generators name it so)."""
    tube = next((p for p in parts if p.get("kind") == "spar_tube"), None)
    if tube is None:
        return None
    out = {"part_no": tube.get("part_no"), "od_mm": None, "wall_mm": None, "length_mm": None}
    m = _TUBE.search(tube.get("name") or "")
    if m:
        out.update(od_mm=float(m.group(1)), wall_mm=float(m.group(2)), length_mm=float(m.group(3)))
    for f in tube.get("features") or []:
        prm = f.get("params") or {}
        if f.get("kind") == "spar_tube":
            out["od_mm"] = prm.get("od_mm", out["od_mm"])
            out["wall_mm"] = prm.get("wall_mm", out["wall_mm"])
            out["length_mm"] = prm.get("length_mm", out["length_mm"])
    return out


def extract(snap: dict, ifc_rules) -> dict:
    """Interfaces of one design snapshot {summary, parts}. Missing = None. ifc_rules: VariantsFile (feature_kinds)."""
    s = snap.get("summary") or {}
    parts = snap.get("parts") or []
    out: dict = {k: None for k in ("root_joint", "spar", "component_pockets", "hinge_lines", "mounting_holes")}
    made = _made(parts)
    if made and (s.get("section") or "wing") != "fuselage":
        y0 = min(p["bbox_mm"][1] for p in made)
        at_root = [p for p in made if p["bbox_mm"][1] <= y0 + ROOT_BAND_MM]
        out["root_joint"] = {"root_y_mm": _r(y0), "parts": sorted(p["part_no"] for p in at_root),
                             "envelope_mm": [_r(min(p["bbox_mm"][0] for p in at_root)), _r(max(p["bbox_mm"][3] for p in at_root)),
                                             _r(min(p["bbox_mm"][2] for p in at_root)), _r(max(p["bbox_mm"][5] for p in at_root))]}
    ax = s.get("spar_axis_mm")
    if ax and len(ax) == 2:
        p0, p1 = sorted(([float(v) for v in ax[0]], [float(v) for v in ax[1]]), key=lambda p: p[1])
        out["spar"] = {"axis_mm": [[_r(v) for v in p0], [_r(v) for v in p1]], **(tube_spec(parts) or {"od_mm": None})}
    comps = s.get("components") or []
    if comps:
        out["component_pockets"] = sorted(({"label": c.get("label"), "component_id": c.get("component_id"), "type": c.get("type"),
                                            "span_mm": _r(c.get("span_mm")), "chord_x_mm": _r(c.get("chord_x_mm")),
                                            "rotate_90": bool(c.get("rotate_90"))} for c in comps), key=lambda c: (str(c["label"]), c["span_mm"] or 0))
    cs = s.get("control_surfaces") or []
    if cs:
        out["hinge_lines"] = sorted(({"name": c.get("name"), "span_mm": [_r(v) for v in c.get("span_mm") or []],
                                      "hinge_line_x_mm": [_r(v) for v in c.get("hinge_line_x_mm") or []]} for c in cs), key=lambda c: str(c["name"]))
    mh = ifc_rules.interface("mounting_holes") if ifc_rules is not None else None
    kinds = set(mh.feature_kinds or []) if mh is not None else set()
    holes = []
    for p in parts:
        for f in p.get("features") or []:
            if f.get("kind") in kinds and f.get("location_mm"):
                prm = f.get("params") or {}
                dia = next((prm[k] for k in _DIA_KEYS if isinstance(prm.get(k), (int, float))), None)
                holes.append({"kind": f["kind"], "part_no": p.get("part_no"), "location_mm": [_r(v) for v in f["location_mm"]],
                              "diameter_mm": _r(dia, 3)})
    if holes:
        out["mounting_holes"] = sorted(holes, key=lambda h: (h["kind"], *h["location_mm"]))
    return out


# ------------------------------------------------------------------ comparison helpers
def _axis_at(axis, y):
    (x0, y0, z0), (x1, y1, z1) = axis
    if abs(y1 - y0) < 1e-9:
        return x0, z0
    t = (y - y0) / (y1 - y0)
    return x0 + t * (x1 - x0), z0 + t * (z1 - z0)


def _cmp_root(a, b, tol):
    devs = {"root_y_mm": abs(a["root_y_mm"] - b["root_y_mm"])}
    for i, nm in enumerate(("x_min_mm", "x_max_mm", "z_min_mm", "z_max_mm")):
        devs[nm] = abs(a["envelope_mm"][i] - b["envelope_mm"][i])
    worst = max(devs, key=lambda k: (devs[k], k))
    return devs[worst] <= tol, {k: _r(v, 3) for k, v in devs.items()}, (f"largest deviation {worst} = {devs[worst]:.2f} mm "
                                                                         f"(tolerance {tol:g} mm)")


def _cmp_spar(a, b, tol, dtol):
    ys = (max(a["axis_mm"][0][1], b["axis_mm"][0][1]), min(a["axis_mm"][1][1], b["axis_mm"][1][1]))
    if ys[1] < ys[0]:
        return False, {"overlap": False}, "the two spars do not overlap in span"
    pos = 0.0
    for y in ys:
        xa, za = _axis_at(a["axis_mm"], y)
        xb, zb = _axis_at(b["axis_mm"], y)
        pos = max(pos, math.hypot(xa - xb, za - zb))
    det = {"position_deviation_mm": _r(pos, 3), "stations_y_mm": [_r(y) for y in ys], "od_mm": [a.get("od_mm"), b.get("od_mm")]}
    ok = pos <= tol
    msg = f"spar axis deviation {pos:.2f} mm at y {ys[0]:.0f}-{ys[1]:.0f} mm (tolerance {tol:g} mm)"
    if a.get("od_mm") is not None and b.get("od_mm") is not None:
        dd = abs(float(a["od_mm"]) - float(b["od_mm"]))
        det["od_deviation_mm"] = _r(dd, 3)
        ok = ok and (dtol is None or dd <= dtol)
        msg += f"; tube OD {a['od_mm']:g} vs {b['od_mm']:g} mm" + (f" (tolerance {dtol:g} mm)" if dtol is not None else "")
    return ok, det, msg


def _cmp_pockets(a, b, tol):
    ka = {c["label"]: c for c in a}
    kb = {c["label"]: c for c in b}
    issues = []
    for lab in sorted(set(ka) | set(kb), key=str):
        x, y = ka.get(lab), kb.get(lab)
        if x is None or y is None:
            issues.append(f"'{lab}' only in {'the reference' if y is None else 'this variant'}")
            continue
        if x["component_id"] != y["component_id"]:
            issues.append(f"'{lab}' is {y['component_id']} here but {x['component_id']} in the reference")
        for k in ("span_mm", "chord_x_mm"):
            if x[k] is not None and y[k] is not None and abs(x[k] - y[k]) > tol:
                issues.append(f"'{lab}' {k[:-3]} {y[k]:g} vs {x[k]:g} mm")
        if x["rotate_90"] != y["rotate_90"]:
            issues.append(f"'{lab}' rotation differs")
    return not issues, {"issues": issues}, ("; ".join(issues) if issues else f"{len(ka)} pocket(s) identical within {tol:g} mm")


def _cmp_hinges(a, b, tol):
    ka = {c["name"]: c for c in a}
    kb = {c["name"]: c for c in b}
    issues = []
    for nm in sorted(set(ka) | set(kb), key=str):
        x, y = ka.get(nm), kb.get(nm)
        if x is None or y is None:
            issues.append(f"'{nm}' only in {'the reference' if y is None else 'this variant'}")
            continue
        for k in ("span_mm", "hinge_line_x_mm"):
            dv = max((abs(p - q) for p, q in zip(x[k], y[k])), default=0.0)
            if len(x[k]) != len(y[k]) or dv > tol:
                issues.append(f"'{nm}' {k} {y[k]} vs {x[k]} (deviation {dv:.2f} mm)")
    return not issues, {"issues": issues}, ("; ".join(issues) if issues else f"{len(ka)} hinge line(s) identical within {tol:g} mm")


def _cmp_holes(a, b, tol, dtol):
    issues = []
    used: set[int] = set()
    for h in a:
        best, bd = None, None
        for j, g in enumerate(b):
            if j in used or g["kind"] != h["kind"]:
                continue
            d = math.dist(h["location_mm"], g["location_mm"])
            if bd is None or d < bd - 1e-12:
                best, bd = j, d
        if best is None or bd > tol:
            issues.append(f"{h['kind']} at {h['location_mm']} has no counterpart within {tol:g} mm")
            continue
        used.add(best)
        g = b[best]
        if dtol is not None and h["diameter_mm"] is not None and g["diameter_mm"] is not None and abs(h["diameter_mm"] - g["diameter_mm"]) > dtol:
            issues.append(f"{h['kind']} at {h['location_mm']}: diameter {g['diameter_mm']:g} vs {h['diameter_mm']:g} mm")
    for j, g in enumerate(b):
        if j not in used:
            issues.append(f"extra {g['kind']} at {g['location_mm']}")
    return not issues, {"issues": issues, "count": [len(a), len(b)]}, ("; ".join(issues[:8]) + (" ..." if len(issues) > 8 else "")
                                                                         if issues else f"{len(a)} hole(s) identical within {tol:g} mm")


LABEL = {"root_joint": "wing root joint", "spar": "spar position", "component_pockets": "servo / component pockets",
         "hinge_lines": "hinge lines", "mounting_holes": "mounting holes"}
FIX = {"root_joint": "Generate every variant from the same confirmed upload and keep the root station and outer mould line identical; "
                     "check the generators' root trim rules for this variant.",
       "spar": "Use one spar rule (structure.yaml spar_rules, same location_pct_chord and tube) for every variant method, or accept "
               "separate spar tubes and fuselage sleeves per variant.",
       "component_pockets": "Propagate the component list to all variants (POST /api/variant-sets/{id}/propagate) or mark the variant diverged.",
       "hinge_lines": "Propagate the control-surface list to all variants (POST /api/variant-sets/{id}/propagate) or mark the variant diverged.",
       "mounting_holes": "Use the same joint (screws, inserts, pins) in every variant, or document separate fuselage fittings per variant."}
MISSING_IS_MISMATCH = ("component_pockets", "hinge_lines")


def compare(snaps: list[dict], reference: str, var_rules, all_keys: list[str] | None = None) -> list[dict]:
    """Findings comparing every variant's interfaces with the reference variant. snaps: [{key, summary, parts}] in rule order
    (READY designs only); all_keys: every variant of the set (variants without a design make the check WARN, not PASS)."""
    out: list[dict] = []
    ifcs = {s["key"]: extract(s, var_rules) for s in snaps}
    ref = ifcs.get(reference)
    others = [s["key"] for s in snaps if s["key"] != reference]
    for rule in var_rules.interfaces:
        kind, tol, dtol = rule.interface, rule.position_tolerance_mm, rule.diameter_tolerance_mm
        check = f"variant.interface.{kind}"
        if ref is None:
            out.append(finding(check, rule.severity_when_not_modelled, f"Reference variant '{reference}' has no design to compare with.", rule,
                               reference=reference, fix="Generate the reference variant (or choose another reference)."))
            continue
        if all(ifcs[k][kind] is None for k in ifcs) and not [k for k in (all_keys or []) if k not in ifcs]:
            out.append(finding(check, "PASS", f"No {LABEL[kind]} in any variant of this set; nothing to keep identical.", rule, reference=reference))
            continue
        if not others:
            missing = [k for k in (all_keys or []) if k not in ifcs]
            out.append(finding(check, rule.severity_when_not_modelled if missing else "PASS",
                               (f"Not compared: {', '.join(missing)} ha{'s' if len(missing) == 1 else 've'} no READY design, so the {LABEL[kind]} "
                                "cannot be checked for identity yet." if missing else
                                f"Only one variant in the set; the {LABEL[kind]} has nothing to be compared with."), rule, reference=reference,
                               fix="Fix the failed variant designs (see variant.design findings) and propagate again." if missing else ""))
            continue
        for k in others:
            a, b = ref[kind], ifcs[k][kind]
            if a is None and b is None:
                out.append(finding(check, "PASS", f"No {LABEL[kind]} in '{k}' or '{reference}'; nothing to keep identical.", rule,
                                   variant=k, reference=reference))
                continue
            if a is None or b is None:
                missing_in = reference if a is None else k
                st = rule.severity_on_mismatch if kind in MISSING_IS_MISMATCH else rule.severity_when_not_modelled
                out.append(finding(check, st, f"{LABEL[kind].capitalize()}: present in '{k if a is None else reference}' but not modelled in "
                                              f"'{missing_in}', so they cannot be checked for identity.", rule, variant=k, reference=reference,
                                   fix=FIX[kind], details={"reference": a, "variant": b}))
                continue
            if kind == "root_joint":
                ok, det, msg = _cmp_root(a, b, tol)
            elif kind == "spar":
                ok, det, msg = _cmp_spar(a, b, tol, dtol)
            elif kind == "component_pockets":
                ok, det, msg = _cmp_pockets(a, b, tol)
            elif kind == "hinge_lines":
                ok, det, msg = _cmp_hinges(a, b, tol)
            else:
                ok, det, msg = _cmp_holes(a, b, tol, dtol)
            out.append(finding(check, "PASS" if ok else rule.severity_on_mismatch,
                               f"{LABEL[kind].capitalize()} of '{k}' vs reference '{reference}': " + ("identical - " if ok else "DIFFERENT - ") + msg,
                               rule, variant=k, reference=reference, fix="" if ok else FIX[kind],
                               details={**det, "reference": a, "variant": b}))
    return out


def assembly_findings(keys: list[str], reference: str, var_rules) -> list[dict]:
    """Assembly variant sets map materials / processes onto the SAME confirmed bodies: interfaces are identical by construction."""
    return [finding(f"variant.interface.{r.interface}", "PASS",
                    f"{LABEL[r.interface].capitalize()}: every variant uses the same confirmed bodies (geometry unchanged; only material and "
                    f"process differ), so the interface is identical by construction in {', '.join(keys)}.", r, reference=reference)
            for r in var_rules.interfaces]
