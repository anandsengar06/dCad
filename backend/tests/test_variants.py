"""Product variants from ONE source design (variants.yaml, VAR-* rules; docs/VARIANTS.md).

Fast tests use fabricated designs / summaries with hand-computed numbers (interface identity, deltas, combined BOM, one battery
position, propagation plan and record, assembly mapping, rule validation, API validation and flow with a stub job runner).
ONE heavy end-to-end test builds a foam and a composite variant of samples/cad/wing_rough.step and checks the interface findings.
Frame: X aft, Y starboard, Z up, mm in the design frame (root leading edge at the origin)."""
import csv
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dronecad.rules import load_ruleset, validate_texts
from dronecad.variants import assembly_map, balance_plan, compare as C, interfaces as I, propagation as P

from conftest import CONFIG

CAD = Path(__file__).resolve().parents[2] / "samples" / "cad"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def R(rs):
    return rs.variants


# ------------------------------------------------------------------ fabricated design snapshots
def part(no, kind, process, mat, bbox, mass_kg=0.1, centroid_mm=(80, 400, 0), name=None, vol_cm3=100.0, features=(), standard=False):
    return {"part_no": no, "name": name or no, "kind": kind, "process": process, "material_id": mat, "standard": standard, "qty": 1,
            "mass_kg": mass_kg, "bbox_mm": list(bbox), "features": list(features), "centroid_m": [c / 1000 for c in centroid_mm],
            "volume_cm3": vol_cm3}


TUBE = "Spar tube 10 x 1 x 790 mm"


def snap(key, *, spar_x=50.0, od=10, comp_x=60.0, hinge=True, holes=(), root_y=0.0):
    parts = [part("WNG-001-SKU", "skin", "composite", "gfrp_fabric_prepreg", (0, root_y, -10, 200, 800, 10)),
             part("WNG-001-SPAR", "spar_tube", "purchased", "cf_tube_pultruded", (45, 5, -5, 55, 795, 5), name=f"Spar tube {od} x 1 x 790 mm",
                  standard=True, features=[{"kind": "spar_tube", "params": {"length_mm": 790}, "location_mm": None}])]
    if holes:
        parts.append(part("WNG-001-JNT", "mount_pad", "print", "petg", (10, 0, -5, 40, 20, 5),
                          features=[{"kind": "screw_hole", "params": {"diameter_mm": d}, "location_mm": list(loc)} for loc, d in holes]))
    s = {"section": "wing", "mirror_factor": 2, "spar_axis_mm": [[spar_x, 5, 0], [spar_x, 795, 0]],
         "components": [{"label": "Servo L", "component_id": "servo_micro_9g", "type": "servo", "span_mm": 300.0, "chord_x_mm": comp_x, "rotate_90": False}]}
    if hinge:
        s["control_surfaces"] = [{"name": "aileron", "span_mm": [400.0, 750.0], "hinge_line_x_mm": [150.0, 150.0]}]
    return {"key": key, "summary": s, "parts": parts}


def by(findings, check, variant=None):
    out = [f for f in findings if f["check"] == check and (variant is None or f["variant"] == variant)]
    assert out, f"no finding {check} for {variant}"
    return out[0]


# ------------------------------------------------------------------ interfaces (VAR-IFC-001..005)
def test_interface_extraction_reads_the_stored_design(R):
    i = I.extract(snap("foam_plastic", holes=[((20, 10, 0), 3.2)]), R)
    assert i["root_joint"] == {"root_y_mm": 0.0, "parts": ["WNG-001-JNT", "WNG-001-SKU"], "envelope_mm": [0.0, 200.0, -10.0, 10.0]}
    assert i["spar"]["axis_mm"] == [[50.0, 5.0, 0.0], [50.0, 795.0, 0.0]] and (i["spar"]["od_mm"], i["spar"]["wall_mm"], i["spar"]["length_mm"]) == (10.0, 1.0, 790.0)
    assert i["component_pockets"][0]["chord_x_mm"] == 60.0 and i["hinge_lines"][0]["hinge_line_x_mm"] == [150.0, 150.0]
    assert i["mounting_holes"] == [{"kind": "screw_hole", "part_no": "WNG-001-JNT", "location_mm": [20.0, 10.0, 0.0], "diameter_mm": 3.2}]


def test_identical_interfaces_pass_with_rule_ids(R):
    f = I.compare([snap("foam_plastic"), snap("composite", spar_x=50.3)], "foam_plastic", R)
    assert [x["rule_id"] for x in f] == ["VAR-IFC-001", "VAR-IFC-002", "VAR-IFC-003", "VAR-IFC-004", "VAR-IFC-005"]
    assert {x["check"]: x["status"] for x in f} == {"variant.interface.root_joint": "PASS", "variant.interface.spar": "PASS",
                                                    "variant.interface.component_pockets": "PASS", "variant.interface.hinge_lines": "PASS",
                                                    "variant.interface.mounting_holes": "PASS"}
    sp = by(f, "variant.interface.spar", "composite")
    assert sp["details"]["position_deviation_mm"] == 0.3 and "0.30 mm" in sp["message"]        # 50.3 - 50.0 at both stations, tol 0.5


