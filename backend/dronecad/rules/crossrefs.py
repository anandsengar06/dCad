"""Cross-file consistency checks that a per-file schema cannot express."""
from __future__ import annotations

from collections import Counter
from typing import Callable

from .errors import ValidationIssue
from .models import (BalanceFile, ChecksFile, ComponentFile, JointsFile, MassBudgetFile, MaterialsFile,
                     PrintersFile, ProcessesFile, StructureFile)
from .ruleset import collect_rules


def run_crossref_checks(data: dict, m: MaterialsFile | None, p: ProcessesFile | None,
                        s: StructureFile | None, j: JointsFile | None, mb: MassBudgetFile | None,
                        c: ChecksFile | None, comps: dict[str, tuple[str, ComponentFile]],
                        prn: PrintersFile | None = None, bal: BalanceFile | None = None) -> list[ValidationIssue]:
    """`comps` maps component id -> (relpath, file). Any model may be None if its file failed
    validation; checks that need it are skipped (the file error is already reported)."""
    out: list[ValidationIssue] = []

    def err(file: str, path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=file, path=path, message=msg, source="crossref",
                                   severity=sev, rule_id=rule_id))

    # 1. rule_id uniqueness across ALL files
    seen: Counter[str] = Counter()
    where: dict[str, list[str]] = {}
    for rel, path, node in collect_rules(data):
        rid = node["rule_id"]
        seen[rid] += 1
        where.setdefault(rid, []).append(f"{rel}:{path}")
    for rid, n in seen.items():
        if n > 1:
            first_file = where[rid][0].split(":")[0]
            err(first_file, "", f"rule_id '{rid}' is not unique; used at {', '.join(where[rid])}", rid)

    mat_ids = {x.id for x in m.materials} if m else None
    proc_names = {x.process for x in p.processes} if p else None

    # 2. process definitions: unique, and every referenced process defined
    if p:
        dup = [k for k, v in Counter(x.process for x in p.processes).items() if v > 1]
        for d in dup:
            err("processes.yaml", "processes", f"process '{d}' is defined more than once")
    if m and proc_names is not None:
        for i, mat in enumerate(m.materials):
            for proc in mat.processes:
                if proc not in proc_names:
                    err("materials.yaml", f"materials[{i}].processes",
                        f"material '{mat.id}' lists process '{proc}' which is not defined in processes.yaml",
                        mat.rule_id)
        ids = Counter(x.id for x in m.materials)
        for k, v in ids.items():
            if v > 1:
                err("materials.yaml", "materials", f"material id '{k}' is defined {v} times")

    # 3. structure references
    def check_mat_proc(file: str, group: str, idx: int, rule, material: str, process: str | None):
        if mat_ids is not None and material not in mat_ids:
            err(file, f"{group}[{idx}].material",
                f"material '{material}' is not defined in materials.yaml", rule.rule_id)
            return None
        if m:
            mat = next(x for x in m.materials if x.id == material)
            if process is not None and process not in mat.processes:
                err(file, f"{group}[{idx}].process",
                    f"material '{material}' does not support process '{process}' "
                    f"(supported: {', '.join(mat.processes)})", rule.rule_id)
            return mat
        return None

    if s:
        procs = {x.process: x for x in p.processes} if p else {}
        for group in ("rib_rules", "spar_rules", "skin_rules"):
            for i, r in enumerate(getattr(s, group)):
                if proc_names is not None and r.process not in proc_names:
                    err("structure.yaml", f"{group}[{i}].process",
                        f"process '{r.process}' is not defined in processes.yaml", r.rule_id)
                mat = check_mat_proc("structure.yaml", group, i, r, r.material, r.process)
                pr = procs.get(r.process)
                if group == "skin_rules" and mat:
                    if not (mat.thickness_min_mm <= r.skin_thickness_mm <= mat.thickness_max_mm):
                        err("structure.yaml", f"{group}[{i}].skin_thickness_mm",
                            f"{r.skin_thickness_mm} mm is outside the allowed thickness range of "
                            f"'{mat.id}' ({mat.thickness_min_mm}-{mat.thickness_max_mm} mm)", r.rule_id)
                    if pr and r.skin_thickness_mm < pr.min_wall_thickness_mm:
                        err("structure.yaml", f"{group}[{i}].skin_thickness_mm",
                            f"{r.skin_thickness_mm} mm is below min_wall_thickness_mm "
                            f"{pr.min_wall_thickness_mm} for process '{r.process}'", r.rule_id)
                if group == "rib_rules":
                    if mat and not (mat.thickness_min_mm <= r.rib_thickness_mm <= mat.thickness_max_mm):
                        err("structure.yaml", f"{group}[{i}].rib_thickness_mm",
                            f"{r.rib_thickness_mm} mm is outside the allowed thickness range of "
                            f"'{mat.id}' ({mat.thickness_min_mm}-{mat.thickness_max_mm} mm)", r.rule_id)
                    if pr and r.rib_thickness_mm < pr.min_rib_thickness_mm:
                        err("structure.yaml", f"{group}[{i}].rib_thickness_mm",
                            f"{r.rib_thickness_mm} mm is below min_rib_thickness_mm "
                            f"{pr.min_rib_thickness_mm} for process '{r.process}'", r.rule_id)
        for i, r in enumerate(s.lightening_hole_rules):
            if proc_names is not None and r.process not in proc_names:
                err("structure.yaml", f"lightening_hole_rules[{i}].process",
                    f"process '{r.process}' is not defined in processes.yaml", r.rule_id)
        for i, r in enumerate(s.foam_core_rules):
            mat = check_mat_proc("structure.yaml", "foam_core_rules", i, r, r.material, "foam")
        for i, r in enumerate(s.safety_factors):
            pass
        # method coverage: each method that has a skin rule should be reachable
    # 4. joints
    fast_ids: set[str] | None = None
    if j:
        fast_ids = {f.id for f in j.fastener_library}
        for k, v in Counter(f.id for f in j.fastener_library).items():
            if v > 1:
                err("joints.yaml", "fastener_library", f"fastener id '{k}' is defined {v} times")
        for i, f in enumerate(j.fastener_library):
            if mat_ids is not None and f.material not in mat_ids:
                err("joints.yaml", f"fastener_library[{i}].material",
                    f"material '{f.material}' is not defined in materials.yaml", f.rule_id)
        for i, d in enumerate(j.dowel_pin_stock or []):
            if mat_ids is not None and d.material not in mat_ids:
                err("joints.yaml", f"dowel_pin_stock[{i}].material", f"material '{d.material}' is not defined in materials.yaml", d.rule_id)
        for i, jt in enumerate(j.joint_types):
            if jt.joint_type == "pin_hinge" and jt.applies_to == "wing_control_surface" and isinstance(jt.parameters, dict):
                miss = [k for k in ("cap_head_thickness_mm", "cap_head_overhang_mm", "cap_barb_undercut_mm", "cap_barb_length_mm") if jt.parameters.get(k) is None]
                if miss:
                    err("joints.yaml", f"joint_types[{i}].parameters", f"wing control surface pin hinge has no snap cap ({', '.join(miss)} missing): "
                        "the pin bore is blind at the tip end and a printed snap cap retains the pin at the root end", jt.rule_id)
            if jt.joint_type == "alignment_pins" and isinstance(jt.parameters, dict):
                dia, pmat = jt.parameters.get("pin_diameter_mm"), jt.parameters.get("pin_material")
                if isinstance(dia, (int, float)) and j.dowel_stock(float(dia), str(pmat)) is None:
                    err("joints.yaml", f"joint_types[{i}].parameters.pin_diameter_mm",
                        f"no dowel_pin_stock entry for {dia:g} mm {pmat} dowels: their standard lengths are unknown, so the pins cannot be sized", jt.rule_id)
        for i, r in enumerate(j.edge_distance_rules):
            if mat_ids is not None and r.material not in mat_ids:
                err("joints.yaml", f"edge_distance_rules[{i}].material",
                    f"material '{r.material}' is not defined in materials.yaml", r.rule_id)
        for i, jt in enumerate(j.joint_types):
            prm = jt.parameters
            if jt.joint_type in ("bolt_pattern", "hatch_retention", "access_hatch") and fast_ids is not None and prm.get("fastener") not in fast_ids:
                err("joints.yaml", f"joint_types[{i}].parameters.fastener",
                    f"fastener '{prm.get('fastener')}' is not in the fastener library", jt.rule_id)
            elif jt.joint_type in ("hatch_retention", "access_hatch") and fast_ids is not None:
                f_ = next(f for f in j.fastener_library if f.id == prm.get("fastener"))
                if f_.pilot_hole_diameter_mm is None:
                    err("joints.yaml", f"joint_types[{i}].parameters.fastener",
                        f"hatch screw '{f_.id}' ({f_.rule_id}) has no pilot_hole_diameter_mm: its pilot / tap-drill holes cannot be sized", jt.rule_id)
            for key in ("sleeve_material", "pin_material", "doubler_material"):
                if key in prm and mat_ids is not None and prm[key] not in mat_ids:
                    err("joints.yaml", f"joint_types[{i}].parameters.{key}",
                        f"material '{prm[key]}' is not defined in materials.yaml", jt.rule_id)
            if jt.joint_type == "snap_fit" and mat_ids is not None:
                for m_i, ml in enumerate(prm.get("material_limits") or []):
                    if isinstance(ml, dict) and ml.get("material") not in mat_ids:
                        err("joints.yaml", f"joint_types[{i}].parameters.material_limits[{m_i}].material",
                            f"material '{ml.get('material')}' is not defined in materials.yaml", jt.rule_id)
        # every bolt-pattern fastener material needs an edge-distance rule for the plates it passes through
    # 5. components
    for cid, (rel, cf) in comps.items():
        comp = cf.component
        stem = rel.split("/")[-1].removesuffix(".yaml")
        if stem != comp.id:
            err(rel, "component.id", f"component id '{comp.id}' must match the file name '{stem}.yaml'", comp.rule_id)
        if cf.meta.file != comp.id:
            err(rel, "meta.file", f"meta.file '{cf.meta.file}' must equal the component id '{comp.id}'", comp.rule_id)
        if fast_ids is not None:
            for i, h in enumerate(comp.mounting_pattern.holes):
                if h.fastener not in fast_ids:
                    err(rel, f"component.mounting_pattern.holes[{i}].fastener",
                        f"fastener '{h.fastener}' is not in the fastener library (joints.yaml)", comp.rule_id)
    # 6. mass budget
    if mb:
        for k, v in Counter(b.section for b in mb.section_budgets).items():
            if v > 1:
                err("mass_budget.yaml", "section_budgets", f"section '{k}' has {v} budgets; expected one")
        total = sum(b.max_mass_g for b in mb.section_budgets)
        if total > mb.total_budget.max_empty_mass_g * (1 + mb.total_budget.tolerance_pct / 100):
            err("mass_budget.yaml", "section_budgets",
                f"sum of section budgets ({total:g} g) exceeds the total budget "
                f"{mb.total_budget.max_empty_mass_g:g} g (+{mb.total_budget.tolerance_pct:g}%)",
                mb.total_budget.rule_id, sev="WARNING")
    # 6b. printers
    if prn:
        ids = [x.id for x in prn.printers]
        for k, v in Counter(ids).items():
            if v > 1:
                err("printers.yaml", "printers", f"printer id '{k}' is defined {v} times")
        if prn.default_printer not in ids:
            err("printers.yaml", "default_printer", f"default_printer '{prn.default_printer}' is not defined in printers")
        if m:
            by_id = {x.id: x for x in m.materials}
            for i, pt in enumerate(prn.printers):
                for j, mid in enumerate(pt.supported_materials):
                    path = f"printers[{i}].supported_materials[{j}]"
                    mat = by_id.get(mid)
                    if mat is None:
                        err("printers.yaml", path, f"material '{mid}' is not defined in materials.yaml", pt.rule_id)
                        continue
                    if "print" not in mat.processes:
                        err("printers.yaml", path, f"material '{mid}' does not support process 'print'", pt.rule_id)
                    if mat.requires_hardened_nozzle and pt.nozzle_material != "hardened_steel":
                        err("printers.yaml", path, f"material '{mid}' is abrasive (requires_hardened_nozzle) but printer "
                            f"'{pt.id}' has a {pt.nozzle_material} nozzle", pt.rule_id)
    # 6c. balance: one CG envelope truth. BAL-CG-001 drives the balance check; MSB-CG-001 states the same envelope for the
    #     mass budget. A mismatch is a WARNING (not an ERROR) so either file can still be edited through a single proposal.
    if bal and mb:
        cl, env = bal.cg_limits, mb.cg_envelope
        if (cl.forward_limit_pct_mac, cl.aft_limit_pct_mac) != (env.cg_min_pct_mac, env.cg_max_pct_mac):
            err("balance.yaml", "cg_limits",
                f"CG envelope {cl.forward_limit_pct_mac:g}-{cl.aft_limit_pct_mac:g}% MAC differs from mass_budget.yaml "
                f"{env.rule_id} ({env.cg_min_pct_mac:g}-{env.cg_max_pct_mac:g}% MAC); the balance check uses {cl.rule_id}. "
                f"Make both files state the same limits.", cl.rule_id, sev="WARNING")
        ml, tb = bal.mass_limits, mb.total_budget
        if ml.max_total_mass_g < tb.max_empty_mass_g:
            err("balance.yaml", "mass_limits.max_total_mass_g",
                f"max all-up mass {ml.max_total_mass_g:g} g is below the empty-mass budget {tb.max_empty_mass_g:g} g "
                f"({tb.rule_id}); an aircraft at its empty-mass budget could never pass {ml.rule_id}.", ml.rule_id, sev="WARNING")
    # 7. checks
    if c:
        for k, v in Counter(x.id for x in c.checks).items():
            if v > 1:
                err("airworthiness_checks.yaml", "checks", f"check id '{k}' is defined {v} times")
        types = Counter(x.check_type for x in c.checks)
        for k, v in types.items():
            if v > 1:
                err("airworthiness_checks.yaml", "checks", f"check_type '{k}' appears {v} times; expected one",
                    sev="WARNING")
    return out


