"""Inspection and quality plan (quality.yaml, dronecad.quality): hand-verifiable stack, gauge and sampling cases, classification,
determinism, missing-rule WARN, rule-file validation and schema drift, an API round trip on a fabricated design (no CAD build),
and one heavy test on a generated sample wing design (print + quick release + control surface + snap hatch)."""
import csv
import hashlib
import io
import json
import math
import re
import shutil
import zipfile
from types import SimpleNamespace as NS

import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.quality import CHECKPOINT_ID_PATTERN, QualityError, checkpoint_id
from dronecad.quality.characteristics import QPart, pick_gauge
from dronecad.quality.plan import QualityInput, quality_plan
from dronecad.quality.report import CHAR_HEADER, CONTROL_HEADER, characteristics_csv, control_csv, fai_html, plan_markdown
from dronecad.quality.sampling import SamplingError, lot_size, sample_plan
from dronecad.quality.stacks import evaluate
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG, ROOT


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def q(rs):
    return rs.quality


def C(t, s=1.0, nominal=0.0, label=None, one_sided=False):
    return {"label": label or f"c{t}", "characteristic": None, "kind": "x", "part_no": None, "nominal": nominal, "tol": t, "sensitivity": s,
            "rule_ids": [], "one_sided": one_sided}


# ------------------------------------------------------------------ stacks: worst case and RSS by hand
def test_worst_case_is_sum_and_rss_is_root_sum_square():
    # gap = 10.5 - 10.0 = 0.5; T = 0.1, 0.2, 0.2 -> WC = 0.5, RSS = sqrt(0.01 + 0.04 + 0.04) = 0.3
    ev = evaluate("x", [C(0.1, 1.0, 10.5, "hole"), C(0.2, -1.0, 10.0, "pin"), C(0.2, 1.0, 0.0, "pos")], 0.0, 0.9)
    assert ev["nominal"] == pytest.approx(0.5) and ev["worst_case"] == pytest.approx(0.5) and ev["rss"] == pytest.approx(0.3)
    assert (ev["wc_min"], ev["wc_max"]) == (pytest.approx(0.0), pytest.approx(1.0))
    assert (ev["rss_min"], ev["rss_max"]) == (pytest.approx(0.2), pytest.approx(0.8))
    # WC exceeds the upper limit 0.9 by 0.1, RSS fits -> WARN; margins as hand-calculated
    assert ev["status"] == "WARN" and ev["wc_margin_high"] == pytest.approx(-0.1) and ev["rss_margin_high"] == pytest.approx(0.1)
    # shares of the RSS variance: 0.01/0.09 = 11.1 %, 0.04/0.09 = 44.4 % each; dominant = the two 0.2 mm tolerances
    assert [c["share_rss_pct"] for c in ev["contributors"]] == [11.1, 44.4, 44.4] and ev["dominant"] == ["pin", "pos"]


def test_stack_status_pass_fail_and_nominal_outside():
    assert evaluate("x", [C(0.05, 1.0, 1.0)], 0.0, 2.0)["status"] == "PASS"
    assert evaluate("x", [C(0.5, 1.0, 0.2), C(0.5, 1.0, 0.0)], 0.0, None)["status"] == "FAIL"     # RSS 0.707 > 0.2
    assert evaluate("x", [C(0.0, 1.0, -0.1)], 0.0, None)["status"] == "FAIL"                     # nominal interference


def test_one_sided_misalignment_only_reduces_the_clearance():
    # nominal 0.4, size T 0.05 (two-sided) + misalignment 0.1 (one-sided): low WC 0.4 - 0.15 = 0.25, high WC 0.4 + 0.05 = 0.45
    ev = evaluate("x", [C(0.05, 1.0, 0.4), C(0.1, -1.0, 0.0, one_sided=True)], 0.0, 0.5)
    assert ev["wc_min"] == pytest.approx(0.25) and ev["wc_max"] == pytest.approx(0.45) and ev["status"] == "PASS"
    assert ev["rss_max"] == pytest.approx(0.45) and ev["rss_min"] == pytest.approx(0.4 - math.sqrt(0.05 ** 2 + 0.1 ** 2), abs=1e-4)