def test_interface_mismatches_are_reported_per_rule(R):
    # spar 0.6 mm aft (> 0.5 tol) and a 12 mm tube; servo 2 mm aft (> 1.0); no aileron; extra screw holes only in the composite variant
    f = I.compare([snap("foam_plastic"), snap("composite", spar_x=50.6, od=12, comp_x=62.0, hinge=False, holes=[((20, 10, 0), 3.2)])], "foam_plastic", R)
    sp = by(f, "variant.interface.spar", "composite")
    assert sp["status"] == "FAIL" and sp["rule_id"] == "VAR-IFC-002" and sp["details"]["position_deviation_mm"] == 0.6 and sp["details"]["od_deviation_mm"] == 2.0
    pk = by(f, "variant.interface.component_pockets", "composite")
    assert pk["status"] == "FAIL" and "'Servo L' chord_x 62 vs 60 mm" in pk["message"] and pk["suggested_fix"]
    hl = by(f, "variant.interface.hinge_lines", "composite")
    assert hl["status"] == "FAIL" and "not modelled" in hl["message"]          # a missing hinge line is drift, not "not modelled" severity
    mh = by(f, "variant.interface.mounting_holes", "composite")
    assert mh["status"] == "WARN" and mh["rule_id"] == "VAR-IFC-005"           # generator-dependent: severity_when_not_modelled
    # same holes but 0.4 mm apart (tol 0.3) and a different diameter
    f2 = I.compare([snap("a", holes=[((20, 10, 0), 3.2)]), snap("b", holes=[((20.4, 10, 0), 3.4)])], "a", R)
    assert by(f2, "variant.interface.mounting_holes", "b")["status"] == "FAIL"
    f3 = I.compare([snap("a", holes=[((20, 10, 0), 3.2)]), snap("b", holes=[((20.2, 10, 0), 3.4)])], "a", R)
    assert "diameter 3.4 vs 3.2 mm" in by(f3, "variant.interface.mounting_holes", "b")["message"]
    rj = by(I.compare([snap("a"), snap("b", root_y=1.5)], "a", R), "variant.interface.root_joint", "b")
    assert rj["status"] == "FAIL" and rj["details"]["root_y_mm"] == 1.5


def test_shared_hardware_spar_tube_and_servos(R):
    rows = [{"key": k, "bom": [], "parts": s["parts"], "components": s["summary"]["components"]} for k, s in
            (("a", snap("a")), ("b", snap("b", od=12)))]
    f = C.hardware_findings(rows, R, "a", assembly=False)
    assert by(f, "variant.hardware.spar_tube", "b")["status"] == "WARN" and by(f, "variant.hardware.spar_tube", "b")["rule_id"] == "VAR-HW-001"
    assert by(f, "variant.hardware.servos", "b")["status"] == "PASS"


# ------------------------------------------------------------------ deltas and combined BOM
def row(key, mass, cgx, pct, cost=None, n=3, bom=None):
    return {"key": key, "mass_g": mass, "cg_mm": [cgx, 0, 0], "cg_pct_mac": pct, "part_count": n,
            "cost": None if cost is None else {"unit_eur": cost}, "bom": bom}


def test_delta_table_hand_calculation(R):
    d = C.delta_table([row("foam_plastic", 660.0, 61.46, 30.73, [10, 14]), row("composite", 700.0, 63.14, 31.57, [30, 50], n=5)], "foam_plastic", R.comparison)
    f, c = d
    assert f["d_mass_g"] == 0.0 and f["levels"]["mass"] == "same"
    # +40 g = +6.06 % (< 10 % warn); CG +1.68 mm, +0.84 % MAC (< 2); cost mid 40 vs 12 EUR = +233.33 % (> 25) -> warn
    assert (c["d_mass_g"], c["d_mass_pct"], c["d_cg_x_mm"], c["d_cg_pct_mac"]) == (40.0, 6.06, 1.68, 0.84)
    assert (c["cost_mid_eur"], c["d_cost_eur"], c["d_cost_pct"], c["d_part_count"]) == (40.0, 28.0, 233.33, 2)
    assert c["levels"] == {"mass": "ok", "cg": "ok", "cost": "warn", "parts": "ok"} and c["rule_id"] == "VAR-CMP-001"


def test_combined_bom_variant_part_numbers_and_used_in(R):
    tube = {"part_no": "WNG-001-SPAR", "name": TUBE, "kind": "spar_tube", "material_id": "cf_tube_pultruded", "process": "purchased", "standard": True,
            "qty": 2, "mass_g": 30.0, "volume_cm3": 14.0, "centroid_mm": [50, 400, 0], "process_family": "purchased"}
    skin = lambda v: {"part_no": "WNG-001-SKU", "name": "Upper skin", "kind": "skin", "material_id": "gfrp_fabric_prepreg", "process": "composite",
                      "standard": False, "qty": 2, "mass_g": 50.0, "volume_cm3": v, "centroid_mm": [80, 400, 0], "process_family": "composite"}
    core = {"part_no": "WNG-001-F01", "name": "Foam core", "kind": "foam_core", "material_id": "epp_30", "process": "foam", "standard": False,
            "qty": 2, "mass_g": 20.0, "volume_cm3": 600.0, "centroid_mm": [70, 400, 0], "process_family": "foam_moulded"}
    rows = [{"key": "foam_plastic", "bom": [tube, skin(100.0), core]}, {"key": "composite", "bom": [tube, skin(100.5)]},
            {"key": "print_prototype", "bom": [tube, skin(120.0)]}]
    b = C.combined_bom(rows, {"foam_plastic": "VF", "composite": "VC", "print_prototype": "VP"}, R.comparison)
    nos = {x["variant_part_no"]: x["used_in"] for x in b["rows"]}
    # tube identical everywhere -> base number; skins: foam & composite within 1 % volume -> common, print skin +20 % -> -VP; core foam only -> -VF
    assert nos == {"WNG-001-SPAR": ["foam_plastic", "composite", "print_prototype"], "WNG-001-SKU": ["foam_plastic", "composite"],
                   "WNG-001-F01-VF": ["foam_plastic"], "WNG-001-SKU-VP": ["print_prototype"]}
    assert b["common"] == ["WNG-001-SKU", "WNG-001-SPAR"] and b["specific"] == {"foam_plastic": ["WNG-001-F01-VF"], "composite": [],
                                                                                 "print_prototype": ["WNG-001-SKU-VP"]}
    assert C.combined_bom(rows, {"foam_plastic": "VF", "composite": "VC", "print_prototype": "VP"}, R.comparison) == b      # deterministic


