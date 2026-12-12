"""Rule files of the change-request roadmap (WP-A): connectors.yaml, payload_bays.yaml, payload_interfaces.yaml, changereq.yaml,
canopy.yaml, fitcheck.yaml and the optional component fields (battery, payload, connectors).

Pure rule-loading tests: valid files load, every invalid case is rejected loudly (file, path, rule id), an old snapshot without the
new files still loads, and the coded *_RULES_MISSING / CONNECTOR_FOOTPRINT_MISSING errors are raised by the access helpers."""
import re
import typing

import pytest

from dronecad.rules import RuleValidationError, load_ruleset, validate_texts
from dronecad.rules import connectors_model as CON
from dronecad.rules.cr_common import (CrRuleError, connector_footprint, require_canopy, require_changereq, require_connectors,
                                      require_fitcheck, require_payload_bays, require_payload_interfaces)
from dronecad.rules.lint import lint_schema_units
from dronecad.rules.loader import schema_set
from dronecad.rules.units import has_valid_unit_name

from conftest import CONFIG

NEW_FILES = ("connectors.yaml", "payload_bays.yaml", "payload_interfaces.yaml", "changereq.yaml", "canopy.yaml", "fitcheck.yaml")
NEW_COMPONENTS = ("components/battery_pack_swap_6s4p.yaml", "components/payload_generic.yaml")


def bad(texts, schema_dir, file, old, new, needle, rule_id=None, path=None):
    """Replace `old` by `new` in one rule file; the rule set must be rejected with an ERROR in `file` that contains `needle`."""
    assert old in texts[file], f"{old!r} not in {file}"
    t = dict(texts)
    t[file] = t[file].replace(old, new, 1)
    rs, issues = validate_texts(t, schema_dir)
    errs = [i for i in issues if i.severity == "ERROR"]
    hits = [i for i in errs if i.file == file and needle in i.message and (path is None or path in i.path)]
    assert rs is None and hits, "expected an ERROR containing %r in %s; got:\n%s" % (needle, file, "\n".join(i.format() for i in errs))
    if rule_id:
        assert any(i.rule_id == rule_id for i in hits), [i.format() for i in hits]
    return hits[0]


def good(texts, schema_dir, file, old, new):
    t = dict(texts)
    assert old in t[file], f"{old!r} not in {file}"
    t[file] = t[file].replace(old, new, 1)
    rs, issues = validate_texts(t, schema_dir)
    assert rs is not None, "\n".join(i.format() for i in issues if i.severity == "ERROR")
    return rs, issues


@pytest.fixture(scope="module")
def rs(schema_dir):
    return load_ruleset(CONFIG / "rules", schema_dir)


def count(rs, fname):
    return sum(1 for r in rs.rule_index.values() if r.file == fname)


# ---------------------------------------------------------------- shipped files
def test_shipped_files_load_with_expected_counts(rs):
    assert [count(rs, f) for f in NEW_FILES] == [13, 15, 6, 7, 17, 5]      # changereq: + CHG-REM-001 (revision_match)
    for attr in ("connectors", "payload_bays", "payload_interfaces", "changereq", "canopy", "fitcheck"):
        assert getattr(rs, attr) is not None, attr
    assert set(NEW_FILES) <= set(rs.placeholder_files) and not rs.is_released
    assert rs.trace("CON-XT-001").file == "connectors.yaml" and rs.trace("CNP-LAT-006").file == "canopy.yaml"
    assert rs.trace("PBY-FLG-006").file == "payload_bays.yaml" and rs.trace("FIT-TIM-001").file == "fitcheck.yaml"
    assert rs.trace("CHG-DOC-001").file == "changereq.yaml" and rs.trace("PIF-IFC-002").file == "payload_interfaces.yaml"
    assert rs.trace("CMP-PAY-001").file == "components/payload_generic.yaml"


def test_new_files_are_part_of_the_ruleset_hash(texts, schema_dir, rs):
    for f in NEW_FILES:                                   # editing any new file changes the rule set id (so designs show 'rules changed')
        t = dict(texts)
        t[f] = t[f].replace("file_version: 0.1.0", "file_version: 0.1.1", 1)
        r2, _ = validate_texts(t, schema_dir)
        assert r2 is not None and r2.ruleset_id != rs.ruleset_id, f
    for f in ("changereq.yaml", "canopy.yaml", "fitcheck.yaml"):      # files nothing else references can be dropped: the id changes too
        t = dict(texts)
        del t[f]
        r2, _ = validate_texts(t, schema_dir)
        assert r2 is not None and r2.ruleset_id != rs.ruleset_id, f
    t = dict(texts)
    t["connectors.yaml"] = t["connectors.yaml"].replace("current_rating_a: 8.5 ", "current_rating_a: 8.6 ")
    r3, _ = validate_texts(t, schema_dir)
    assert r3.ruleset_id != rs.ruleset_id


