import json

import pytest

from dronecad.rules import RuleValidationError, load_ruleset, validate_texts
from dronecad.rules.cli import main as cli_main
from dronecad.rules.lint import lint_schema_units
from dronecad.rules.loader import schema_set
from dronecad.rules.units import has_valid_unit_name, to_si

from conftest import CONFIG


def errors(texts, schema_dir):
    rs, issues = validate_texts(texts, schema_dir)
    return rs, [i for i in issues if i.severity == "ERROR"]


def one(errs, **match):
    hits = [e for e in errs if all(match[k] in getattr(e, k) for k in match)]
    assert hits, f"no error matching {match}; got:\n" + "\n".join(e.format() for e in errs)
    return hits[0]


# ---------------------------------------------------------------- happy path
def test_shipped_rules_load_and_are_flagged_placeholder(schema_dir):
    rs = load_ruleset(CONFIG / "rules", schema_dir)
    assert rs.ruleset_id.startswith("rs-")
    assert len(rs.placeholder_files) == len(rs.file_versions)       # all example files
    assert not rs.is_released
    assert rs.material("cfrp_ud_prepreg").density_kg_m3 == 1550
    assert set(rs.components) == {"servo_micro_9g", "strobe_light_led", "antenna_whip",
                                  "battery_4s_1500", "flight_controller_30x30", "esc_30a",
                                  "battery_pack_swap_6s4p", "payload_generic"}      # + swappable pack and generic payload (change-request roadmap)


def test_ruleset_id_is_deterministic_and_ignores_comments(texts, schema_dir):
    a, _ = validate_texts(texts, schema_dir)
    texts["materials.yaml"] = "# an extra comment\n" + texts["materials.yaml"]
    b, _ = validate_texts(texts, schema_dir)
    assert a.ruleset_id == b.ruleset_id
    texts["materials.yaml"] = texts["materials.yaml"].replace("density_kg_m3: 1550", "density_kg_m3: 1560")
    c, _ = validate_texts(texts, schema_dir)
    assert c.ruleset_id != a.ruleset_id


