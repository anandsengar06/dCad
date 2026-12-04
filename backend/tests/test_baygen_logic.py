"""Printable bay generator, pure logic: bay_generator.yaml rules (count, invalid cases, missing file), snap strain by hand, fit-check record validation and gate states.

Hand values (PLACEHOLDER rules): latch beam t 1.4, hook y 1.2, L 16 mm -> eps = 1.5 * 1.4 * 1.2 / 16^2 = 0.0098437 = 0.984 %."""
import pytest

from dronecad.baygen import BayError, record, snap
from dronecad.rules import load_ruleset, validate_texts
from dronecad.rules.cr_common import CrRuleError, require_bay_generator

from conftest import CONFIG
from test_rules_bay import bad, good


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


# ------------------------------------------------------------------ rules
def test_bay_generator_rules_load(rs):
    bf = require_bay_generator(rs)
    assert sum(1 for r in rs.rule_index.values() if r.file == "bay_generator.yaml") == 12
    assert "bay_generator.yaml" in rs.placeholder_files
    assert (bf.shell.rule_id, bf.tray.rule_id, bf.latch.rule_id, bf.numbering.bay_code) == ("BGN-SHL-001", "BGN-TRY-001", "BGN-LAT-001", "BAY")
    assert {f.rule_id for f in bf.flags} == {"BGN-FLG-001", "BGN-FLG-002"} and all(f.status_emitted == "WARN" for f in bf.flags)
    # the print process minimum wall (0.8) is below every wall the generator uses
    mw = rs.process("print").min_wall_thickness_mm
    assert mw == 0.8 and min(bf.shell.wall_thickness_mm, bf.tray.wall_thickness_mm, bf.latch.beam_thickness_mm) >= mw


def test_bay_generator_invalid_cases(texts, schema_dir):
    f = "bay_generator.yaml"
    bad(texts, schema_dir, f, "wall_thickness_mm: 2.0", "wall_thickness: 2.0", "wall_thickness")            # missing unit suffix
    bad(texts, schema_dir, f, "wall_thickness_mm: 2.0", "wall_thickness_mm: -2.0", "", path="shell.wall_thickness_mm")
    bad(texts, schema_dir, f, "rule_id: BGN-TRY-001", "rule_id: BGN-SHL-001", "is not unique")
    bad(texts, schema_dir, f, "snap_rule_id: JNT-SNP-001", "snap_rule_id: JNT-NOPE-001", "JNT-NOPE-001")
    good(texts, schema_dir, f, "wall_thickness_mm: 2.0", "wall_thickness_mm: 2.2")


def test_missing_file_is_a_coded_409(texts, schema_dir):
    t = dict(texts)
    del t["bay_generator.yaml"]
    r, issues = validate_texts(t, schema_dir)
    assert r is not None
    with pytest.raises(CrRuleError) as e:
        require_bay_generator(r)
    assert e.value.code == "BAY_GENERATOR_RULES_MISSING" and e.value.status == 409 and e.value.hint


# ------------------------------------------------------------------ snap strain
def test_snap_strain_by_hand(rs):
    assert snap.strain_pct(1.4, 1.2, 16.0) == pytest.approx(0.984375, abs=1e-6)
    lim = snap.allowable_pct(rs, "JNT-SNP-001", "pla")
    assert lim is not None and lim > 0
    f = snap.check(rs, "JNT-SNP-001", "pla", 1.4, 1.2, 16.0, 0.8, "latch", "BGN-LAT-001", 1, "BAY-001-TRY")
    assert f["details"]["strain_pct"] == 0.984 and f["details"]["utilisation_ratio"] == pytest.approx(0.984375 / lim, abs=1e-4)
    assert f["status"] == ("PASS" if 0.984375 / lim <= 0.8 else "FAIL")
    thick = snap.check(rs, "JNT-SNP-001", "pla", 3.0, 1.2, 16.0, 0.8, "latch", "BGN-LAT-001", 1, "BAY-001-TRY")      # 1.5*3*1.2/256 = 2.109 %
    assert thick["details"]["strain_pct"] == 2.109
    unknown = snap.check(rs, "JNT-SNP-001", "nylon_unknown", 1.4, 1.2, 16.0, 0.8, "latch", "BGN-LAT-001", 1, "X")
    assert unknown["status"] == "WARN" and "could not be compared" in unknown["message"]


# ------------------------------------------------------------------ record and gate
def ev(i, kind, item=None, status=None, **kw):
    return {"id": i, "kind": kind, "item": item, "status": status, "actor": kw.pop("actor", "ana"), "at": "2026-01-01T00:00:00+00:00", "detail": {}, **kw}