def test_connector_seed_entries_keep_sourced_numbers_and_are_unverified(rs):
    cf = rs.connectors
    assert [c.id for c in cf.connectors] == ["xt60", "xt90s", "as150", "qs8s", "ec5", "powerpole_pp45", "powerpole_sb50", "pogo_block_generic",
                                             "molex_microfit_3", "molex_minifit_jr", "deutsch_dt", "jst_gh", "m12_x_coded"]
    assert all(not c.verified for c in cf.connectors)                       # no datasheet was opened
    xt60 = cf.connector("xt60")
    assert (xt60.current_rating_a, xt60.peak_current_a, xt60.voltage_rating_v, xt60.contact_resistance_mohm) == (30, 60, 500, 0.55)
    assert xt60.rating_conflict and xt60.source_url.startswith("https://mrsdprojects.ri.cmu.edu/") and xt60.source_kind == "mfr_datasheet_copy"
    assert (cf.connector("xt90s").current_rating_a, cf.connector("xt90s").anti_spark) == (40, True)
    assert (cf.connector("powerpole_pp45").current_rating_a, cf.connector("powerpole_pp45").voltage_rating_v) == (45, 600)
    assert cf.connector("molex_microfit_3").current_rating_a == 8.5
    gh = cf.connector("jst_gh")
    assert (gh.current_rating_a, gh.voltage_rating_v, gh.contact_resistance_mohm, gh.use) == (1.0, 50, 30, "payload_data")
    assert cf.connector("deutsch_dt").current_rating_a == 13 and cf.connector("deutsch_dt").ip_rating == "PLACEHOLDER"
    pogo = cf.connector("pogo_block_generic")
    assert pogo.blind_mate and pogo.current_rating_a == "PLACEHOLDER" and pogo.source_kind == "placeholder"
    assert pogo.blind_mate_float_mm == ["PLACEHOLDER", "PLACEHOLDER"]
    assert {c.use for c in cf.connectors} == set(CON.CONNECTOR_USES)
    assert {c.id for c in cf.connectors if c.menu_default and c.use == "battery_power"} == {"xt60", "xt90s", "as150", "qs8s", "pogo_block_generic"}


def test_every_unverified_connector_is_a_warning_with_the_connector_rule(rs):
    ver = {w.rule_id for w in rs.warnings if w.file == "connectors.yaml" and "NOT verified" in w.message}
    assert ver == {c.rule_id for c in rs.connectors.connectors}
    miss = {w.rule_id for w in rs.warnings if w.file == "connectors.yaml" and "CONNECTOR_FOOTPRINT_MISSING" in w.message}
    assert miss == {c.rule_id for c in rs.connectors.connectors}             # no shipped connector has a measured footprint
    assert any(w.file == "payload_bays.yaml" and "trial part" in w.message and w.rule_id == "PBY-CLR-001" for w in rs.warnings)


def test_component_extension_loads_and_old_components_are_unchanged(rs):
    b = rs.component("battery_4s_1500")
    assert (b.battery.cells_series_count, b.battery.capacity_mah, b.battery.nominal_voltage_v, b.battery.max_continuous_a) == (4, 1500, 14.8, "PLACEHOLDER")
    assert b.connectors[0].id == "xt60" and b.connectors[0].mate_clearance_mm == "PLACEHOLDER"
    for cid in ("servo_micro_9g", "strobe_light_led", "antenna_whip", "flight_controller_30x30", "esc_30a"):
        c = rs.component(cid)
        assert c.battery is None and c.payload is None and c.connectors is None
    pk = rs.component("battery_pack_swap_6s4p")
    assert (pk.dimensions.length_mm, pk.dimensions.width_mm, pk.dimensions.height_mm) == (128, 84, 72)
    assert pk.battery.swell_group == "cylindrical" and pk.battery.nominal_voltage_v == "PLACEHOLDER"
    pl = rs.component("payload_generic")
    assert pl.component_type == "payload" and pl.payload.interface_id == "payload_hub_s" and pl.payload.mass_min_g == "PLACEHOLDER"


def test_ui_defaults_are_documented_as_not_rules(rs):
    u = rs.payload_bays.ui_defaults
    assert u.is_rule is False and u.editable is True and u.batteries_swappable is True
    assert list(u.uav_class_mass_range_kg) == [5, 35] and list(u.payload_mass_range_kg) == [0.2, 5]
    assert not any("ui_defaults" in r.path for r in rs.rule_index.values())
    assert rs.payload_bays.retention.default_retention == "latch" and rs.payload_bays.clearance.epp_pocket_clearance_status == "needs_trial_part"
    assert all(f.status_emitted in ("WARN", "INFO") for f in rs.payload_bays.flags) and len(rs.payload_bays.flags) == 6


def test_canopy_offers_all_options_enabled(rs):
    c = rs.canopy
    assert c.enabled_latch_types() == ["magnet_pin", "quarter_turn", "cam", "hook", "screws", "snap"]
    assert c.enabled_opening_styles() == ["hinged", "removable"] and c.enabled_sealing() == ["none", "drip_lip", "gasket_groove"]
    assert c.enabled_hinge_sides() == ["front", "rear", "port", "starboard"]
    assert [f.rule_id for f in c.flags] == ["CNP-FLG-00%d" % i for i in range(1, 6)] and all(f.status_emitted == "WARN" for f in c.flags)
    assert [l.rule_id for l in c.latch_types] == ["CNP-LAT-00%d" % i for i in range(1, 7)]


def test_changereq_and_fitcheck_defaults(rs):
    ch = rs.changereq
    assert ch.release.block_release_with_open_change_request is False
    assert ch.carry_over.require_person_confirmation is True and ch.carry_over.offer_default_per_part is True
    assert ch.tooling.report_eur_values is False and ch.tooling.tool_rework_cost_eur_by_family == []
    assert {d.id for d in ch.documents.documents} == set(typing.get_args(typing.get_type_hints(type(ch.documents.documents[0]))["id"]))
    f = rs.fitcheck
    assert f.time_estimate.rule_id == "FIT-TIM-001" and f.time_estimate.rate_cm3_per_h("bambu_a1", "pla") == 12.0
    assert f.record.statuses == ["open", "passed", "failed"] and f.link.epp_requires_passed_fit_check