def test_every_rule_is_traceable(schema_dir):
    rs = load_ruleset(CONFIG / "rules", schema_dir)
    ref = rs.trace("STR-RIB-001")
    assert (ref.file, ref.path, ref.version) == ("structure.yaml", "rib_rules[0]", 1)
    # 142 = 84 base + 2 balance + 17 ingest classification + 2 materials (EPO, ABS) + 29 DFM + 8 roles/auth/release.
    # Each module's own test asserts its file's count below; update this number when rules are added.
    BGN_RULES = 12      # bay_generator.yaml (wave 3 bay + canopy generator): 10 geometry rules BGN-SHL/TRY/LAT/WIN/CBL/MNT/RET/CAN/FIT/NUM + 2 flags BGN-FLG
    assert len(rs.rule_index) == 142 + 1 + 13 + 85 + 71 + (27 + 5) + 8 + (6 + 2) + 61 + 3 + 3 + (13 + 15 + 6 + 6 + 17 + 5 + 2) + 7 + (5 + 2 + 1) + BGN_RULES + (13 + 9) + (18 + 10) + 5 + (11 + 1 + 3 + 1) + 1 + 7 + 2 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 10 + 2 + 1 + 1      # + 1 RMN-NXT-001 next-steps suggestions (remaining.yaml next_steps); + 1 RMN-PCT-001 part-count report (remaining.yaml part_count); + 2 plastic hinges for EPP surfaces: EPP-HNG-001 (epp.yaml plastic_hinge) + WI-JOIN-PLHINGE (workinst.yaml); + 10 winglets.yaml WGL-* (SEL GEO RNG, 3 built-in tip types PLN/BLD/RKD, MFG MFG-002 STP, AERO cruise estimate; owner types WGL-OWN-* add to this); + 1 WI-FIX-ROUTE foam router templates (workinst.yaml fixtures.router_template); + 1 EPP-CVR-001 standard EPP cover sizes (epp.yaml cover_family); + 1 WI-FIX-CUT cut gauges (workinst.yaml fixtures.cut_gauge); + 1 WI-FIX-SDJ sleeve drill jig (workinst.yaml fixtures.sleeve_drill_jig); + 1 RMN-PRD-001 printed pushrod family (remaining.yaml printed_pushrod); + 1 RMN-PGT-001 pushrod guide tube (remaining.yaml pushrod_guide_tube); + 1 RMN-SAS-001 servo arm slot (remaining.yaml servo_arm_slot); + 1 ING-CLS-CSB control surface bodies made with their wing in one Make (ingest_classification.yaml control_surface_body); + 1 JNT-FLD-001 field vs factory joints (joints.yaml joint_classification); + 1 EPP-KEY-001 moulded locating keys on joined EPP shells (epp.yaml locating_keys); + 1 WI-HAND-001 left / right handed parts (workinst.yaml handedness); + 1 JNT-DWL-001 dowel pin stocked lengths (joints.yaml dowel_pin_stock); + 2 in-house ribs / plates: ING-CLS-SPLATE (ingest_classification.yaml) + TEC-MAKE-001 (techniques.yaml); + 7 monthly_quantity.yaml QTY-* (INP, 5 BND, CMP: monthly quantity -> process per part); + 1 CHG-REM-001 revision_match (changereq.yaml, remember decisions across revisions); + 16 vacuum casting: 11 vacuum_casting.yaml VCS-* + TEC-VCS-001 + 3 MAT-PU-* + PRC-VCS-001; + 5 remaining.yaml RMN-*; + 18 mounts.yaml MNT-* + 10 recovery.yaml RCV-*; + 13 harness.yaml HAR-* + 9 keepout.yaml KOZ-*; + 12 bay_generator.yaml BGN-*; + 2 MAT-AUTO-001/002 in material_import.yaml (auto-assign); + 7 sourcing.yaml SRC-* (supplier directory policy + BOM findings); + 64 change-request roadmap (WP-A): 13 connectors.yaml CON-* + 15 payload_bays.yaml PBY-* + 6 payload_interfaces.yaml PIF-* (4 policy + 2 example interfaces) + 6 changereq.yaml CHG-* + 17 canopy.yaml CNP-* + 5 fitcheck.yaml FIT-* + 2 components (CMP-BAT-002 swappable pack, CMP-PAY-001 generic payload); + 1 BAL-TGT-001 design CG target defaults (balance.yaml) + 13 variants.yaml (product variants: VAR-DEF/IFC/HW/CMP/BAL/SYNC) + 85 quality.yaml (QLT-*) + 71 workinst.yaml (WI-*, incl. WI-PREC-010/011 control horn, WI-JOIN-TAPE / WI-TAPE-001 EPP tape hinge, WI-SPR-001 EPP spar retention, WI-PREC-012 hinge pin snap cap) + 27 moulding.yaml (MLD-*) + 8 techniques.yaml (TEC-*) + 6 epp.yaml (EPP-*) + 61 cnc.yaml (CNC-*) + 3 TEC-CNC-* techniques + 3 DFM-PRC-MILL/TURN/ROUTER
    assert sum(1 for r in rs.rule_index.values() if r.file == 'ingest_classification.yaml') == 17 + 1 + 1     # + ING-CLS-SPLATE + ING-CLS-CSB (control_surface_body)
    assert sum(1 for r in rs.rule_index.values() if r.file == 'dfm_processes.yaml') == 29 + 3     # DFM-PLANT, DFM-ASM, 17 DFM-MAT-*, 10 DFM-PRC-* + 3 CNC (MILL, TURN, ROUTER)
    assert sum(1 for r in rs.rule_index.values() if r.file == 'roles.yaml') == 9     # roles.yaml ROLE-* (7, incl. engineer) + REL-SOD-001 + SEC-AUTH-001
    assert sum(1 for r in rs.rule_index.values() if r.file == 'variants.yaml') == 13     # 3 VAR-DEF + 5 VAR-IFC + 2 VAR-HW + VAR-CMP + VAR-BAL + VAR-SYNC
    assert sum(1 for r in rs.rule_index.values() if r.file == 'quality.yaml') == 85     # TOL + 34 CHR + GAU-001 + 14 gauges + DAT + 11 STK + 3 SMP + 3 CLS + FAI + 9 INC + 5 TLG + MCG + QC
    assert sum(1 for r in rs.rule_index.values() if r.file == 'workinst.yaml') == 67 + 5 + 3 + 1     # LAB ZONE CLS JNT + 12 PAIR + 11 JOIN + 5 TRQ + 3 ADH + 7 STN + SEQ + 12 PREC + 4 TST + QC PPE + 6 FIX + WI-JOIN-TAPE + WI-TAPE-001 + WI-SPR-001 + WI-PREC-012 + WI-JOIN-PLHINGE + WI-HAND-001
    assert sum(1 for r in rs.rule_index.values() if r.file == 'moulding.yaml') == 27 + 5     # PL + 3 DFT + DCR + INJ + FOAM + COMP + 4 PRS + 9 MAT + 2 EJ + 4 SPI + 2 WALL + 2 VNT + PACK (mould pack)
    assert sum(1 for r in rs.rule_index.values() if r.file == 'techniques.yaml') == 8 + 3 + 1 + 1     # + TEC-MAKE-001;    # TEC-SEL-001 + 7 techniques + 3 TEC-CNC-* + TEC-VCS-001 (count those 4 in the total with their modules' rules) (added with cnc.yaml; count those 3 in the total with the CNC rules)
    assert sum(1 for r in rs.rule_index.values() if r.file == 'epp.yaml') == 6 + 2 + 1 + 1 + 1     # EPP-SHL, SPR, BOM, PKT, FIT, CS + LNK, RJT (mould-ready) + KEY (locating keys) + HNG (plastic hinges)
    for fname, n in (("connectors.yaml", 13), ("payload_bays.yaml", 15), ("payload_interfaces.yaml", 6), ("changereq.yaml", 7), ("canopy.yaml", 17), ("fitcheck.yaml", 5), ("sourcing.yaml", 7), ("material_import.yaml", 5 + 2), ("bay_generator.yaml", BGN_RULES), ("harness.yaml", 13), ("keepout.yaml", 9), ("vacuum_casting.yaml", 11), ("monthly_quantity.yaml", 7), ("winglets.yaml", 10)):
        assert sum(1 for r in rs.rule_index.values() if r.file == fname) == n, fname
    for fname, n in (("mounts.yaml", 18), ("recovery.yaml", 10)):     # MNT: DEF + 6 FST + MOT ARM FLN GER CLR KOT + 5 FLG; RCV: DEF BAY HAT DEP INT + 5 FLG
        assert sum(1 for r in rs.rule_index.values() if r.file == fname) == n, fname
    assert sum(1 for r in rs.rule_index.values() if r.file == 'remaining.yaml') == 5 + 3 + 1 + 1     # RMN-LNK/LHG/FQR/MSH/SNP-001 + RMN-SAS-001 servo arm slot + RMN-PGT-001 pushrod guide tube + RMN-PRD-001 printed pushrods
    assert sum(1 for r in rs.rule_index.values() if r.file == 'cnc.yaml') == 61     # CLS SET ALW + 4 MCH + 11 STK + TOOL + 7 THR + 6 CUT + PLT + 6 FIN + COST + 7 JNT + 2 ADH + 5 TRQ + WI + 6 QC