# ------------------------------------------------------------------ gauge accuracy rule (10:1 / 4:1)
def test_gauge_accuracy_ten_to_one_and_four_to_one(q):
    # band 0.2 mm -> 10:1 needs <= 0.02 mm: the caliper (0.02) qualifies exactly
    g = pick_gauge(q, "length", 0.2, 50, ["caliper", "optical_scan"])
    assert (g["gauge"], g["rule"], g["ratio"], g["required_accuracy"]) == ("caliper", "10:1", 10.0, 0.02) and g["rule_id"] == "QLT-GAU-CAL"
    # band 0.1 mm -> 10:1 needs 0.01 (none of these), 4:1 needs 0.025: the caliper at ratio 5 (4:1 rule)
    g = pick_gauge(q, "length", 0.1, 50, ["caliper", "optical_scan"])
    assert (g["gauge"], g["rule"], g["ratio"]) == ("caliper", "4:1", 5.0)
    # band 0.05 mm -> 4:1 needs 0.0125: neither qualifies -> no gauge, with the reason
    g = pick_gauge(q, "length", 0.05, 50, ["caliper", "optical_scan"])
    assert g["gauge"] is None and "0.0125" in g["note"]
    # range: a 400 mm length is beyond the caliper's 300 mm, so the scanner is chosen
    assert pick_gauge(q, "length", 1.0, 400, ["caliper", "optical_scan"])["gauge"] == "optical_scan"
    # mass: band 10 g -> 10:1 needs <= 1 g; part scale 0.1 g
    assert pick_gauge(q, "mass", 10.0, 500, ["weight_scale_part"])["ratio"] == 100.0


# ------------------------------------------------------------------ sampling table lookup
def test_sample_size_lookup_hand_cases(q):
    s = q.sampling
    # lot 3000 (1201-3200), level II -> K, n = 125; AQL 1.0 -> Ac 3 / Re 4
    p = sample_plan(s, 3000, "II", 1.0)
    assert (p["code_letter"], p["sample_size"], p["accept"], p["reject"], p["hundred_percent"]) == ("K", 125, 3, 4, False)
    assert p["rule_ids"] == ["QLT-SMP-001", "QLT-SMP-002"]
    # K at AQL 0.15 is an 'up' arrow -> the J plan: n = 80, Ac 0 / Re 1
    p = sample_plan(s, 3000, "II", 0.15)
    assert (p["code_letter"], p["plan_letter"], p["sample_size"], p["accept"], p["reject"]) == ("K", "J", 80, 0, 1)
    # lot 40,000 level II -> N (500); AQL 2.5 -> 21/22 ; lot 600 level I -> G (32), AQL 2.5 -> 2/3
    assert (sample_plan(s, 40000, "II", 2.5)["sample_size"], sample_plan(s, 40000, "II", 2.5)["accept"]) == (500, 21)
    p = sample_plan(s, 600, "I", 2.5)
    assert (p["code_letter"], p["sample_size"], p["accept"], p["reject"]) == ("G", 32, 2, 3)
    # lot 10, level II, AQL 0.65: B is 'down' -> ... -> F (n = 20) >= lot -> inspect all 10
    p = sample_plan(s, 10, "II", 0.65)
    assert p["hundred_percent"] and p["sample_size"] == 10 and p["table_sample_size"] == 20
    # AQL between columns uses the next lower (more stringent) column
    p = sample_plan(s, 3000, "II", 1.2)
    assert p["aql_column_pct"] == 1.0 and any("more stringent" in n for n in p["notes"])
    with pytest.raises(SamplingError) as e:
        sample_plan(s, 3000, "II", 0.01)
    assert e.value.code == "AQL_NOT_IN_TABLE" and e.value.hint
    # lot = ceil(qty x aircraft per month / lots per month): 2 x 3000 / 42 = 142.9 -> 143
    assert lot_size(2, 3000, 42) == 143 and lot_size(1, 1, 42) == 1


def test_every_cell_of_the_table_resolves_and_checkpoint_ids(q):
    from dronecad.quality.sampling import resolve_cell
    sn = q.sampling.single_normal
    for r in range(len(sn.plans)):
        for c in range(len(sn.aql_columns_pct)):
            row, a, re_, _ = resolve_cell(sn, r, c)
            assert re_ == a + 1
    assert checkpoint_id("ASM", 3) == "QC-ASM-03" and checkpoint_id("FIN", 120) == "QC-FIN-120"
    assert CHECKPOINT_ID_PATTERN.match("QC-INJ-07") and not CHECKPOINT_ID_PATTERN.match("QC-inj-7")
    with pytest.raises(QualityError):
        checkpoint_id("ASSY", 1)


# ------------------------------------------------------------------ plan on hand-built parts (no CAD)
def seg(no, y0, y1, feats, proc="injection_moulding", mass=200.0):
    return QPart(no, f"Segment {no}", "print_segment", 2, "petg", False, [0, y0, -10, 200, y1, 20], feats, mass, proc)