# ---------------------------------------------------------------- footprint missing, coded errors
def test_footprint_missing_is_refused_with_code_and_hint(rs):
    with pytest.raises(CrRuleError) as e:
        connector_footprint(rs, "xt60")
    assert e.value.code == "CONNECTOR_FOOTPRINT_MISSING" and e.value.status == 409 and "Measure" in e.value.hint
    with pytest.raises(CrRuleError) as e:
        connector_footprint(rs, "qs8s")                                     # partial: height unknown
    assert e.value.code == "CONNECTOR_FOOTPRINT_MISSING"
    with pytest.raises(CrRuleError) as e:
        connector_footprint(rs, "no_such_connector")
    assert e.value.code == "CONNECTOR_UNKNOWN"


def test_measured_footprint_is_accepted_and_clears_the_warning(texts, schema_dir):
    r, issues = good(texts, schema_dir, "connectors.yaml", "housing_mm: [PLACEHOLDER, PLACEHOLDER, PLACEHOLDER]     # no manufacturer drawing found: measure the part",
                     "housing_mm: [16.0, 8.0, 10.0]")
    fp = connector_footprint(r, "xt60")
    assert fp["housing_mm"] == [16.0, 8.0, 10.0] and fp["rule_id"] == "CON-XT-001" and fp["verified"] is False
    assert not any(i.rule_id == "CON-XT-001" and "FOOTPRINT" in i.message for i in issues)


def test_missing_optional_files_raise_coded_409(texts, schema_dir):
    t = dict(texts)
    for f in NEW_FILES + NEW_COMPONENTS:
        del t[f]
    t["components/battery_4s_1500.yaml"] = re.sub(r"\n  battery:.*", "\n", t["components/battery_4s_1500.yaml"], flags=re.S)   # the pre-change-request component
    r, issues = validate_texts(t, schema_dir)
    assert r is not None, [i.format() for i in issues if i.severity == "ERROR"]
    warned = {i.file for i in issues if i.severity == "WARNING"}
    assert warned >= set(NEW_FILES)
    for fn, code in ((require_connectors, "CONNECTORS_RULES_MISSING"), (require_payload_bays, "PAYLOAD_BAYS_RULES_MISSING"),
                     (require_payload_interfaces, "PAYLOAD_INTERFACES_RULES_MISSING"), (require_changereq, "CHANGEREQ_RULES_MISSING"),
                     (require_canopy, "CANOPY_RULES_MISSING"), (require_fitcheck, "FITCHECK_RULES_MISSING")):
        with pytest.raises(CrRuleError) as e:
            fn(r)
        assert e.value.code == code and e.value.status == 409 and e.value.hint and r.ruleset_id in e.value.message
    with pytest.raises(CrRuleError) as e:
        connector_footprint(r, "xt60")
    assert e.value.code == "CONNECTORS_RULES_MISSING"
    assert r.connector("xt60") is None


def test_component_referencing_missing_catalogue_is_an_error_not_a_silent_default(texts, schema_dir):
    t = dict(texts)
    del t["connectors.yaml"]
    r, issues = validate_texts(t, schema_dir)
    assert r is None
    assert any(i.severity == "ERROR" and "connectors.yaml is missing" in i.message for i in issues)


# ---------------------------------------------------------------- connectors.yaml invalid cases
def test_connector_missing_unit_suffix_is_rejected(texts, schema_dir):
    e = bad(texts, schema_dir, "connectors.yaml", "    current_rating_a: 30 ", "    current_rating: 30 ", "current_rating", path="connectors[0]")
    assert e.source == "schema" and e.rule_id == "CON-XT-001"


def test_connector_duplicate_ids_rejected(texts, schema_dir):
    bad(texts, schema_dir, "connectors.yaml", "id: xt90s", "id: xt60", "connector id 'xt60' is defined 2 times")
    bad(texts, schema_dir, "connectors.yaml", "rule_id: CON-XT-002", "rule_id: CON-XT-001", "rule_id 'CON-XT-001' is not unique")


def test_connector_negative_or_zero_rating_rejected(texts, schema_dir):
    e = bad(texts, schema_dir, "connectors.yaml", "    current_rating_a: 30 ", "    current_rating_a: -5 ", "", path="connectors[0].current_rating_a")
    assert e.line and e.rule_id == "CON-XT-001"
    bad(texts, schema_dir, "connectors.yaml", "    current_rating_a: 30 ", "    current_rating_a: 0 ", "", path="connectors[0].current_rating_a")
    bad(texts, schema_dir, "connectors.yaml", "voltage_rating_v: 500           # one listing", "voltage_rating_v: -1", "", path="connectors[2].voltage_rating_v")
    bad(texts, schema_dir, "connectors.yaml", "current_rating_a: 30 ", "current_rating_a: lots ", "", path="connectors[0].current_rating_a")


