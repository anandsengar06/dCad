"""quality.yaml: inspection and quality plan rules (docs/QUALITY_PLAN.md).

Pydantic models (typed access + cross-field checks) and the cross-file checks the loader runs (DFM process ids, the
airworthiness check a stack takes its limit from, gauge preference ids, a complete and consistent sampling table).
Optional file: without it the quality endpoints answer QUALITY_RULES_MISSING.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict

Classification = Literal["critical", "major", "minor"]
Measurement = Literal["length", "diameter", "hole_diameter", "position", "thickness", "flatness", "straightness", "profile", "gap", "mass", "cg"]
Level = Literal["S-1", "S-2", "S-3", "S-4", "I", "II", "III"]
Letter = Literal["A", "B", "C", "D", "E", "F", "G", "H", "J", "K", "L", "M", "N", "P", "Q", "R"]
CharKind = Literal["envelope", "wall_thickness", "plate_thickness", "pin_hole_diameter", "pin_hole_position", "fastener_hole_diameter",
                   "fastener_hole_position", "qr_hole_diameter", "qr_hole_position", "spar_bore_diameter", "spar_bore_position",
                   "tube_outer_diameter", "tube_length", "tube_cross_hole_position", "pin_diameter", "hinge_bore_diameter",
                   "hinge_line_position", "hinge_gap", "linkage_hole_diameter", "servo_arm_slot_width", "tongue_width", "groove_width",
                   "snap_barb_protrusion", "hatch_cover_outline", "hatch_opening", "flatness", "straightness", "interface_flatness",
                   "airfoil_profile", "mating_interface_position", "part_mass", "unit_mass", "unit_cg_x", "unit_cg_lateral"]
Datum = Literal["root_plane", "spar_axis", "chord_line", "hinge_axis", "tube_axis", "tube_root_end", "plate_face", "first_hole_axis",
                "leading_edge", "parting_plane", "bbox_xmin", "bbox_ymin", "bbox_zmin"]
Category = Literal["lifting_segment", "control_surface", "tube", "plate", "shell", "core", "hatch_cover", "hardware", "generic"]
StackId = Literal["dowel_pin_fit", "quick_release_pin", "spar_tube_fit", "wing_root_sleeve_fit", "wing_root_pin_fit", "hinge_gap",
                  "hinge_pin_fit", "servo_arm_slot", "hatch_cover_fit", "snap_engagement", "tongue_groove_fit"]
Count = Annotated[int, Field(ge=1, le=100_000_000)]
Ratio = Annotated[float, Field(gt=0, le=1000)]
Gap = Annotated[float, Field(ge=-1000, le=1000)]
Text = Annotated[str, Field(min_length=1, max_length=300)]
LEVELS: tuple[str, ...] = ("S-1", "S-2", "S-3", "S-4", "I", "II", "III")


class FamilyProcess(Strict):
    process_family: Literal["foam_moulded", "injection_moulded", "composite", "purchased", "plate_cut"]
    dfm_process: Ident


class QToleranceModel(Rule):
    """QLT-TOL-001: tolerance growth with size, flatness per length, long-part threshold, airfoil stations."""
    length_growth_per_100_mm_mm: NonNegMm
    flatness_per_100_mm_mm: PosMm
    long_part_min_length_mm: PosMm
    airfoil_stations_count: Annotated[int, Field(ge=1, le=20)]
    process_family_processes: list[FamilyProcess]


class QCharacteristic(Rule):
    """QLT-CHR-*: classification, measurement type and tolerance basis of one characteristic kind."""
    kind: CharKind
    classification: Classification
    measurement: Measurement
    tolerance_basis: Literal["process", "functional", "tighter_of_both", "flatness_model", "mass_pct", "balance"]
    functional_tolerance_mm: Optional[PosMm] = None
    tolerance_pct: Optional[Pct] = None
    grows_with_size: bool
    stage: Literal["incoming", "part", "assembly", "final"]
    spc_candidate: bool
    gauge_preference: Optional[list[Ident]] = None

    @model_validator(mode="after")
    def _check(self):
        if self.tolerance_basis in ("functional", "tighter_of_both") and self.functional_tolerance_mm is None:
            raise ValueError(f"tolerance_basis '{self.tolerance_basis}' needs functional_tolerance_mm")
        if self.tolerance_basis == "mass_pct" and not self.tolerance_pct:
            raise ValueError("tolerance_basis 'mass_pct' needs a tolerance_pct greater than 0")
        if self.tolerance_basis in ("mass_pct", "balance") and self.measurement not in ("mass", "cg"):
            raise ValueError(f"tolerance_basis '{self.tolerance_basis}' is only for mass / cg measurements")
        return self


class QGauging(Rule):
    """QLT-GAU-001: gauge accuracy ratio on the total tolerance band and gauge preference order per stage."""
    preferred_tolerance_to_accuracy_ratio: Ratio
    minimum_tolerance_to_accuracy_ratio: Ratio
    fai_preference: list[Ident]
    production_preference: list[Ident]

    @model_validator(mode="after")
    def _check(self):
        if self.minimum_tolerance_to_accuracy_ratio > self.preferred_tolerance_to_accuracy_ratio:
            raise ValueError("minimum_tolerance_to_accuracy_ratio must not exceed preferred_tolerance_to_accuracy_ratio")
        return self


class QGauge(Rule):
    id: Ident
    gauge_type: Literal["caliper", "micrometer", "bore_gauge", "pin_gauge", "go_no_go", "feeler_gauge", "profile_template", "straightedge",
                        "ultrasonic_thickness", "cmm", "optical_scan", "weight_scale", "balance_fixture"]
    data: Literal["variable", "attribute"]
    measures: Annotated[list[Measurement], Field(min_length=1)]
    accuracy_mm: Optional[PosMm] = None
    max_range_mm: Optional[PosMm] = None
    accuracy_g: Optional[Annotated[float, Field(gt=0, le=1_000_000)]] = None
    max_capacity_g: Optional[Annotated[float, Field(gt=0, le=1_000_000)]] = None

    @model_validator(mode="after")
    def _check(self):
        mass = "mass" in self.measures
        if mass and (len(self.measures) > 1 or self.accuracy_g is None or self.max_capacity_g is None or self.accuracy_mm is not None):
            raise ValueError("a mass gauge measures only 'mass' and needs accuracy_g and max_capacity_g (no accuracy_mm)")
        if not mass and (self.accuracy_mm is None or self.max_range_mm is None or self.accuracy_g is not None):
            raise ValueError("a length gauge needs accuracy_mm and max_range_mm (no accuracy_g)")
        return self


class QDatumScheme(Strict):
    category: Category
    primary: Annotated[list[Datum], Field(min_length=1)]
    secondary: Annotated[list[Datum], Field(min_length=1)]
    tertiary: Annotated[list[Datum], Field(min_length=1)]


class QDatumSchemes(Rule):
    """QLT-DAT-001: datum candidates per part category (first available wins)."""
    schemes: Annotated[list[QDatumScheme], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        cats = [s.category for s in self.schemes]
        dup = sorted({c for c in cats if cats.count(c) > 1})
        if dup:
            raise ValueError(f"category {dup} has more than one datum scheme")
        if "generic" not in cats:
            raise ValueError("a 'generic' datum scheme is required (fallback for every other part)")
        return self

    def for_category(self, cat: str) -> QDatumScheme:
        return next((s for s in self.schemes if s.category == cat), None) or next(s for s in self.schemes if s.category == "generic")


class QStack(Rule):
    """QLT-STK-*: functional limits of one interface stack-up."""
    id: StackId
    min_gap_mm: Optional[Gap] = None
    max_gap_mm: Optional[Gap] = None
    min_gap_from_check: Optional[Ident] = None
    assumed_mating_width_mm: Optional[PosMm] = None

    @model_validator(mode="after")
    def _check(self):
        if self.min_gap_mm is None and self.min_gap_from_check is None and self.max_gap_mm is None:
            raise ValueError("a stack-up needs at least one limit: min_gap_mm, min_gap_from_check or max_gap_mm")
        if self.min_gap_mm is not None and self.min_gap_from_check is not None:
            raise ValueError("give either min_gap_mm or min_gap_from_check, not both")
        if self.min_gap_mm is not None and self.max_gap_mm is not None and self.min_gap_mm >= self.max_gap_mm:
            raise ValueError("min_gap_mm must be less than max_gap_mm")
        return self


class QLetterRow(Strict):
    lot_max_count: Count
    letters: Annotated[list[Letter], Field(min_length=1)]


class QCodeLetters(Rule):
    """QLT-SMP-001: sample size code letter by lot size and inspection level."""
    levels: Annotated[list[Level], Field(min_length=1)]
    rows: Annotated[list[QLetterRow], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.levels)) != len(self.levels):
            raise ValueError("levels must be unique")
        lots = [r.lot_max_count for r in self.rows]
        if lots != sorted(set(lots)):
            raise ValueError("rows must be sorted by strictly increasing lot_max_count")
        for i, r in enumerate(self.rows):
            if len(r.letters) != len(self.levels):
                raise ValueError(f"rows[{i}] has {len(r.letters)} letters; expected one per level ({len(self.levels)})")
        return self


class QSampleSize(Strict):
    code_letter: Letter
    sample_count: Count


class QPlanRow(Strict):
    code_letter: Letter
    cells: list[Annotated[str, Field(pattern=r"^([0-9]{1,3}/[0-9]{1,3}|up|down)$")]]


class QSingleNormal(Rule):
    """QLT-SMP-002: single sampling, normal inspection (sample size per letter; Ac/Re or arrows per AQL)."""
    sample_sizes: Annotated[list[QSampleSize], Field(min_length=1)]
    aql_columns_pct: Annotated[list[Pct], Field(min_length=1)]
    plans: Annotated[list[QPlanRow], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        letters = [s.code_letter for s in self.sample_sizes]
        if len(set(letters)) != len(letters):
            raise ValueError("sample_sizes lists a code letter more than once")
        ns = [s.sample_count for s in self.sample_sizes]
        if ns != sorted(set(ns)):
            raise ValueError("sample_sizes must be in increasing sample_count order")
        if self.aql_columns_pct != sorted(set(self.aql_columns_pct)):
            raise ValueError("aql_columns_pct must be strictly increasing")
        if [p.code_letter for p in self.plans] != letters:
            raise ValueError("plans must list the same code letters as sample_sizes, in the same order")
        for i, p in enumerate(self.plans):
            if len(p.cells) != len(self.aql_columns_pct):
                raise ValueError(f"plans[{i}] has {len(p.cells)} cells; expected one per AQL column ({len(self.aql_columns_pct)})")
            for c in p.cells:
                if "/" in c:
                    a, r = (int(x) for x in c.split("/"))
                    if r <= a:
                        raise ValueError(f"plans[{i}] cell '{c}': the reject number must be greater than the accept number")
        return self


class QVolumeBand(Strict):
    up_to_aircraft_per_month_count: Count
    interval_factor_ratio: Ratio


class QLots(Rule):
    """QLT-SMP-003: lots per month and in-process interval scaling by monthly volume."""
    lots_per_month_count: Count
    deliveries_per_month_count: Count
    volume_bands: Annotated[list[QVolumeBand], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        ups = [b.up_to_aircraft_per_month_count for b in self.volume_bands]
        if ups != sorted(set(ups)):
            raise ValueError("volume_bands must be sorted by strictly increasing up_to_aircraft_per_month_count")
        return self


class QSampling(Strict):
    code_letters: QCodeLetters
    single_normal: QSingleNormal
    lots: QLots


class QClassPlan(Rule):
    """QLT-CLS-*: inspection, SPC, capability and gauge R&R policy per classification."""
    classification: Classification
    final_inspection: Literal["hundred_percent", "sampling"]
    inspection_level: Level
    aql_pct: Pct
    in_process_interval_count: Count
    first_off_count: Count
    spc_chart: Literal["xbar_r", "none"]
    subgroup_size_count: Count
    subgroup_interval_count: Count
    cpk_target_ratio: Ratio
    gauge_rr_max_pct: Pct
    gauge_rr_marginal_pct: Pct
    reaction_plan: Annotated[str, Field(min_length=10, max_length=500)]

    @model_validator(mode="after")
    def _check(self):
        if self.gauge_rr_max_pct > self.gauge_rr_marginal_pct:
            raise ValueError("gauge_rr_max_pct must not exceed gauge_rr_marginal_pct")
        if self.spc_chart == "xbar_r" and not (2 <= self.subgroup_size_count <= 10):
            raise ValueError("an X-bar/R chart needs a subgroup_size_count of 2 to 10")
        return self


class QFirstArticle(Rule):
    parts_per_cavity_count: Count
    triggers: list[Text]


class QIncoming(Rule):
    category: Ident
    certificate: Annotated[str, Field(min_length=3, max_length=300)]
    inspection_level: Level
    aql_pct: Pct
    part_kinds: list[Ident]
    dfm_processes: list[Ident]
    checks: list[Text]


class QTooling(Rule):
    tool_class: Annotated[str, Field(pattern=r"^[A-Z]{2,5}-[0-9A-Z]{1,5}$")]
    max_shots_count: Count
    wear_check_interval_shots_count: Count
    checks: list[Text]

    @model_validator(mode="after")
    def _check(self):
        if self.wear_check_interval_shots_count > self.max_shots_count:
            raise ValueError("wear_check_interval_shots_count must not exceed max_shots_count")
        return self


class QWeighBalance(Rule):
    """QLT-MCG-001: per-unit weigh-and-balance acceptance band."""
    unit_mass_tolerance_pct: Pct
    cg_guard_band_mm: NonNegMm
    part_mass_min_g: Annotated[float, Field(gt=0, le=1_000_000)]


class QStation(Strict):
    code: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    name: Annotated[str, Field(min_length=3, max_length=100)]
    stage: Literal["incoming", "tooling", "part", "assembly", "final"]
    process_families: list[Ident]


class QStations(Rule):
    """QLT-QC-001: QC checkpoint stations (ids QC-<station>-<nn>)."""
    list: Annotated[list[QStation], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        codes = [s.code for s in self.list]
        dup = sorted({c for c in codes if codes.count(c) > 1})
        if dup:
            raise ValueError(f"station code(s) {dup} defined more than once")
        stages = {s.stage for s in self.list}
        missing = sorted({"incoming", "tooling", "assembly", "final"} - stages)
        if missing:
            raise ValueError(f"no station for stage(s) {missing}")
        return self


class QualityFile(Strict):
    meta: Meta
    tolerance_model: QToleranceModel
    characteristics: Annotated[list[QCharacteristic], Field(min_length=1)]
    gauging: QGauging
    gauges: Annotated[list[QGauge], Field(min_length=1)]
    datum_schemes: QDatumSchemes
    stack_ups: list[QStack]
    sampling: QSampling
    class_plans: Annotated[list[QClassPlan], Field(min_length=1)]
    first_article: QFirstArticle
    incoming: list[QIncoming]
    tooling: list[QTooling]
    weigh_and_balance: QWeighBalance
    stations: QStations

    def characteristic(self, kind: str) -> Optional[QCharacteristic]:
        return next((c for c in self.characteristics if c.kind == kind), None)

    def class_plan(self, cls: str) -> Optional[QClassPlan]:
        return next((c for c in self.class_plans if c.classification == cls), None)

    def gauge(self, gid: str) -> Optional[QGauge]:
        return next((g for g in self.gauges if g.id == gid), None)

    def stack(self, sid: str) -> Optional[QStack]:
        return next((s for s in self.stack_ups if s.id == sid), None)


def run_quality_crossrefs(q: QualityFile | None, dfm, checks) -> list[ValidationIssue]:
    """quality.yaml: unique kinds / gauge ids / stack ids / classes; preference lists name defined gauges; DFM process ids exist;
    a stack's min_gap_from_check names an enabled check with min_clearance_mm; every sampling level used is in the letter table;
    following the arrows of the sampling table never leaves the table."""
    out: list[ValidationIssue] = []
    if q is None:
        return out
    F = "quality.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for name, items, key in (("characteristics", q.characteristics, "kind"), ("gauges", q.gauges, "id"), ("stack_ups", q.stack_ups, "id"),
                             ("class_plans", q.class_plans, "classification"), ("incoming", q.incoming, "category"),
                             ("tooling", q.tooling, "tool_class")):
        for k, v in Counter(getattr(x, key) for x in items).items():
            if v > 1:
                err(name, f"{key} '{k}' is defined {v} times")
    missing = sorted({"critical", "major", "minor"} - {c.classification for c in q.class_plans})
    if missing:
        err("class_plans", f"no class plan for classification(s) {missing}")
    gids = {g.id for g in q.gauges}
    for lst in ("fai_preference", "production_preference"):
        for i, gid in enumerate(getattr(q.gauging, lst)):
            if gid not in gids:
                err(f"gauging.{lst}[{i}]", f"gauge '{gid}' is not defined in gauges", q.gauging.rule_id)
    if dfm is not None:
        pids = {p.id for p in dfm.processes}
        fams = {p.family for p in dfm.processes}
        for i, fp in enumerate(q.tolerance_model.process_family_processes):
            if fp.dfm_process not in pids:
                err(f"tolerance_model.process_family_processes[{i}].dfm_process", f"process '{fp.dfm_process}' is not defined in dfm_processes.yaml",
                    q.tolerance_model.rule_id)
        for i, inc in enumerate(q.incoming):
            for j, pid in enumerate(inc.dfm_processes):
                if pid not in pids:
                    err(f"incoming[{i}].dfm_processes[{j}]", f"process '{pid}' is not defined in dfm_processes.yaml", inc.rule_id)
        for i, st in enumerate(q.stations.list):
            for j, fam in enumerate(st.process_families):
                if fam not in fams:
                    err(f"stations.list[{i}].process_families[{j}]", f"process family '{fam}' is not used by any process in dfm_processes.yaml",
                        q.stations.rule_id, "WARNING")
    else:
        err("meta", "dfm_processes.yaml is missing: the quality plan takes process tolerances from it, so it cannot run.", None, "WARNING")
    for i, s in enumerate(q.stack_ups):
        if s.min_gap_from_check:
            c = next((c for c in (checks.checks if checks else []) if c.id == s.min_gap_from_check), None)
            if c is None:
                err(f"stack_ups[{i}].min_gap_from_check", f"check '{s.min_gap_from_check}' is not defined in airworthiness_checks.yaml", s.rule_id)
            elif "min_clearance_mm" not in (c.parameters or {}):
                err(f"stack_ups[{i}].min_gap_from_check", f"check '{s.min_gap_from_check}' ({c.rule_id}) has no min_clearance_mm parameter", s.rule_id)
    levels = set(q.sampling.code_letters.levels)
    for name, items in (("class_plans", q.class_plans), ("incoming", q.incoming)):
        for i, x in enumerate(items):
            if x.inspection_level not in levels:
                err(f"{name}[{i}].inspection_level", f"inspection level '{x.inspection_level}' is not a column of sampling.code_letters", x.rule_id)
    sn = q.sampling.single_normal
    used = {L for r in q.sampling.code_letters.rows for L in r.letters}
    known = {s.code_letter for s in sn.sample_sizes}
    for L in sorted(used - known):
        err("sampling.code_letters.rows", f"code letter '{L}' has no sample size in sampling.single_normal", q.sampling.code_letters.rule_id)
    from dronecad.quality.sampling import SamplingError, resolve_cell
    for r in range(len(sn.plans)):
        for c in range(len(sn.aql_columns_pct)):
            try:
                resolve_cell(sn, r, c)
            except SamplingError as e:
                err(f"sampling.single_normal.plans[{r}].cells[{c}]", e.message, sn.rule_id)
    return out