def wing_parts():
    s1 = seg("WNG-001-S01", 0, 300, [
        {"kind": "shell", "rule_id": "STR-SKN-003", "rule_version": 1, "params": {"skin_thickness_mm": 1.2}, "location_mm": None},
        {"kind": "spar_hole", "rule_id": "STR-SPR-001", "rule_version": 1, "params": {"tube_od_mm": 10.0, "hole_diameter_mm": 10.4}, "location_mm": [60, 150, 5]},
        {"kind": "pin_hole", "rule_id": "JNT-SS-002", "rule_version": 1, "params": {"diameter_mm": 3.4, "depth_mm": 4.2}, "location_mm": [30, 300, 5]},
        {"kind": "tongue", "rule_id": "JNT-SS-001", "rule_version": 1, "params": {"width_mm": 4.0, "depth_mm": 6.0}, "location_mm": [120, 300, 5]}])
    s2 = seg("WNG-001-S02", 300, 600, [
        {"kind": "groove", "rule_id": "JNT-SS-001", "rule_version": 1, "params": {"width_mm": 4.3, "depth_mm": 6.15}, "location_mm": [120, 300, 5]},
        {"kind": "control_surface_cut", "rule_id": "JNT-HNG-001", "rule_version": 1, "params": {"name": "Aileron", "gap_mm": 1.0}, "location_mm": [170, 450, 5]},
        {"kind": "hinge_lug", "rule_id": "JNT-HNG-001", "rule_version": 1, "params": {"width_mm": 8.0, "pin_diameter_mm": 2.0}, "location_mm": [165, 420, 5]}])
    cs = QPart("WNG-001-CS01", "Aileron", "print_segment", 2, "petg", False, [160, 360, -5, 200, 550, 10], [
        {"kind": "hinge_nose", "rule_id": "JNT-HNG-001", "rule_version": 1, "params": {"radius_mm": 7.5, "gap_mm": 1.0}, "location_mm": [170, 455, 5]}],
        40.0, "injection_moulding")
    tube = QPart("WNG-001-SPAR", "Spar tube", "spar_tube", 2, "cf_tube_pultruded", True, [55, 0, 0, 65, 600, 10], [
        {"kind": "spar_tube", "rule_id": "STR-SPR-001", "rule_version": 1, "params": {"length_mm": 600.0, "od_mm": 10.0, "wall_mm": 1.0}, "location_mm": None}],
        30.0, "purchased_tube")
    pin = QPart("WNG-001-PIN01", "Dowel pin", "dowel_pin", 2, "stainless_a2", True, [28.5, 296, 3.5, 31.5, 304, 6.5], [
        {"kind": "dowel_pin", "rule_id": "JNT-SS-002", "rule_version": 1, "params": {"diameter_mm": 3.0, "length_mm": 8.4}, "location_mm": None}], 0.5)
    hpin = QPart("WNG-001-CS01-PIN", "Hinge pin", "dowel_pin", 2, "stainless_a2", True, [160, 360, 0, 170, 550, 10], [
        {"kind": "hinge_pin", "rule_id": "JNT-HNG-001", "rule_version": 1, "params": {"diameter_mm": 2.0}, "location_mm": None}], 4.0)
    return [s2, cs, tube, s1, pin, hpin]          # deliberately unsorted: the plan sorts by part number


BAL = {"total_mass_g": 1000.0, "cg_mm": [60.0, 0.0, 0.0], "no_mac_reason": None,
       "envelope": {"rule_id": "BAL-CG-001", "forward_x_mm": 40.0, "aft_x_mm": 80.0, "forward_limit_pct_mac": 20, "aft_limit_pct_mac": 40,
                    "max_lateral_offset_mm": 5.0, "mass_rule_id": "BAL-MASS-001", "max_total_mass_g": 1020.0}}


@pytest.fixture(scope="module")
def plan(rs):
    return quality_plan(QualityInput(wing_parts(), 3000, {"kind": "design", "id": 1, "title": "t"}, {"kind": "wing"}, BAL), rs)


def char(plan, part, kind, n=0):
    return [c for c in plan["characteristics"] if c["part_no"] == part and c["kind"] == kind][n]


