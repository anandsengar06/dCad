"""techniques.yaml (manufacturing technique catalogue) and epp.yaml (EPP moulded design method) rule models.

Pydantic models (typed access + cross-field checks) and the cross-file checks the loader runs: DFM processes, materials and the
structure spar rule exist, technique ids are unique, a definition-only technique names a technique with a generator to use
meanwhile, the EPP wall is not thinner than the bead-foam moulding minimum. Both files are optional: without techniques.yaml the
technique endpoints answer TECHNIQUES_RULES_MISSING; without epp.yaml the epp_moulded method fails with EPP_RULES_MISSING.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, PosMm, Rule, RuleId, Strict

PartClassT = Literal["wing", "tail", "fuselage", "control_surface", "fittings", "spar", "rib_plate"]
PART_CLASSES: tuple[str, ...] = ("wing", "tail", "fuselage", "control_surface", "fittings", "spar", "rib_plate")
GeneratorMethod = Literal["print", "composite", "foam_plastic", "epp_moulded", "definition_only"]
GENERATOR_METHODS: tuple[str, ...] = ("print", "composite", "foam_plastic", "epp_moulded")
TechFamily = Literal["foam_moulded", "injection_moulded", "composite", "purchased", "plate_cut", "printed", "foam_cut", "machined", "vacuum_cast"]
Count = Annotated[int, Field(ge=1, le=10_000_000)]
Text = Annotated[str, Field(min_length=1, max_length=300)]
TextList = Annotated[list[Text], Field(min_length=1, max_length=20)]


class TecSelection(Rule):
    possible_band_factor: Annotated[float, Field(ge=1, le=100)]
    default_volume_per_month_count: Count
    blocking_dfm_checks: Annotated[list[Annotated[str, Field(pattern=r"^dfm\.[a-z_]+$")]], Field(min_length=1)]


InHouseRole = Literal["rib_plate", "skin", "core", "block", "complex", "unknown"]     # never hardware or spar_tube: those stay bought


class TecMakeDefaults(Rule):
    """TEC-MAKE-001: confirmed body roles the assembly Make plan proposes as made in-house by default (docs/ASSEMBLY_MAKE.md): the
    hardware size rule (DFM-ASM-001) is not applied to them, and when no technique for their class is in or near its volume window
    the nearest made technique is proposed instead of 'bought'. A person's purchased tag and remembered decisions still win."""
    in_house_roles: Annotated[list[InHouseRole], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.in_house_roles)) != len(self.in_house_roles):
            raise ValueError("in_house_roles must be unique")
        return self


class Technique(Rule):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]*$", max_length=64)]
    label: Annotated[str, Field(min_length=1, max_length=60)]
    summary: Annotated[str, Field(min_length=10, max_length=400)]
    applies_to: Annotated[list[PartClassT], Field(min_length=1)]
    generator_method: GeneratorMethod
    generator_part_classes: list[PartClassT]
    use_instead: Optional[str] = None
    dfm_processes: list[Ident]
    process_family: TechFamily
    volume_min_per_month_count: Count
    volume_max_per_month_count: Count
    tooling_required: bool
    lead_time_class: Literal["days", "weeks", "months"]
    materials: Annotated[list[Ident], Field(min_length=1)]
    generates: TextList
    limitations: TextList
    pros: TextList
    cons: TextList

    @model_validator(mode="after")
    def _check(self):
        if self.volume_min_per_month_count > self.volume_max_per_month_count:
            raise ValueError("volume_min_per_month_count must be <= volume_max_per_month_count")
        if len(set(self.applies_to)) != len(self.applies_to):
            raise ValueError("applies_to must be unique")
        if not set(self.generator_part_classes) <= set(self.applies_to):
            raise ValueError("generator_part_classes must be a subset of applies_to")
        if self.generator_method == "definition_only":
            if self.generator_part_classes:
                raise ValueError("a definition_only technique has no generator_part_classes")
            if not self.use_instead:
                raise ValueError("a definition_only technique must name use_instead (the technique to use until a generator exists)")
        else:
            if not self.generator_part_classes:
                raise ValueError("a technique with a generator must list generator_part_classes")
            if self.use_instead:
                raise ValueError("use_instead is only for definition_only techniques")
        return self