def test_all_schemas_valid_and_numeric_fields_have_units(schema_dir):
    s = schema_set(schema_dir)
    assert s.check_all_schemas() == []
    assert lint_schema_units(s) == []


# ---------------------------------------------------------------- failure reporting (exact field + error)
def test_yaml_syntax_error_has_line(texts, schema_dir):
    texts["processes.yaml"] += "\n  bad: [unclosed\n"
    rs, errs = errors(texts, schema_dir)
    assert rs is None
    e = one(errs, file="processes.yaml", source="yaml")
    assert e.line and "YAML" in e.message


def test_duplicate_yaml_key_rejected(texts, schema_dir):
    texts["mass_budget.yaml"] = texts["mass_budget.yaml"].replace(
        "total_budget:", "total_budget:\n  max_empty_mass_g: 1\n", 1)
    rs, errs = errors(texts, schema_dir)
    assert rs is None and any(e.source == "yaml" for e in errs)


def test_negative_density_names_field_line_and_rule(texts, schema_dir):
    texts["materials.yaml"] = texts["materials.yaml"].replace("density_kg_m3: 1550", "density_kg_m3: -5")
    rs, errs = errors(texts, schema_dir)
    assert rs is None
    e = one(errs, file="materials.yaml", path="materials[0].density_kg_m3")
    assert e.source == "schema" and e.line and e.rule_id == "MAT-CFRP-UD"
    assert "minimum" in e.message or "-5" in e.message