def test_classification_tolerance_and_traceability(plan, rs):
    ph = char(plan, "WNG-001-S01", "pin_hole_diameter")
    # critical by QLT-CHR-PINH; functional +/-0.05 is tighter than injection moulding +/-0.1 -> secondary operation flagged
    assert ph["classification"] == "critical" and ph["classification_rule_id"] == "QLT-CHR-PINH"
    assert (ph["lower"], ph["upper"], ph["capability"]) == (3.35, 3.45, "needs_secondary_operation")
    assert {"QLT-CHR-PINH", "JNT-SS-002", "DFM-PRC-IM", "QLT-GAU-001"} <= set(ph["rule_ids"])
    env = char(plan, "WNG-001-S01", "envelope", 1)                     # Y extent 300 mm: 0.1 + 0.05 x 300 / 100 = 0.25
    assert env["classification"] == "minor" and env["tol_plus"] == pytest.approx(0.25)
    st = char(plan, "WNG-001-SPAR", "straightness")                    # 0.15 x 600 / 100 = 0.9
    assert st["tol_plus"] == pytest.approx(0.9) and st["classification"] == "major"
    assert char(plan, "WNG-001-SPAR", "tube_outer_diameter")["stage"] == "incoming"
    pm = char(plan, "WNG-001-S01", "part_mass")                        # +/- 5 % of 200 g
    assert (pm["lower"], pm["upper"], pm["unit"]) == (190.0, 210.0, "g")
    for c in plan["characteristics"]:
        assert c["rule_ids"] and re.match(r"C\d{3}$", c["id"]) and c["checkpoint"] and CHECKPOINT_ID_PATTERN.match(c["checkpoint"])
    assert all(r in rs.rule_index for r in plan["rule_ids_used"])
    assert "NOT a structural analysis" in plan["disclaimer"] and "NOT a measurement-system qualification" in plan["disclaimer"] \
        and "NOT an airworthiness certification" in plan["disclaimer"] and plan["placeholder_rules"] is True


def test_stacks_from_characteristics(plan):
    st = {s["id"]: s for s in plan["stacks"]}
    d = st["dowel_pin_fit"]                         # hole 3.4 +/-0.05 - pin 3.0 +/-0.01: 0.4, WC 0.06, RSS sqrt(0.0025 + 0.0001)
    assert d["nominal"] == pytest.approx(0.4) and d["worst_case"] == pytest.approx(0.06) and d["rss"] == pytest.approx(math.sqrt(0.0026), abs=1e-4)
    assert d["status"] == "PASS" and d["rule_id"] == "QLT-STK-PIN" and d["dominant"] == ["hole diameter"]
    sp = st["spar_tube_fit"]                        # bore 10.4 +/-0.05 - tube 10.0 +/-0.05: WC 0.1, RSS 0.0707
    assert sp["nominal"] == pytest.approx(0.4) and sp["worst_case"] == pytest.approx(0.1) and sp["rss"] == pytest.approx(0.0707, abs=1e-4)
    h = st["hinge_gap"]                             # designed gap 1.0 = the AWC-CSC-001 minimum, so any tolerance makes it FAIL
    assert h["status"] == "FAIL" and h["lower_limit"] == 1.0 and "AWC-CSC-001" in h["rule_ids"] and h["wc_margin_low"] < 0
    assert "raise the nominal" in h["suggested_fix"]
    play = next(c for c in h["contributors"] if c["label"] == "hinge pin radial play")
    assert play["tol"] == pytest.approx((2.5 - 2.0) / 2 + (0.1 + 0.01) / 2)          # radial clearance + half the size tolerances
    tg = st["tongue_groove_fit"]
    assert tg["nominal"] == pytest.approx(0.3) and tg["status"] == "PASS"
    assert st["wing_root_sleeve_fit"]["status"] == "NOT_APPLICABLE"
    f = next(f for f in plan["findings"] if f["check"] == "quality.stack.hinge_gap")
    assert f["status"] == "FAIL" and f["rule_id"] == "QLT-STK-HNG"


def test_sampling_spc_checkpoints_and_weigh_and_balance(plan):
    crit = next(c for c in plan["class_plans"] if c["classification"] == "critical")
    assert crit["final_inspection"] == "hundred_percent" and crit["in_process_every"] == 25         # factor 1.0 at 3,000/month
    major = char(plan, "WNG-001-S01", "wall_thickness")
    # lot = 2 x 3000 / 42 = 143 (91-150) -> level II letter F (n = 20); F at AQL 0.65 = 0/1 -> n = 20, Ac 0
    assert major["lot_size"] == 143 and (major["sample"]["sample_size"], major["sample"]["accept"]) == (20, 0)
    assert major["spc"]["chart"] == "X-bar / R" and major["spc"]["cpk_target"] == 1.33 and major["spc"]["subgroup_size"] == 5
    pin_hole = char(plan, "WNG-001-S01", "pin_hole_diameter")
    assert pin_hole["gauge"]["gauge"] == "pin_gauge" and pin_hole["spc"]["gauge"] == "bore_gauge"      # SPC needs a variable gauge
    ids = [c["id"] for c in plan["checkpoints"]]
    assert len(ids) == len(set(ids)) and all(CHECKPOINT_ID_PATTERN.match(i) for i in ids)
    st = {c["station"] for c in plan["checkpoints"]}
    assert {"INC", "TLG", "INJ", "TUB", "ASM", "FIN"} <= st
    um = next(c for c in plan["characteristics"] if c["kind"] == "unit_mass")
    # +/-3 % of 1000 g = 970..1030 g, capped at the 1020 g all-up mass limit
    assert (um["lower"], um["upper"], um["classification"]) == (970.0, 1020.0, "critical") and "BAL-MASS-001" in um["rule_ids"]
    cg = next(c for c in plan["characteristics"] if c["kind"] == "unit_cg_x")
    assert (cg["lower"], cg["upper"]) == (42.0, 78.0)                                                  # envelope 40..80 less 2 mm guard band
    assert {i["category"] for i in plan["incoming"]} >= {"tube", "pin", "moulding_pellets"}
    tl = next(t for t in plan["tooling"] if t["part_no"] == "WNG-001-S01")
    assert tl["tool_class"] == "SPI-103" and tl["rule_id"] == "QLT-TLG-103"          # injection tool life 500,000 shots
    assert len(plan["sampling_by_volume"]) == 3 and {r["aircraft_per_month"] for r in plan["sampling_by_volume"]} == {1000, 3000, 5000}
    assert any("REMINDER" in g["text"] for g in plan["gauge_rr"])