def run_ingest_crossrefs(ing, checks: ChecksFile | None) -> list[ValidationIssue]:
    """ingest_classification.yaml: the assembly interference check takes its depth limit from the airworthiness
    'interference' check (AWC-INT-*); without it the import can only report overlaps without a limit."""
    out: list[ValidationIssue] = []
    if ing is None:
        return out
    if checks is not None and not any(c.check_type == "interference" for c in checks.checks):
        out.append(ValidationIssue(file="ingest_classification.yaml", path="interference",
                                   message="no 'interference' check in airworthiness_checks.yaml; the assembly import has no "
                                           "max_interference_mm depth limit and uses 0.05 mm", source="crossref",
                                   severity="WARNING", rule_id=ing.interference.rule_id))
    if ing.hardware.max_length_mm <= ing.min_size.min_extent_mm:
        out.append(ValidationIssue(file="ingest_classification.yaml", path="hardware.max_length_mm",
                                   message=f"hardware.max_length_mm ({ing.hardware.max_length_mm:g}) must be larger than "
                                           f"min_size.min_extent_mm ({ing.min_size.min_extent_mm:g})", source="crossref",
                                   severity="ERROR", rule_id=ing.hardware.rule_id))
    return out


def run_dfm_crossrefs(dfm, m: MaterialsFile | None) -> list[ValidationIssue]:
    """dfm_processes.yaml: unique process ids, every material exists in materials.yaml, every process material has a price,
    no duplicate price entries, process-specific prices name a defined process."""
    out: list[ValidationIssue] = []
    if dfm is None:
        return out
    F = "dfm_processes.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    ids = [p.id for p in dfm.processes]
    for k, v in Counter(ids).items():
        if v > 1:
            err("processes", f"process id '{k}' is defined {v} times")
    mat_ids = {x.id for x in m.materials} if m else None
    for i, pr in enumerate(dfm.material_prices):
        if mat_ids is not None and pr.material not in mat_ids:
            err(f"material_prices[{i}].material", f"material '{pr.material}' is not defined in materials.yaml", pr.rule_id)
        if pr.process is not None and pr.process not in ids:
            err(f"material_prices[{i}].process", f"process '{pr.process}' is not defined in processes of this file", pr.rule_id)
    for k, v in Counter((x.material, x.process) for x in dfm.material_prices).items():
        if v > 1:
            err("material_prices", f"material '{k[0]}'{' for process ' + repr(k[1]) if k[1] else ''} has {v} prices; expected one")
    for i, p in enumerate(dfm.processes):
        for j, mid in enumerate(p.materials):
            if mat_ids is not None and mid not in mat_ids:
                err(f"processes[{i}].materials[{j}]", f"material '{mid}' is not defined in materials.yaml", p.rule_id)
            elif dfm.price(mid, p.id) is None:
                err(f"processes[{i}].materials[{j}]", f"material '{mid}' has no entry in material_prices (needed for the cost "
                    f"estimate of process '{p.id}')", p.rule_id)
    return out
