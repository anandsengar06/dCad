"""Pydantic models and cross-file checks for config/rules/workinst.yaml (assembly work instructions, joining, torque,
adhesive cure, stations, precedence, quality checkpoints, jig / fixture parameters). Optional rule file: without it the
work-instruction endpoints answer WORKINST_RULES_MISSING. Every value is PLACEHOLDER until company engineers release it.

Kept in its own module (like roles.py) so the shared models.py stays small; the JSON Schema config/schemas/workinst.schema.yaml
is the contract and tests/test_workinst.py guards the field names against drift."""
from __future__ import annotations

import re
from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, PosMm, Rule, RuleId, Strict

Seconds = Annotated[float, Field(ge=0, le=10_000_000)]
Text = Annotated[str, Field(min_length=1, max_length=600)]
Texts = Annotated[list[Text], Field(max_length=20)]
Method = Literal["screw", "heat_set_insert", "snap_fit", "press_fit", "alignment_pin", "bond", "hot_melt_weld", "insert_moulded",
                 "quick_release_pin", "hinge_pin", "place", "tape_hinge", "plastic_hinge"]
Family = Literal["printed", "foam_moulded", "injection_moulded", "composite", "plate_cut", "purchased", "hardware", "component", "unknown"]
Category = Literal["spar", "sleeve", "rib", "core", "segment", "insert", "pin", "component", "cable", "skin", "hinge_fitting", "control_surface",
                   "control_horn", "hinge_pin", "hinge_cap", "hinge_leaf", "horn_pushrod", "hatch", "fastener", "quick_release", "other"]
StationId = Literal["kitting", "wing_right", "wing_left", "fuselage", "tail", "final", "test"]
Pcts = Annotated[list[Annotated[float, Field(ge=0, le=100)]], Field(min_length=1, max_length=12)]

METHODS: tuple[str, ...] = Method.__args__            # type: ignore[attr-defined]
CATEGORIES: tuple[str, ...] = Category.__args__        # type: ignore[attr-defined]
STATION_IDS: tuple[str, ...] = StationId.__args__      # type: ignore[attr-defined]


class WiLabour(Rule):
    part_handling_s: Seconds
    kitting_per_part_s: Seconds
    max_parts_per_step_count: Annotated[int, Field(ge=1, le=200)]
    line_balance_pct: Annotated[float, Field(gt=0, le=100)]
    max_fixtures_warn_count: Annotated[int, Field(ge=1, le=100000)]


class WiZoning(Rule):
    wing_min_abs_y_pct: Annotated[float, Field(ge=0, le=100)]
    tail_min_x_pct: Annotated[float, Field(ge=0, le=100)]
    final_min_span_pct: Annotated[float, Field(ge=0, le=100)]


class WiClassEntry(Strict):
    source: Literal["part_no_regex", "design_kind", "design_feature", "upload_role"]
    value: Annotated[str, Field(min_length=1, max_length=200)]
    category: Category
    family: Optional[Family] = None
    method: Optional[Method] = None


class WiClassification(Rule):
    hardware_categories: Annotated[list[Category], Field(min_length=1)]
    entries: Annotated[list[WiClassEntry], Field(min_length=1)]


class WiJointInference(Rule):
    contact_gap_mm: NonNegMm


class WiPairMethod(Rule):
    family_a: Family | Literal["any"]
    family_b: Family | Literal["any"]
    method: Method
    adhesive: Optional[Ident] = None


class WiJoiningMethod(Rule):
    method: Method
    retains: bool
    labour_per_joint_s: Seconds
    tools: Texts
    instruction: Text
    verification: Text
    ppe: Texts


class WiTorque(Rule):
    thread_diameter_mm: PosMm
    receiving: Literal["heat_set_insert", "printed_plastic", "moulded_plastic", "metal", "composite", "foam"]
    torque_n_m: Annotated[float, Field(gt=0, le=1000)]
    tolerance_pct: Annotated[float, Field(ge=0, le=50)]
    threadlocker: Text
    tool: Text


