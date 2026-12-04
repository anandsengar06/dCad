"""bay_generator.yaml: printable battery / payload bay, canopy and fit-check generator rules (BGN-* rules, docs/BAY_GENERATOR.md). PLACEHOLDER.

Geometry sizes of the printed bay shell, tray, rails, latch, connector window, cable channel, mounting flange, retention hardware,
canopy frame and the fit-check parts. None of these is a structural design value; the checklist flags BGN-FLG-* are always WARN.
Optional file: without it the generator answers BAY_GENERATOR_RULES_MISSING (409) and the bay check still works.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .cr_common import Text
from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, RuleId, Strict

Count = Annotated[int, Field(ge=1, le=1000)]
Code = Annotated[str, Field(pattern=r"^[A-Z]{2,5}$")]
FLAG_TOPICS: tuple[str, ...] = ("mounting_load_path", "fitcheck_scope")


class BgnShell(Rule):
    """BGN-SHL-001: shell walls, floor, corners and outside ribs."""
    wall_thickness_mm: PosMm
    floor_thickness_mm: PosMm
    corner_radius_mm: NonNegMm
    rib_thickness_mm: PosMm
    rib_pitch_mm: PosMm
    rib_depth_mm: NonNegMm
    rib_height_pct: Annotated[float, Field(gt=0, le=100)]


class BgnTray(Rule):
    """BGN-TRY-001: swappable tray, rails, clearances, key, handle."""
    wall_thickness_mm: PosMm
    floor_thickness_mm: PosMm
    rail_width_mm: PosMm
    rail_height_mm: PosMm
    rail_clearance_mm: NonNegMm
    slide_clearance_mm: NonNegMm
    lead_in_chamfer_mm: NonNegMm
    key_clearance_mm: NonNegMm
    handle_width_mm: PosMm
    handle_height_mm: PosMm
    handle_thickness_mm: PosMm


class BgnLatch(Rule):
    """BGN-LAT-001: tray position latch (cantilever tab, hook, notches)."""
    beam_length_mm: PosMm
    beam_width_mm: PosMm
    beam_thickness_mm: PosMm
    hook_height_mm: PosMm
    hook_length_mm: PosMm
    notch_clearance_mm: NonNegMm
    notch_depth_mm: PosMm
    snap_rule_id: RuleId
    max_strain_utilisation_ratio: Annotated[float, Field(gt=0, le=1)]


class BgnWindow(Rule):
    """BGN-WIN-001: connector window."""
    margin_mm: NonNegMm
    min_web_mm: PosMm
    cable_hole_margin_mm: NonNegMm


class BgnCable(Rule):
    """BGN-CBL-001: cable channel and tie-wrap slots."""
    channel_clearance_mm: NonNegMm
    min_channel_width_mm: PosMm
    channel_depth_mm: PosMm
    channel_length_mm: PosMm
    tie_slot_width_mm: PosMm
    tie_slot_thickness_mm: PosMm
    tie_slot_pitch_mm: PosMm


class BgnMount(Rule):
    """BGN-MNT-001: mounting flange tabs."""
    flange_width_mm: PosMm
    flange_thickness_mm: PosMm
    clearance_hole_extra_mm: NonNegMm
    fastener: Ident
    insert: Ident
    screws_per_side_count: Count
    hole_edge_distance_diameters: Annotated[float, Field(gt=0, le=20)]


class BgnRetention(Rule):
    """BGN-RET-001: retention hardware (clip, bosses, bar)."""
    clip_hook_thickness_mm: PosMm
    clip_hook_overhang_mm: PosMm
    clip_beam_width_mm: PosMm
    boss_diameter_mm: PosMm
    boss_height_mm: PosMm
    bar_width_mm: PosMm
    bar_thickness_mm: PosMm


class BgnCanopy(Rule):
    """BGN-CAN-001: hatch frame, lip, finger notch, bosses."""
    frame_flange_width_mm: PosMm
    frame_flange_thickness_mm: PosMm
    finger_notch_radius_mm: PosMm
    finger_notch_depth_mm: PosMm
    boss_diameter_mm: PosMm
    boss_height_mm: PosMm
    hinge_boss_width_mm: PosMm
    surface_samples_count: Annotated[int, Field(ge=3, le=101)]
    corner_overlap_mm: NonNegMm


class BgnFit(Rule):
    """BGN-FIT-001: fit-check print parts."""
    base_plate_thickness_mm: PosMm
    datum_pin_diameter_mm: PosMm
    datum_pin_height_mm: PosMm
    datum_hole_clearance_mm: NonNegMm
    step_gauge_step_mm: PosMm
    step_gauge_count: Annotated[int, Field(ge=2, le=30)]
    step_gauge_nominal_width_mm: PosMm
    label_plate_thickness_mm: PosMm
    trim_wall_height_mm: PosMm


class BgnNumbering(Rule):
    """BGN-NUM-001: part-number codes."""
    bay_code: Code
    canopy_code: Code
    fitcheck_code: Code

    @model_validator(mode="after")
    def _check(self):
        if len({self.bay_code, self.canopy_code, self.fitcheck_code}) != 3:
            raise ValueError("bay_code, canopy_code and fitcheck_code must be three different codes")
        return self


class BgnFlag(Rule):
    """BGN-FLG-001..002: checklist item, always WARN, never PASS."""
    topic: Literal["mounting_load_path", "fitcheck_scope"]
    status_emitted: Literal["WARN"]
    text: Text
    required_signoff_role: Ident


class BayGeneratorFile(Strict):
    meta: Meta
    shell: BgnShell
    tray: BgnTray
    latch: BgnLatch
    window: BgnWindow
    cable: BgnCable
    mount: BgnMount
    retention: BgnRetention
    canopy: BgnCanopy
    fitcheck: BgnFit
    numbering: BgnNumbering
    flags: Annotated[list[BgnFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        miss = [t for t in FLAG_TOPICS if t not in topics]
        if miss:
            raise ValueError(f"flags: topics {miss} are missing (all BGN-FLG items are always emitted)")
        return self


def run_bay_generator_crossrefs(bf: BayGeneratorFile | None, joints, processes, roles) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if bf is None:
        return out
    F = "bay_generator.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    if joints is not None:
        fast = {f.id for f in joints.fastener_library}
        for path, fid, rid in (("mount.fastener", bf.mount.fastener, bf.mount.rule_id), ("mount.insert", bf.mount.insert, bf.mount.rule_id)):
            if fid not in fast:
                err(path, f"fastener '{fid}' is not in the fastener library (joints.yaml)", rid)
        snap = next((j for j in joints.joint_types if j.rule_id == bf.latch.snap_rule_id), None)
        if snap is None:
            err("latch.snap_rule_id", f"joint rule '{bf.latch.snap_rule_id}' is not defined in joints.yaml", bf.latch.rule_id)
        elif snap.joint_type != "snap_fit":
            err("latch.snap_rule_id", f"joint rule '{bf.latch.snap_rule_id}' is a {snap.joint_type} rule; a snap_fit rule is needed (its allowable strain is used)", bf.latch.rule_id)
    prn = next((p for p in processes.processes if p.process == "print"), None) if processes is not None else None
    if prn is not None:
        for path, v, lim, what, rid in (
                ("shell.wall_thickness_mm", bf.shell.wall_thickness_mm, prn.min_wall_thickness_mm, "minimum wall", bf.shell.rule_id),
                ("shell.floor_thickness_mm", bf.shell.floor_thickness_mm, prn.min_wall_thickness_mm, "minimum wall", bf.shell.rule_id),
                ("tray.wall_thickness_mm", bf.tray.wall_thickness_mm, prn.min_wall_thickness_mm, "minimum wall", bf.tray.rule_id),
                ("tray.floor_thickness_mm", bf.tray.floor_thickness_mm, prn.min_wall_thickness_mm, "minimum wall", bf.tray.rule_id),
                ("latch.beam_thickness_mm", bf.latch.beam_thickness_mm, prn.min_wall_thickness_mm, "minimum wall", bf.latch.rule_id),
                ("shell.rib_thickness_mm", bf.shell.rib_thickness_mm, prn.min_rib_thickness_mm, "minimum rib", bf.shell.rule_id)):
            if v < lim:
                err(path, f"{v:g} mm is below the print process {what} {lim:g} mm ({prn.rule_id}): the part would not print", rid)
        if bf.cable.tie_slot_thickness_mm < prn.min_wall_thickness_mm:
            err("cable.tie_slot_thickness_mm", "tie-wrap slot thinner than the minimum print wall", bf.cable.rule_id, "WARNING")
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(bf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    return out