def test_connector_field_rules(texts, schema_dir):
    bad(texts, schema_dir, "connectors.yaml", "    use: battery_power", "    use: ethernet", "", path="connectors[0].use")
    bad(texts, schema_dir, "connectors.yaml", "    peak_current_a: 60 ", "    peak_current_a: 20 ", "peak_current_a must be >= current_rating_a")
    bad(texts, schema_dir, "connectors.yaml", "    verified: false\n    notes: \"30 A (spec-sheet", "    verified: true\n    notes: \"30 A (spec-sheet",
        "verified: true needs source_kind mfr_datasheet or measured")
    bad(texts, schema_dir, "connectors.yaml", "    blind_mate: false\n    anti_spark: false\n    menu_default: true\n    rating_conflict: true\n    source_url: https://mrsdprojects",
        "    blind_mate: false\n    blind_mate_float_mm: [0.5, 0.2]\n    anti_spark: false\n    menu_default: true\n    rating_conflict: true\n    source_url: https://mrsdprojects",
        "blind_mate_float_mm only applies")
    bad(texts, schema_dir, "connectors.yaml", "source_url: https://pro.maplin.co.uk/products/red-male-as150-gold-bullet-connector-amass", "source_url: PLACEHOLDER",
        "needs an http(s) source_url")
    bad(texts, schema_dir, "connectors.yaml", "    ip_rating: IP67", "    ip_rating: waterproof", "", path="connectors[12].ip_rating")
    bad(texts, schema_dir, "connectors.yaml", "housing_mm: [70, 29.5, PLACEHOLDER]", "housing_mm: [70, 29.5]", "", path="connectors[3].housing_mm")
    bad(texts, schema_dir, "connectors.yaml", "housing_mm: [70, 29.5, PLACEHOLDER]", "housing_mm: [70, -29.5, 20]", "", path="connectors[3].housing_mm")


def test_unknown_connector_reference_rejected(texts, schema_dir):
    e = bad(texts, schema_dir, "payload_interfaces.yaml", "connector_id: molex_minifit_jr", "connector_id: molex_nowhere",
            "'molex_nowhere' is not defined in connectors.yaml", rule_id="PIF-IFC-001")
    assert "connector_slots[0].connector_id" in e.path
    e = bad(texts, schema_dir, "components/payload_generic.yaml", "- {id: jst_gh,", "- {id: jst_nowhere,", "'jst_nowhere' is not defined in connectors.yaml")
    assert e.rule_id == "CMP-PAY-001"
    bad(texts, schema_dir, "components/battery_4s_1500.yaml", "id: xt60", "id: xt61", "'xt61' is not defined in connectors.yaml")


def test_connector_use_must_match_role(texts, schema_dir):
    bad(texts, schema_dir, "components/payload_generic.yaml", "- {id: molex_minifit_jr, role: power,", "- {id: xt60, role: power,", "battery_power connector")
    bad(texts, schema_dir, "components/battery_4s_1500.yaml", "id: xt60, role: power", "id: molex_minifit_jr, role: power", "payload_power connector")
    bad(texts, schema_dir, "payload_interfaces.yaml", "{slot_id: data, connector_id: jst_gh, role: data,", "{slot_id: data, connector_id: jst_gh, role: power,", "cannot serve the 'power' role")


def test_blind_mate_required_on_a_friction_connector_fails(texts, schema_dir):
    bad(texts, schema_dir, "payload_interfaces.yaml", "role: data, position_mm: [20.0, 0.0], blind_mate_required: false",
        "role: data, position_mm: [20.0, 0.0], blind_mate_required: true", "requires a blind-mate connector", rule_id="PIF-IFC-001")
    good(texts, schema_dir, "payload_interfaces.yaml", "connector_id: deutsch_dt, role: power_data, position_mm: [0.0, 0.0], blind_mate_required: false",
         "connector_id: deutsch_dt, role: power_data, position_mm: [0.0, 0.0], blind_mate_required: false")


# ---------------------------------------------------------------- payload_bays.yaml
def test_payload_bays_invalid_cases(texts, schema_dir):
    f = "payload_bays.yaml"
    bad(texts, schema_dir, f, "min_clearance_side_mm: 2.0", "min_clearance_side: 2.0", "min_clearance_side")                          # missing unit suffix
    bad(texts, schema_dir, f, "min_clearance_side_mm: 2.0", "min_clearance_side_mm: -2.0", "", path="clearance.min_clearance_side_mm")
    bad(texts, schema_dir, f, "rule_id: PBY-TRY-001", "rule_id: PBY-CLR-001", "rule_id 'PBY-CLR-001' is not unique")
    bad(texts, schema_dir, f, "status_emitted: WARN\n    text: \"Structure", "status_emitted: PASS\n    text: \"Structure", "", path="flags[0].status_emitted")
    bad(texts, schema_dir, f, "is_rule: false", "is_rule: true", "", path="ui_defaults.is_rule")
    bad(texts, schema_dir, f, "default_retention: latch", "default_retention: screws_and_glue", "", path="retention.default_retention")
    bad(texts, schema_dir, f, "retention_choices: [strap, strap_pad, latch, screws]", "retention_choices: [strap, strap_pad, screws]", "default_retention must be one of")
    bad(texts, schema_dir, f, "retention: snap\n  snap_rule_id: JNT-SNP-001", "retention: snap", "retention snap needs snap_rule_id")
    bad(texts, schema_dir, f, "snap_rule_id: JNT-SNP-001", "snap_rule_id: JNT-HNG-001", "is not a snap_fit rule of joints.yaml")
    bad(texts, schema_dir, f, "detent_pitch_mm: 5.0", "detent_pitch_mm: 90.0", "detent_pitch_mm must not exceed max_tray_travel_mm")
    bad(texts, schema_dir, f, "epp_pocket_clearance_status: needs_trial_part", "epp_pocket_clearance_status: trial_part_measured", "needs trial_part_ref")
    bad(texts, schema_dir, f, "required_signoff_role: approver\n  - rule_id: PBY-FLG-002", "required_signoff_role: chief_wizard\n  - rule_id: PBY-FLG-002",
        "role 'chief_wizard' is not defined in roles.yaml")
    bad(texts, schema_dir, f, "component_id: antenna_whip", "component_id: servo_micro_9g", "not an antenna")
    bad(texts, schema_dir, f, "uav_class_mass_range_kg: [5, 35]", "uav_class_mass_range_kg: [35, 5]", "must be [min, max]")
    t = dict(texts)
    t[f] = re.sub(r"  - rule_id: PBY-FLG-006.*", "", t[f], flags=re.S)
    r, issues = validate_texts(t, schema_dir)
    assert r is None and any("without a PBY-FLG item: battery_fire_containment" in i.message for i in issues)