# ------------------------------------------------------------------ one battery position (VAR-BAL-001)
ENV = {"forward_limit_pct_mac": 25, "aft_limit_pct_mac": 35, "warn_margin_pct_mac": 2}
MAC = {"le_x_mm": 0.0, "length_mm": 200.0}


def test_common_battery_position_window(R):
    # MAC 200 mm at x 0: CG must be in [54, 66] mm. Foam: M 960 g, CG 61.4583, battery 300 g at 40 -> window
    # 40 + (54 - 61.4583) 960/300 = 16.13 .. 40 + (66 - 61.4583) 3.2 = 54.53. Composite: M 700 g, CG 63.1429 ->
    # 40 + (54 - 63.1429) 7/3 = 18.67 .. 40 + (66 - 63.1429) 7/3 = 46.67. Intersection 18.67..46.67 holds 40: no move needed.
    bat = {"name": "Battery", "mass_g": 300.0, "x_mm": 40.0}
    p = balance_plan.plan([{"key": "foam_plastic", "total_mass_g": 960.0, "cg_x_mm": 61.4583, "mac": MAC, "battery": bat},
                           {"key": "composite", "total_mass_g": 700.0, "cg_x_mm": 63.142857, "mac": MAC, "battery": bat}], ENV, R.balance, "foam_plastic")
    assert p["status"] == "PASS" and p["common_x_mm"] == 40.0 and p["window_mm"] == [18.7, 46.7] and p["finding"]["rule_id"] == "VAR-BAL-001"
    assert [v["window_mm"] for v in p["per_variant"]] == [[16.1, 54.5], [18.7, 46.7]] and p["per_variant"][1]["cg_pct_mac_now"] == 31.57


def test_no_common_battery_position_reports_the_gap(R):
    # composite CG 80 mm (M 700, battery 300 at 40): window 40 + (54 - 80) 7/3 = -20.67 .. 40 + (66 - 80) 7/3 = 7.33;
    # foam window 16.13..54.53 -> gap 16.13 - 7.33 = 8.8 mm (<= 20 mm spread: PASS with an adjustable tray); needed positions
    # foam 40 (inside), composite 7.33 (nearest to 40).
    bat = {"name": "Battery", "mass_g": 300.0, "x_mm": 40.0}
    rows = [{"key": "foam_plastic", "total_mass_g": 960.0, "cg_x_mm": 61.4583, "mac": MAC, "battery": bat},
            {"key": "composite", "total_mass_g": 700.0, "cg_x_mm": 80.0, "mac": MAC, "battery": bat}]
    p = balance_plan.plan(rows, ENV, R.balance, "foam_plastic")
    assert p["common_x_mm"] is None and p["gap_mm"] == 8.8 and p["status"] == "PASS" and p["tray_range_mm"] == [7.3, 40.0]
    assert p["per_variant"][1]["battery_x_needed_mm"] == 7.3 and p["per_variant"][1]["cg_pct_mac_after"] == 33.0       # aft limit - margin
    rows[1]["cg_x_mm"] = 90.0          # window -44 .. -16.67: gap 32.8 mm > 20 mm -> severity_on_spread (WARN)
    assert balance_plan.plan(rows, ENV, R.balance, "foam_plastic")["status"] == "WARN"
    nr = balance_plan.plan([{"key": "a", "total_mass_g": 1, "cg_x_mm": 0, "mac": MAC, "battery": None}], ENV, R.balance, "a")
    assert nr["status"] == "NOT_RUN" and nr["finding"]["status"] == "WARN" and "battery point mass" in nr["text"]
    assert balance_plan.battery_name([{"name": "Payload", "mass_g": 500}, {"name": "LiPo battery", "mass_g": 300}], "Battery") == "LiPo battery"


# ------------------------------------------------------------------ propagation (VAR-SYNC-001)
FIELDS = ["components", "control_surfaces", "quick_release", "default_retention", "point_masses"]


def test_propagation_plan_respects_divergence_frozen_and_point_masses(R):
    base = P.shared_inputs({}, FIELDS)
    assert base == {"components": [], "control_surfaces": [], "quick_release": False, "default_retention": "screws", "point_masses": []}
    new = {**base, "components": [{"component_id": "servo_micro_9g", "label": "S"}], "point_masses": [{"name": "Battery", "mass_g": 300}]}
    v = lambda k, **kw: {"key": k, "design_id": 1, "state": "READY", "status": "READY", "inputs": base, **kw}
    acts = P.plan_actions(new, ["components", "point_masses"], [
        v("a"), v("b", diverged=True, diverged_fields=["components"]), v("c", state="APPROVED"), v("d", diverged=True),
        v("e", inputs=new), v("f", design_id=None)])
    got = {a["variant"]: (a["action"], a["fields"]) for a in acts}
    assert got == {"a": ("new_version", ["components", "point_masses"]), "b": ("point_masses", ["point_masses"]),
                   "c": ("skip_frozen", ["components", "point_masses"]), "d": ("skip_diverged", []), "e": ("unchanged", []),
                   "f": ("skip_no_design", [])}
    assert "kept diverged: components" in acts[1]["reason"] and "new-version" in acts[2]["hint"]
    # point masses alone on an IN_REVIEW design are locked; a new geometry version is not
    assert P.plan_actions(new, ["point_masses"], [v("x", state="IN_REVIEW")])[0]["action"] == "skip_frozen"
    assert P.plan_actions(new, ["components"], [v("x", state="IN_REVIEW")])[0]["action"] == "new_version"


