"""Key characteristics per part, interface and finished unit, from the generated features (rule ids, positions), the DFM
measurements and the balance report. Pure and deterministic: parts in part-number order, features in stored order.

Tolerance of one characteristic (QLT-CHR-* tolerance_basis, QLT-TOL-001):
  process         T = achievable_tolerance_mm of the part's DFM process (+ length_growth_per_100_mm_mm x size / 100 when the
                      kind grows_with_size)
  functional      T = functional_tolerance_mm
  tighter_of_both T = min(functional, process); a functional tolerance tighter than the process can hold is flagged
                      (secondary operation: jig drill / ream, or a more capable process)
  flatness_model  T = flatness_per_100_mm_mm x length / 100
  mass_pct        T = tolerance_pct x nominal mass / 100
  balance         from balance.yaml (BAL-CG-001, BAL-MASS-001) and weigh_and_balance (QLT-MCG-001)
Gauge (QLT-GAU-001): band = upper - lower; the first gauge in the preference order that measures this kind of quantity, covers
its size and has accuracy <= band / preferred ratio (10:1); else the first with accuracy <= band / minimum ratio (4:1, WARN);
else none (WARN).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

PART_KINDS_HARDWARE = {"fastener", "dowel_pin", "component", "spar_sleeve"}
UPLOAD_ROLE_CATEGORY = {"skin": "shell", "rib_plate": "plate", "core": "core", "spar_tube": "tube", "hardware": "hardware",
                        "block": "generic", "complex": "generic", "unknown": "generic", "wing": "lifting_segment",
                        "horizontal_tail": "lifting_segment", "vertical_tail": "lifting_segment", "control_surface": "control_surface",
                        "fuselage": "shell", "component": "hardware"}
CLASS_ORDER = {"critical": 0, "major": 1, "minor": 2}
HOLE_KINDS = {"mount_hole": "fastener", "bolt_hole": "fastener", "screw_hole": "fastener", "insert_hole": "fastener"}


@dataclass
class QPart:
    """One part as the quality plan sees it (design part or confirmed upload body)."""
    part_no: str
    name: str
    kind: str = ""                          # design part kind, or the upload role / part class
    qty: int = 1                            # per aircraft (mirror copies included)
    material_id: Optional[str] = None
    purchased: bool = False
    bbox_mm: Optional[list] = None
    features: list = field(default_factory=list)
    mass_g: Optional[float] = None
    process_id: Optional[str] = None        # DFM process whose achievable tolerance applies
    process_note: str = ""
    geometry: Optional[dict] = None         # dronecad.dfm.plan._geo_summary (extents, wall, plate, tube)
    source: str = "design"                  # design | upload
    machining: Optional[dict] = None        # CNC machined part: {machine, class, critical_features} (dronecad.cnc, cnc.yaml CNC-QC-*)


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def extents(p: QPart) -> list[float]:
    g = p.geometry or {}
    b = g.get("bbox_mm") or p.bbox_mm
    if b and len(b) == 6:
        return [abs(b[3] - b[0]), abs(b[4] - b[1]), abs(b[5] - b[2])]
    return [0.0, 0.0, 0.0]


def category(p: QPart, wing_like: bool) -> str:
    kinds = {f.get("kind") for f in p.features}
    g = p.geometry or {}
    if p.source == "upload":
        c = UPLOAD_ROLE_CATEGORY.get(p.kind, "generic")
        if c == "generic" and g.get("tube"):
            return "tube"
        if c == "generic" and g.get("plate"):
            return "plate"
        return c
    if p.kind == "spar_tube":
        return "tube"
    if p.kind in PART_KINDS_HARDWARE:
        return "hardware"
    if "hatch_cover" in kinds:
        return "hatch_cover"
    if kinds & {"hinge_nose", "control_horn"} or "-CS" in p.part_no and p.kind == "print_segment":
        return "control_surface"
    if p.kind in ("rib", "spar_cap", "spar_web") or g.get("plate"):
        return "plate"
    if p.kind == "skin":
        return "shell"
    if p.kind == "foam_core":
        return "core"
    if p.kind == "print_segment":
        return "lifting_segment" if wing_like else "shell"
    return "generic"


# ------------------------------------------------------------------ datums
def _datum_available(name: str, p: QPart, cat: str, summary: dict) -> Optional[tuple[str, Optional[list]]]:
    kinds = [f.get("kind") for f in p.features]
    b = (p.geometry or {}).get("bbox_mm") or p.bbox_mm
    g = p.geometry or {}
    if not b:
        b = [0, 0, 0, 0, 0, 0]
    if name == "root_plane" and cat in ("lifting_segment", "control_surface", "core", "shell"):
        return f"Root / inboard joint face, plane Y = {b[1]:.1f} mm", [None, _r(b[1], 2), None]
    if name == "spar_axis":
        f = next((f for f in p.features if f.get("kind") in ("spar_hole", "spar_channel", "sleeve_bore", "spar_boss")), None)
        if f is not None or (cat == "lifting_segment" and summary.get("spar_axis_mm")):
            ax = summary.get("spar_axis_mm")
            return ("Spar axis" + (f" (through {[_r(v, 1) for v in ax[0]]} -> {[_r(v, 1) for v in ax[1]]} mm)" if ax else "")), (f or {}).get("location_mm")
    if name == "chord_line" and cat in ("lifting_segment", "control_surface", "core"):
        return f"Root chord line (LE x {b[0]:.1f} to TE x {b[3]:.1f} mm at the root face)", [_r(b[0], 2), _r(b[1], 2), None]
    if name == "hinge_axis":
        f = next((f for f in p.features if f.get("kind") in ("hinge_nose", "hinge_lug", "hinge_pin")), None)
        if f is not None:
            return "Hinge axis (pin axis of the control-surface hinge)", f.get("location_mm")
    if name == "tube_axis" and (cat == "tube" or g.get("tube") or p.kind in ("spar_tube", "dowel_pin")):
        return "Tube / pin axis", None
    if name == "tube_root_end" and (cat == "tube" or g.get("tube")):
        return f"Tube root end face (Y = {b[1]:.1f} mm)", [None, _r(b[1], 2), None]
    if name == "plate_face" and (cat in ("plate", "hatch_cover") or g.get("plate")):
        return "Largest flat face (plate face)", None
    if name == "first_hole_axis":
        f = next((f for f in p.features if f.get("kind") in ("pin_hole", "spar_hole", "mount_hole", "bolt_hole", "screw_hole", "quick_release_hole",
                                                         "tube_cross_hole", "insert_hole")), None)
        if f is not None:
            return f"Axis of the first {f['kind'].replace('_', ' ')} ({f.get('rule_id')})", f.get("location_mm")
    if name == "leading_edge" and cat in ("lifting_segment", "plate", "shell", "core"):
        return f"Leading-edge tangent plane X = {b[0]:.1f} mm", [_r(b[0], 2), None, None]
    if name == "parting_plane" and "mould_split" in kinds:
        return "Mould parting plane (chord-line split)", None
    if name == "bbox_xmin":
        return f"Plane X = {b[0]:.1f} mm (part extreme)", [_r(b[0], 2), None, None]
    if name == "bbox_ymin":
        return f"Plane Y = {b[1]:.1f} mm (part extreme)", [None, _r(b[1], 2), None]
    if name == "bbox_zmin":
        return f"Plane Z = {b[2]:.1f} mm (part extreme)", [None, None, _r(b[2], 2)]
    return None


def datum_scheme(p: QPart, cat: str, q, summary: dict) -> dict:
    ds = q.datum_schemes
    sch = ds.for_category(cat)
    out, notes, used = [], [], set()
    for label, cands in (("A", sch.primary), ("B", sch.secondary), ("C", sch.tertiary)):
        pick = None
        for i, c in enumerate(cands):
            if c in used:
                continue
            got = _datum_available(c, p, cat, summary)
            if got:
                pick = (c, got, i)
                break
        if pick is None:
            notes.append(f"No candidate for datum {label} is available on this part ({', '.join(cands)}); define it on the drawing.")
            continue
        c, (desc, loc), i = pick
        used.add(c)
        if i > 0:
            notes.append(f"Datum {label}: '{cands[0]}' is not available on this part; '{c}' is used.")
        out.append({"label": label, "feature": c, "description": desc, "location_mm": loc})
    return {"category": cat, "scheme_category": sch.category, "rule_id": ds.rule_id, "rule_version": ds.version, "datums": out, "notes": notes}


# ------------------------------------------------------------------ tolerance and gauge
def process_tolerance(p: QPart, dfm) -> tuple[Optional[float], Optional[object]]:
    if dfm is None or not p.process_id:
        return None, None
    proc = next((x for x in dfm.processes if x.id == p.process_id), None)
    return (None, None) if proc is None else (float(proc.achievable_tolerance_mm), proc)


def tolerance_for(rule, p: QPart, nominal: float, size_mm: float, dfm, tm) -> dict:
    """{'tol', 'source', 'rule_ids', 'capability'} for a +/- symmetric tolerance. tol None = unknown."""
    pt, proc = process_tolerance(p, dfm)
    grow = tm.length_growth_per_100_mm_mm * size_mm / 100.0 if (rule is not None and rule.grows_with_size and pt is not None) else 0.0
    ptot = None if pt is None else pt + grow
    rids = [proc.rule_id] if proc is not None else []
    psrc = None if proc is None else (f"process {proc.id} +/-{pt:g} mm ({proc.rule_id})" + (f" + {tm.length_growth_per_100_mm_mm:g} mm per 100 mm x "
                                                                                       f"{size_mm:.0f} mm ({tm.rule_id})" if grow else ""))
    if grow:
        rids.append(tm.rule_id)
    basis = rule.tolerance_basis if rule is not None else "process"
    cap = "process_capable"
    if basis == "process":
        return {"tol": ptot, "source": psrc or "process tolerance unknown (no DFM process for this part)", "rule_ids": rids,
                "capability": cap if ptot is not None else "unknown"}
    if basis == "functional":
        return {"tol": rule.functional_tolerance_mm, "source": f"functional +/-{rule.functional_tolerance_mm:g} mm ({rule.rule_id})",
                "rule_ids": [], "capability": "specified"}
    if basis == "tighter_of_both":
        f = rule.functional_tolerance_mm
        if ptot is None:
            return {"tol": f, "source": f"functional +/-{f:g} mm ({rule.rule_id}); process tolerance unknown", "rule_ids": [], "capability": "unknown"}
        if f < ptot - 1e-12:
            return {"tol": f, "source": f"functional +/-{f:g} mm ({rule.rule_id}) is tighter than the {psrc}", "rule_ids": rids,
                    "capability": "needs_secondary_operation", "process_tol": _r(ptot, 4)}
        return {"tol": ptot, "source": psrc, "rule_ids": rids, "capability": cap}
    if basis == "flatness_model":
        t = tm.flatness_per_100_mm_mm * size_mm / 100.0
        return {"tol": t, "source": f"{tm.flatness_per_100_mm_mm:g} mm per 100 mm x {size_mm:.0f} mm ({tm.rule_id})", "rule_ids": [tm.rule_id],
                "capability": "unknown"}
    if basis == "mass_pct":
        t = abs(nominal) * rule.tolerance_pct / 100.0
        return {"tol": t, "source": f"+/-{rule.tolerance_pct:g} % of the nominal mass ({rule.rule_id})", "rule_ids": [], "capability": "unknown"}
    return {"tol": None, "source": "balance rules", "rule_ids": [], "capability": "unknown"}


def pick_gauge(q, measurement: str, band: Optional[float], size: float, order: list[str]) -> dict:
    gr = q.gauging
    if band is None or band <= 0:
        return {"gauge": None, "rule_id": None, "ratio": None, "required_accuracy": None, "rule": None, "note": "no tolerance band"}
    req10 = band / gr.preferred_tolerance_to_accuracy_ratio
    req4 = band / gr.minimum_tolerance_to_accuracy_ratio
    cands = []
    for gid in order:
        g = q.gauge(gid)
        if g is None or measurement not in g.measures:
            continue
        acc = g.accuracy_g if measurement == "mass" else g.accuracy_mm
        rng = g.max_capacity_g if measurement == "mass" else g.max_range_mm
        if rng is not None and size > rng + 1e-9:
            continue
        cands.append((g, acc))
    for need, label in ((req10, f"{gr.preferred_tolerance_to_accuracy_ratio:g}:1"), (req4, f"{gr.minimum_tolerance_to_accuracy_ratio:g}:1")):
        for g, acc in cands:
            if acc <= need + 1e-12:
                return {"gauge": g.id, "gauge_type": g.gauge_type, "data": g.data, "rule_id": g.rule_id, "accuracy": acc,
                        "ratio": _r(band / acc, 2), "required_accuracy": _r(req10, 5), "minimum_accuracy": _r(req4, 5), "rule": label, "note": ""}
    return {"gauge": None, "rule_id": None, "ratio": None, "required_accuracy": _r(req10, 5), "minimum_accuracy": _r(req4, 5), "rule": None,
            "note": f"No gauge in quality.yaml measures '{measurement}' over {size:g} with accuracy <= {req4:.4g} (band {band:.4g} / "
                    f"{gr.minimum_tolerance_to_accuracy_ratio:g})."}


# ------------------------------------------------------------------ extraction
class Builder:
    """Collects characteristics with their rule, tolerance, datums and gauges. One per (part, kind, instance)."""

    def __init__(self, rs, findings: list):
        self.rs, self.q, self.dfm = rs, rs.quality, rs.dfm
        self.tm = self.q.tolerance_model
        self.items: list[dict] = []
        self.findings = findings
        self.missing_rules: dict[str, list] = {}

    def add(self, p: QPart, kind: str, name: str, nominal: float, *, size: Optional[float] = None, loc=None, feature_rule: Optional[str] = None,
            unit: str = "mm", lower: Optional[float] = None, upper: Optional[float] = None, tol_source: Optional[str] = None,
            extra_rules: tuple = (), stage: Optional[str] = None, notes: tuple = (), datum_refs: str = "", gauge_size: Optional[float] = None,
            rule_override=None) -> dict:
        rule = rule_override if rule_override is not None else self.q.characteristic(kind)
        if rule is None:
            self.missing_rules.setdefault(kind, []).append(p.part_no)
        size_ = abs(nominal) if size is None else size
        if lower is not None and upper is not None:
            tol = {"tol": None, "source": tol_source or "", "rule_ids": list(extra_rules), "capability": "specified"}
            lo, hi = lower, upper
        else:
            tol = tolerance_for(rule, p, nominal, size_, self.dfm, self.tm)
            t = tol["tol"]
            lo, hi = (None, None) if t is None else (nominal - t, nominal + t)
        band = None if lo is None or hi is None else hi - lo
        meas = rule.measurement if rule is not None else "length"
        gsize = gauge_size if gauge_size is not None else size_
        prod_order = list(rule.gauge_preference) if rule is not None and rule.gauge_preference else list(self.q.gauging.production_preference)
        prod = pick_gauge(self.q, meas, band, gsize, prod_order)
        fai = pick_gauge(self.q, meas, band, gsize, list(self.q.gauging.fai_preference))
        rids = []
        for x in ([rule.rule_id] if rule is not None else []) + ([feature_rule] if feature_rule else []) + tol["rule_ids"] + list(extra_rules) \
                + [self.q.gauging.rule_id] + [g["rule_id"] for g in (prod, fai) if g.get("rule_id")]:
            if x and x not in rids:
                rids.append(x)
        c = {"key": f"{p.part_no}|{kind}|{sum(1 for i in self.items if i['part_no'] == p.part_no and i['kind'] == kind) + 1}",
             "part_no": p.part_no, "part_name": p.name, "kind": kind, "name": name,
             "classification": rule.classification if rule is not None else "minor", "classification_rule_id": rule.rule_id if rule else None,
             "measurement": meas, "unit": unit, "nominal": _r(nominal, 4),
             "tol_minus": None if lo is None else _r(nominal - lo, 4), "tol_plus": None if hi is None else _r(hi - nominal, 4),
             "lower": _r(lo, 4), "upper": _r(hi, 4), "band": _r(band, 4), "tolerance_source": tol["source"], "capability": tol["capability"],
             "process_tol": tol.get("process_tol"), "process": p.process_id, "location_mm": loc, "datum_refs": datum_refs,
             "stage": stage or (rule.stage if rule is not None else "part"), "spc_candidate": bool(rule.spc_candidate) if rule is not None else False,
             "gauge": prod, "fai_gauge": fai, "rule_ids": rids, "notes": list(notes), "qty": p.qty, "_i": len(self.items)}
        self.items.append(c)
        return c


def _loc(f):
    l = f.get("location_mm")
    return [_r(v, 2) for v in l] if l else None


def _fmt_loc(l):
    return "" if not l else " at (" + ", ".join("-" if v is None else f"{v:.1f}" for v in l) + ") mm"


def part_characteristics(B: Builder, p: QPart, cat: str, wing_like: bool, summary: dict, datums: dict) -> None:
    """Every characteristic of one part. Purchased hardware gets only what is checked at incoming (diameters)."""
    rs, q, tm = B.rs, B.q, B.tm
    ext = extents(p)
    big = max(ext) if ext else 0.0
    dref = "|".join(d["label"] for d in datums["datums"])
    made = not p.purchased
    g = p.geometry or {}
    feats = p.features
    fk = [f.get("kind") for f in feats]

    # --- purchased tube: OD, length, cross holes, straightness
    if cat == "tube":
        tf = next((f for f in feats if f.get("kind") == "spar_tube"), None)
        od = (tf or {}).get("params", {}).get("od_mm") or (g.get("tube") or {}).get("od_mm")
        ln = (tf or {}).get("params", {}).get("length_mm") or (g.get("tube") or {}).get("length_mm") or big
        fr = (tf or {}).get("rule_id")
        if od:
            B.add(p, "tube_outer_diameter", f"Tube outer diameter Ø{od:g}", od, feature_rule=fr, datum_refs="A")
        if ln:
            B.add(p, "tube_length", f"Tube length {ln:.1f}", ln, feature_rule=fr, datum_refs="B")
            if ln >= tm.long_part_min_length_mm:
                B.add(p, "straightness", f"Tube straightness over {ln:.0f}", 0.0, size=ln, gauge_size=ln, datum_refs="A")
        for f in feats:
            if f.get("kind") == "tube_cross_hole":
                pr = f.get("params", {})
                B.add(p, "qr_hole_diameter", f"Tube cross hole Ø{pr.get('diameter_mm'):g}", pr.get("diameter_mm"), feature_rule=f.get("rule_id"),
                      loc=_loc(f), datum_refs="A")
                B.add(p, "tube_cross_hole_position", f"Cross hole position {pr.get('from_root_end_mm'):g} from the root end", pr.get("from_root_end_mm"),
                      feature_rule=f.get("rule_id"), loc=_loc(f), datum_refs="A|B", gauge_size=ln)
        return

    # --- purchased pins (dowels, hinge pins, quick-release pins)
    if p.purchased:
        bb = g.get("bbox_mm") or p.bbox_mm
        cen = [_r((bb[i] + bb[i + 3]) / 2, 2) for i in range(3)] if bb else None
        for f in feats:
            k, pr = f.get("kind"), f.get("params", {})
            if k in ("dowel_pin", "hinge_pin") and pr.get("diameter_mm"):
                B.add(p, "pin_diameter", f"{'Hinge' if k == 'hinge_pin' else 'Dowel'} pin diameter Ø{pr['diameter_mm']:g}", pr["diameter_mm"],
                      feature_rule=f.get("rule_id"), datum_refs="A", loc=cen)
            if k == "fastener" and pr.get("fastener_id") and pr.get("tool_free"):
                try:
                    fl = rs.fastener(pr["fastener_id"])
                except StopIteration:
                    fl = None
                if fl is not None:
                    B.add(p, "pin_diameter", f"Quick-release pin shank Ø{fl.thread_diameter_mm:g} ({fl.id})", fl.thread_diameter_mm,
                          feature_rule=f.get("rule_id"), extra_rules=(fl.rule_id,), datum_refs="A", loc=cen)
        return

    # --- made parts: envelope, wall / plate, flatness / straightness, airfoil, part mass
    if made and ext and big > 0:
        for ax, v in zip("XYZ", ext):
            if v > 0:
                B.add(p, "envelope", f"Overall size along {ax}: {v:.1f}", v, datum_refs=dref)
    wall = g.get("wall") or {}
    shell = next((f for f in feats if f.get("kind") in ("shell", "skin")), None)
    if g.get("plate"):
        t = g.get("plate_thickness_mm")
        if t:
            B.add(p, "plate_thickness", f"Plate thickness {t:g}", t, datum_refs="A")
        B.add(p, "flatness", f"Flatness of the plate face over {big:.0f}", 0.0, size=big, gauge_size=big, datum_refs="A")
    elif cat not in ("hardware",):
        nom = (shell or {}).get("params", {}).get("skin_thickness_mm") or (shell or {}).get("params", {}).get("thickness_mm") or wall.get("median_mm")
        if nom:
            loc = wall.get("min_location_mm")
            src = f"design {shell['kind']} feature ({shell.get('rule_id')})" if shell else "DFM median wall measurement"
            B.add(p, "wall_thickness", f"Wall / skin thickness {nom:g} at the thinnest measured spot", nom, feature_rule=(shell or {}).get("rule_id"),
                  loc=[_r(v, 2) for v in loc] if loc else None, datum_refs=dref,
                  notes=(f"Nominal from the {src}; DFM measured min {wall.get('min_mm')} / 10th percentile {wall.get('p10_mm')} mm.",))
    if made and big >= tm.long_part_min_length_mm and not g.get("plate"):
        B.add(p, "straightness", f"Straightness along the longest axis over {big:.0f} (warpage)", 0.0, size=big, gauge_size=big, datum_refs="A")
    if cat in ("lifting_segment", "control_surface", "core") or (cat == "shell" and wing_like and p.kind == "skin"):
        b = g.get("bbox_mm") or p.bbox_mm
        if b:
            n = tm.airfoil_stations_count
            chord = abs(b[3] - b[0])
            for i in range(1, n + 1):
                y = b[1] + (b[4] - b[1]) * i / (n + 1)
                B.add(p, "airfoil_profile", f"Airfoil profile at station Y = {y:.1f} (deviation from the CAD section)", 0.0, size=chord,
                      gauge_size=chord, loc=[None, _r(y, 2), None], extra_rules=(tm.rule_id,), datum_refs=dref)

    # interface planes of lifting segments: root face + every joint face that carries joint features
    if cat in ("lifting_segment", "core"):
        b = g.get("bbox_mm") or p.bbox_mm
        ys = []
        if b:
            ys.append((round(b[1], 1), "root / inboard face"))
        for f in feats:
            if f.get("kind") in ("tongue", "groove", "pin_hole", "mount_pad") and f.get("location_mm"):
                y = round(float(f["location_mm"][1]), 1)
                if all(abs(y - yy) > 2.0 for yy, _ in ys):
                    ys.append((y, f"joint face ({f.get('rule_id')})"))
        span = abs(b[3] - b[0]) if b else big
        for y, what in ys:
            B.add(p, "interface_flatness", f"Flatness of the {what} at Y = {y:.1f}", 0.0, size=span, gauge_size=span,
                  loc=[None, y, None], datum_refs="A")

    # --- feature-derived characteristics
    hng = next((x for x in rs.joints.joint_types if x.joint_type == "pin_hinge"), None)
    snp = next((x for x in rs.joints.joint_types if x.joint_type == "snap_fit"), None)
    for f in feats:
        k, pr, fr, loc = f.get("kind"), f.get("params", {}) or {}, f.get("rule_id"), _loc(f)
        L = _fmt_loc(loc)
        if k in ("spar_hole", "spar_channel", "sleeve_bore"):
            d = pr.get("hole_diameter_mm") or pr.get("diameter_mm")
            if d:
                B.add(p, "spar_bore_diameter", f"Spar socket bore Ø{d:g}{L}", d, feature_rule=fr, loc=loc, datum_refs="A")
                if loc:
                    B.add(p, "spar_bore_position", f"Spar socket position{L}", 0.0, feature_rule=fr, loc=loc, datum_refs=dref, gauge_size=big,
                          notes=("Nominal 0 = true position from the CAD; tolerance is the allowed deviation.",))
        elif k == "pin_hole" and pr.get("diameter_mm"):
            B.add(p, "pin_hole_diameter", f"Pin hole Ø{pr['diameter_mm']:g}{L}", pr["diameter_mm"], feature_rule=fr, loc=loc, datum_refs="A")
            B.add(p, "pin_hole_position", f"Pin hole position{L}", 0.0, feature_rule=fr, loc=loc, datum_refs=dref, gauge_size=big)
        elif k == "quick_release_hole" and pr.get("diameter_mm"):
            B.add(p, "qr_hole_diameter", f"Quick-release pin hole Ø{pr['diameter_mm']:g}{L}", pr["diameter_mm"], feature_rule=fr, loc=loc, datum_refs="A")
            B.add(p, "qr_hole_position", f"Quick-release pin hole position{L}", 0.0, feature_rule=fr, loc=loc, datum_refs=dref, gauge_size=big)
        elif k in HOLE_KINDS and pr.get("diameter_mm"):
            B.add(p, "fastener_hole_diameter", f"{k.replace('_', ' ').capitalize()} Ø{pr['diameter_mm']:g}{L}", pr["diameter_mm"], feature_rule=fr, loc=loc,
                  datum_refs="A")
            if loc:
                B.add(p, "fastener_hole_position", f"{k.replace('_', ' ').capitalize()} position{L}", 0.0, size=big, feature_rule=fr, loc=loc,
                      datum_refs=dref, gauge_size=big)
        elif k == "hinge_lug" and hng is not None:
            pd = pr.get("pin_diameter_mm") or hng.parameters.get("pin_diameter_mm")
            bore = pd + 2 * hng.parameters.get("fit_clearance_mm", 0.0)
            B.add(p, "hinge_bore_diameter", f"Hinge lug bore Ø{bore:g}{L}", bore, feature_rule=fr, loc=loc, datum_refs="A",
                  notes=(f"Bore = pin Ø{pd:g} + 2 x fit clearance {hng.parameters.get('fit_clearance_mm', 0.0):g} ({hng.rule_id}).",))
            B.add(p, "hinge_line_position", f"Hinge line (lug bore axis) position{L}", 0.0, feature_rule=fr, loc=loc, datum_refs=dref, gauge_size=big)
        elif k == "control_surface_cut":
            B.add(p, "hinge_line_position", f"Control-surface cut-out edge position ('{pr.get('name')}'){L}", 0.0, feature_rule=fr, loc=loc,
                  datum_refs=dref, gauge_size=big)
        elif k == "hinge_nose":
            B.add(p, "hinge_line_position", f"Control-surface nose / hinge bore position{L}", 0.0, feature_rule=fr, loc=loc, datum_refs=dref, gauge_size=big)
            if pr.get("gap_mm") is not None:
                gap, gr = pr["gap_mm"], q.characteristic("hinge_gap")
                ck = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
                lo_ck = float(ck.parameters.get("min_clearance_mm")) if ck is not None and "min_clearance_mm" in ck.parameters else None
                t_ = gr.functional_tolerance_mm if gr is not None and gr.functional_tolerance_mm else None
                if t_ is not None:
                    lo_ = gap - t_ if lo_ck is None else max(gap - t_, lo_ck)
                    B.add(p, "hinge_gap", f"Hinge gap control surface to wing (feeler, 3 stations){L}", gap, feature_rule=fr, loc=loc, gauge_size=gap,
                          lower=lo_, upper=gap + t_, extra_rules=tuple(x for x in (ck.rule_id if ck else None,) if x),
                          tol_source=f"+/-{t_:g} mm ({gr.rule_id})" + (f", lower limit not below the {ck.rule_id} minimum clearance {lo_ck:g} mm" if lo_ck is not None else ""))
                else:
                    B.add(p, "hinge_gap", f"Hinge gap control surface to wing (feeler, 3 stations){L}", gap, feature_rule=fr, loc=loc, gauge_size=gap)
        elif k == "control_horn" and pr.get("hole_diameter_mm"):
            nh = int(pr.get("hole_count", 1) or 1)
            B.add(p, "linkage_hole_diameter", f"Control horn hole{f's ({nh})' if nh > 1 else ''} Ø{pr['hole_diameter_mm']:g}{L}", pr["hole_diameter_mm"], feature_rule=fr, loc=loc, datum_refs="A")
        elif k == "arm_slot" and pr.get("width_mm"):
            B.add(p, "servo_arm_slot_width", f"Servo arm slot width {pr['width_mm']:g}{L}", pr["width_mm"], feature_rule=fr, loc=loc, datum_refs=dref)
        elif k == "tongue" and pr.get("width_mm"):
            B.add(p, "tongue_width", f"Tongue width {pr['width_mm']:g}{L}", pr["width_mm"], feature_rule=fr, loc=loc, datum_refs=dref)
        elif k == "groove" and pr.get("width_mm"):
            B.add(p, "groove_width", f"Groove width {pr['width_mm']:g}{L}", pr["width_mm"], feature_rule=fr, loc=loc, datum_refs=dref)
        elif k == "snap_barb" and pr.get("protrusion_mm"):
            B.add(p, "snap_barb_protrusion", f"Snap barb protrusion {pr['protrusion_mm']:g}{L}", pr["protrusion_mm"], feature_rule=fr, loc=loc, datum_refs=dref)
        elif k == "hatch_cover":
            for ax, v in zip("XY", ext[:2]):
                B.add(p, "hatch_cover_outline", f"Hatch cover outline along {ax}: {v:.2f}", v, feature_rule=fr, loc=loc, datum_refs=dref)
            mode = next((x.get("params", {}).get("mode") for x in feats if x.get("kind") == "hatch_retention"), None)
            if mode == "snap" and snp is not None:
                c = snp.parameters.get("fit_clearance_mm", 0.0)
                for ax, v in zip("XY", ext[:2]):
                    B.add(p, "hatch_opening", f"Hatch opening along {ax} for '{pr.get('for')}': {v + 2 * c:.2f}", v + 2 * c, feature_rule=snp.rule_id,
                          loc=loc, datum_refs=dref, notes=(f"Opening = cover outline + 2 x fit clearance {c:g} mm ({snp.rule_id}), the generator's "
                                                           "construction; measured in the wing frame.",))

    # --- part mass (made parts above the minimum)
    mcg = q.weigh_and_balance
    if made and p.mass_g is not None and p.mass_g >= mcg.part_mass_min_g:
        B.add(p, "part_mass", f"Part mass {p.mass_g:.1f} g", p.mass_g, unit="g", extra_rules=(mcg.rule_id,), datum_refs="")


def mating_interfaces(B: Builder, parts: list[QPart], pairs: list[tuple[int, int]]) -> None:
    """Uploads: one interface characteristic per pair of touching parts (bounding boxes within the DFM contact gap)."""
    for i, j in pairs:
        a, b = parts[i], parts[j]
        ba = (a.geometry or {}).get("bbox_mm") or a.bbox_mm
        bb = (b.geometry or {}).get("bbox_mm") or b.bbox_mm
        if not ba or not bb:
            continue
        lo = [max(ba[k], bb[k]) for k in range(3)]
        hi = [min(ba[k + 3], bb[k + 3]) for k in range(3)]
        c = [_r((lo[k] + hi[k]) / 2, 1) for k in range(3)]
        span = max(max(extents(a)), max(extents(b)))
        loose = a if (process_tolerance(a, B.dfm)[0] or 0.0) >= (process_tolerance(b, B.dfm)[0] or 0.0) else b
        B.add(loose, "mating_interface_position", f"Mating interface {a.part_no} / {b.part_no} position at ({c[0]}, {c[1]}, {c[2]}) mm", 0.0,
              size=span, loc=c, gauge_size=span, datum_refs="A|B|C", extra_rules=(B.dfm.assembly.rule_id,) if B.dfm else (),
              notes=(f"Touching bounding boxes (DFM contact gap). Tolerance from the looser process of the two parts.",))


def final_characteristics(B: Builder, unit: QPart, balance: Optional[dict], unit_mass_g: Optional[float], findings: list) -> None:
    """Weigh-and-balance acceptance of every finished aircraft (QLT-MCG-001 + BAL-CG-001 / BAL-MASS-001)."""
    q = B.q
    mcg = q.weigh_and_balance
    if balance:
        env = balance.get("envelope") or {}
        m = balance.get("total_mass_g")
        if m:
            t = m * mcg.unit_mass_tolerance_pct / 100.0
            hi = m + t
            note = []
            mx = env.get("max_total_mass_g")
            if mx is not None and hi > mx:
                note.append(f"Upper acceptance limit capped at the all-up mass limit {mx:g} g ({env.get('mass_rule_id')}).")
                hi = mx
            B.add(unit, "unit_mass", f"All-up mass {m:.0f} g (weigh every aircraft)", m, unit="g", lower=m - t, upper=hi,
                  tol_source=f"+/-{mcg.unit_mass_tolerance_pct:g} % of the predicted mass ({mcg.rule_id})" + (f", capped at {mx:g} g" if hi == mx else ""),
                  extra_rules=tuple(x for x in (mcg.rule_id, env.get("mass_rule_id")) if x), notes=tuple(note), gauge_size=hi)
            if mx is not None and m > mx:
                findings.append(_f("quality.unit_mass", "FAIL", f"Predicted all-up mass {m:.0f} g is above the limit {mx:g} g, so every unit would be "
                                   "rejected at weigh-in.", env.get("mass_rule_id"), None, "Reduce mass (see the Balance tab) before production."))
        cg = balance.get("cg_mm")
        fx, ax = env.get("forward_x_mm"), env.get("aft_x_mm")
        if cg and fx is not None and ax is not None:
            gb = mcg.cg_guard_band_mm
            lo, hi = fx + gb, ax - gb
            B.add(unit, "unit_cg_x", f"Longitudinal CG x {cg[0]:.1f} (weigh-and-balance fixture)", cg[0], lower=lo, upper=hi,
                  tol_source=f"BAL-CG-001 envelope x {fx:g}-{ax:g} mm narrowed by the guard band {gb:g} mm ({mcg.rule_id})",
                  extra_rules=tuple(x for x in (env.get("rule_id"), mcg.rule_id) if x), gauge_size=0.0,
                  notes=(f"Acceptance in % MAC: {env.get('forward_limit_pct_mac')}-{env.get('aft_limit_pct_mac')} % less the guard band.",))
            if not (lo <= cg[0] <= hi):
                findings.append(_f("quality.unit_cg", "FAIL", f"Predicted CG x {cg[0]:.1f} mm is outside the acceptance band {lo:.1f}-{hi:.1f} mm "
                                   f"(envelope less {gb:g} mm guard band): units would be rejected at weigh-and-balance.", env.get("rule_id"), None,
                                   "Correct the balance first (Balance tab suggestion), then re-run the quality plan."))
            lat = env.get("max_lateral_offset_mm")
            if lat is not None:
                B.add(unit, "unit_cg_lateral", f"Lateral CG offset {abs(cg[1]):.1f} from the centre plane", cg[1], lower=-(lat - min(gb, lat)),
                      upper=lat - min(gb, lat), tol_source=f"BAL-CG-001 max lateral offset {lat:g} mm less the guard band ({mcg.rule_id})",
                      extra_rules=tuple(x for x in (env.get("rule_id"), mcg.rule_id) if x), gauge_size=0.0)
        else:
            findings.append(_f("quality.unit_cg", "WARN", f"No CG acceptance band: {balance.get('no_mac_reason') or 'no wing MAC reference'}.",
                               env.get("rule_id"), None, "Weigh-and-balance limits need a wing design (or wing + fuselage assembly)."))
    elif unit_mass_g:
        t = unit_mass_g * mcg.unit_mass_tolerance_pct / 100.0
        B.add(unit, "unit_mass", f"Mass of the assembly {unit_mass_g:.0f} g (sum of confirmed parts)", unit_mass_g, unit="g", lower=unit_mass_g - t,
              upper=unit_mass_g + t, tol_source=f"+/-{mcg.unit_mass_tolerance_pct:g} % of the summed part masses ({mcg.rule_id})",
              extra_rules=(mcg.rule_id,), gauge_size=unit_mass_g + t)
        findings.append(_f("quality.unit_cg", "WARN", "No CG acceptance band for an upload: the balance check (BAL-CG-001) runs on designs.",
                           mcg.rule_id, None, "Generate a design (or check the balance of the assembly) for weigh-and-balance limits."))


def _f(check, status, message, rule_id, part_no, fix="", loc=None) -> dict:
    return {"check": check, "status": status, "rule_id": rule_id, "part_no": part_no, "location_mm": loc, "message": message, "suggested_fix": fix}


def number(items: list[dict]) -> None:
    """Balloon numbers C001... in plan order (stage, part number, insertion order)."""
    st = {"incoming": 0, "part": 1, "assembly": 2, "final": 3}
    items.sort(key=lambda c: (st.get(c["stage"], 9), c["part_no"], c["_i"]))
    for i, c in enumerate(items, 1):
        c["id"] = f"C{i:03d}"
        c.pop("_i", None)



# ------------------------------------------------------------------ machined parts (cnc.yaml CNC-QC-*)
MACHINED_MEASUREMENT = {"machined_hole_diameter": "hole_diameter", "machined_hole_position": "position", "machined_bore_diameter": "hole_diameter",
                        "machined_thread": "hole_diameter", "machined_flatness": "flatness", "turned_diameter": "diameter"}


def machined_characteristics(B: Builder, p: QPart, datums: dict) -> None:
    """Hole diameter / position, bores, thread gauges, datum flatness and turned diameters of a CNC machined part, with the tolerance
    of its machine class and the gauge named by the CNC inspection rule (classification from cnc.yaml, not a quality.yaml default)."""
    from types import SimpleNamespace
    mc = p.machining or {}
    cnc = getattr(B.rs, "cnc", None)
    if not mc or cnc is None:
        return
    dref = "|".join(d["label"] for d in datums["datums"])
    for k in mc.get("critical_features") or []:
        r = cnc.inspection_rule(k["kind"])
        if r is None or k.get("tolerance_mm") is None and k["kind"] != "machined_thread":
            continue
        tol = k["tolerance_mm"] if k.get("tolerance_mm") is not None else mc.get("achievable_tolerance_mm")
        meas = MACHINED_MEASUREMENT[k["kind"]]
        ov = SimpleNamespace(rule_id=r.rule_id, version=r.version, classification=r.classification, measurement=meas, gauge_preference=None,
                             stage="part", spc_candidate=r.classification == "critical")
        nom = float(k["nominal_mm"] or 0.0)
        lo, hi = (0.0, tol) if meas in ("position", "flatness") else (nom - tol, nom + tol)
        c = B.add(p, k["kind"], k["name"], nom, loc=k.get("location_mm"), lower=lo, upper=hi, tol_source=f"machine class {mc.get('machine')} ({r.rule_id})",
                  extra_rules=(r.rule_id,), datum_refs=dref, rule_override=ov, gauge_size=max(nom, 1.0))
        if k["kind"] == "machined_thread":
            c["thread_gauge"] = k.get("note") or r.gauge        # not a quality.yaml gauge: the thread itself is accepted by the thread plug gauge
            c["notes"].append(f"Thread accepted with the {c['thread_gauge']} ({r.rule_id}); the measured band is the tap-drill (minor) diameter "
                              "of the machine class.")
        else:
            c["notes"].append(f"CNC gauge: {r.gauge}.")