class TechniquesFile(Strict):
    meta: Meta
    selection: TecSelection
    make_defaults: Optional[TecMakeDefaults] = None      # optional: older rule sets lack it (small ribs / plates are then proposed as bought)
    techniques: Annotated[list[Technique], Field(min_length=1)]

    def technique(self, tid: str) -> Optional[Technique]:
        return next((t for t in self.techniques if t.id == tid), None)

    def for_method(self, method: str) -> Optional[Technique]:
        return next((t for t in self.techniques if t.generator_method == method), None)


def run_techniques_crossrefs(tf: TechniquesFile | None, materials, dfm) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if tf is None:
        return out
    F = "techniques.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for k, v in Counter(t.id for t in tf.techniques).items():
        if v > 1:
            err("techniques", f"technique id '{k}' is defined {v} times")
    for k, v in Counter(t.generator_method for t in tf.techniques if t.generator_method != "definition_only").items():
        if v > 1:
            err("techniques", f"generator_method '{k}' is mapped by {v} techniques; expected one (the design stores one technique per method)")
    ids = {t.id: t for t in tf.techniques}
    mat_ids = {m.id for m in materials.materials} if materials else None
    dfm_ids = {p.id for p in dfm.processes} if dfm else None
    for i, t in enumerate(tf.techniques):
        if t.use_instead is not None:
            alt = ids.get(t.use_instead)
            if alt is None:
                err(f"techniques[{i}].use_instead", f"use_instead '{t.use_instead}' is not a technique in this file", t.rule_id)
            elif alt.generator_method == "definition_only":
                err(f"techniques[{i}].use_instead", f"use_instead '{t.use_instead}' has no generator either", t.rule_id)
        for j, m in enumerate(t.materials):
            if mat_ids is not None and m not in mat_ids:
                err(f"techniques[{i}].materials[{j}]", f"material '{m}' is not defined in materials.yaml", t.rule_id)
        for j, p in enumerate(t.dfm_processes):
            if dfm_ids is not None and p not in dfm_ids:
                err(f"techniques[{i}].dfm_processes[{j}]", f"DFM process '{p}' is not defined in dfm_processes.yaml", t.rule_id)
    md = tf.make_defaults
    if md is not None:
        from dronecad.techniques.catalogue import ROLE_CLASS
        for j, role in enumerate(md.in_house_roles):
            cls = ROLE_CLASS.get(role, "fittings")
            if role in ("hardware", "spar_tube") or cls == "spar":
                err(f"make_defaults.in_house_roles[{j}]", f"role '{role}' is bought (hardware / spar tube); it cannot be made in-house by default",
                    md.rule_id)
            elif not any(cls in t.applies_to and t.process_family != "purchased" for t in tf.techniques):
                err(f"make_defaults.in_house_roles[{j}]", f"no technique in this file makes {cls} parts in-house, so role '{role}' cannot "
                    "default to made in-house", md.rule_id)
    if dfm is None:
        err("techniques", "dfm_processes.yaml is missing: the envelope check of the technique suitability cannot run", tf.selection.rule_id,
            "WARNING")
    return out


# ------------------------------------------------------------------ epp.yaml
class EppShell(Rule):
    material: Ident
    lifting_surface_parting: Literal["mid_thickness", "chord_plane"]
    fuselage_parting: Literal["vertical_centre"]
    min_wall_mm: PosMm
    max_section_thickness_mm: PosMm
    fuselage_wall_mm: PosMm
    moulded_skin_thickness_mm: NonNegMm
    moulded_skin_density_kg_m3: Annotated[float, Field(ge=5, le=2000)]


class EppSpar(Rule):
    spar_rule_id: RuleId
    channel_radial_clearance_mm: NonNegMm
    channel_min_wall_mm: PosMm
    tip_closure_mm: NonNegMm
    axial_clearance_mm: NonNegMm
    retention: Literal["bond", "snap", "friction_fit"]