def test_drift_findings_and_record(R):
    base = P.shared_inputs({}, FIELDS)
    moved = {**base, "quick_release": True}
    f = P.drift_findings(base, FIELDS, [{"key": "a", "design_id": 1, "inputs": base}, {"key": "b", "design_id": 2, "inputs": moved},
                                        {"key": "c", "design_id": 3, "inputs": moved, "diverged": True, "diverged_fields": ["quick_release"],
                                         "diverged_by": "ana", "diverge_reason": "prototype only"}], R.propagation)
    assert [(x["variant"], x["status"]) for x in f] == [("a", "PASS"), ("b", "WARN"), ("c", "PASS")]
    assert "quick_release" in f[1]["message"] and f[1]["rule_id"] == "VAR-SYNC-001" and "DIVERGED" in f[2]["message"]
    e1 = P.record_entry(2, "propagate", "2026-12-01T10:00:00+00:00", "ana", fields=["quick_release"], values={"quick_release": True}, results=[])
    e2 = P.record_entry(2, "propagate", "2026-12-01T10:00:00+00:00", "ana", fields=["quick_release"], values={"quick_release": True}, results=[])
    assert e1 == e2 and len(e1["values_sha256"]) == 64 and "| 2 | 2026-12-01T10:00:00+00:00 | ana | propagate | quick_release |" in P.record_markdown([e1])


# ------------------------------------------------------------------ assembly mapping
def test_assembly_body_mapping_hand_calculation(R, rs):
    mats = {m.id: (m.density_kg_m3, m.mass_allowance_pct, m.rule_id) for m in rs.materials.materials}
    parts = [{"part_no": "ASM-001-B001", "name": "B001 shell", "role": "skin", "material_id": "abs", "process_family": None, "volume_cm3": 50.0,
              "centroid_mm": [100, 0, 0]},
             {"part_no": "ASM-001-B002", "name": "B002 pin", "role": "hardware", "material_id": None, "process_family": None, "volume_cm3": 2.0,
              "centroid_mm": [300, 0, 0]},
             {"part_no": "ASM-001-B003", "name": "B003 open", "role": "unknown", "material_id": None, "process_family": None, "volume_cm3": None,
              "centroid_mm": [0, 0, 0]}]
    areas = {"ASM-001-B001": (40000.0, "solid")}
    comp = assembly_map.map_parts(parts, areas, R.variant("composite"), mats)
    g = mats["gfrp_fabric_prepreg"]
    # skin in composite: thickness override 0.5 mm x area/2 = 20000 mm2 -> 10 cm3 x density (+allowance)
    assert comp[0]["mass_g"] == round(10.0 * g[0] / 1000 * (1 + g[1] / 100), 3) and "thickness ESTIMATE 0.5 mm" in comp[0]["mass_note"]
    a2 = mats["stainless_a2"]
    assert comp[1]["mass_g"] == round(2.0 * a2[0] / 1000 * (1 + a2[1] / 100), 3) and comp[1]["standard"] is True
    assert comp[2]["mass_g"] is None and "no trusted volume" in comp[2]["mass_note"]
    foam = assembly_map.map_parts(parts, areas, R.variant("foam_plastic"), mats)
    ab = mats["abs"]
    assert foam[0]["mass_g"] == round(50.0 * ab[0] / 1000 * (1 + ab[1] / 100), 3) and foam[0]["dfm_process"] == "injection_moulding"
    mc = assembly_map.mass_cg(foam, [{"name": "Battery", "mass_g": 100, "x_mm": 0, "y_mm": 0, "z_mm": 0}])
    m1, m2 = foam[0]["mass_g"], foam[1]["mass_g"]
    assert mc["incomplete"] == ["ASM-001-B003"] and mc["mass_g"] == round(m1 + m2 + 100, 2)
    assert mc["cg_mm"][0] == round((m1 * 100 + m2 * 300) / (m1 + m2 + 100), 2)
    f = I.assembly_findings(["foam_plastic", "composite"], "foam_plastic", R)
    assert [x["rule_id"] for x in f] == ["VAR-IFC-001", "VAR-IFC-002", "VAR-IFC-003", "VAR-IFC-004", "VAR-IFC-005"] and all(x["status"] == "PASS" for x in f)


# ------------------------------------------------------------------ rule file
def test_variants_rules_load_and_are_placeholder(rs, R, schema_dir):
    assert sum(1 for r in rs.rule_index.values() if r.file == "variants.yaml") == 13      # 3 VAR-DEF + 5 VAR-IFC + 2 VAR-HW + CMP + BAL + SYNC
    assert "variants.yaml" in rs.placeholder_files and [v.part_suffix for v in R.variants] == ["VF", "VC", "VP"]
    from dronecad.rules import variants_model as VM
    from dronecad.rules.loader import schema_set
    s = schema_set(schema_dir).schemas["variants"]
    assert set(s["properties"]) == set(VM.VariantsFile.model_fields)
    pairs = [(s["properties"]["variants"]["items"]["properties"], VM.VariantDef), (s["$defs"]["role_entry"]["properties"], VM.RoleEntry),
             (s["$defs"]["process_entry"]["properties"], VM.ProcessEntry), (s["properties"]["interfaces"]["items"]["properties"], VM.InterfaceRule),
             (s["properties"]["shared_hardware"]["items"]["properties"], VM.SharedHardware), (s["properties"]["comparison"]["properties"], VM.VariantComparison),
             (s["properties"]["balance"]["properties"], VM.VariantBalance), (s["properties"]["propagation"]["properties"], VM.VariantPropagation),
             (s["properties"]["variants"]["items"]["properties"]["design_options"]["properties"], VM.DesignOptions)]
    for props, model in pairs:
        assert set(props) == set(model.model_fields), model.__name__