class WiAdhesive(Rule):
    id: Ident
    name: Text
    surface_prep: Text
    mix: Text
    mix_s: Seconds
    apply_s: Seconds
    open_time_s: Seconds
    fixture_clamp_s: Seconds
    full_cure_h: Annotated[float, Field(ge=0, le=10000)]
    conditions: Text
    ppe: Texts


class WiStation(Rule):
    id: StationId
    code: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    name: Text
    target_time_s: Seconds


class WiHingeTape(Rule):
    """WI-TAPE-001: the tape hinge of a foam (EPP) control surface - taped to the wing along the hinge line, never glued."""
    feature: Ident                                    # generator feature that marks a tape-hinged surface (epp_design: 'tape_hinge')
    tape_type: Text                                   # owner's choice of tape (type / supplier part number); placeholder text until chosen
    width_mm: PosMm
    overlap_each_side_mm: PosMm                       # tape on the foam on each side of the hinge gap

    @model_validator(mode="after")
    def _check(self):
        if 2 * self.overlap_each_side_mm >= self.width_mm:
            raise ValueError(f"2 x overlap_each_side_mm ({2 * self.overlap_each_side_mm:g}) must be less than width_mm ({self.width_mm:g}): "
                             "the tape must also bridge the hinge gap")
        return self


class WiSparRetentionMethod(Strict):
    retention: Ident                                  # value of the generator feature parameter (epp.yaml spar.retention)
    method: Method
    adhesive: Optional[Ident] = None