def test_epp_clearance_after_trial_part_clears_the_warning(texts, schema_dir):
    r, issues = good(texts, schema_dir, "payload_bays.yaml", "epp_pocket_clearance_status: needs_trial_part",
                     "epp_pocket_clearance_status: trial_part_measured\n  trial_part_ref: fit-check-0001")
    assert not any(i.file == "payload_bays.yaml" and "trial part" in i.message for i in issues)


# ---------------------------------------------------------------- payload_interfaces.yaml
def test_payload_interfaces_invalid_cases(texts, schema_dir):
    f = "payload_interfaces.yaml"
    bad(texts, schema_dir, f, "plate_length_mm: 80.0", "plate_length: 80.0", "plate_length")
    bad(texts, schema_dir, f, "mass_min_g: 200.0", "mass_min_g: 2000.0", "mass_min_g must be <= mass_max_g", rule_id="PIF-IFC-001")
    bad(texts, schema_dir, f, "mass_min_g: 200.0", "mass_min_g: -1", "", path="interfaces[0].mass_min_g")
    bad(texts, schema_dir, f, "id: payload_hub_l", "id: payload_hub_s", "interface id 'payload_hub_s' is defined 2 times")
    bad(texts, schema_dir, f, "fastener: m3_socket_12}\n        - {u_mm: 30.0, v_mm: -20.0", "fastener: m9_nowhere}\n        - {u_mm: 30.0, v_mm: -20.0",
        "fastener 'm9_nowhere' is not in the fastener library")
    bad(texts, schema_dir, f, "{id: dovetail_rail, label: Dovetail rail, enabled: true}", "{id: dovetail_rail, label: Dovetail rail, enabled: maybe}", "", path="definition")
    bad(texts, schema_dir, f, "kind: bolt_plate\n      face: '-z'\n      plate_length_mm: 80.0", "kind: telepathy\n      face: '-z'\n      plate_length_mm: 80.0",
        "mounting pattern kind 'telepathy' is not defined")
    bad(texts, schema_dir, f, "max_ballast_g: 500.0", "max_ballast_g: -5.0", "", path="ballast.max_ballast_g")
    bad(texts, schema_dir, f, "allow_ballast: true", "allow_ballast: false", "max_ballast_g must be 0 when allow_ballast is false")
    bad(texts, schema_dir, f, "protocol_bus_tags_metadata_only: true", "protocol_bus_tags_metadata_only: false", "", path="definition")
    bad(texts, schema_dir, f, "protocol_tag: example_gimbal_protocol", "protocol_tag: Not A Tag", "", path="interfaces[0].protocol_tag")
    bad(texts, schema_dir, f, "cg_offset_range_mm: {min_mm: [-10.0, -5.0, -5.0], max_mm: [10.0, 5.0, 5.0]}",
        "cg_offset_range_mm: {min_mm: [10.0, -5.0, -5.0], max_mm: [-10.0, 5.0, 5.0]}", "every min_mm coordinate must be <=")


def test_every_mounting_pattern_kind_disabled_is_rejected(texts, schema_dir):
    t = dict(texts)
    t["payload_interfaces.yaml"] = re.sub(r"(\{id: \w+, label: [^}]*?), enabled: true\}", r"\1, enabled: false}", t["payload_interfaces.yaml"])
    r, issues = validate_texts(t, schema_dir)
    assert r is None and any("enabled option list is empty" in i.message for i in issues)
    bad(texts, schema_dir, "payload_interfaces.yaml", "{id: bolt_plate, label: Bolted plate with a hole pattern, enabled: true}",
        "{id: bolt_plate, label: Bolted plate with a hole pattern, enabled: false}", "mounting pattern kind 'bolt_plate' is disabled")


# ---------------------------------------------------------------- canopy.yaml
def _disable_all(text, pattern):
    return re.sub(pattern, lambda m: m.group(0).replace("enabled: true", "enabled: false"), text)


def test_canopy_every_option_list_empty_is_rejected(texts, schema_dir):
    f = "canopy.yaml"
    cases = {
        "latch_types": (r"    enabled: true\n    label:", "latch_types"),
        "opening_styles": (r"- \{id: (hinged|removable), label: [^\n]*?enabled: true", "opening_styles"),
        "sealing": (r"- \{id: (none|drip_lip|gasket_groove), label: [^\n]*?enabled: true", "sealing"),
        "hinge sides": (r"- \{id: (front|rear|port|starboard), enabled: true\}", "hinge sides"),
    }
    for name, (pat, needle) in cases.items():
        t = dict(texts)
        t[f] = _disable_all(t[f], pat)
        assert t[f] != texts[f], name
        r, issues = validate_texts(t, schema_dir)
        errs = [i for i in issues if i.severity == "ERROR"]
        assert r is None and any("enabled option list is empty" in i.message and needle in i.message for i in errs), (name, [e.format() for e in errs])


def test_canopy_disabling_some_options_is_allowed(texts, schema_dir):
    r, _ = good(texts, schema_dir, "canopy.yaml", "    latch_type: snap\n    enabled: true", "    latch_type: snap\n    enabled: false")
    assert "snap" not in r.canopy.enabled_latch_types() and len(r.canopy.latch_types) == 6
    r, _ = good(texts, schema_dir, "canopy.yaml", "{id: gasket_groove, label: Gasket groove, enabled: true,", "{id: gasket_groove, label: Gasket groove, enabled: false,")
    assert r.canopy.enabled_sealing() == ["none", "drip_lip"]