ITEMS = [{"id": "battery_go", "mandatory": True, "testable": True, "blocked_reason": None, "expected": None, "label": "go", "how": ""},
         {"id": "connector_footprint", "mandatory": True, "testable": False, "blocked_reason": "no footprint", "expected": None, "label": "c", "how": ""},
         {"id": "tray_travel", "mandatory": False, "testable": True, "blocked_reason": None, "expected": {"min": 30.0, "unit": "mm"}, "label": "t", "how": ""}]


def test_gate_states(rs):
    rr, ll = rs.fitcheck.record, rs.fitcheck.link
    assert (rr.pass_status, rr.fail_status, rr.waiver_roles) == ("passed", "failed", ["approver"])
    g = record.state(rr, ll, ITEMS, [])
    assert g["gate"] == "BLOCKED_OPEN" and g["epp_step_allowed"] is False and g["epp_step_built"] is False and g["missing_fields"] == list(rr.required_record_fields)
    printed = ev(1, "print", detail={"printed_by": "ana"})
    g = record.state(rr, ll, ITEMS, [printed, ev(2, "result", "battery_go", "passed")])
    assert g["gate"] == "BLOCKED_OPEN" and g["open_mandatory"] == ["connector_footprint"]          # the optional tray_travel does not block
    g = record.state(rr, ll, ITEMS, [printed, ev(2, "result", "battery_go", "passed"), ev(3, "waiver", "connector_footprint", "waived")])
    assert g["gate"] == "WAIVED" and g["epp_step_allowed"] is True and g["waived"] == ["connector_footprint"]
    g = record.state(rr, ll, ITEMS, [printed, ev(2, "result", "battery_go", "failed"), ev(3, "waiver", "connector_footprint", "waived")])
    assert g["gate"] == "BLOCKED_FAILED" and g["failed"] == ["battery_go"] and g["epp_step_allowed"] is False
    # the LATEST event of an item decides: the failed go gauge is passed after a re-print
    g = record.state(rr, ll, ITEMS, [printed, ev(2, "result", "battery_go", "failed"), ev(4, "result", "battery_go", "passed"), ev(5, "waiver", "connector_footprint", "waived")])
    assert g["gate"] == "WAIVED"
    g = record.state(rr, ll, [ITEMS[0], ITEMS[2]], [printed, ev(2, "result", "battery_go", "passed")])
    assert g["gate"] == "PASSED" and g["record_status"] == "passed" and g["epp_step_allowed"] is True


def test_validation_rules(rs):
    rr = rs.fitcheck.record
    go, trav = ITEMS[0], ITEMS[2]
    ok = record.validate_result({"item": "battery_go", "status": "PASS", "measured_value": 1.5, "unit": "mm"}, go, rr, lambda a: True)
    assert ok["status"] == "passed" and ok["measured_value"] == 1.5
    with pytest.raises(BayError) as e:
        record.validate_result({"item": "battery_go", "status": "FAIL"}, go, rr, lambda a: True)
    assert e.value.code == "FITCHECK_INPUT_INVALID" and "note" in e.value.message
    with pytest.raises(BayError) as e:
        record.validate_result({"item": "connector_footprint", "status": "passed"}, ITEMS[1], rr, lambda a: True)
    assert e.value.code == "FITCHECK_ITEM_NOT_TESTABLE" and e.value.status == 409
    with pytest.raises(BayError) as e:
        record.validate_result({"item": "tray_travel", "status": "passed", "measured_value": 29.9, "unit": "mm"}, trav, rr, lambda a: True)
    assert e.value.code == "FITCHECK_VALUE_OUT_OF_BAND"
    record.validate_result({"item": "tray_travel", "status": "passed", "measured_value": 30.0, "unit": "mm"}, trav, rr, lambda a: True)           # boundary passes
    with pytest.raises(BayError) as e:
        record.validate_result({"item": "battery_go", "status": "passed", "attachment_id": 9}, go, rr, lambda a: False)
    assert e.value.code == "FITCHECK_ATTACHMENT_UNKNOWN"
    with pytest.raises(BayError) as e:
        record.validate_result({"item": "battery_go", "status": "passed", "bogus": 1}, go, rr, lambda a: True)
    assert "bogus" in e.value.message
    # waivers: role and reason length (20)
    with pytest.raises(BayError) as e:
        record.validate_waiver({"item": "battery_go", "reason": "x" * 25}, go, rr, "designer")
    assert e.value.code == "FITCHECK_WAIVER_ROLE" and e.value.status == 403
    with pytest.raises(BayError) as e:
        record.validate_waiver({"item": "battery_go", "reason": "x" * 19}, go, rr, "approver")
    assert e.value.code == "FITCHECK_INPUT_INVALID"
    w = record.validate_waiver({"item": "battery_go", "reason": "x" * 20}, go, rr, "approver")
    assert w["status"] == "waived" and len(w["note"]) == 20