@pytest.mark.parametrize("old,new,where,msg", [
    ("material: epp_30, dfm_process: epp_foam_moulding}", "material: unobtainium, dfm_process: epp_foam_moulding}", "role_map[2].material", "not defined in materials.yaml"),
    ("part_suffix: VC", "part_suffix: VF", "variants[1].part_suffix", "must be unique"),
    ("reference_variant: foam_plastic", "reference_variant: wood", "comparison.reference_variant", "not a variant id"),
    ("dfm_process: injection_moulding}\n      - {role: rib_plate", "dfm_process: blow_moulding}\n      - {role: rib_plate", "dfm_process", "not defined in dfm_processes.yaml"),
    ("part_suffix: VP", "part_suffix: P1", "part_suffix", "does not match"),
    ("    design_options: {infill_pct: 15}\n", "", None, None),
])
def test_invalid_variant_rules_are_rejected_with_location(texts, schema_dir, old, new, where, msg):
    assert old in texts["variants.yaml"]
    texts["variants.yaml"] = texts["variants.yaml"].replace(old, new, 1)
    rs2, issues = validate_texts(texts, schema_dir)
    if where is None:                     # removing optional design options stays valid
        assert rs2 is not None
        return
    errs = [i for i in issues if i.severity == "ERROR" and i.file == "variants.yaml"]
    assert rs2 is None and errs and any(where in i.path and msg in i.message for i in errs), [i.format() for i in errs]
    assert all(i.line for i in errs)


def test_design_options_only_for_print(texts, schema_dir):
    texts["variants.yaml"] = texts["variants.yaml"].replace("    design_method: composite\n", "    design_method: composite\n    design_options: {infill_pct: 20}\n", 1)
    rs2, issues = validate_texts(texts, schema_dir)
    assert rs2 is None and any("print method only" in i.message and i.rule_id == "VAR-DEF-COMP" for i in issues)


# ------------------------------------------------------------------ API with fabricated designs (no CAD build)
class StubRunner:
    def __init__(self):
        self.jobs = []

    def enqueue(self, name, oid):
        self.jobs.append((name, oid))