def test_determinism_and_reports(rs, plan):
    again = quality_plan(QualityInput(list(reversed(wing_parts())), 3000, {"kind": "design", "id": 1, "title": "t"}, {"kind": "wing"}, BAL), rs)
    assert json.dumps(again, sort_keys=True) == json.dumps(plan, sort_keys=True)
    md = plan_markdown(plan, "t")
    assert "NOT an airworthiness certification" in md and "## 5. Tolerance stack-ups" in md and "QC-FIN-01" in md
    rows = list(csv.reader(io.StringIO(control_csv(plan))))
    assert rows[0] == CONTROL_HEADER and len(rows) > len(plan["characteristics"])
    rows = list(csv.reader(io.StringIO(characteristics_csv(plan))))
    assert rows[0] == CHAR_HEADER and len(rows) == len(plan["characteristics"]) + 1
    h = fai_html(plan, "t")
    assert h.count("<td class='blank'></td>") == 2 * len(plan["characteristics"]) and "NOT a structural analysis" in h


def test_missing_rule_warns_and_reclassification_choice(rs, texts, schema_dir):
    # remove the 'envelope' characteristic rule: still listed, classified minor, one grouped WARN naming the kind
    t = dict(texts)
    t["quality.yaml"] = "\n".join(l for l in t["quality.yaml"].splitlines() if "QLT-CHR-ENV" not in l) + "\n"
    rs2, issues = validate_texts(t, schema_dir)
    assert rs2 is not None, [i for i in issues if i.severity == "ERROR"]
    p = quality_plan(QualityInput(wing_parts(), 3000, {}, {"kind": "wing"}, BAL), rs2)
    w = [f for f in p["findings"] if f["check"] == "quality.rule_missing"]
    assert len(w) == 1 and w[0]["status"] == "WARN" and "'envelope'" in w[0]["message"]
    assert all(c["classification"] == "minor" and c["classification_rule_id"] is None for c in p["characteristics"] if c["kind"] == "envelope")
    # stored choice: reclassify one characteristic (who / when shown); an unknown key is a WARN, not silently ignored
    key = char(p, "WNG-001-S01", "tongue_width")["key"]
    p2 = quality_plan(QualityInput(wing_parts(), 3000, {}, {"kind": "wing"}, BAL,
                                   choices={"class_overrides": {key: "critical", "NOPE|x|1": "minor"}, "by": "qa", "at": "2026-01-01"}), rs)
    c = char(p2, "WNG-001-S01", "tongue_width")
    assert c["classification"] == "critical" and c["reclassified"] and "by qa" in c["notes"][-1]
    assert any(f["check"] == "quality.choice" and "NOPE" in f["message"] for f in p2["findings"])


def test_plan_fails_loudly(rs):
    with pytest.raises(QualityError) as e:
        quality_plan(QualityInput([], 3000), rs)
    assert e.value.code == "NO_PARTS" and e.value.hint
    with pytest.raises(QualityError) as e:
        quality_plan(QualityInput(wing_parts(), 0), rs)
    assert e.value.code == "BAD_VOLUME"
    with pytest.raises(QualityError) as e:
        quality_plan(QualityInput(wing_parts(), 10), NS(quality=None, ruleset_id="rs-x"))
    assert e.value.code == "QUALITY_RULES_MISSING"