def test_canopy_invalid_cases(texts, schema_dir):
    f = "canopy.yaml"
    bad(texts, schema_dir, f, "finger_tool_clearance_mm: 15.0", "finger_tool_clearance: 15.0", "finger_tool_clearance")                    # missing unit suffix
    bad(texts, schema_dir, f, "finger_tool_clearance_mm: 15.0", "finger_tool_clearance_mm: -1", "", path="opening.finger_tool_clearance_mm")
    bad(texts, schema_dir, f, "rule_id: CNP-LAT-006", "rule_id: CNP-LAT-005", "rule_id 'CNP-LAT-005' is not unique")
    bad(texts, schema_dir, f, "    magnet_diameter_mm: 6.0\n", "", "magnet_diameter_mm", path="latch_types[0]")                          # latch field missing for its type
    bad(texts, schema_dir, f, "    snap_rule_id: JNT-SNP-001\n", "", "snap_rule_id", path="latch_types[5]")
    bad(texts, schema_dir, f, "    fastener: m3_socket_12", "    fastener: m3_nowhere", "fastener 'm3_nowhere' is not in the fastener library")
    bad(texts, schema_dir, f, "    snap_rule_id: JNT-SNP-001", "    snap_rule_id: JNT-HNG-001", "is a pin_hinge rule; a snap_fit rule is needed")
    bad(texts, schema_dir, f, "joint_rule_id: JNT-HNG-001", "joint_rule_id: JNT-SNP-001", "is a snap_fit rule; a pin_hinge rule is needed")
    bad(texts, schema_dir, f, "merge_with_rule_id: JNT-ACC-001", "merge_with_rule_id: JNT-NOPE-001", "is not defined in joints.yaml")
    bad(texts, schema_dir, f, "bay_rule_ids: [PBY-TRY-001, PBY-CON-001]", "bay_rule_ids: [PBY-TRY-001, PBY-XXX-001]", "'PBY-XXX-001' is not defined in payload_bays.yaml")
    bad(texts, schema_dir, f, "    status_emitted: WARN\n    text: \"Opening position", "    status_emitted: PASS\n    text: \"Opening position", "", path="flags[0].status_emitted")
    bad(texts, schema_dir, f, "latch_type: magnet_pin", "latch_type: glue", "", path="latch_types[0].latch_type")
    bad(texts, schema_dir, f, "flag_only: true", "flag_only: false", "", path="seal.flag_only")
    bad(texts, schema_dir, f, "    - {id: removable,", "    - {id: sliding,", "unknown option(s) ['sliding']", path="options")
    bad(texts, schema_dir, f, "max_open_angle_deg: 100.0", "max_open_angle_deg: 400.0", "", path="hinge.max_open_angle_deg")
    bad(texts, schema_dir, f, "required_signoff_role: approver\n  - rule_id: CNP-FLG-002", "required_signoff_role: wizard\n  - rule_id: CNP-FLG-002", "role 'wizard' is not defined")
    t = dict(texts)
    t[f] = re.sub(r"  - rule_id: CNP-FLG-005.*", "", t[f], flags=re.S)
    r, issues = validate_texts(t, schema_dir)
    assert r is None and any("topics ['aerodynamics'] are missing" in i.message for i in issues)
    t[f] = re.sub(r"  - rule_id: CNP-LAT-006.*?\n\nhinge:", "\nhinge:", texts[f], flags=re.S)
    r, issues = validate_texts(t, schema_dir)
    assert r is None and any("latch_types: ['snap'] are missing" in i.message for i in issues)


# ---------------------------------------------------------------- changereq.yaml
def test_changereq_invalid_cases(texts, schema_dir):
    f = "changereq.yaml"
    bad(texts, schema_dir, f, "part_position_tol_mm: 0.5", "part_position_tol: 0.5", "part_position_tol")
    bad(texts, schema_dir, f, "part_position_tol_mm: 0.5", "part_position_tol_mm: -0.5", "", path="tolerances.part_position_tol_mm")
    bad(texts, schema_dir, f, "rule_id: CHG-TOL-001", "rule_id: CHG-REC-001", "rule_id 'CHG-REC-001' is not unique")
    bad(texts, schema_dir, f, "- {id: bom,", "- {id: invoice,", "", path="documents.documents[1].id")
    bad(texts, schema_dir, f, "- {id: bom, label: Bill of materials, depends_on: [geometry, materials, components]}",
        "- {id: bom, label: Bill of materials, depends_on: [geometry, vibes]}", "", path="documents.documents[1].depends_on")
    bad(texts, schema_dir, f, "- {id: bom, label: Bill of materials, depends_on: [geometry, materials, components]}",
        "- {id: bom, label: Bill of materials, depends_on: []}", "", path="documents.documents[1].depends_on")
    bad(texts, schema_dir, f, "- {id: findings,", "- {id: bom,", "document ids must be unique")
    bad(texts, schema_dir, f, "require_person_confirmation: true", "require_person_confirmation: false", "", path="carry_over.require_person_confirmation")
    bad(texts, schema_dir, f, "carry_over_stores: [moulding, production, cnc]", "carry_over_stores: []", "", path="carry_over.carry_over_stores")
    bad(texts, schema_dir, f, "report_eur_values: false", "report_eur_values: true", "report_eur_values: true needs tool_rework_cost_eur_by_family")
    bad(texts, schema_dir, f, "tool_rework_cost_eur_by_family: []", "tool_rework_cost_eur_by_family: [{family: injection, rework_cost_eur: -1}]", "",
        path="tooling.tool_rework_cost_eur_by_family[0].rework_cost_eur")
    bad(texts, schema_dir, f, "waivable_by_roles: [approver]", "waivable_by_roles: [emperor]", "role 'emperor' is not defined in roles.yaml")
    bad(texts, schema_dir, f, "block_release_with_open_change_request: false\n  waivable: true\n  waivable_by_roles: [approver]",
        "block_release_with_open_change_request: true\n  waivable: true\n  waivable_by_roles: []", "needs waivable_by_roles")
    bad(texts, schema_dir, f, "initial_status: open", "initial_status: nowhere", "initial_status must be one of statuses")
    bad(texts, schema_dir, f, "terminal_statuses: [rejected, closed]", "terminal_statuses: [open]", "initial_status must not be a terminal status")
    bad(texts, schema_dir, f, "required_fields: [title, reason, requested_by, requested_option_patch, base_version, new_version]",
        "required_fields: [title, requested_by, requested_option_patch, base_version, new_version]", "required_fields must contain 'reason'")