@pytest.fixture()
def api(tmp_path):
    from dronecad.app.db import Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    app.state.variants.runner = StubRunner()
    with app.state.sm() as s:
        pr = Project(name="Variants"); s.add(pr); s.flush()
        ana = {"analysis": {"part_class": "wing", "unit_scale": 1.0, "flags": [],
                            "params": {"semispan_mm": 800.0, "root_chord_mm": 200.0, "tip_chord_mm": 200.0, "le_sweep_deg": 0.0}}}
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="a" * 64, status="READY", ingest=ana,
                    confirm={"part_class": "wing", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t", "confirmed_at": "2026-12-01T00:00:00+00:00"})
        fu = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="b" * 64, status="READY", ingest={"analysis": {"part_class": "fuselage"}},
                    confirm={"part_class": "fuselage"})
        nu = Upload(project_id=pr.id, filename="new.step", ext=".step", sha256="c" * 64, status="AWAITING_CONFIRMATION")
        s.add_all([up, fu, nu]); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        s.add(Part(upload_id=fu.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
        s.commit()
        ids = (up.id, fu.id, nu.id)
    return TestClient(app), app, ids


def fill(app, did, parts, summary):
    """Stand-in for the generator: store READY parts and summary on a queued variant design."""
    from dronecad.app.db import Design, DesignPart
    with app.state.sm() as s:
        d = s.get(Design, did)
        d.status, d.ruleset_id, d.summary, d.findings = "READY", app.state.rules.active.ruleset_id, summary, [
            {"check": "x", "status": "PASS", "message": "ok", "rule_id": None}, {"check": "y", "status": "WARN", "message": "w", "rule_id": None}]
        for p in parts:
            s.add(DesignPart(design_id=did, part_no=p["part_no"], name=p["name"], kind=p["kind"], material_id=p["material_id"], process=p["process"],
                             standard=p["standard"], qty=1, mass_kg=p["mass_kg"], volume_m3=p["volume_cm3"] * 1e-6, centroid_m=p["centroid_m"],
                             bbox_mm=p["bbox_mm"], features=p["features"]))
        s.commit()


def test_api_create_validation_errors_are_actionable(api):
    c, app, (wid, fid, nid) = api
    post = lambda uid, body: c.post(f"/api/uploads/{uid}/variants", json={"created_by": "ana", **body})
    r = post(wid, {"variants": ["foam_plastic", "wood"]})
    assert r.status_code == 422 and "VARIANT_UNKNOWN" in r.json()["detail"] and "composite" in r.json()["detail"]
    assert "VARIANTS_EMPTY" in post(wid, {"variants": []}).json()["detail"]
    assert "VARIANT_DUPLICATE" in post(wid, {"variants": ["composite", "composite"]}).json()["detail"]
    r = post(fid, {"variants": ["foam_plastic", "print_prototype"]})
    assert r.status_code == 422 and "VARIANT_METHOD_UNSUPPORTED" in r.json()["detail"] and "lifting surfaces" in r.json()["detail"]
    r = post(nid, {"variants": ["composite"]})
    assert r.status_code == 409 and "UPLOAD_NOT_CONFIRMED" in r.json()["detail"]
    r = post(wid, {"variants": ["composite"], "shared_inputs": {"components": [{"component_id": "servo_micro_9g", "label": "S", "span_frac": 0.4,
                                                                                  "chord_frac": 0.3, "retention": "snap"}]}})
    assert r.status_code == 422 and "SNAP_FIT_PRINT_ONLY" in r.json()["detail"] and "'auto'" in r.json()["detail"]
    r = post(wid, {"variants": ["composite"], "shared_inputs": {"components": [{"component_id": "nope"}]}})
    assert r.status_code == 422 and "Unknown component 'nope'" in r.json()["detail"]
    r = post(wid, {"variants": ["composite"], "shared_inputs": {"point_masses": [{"name": "B", "mass_g": -1, "x_mm": 0, "y_mm": 0, "z_mm": 0}]}})
    assert r.status_code == 422 and "POINT_MASS_INVALID" in r.json()["detail"]
    r = post(wid, {"variants": ["composite"], "shared_inputs": {"colour": "red"}})
    assert r.status_code == 422 and "Unknown shared input(s): colour" in r.json()["detail"]
    r = post(wid, {"variants": ["composite"], "base_design_id": 999})
    assert r.status_code == 422 and "VARIANT_BASE_FOREIGN" in r.json()["detail"]
    r = post(wid, {"variants": ["composite"], "reference_variant": "foam_plastic"})
    assert r.status_code == 422 and "VARIANT_REFERENCE_UNKNOWN" in r.json()["detail"]
    assert c.post(f"/api/uploads/{wid}/variants", json={"variants": ["composite"]}).status_code == 422        # created_by required
    assert c.get("/api/variant-sets/77").status_code == 404 and "VARIANT_SET_NOT_FOUND" in c.get("/api/variant-sets/77").json()["detail"]
    assert app.state.variants.runner.jobs == [] and c.get(f"/api/uploads/{wid}/variant-sets").json() == []      # nothing half-created
    opts = c.get(f"/api/uploads/{fid}/variant-options").json()
    assert {v["id"]: v["available"] for v in opts["variants"]} == {"foam_plastic": False, "composite": False, "print_prototype": True}


def test_api_variant_set_flow_compare_propagate_diverge_package(api):
    c, app, (wid, _, _) = api
    servo = {"component_id": "servo_micro_9g", "label": "Servo L", "span_frac": 0.4, "chord_frac": 0.3}
    bat = {"name": "Battery", "mass_g": 300, "x_mm": 40, "y_mm": 0, "z_mm": 0}
    r = c.post(f"/api/uploads/{wid}/variants", json={"variants": ["composite", "foam_plastic"], "created_by": "ana", "name": "Trainer",
                                                    "shared_inputs": {"components": [servo], "point_masses": [bat]}})
    assert r.status_code == 201, r.text
    vs = r.json()
    sid = vs["id"]
    assert [v["id"] for v in vs["variants"]] == ["foam_plastic", "composite"] and vs["reference"] == "foam_plastic"     # rule order + rule reference
    did = {d["variant"]: d["design_id"] for d in vs["designs"]}
    assert sorted(app.state.variants.runner.jobs) == sorted(("generate", i) for i in did.values())
    d_f = c.get(f"/api/designs/{did['foam_plastic']}").json()
    assert d_f["method"] == "foam_plastic" and d_f["options"]["variant"] == {"set_id": sid, "variant_id": "foam_plastic", "part_suffix": "VF", "rule_id": "VAR-DEF-FOAM"}
    assert d_f["options"]["components"][0]["retention"] == "screws" and d_f["options"]["point_masses"][0]["mass_g"] == 300.0
    assert c.get(f"/api/designs/{did['composite']}").json()["options"]["components"] == d_f["options"]["components"]       # same shared inputs

    cmp0 = c.get(f"/api/variant-sets/{sid}?dfm=false").json()
    assert [v["status"] for v in cmp0["variants"]] == ["QUEUED", "QUEUED"] and by(cmp0["findings"], "variant.design", "composite")["status"] == "WARN"

    # generator stand-in: foam 2 x (100 + 200 + 30) g, composite 2 x (120 + 50 + 30) g (port panel mirrored)
    s_f, s_c = snap("foam_plastic"), snap("composite", spar_x=50.2, comp_x=62.0)
    fparts = [part("WNG-001-SKU", "skin", "composite", "gfrp_fabric_prepreg", (0, 0, -10, 200, 800, 10), 0.1, (80, 400, 0), vol_cm3=100.0),
              part("WNG-001-F01", "foam_core", "foam", "epp_30", (5, 0, -8, 190, 800, 8), 0.2, (70, 400, 0), vol_cm3=600.0),
              {**s_f["parts"][1], "mass_kg": 0.03, "centroid_m": [0.05, 0.4, 0.0], "volume_cm3": 14.0}]
    cparts = [part("WNG-001-SKU", "skin", "composite", "gfrp_fabric_prepreg", (0, 0, -10, 200, 800, 10), 0.12, (80, 400, 0), vol_cm3=120.0),
              part("WNG-001-R01F", "rib", "composite", "cfrp_ud_prepreg", (60, 0, -9, 140, 2, 9), 0.05, (100, 400, 0), vol_cm3=30.0),
              {**s_c["parts"][1], "mass_kg": 0.03, "centroid_m": [0.05, 0.4, 0.0], "volume_cm3": 14.0}]
    fill(app, did["foam_plastic"], fparts, {**s_f["summary"], "kind": "foam_plastic", "control_surfaces": []})
    fill(app, did["composite"], cparts, {**s_c["summary"], "kind": "composite", "control_surfaces": []})

    cmp = c.get(f"/api/variant-sets/{sid}?dfm=false").json()
    f, co = cmp["variants"]
    # hand calc: foam 660 g + 300 g battery = 960 g; CG x = (660 x 71.2121 + 300 x 40) / 960 = 61.458 mm = 30.73 % MAC (MAC 200 mm at x 0)
    #            composite 400 g + 300 g = 700 g; CG x = (400 x 80.5 + 300 x 40) / 700 = 63.143 mm = 31.57 % MAC
    assert (f["mass_g"], f["cg_pct_mac"], co["mass_g"], co["cg_pct_mac"]) == (960.0, 30.73, 700.0, 31.57)
    assert (f["part_count"], f["parts_per_aircraft"], co["process_families"]) == (3, 6, {"composite": 2, "purchased": 1})
    d = {x["key"]: x for x in cmp["deltas"]}["composite"]
    assert (d["d_mass_g"], d["d_mass_pct"], d["levels"]["mass"]) == (-260.0, -27.08, "warn")
    assert by(cmp["findings"], "variant.interface.spar", "composite")["status"] == "PASS"                 # 0.2 mm < 0.5 mm
    assert by(cmp["findings"], "variant.interface.component_pockets", "composite")["status"] == "FAIL"    # 2 mm > 1 mm
    bp = cmp["battery_plan"]
    assert bp["status"] == "PASS" and bp["common_x_mm"] == 40.0 and bp["battery"] == "Battery"
    nos = {b["variant_part_no"]: b["used_in"] for b in cmp["bom"]["rows"]}
    assert nos == {"WNG-001-SPAR": ["foam_plastic", "composite"], "WNG-001-F01-VF": ["foam_plastic"], "WNG-001-SKU-VF": ["foam_plastic"],
                   "WNG-001-SKU-VC": ["composite"], "WNG-001-R01F-VC": ["composite"]}
    assert all(x["status"] == "PASS" for x in cmp["findings"] if x["check"] == "variant.sync")
    assert cmp["findings_summary"]["FAIL"] >= 1 and "not a structural analysis" in cmp["disclaimer"].lower()
    assert c.get(f"/api/variant-sets/{sid}?dfm=false").json() == cmp        # deterministic
    cd = c.get(f"/api/variant-sets/{sid}?volume_per_month=2500").json()      # DFM per variant (no model GLB here: nothing costed, no crash)
    assert [v["cost"]["volume_per_month"] for v in cd["variants"]] == [2500.0, 2500.0] and cd["variants"][0]["cost_error"] is None
    assert "WNG-001-F01" in cd["variants"][0]["cost"]["not_costed"]
    assert c.get(f"/api/variant-sets/{sid}?volume_per_month=-5").status_code == 422

    # drift: the composite variant gets a new version through the normal design endpoint (components moved)
    servo2 = {**servo, "chord_frac": 0.35}
    nd = c.post(f"/api/designs/{did['composite']}/components", json={"components": [servo2], "created_by": "bo"}).json()
    assert nd["options"]["variant"]["variant_id"] == "composite"           # the tag follows new versions
    cmp2 = c.get(f"/api/variant-sets/{sid}?dfm=false").json()
    assert cmp2["variants"][1]["design_id"] == nd["id"] and by(cmp2["findings"], "variant.sync", "composite")["status"] == "WARN"

    # propagate the composite variant's components to the set: foam gets a new version, composite unchanged; record entry
    bad = c.post(f"/api/variant-sets/{sid}/propagate", json={"created_by": "ana"})
    assert bad.status_code == 422 and "VARIANT_PROPAGATE_INPUT" in bad.json()["detail"]
    r = c.post(f"/api/variant-sets/{sid}/propagate", json={"source_variant": "composite", "created_by": "ana", "note": "servo moved aft"})
    assert r.status_code == 201, r.text
    e = r.json()["entry"]
    acts = {a["variant"]: a for a in e["results"]}
    assert e["fields"] == ["components"] and e["seq"] == 2 and acts["composite"]["action"] == "unchanged" and acts["foam_plastic"]["action"] == "new_version"
    new_foam = acts["foam_plastic"]["new_design_id"]
    nf = c.get(f"/api/designs/{new_foam}").json()
    assert nf["options"]["components"][0]["chord_frac"] == 0.35 and nf["options"]["previous_design_id"] == did["foam_plastic"]
    assert nf["options"]["point_masses"][0]["name"] == "Battery"                   # other shared inputs carried over
    assert c.post(f"/api/variant-sets/{sid}/propagate", json={"source_variant": "composite", "created_by": "ana"}).json()["detail"].startswith("NOTHING_TO_PROPAGATE")

    # point masses only: stored on the current versions (no new version)
    r = c.post(f"/api/variant-sets/{sid}/propagate", json={"changes": {"point_masses": [{**bat, "x_mm": 45}]}, "created_by": "ana"})
    acts = {a["variant"]: a["action"] for a in r.json()["entry"]["results"]}
    assert acts == {"foam_plastic": "point_masses", "composite": "point_masses"}
    assert c.get(f"/api/designs/{nd['id']}").json()["options"]["point_masses"][0]["x_mm"] == 45.0

    # diverge needs a reason; a diverged variant is skipped and reported as diverged, not as drift
    r = c.post(f"/api/variant-sets/{sid}/variants/composite/diverge", json={"diverged": True, "fields": ["quick_release"], "updated_by": "bo"})
    assert r.status_code == 422 and "DIVERGE_REASON_REQUIRED" in r.json()["detail"]
    assert c.post(f"/api/variant-sets/{sid}/variants/wood/diverge", json={"reason": "x", "updated_by": "bo"}).status_code == 404
    r = c.post(f"/api/variant-sets/{sid}/variants/composite/diverge", json={"diverged": True, "fields": ["quick_release"],
                                                                            "reason": "composite wing keeps tool joints", "updated_by": "bo"})
    assert r.status_code == 200 and r.json()["entry"]["event"] == "diverge"
    r = c.post(f"/api/variant-sets/{sid}/propagate", json={"changes": {"quick_release": True}, "created_by": "ana"})
    acts = {a["variant"]: a["action"] for a in r.json()["entry"]["results"]}
    assert acts == {"foam_plastic": "new_version", "composite": "skip_diverged"}
    cmp3 = c.get(f"/api/variant-sets/{sid}?dfm=false").json()
    assert [e["event"] for e in cmp3["propagation_record"]] == ["create", "propagate", "propagate", "diverge", "propagate"]
    assert cmp3["variants"][1]["diverged"] is True and len(cmp3["history"]["foam_plastic"]) == 3

    # documents: matrix md / csv, combined BOM, package
    md = c.get(f"/api/variant-sets/{sid}?dfm=false&format=md").text
    assert "# Variant matrix - Trainer" in md and "VAR-IFC-003" in md and "## Propagation record" in md and "Used in variants" in md
    rows = list(csv.DictReader(io.StringIO(c.get(f"/api/variant-sets/{sid}?dfm=false&format=csv").text)))
    assert [x["variant"] for x in rows] == ["foam_plastic", "composite"] and rows[0]["reference"] == "foam_plastic"
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/variant-sets/{sid}/package?dfm=false").content))
    assert sorted(z.namelist()) == ["README.txt", "combined_bom.csv", "comparison.json", "propagation_record.json", "variant_findings.csv",
                                    "variant_matrix.csv", "variant_matrix.md"]
    assert "DRAFT" in z.read("README.txt").decode() and len(json.loads(z.read("propagation_record.json"))) == 5
    head = next(csv.reader(io.StringIO(z.read("combined_bom.csv").decode())))      # current versions are re-generating: header only
    assert {"variant_part_no", "used_in_variants", "qty_foam_plastic", "qty_composite"} <= set(head)
    assert c.get(f"/api/uploads/{wid}/variant-sets").json()[0]["record_entries"] == 5
    # the source upload is untouched
    assert c.get(f"/api/uploads/{wid}").json()["sha256"] == "a" * 64


# ------------------------------------------------------------------ end to end (CAD build: heavy)
def test_e2e_foam_and_composite_variants_of_the_sample_wing(tmp_path):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "V"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    sha = c.get(f"/api/uploads/{u['id']}").json()["sha256"]
    r = c.post(f"/api/uploads/{u['id']}/variants", json={"variants": ["foam_plastic", "composite"], "created_by": "a",
                                                        "shared_inputs": {"point_masses": [{"name": "Battery", "mass_g": 250, "x_mm": 60, "y_mm": 0, "z_mm": 0}]}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    cmp = c.get(f"/api/variant-sets/{sid}?dfm=false").json()
    assert [v["status"] for v in cmp["variants"]] == ["READY", "READY"], [v["error"] for v in cmp["variants"]]
    ifc = {(f["check"], f["variant"]): f for f in cmp["findings"] if f["check"].startswith("variant.interface.")}
    assert {f["rule_id"] for f in ifc.values()} == {"VAR-IFC-001", "VAR-IFC-002", "VAR-IFC-003", "VAR-IFC-004", "VAR-IFC-005"}
    # both generators use the same spar rule (STR-SPR-001) on the same confirmed upload: the spar is identical
    sp = ifc[("variant.interface.spar", "composite")]
    assert sp["status"] == "PASS" and sp["details"]["position_deviation_mm"] <= 0.5 and sp["details"]["od_mm"] == [10.0, 10.0]
    rj = ifc[("variant.interface.root_joint", "composite")]
    assert rj["rule_id"] == "VAR-IFC-001" and rj["status"] in ("PASS", "FAIL") and "root_y_mm" in rj["details"]
    assert ifc[("variant.interface.component_pockets", None)]["status"] == "PASS"          # no components in either: nothing to compare
    assert by(cmp["findings"], "variant.hardware.spar_tube", "composite")["status"] in ("PASS", "WARN")
    f, co = cmp["variants"]
    assert f["mass_g"] > 250 and co["mass_g"] > 250 and f["cg_pct_mac"] is not None and co["cg_pct_mac"] is not None
    assert "WNG-001-SPAR" in {b["part_no"] for b in cmp["bom"]["rows"]}
    assert cmp["battery_plan"]["battery"] == "Battery" and cmp["battery_plan"]["status"] in ("PASS", "WARN")
    assert c.get(f"/api/uploads/{u['id']}").json()["sha256"] == sha            # the source upload is never modified
    cd = c.get(f"/api/variant-sets/{sid}?volume_per_month=3000").json()          # DFM cost ranges per variant from the design models
    for v in cd["variants"]:
        assert v["cost_error"] is None and v["cost"]["unit_eur"][1] >= v["cost"]["unit_eur"][0] > 0, v["cost"]
    md = c.get(f"/api/variant-sets/{sid}?dfm=false&format=md").text
    assert "VAR-IFC-002" in md and "WNG-001-SPAR" in md