# ------------------------------------------------------------------ rule file
def test_quality_rules_valid_placeholder_and_traceable(rs):
    n = [r for r in rs.rule_index.values() if r.file == "quality.yaml"]
    assert len(n) == 85 and all(r.rule_id.startswith("QLT-") for r in n)
    assert "quality.yaml" in rs.placeholder_files
    assert rs.quality.characteristic("pin_hole_diameter").classification == "critical"


@pytest.mark.parametrize("old,new,needle", [
    ("minimum_tolerance_to_accuracy_ratio: 4", "minimum_tolerance_to_accuracy_ratio: 20", "must not exceed"),
    ("kind: tube_length, classification: major, measurement: length, tolerance_basis: functional, functional_tolerance_mm: 0.5,",
     "kind: tube_length, classification: major, measurement: length, tolerance_basis: functional,", "needs functional_tolerance_mm"),
    ("- {code_letter: K, cells: [down, 0/1,", "- {code_letter: K, cells: [down, 1/1,", "reject number"),
    ("    - {process_family: composite, dfm_process: vacuum_infusion_composite}", "    - {process_family: composite, dfm_process: nope}", "not defined in dfm_processes"),
    ("min_gap_from_check: control_surface_clearance", "min_gap_from_check: fastener_count", "no min_clearance_mm"),
])
def test_invalid_quality_file_is_refused(texts, schema_dir, old, new, needle):
    t = dict(texts)
    assert old in t["quality.yaml"]
    t["quality.yaml"] = t["quality.yaml"].replace(old, new, 1)
    rs2, issues = validate_texts(t, schema_dir)
    assert rs2 is None and any(needle in i.message and i.file == "quality.yaml" for i in issues if i.severity == "ERROR"), issues


def test_missing_quality_file_only_warns(texts, schema_dir):
    t = {k: v for k, v in texts.items() if k != "quality.yaml"}
    rs2, issues = validate_texts(t, schema_dir)
    assert rs2 is not None and rs2.quality is None
    assert any(i.file == "quality.yaml" and i.severity == "WARNING" for i in issues)


def test_quality_schema_and_model_fields_match(schema_dir):
    from dronecad.rules import quality_model as Q
    from dronecad.rules.loader import schema_set
    s = schema_set(schema_dir).schemas["quality"]
    P = s["properties"]
    item = lambda k: set(P[k]["items"]["properties"])
    pairs = [(set(P["tolerance_model"]["properties"]), Q.QToleranceModel), (item("characteristics"), Q.QCharacteristic),
             (set(P["gauging"]["properties"]), Q.QGauging), (item("gauges"), Q.QGauge), (set(P["datum_schemes"]["properties"]), Q.QDatumSchemes),
             (item("stack_ups"), Q.QStack), (item("class_plans"), Q.QClassPlan), (set(P["first_article"]["properties"]), Q.QFirstArticle),
             (item("incoming"), Q.QIncoming), (item("tooling"), Q.QTooling), (set(P["weigh_and_balance"]["properties"]), Q.QWeighBalance),
             (set(P["stations"]["properties"]), Q.QStations), (set(P["sampling"]["properties"]), Q.QSampling),
             (set(P["sampling"]["properties"]["lots"]["properties"]), Q.QLots),
             (set(P["sampling"]["properties"]["single_normal"]["properties"]), Q.QSingleNormal),
             (set(P["sampling"]["properties"]["code_letters"]["properties"]), Q.QCodeLetters), (set(P), Q.QualityFile)]
    for fields, model in pairs:
        assert fields == set(model.model_fields), model.__name__