def test_changereq_eur_values_only_when_given_and_enabled(texts, schema_dir):
    r, _ = good(texts, schema_dir, "changereq.yaml", "report_eur_values: false\n  tool_rework_cost_eur_by_family: []",
                "report_eur_values: true\n  tool_rework_cost_eur_by_family: [{family: injection, rework_cost_eur: 100.0}]")
    assert r.changereq.tooling.tool_rework_cost_eur_by_family[0].family == "injection"
    r, issues = good(texts, schema_dir, "changereq.yaml", "  block_release_with_open_change_request: false\n", "  block_release_with_open_change_request: true\n")
    assert any(i.severity == "WARNING" and "blocks release" in i.message for i in issues)


# ---------------------------------------------------------------- fitcheck.yaml
def test_fitcheck_invalid_cases(texts, schema_dir):
    f = "fitcheck.yaml"
    bad(texts, schema_dir, f, "nogo_margin_mm: 1.0", "nogo_margin: 1.0", "nogo_margin")
    bad(texts, schema_dir, f, "nogo_margin_mm: 1.0", "nogo_margin_mm: -1.0", "", path="gauges.nogo_margin_mm")
    bad(texts, schema_dir, f, "infill_pct: 10.0", "infill_pct: 150.0", "", path="print_profile.infill_pct")
    bad(texts, schema_dir, f, "rule_id: FIT-LNK-001", "rule_id: FIT-REC-001", "rule_id 'FIT-REC-001' is not unique")
    bad(texts, schema_dir, f, "mandatory_items: [battery_go,", "mandatory_items: [battery_gone,", "", path="record.mandatory_items")
    bad(texts, schema_dir, f, "optional_items: [payload_go,", "optional_items: [battery_go, payload_go,", "are both mandatory and optional")
    bad(texts, schema_dir, f, "waiver_roles: [approver]", "waiver_roles: [nobody]", "role 'nobody' is not defined in roles.yaml")
    bad(texts, schema_dir, f, "pass_status: passed", "pass_status: open", "must be three different statuses")
    bad(texts, schema_dir, f, "overrides: []", "overrides: [{printer: laser_pointer, material: pla, deposition_cm3_per_h: 5.0}]", "printer 'laser_pointer' is not defined in printers.yaml")
    bad(texts, schema_dir, f, "overrides: []", "overrides: [{printer: bambu_a1, material: unobtainium, deposition_cm3_per_h: 5.0}]", "material 'unobtainium' is not defined in materials.yaml")
    bad(texts, schema_dir, f, "default_deposition_cm3_per_h: 12.0", "default_deposition_cm3_per_h: 0", "", path="time_estimate.default_deposition_cm3_per_h")
    bad(texts, schema_dir, f, "default_gauges: [battery, payload, connector_footprint, keep_out]", "default_gauges: [battery, battery]", "", path="gauges.default_gauges")


def test_fitcheck_time_rule_is_optional_and_overrides_work(texts, schema_dir):
    t = dict(texts)
    t["fitcheck.yaml"] = re.sub(r"time_estimate:.*?\nrecord:", "record:", t["fitcheck.yaml"], flags=re.S)
    r, issues = validate_texts(t, schema_dir)
    assert r is not None and r.fitcheck.time_estimate is None
    assert any(i.severity == "WARNING" and "no estimate rule" in i.message for i in issues)
    r, _ = good(texts, schema_dir, "fitcheck.yaml", "overrides: []", "overrides: [{printer: bambu_a1, material: pla, deposition_cm3_per_h: 20.0}]")
    assert r.fitcheck.time_estimate.rate_cm3_per_h("bambu_a1", "pla") == 20.0 and r.fitcheck.time_estimate.rate_cm3_per_h("bambu_h2s", "pla") == 12.0