class EppBom(Rule):
    shell_dfm_process: Ident
    fitting_dfm_process: Ident
    tube_dfm_process: Ident


class EppPockets(Rule):
    fit_allowance_mm: Annotated[float, Field(ge=-2, le=2)]
    keep_out_clearance_mm: NonNegMm
    cable_channel_extra_mm: NonNegMm
    cover_thickness_mm: PosMm
    cover_material: Ident
    cover_clearance_mm: Annotated[float, Field(gt=0, le=2)]
    cover_retention: Literal["tape", "push_fit"]


class EppFittings(Rule):
    material: Ident
    wall_mm: PosMm
    length_mm: PosMm


class EppControlSurfaces(Rule):
    hinge_type: Literal["tape", "living"]
    hinge_gap_mm: PosMm
    tape_width_mm: PosMm


class EppHingePart(Strict):
    id: Ident
    name: Annotated[str, Field(min_length=1, max_length=120)]
    supplier: Annotated[str, Field(max_length=80)]
    sku: Annotated[str, Field(max_length=40)]
    width_mm: PosMm
    length_mm: PosMm
    thickness_mm: PosMm
    knuckle_od_mm: PosMm
    mass_g: Annotated[float, Field(gt=0, le=1000)]
    source: Annotated[str, Field(min_length=1, max_length=300)]


class EppPlasticHinge(Rule):
    """EPP-HNG-001: plastic leaf hinges in pockets across the hinge gap of an EPP control surface (hinge type "plastic")."""
    default_part: Ident
    max_pitch_mm: PosMm
    edge_margin_mm: NonNegMm
    min_count: Annotated[int, Field(ge=1, le=20)]
    pocket_clearance_mm: Annotated[float, Field(ge=0, le=2)]
    min_foam_each_side_mm: PosMm
    horn_keepout_mm: NonNegMm
    tested_hinge_load_n: Optional[Annotated[float, Field(gt=0)]] = None
    sweep_steps_count: Annotated[int, Field(ge=1, le=12)] = 3                    # deflection steps checked on each side (the last one is the full throw)
    max_swept_overlap_cm3: Annotated[float, Field(ge=0, le=1)] = 0.001         # overlap volume tolerated while the surface swings (numerical noise)
    max_axis_offset_mm: Annotated[float, Field(ge=0, le=5)] = 0.5               # most a hinge pin may sit off the straight line through the end hinges
    shape_knuckle_count: Annotated[int, Field(ge=3, le=15)] = 5                 # drawing only: interleaved knuckles of the pictured hinge (not supplier data)
    shape_knuckle_gap_mm: Annotated[float, Field(ge=0.05, le=1.0)] = 0.3        # drawing only: clearance between a knuckle and its neighbour
    shape_pin_diameter_pct: Annotated[float, Field(ge=20, le=80)] = 50.0      # drawing only: pin diameter as a percentage of the knuckle diameter
    parts: Annotated[list[EppHingePart], Field(min_length=1, max_length=20)]

    @model_validator(mode="after")
    def _check(self):
        ids = [p.id for p in self.parts]
        if len(set(ids)) != len(ids):
            raise ValueError("plastic_hinge.parts has a duplicate id")
        if self.default_part not in ids:
            raise ValueError(f"plastic_hinge.default_part '{self.default_part}' is not in plastic_hinge.parts")
        for p in self.parts:
            if p.knuckle_od_mm < p.thickness_mm:
                raise ValueError(f"plastic_hinge.parts '{p.id}': knuckle_od_mm must be at least thickness_mm")
        return self


class EppControlLinkage(Rule):
    """EPP-LNK-001: plastic insert horn seated flush in a moulded recess of the foam surface; pushrod support in foam."""
    horn_type: Literal["bonded_insert", "moulded_in_insert"]
    horn_material: Ident
    base_length_mm: PosMm
    base_width_mm: PosMm
    recess_clearance_mm: Annotated[float, Field(ge=0, le=2)]
    min_foam_above_recess_mm: PosMm
    insert_part_number: Annotated[str, Field(max_length=80)]
    max_unsupported_pushrod_mm: PosMm
    guide_tube_clearance_mm: Annotated[float, Field(ge=0, le=2)]