def test_bad_enum_for_process(texts, schema_dir):
    texts["structure.yaml"] = texts["structure.yaml"].replace("process: composite", "process: weaving", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="structure.yaml", path="rib_rules[0].process")
    assert "weaving" in e.message


def test_missing_required_field(texts, schema_dir):
    texts["processes.yaml"] = texts["processes.yaml"].replace("    kerf_mm: 1.2\n", "", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="processes.yaml", path="processes[1]")
    assert "kerf_mm" in e.message


def test_unknown_field_rejected(texts, schema_dir):
    texts["mass_budget.yaml"] = texts["mass_budget.yaml"].replace("  tolerance_pct: 5\nsection_budgets",
                                                                 "  tolerance_pct: 5\n  surprise: 1\nsection_budgets")
    rs, errs = errors(texts, schema_dir)
    assert rs is None and any("surprise" in e.message for e in errs)


def test_conditional_requirement_spar_tube(texts, schema_dir):
    texts["structure.yaml"] = texts["structure.yaml"].replace("    outer_diameter_mm: 10\n", "", 1)
    rs, errs = errors(texts, schema_dir)
    assert any("outer_diameter_mm" in e.message and "spar_rules[0]" in e.path for e in errs)


def test_model_level_cross_field_rule(texts, schema_dir):
    texts["materials.yaml"] = texts["materials.yaml"].replace("thickness_min_mm: 0.25", "thickness_min_mm: 9.0", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="materials.yaml", source="model")
    assert "thickness_min_mm must be <= thickness_max_mm" in e.message


# ---------------------------------------------------------------- cross-file checks
def test_unknown_material_in_structure(texts, schema_dir):
    texts["structure.yaml"] = texts["structure.yaml"].replace("material: cfrp_ud_prepreg", "material: unobtainium", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, source="crossref", path="rib_rules[0].material")
    assert "unobtainium" in e.message and e.rule_id == "STR-RIB-001"


def test_material_does_not_support_process(texts, schema_dir):
    texts["structure.yaml"] = texts["structure.yaml"].replace(
        "    process: composite\n    material: cfrp_ud_prepreg\n    rib_spacing_mm: 80",
        "    process: print\n    material: cfrp_ud_prepreg\n    rib_spacing_mm: 80", 1)
    rs, errs = errors(texts, schema_dir)
    one(errs, source="crossref", message="does not support process 'print'")


def test_undefined_process_referenced(texts, schema_dir):
    # remove the sheet process definition entirely
    t = texts["processes.yaml"]
    start = t.index("  - rule_id: PRC-SHEET-001")
    texts["processes.yaml"] = t[:start]
    rs, errs = errors(texts, schema_dir)
    assert rs is None
    assert any("'sheet' is not defined in processes.yaml" in e.message or
               "process 'sheet' which is not defined" in e.message for e in errs)