# ------------------------------------------------------------------ API round trip (fabricated READY design, no CAD build)
@pytest.fixture()
def api(tmp_path):
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    from dronecad.geometry.gltf import PartGeo, export_glb
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    rs = app.state.rules.active
    s1 = trimesh.creation.box([200, 300, 20]); s1.apply_translation([100, 150, 0])
    tube = trimesh.creation.annulus(r_min=4, r_max=5, height=600, sections=48)
    tube.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0])); tube.apply_translation([60, 300, 0])
    pin = trimesh.creation.cylinder(radius=1.5, height=8, sections=16); pin.apply_translation([30, 300, 0])
    meshes = {"WNG-001-S01": s1, "WNG-001-SPAR": tube, "WNG-001-PIN01": pin}
    feats = {p.part_no: p.features for p in wing_parts()}
    with app.state.sm() as s:
        pr = Project(name="Q"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "wing", "unit_scale": 1.0, "flags": [],
                                         "params": {"semispan_mm": 600.0, "root_chord_mm": 200.0, "tip_chord_mm": 200.0, "le_sweep_deg": 0.0}}},
                    confirm={"part_class": "wing", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
                   summary={"kind": "wing", "mirror_factor": 2, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        for no, kind, mat, std, kg in (("WNG-001-S01", "print_segment", "petg", False, 0.2), ("WNG-001-SPAR", "spar_tube", "cf_tube_pultruded", True, 0.03),
                                       ("WNG-001-PIN01", "dowel_pin", "stainless_a2", True, 0.0005)):
            m = meshes[no]
            s.add(DesignPart(design_id=d.id, part_no=no, name=no, kind=kind, material_id=mat, process="print", standard=std, qty=1, mass_kg=kg,
                             centroid_m=[float(v) / 1000 for v in m.centroid], volume_m3=m.volume * 1e-9, bbox_mm=[float(v) for v in m.bounds.flatten()],
                             features=feats[no]))
        s.commit()
        did, uid = d.id, up.id
    out = st.state_dir / "designs" / str(did)
    (out / "package").mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], out / "model.glb")
    (out / "package" / "design_document.md").write_text("# Design document\n")
    (out / "package" / "findings.csv").write_text("status,check,rule_id,rule_version,part_no,location_mm,message,suggested_fix\n")
    (out / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    return TestClient(app), did, uid, out / "package", st


def test_api_quality_round_trip_choices_and_package(api):
    c, did, uid, pkg, st = api
    r = c.get(f"/api/designs/{did}/quality", params={"volume_per_month": 3000})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["volume"]["aircraft_per_month"] == 3000 and p["target"] == {"kind": "design", "id": did, "title": f"design {did} (v1)"}
    kinds = {x["kind"] for x in p["characteristics"]}
    assert {"pin_hole_diameter", "spar_bore_diameter", "tube_outer_diameter", "pin_diameter", "unit_mass", "unit_cg_x"} <= kinds
    st_ = {s["id"]: s for s in p["stacks"]}
    assert st_["dowel_pin_fit"]["status"] == "PASS" and st_["spar_tube_fit"]["status"] == "PASS"
    assert next(x for x in p["characteristics"] if x["kind"] == "tube_length")["process"] == "purchased_tube"
    assert all(CHECKPOINT_ID_PATTERN.match(x["id"]) for x in p["checkpoints"])
    md = c.get(f"/api/designs/{did}/quality", params={"format": "md"})
    assert md.status_code == 200 and "NOT an airworthiness certification" in md.text and "PLACEHOLDER" in md.text
    cp = c.get(f"/api/designs/{did}/quality", params={"format": "csv"})
    assert cp.text.splitlines()[0] == ",".join(CONTROL_HEADER)
    assert c.get(f"/api/designs/{did}/quality", params={"format": "characteristics_csv"}).text.splitlines()[0] == ",".join(CHAR_HEADER)
    assert "<table" in c.get(f"/api/designs/{did}/quality", params={"format": "fai_html"}).text
    assert c.get(f"/api/designs/{did}/quality", params={"volume_per_month": -1}).status_code == 422

    key = next(x["key"] for x in p["characteristics"] if x["kind"] == "tongue_width")
    assert c.post(f"/api/designs/{did}/quality/choices", json={"volume_per_month": 5000}).status_code == 422          # who is required
    assert c.post(f"/api/designs/{did}/quality/choices", json={"class_overrides": {"bad key": "minor"}, "updated_by": "x"}).status_code == 422
    s = c.post(f"/api/designs/{did}/quality/choices", json={"volume_per_month": 5000, "class_overrides": {key: "critical"}, "accepted": True,
                                                         "note": "FAI plan agreed", "updated_by": "quinn"})
    assert s.status_code == 201 and s.json()["current"]["by"] == "quinn" and s.json()["current"]["at"]
    p2 = c.get(f"/api/designs/{did}/quality").json()
    assert p2["volume"]["aircraft_per_month"] == 5000 and p2["choices"]["by"] == "quinn" and p2["choices"]["accepted"] is True
    assert next(x for x in p2["characteristics"] if x["key"] == key)["classification"] == "critical"

    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    names = set(z.namelist())
    for n in ("inspection_plan.md", "control_plan.csv", "characteristics.csv", "fai_form.html", "fai_form.md", "quality_plan.json"):
        assert any(x.endswith(n) for x in names), n
    md_name = next(x for x in names if x.endswith("inspection_plan.md"))
    assert "5,000 aircraft/month" in z.read(md_name).decode() and "quinn" in z.read(md_name).decode()
    man = json.loads((pkg / "manifest.json").read_text())
    for n in ("inspection_plan.md", "fai_form.html", "quality_plan.json"):
        assert man["files"][n] == hashlib.sha256((pkg / n).read_bytes()).hexdigest()

    # a released design refuses new choices; an upload that is not READY answers 409 with the code
    from dronecad.app.db import Design, Upload
    with c.app.state.sm() as s_:
        s_.get(Design, did).state = "APPROVED"; s_.commit()
    assert c.post(f"/api/designs/{did}/quality/choices", json={"updated_by": "x"}).status_code == 409
    with c.app.state.sm() as s_:
        s_.get(Upload, uid).status = "AWAITING_CONFIRMATION"; s_.commit()
    r = c.get(f"/api/uploads/{uid}/quality")
    assert r.status_code == 409 and "PRODUCTION_NOT_READY" in r.json()["detail"]


def test_api_quality_rules_missing(tmp_path):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    (tmp_path / "config" / "rules" / "quality.yaml").unlink()
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    from dronecad.app.db import Project, Upload
    with c.app.state.sm() as s:
        pr = Project(name="Q"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="w.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={})
        s.add(up); s.commit()
        uid = up.id
    r = c.get(f"/api/uploads/{uid}/quality")
    assert r.status_code == 409 and r.json()["detail"].startswith("QUALITY_RULES_MISSING") and "Hint" in r.json()["detail"]


# ------------------------------------------------------------------ heavy: generated sample wing design
def test_heavy_generated_wing_design_quality_plan(rs):
    """print wing + quick-release joint + aileron + snap hatch, measured by the DFM module, planned at 3,000 aircraft/month."""
    from dronecad.app.quality_service import qparts_from
    from dronecad.dfm.geometry import analyse
    from dronecad.dfm.plan import PartIn, production_plan
    from dronecad.generate.design import build_print_design
    from dronecad.generate.orientation import tessellate
    from dronecad.generate.print_wing import PrintOptions
    from dronecad.geometry.ingest import load_cad
    L = load_cad(ROOT / "samples" / "cad" / "wing_rough.step")
    from conftest import with_joint_classes
    d = build_print_design(L.solids[0], L.mesh, with_joint_classes(rs, wing_segment="field"), PrintOptions("bambu_h2s", "petg"), "WNG-001", "wing",
                           components=[{"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.22, "chord_frac": 0.45, "retention": "snap"}],
                           control_surfaces=[{"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.92, "hinge_chord_frac": 0.72}], quick_release=True)
    lim = sorted({p.min_draft_deg for p in rs.dfm.processes if p.min_draft_deg > 0})
    pin = []
    stored = []
    for gp in d.parts:
        bb = gp.shape.BoundingBox()
        box = [bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax]
        g = analyse(tessellate(gp.shape, 0.2), "auto", lim).to_dict()
        pin.append(PartIn(gp.part_no, gp.name, gp.qty * 2, gp.material_id, gp.standard, g, None, box, gp.kind))
        stored.append(NS(part_no=gp.part_no, name=gp.name, kind=gp.kind, standard=gp.standard, qty=gp.qty, mass_kg=gp.mass_kg, material_id=gp.material_id,
                         bbox_mm=box, features=[f.to_dict() for f in gp.features]))
    pp = production_plan(pin, rs.dfm, rs, volume_per_month=3000)
    parts, _ = qparts_from("design", NS(parts=stored), pp, rs)
    plan = quality_plan(QualityInput(parts, 3000, {"kind": "design", "id": 0, "title": "sample wing"}, d.summary, None, "no balance in this test"), rs)
    kinds = {c["kind"] for c in plan["characteristics"]}
    assert {"spar_bore_diameter", "pin_hole_diameter", "qr_hole_diameter", "tube_cross_hole_position", "hinge_bore_diameter", "hinge_gap",
            "snap_barb_protrusion", "airfoil_profile", "interface_flatness", "tube_outer_diameter"} <= kinds
    st = {s["id"]: s for s in plan["stacks"]}
    assert st["quick_release_pin"]["status"] in ("PASS", "WARN") and st["dowel_pin_fit"]["status"] == "PASS"
    assert st["hinge_gap"]["status"] == "FAIL" and "AWC-CSC-001" in st["hinge_gap"]["rule_ids"]      # designed gap = minimum clearance
    assert st["snap_engagement"]["status"] in ("PASS", "WARN", "FAIL") and st["hatch_cover_fit"]["instances"]
    assert all(c["rule_ids"] for c in plan["characteristics"]) and all(c.get("checkpoint") for c in plan["characteristics"])
    assert any(f["check"] == "quality.balance" and f["status"] == "WARN" for f in plan["findings"])
    assert plan["summary"]["critical"] > 0 and plan["summary"]["checkpoints"] >= 5
    again = quality_plan(QualityInput(parts, 3000, {"kind": "design", "id": 0, "title": "sample wing"}, d.summary, None, "no balance in this test"), rs)
    assert json.dumps(again, sort_keys=True) == json.dumps(plan, sort_keys=True)