class EppRootJoint(Rule):
    """EPP-RJT-001: the root fitting as a moulded-in / bonded insert with anti-rotation keys in the parting plane."""
    insert_type: Literal["moulded_in", "bonded"]
    anti_rotation_keys_count: Literal[0, 2, 4]
    key_width_mm: PosMm
    key_height_mm: PosMm
    key_clearance_mm: Annotated[float, Field(ge=0, le=2)]


class EppLocatingKeys(Rule):
    """EPP-KEY-001: moulded male / female locating keys on the parting faces of two joined EPP shells."""
    male_diameter_mm: PosMm
    height_mm: PosMm
    draft_deg: Annotated[float, Field(ge=0, le=15)]
    clearance_mm: Annotated[float, Field(ge=0, le=2)]
    embed_mm: PosMm
    min_wall_around_mm: PosMm
    spacing_mm: PosMm
    edge_distance_mm: NonNegMm
    min_count: Annotated[int, Field(ge=0, le=50)]
    chord_positions_pct: Annotated[list[Annotated[float, Field(gt=0, lt=100)]], Field(min_length=1, max_length=10)]
    male_half_lifting: Literal["lower", "upper"]
    male_half_fuselage: Literal["left", "right"]

    @model_validator(mode="after")
    def _top(self):
        if self.male_diameter_mm - 2 * self.height_mm * math.tan(math.radians(self.draft_deg)) < 1.0:
            raise ValueError("locating_keys: the drafted boss would be under 1 mm across at its top (male_diameter_mm, height_mm, draft_deg)")
        return self


class EppCoverFamily(Rule):
    """EPP-CVR-001: standard access cover sizes [chordwise, spanwise] for EPP pockets."""
    sizes_mm: Annotated[list[Annotated[list[PosMm], Field(min_length=2, max_length=2)]], Field(min_length=1)]
    allow_rotation: bool

    @model_validator(mode="after")
    def _uniq(self):
        if len({tuple(x) for x in self.sizes_mm}) != len(self.sizes_mm):
            raise ValueError("cover_family: sizes_mm lists the same size twice")
        return self


class EppFile(Strict):
    meta: Meta
    shell: EppShell
    spar: EppSpar
    manufacturing_bom: EppBom
    pockets: EppPockets
    fittings: EppFittings
    control_surfaces: EppControlSurfaces
    plastic_hinge: Optional[EppPlasticHinge] = None
    control_linkage: EppControlLinkage
    root_joint: EppRootJoint
    locating_keys: Optional[EppLocatingKeys] = None
    cover_family: Optional[EppCoverFamily] = None

    @model_validator(mode="after")
    def _check(self):
        if self.shell.moulded_skin_thickness_mm >= self.shell.min_wall_mm:
            raise ValueError("shell.moulded_skin_thickness_mm must be thinner than shell.min_wall_mm")
        if self.root_joint.key_height_mm >= self.shell.min_wall_mm:
            raise ValueError("root_joint.key_height_mm must be smaller than shell.min_wall_mm (the keys sit inside the minimum foam wall)")
        return self