def test_unknown_fastener_in_joint(texts, schema_dir):
    texts["joints.yaml"] = texts["joints.yaml"].replace("fastener: m3_socket_16", "fastener: m9_nonexistent")
    rs, errs = errors(texts, schema_dir)
    one(errs, source="crossref", path="joint_types[1].parameters.fastener")


def test_unknown_fastener_in_component(texts, schema_dir):
    k = "components/servo_micro_9g.yaml"
    texts[k] = texts[k].replace("fastener: m2_socket_8", "fastener: ghost_screw", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file=k, source="crossref")
    assert "ghost_screw" in e.message


def test_duplicate_rule_id_across_files(texts, schema_dir):
    texts["mass_budget.yaml"] = texts["mass_budget.yaml"].replace("MSB-TOT-001", "STR-RIB-001")
    rs, errs = errors(texts, schema_dir)
    e = one(errs, source="crossref", message="not unique")
    assert "STR-RIB-001" in e.message


def test_skin_thickness_below_process_minimum(texts, schema_dir):
    texts["structure.yaml"] = texts["structure.yaml"].replace("skin_thickness_mm: 0.5", "skin_thickness_mm: 0.15", 1)
    rs, errs = errors(texts, schema_dir)
    one(errs, source="crossref", message="below min_wall_thickness_mm")


def test_component_file_name_must_match_id(texts, schema_dir):
    texts["components/servo_renamed.yaml"] = texts.pop("components/servo_micro_9g.yaml")
    rs, errs = errors(texts, schema_dir)
    assert any("must match the file name" in e.message for e in errs)


def test_missing_required_file(texts, schema_dir):
    del texts["joints.yaml"]
    rs, errs = errors(texts, schema_dir)
    one(errs, file="joints.yaml", message="missing")


def test_budget_sum_over_total_is_warning_not_error(texts, schema_dir):
    texts["mass_budget.yaml"] = texts["mass_budget.yaml"].replace("max_empty_mass_g: 3500", "max_empty_mass_g: 1000")
    rs, issues = validate_texts(texts, schema_dir)
    assert rs is not None
    assert any(i.severity == "WARNING" and "exceeds the total budget" in i.message for i in issues)


def test_collects_multiple_errors_at_once(texts, schema_dir):
    texts["materials.yaml"] = texts["materials.yaml"].replace("density_kg_m3: 1550", "density_kg_m3: -5")
    texts["mass_budget.yaml"] = texts["mass_budget.yaml"].replace("cg_max_pct_mac: 35", "cg_max_pct_mac: 10")
    rs, errs = errors(texts, schema_dir)
    assert {e.file for e in errs} >= {"materials.yaml", "mass_budget.yaml"}


# ---------------------------------------------------------------- units
def test_unit_helpers():
    assert to_si("min_wall_thickness_mm", 1.0) == ("min_wall_thickness_m", 0.001)
    assert to_si("mass_g", 250) == ("mass_kg", 0.25)
    assert to_si("allowable_tensile_mpa", 1.5) == ("allowable_tensile_pa", 1.5e6)
    assert to_si("build_volume_mm", [220, 220, 250])[1] == pytest.approx([0.22, 0.22, 0.25])
    assert to_si("density_kg_m3", 1550) == ("density_kg_m3", 1550)
    assert has_valid_unit_name("rib_spacing_mm") and not has_valid_unit_name("rib_spacing")