# ---------------------------------------------------------------- component extension
def test_component_extension_invalid_cases(texts, schema_dir):
    pay, bat = "components/payload_generic.yaml", "components/battery_4s_1500.yaml"
    bad(texts, schema_dir, bat, "capacity_mah: 1500", "capacity: 1500", "capacity")                                  # missing unit suffix
    bad(texts, schema_dir, bat, "capacity_mah: 1500", "capacity_mah: -1500", "", path="component.battery.capacity_mah")
    bad(texts, schema_dir, bat, "swell_group: pouch", "swell_group: cylindrical", "swell_group must equal cell_format")
    bad(texts, schema_dir, bat, "cells_series_count: 4", "cells_series_count: 0", "", path="component.battery.cells_series_count")
    bad(texts, schema_dir, bat, "component_type: battery", "component_type: servo", "the battery block is only allowed on a component with component_type battery")
    bad(texts, schema_dir, pay, "component_type: payload", "component_type: other", "the payload block is only allowed")
    bad(texts, schema_dir, pay, "payload_class: other", "payload_class: teleporter", "", path="component.payload.payload_class")
    bad(texts, schema_dir, pay, "interface_id: payload_hub_s", "interface_id: payload_hub_x", "interface 'payload_hub_x' is not defined in payload_interfaces.yaml")
    bad(texts, schema_dir, pay, "    mass_min_g: PLACEHOLDER\n    mass_max_g: PLACEHOLDER", "    mass_min_g: 3000\n    mass_max_g: 2000", "mass_min_g must be <= mass_max_g")
    bad(texts, schema_dir, pay, "    mass_min_g: PLACEHOLDER\n    mass_max_g: PLACEHOLDER", "    mass_min_g: 1200\n    mass_max_g: 2000", "mass_min_g <= mass_g <= payload.mass_max_g")
    bad(texts, schema_dir, pay, "mate_clearance_mm: PLACEHOLDER}\n    - {id: jst_gh", "mate_clearance_mm: -2}\n    - {id: jst_gh", "", path="component.connectors[0].mate_clearance_mm")
    bad(texts, schema_dir, pay, "- {id: jst_gh, role: data,", "- {id: molex_minifit_jr, role: power,", "connectors must be unique per id and role")
    bad(texts, schema_dir, pay, "  payload:\n    payload_class: other", "  payload:\n    surprise: 1\n    payload_class: other", "surprise")
    r, _ = good(texts, schema_dir, pay, "    mass_min_g: PLACEHOLDER\n    mass_max_g: PLACEHOLDER", "    mass_min_g: 200\n    mass_max_g: 1500")
    assert r.component("payload_generic").payload.mass_max_g == 1500


def test_old_component_files_without_extension_still_validate(texts, schema_dir):
    """The five untouched component files carry none of the new keys and load; so does a battery with only the old keys."""
    t = dict(texts)
    t["components/battery_4s_1500.yaml"] = re.sub(r"\n  # Change-request extension.*", "\n", t["components/battery_4s_1500.yaml"], flags=re.S)
    assert "battery:" not in t["components/battery_4s_1500.yaml"]
    r, _ = validate_texts(t, schema_dir)
    assert r is not None and r.component("battery_4s_1500").battery is None


# ---------------------------------------------------------------- units
def _numeric_field_names(model):
    names = []
    for name, f in model.model_fields.items():
        ann = repr(f.annotation)
        if re.search(r"\b(float|int)\b", ann) and "bool" not in ann.split("[")[0] and "Literal[True" not in ann:
            names.append(name)
    return names


def test_every_numeric_field_of_the_new_models_has_a_unit_suffix():
    from dronecad.rules import (canopy_model, changereq_model, connectors_model, fitcheck_model, models, payload_bays_model,
                                payload_interfaces_model, vacuum_casting_model, monthly_quantity_model, winglets_model)
    skip = {"version", "schema_version"}
    bad_names = []
    for mod in (canopy_model, changereq_model, connectors_model, fitcheck_model, payload_bays_model, payload_interfaces_model,
                vacuum_casting_model, monthly_quantity_model, winglets_model):
        for n, cls in vars(mod).items():
            if isinstance(cls, type) and cls.__module__ == mod.__name__ and hasattr(cls, "model_fields"):
                bad_names += [f"{mod.__name__}.{n}.{f}" for f in _numeric_field_names(cls) if f not in skip and not has_valid_unit_name(f)]
    for cls in (models.BatteryInfo, models.PayloadInfo, models.ComponentConnectorRef, models.CgOffsetRange):
        bad_names += [f"{cls.__name__}.{f}" for f in _numeric_field_names(cls) if f not in skip and not has_valid_unit_name(f)]
    assert bad_names == []


def test_unit_lint_flags_a_numeric_property_without_suffix(schema_dir):
    class Fake:
        schemas = {"common": {"$defs": {}}, "x": {"properties": {"current_rating": {"type": "number"}, "current_rating_a": {"type": "number"},
                                                                   "rows": {"type": "array", "items": {"type": "number"}}}}}
    assert lint_schema_units(Fake()) == ["x.schema.yaml: 'current_rating'", "x.schema.yaml: 'rows'"]
    assert lint_schema_units(schema_set(schema_dir)) == []
    for u in ("current_rating_a", "voltage_rating_v", "contact_resistance_mohm", "capacity_mah", "wire_mass_g_per_m", "deposition_cm3_per_h"):
        assert has_valid_unit_name(u), u
    assert not has_valid_unit_name("current_rating") and not has_valid_unit_name("data")


def test_validation_error_lists_every_problem_loudly(texts):
    t = dict(texts)
    t["connectors.yaml"] = t["connectors.yaml"].replace("current_rating_a: 30 ", "current_rating_a: -5 ", 1)
    t["canopy.yaml"] = t["canopy.yaml"].replace("finger_tool_clearance_mm: 15.0", "finger_tool_clearance_mm: -3", 1)
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        for k, v in t.items():
            p = pathlib.Path(d) / k
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(v, encoding="utf-8")
        with pytest.raises(RuleValidationError) as e:
            load_ruleset(pathlib.Path(d), CONFIG / "schemas")
    msg = str(e.value)
    assert "connectors.yaml" in msg and "CON-XT-001" in msg and "canopy.yaml" in msg and "CNP-OPN-001" in msg