def run_epp_crossrefs(ef: EppFile | None, materials, structure, moulding, dfm, joints=None) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if ef is None:
        return out
    F = "epp.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    if materials is not None:
        mats = {m.id: m for m in materials.materials}
        for path, mid, rid, fam in (("shell.material", ef.shell.material, ef.shell.rule_id, "foam"),
                                    ("pockets.cover_material", ef.pockets.cover_material, ef.pockets.rule_id, "polymer"),
                                    ("fittings.material", ef.fittings.material, ef.fittings.rule_id, "polymer"),
                                    ("control_linkage.horn_material", ef.control_linkage.horn_material, ef.control_linkage.rule_id, "polymer")):
            m = mats.get(mid)
            if m is None:
                err(path, f"material '{mid}' is not defined in materials.yaml", rid)
            elif m.family != fam:
                err(path, f"material '{mid}' is a {m.family} material; expected a {fam} material", rid)
    lk = ef.locating_keys
    if lk is None:
        err("locating_keys", "no locating_keys rule: joined EPP shells get no moulded locating keys, and every EPP design says so", None, "WARNING")
    elif lk.male_diameter_mm + 2 * (lk.clearance_mm + lk.min_wall_around_mm) > ef.shell.fuselage_wall_mm:
        err("locating_keys.male_diameter_mm", f"a {lk.male_diameter_mm:g} mm key + {lk.clearance_mm:g} mm clearance + {lk.min_wall_around_mm:g} mm wall each side "
            f"does not fit the {ef.shell.fuselage_wall_mm:g} mm fuselage shell wall ({ef.shell.rule_id}): fuselage shells will get no keys", lk.rule_id, "WARNING")
    if structure is not None:
        sp = next((r for r in structure.spar_rules if r.rule_id == ef.spar.spar_rule_id), None)
        if sp is None:
            err("spar.spar_rule_id", f"structure.yaml has no spar rule '{ef.spar.spar_rule_id}'", ef.spar.rule_id)
        elif sp.spar_type != "tube":
            err("spar.spar_rule_id", f"spar rule '{ef.spar.spar_rule_id}' is a {sp.spar_type}; the EPP channel holds a tube", ef.spar.rule_id)
    if moulding is not None:
        fm = moulding.foam
        bead_min = fm.min_bead_layers_count * fm.bead_diameter_mm
        if ef.shell.min_wall_mm < bead_min:
            err("shell.min_wall_mm", f"min_wall_mm {ef.shell.min_wall_mm:g} mm is below the bead-foam moulding minimum "
                f"{fm.min_bead_layers_count} x {fm.bead_diameter_mm:g} mm = {bead_min:g} mm ({fm.rule_id}); thin walls are reported "
                "by the moulding check", ef.shell.rule_id, "WARNING")
        if ef.shell.max_section_thickness_mm > fm.max_thickness_mm:
            err("shell.max_section_thickness_mm", f"max_section_thickness_mm {ef.shell.max_section_thickness_mm:g} mm exceeds the moulding "
                f"rule's max_thickness_mm {fm.max_thickness_mm:g} mm ({fm.rule_id})", ef.shell.rule_id, "WARNING")
    else:
        err("shell", "moulding.yaml is missing: the EPP shells cannot be run through the moulding checks", ef.shell.rule_id, "WARNING")
    if joints is not None:                         # the insert horn arm comes from the printed horn rule; its bond plate must not be smaller
        hr = next((j for j in joints.joint_types if j.joint_type == "control_horn"), None)
        L = ef.control_linkage
        if hr is None:
            err("control_linkage", "joints.yaml has no control_horn joint type: the EPP insert horn arm cannot be sized", L.rule_id)
        else:
            hh = hr.typed_parameters()
            if L.base_length_mm < hh.base_length_mm or L.base_width_mm < hh.base_width_mm:
                err("control_linkage.base_length_mm", f"insert bond plate {L.base_length_mm:g} x {L.base_width_mm:g} mm is smaller than the printed horn "
                    f"plate {hh.base_length_mm:g} x {hh.base_width_mm:g} mm of {hr.rule_id}; foam needs the larger bond area", L.rule_id)
            if L.min_foam_above_recess_mm + hh.base_thickness_mm >= ef.shell.max_section_thickness_mm:
                err("control_linkage.min_foam_above_recess_mm", "recess depth plus the foam above it exceeds shell.max_section_thickness_mm", L.rule_id)
    if dfm is not None:
        ids = {p.id for p in dfm.processes}
        b = ef.manufacturing_bom
        for name in ("shell_dfm_process", "fitting_dfm_process", "tube_dfm_process"):
            if getattr(b, name) not in ids:
                err(f"manufacturing_bom.{name}", f"DFM process '{getattr(b, name)}' is not defined in dfm_processes.yaml", b.rule_id)
    return out