# ---------------------------------------------------------------- CLI
def test_cli_ok_and_json(capsys):
    assert cli_main(["--config-dir", str(CONFIG), "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["ruleset_id"].startswith("rs-") and out["errors"] == []


def test_cli_require_released_fails_on_placeholders(capsys):
    assert cli_main(["--config-dir", str(CONFIG), "--require-released"]) == 1


def test_cli_fails_on_bad_file(tmp_path, capsys):
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    p = cfg / "rules" / "materials.yaml"
    p.write_text(p.read_text().replace("density_kg_m3: 1550", "density_kg_m3: -5"))
    assert cli_main(["--config-dir", str(cfg)]) == 1
    assert "materials[0].density_kg_m3" in capsys.readouterr().out


def test_cli_missing_dir():
    assert cli_main(["--config-dir", "/nonexistent"]) == 2


# ---------------------------------------------------------------- printers
def test_default_printer_resolves(schema_dir):
    rs = load_ruleset(CONFIG / "rules", schema_dir)
    p = rs.printer()
    assert p.id == "bambu_h2s" and p.build_volume_mm == [340, 320, 340] and "3mf" in p.export_formats
    assert rs.printer("bambu_a1").build_volume_mm == [256, 256, 256] and not rs.printer("bambu_a1").enclosed


def test_abrasive_filament_on_brass_nozzle_is_refused(texts, schema_dir):
    texts["printers.yaml"] = texts["printers.yaml"].replace("supported_materials: [pla, petg]", "supported_materials: [pla, cf_nylon]", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="printers.yaml", source="crossref", message="abrasive")
    assert "cf_nylon" in e.message and e.rule_id == "PRN-H2S-001"


def test_printer_material_must_be_printable_and_defined(texts, schema_dir):
    texts["printers.yaml"] = texts["printers.yaml"].replace("supported_materials: [pla, petg]", "supported_materials: [pla, balsa]", 1)
    _, errs = errors(texts, schema_dir)
    one(errs, file="printers.yaml", message="does not support process 'print'")
    texts["printers.yaml"] = texts["printers.yaml"].replace("[pla, balsa]", "[pla, ghost]", 1)
    _, errs = errors(texts, schema_dir)
    one(errs, file="printers.yaml", message="'ghost' is not defined")


def test_unknown_default_printer_and_bad_layer_heights(texts, schema_dir):
    texts["printers.yaml"] = texts["printers.yaml"].replace("default_printer: bambu_h2s", "default_printer: bambu_nope")
    _, errs = errors(texts, schema_dir)
    one(errs, path="default_printer", message="not defined")
    texts["printers.yaml"] = texts["printers.yaml"].replace("min_layer_height_mm: 0.08", "min_layer_height_mm: 0.5", 1)
    _, errs = errors(texts, schema_dir)
    one(errs, source="model", message="min_layer_height_mm must be <= max_layer_height_mm")


# ---------------------------------------------------------------- ribs / plates made in-house (TEC-MAKE-001, ING-CLS-SPLATE)
def test_in_house_roles_refuse_hardware_and_spar(texts, schema_dir):
    texts["techniques.yaml"] = texts["techniques.yaml"].replace("in_house_roles: [rib_plate]", "in_house_roles: [rib_plate, hardware]", 1)
    rs, errs = errors(texts, schema_dir)
    assert rs is None and any(e.file == "techniques.yaml" and "make_defaults" in e.path and "hardware" in e.message for e in errs), errs


def test_in_house_roles_must_be_unique_and_present(texts, schema_dir):
    t = dict(texts)
    t["techniques.yaml"] = texts["techniques.yaml"].replace("in_house_roles: [rib_plate]", "in_house_roles: []", 1)
    rs, errs = errors(t, schema_dir)
    assert rs is None and any(e.file == "techniques.yaml" and "make_defaults" in e.path for e in errs)


def test_in_house_role_needs_a_made_technique(texts, schema_dir):
    import re
    y = texts["techniques.yaml"]
    y = re.sub(r"applies_to: \[rib_plate, fittings\]", "applies_to: [fittings]", y)
    texts["techniques.yaml"] = y
    rs, errs = errors(texts, schema_dir)
    one(errs, file="techniques.yaml", path="make_defaults.in_house_roles[0]", source="crossref")


def test_small_plate_rule_is_checked(texts, schema_dir):
    t = dict(texts)
    t["ingest_classification.yaml"] = texts["ingest_classification.yaml"].replace("  min_length_mm: 8\n", "  min_length_mm: 80\n", 1)
    rs, errs = errors(t, schema_dir)
    e = one(errs, file="ingest_classification.yaml", source="model")
    assert "small_plate.min_length_mm" in e.message
    t["ingest_classification.yaml"] = texts["ingest_classification.yaml"].replace("  max_cylindrical_area_pct: 20\n", "  max_cylindrical_area_pct: 200\n", 1)
    rs, errs = errors(t, schema_dir)
    assert rs is None and any("max_cylindrical_area_pct" in e.path for e in errs)


def test_older_rule_sets_without_the_in_house_rules_still_load(texts, schema_dir):
    import re
    texts["techniques.yaml"] = re.sub(r"\nmake_defaults:\n(  .*\n)+", "\n", texts["techniques.yaml"])
    texts["ingest_classification.yaml"] = re.sub(r"\nsmall_plate:\n(  .*\n)+", "\n", texts["ingest_classification.yaml"])
    rs, errs = errors(texts, schema_dir)
    assert not errs and rs.techniques.make_defaults is None and rs.ingest_classification.small_plate is None


def test_hatch_screw_without_pilot_hole_is_refused(texts, schema_dir):
    """Hatch screw pilot holes are sized from the fastener rule (pilot_hole_diameter_mm): a hatch fastener without it is refused."""
    texts["joints.yaml"] = texts["joints.yaml"].replace("tool: 1.5 mm hex key, pilot_hole_diameter_mm: 1.6}", "tool: 1.5 mm hex key}", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="joints.yaml", source="crossref")
    assert "pilot_hole_diameter_mm" in e.message and "m2_socket_8" in e.message


def test_pilot_hole_not_smaller_than_thread_is_refused(texts, schema_dir):
    texts["joints.yaml"] = texts["joints.yaml"].replace("pilot_hole_diameter_mm: 1.6", "pilot_hole_diameter_mm: 2.0", 1)
    rs, errs = errors(texts, schema_dir)
    assert any("pilot_hole_diameter_mm" in e.message for e in errs), "\n".join(e.format() for e in errs)


def test_pilot_hole_helper_fails_loudly_without_the_rule_field():
    from types import SimpleNamespace
    from dronecad.generate.model import GenerationError, pilot_hole_mm
    with pytest.raises(GenerationError) as ei:
        pilot_hole_mm(SimpleNamespace(id="x", rule_id="FST-X", pilot_hole_diameter_mm=None), "test hatch")
    assert ei.value.code == "PILOT_HOLE_RULE_MISSING" and ei.value.hint
    assert pilot_hole_mm(SimpleNamespace(id="x", rule_id="FST-X", pilot_hole_diameter_mm=1.6), "test hatch") == 1.6


def test_alignment_pins_without_dowel_stock_are_refused(texts, schema_dir):
    """Dowel pins are rounded up to stocked lengths (JNT-DWL-001): an alignment_pins joint whose diameter has no stock entry is refused."""
    texts["joints.yaml"] = texts["joints.yaml"].replace("diameter_mm: 3, material: stainless_a2, standard_lengths_mm", "diameter_mm: 4, material: stainless_a2, standard_lengths_mm", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="joints.yaml", source="crossref")
    assert "dowel_pin_stock" in e.message


def test_dowel_stock_lengths_must_ascend(texts, schema_dir):
    texts["joints.yaml"] = texts["joints.yaml"].replace("standard_lengths_mm: [4, 5, 6,", "standard_lengths_mm: [5, 4, 6,", 1)
    rs, errs = errors(texts, schema_dir)
    assert any("ascending" in e.message for e in errs), "\n".join(e.format() for e in errs)


def test_control_surface_pin_hinge_without_snap_cap_is_refused(texts, schema_dir):
    """JNT-HNG-001 retains the hinge pin with a blind bore and a printed snap cap: a wing control surface hinge without the cap fields is refused."""
    texts["joints.yaml"] = texts["joints.yaml"].replace("      cap_barb_length_mm: 0.4", "", 1)
    rs, errs = errors(texts, schema_dir)
    e = one(errs, file="joints.yaml", source="crossref")
    assert "snap cap" in e.message and "cap_barb_length_mm" in e.message
