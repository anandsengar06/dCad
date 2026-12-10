"""monthly_quantity.yaml: monthly quantity -> manufacturing technique per part class (QTY-* rules, docs/MONTHLY_QUANTITY.md).

QTY-INP-001 the accepted range of the stated quantity, QTY-BND-* quantity bands (one techniques.yaml technique per part class),
QTY-CMP-001 the composite-variant rule (variants.yaml). Nothing here defines a process: every technique is a techniques.yaml id.
Cross-file checks (run by the loader): the bands are contiguous and cover input.min..input.max, every technique exists and makes the
part class, the technique's own volume window (TEC-SEL-001) does not call it 'not suitable' at either end of the band, the composite
variant exists and is built by the technique's generator. Optional file: without it the quantity recommendation answers
QUANTITY_RULES_MISSING (409) and validation warns. All values PLACEHOLDER.
"""
from __future__ import annotations

from typing import Annotated

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, Rule, Strict
from .techniques_model import PART_CLASSES, PartClassT

Count = Annotated[int, Field(ge=1, le=10_000_000)]
TechId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]*$", max_length=64)]
Sentence = Annotated[str, Field(min_length=10, max_length=300)]


class QtyInput(Rule):
    """QTY-INP-001: range of the monthly quantity a person may state."""
    min_units_per_month_count: Count
    max_units_per_month_count: Count

    @model_validator(mode="after")
    def _check(self):
        if self.min_units_per_month_count > self.max_units_per_month_count:
            raise ValueError("min_units_per_month_count must be <= max_units_per_month_count")
        return self


class QtyProcesses(Strict):
    wing: TechId
    tail: TechId
    fuselage: TechId
    control_surface: TechId
    fittings: TechId
    spar: TechId
    rib_plate: TechId


class QtyBand(Rule):
    """QTY-BND-*: one quantity band and the technique per part class inside it."""
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=60)]
    from_units_per_month_count: Count
    to_units_per_month_count: Count
    reason: Sentence
    processes: QtyProcesses

    @model_validator(mode="after")
    def _check(self):
        if self.from_units_per_month_count > self.to_units_per_month_count:
            raise ValueError("from_units_per_month_count must be <= to_units_per_month_count")
        return self

    def technique_for(self, part_class: str) -> str:
        return getattr(self.processes, part_class)


class QtyComposite(Rule):
    """QTY-CMP-001: units stated as the composite variant get composite lifting surfaces."""
    variant: Ident
    technique: TechId
    part_classes: Annotated[list[PartClassT], Field(min_length=1)]
    max_units_per_month_count: Count
    reason: Sentence

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.part_classes)) != len(self.part_classes):
            raise ValueError("part_classes must be unique")
        return self


class MonthlyQuantityFile(Strict):
    meta: Meta
    input: QtyInput
    bands: Annotated[list[QtyBand], Field(min_length=1, max_length=20)]
    composite: QtyComposite

    @model_validator(mode="after")
    def _check(self):
        ids = [b.id for b in self.bands]
        if len(set(ids)) != len(ids):
            raise ValueError("band ids must be unique")
        return self

    def band_for(self, units: int) -> QtyBand | None:
        return next((b for b in self.bands if b.from_units_per_month_count <= units <= b.to_units_per_month_count), None)


def run_monthly_quantity_crossrefs(qf: MonthlyQuantityFile | None, techniques, variants) -> list[ValidationIssue]:
    """Cross-file checks. Every issue names the QTY rule it comes from."""
    out: list[ValidationIssue] = []
    if qf is None:
        return out
    F = "monthly_quantity.yaml"

    def err(path: str, msg: str, rule_id: str | None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    # contiguous bands covering input.min..input.max
    lo, hi = qf.input.min_units_per_month_count, qf.input.max_units_per_month_count
    expect = lo
    for i, b in enumerate(qf.bands):
        if b.from_units_per_month_count != expect:
            what = "a gap" if b.from_units_per_month_count > expect else "an overlap"
            err(f"bands[{i}].from_units_per_month_count", f"band '{b.id}' starts at {b.from_units_per_month_count} but the previous band "
                f"(or input.min_units_per_month_count) ends so that it should start at {expect}: {what} in the quantity bands", b.rule_id)
        expect = b.to_units_per_month_count + 1
    if qf.bands and qf.bands[-1].to_units_per_month_count != hi:
        err(f"bands[{len(qf.bands) - 1}].to_units_per_month_count", f"the last band ends at {qf.bands[-1].to_units_per_month_count} but "
            f"input.max_units_per_month_count is {hi} ({qf.input.rule_id}): the bands must cover the whole accepted range", qf.bands[-1].rule_id)

    if techniques is None:
        err("bands", "techniques.yaml is missing: the quantity bands name techniques from it, so no recommendation can be made", None, "WARNING")
        return out
    from dronecad.techniques.catalogue import volume_test
    sel = techniques.selection
    for i, b in enumerate(qf.bands):
        for cls in PART_CLASSES:
            tid = b.technique_for(cls)
            t = techniques.technique(tid)
            if t is None:
                err(f"bands[{i}].processes.{cls}", f"technique '{tid}' is not defined in techniques.yaml", b.rule_id)
                continue
            if cls not in t.applies_to:
                err(f"bands[{i}].processes.{cls}", f"technique '{tid}' ({t.rule_id}) does not make {cls} parts (makes: {', '.join(t.applies_to)})",
                    b.rule_id)
                continue
            for end in (b.from_units_per_month_count, b.to_units_per_month_count):
                if volume_test(t, sel, float(end))[0] == "not_suitable":
                    err(f"bands[{i}].processes.{cls}", f"technique '{tid}' ({t.rule_id}) is not suitable at {end} per month: its volume window is "
                        f"{t.volume_min_per_month_count}-{t.volume_max_per_month_count} (x{sel.possible_band_factor:g}, {sel.rule_id}); move the "
                        f"band break point or pick another technique", b.rule_id)
                    break
    c = qf.composite
    t = techniques.technique(c.technique)
    if t is None:
        err("composite.technique", f"technique '{c.technique}' is not defined in techniques.yaml", c.rule_id)
    else:
        for j, cls in enumerate(c.part_classes):
            if cls not in t.applies_to:
                err(f"composite.part_classes[{j}]", f"technique '{c.technique}' ({t.rule_id}) does not make {cls} parts", c.rule_id)
        if volume_test(t, sel, float(c.max_units_per_month_count))[0] == "not_suitable":
            err("composite.max_units_per_month_count", f"technique '{c.technique}' ({t.rule_id}) is not suitable at {c.max_units_per_month_count} "
                f"per month (window {t.volume_min_per_month_count}-{t.volume_max_per_month_count}, x{sel.possible_band_factor:g}, {sel.rule_id})",
                c.rule_id)
    if variants is None:
        err("composite.variant", "variants.yaml is missing: the composite variant cannot be checked", c.rule_id, "WARNING")
    else:
        v = next((x for x in variants.variants if x.id == c.variant), None)
        if v is None:
            err("composite.variant", f"variant '{c.variant}' is not defined in variants.yaml", c.rule_id)
        elif t is not None and v.design_method != t.generator_method:
            err("composite.variant", f"variant '{c.variant}' ({v.rule_id}) is built by method '{v.design_method}' but technique "
                f"'{c.technique}' is generated by '{t.generator_method}'", c.rule_id)
    return out