class WiSparRetention(Rule):
    """WI-SPR-001: the spar-tube retention chosen in the design (epp.yaml EPP-SPR-001 retention, recorded on the shells' spar
    channel feature) decides the joining method of the tube to the shells."""
    feature: Ident
    param: Ident
    methods: Annotated[list[WiSparRetentionMethod], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        for k, n in Counter(m.retention for m in self.methods).items():
            if n > 1:
                raise ValueError(f"retention '{k}' is mapped {n} times")
        for m in self.methods:
            if m.method == "bond" and not m.adhesive:
                raise ValueError(f"retention '{m.retention}' is bonded but names no adhesive")
        return self

    def for_value(self, v) -> Optional[WiSparRetentionMethod]:
        return next((m for m in self.methods if m.retention == v), None)


class WiHandEntry(Strict):
    source: Literal["part_no_regex", "design_kind", "design_feature", "standard_part", "upload_role"]
    value: Annotated[str, Field(min_length=1, max_length=200)]
    hand: Literal["handed", "identical"]


class WiHandedness(Rule):
    """When the port (left) copy of a mirrored part is its own part (handed: own part number <part_no>-<port_suffix>) or the same part
    used twice (identical: one part number, quantity x 2). First matching entry wins; no match = `default`."""
    port_suffix: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{0,3}$")]
    default: Literal["handed", "identical"]
    entries: Annotated[list[WiHandEntry], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self):
        for e in self.entries:
            if e.source == "part_no_regex":
                try:
                    re.compile(e.value)
                except re.error as x:
                    raise ValueError(f"entry regex {e.value!r} does not compile: {x}")
            if e.source == "standard_part" and e.value not in ("true", "false"):
                raise ValueError(f"standard_part entries take value 'true' or 'false', not {e.value!r}")
        return self


class WiSequencing(Rule):
    category_order: Annotated[list[Category], Field(min_length=1)]
    hardware_rule_id: RuleId


class WiPrecedence(Rule):
    before: list[Category]
    after: list[Category]


class WiTest(Rule):
    id: Ident
    name: Text
    applies_to: Literal["always", "servos", "control_surfaces"]
    time_s: Seconds
    instruction: Text
    references: list[RuleId]


class WiQuality(Rule):
    prefix: Annotated[str, Field(pattern=r"^[A-Z]{2,4}$")]
    checkpoint_methods: list[Method]


class WiSafety(Rule):
    general: Texts


class WiCradle(Rule):
    stations_pct: Pcts
    saddle_thickness_mm: PosMm
    base_thickness_mm: PosMm
    liner_clearance_mm: NonNegMm
    saddle_min_height_mm: PosMm
    chord_margin_mm: NonNegMm
    base_margin_mm: NonNegMm
    tab_width_mm: PosMm
    locating_pin_diameter_mm: PosMm
    kerf_mm: Annotated[float, Field(ge=0, le=5)]
    profile_samples_count: Annotated[int, Field(ge=11, le=2001)]
    material: Text


class WiFixtureDef(Rule):
    material: Text


class WiDrillTemplate(Rule):
    strip_width_mm: PosMm
    strip_thickness_mm: PosMm
    end_stop_mm: NonNegMm
    drill_clearance_mm: Annotated[float, Field(ge=0, le=5)]
    kerf_mm: Annotated[float, Field(ge=0, le=5)]
    material: Text


class WiSleeveDrillJig(Rule):
    """WI-FIX-SDJ: printed drill jig for the quick-release cross hole in a bought spar sleeve (shop aid, made from the generated feature)."""
    bore_clearance_mm: Annotated[float, Field(ge=0, le=5)]
    wall_mm: PosMm
    stop_thickness_mm: PosMm
    stop_lip_mm: PosMm
    guide_length_mm: NonNegMm
    drill_clearance_mm: Annotated[float, Field(ge=0, le=5)]
    margin_mm: NonNegMm
    drill_time_s: Annotated[float, Field(gt=0)]
    material: Text


class WiCutGauge(Rule):
    """WI-FIX-CUT: printed stop gauge for bought stock cut to length (one per stock, diameter and length)."""
    groove_clearance_mm: Annotated[float, Field(ge=0, le=5)]
    wall_mm: PosMm
    floor_mm: PosMm
    stop_thickness_mm: PosMm
    saw_slot_width_mm: PosMm
    extra_length_mm: NonNegMm
    max_gauge_length_mm: PosMm
    cut_time_s: Annotated[float, Field(gt=0)]
    material: Text


class WiRouterTemplate(Rule):
    """WI-FIX-ROUTE: flat router template for component pockets in hot-wire foam cores."""
    guide_bush_outer_diameter_mm: PosMm
    cutter_diameter_mm: PosMm
    plate_margin_mm: NonNegMm
    fence_mm: PosMm
    kerf_mm: Annotated[float, Field(ge=0, le=5)]
    route_time_s: Annotated[float, Field(gt=0)]
    material: Text

    @model_validator(mode="after")
    def _bush(self):
        if self.guide_bush_outer_diameter_mm < self.cutter_diameter_mm:
            raise ValueError("router_template: guide_bush_outer_diameter_mm must not be smaller than cutter_diameter_mm")
        return self


class WiFixtures(Strict):
    wing_cradle: WiCradle
    fuselage_clamp: WiCradle
    tail_alignment: WiFixtureDef
    hinge_alignment: WiFixtureDef
    drill_template: WiDrillTemplate
    test_fixture: WiFixtureDef
    sleeve_drill_jig: Optional[WiSleeveDrillJig] = None
    cut_gauge: Optional[WiCutGauge] = None
    router_template: Optional[WiRouterTemplate] = None


class WorkInstFile(Strict):
    meta: Meta
    labour: WiLabour
    zoning: WiZoning
    classification: WiClassification
    joint_inference: WiJointInference
    pair_methods: Annotated[list[WiPairMethod], Field(min_length=1)]
    joining_methods: Annotated[list[WiJoiningMethod], Field(min_length=1)]
    torque: list[WiTorque]
    adhesives: list[WiAdhesive]
    stations: Annotated[list[WiStation], Field(min_length=1)]
    sequencing: WiSequencing
    precedence: list[WiPrecedence]
    tests: list[WiTest]
    quality: WiQuality
    safety: WiSafety
    fixtures: WiFixtures
    hinge_tape: Optional[WiHingeTape] = None
    spar_retention: Optional[WiSparRetention] = None
    handedness: Optional[WiHandedness] = None

    @model_validator(mode="after")
    def _check(self):
        for k, n in Counter(m.method for m in self.joining_methods).items():
            if n > 1:
                raise ValueError(f"joining method '{k}' is defined {n} times")
        for k, n in Counter(a.id for a in self.adhesives).items():
            if n > 1:
                raise ValueError(f"adhesive id '{k}' is defined {n} times")
        for k, n in Counter(s.id for s in self.stations).items():
            if n > 1:
                raise ValueError(f"station '{k}' is defined {n} times")
        for k, n in Counter((t.thread_diameter_mm, t.receiving) for t in self.torque).items():
            if n > 1:
                raise ValueError(f"torque for M{k[0]:g} into {k[1]} is defined {n} times")
        return self

    # ---- lookups
    def method(self, m: str) -> WiJoiningMethod | None:
        return next((x for x in self.joining_methods if x.method == m), None)

    def adhesive(self, aid: str | None) -> WiAdhesive | None:
        return next((a for a in self.adhesives if a.id == aid), None) if aid else None

    def station(self, sid: str) -> WiStation | None:
        return next((s for s in self.stations if s.id == sid), None)

    def torque_for(self, thread_diameter_mm: float, receiving: str) -> WiTorque | None:
        return next((t for t in self.torque if abs(t.thread_diameter_mm - thread_diameter_mm) < 1e-6 and t.receiving == receiving), None)


def _category_cycle(rules: list[WiPrecedence]) -> list[str] | None:
    edges: dict[str, set] = {}
    for r in rules:
        for a in r.before:
            for b in r.after:
                edges.setdefault(a, set()).add(b)
    state: dict[str, int] = {}

    def dfs(n, path):
        state[n] = 1
        for m in sorted(edges.get(n, ())):
            if state.get(m) == 1:
                return path + [n, m]
            if state.get(m) is None:
                c = dfs(m, path + [n])
                if c:
                    return c
        state[n] = 2
        return None
    for n in sorted(edges):
        if state.get(n) is None:
            c = dfs(n, [])
            if c:
                return c
    return None


def run_workinst_crossrefs(w: WorkInstFile | None, joints_file=None, checks_file=None, balance_file=None, epp_file=None) -> list[ValidationIssue]:
    """Every method used has a joining rule; every adhesive referenced exists; bond pairs name an adhesive; regexes compile;
    the category precedence graph is acyclic; the sequencing tie-breaker lists every category; test references exist."""
    if w is None:
        return []
    F = "workinst.yaml"
    out: list[ValidationIssue] = []

    def err(path, msg, rid=None, sev="ERROR"):
        out.append(ValidationIssue(F, path, msg, "crossref", rule_id=rid, severity=sev))
    methods = {m.method for m in w.joining_methods}
    adhesives = {a.id for a in w.adhesives}
    for i, e in enumerate(w.classification.entries):
        if e.method and e.method not in methods:
            err(f"classification.entries[{i}].method", f"method '{e.method}' has no joining_methods rule", w.classification.rule_id)
        if e.source == "part_no_regex":
            try:
                re.compile(e.value)
            except re.error as x:
                err(f"classification.entries[{i}].value", f"invalid regular expression: {x}", w.classification.rule_id)
        if e.category in w.classification.hardware_categories and not e.method:
            err(f"classification.entries[{i}].method", f"hardware category '{e.category}' needs a joining method", w.classification.rule_id)
    for i, p in enumerate(w.pair_methods):
        if p.method not in methods:
            err(f"pair_methods[{i}].method", f"method '{p.method}' has no joining_methods rule", p.rule_id)
        if p.method == "bond" and not p.adhesive:
            err(f"pair_methods[{i}].adhesive", "a bond pair rule must name its adhesive", p.rule_id)
        if p.adhesive and p.adhesive not in adhesives:
            err(f"pair_methods[{i}].adhesive", f"adhesive '{p.adhesive}' is not defined in adhesives", p.rule_id)
    if not any(p.family_a == "any" and p.family_b == "any" for p in w.pair_methods):
        err("pair_methods", "no catch-all pair rule (family_a: any, family_b: any): some touching pairs would have no joining method",
            None, "WARNING")
    missing = [c for c in CATEGORIES if c not in w.sequencing.category_order]
    if missing:
        err("sequencing.category_order", f"categories missing from the tie-breaker order: {', '.join(missing)}", w.sequencing.rule_id)
    dup = [c for c, n in Counter(w.sequencing.category_order).items() if n > 1]
    if dup:
        err("sequencing.category_order", f"categories listed twice: {', '.join(dup)}", w.sequencing.rule_id)
    if w.sequencing.hardware_rule_id not in {p.rule_id for p in w.precedence}:
        err("sequencing.hardware_rule_id", f"'{w.sequencing.hardware_rule_id}' is not a precedence rule", w.sequencing.rule_id)
    cyc = _category_cycle(w.precedence)
    if cyc:
        err("precedence", f"precedence rules form a cycle: {' -> '.join(cyc)}; no assembly order can satisfy them", None)
    for k in sorted(set(STATION_IDS) - {s.id for s in w.stations}):
        err("stations", f"station '{k}' is not defined; its steps cannot be assigned", None, "WARNING")
    for k, n in Counter(s.code for s in w.stations).items():
        if n > 1:
            err("stations", f"station code '{k}' is used {n} times (checkpoint ids would collide)", None)
    if w.spar_retention is not None:
        for i, m in enumerate(w.spar_retention.methods):
            if m.method not in methods:
                err(f"spar_retention.methods[{i}].method", f"method '{m.method}' has no joining_methods rule", w.spar_retention.rule_id)
            if m.adhesive and m.adhesive not in adhesives:
                err(f"spar_retention.methods[{i}].adhesive", f"adhesive '{m.adhesive}' is not defined in adhesives", w.spar_retention.rule_id)
        if epp_file is not None and w.spar_retention.for_value(epp_file.spar.retention) is None:
            err("spar_retention.methods", f"epp.yaml spar retention '{epp_file.spar.retention}' ({epp_file.spar.rule_id}) has no work-instruction "
                "method here: the spar tube step of an EPP wing could not follow it", w.spar_retention.rule_id)
    elif epp_file is not None:
        err("spar_retention", "no spar_retention rule: the spar tube step of an EPP wing falls back to the process-family pair rule instead of "
            "the retention chosen in epp.yaml", None, "WARNING")
    if w.handedness is None:
        err("handedness", "no handedness rule: the port copy of every mirrored part keeps the starboard part number with quantity 2, so "
            "left / right handed parts are not told apart in the BOM, work instructions and batch board", None, "WARNING")
    if "tape_hinge" in methods and w.hinge_tape is None:
        err("hinge_tape", "joining method 'tape_hinge' is defined but there is no hinge_tape rule: tape-hinge steps would have no tape data",
            None, "WARNING")
    for m in METHODS:
        if m not in methods:
            err("joining_methods", f"method '{m}' has no joining rule (a joint override to it would be refused)", None, "WARNING")
    known = set()
    for f in (checks_file, balance_file):
        if f is None:
            continue
        for x in getattr(f, "checks", None) or []:
            known.add(x.rule_id)
        for k in ("cg_limits", "mass_limits"):
            if getattr(f, k, None) is not None:
                known.add(getattr(f, k).rule_id)
    if known:
        for i, t in enumerate(w.tests):
            for r in t.references:
                if r not in known:
                    err(f"tests[{i}].references", f"referenced rule '{r}' is not defined in airworthiness_checks.yaml or balance.yaml",
                        t.rule_id, "WARNING")
    return out
