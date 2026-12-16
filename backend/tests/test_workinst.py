"""Assembly work instructions, torque / cure steps, jigs and fixtures (dronecad.workinst, config/rules/workinst.yaml).

Hand-verifiable: precedence on a small fabricated part graph, fixtures in the loop = cure / takt (24 h at 4 min -> 360), torque
lookup, missing-rule WARN, determinism, accepted choices, the saddle profile against the analytic wing section, the API round
trip and the package files. One heavy test generates a real printed sample wing (quick-release joints + a component)."""
import hashlib
import io
import json
import math
import random
import shutil
import zipfile

import numpy as np
import pytest
import trimesh

from dronecad.rules import load_ruleset, validate_texts
from dronecad.workinst import WorkInstError
from dronecad.workinst.parts import WiPart
from dronecad.workinst.plan import work_instructions
from dronecad.workinst.report import CSV_HEADER, plan_csv, plan_markdown
from dronecad.workinst.sequence import fixtures_in_loop

from conftest import CONFIG, ROOT


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def P(no, kind, bb, **kw):
    return WiPart(no, kw.pop("name", no), kind, "design", bbox_mm=bb, **kw)


def wing_parts():
    """A fabricated starboard wing: spar, two printed segments with a dowel, an insert + M3 screw into it from a fuselage pad,
    a servo with M2 screws, a hatch with M4 screws (no torque rule), a hinge fitting, a control surface, hinge pin and horn."""
    return [
        P("WNG-001-SPAR", "spar_tube", [100, 0, -5, 110, 600, 5], mirrored=True, label="Spar tube"),
        P("WNG-001-S01", "print_segment", [0, 0, -20, 300, 300, 20], mirrored=True, label="Wing segment 1"),
        P("WNG-001-S02", "print_segment", [0, 300, -20, 300, 600, 20], mirrored=True, label="Wing segment 2"),
        P("WNG-001-PIN01", "dowel_pin", [50, 295, 0, 53, 305, 3], mirrored=True, label="Dowel pin 1"),
        P("WNG-001-INS01", "fastener", [200, 10, 0, 205, 16, 5], mirrored=True, label="Thread insert 1",
          features=[{"kind": "insert", "rule_id": "FST-INS-M3", "params": {"fastener_id": "m3_insert"}}]),
        P("WNG-001-BLT01", "fastener", [200, 0, 0, 205, 15, 5], mirrored=True, label="Wing bolt 1",
          features=[{"kind": "fastener", "rule_id": "FST-M3-16", "params": {"fastener_id": "m3_socket_16"}}]),
        P("WNG-001-PAD", "print_segment", [180, -4, -10, 230, 1, 10], mirrored=True, label="Root pad", name="pad"),
        P("WNG-001-SRV01", "component", [150, 100, -15, 170, 130, 5], mirrored=True, label="Aileron servo", name="Aileron servo (servo_micro_9g)"),
        P("WNG-001-SRV01-SCR", "fastener", [150, 100, -16, 170, 130, -14], qty=2, mirrored=True, label="Aileron servo: mounting screws",
          features=[{"kind": "fastener", "rule_id": "FST-M2-8", "params": {"fastener_id": "m2_socket_8"}}]),
        P("WNG-001-HCHSRV01", "hatch_cover", [145, 95, -21, 175, 135, -19], mirrored=True, label="Aileron servo: hatch cover"),
        P("WNG-001-SRV01-RSC", "fastener", [145, 95, -21, 175, 135, -18], qty=4, mirrored=True, label="Hatch screws", name="Screw M4 x 6"),
        P("WNG-001-HF01", "hinge_fitting", [280, 400, -10, 300, 590, 10], mirrored=True, label="Aileron: hinge fitting"),
        P("WNG-001-CS01", "print_segment", [300, 400, -8, 360, 590, 8], mirrored=True, label="Aileron"),
        P("WNG-001-CS01-PIN", "dowel_pin", [298, 402, -1, 302, 588, 1], mirrored=True, label="Aileron: hinge pin"),
        P("WNG-001-CS01-HRN", "control_horn", [320, 480, -20, 330, 486, -8], mirrored=True, label="Aileron: control horn"),
    ]


def run(rs, parts=None, **kw):
    kw.setdefault("volume_per_month", 3000)
    return work_instructions(parts if parts is not None else wing_parts(), rs, **kw)


def order_of(plan, code):
    st = next(s for s in plan["stations"] if s["code"] == code)
    return [p["part_no"] for s in st["steps"] for p in s["parts"]]


# ---------------------------------------------------------------- rules
def test_rule_file_validates_counts_and_traces(rs):
    w = rs.workinst
    assert w is not None and "workinst.yaml" in rs.placeholder_files
    n = sum(1 for r in rs.rule_index.values() if r.file == "workinst.yaml")
    # 1 labour + 1 zoning + 1 classification + 1 joint inference + 12 pair + 12 methods + 5 torque + 3 adhesives + 7 stations
    # + 1 sequencing + 13 precedence (WI-PREC-012 hinge pin before its snap cap) + 4 tests + 1 quality + 1 safety + 6 fixtures + 1 hinge tape + 1 spar retention
    # + 1 handedness (WI-HAND-001 left / right handed parts) + 1 printed sleeve drill jig (WI-FIX-SDJ) + 1 cut gauges (WI-FIX-CUT) + 1 router templates (WI-FIX-ROUTE)
    assert n == 76          # + WI-JOIN-PLHINGE (plastic hinges of an EPP surface)
    assert rs.trace("WI-TRQ-M3-INS").file == "workinst.yaml"


def test_schema_and_model_field_names_agree(schema_dir):
    from dronecad.rules import workinst as M
    from dronecad.rules.loader import schema_set
    s = schema_set(schema_dir).schemas["workinst"]
    props = s["properties"]
    item = lambda k: set(props[k]["items"]["properties"])
    assert set(props) == set(M.WorkInstFile.model_fields)
    for key, model in (("pair_methods", M.WiPairMethod), ("joining_methods", M.WiJoiningMethod), ("torque", M.WiTorque),
                       ("adhesives", M.WiAdhesive), ("stations", M.WiStation), ("precedence", M.WiPrecedence), ("tests", M.WiTest)):
        assert item(key) == set(model.model_fields), key
    for key, model in (("labour", M.WiLabour), ("zoning", M.WiZoning), ("classification", M.WiClassification),
                       ("joint_inference", M.WiJointInference), ("sequencing", M.WiSequencing), ("quality", M.WiQuality), ("safety", M.WiSafety)):
        assert set(props[key]["properties"]) == set(model.model_fields), key
    assert set(props["classification"]["properties"]["entries"]["items"]["properties"]) == set(M.WiClassEntry.model_fields)
    assert set(s["$defs"]["cradle"]["properties"]) == set(M.WiCradle.model_fields)
    assert set(s["$defs"]["definition"]["properties"]) == set(M.WiFixtureDef.model_fields)
    assert set(props["fixtures"]["properties"]["drill_template"]["properties"]) == set(M.WiDrillTemplate.model_fields)
    assert set(props["fixtures"]["properties"]["sleeve_drill_jig"]["properties"]) == set(M.WiSleeveDrillJig.model_fields)
    assert set(props["fixtures"]["properties"]["cut_gauge"]["properties"]) == set(M.WiCutGauge.model_fields)
    assert set(props["fixtures"]["properties"]["router_template"]["properties"]) == set(M.WiRouterTemplate.model_fields)
    assert set(props["fixtures"]["properties"]) == set(M.WiFixtures.model_fields)
    assert set(props["hinge_tape"]["properties"]) == set(M.WiHingeTape.model_fields)
    assert set(props["spar_retention"]["properties"]) == set(M.WiSparRetention.model_fields)
    assert set(props["spar_retention"]["properties"]["methods"]["items"]["properties"]) == set(M.WiSparRetentionMethod.model_fields)
    assert set(props["handedness"]["properties"]) == set(M.WiHandedness.model_fields)
    assert set(props["handedness"]["properties"]["entries"]["items"]["properties"]) == set(M.WiHandEntry.model_fields)
    assert set(s["$defs"]["method"]["enum"]) == set(M.METHODS) and set(s["$defs"]["category"]["enum"]) == set(M.CATEGORIES)


def test_invalid_rule_files_are_never_used(texts, schema_dir):
    t = dict(texts)
    t["workinst.yaml"] = t["workinst.yaml"].replace("before: [\"hinge_pin\"]\n    after: [\"horn_pushrod\"]",
                                                    "before: [\"hinge_pin\"]\n    after: [\"spar\"]")
    assert t["workinst.yaml"] != texts["workinst.yaml"]
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is None and any(i.file == "workinst.yaml" and "cycle" in i.message for i in issues)
    t = dict(texts)
    t["workinst.yaml"] = t["workinst.yaml"].replace("torque_n_m: 0.6", "torque_nm: 0.6")
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is None and any(i.file == "workinst.yaml" and i.rule_id == "WI-TRQ-M3-INS" for i in issues)
    t = dict(texts)
    t["workinst.yaml"] = t["workinst.yaml"].replace("adhesive: \"epoxy_2k_rt\"", "adhesive: \"unobtainium\"", 1)
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is None and any("unobtainium" in i.message for i in issues)
    t = dict(texts)
    del t["workinst.yaml"]
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is not None and rs_.workinst is None
    assert any(i.file == "workinst.yaml" and i.severity == "WARNING" for i in issues)
    with pytest.raises(WorkInstError) as e:
        work_instructions(wing_parts(), rs_, volume_per_month=1000)
    assert e.value.code == "WORKINST_RULES_MISSING" and e.value.hint


# ---------------------------------------------------------------- joint graph and precedence
def test_joint_graph_methods_and_rule_ids(rs):
    p = run(rs)
    J = {(j["a"], j["b"]): j for j in p["joints"]}
    assert J[("WNG-001-S01", "WNG-001-S02")]["method"] == "bond"                       # printed + printed (WI-PAIR-PRINT), dowel listed
    assert "WI-PAIR-PRINT" in J[("WNG-001-S01", "WNG-001-S02")]["rule_ids"] and "WNG-001-PIN01" in J[("WNG-001-S01", "WNG-001-S02")]["hardware"]
    assert J[("WNG-001-CS01", "WNG-001-HF01")]["method"] == "hinge_pin"
    assert J[("WNG-001-S01", "WNG-001-SRV01")]["method"] == "screw"
    assert J[("WNG-001-PAD", "WNG-001-S01")]["receiving"] == "heat_set_insert"          # the bolt sits in the insert
    assert all(j["rule_ids"] and j["id"].startswith("J") for j in p["joints"])
    assert all(s["rule_ids"] for st in p["stations"] for s in st["steps"])


def test_hinge_pin_snap_cap_is_seated_in_its_host_and_fitted_after_the_pin(rs):
    """The printed snap cap (JNT-HNG-001) that retains the hinge pin is hardware seated only in the part its feature names (it also
    sits within the contact gap of the control surface, which must not be joined through it), snap-fitted after the pin (WI-PREC-012)."""
    parts = wing_parts() + [P("WNG-001-CS01-CAP", "hinge_cap", [298, 398.2, -2, 302, 400.4, 2], mirrored=True, label="Aileron: hinge pin snap cap",
                              features=[{"kind": "hinge_cap", "rule_id": "JNT-HNG-001", "params": {"seated_in": "WNG-001-HF01", "retains": "WNG-001-CS01-PIN"}}])]
    p = run(rs, parts)
    caps = [j for j in p["joints"] if "WNG-001-CS01-CAP" in (j["a"], j["b"]) or "WNG-001-CS01-CAP" in j["hardware"]]
    assert len(caps) == 1 and (caps[0]["a"], caps[0]["b"]) == ("WNG-001-HF01", "WNG-001-CS01-CAP") and caps[0]["method"] == "snap_fit"
    assert next(j for j in p["joints"] if {j["a"], j["b"]} == {"WNG-001-HF01", "WNG-001-CS01"})["method"] != "snap_fit"
    pos = {n: i for i, n in enumerate(order_of(p, "WGR"))}
    assert pos["WNG-001-CS01-PIN"] < pos["WNG-001-CS01-CAP"]
    seq = {r["part_no"]: r for r in p["sequence"]}
    assert {"part_no": "WNG-001-CS01-PIN", "rule_id": "WI-PREC-012"} in seq["WNG-001-CS01-CAP"]["after"]
    st = next(s for s in p["stations"] if s["code"] == "WGR")
    step = next(s for s in st["steps"] if any(x["part_no"] == "WNG-001-CS01-CAP" for x in s["parts"]))
    assert any("blind bore" in i and "WNG-001-CS01-PIN" in i and "JNT-HNG-001" in i for i in step["instructions"])


def test_precedence_order_on_a_fabricated_graph(rs):
    o = order_of(run(rs), "WGR")
    pos = {n: i for i, n in enumerate(o)}
    assert pos["WNG-001-SPAR"] < pos["WNG-001-S01"] < pos["WNG-001-PIN01"] < pos["WNG-001-S02"]       # spar first, root to tip, pin between
    assert pos["WNG-001-S01"] < pos["WNG-001-SRV01"] < pos["WNG-001-SRV01-SCR"] < pos["WNG-001-HCHSRV01"] < pos["WNG-001-SRV01-RSC"]
    assert pos["WNG-001-INS01"] < pos["WNG-001-BLT01"]
    assert pos["WNG-001-HF01"] < pos["WNG-001-CS01"] < pos["WNG-001-CS01-PIN"] < pos["WNG-001-CS01-HRN"]
    seq = {r["part_no"]: r for r in run(rs)["sequence"]}
    assert {"part_no": "WNG-001-SPAR", "rule_id": "WI-PREC-001"} in seq["WNG-001-S01"]["after"]
    assert {"part_no": "WNG-001-CS01", "rule_id": "WI-PREC-010"} in seq["WNG-001-CS01-HRN"]["after"]


def test_control_horn_gets_its_own_bond_step(rs):
    """The control horn is a separate printed part (...-CSnn-HRN): its own category and a 'Bond ... to <surface>' step with an adhesive."""
    p = run(rs)
    wr = next(s for s in p["stations"] if s["code"] == "WGR")
    st = next(s for s in wr["steps"] if any(x["part_no"] == "WNG-001-CS01-HRN" for x in s["parts"]))
    assert st["title"] == "Bond Aileron: control horn to Aileron"
    assert [x["part_no"] for x in st["parts"]] == ["WNG-001-CS01-HRN"] and st["parts"][0]["category"] == "control_horn"
    assert "bond" in st["methods"] and st["adhesives"]


def epp_wing_parts(tape_width_mm=19, retention="bond"):
    """A fabricated EPP wing (epp_design feature layout): two moulded shells, the spar tube, a tape-hinged foam aileron cut from both
    shells (hinge_cut on each shell, tape on the upper surface) and its insert horn."""
    cut = {"kind": "hinge_cut", "rule_id": "EPP-CS-001", "params": {"for": "Aileron", "gap_mm": 1.0, "hinge_type": "tape"}}
    ch = {"kind": "spar_channel", "rule_id": "EPP-SPR-001", "params": {"retention": retention, "tube_rule": "STR-SPR-001"}}
    return [
        P("WNG-001-SHU", "foam_shell", [0, 0, 0, 300, 600, 20], family="foam_moulded", label="Upper foam shell",
          features=[{"kind": "epp_shell", "rule_id": "EPP-SHL-001", "params": {"half": "upper"}}, cut, ch]),
        P("WNG-001-SHL", "foam_shell", [0, 0, -20, 300, 600, 0], family="foam_moulded", label="Lower foam shell",
          features=[{"kind": "epp_shell", "rule_id": "EPP-SHL-001", "params": {"half": "lower"}}, cut, ch]),
        P("WNG-001-SPAR", "spar_tube", [100, 0, -5, 110, 590, 5], label="Spar tube"),
        P("WNG-001-CS01", "control_surface", [300.5, 400, -15, 360, 590, 15], family="foam_moulded", label="Aileron",
          features=[{"kind": "epp_control_surface", "rule_id": "EPP-CS-001", "params": {"name": "Aileron", "hinge_type": "tape", "gap_mm": 1.0}},
                    {"kind": "tape_hinge", "rule_id": "EPP-CS-001", "params": {"tape_width_mm": tape_width_mm, "side": "upper surface",
                                                                               "hinge_line_mm": [[300, 400, 15], [300, 590, 15]]}}]),
        P("WNG-001-CS01-HRN", "control_horn", [320, 480, -20, 330, 486, -14], label="Aileron: control horn"),
    ]


def test_epp_control_surface_is_tape_hinged_not_glued(rs):
    """EPP control surfaces are taped to the upper shell (WI-TAPE-001, WI-JOIN-TAPE), free of the lower shell, never bonded."""
    p = run(rs, epp_wing_parts())
    J = {j["key"]: j for j in p["joints"]}
    tj = J["WNG-001-CS01|WNG-001-SHU"]
    assert tj["method"] == "tape_hinge" and tj["adhesive"] is None
    assert {"WI-TAPE-001", "WI-JOIN-TAPE", "EPP-CS-001"} <= set(tj["rule_ids"]) and "WNG-001-SHL" in tj["basis"]
    assert "WNG-001-CS01|WNG-001-SHL" not in J                                             # free across the hinge gap
    assert J["WNG-001-SHL|WNG-001-SHU"]["method"] == "bond"                                # the shells themselves are bonded
    parts = {x["part_no"]: x for x in p["parts"]}
    assert parts["WNG-001-CS01"]["category"] == "control_surface" and parts["WNG-001-CS01"]["family"] == "foam_moulded"
    st = next(s for s in next(s for s in p["stations"] if s["code"] == "WGR")["steps"] if any(x["part_no"] == "WNG-001-CS01" for x in s["parts"]))
    assert st["methods"] == ["tape_hinge"] and not st["adhesives"] and "WI-TAPE-001" in st["rule_ids"]
    txt = " ".join(st["instructions"])
    assert "Hinge tape (WI-TAPE-001)" in txt and "19 mm wide" in txt and "8 mm" in txt and "190 mm" in txt and "upper surface" in txt
    assert "TO BE CHOSEN BY THE OWNER" in txt and "WNG-001-SHL" in txt
    assert any(c["kind"] == "tape_hinge" for c in p["checkpoints"])
    assert not any(f["code"] == "WI_TAPE_WIDTH_MISMATCH" for f in p["findings"])


def _gj(i, jt, a, b, rule, hardware=(), **params):
    return {"id": f"GJ-{i:03d}", "joint_type": jt, "part_a": a, "part_b": b, "rule_id": rule, "rule_version": 1, "hardware": list(hardware),
            "params": params, "method": None}


def test_joint_list_is_deterministic_deduplicated_and_drops_missing_parts():
    from dronecad.generate.model import DesignResult, GenJoint, GenPart
    a, b, h = (GenPart(n, n, k, None, "petg", "print") for n, k in (("X-S02", "print_segment"), ("X-S01", "print_segment"), ("X-PIN01", "dowel_pin")))
    b.joints.append(GenJoint("segment_tongue_dowel", "X-S02", "X-S01", "JNT-TNG-001", 1, hardware=["X-PIN01"], params={"dowel_count": 1}))
    a.joints.append(GenJoint("segment_tongue_dowel", "X-S01", "X-S02", "JNT-TNG-001", 1, hardware=["X-PIN01"]))      # same joint again
    a.joints.append(GenJoint("bonded", "X-S02", "X-GONE", "R-1"))                                                     # part not in the set
    res = DesignResult(parts=[a, b, h], findings=[], notes=[], summary={}, plates=[])
    assert res.joints == [{"id": "GJ-001", "joint_type": "segment_tongue_dowel", "part_a": "X-S01", "part_b": "X-S02", "rule_id": "JNT-TNG-001",
                           "rule_version": 1, "hardware": ["X-PIN01"], "params": {"dowel_count": 1}, "method": None}]
    assert DesignResult(parts=[h, b, a], findings=[], notes=[], summary={}, plates=[]).joints == res.joints


def test_generator_joint_list_is_used_and_annotated(rs):
    """The generator's explicit joint list (design summary 'joints'): joints it made are marked 'generator' with their type and sizing rule,
    methods stay rule-decided (same plan where the contact inference was right), a pair it joined that does not touch and hardware the
    inference could not place are taken from the list, and EPP locating keys reach the step."""
    keys = {"count": 4, "rule_id": "EPP-KEY-001", "male_on": "WNG-001-SHL", "female_on": "WNG-001-SHU"}
    gj = [_gj(1, "shell_parting", "WNG-001-SHL", "WNG-001-SHU", "EPP-SHL-001", locating_keys=keys),
          _gj(2, "spar_in_part", "WNG-001-SHL", "WNG-001-SPAR", "EPP-SPR-001", retention="bond"),
          _gj(3, "horn_insert", "WNG-001-CS01", "WNG-001-CS01-HRN", "EPP-LNK-001"),
          _gj(9, "ghost", "WNG-001-NOPE", "WNG-001-SHU", "EPP-SHL-001")]                    # a part not in this assembly: ignored
    base, p = run(rs, epp_wing_parts()), run(rs, epp_wing_parts(), gen_joints=gj)
    plain = lambda pl: [(j["key"], j["method"], j["adhesive"], j["hardware"], j["basis"]) for j in pl["joints"]]      # noqa: E731
    assert plain(p) == plain(base)
    J = {j["key"]: j for j in p["joints"]}
    sh = J["WNG-001-SHL|WNG-001-SHU"]
    assert sh["source"] == "generator" and sh["generator_joints"] == ["GJ-001"] and sh["joint_type"] == "shell_parting"
    assert sh["sized_by"] == ["EPP-SHL-001"] and sh["locating_keys"] == keys
    assert J["WNG-001-SHL|WNG-001-SPAR"]["sized_by"] == ["EPP-SPR-001"] and J["WNG-001-CS01|WNG-001-SHU"]["source"] == "inferred"
    assert all(j["source"] == "inferred" and j["generator_joints"] == [] for j in base["joints"])
    st = next(s for st in p["stations"] for s in st["steps"] if sh["id"] in s["joints"])
    assert any("on the 4 moulded locating keys (EPP-KEY-001)" in t for t in st["instructions"]) and "EPP-KEY-001" in st["rule_ids"]
    G = {g["id"]: g for g in p["generator_joints"]}
    assert G["GJ-001"]["wi_joint"] == sh["id"] and G["GJ-009"]["wi_joint"] is None
    assert not any(f["code"] == "WI_GENERATOR_JOINT_UNUSED" for f in p["findings"]) and "explicit joint list" in p["joint_source"]
    assert "inferred from touching parts" in base["joint_source"]
    # a tip the generator screwed on, not touching the shell in the model, with a screw the contact inference cannot place
    far = epp_wing_parts() + [P("WNG-001-TIP", "print_segment", [0, 700, -10, 300, 760, 10], label="Tip"),
                              P("WNG-001-TIP-SCR", "fastener", [500, 900, 0, 505, 905, 5], label="Tip screw",
                                features=[{"kind": "fastener", "rule_id": "FST-M3-16", "params": {"fastener_id": "m3_socket_16"}}])]
    b2 = run(rs, far)
    assert "WNG-001-SHU|WNG-001-TIP" not in {j["key"] for j in b2["joints"]}
    assert any(f["code"] == "WI_HARDWARE_NOT_LOCATED" and f["part_no"] == "WNG-001-TIP-SCR" for f in b2["findings"])
    p2 = run(rs, far, gen_joints=gj + [_gj(4, "tip_screwed", "WNG-001-SHU", "WNG-001-TIP", "EPP-SHL-001", hardware=["WNG-001-TIP-SCR"])])
    tj = next(j for j in p2["joints"] if j["key"] == "WNG-001-SHU|WNG-001-TIP")
    assert tj["method"] == "screw" and tj["hardware"] == ["WNG-001-TIP-SCR"] and tj["source"] == "generator"
    assert tj["basis"].startswith("joined by the generator (GJ-004 tip_screwed)") and "EPP-SHL-001" in tj["rule_ids"]
    assert not any(f["code"] == "WI_HARDWARE_NOT_LOCATED" for f in p2["findings"])


def test_tape_width_mismatch_and_missing_tape_rule_warn(rs, texts, schema_dir):
    p = run(rs, epp_wing_parts(tape_width_mm=25))
    f = next(f for f in p["findings"] if f["code"] == "WI_TAPE_WIDTH_MISMATCH")
    assert f["rule_id"] == "WI-TAPE-001" and "25 mm" in f["message"] and f["hint"]
    t = dict(texts)
    start = t["workinst.yaml"].index("hinge_tape:\n")
    end = t["workinst.yaml"].index("safety:\n")
    t["workinst.yaml"] = t["workinst.yaml"][:start] + t["workinst.yaml"][end:]
    rs2, issues = validate_texts(t, schema_dir)
    assert rs2 is not None and rs2.workinst.hinge_tape is None
    assert any(i.file == "workinst.yaml" and i.severity == "WARNING" and "hinge_tape" in i.message for i in issues)
    p2 = run(rs2, epp_wing_parts())
    assert any(f["code"] == "WI_TAPE_RULE_MISSING" for f in p2["findings"])
    st = next(s for s in next(s for s in p2["stations"] if s["code"] == "WGR")["steps"] if any(x["part_no"] == "WNG-001-CS01" for x in s["parts"]))
    assert st["methods"] == ["tape_hinge"] and any(i.startswith("STOP - hinge tape not defined") for i in st["instructions"])


@pytest.mark.parametrize("retention,method,adhesive", [("bond", "bond", "foam_safe_ca"), ("snap", "snap_fit", None), ("friction_fit", "press_fit", None)])
def test_epp_spar_retention_drives_the_tube_step(rs, retention, method, adhesive):
    """The spar-tube retention chosen in epp.yaml (recorded on the shells' spar_channel feature) decides the step (WI-SPR-001)."""
    p = run(rs, epp_wing_parts(retention=retention))
    J = {j["key"]: j for j in p["joints"]}
    for k in ("WNG-001-SHL|WNG-001-SPAR", "WNG-001-SHU|WNG-001-SPAR"):
        assert J[k]["method"] == method and J[k]["adhesive"] == adhesive and J[k]["spar_retention"] == retention
        assert {"WI-SPR-001", "EPP-SPR-001"} <= set(J[k]["rule_ids"]) and "WI-PAIR-FOAM-TUBE" not in J[k]["rule_ids"]
    steps = [s for s in next(s for s in p["stations"] if s["code"] == "WGR")["steps"] if any(x["part_no"] == "WNG-001-SHL" for x in s["parts"])]
    assert method in steps[0]["methods"] and "WI-SPR-001" in steps[0]["rule_ids"]


def test_unmapped_spar_retention_warns_and_falls_back(rs, texts, schema_dir):
    p = run(rs, epp_wing_parts(retention="magnets"))
    f = next(f for f in p["findings"] if f["code"] == "WI_SPAR_RETENTION_UNMAPPED")
    assert f["rule_id"] == "WI-SPR-001" and "magnets" in f["message"] and f["hint"]
    J = {j["key"]: j for j in p["joints"]}
    assert "WI-PAIR-FOAM-TUBE" in J["WNG-001-SHL|WNG-001-SPAR"]["rule_ids"]
    t = dict(texts)                                    # epp.yaml retention without a work-instruction method: the rule set is refused
    t["workinst.yaml"] = t["workinst.yaml"].replace("    - {retention: bond, method: bond, adhesive: foam_safe_ca}\n", "")
    rs2, issues = validate_texts(t, schema_dir)
    assert rs2 is None and any(i.file == "workinst.yaml" and i.rule_id == "WI-SPR-001" and "bond" in i.message for i in issues)


def test_mirror_station_kitting_and_tests(rs):
    p = run(rs)
    codes = [s["code"] for s in p["stations"]]
    assert codes[0] == "KIT" and codes[-1] == "TST" and "WGR" in codes and "WGL" in codes
    wl = next(s for s in p["stations"] if s["code"] == "WGL")
    wr = next(s for s in p["stations"] if s["code"] == "WGR")
    assert wl["mirror_of"] == "wing_right" and len(wl["steps"]) == len(wr["steps"]) and wl["work_s"] == wr["work_s"]
    assert all("port side" in s["title"] for s in wl["steps"])
    tests = [s["test_id"] for s in next(s for s in p["stations"] if s["code"] == "TST")["steps"]]
    assert tests == ["weigh", "cg_balance", "servo_function", "surface_travel"]


def test_handed_parts_get_port_part_numbers_identical_parts_keep_one(rs):
    """WI-HAND-001: the port copy of a handed part (printed segment, hatch cover, control surface, horn) is its own part number in
    the kit and in the port station; bought standard parts (spar tube, dowel, screws, servo) keep one part number with qty x 2."""
    p = run(rs)
    sfx = rs.workinst.handedness.port_suffix
    kit = next(s for s in p["stations"] if s["code"] == "KIT")
    wr_kit = next(s for s in kit["steps"] if "wing right" in s["title"])
    rows = {r["part_no"]: r for r in wr_kit["parts"]}
    assert f"WNG-001-S01-{sfx}" in rows and rows[f"WNG-001-S01-{sfx}"]["mirror_of"] == "WNG-001-S01" and rows[f"WNG-001-S01-{sfx}"]["qty"] == 1
    assert rows["WNG-001-S01"]["qty"] == 1 and rows["WNG-001-S01"]["side"] == "starboard"
    assert "port (left)" in rows[f"WNG-001-S01-{sfx}"]["label"]
    for no in ("WNG-001-SPAR", "WNG-001-PIN01", "WNG-001-SRV01", "WNG-001-CS01-PIN"):           # identical: one number, qty x 2
        assert f"{no}-{sfx}" not in rows and rows[no]["qty"] == 2 and rows[no]["side"] == "both", no
    assert rows["WNG-001-SRV01-RSC"]["qty"] == 8                                                   # 4 screws a side
    for no in ("WNG-001-HCHSRV01", "WNG-001-CS01", "WNG-001-CS01-HRN", "WNG-001-HF01"):            # printed: handed by the default
        assert f"{no}-{sfx}" in rows, no
    assert sum(r["qty"] for r in wr_kit["parts"]) == 2 * sum(x.qty for x in wing_parts() if x.part_no.startswith("WNG"))   # nothing lost or added
    assert "WI-HAND-001" in wr_kit["rule_ids"]
    wl = next(s for s in p["stations"] if s["code"] == "WGL")
    port_nos = {r["part_no"] for s in wl["steps"] for r in s["parts"]}
    assert f"WNG-001-S01-{sfx}" in port_nos and "WNG-001-S01" not in port_nos and "WNG-001-SPAR" in port_nos
    assert any(f"(WNG-001-S01-{sfx})" in i for s in wl["steps"] for i in s["instructions"])
    h = p["handedness"]
    assert h["rule_id"] == "WI-HAND-001" and {x["starboard"] for x in h["pairs"]} >= {"WNG-001-S01", "WNG-001-CS01"}
    assert "WNG-001-SPAR" in {x["part_no"] for x in h["identical"]}
    by = {x["part_no"]: x for x in p["parts"]}
    assert by["WNG-001-S01"]["hand"] == "handed" and by["WNG-001-S01"]["port_part_no"] == f"WNG-001-S01-{sfx}" and by["WNG-001-SPAR"]["hand"] == "identical"
    assert json.dumps(run(rs), sort_keys=True, default=str) == json.dumps(p, sort_keys=True, default=str)          # deterministic


def test_handedness_rule_entries_and_missing_rule(rs, texts, schema_dir):
    from types import SimpleNamespace as NS

    from dronecad.generate.handed import aircraft_rows, hand_of
    rule = rs.workinst.handedness
    assert hand_of(NS(part_no="WNG-001-R03", kind="rib", standard=False, features=[{"kind": "laser_flat_pattern"}]), rule)[0] == "identical"
    assert hand_of(NS(part_no="WNG-001-SKU", kind="skin", standard=False, features=[]), rule)[0] == "handed"          # default
    assert hand_of(NS(part_no="WNG-001-X", kind="whatever", standard=True, features=[]), rule)[0] == "identical"
    rows = aircraft_rows([NS(part_no="A", kind="skin", qty=1, standard=False), NS(part_no="B", kind="spar_tube", qty=1, standard=True)],
                         lambda n: True, rule)
    assert [(r["part_no"], r["side"], r["qty"]) for r in rows] == [("A", "starboard", 1), ("A-P", "port", 1), ("B", "both", 2)]
    assert aircraft_rows([NS(part_no="F", kind="skin", qty=3)], lambda n: False, rule)[0]["side"] == "centre"
    # without the rule: the old behaviour (one number, qty x 2) and a validation warning
    t = dict(texts)
    t["workinst.yaml"] = t["workinst.yaml"].replace("handedness:\n  rule_id: WI-HAND-001", "x_handedness:\n  rule_id: WI-HAND-001")
    rs2, issues = validate_texts(t, schema_dir)
    assert rs2 is None                                                   # unknown key: an invalid file is never used
    import re as _re
    t["workinst.yaml"] = _re.sub(r"\nhandedness:\n(  .*\n)+", "\n", texts["workinst.yaml"])
    rs3, issues = validate_texts(t, schema_dir)
    assert rs3 is not None and rs3.workinst.handedness is None and any(i.path == "handedness" for i in issues)
    p = run(rs3)
    kit = next(s for s in p["stations"] if s["code"] == "KIT")
    rows = {r["part_no"]: r for s in kit["steps"] for r in s["parts"]}
    assert rows["WNG-001-S01"]["qty"] == 2 and not any(k.endswith("-P") for k in rows) and p["handedness"]["rule_id"] is None
    # an invalid handedness rule (bad regex / suffix) makes the file invalid
    t["workinst.yaml"] = texts["workinst.yaml"].replace("  port_suffix: P ", "  port_suffix: p ")
    assert validate_texts(t, schema_dir)[0] is None


# ---------------------------------------------------------------- cure / takt, torque
def test_fixtures_in_loop_is_cure_over_takt():
    assert fixtures_in_loop(24 * 3600, 4 * 60) == 360
    assert fixtures_in_loop(1200, 403.2) == 3 and fixtures_in_loop(0, 240) == 0
    with pytest.raises(WorkInstError):
        fixtures_in_loop(10, 0)


def test_cure_driven_fixture_count_in_a_plan(rs):
    """Two composite skins bonded with the structural RT epoxy (fixture clamp 21600 s). At 5040 aircraft/month the takt is
    2 x 8 h x 21 d x 3600 / 5040 = 240 s, so 21600 / 240 = 90 cradles; full cure 24 h -> 360 wings curing."""
    parts = [P("WNG-001-SKU", "skin", [0, 0, 0, 300, 600, 10], label="Upper skin"), P("WNG-001-SKL", "skin", [0, 0, -10, 300, 600, 0], label="Lower skin")]
    p = run(rs, parts, volume_per_month=5040)
    assert p["line"]["takt_s"] == pytest.approx(240.0)
    wr = next(s for s in p["stations"] if s["code"] == "WGR")
    assert wr["balance"]["fixtures_in_loop"] == 90 and wr["balance"]["wip_units_curing"] == 360
    ad = next(a for s in wr["steps"] for a in s["adhesives"])
    assert ad["id"] == "epoxy_2k_rt" and ad["fixtures_in_loop"] == 90 and ad["rule_id"] == "WI-ADH-EP-RT"
    fx = next(f for f in p["fixtures"] if f["id"] == "FX-WR-CRADLE")
    assert fx["quantity"] == 90 and "21600" not in fx["quantity_basis"] and "360 min" in fx["quantity_basis"]
    assert any(f["code"] == "WI_CURE_FIXTURES_HIGH" for f in p["findings"])
    assert any(c["kind"] == "bond" and "full cure 24 h" in c["characteristic"] for c in p["checkpoints"])


def test_torque_lookup_and_missing_rule_warn(rs):
    w = rs.workinst
    assert w.torque_for(3, "heat_set_insert").torque_n_m == 0.6 and w.torque_for(3, "heat_set_insert").rule_id == "WI-TRQ-M3-INS"
    assert w.torque_for(4, "printed_plastic") is None
    p = run(rs)
    tq = {t["part_no"]: t for st in p["stations"] for s in st["steps"] for t in s["torque"]}
    assert tq["WNG-001-BLT01"]["torque_n_m"] == 0.6 and tq["WNG-001-BLT01"]["rule_id"] == "WI-TRQ-M3-INS"
    assert tq["WNG-001-SRV01-SCR"]["torque_n_m"] == 0.15 and tq["WNG-001-SRV01-SCR"]["rule_id"] == "WI-TRQ-M2-PRINT"
    assert tq["WNG-001-SRV01-RSC"]["missing"] and tq["WNG-001-SRV01-RSC"]["torque_n_m"] is None
    f = [x for x in p["findings"] if x["code"] == "WI_TORQUE_RULE_MISSING"]
    assert len(f) == 1 and f[0]["status"] == "WARN" and "M4" in f[0]["message"] and f[0]["hint"]
    step = next(s for st in p["stations"] for s in st["steps"] if any(t["part_no"] == "WNG-001-SRV01-RSC" for t in s["torque"]))
    assert any(i.startswith("STOP - torque not defined") for i in step["instructions"])
    assert any(c["kind"] == "screw" and "torque NOT DEFINED" in c["characteristic"] for c in p["checkpoints"])


def test_quality_checkpoint_ids_and_gates(rs):
    p = run(rs)
    ids = [c["id"] for c in p["checkpoints"]]
    assert len(ids) == len(set(ids))
    assert "QC-WGR-00" in ids and "QC-TST-00" in ids and "QC-WGR-01" in ids
    import re
    assert all(re.fullmatch(p["checkpoint_id_regex"], i) for i in ids) and p["checkpoint_id_regex"] == r"^QC-[A-Z]{3}-[0-9]{2,}$"
    assert {c["quality_station"] for c in p["checkpoints"]} == {"ASM", "FIN"}
    for st in p["stations"]:
        for s in st["steps"]:
            for q in s["qc"]:
                assert q.startswith(f"QC-{st['code']}-")
    assert all(c["acceptance"] == "TO BE DEFINED BY THE INSPECTION PLAN" for c in p["checkpoints"])


# ---------------------------------------------------------------- determinism, choices, reports
def test_deterministic_and_input_order_independent(rs):
    a = json.dumps(run(rs), sort_keys=True)
    parts = wing_parts()
    random.Random(7).shuffle(parts)
    b = json.dumps(run(rs, parts), sort_keys=True)
    assert a == b
    assert plan_markdown(json.loads(a), "t") == plan_markdown(json.loads(b), "t")


def test_accepted_choice_overrides_the_inferred_method(rs):
    p = run(rs, overrides={"WNG-001-S02|WNG-001-S01": {"method": "snap_fit", "by": "eve"}})
    j = next(j for j in p["joints"] if j["key"] == "WNG-001-S01|WNG-001-S02")
    assert j["method"] == "snap_fit" and j["inferred_method"] == "bond" and "eve" in j["basis"] and "WI-JOIN-SNAP" in j["rule_ids"]
    with pytest.raises(WorkInstError) as e:
        run(rs, overrides={"WNG-001-S01|WNG-001-S02": {"method": "glue_gun"}})
    assert e.value.code == "UNKNOWN_METHOD"
    with pytest.raises(WorkInstError) as e:
        run(rs, overrides={"WNG-001-S01|NOPE": {"method": "bond"}})
    assert e.value.code == "UNKNOWN_PART"
    with pytest.raises(WorkInstError) as e:
        run(rs, volume_per_month=0)
    assert e.value.code == "BAD_VOLUME"


def test_markdown_and_csv(rs):
    p = run(rs)
    md = plan_markdown(p, "fabricated wing")
    assert "NOT a structural analysis" in md and "PLACEHOLDER" in md and "page-break-before" in md
    assert "Station WGR" in md and "QC-WGR-00" in md and "0.6 N m" in md and "STOP - torque not defined" in md and "PDF" in md
    rows = plan_csv(p).splitlines()
    assert rows[0] == ",".join(CSV_HEADER) and len(rows) == 1 + sum(len(st["steps"]) for st in p["stations"])


# ---------------------------------------------------------------- fixtures: saddle profile vs the analytic wing section
def _naca_lower(code, chord, x):
    from dronecad.geometry.airfoil import naca4
    pts = naca4(code, 200)
    le = min(range(len(pts)), key=lambda i: pts[i][0])
    lo = np.array(pts[le:])
    return np.interp(x / chord, lo[:, 0], lo[:, 1]) * chord


@pytest.fixture(scope="module")
def panel():
    from dronecad.geometry.airfoil import wing_panel
    shape = wing_panel(400, 200, 200, 0, 5, 0, "2412", "2412")
    v, t = shape.tessellate(0.01, 0.02)                                # fine: the saddle follows the mesh it is given
    return trimesh.Trimesh(np.array([[p.x, p.y, p.z] for p in v]), np.array(t))


def test_saddle_profile_matches_the_wing_section(rs, panel):
    from dronecad.workinst.fixtures import cradle_geometry
    rule = rs.workinst.fixtures.wing_cradle
    g = cradle_geometry([panel], "y", rule, root_at_low=True)
    assert [s["station_pct"] for s in g["saddles"]] == list(rule.stations_pct)
    worst = 0.0
    for s in g["saddles"]:
        y = s["at_mm"]
        assert y == pytest.approx(s["station_pct"] / 100 * 400, abs=1e-6)
        prof = np.array(s["profile_uz"], float)
        inner = prof[(prof[:, 0] > 2) & (prof[:, 0] < 198)]              # away from the nose and the blunt trailing edge
        exact = _naca_lower("2412", 200.0, inner[:, 0]) + y * math.tan(math.radians(5))
        err = np.abs(inner[:, 1] + rule.liner_clearance_mm - exact)
        worst = max(worst, float(err.max()))
        assert s["height_mm"] >= rule.saddle_min_height_mm - 1e-6
    assert worst < 0.15, worst                                          # tessellation + spline vs polyline, mm
    hi = [max(z for _, z in s["profile_uz"]) for s in g["saddles"]]
    assert hi == sorted(hi)                                             # dihedral: outboard saddles stand higher
    assert g["base_plate"]["top_z_mm"] < min(min(z for _, z in s["profile_uz"]) for s in g["saddles"])


def test_cradle_files_are_readable_and_deterministic(rs, panel, tmp_path):
    import ezdxf
    from dronecad.workinst.fixtures import cradle_geometry, write_cradle_files
    rule = rs.workinst.fixtures.wing_cradle
    g = cradle_geometry([panel], "y", rule)
    a = write_cradle_files(g, tmp_path / "a", "FX-WR-CRADLE", rule.kerf_mm)
    b = write_cradle_files(g, tmp_path / "b", "FX-WR-CRADLE", rule.kerf_mm)
    assert [x["name"] for x in a] == [f"FX-WR-CRADLE-S{i}.dxf" for i in range(1, 5)] + ["FX-WR-CRADLE-BASE.dxf", "FX-WR-CRADLE.step"]
    assert [x["sha256"] for x in a] == [x["sha256"] for x in b]
    doc = ezdxf.readfile(tmp_path / "a" / "FX-WR-CRADLE-BASE.dxf")
    cut = [e for e in doc.modelspace() if e.dxf.layer == "CUT"]
    assert sum(1 for e in cut if e.dxftype() == "CIRCLE") == 2 and sum(1 for e in cut if e.dxftype() == "LWPOLYLINE") == 1 + 2 * 4
    import cadquery as cq
    sh = cq.importers.importStep(str(tmp_path / "a" / "FX-WR-CRADLE.step")).val()
    assert len(sh.Solids()) == 5 and sh.isValid()


# ---------------------------------------------------------------- API
def _seed_design(tmp_path):
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    from dronecad.geometry.gltf import PartGeo, export_glb
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    s1 = trimesh.creation.box([200, 300, 20]); s1.apply_translation([100, 150, 0])
    s2 = trimesh.creation.box([200, 300, 20]); s2.apply_translation([100, 450, 0])
    tube = trimesh.creation.annulus(r_min=4, r_max=5, height=600, sections=48)
    tube.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0])); tube.apply_translation([60, 300, 0])
    qr = trimesh.creation.cylinder(radius=1.5, height=24, sections=24); qr.apply_translation([60, 300, 0])
    ins = trimesh.creation.cylinder(radius=2.3, height=6, sections=24); ins.apply_translation([150, 290, 0])
    scr = trimesh.creation.cylinder(radius=1.5, height=12, sections=24); scr.apply_translation([150, 290, 8])
    meshes = {"WNG-001-S01": s1, "WNG-001-S02": s2, "WNG-001-SPAR": tube, "WNG-001-QR01": qr, "WNG-001-INS01": ins, "WNG-001-BLT01": scr}
    kinds = {"WNG-001-S01": ("print_segment", "petg", "print", False, []), "WNG-001-S02": ("print_segment", "petg", "print", False, []),
             "WNG-001-SPAR": ("spar_tube", "cf_tube_pultruded", "purchased", True, []),
             "WNG-001-QR01": ("fastener", "stainless_a2", "purchased", True, [{"kind": "fastener", "rule_id": "FST-QRP-3", "rule_version": 1, "params": {"fastener_id": "qr_pin_3"}}]),
             "WNG-001-INS01": ("fastener", "stainless_a2", "purchased", True, [{"kind": "insert", "rule_id": "FST-INS-M3", "rule_version": 1, "params": {"fastener_id": "m3_insert"}}]),
             "WNG-001-BLT01": ("fastener", "stainless_a2", "purchased", True, [{"kind": "fastener", "rule_id": "FST-M3-12", "rule_version": 1, "params": {"fastener_id": "m3_socket_12"}}])}
    with app.state.sm() as s:
        pr = Project(name="WI"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "wing"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        nr = Upload(project_id=pr.id, filename="other.step", ext=".step", sha256="1" * 64, status="AWAITING_CONFIRMATION", ingest={})
        s.add(nr); s.flush()
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=app.state.rules.active.ruleset_id,
                   options={}, summary={"mirror_factor": 2, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        for no, (kind, mat, proc, std, feats) in kinds.items():
            m = meshes[no]
            s.add(DesignPart(design_id=d.id, part_no=no, name=no, kind=kind, material_id=mat, process=proc, standard=std, qty=1,
                             volume_m3=m.volume * 1e-9, bbox_mm=[float(v) for v in m.bounds.flatten()], features=feats))
        s.commit()
        did, nrid = d.id, nr.id
    out = st.state_dir / "designs" / str(did)
    (out / "package").mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], out / "model.glb")
    (out / "package" / "design_document.md").write_text("# Design document\n")
    (out / "package" / "findings.csv").write_text("status,check,rule_id,rule_version,part_no,location_mm,message,suggested_fix\n")
    (out / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    return app, did, nrid, out


def test_api_round_trip_and_package(tmp_path):
    from fastapi.testclient import TestClient
    app, did, nrid, out = _seed_design(tmp_path)
    c = TestClient(app)
    r = c.get(f"/api/uploads/{nrid}/work-instructions")
    assert r.status_code == 409 and r.json()["detail"].startswith("WORKINST_NOT_READY")
    r = c.get(f"/api/designs/{did}/work-instructions", params={"volume_per_month": 1000})
    assert r.status_code == 200, r.text
    p = r.json()
    assert "NOT a process qualification" in p["disclaimer"] and p["placeholder_rules"]
    assert p["line"]["takt_min"] == pytest.approx(20.16)
    J = {j["key"]: j for j in p["joints"]}
    assert J["WNG-001-S01|WNG-001-S02"]["method"] == "quick_release_pin"
    assert J["WNG-001-INS01|WNG-001-S01"]["method"] == "heat_set_insert"
    tq = [t for st in p["stations"] for s in st["steps"] for t in s["torque"]]
    assert tq and tq[0]["receiving"] == "heat_set_insert" and tq[0]["torque_n_m"] == 0.6
    fx = {f["id"]: f for f in p["fixtures"]}
    assert fx["FX-WR-CRADLE"]["generated"] and fx["FX-WL-CRADLE"]["generated"] and fx["FX-WL-CRADLE"]["mirror_of"] == "FX-WR-CRADLE"
    assert fx["FX-TEST"]["generated"] is False and "Definition only" in fx["FX-TEST"]["definition_only"]
    assert "FX-DRILL-WNG-001-SPAR" in fx and fx["FX-DRILL-WNG-001-SPAR"]["geometry"]["holes"][0]["s_mm"] == pytest.approx(300.0, abs=0.01)
    url = fx["FX-WR-CRADLE"]["files"][0]["url"]
    f = c.get(url)
    assert f.status_code == 200 and f.content.startswith(b"  0") and hashlib.sha256(f.content).hexdigest() == fx["FX-WR-CRADLE"]["files"][0]["sha256"]
    assert c.get(f"/api/designs/{did}/fixtures/files/FX-WR-CRADLE/..%2Fsecret.dxf").status_code == 404
    fj = c.get(f"/api/designs/{did}/fixtures").json()
    assert {x["id"] for x in fj["fixtures"]} == set(fx)
    svg = c.get(f"/api/designs/{did}/work-instructions/stations/WGR.svg")
    assert svg.status_code == 200 and svg.text.startswith("<svg") and "STATION WGR" in svg.text
    md = c.get(f"/api/designs/{did}/work-instructions", params={"format": "md"})
    assert md.status_code == 200 and "PLACEHOLDER" in md.text
    assert c.get(f"/api/designs/{did}/work-instructions", params={"format": "csv"}).text.splitlines()[0] == ",".join(CSV_HEADER)
    bad = c.post(f"/api/designs/{did}/work-instructions/choices", json={"joint_choices": {"WNG-001-S01|WNG-001-S02": {"method": "glue"}}, "updated_by": "x"})
    assert bad.status_code == 422 and "UNKNOWN_METHOD" in bad.json()["detail"]
    ok = c.post(f"/api/designs/{did}/work-instructions/choices", json={"volume_per_month": 5000, "accepted": True, "note": "pilot line",
                "joint_choices": {"WNG-001-S01|WNG-001-SPAR": {"method": "bond", "adhesive": "epoxy_2k_rt"}}, "updated_by": "carol"})
    assert ok.status_code == 201 and ok.json()["current"]["by"] == "carol" and ok.json()["current"]["accepted_plan_sha256"]
    p2 = c.get(f"/api/designs/{did}/work-instructions").json()
    assert p2["volume"]["aircraft_per_month"] == 5000 and p2["stored_choices"]["by"] == "carol"
    j = next(j for j in p2["joints"] if j["key"] == "WNG-001-S01|WNG-001-SPAR")
    assert j["method"] == "bond" and j["adhesive"] == "epoxy_2k_rt" and "carol" in j["basis"]
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    names = set(z.namelist())
    md_name = next(n for n in names if n.endswith("assembly/assembly_work_instructions.md"))
    assert "carol" in z.read(md_name).decode()
    assert any(n.endswith("assembly/assembly_work_instructions.csv") for n in names)
    assert any(n.endswith("assembly/fixtures/FX-WR-CRADLE/FX-WR-CRADLE.step") for n in names)
    assert any(n.endswith("assembly/stations/WGR.svg") for n in names)
    man = json.loads((out / "package" / "manifest.json").read_text())
    k = "assembly/assembly_work_instructions.json"
    assert man["files"][k] == hashlib.sha256((out / "package" / k).read_bytes()).hexdigest()
    assert man["files"]["assembly/fixtures/FX-WR-CRADLE/FX-WR-CRADLE-S1.dxf"]


# ---------------------------------------------------------------- heavy: a generated printed sample wing
def test_generated_sample_wing(rs):
    from dronecad.generate.design import build_print_design
    from dronecad.generate.naming import describe
    from dronecad.generate.orientation import tessellate
    from dronecad.generate.print_wing import PrintOptions
    from dronecad.geometry.ingest import load_cad
    L = load_cad(ROOT / "samples" / "cad" / "wing_rough.step")
    from conftest import with_joint_classes
    res = build_print_design(L.solids[0], L.mesh, with_joint_classes(rs, wing_segment="field"), PrintOptions("bambu_h2s", "petg"), "WNG-001", "wing", quick_release=True,
                             components=[{"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.22, "chord_frac": 0.45}])
    names = describe(res.parts)
    meshes = {p.part_no: tessellate(p.shape, 0.1) for p in res.parts}
    parts = [WiPart(p.part_no, p.name, p.kind, "design", p.qty, p.material_id, {"print": "printed", "purchased": "purchased"}.get(p.process),
                    [float(v) for v in meshes[p.part_no].bounds.flatten()], [f.to_dict() for f in p.features], True,
                    names[p.part_no].label, names[p.part_no].item) for p in res.parts]
    plan = work_instructions(parts, rs, volume_per_month=3000, meshes=meshes, title="sample wing")
    assert not [f for f in plan["findings"] if f["status"] == "FAIL"]
    wr = next(s for s in plan["stations"] if s["code"] == "WGR")
    order = [p["part_no"] for s in wr["steps"] for p in s["parts"]]
    assert order[0] == "WNG-001-SPAR" and set(order) == {p.part_no for p in res.parts}
    segs = [n for n in order if n.startswith("WNG-001-S0")]
    assert segs == sorted(segs)
    assert any(j["method"] == "quick_release_pin" for j in plan["joints"])
    fx = next(f for f in plan["fixtures"] if f["id"] == "FX-WR-CRADLE")
    assert fx["generated"] and len(fx["geometry"]["saddles"]) == len(rs.workinst.fixtures.wing_cradle.stations_pct)
    assert any(f["id"].startswith("FX-DRILL-") for f in plan["fixtures"])
    assert json.dumps(plan, sort_keys=True) == json.dumps(work_instructions(parts, rs, volume_per_month=3000, meshes=meshes, title="sample wing"), sort_keys=True)
    # with the generator's explicit joint list: the inferred joints keep their methods and hardware, the joints it made are marked and
    # traced to their sizing rule, and a joint the contact inference missed (the strobe placed in its pocket) is added from the list
    gp = work_instructions(parts, rs, volume_per_month=3000, meshes=meshes, title="sample wing", gen_joints=res.joints)
    old_j = {j["key"]: (j["method"], j["hardware"]) for j in plan["joints"]}
    new_j = {j["key"]: j for j in gp["joints"]}
    assert all(new_j[k]["method"] == m and new_j[k]["hardware"] == h for k, (m, h) in old_j.items())
    added = [j for k, j in new_j.items() if k not in old_j]
    assert all(j["source"] == "generator" and j["basis"].startswith("joined by the generator") for j in added)
    seg = next(j for j in gp["joints"] if j["key"] == "WNG-001-S01|WNG-001-S02")
    assert seg["source"] == "generator" and seg["joint_type"] == "segment_tongue_dowel" and seg["sized_by"]
    qj = next(j for j in gp["joints"] if j["method"] == "quick_release_pin")
    assert qj["source"] == "generator" and qj["joint_type"] == "quick_release_pin"
    assert all(g["wi_joint"] for g in gp["generator_joints"]), [g for g in gp["generator_joints"] if not g["wi_joint"]]
    assert not any(f["code"] == "WI_GENERATOR_JOINT_UNUSED" for f in gp["findings"])


def test_export_hook_never_breaks_an_unrelated_export(rs, tmp_path):
    """No generated fixture (no meshes) still writes an empty cache index; a failing computation is recorded in the package
    (code + message) instead of breaking the export."""
    from dronecad.app.workinst_service import _package_for, ensure_fixture_files
    plan = {"fixtures": [{"id": "FX-TEST", "kind": "end-of-line test stand", "station": "test", "generated": False, "geometry": None, "files": []}]}
    d = ensure_fixture_files(plan, tmp_path / "cache", rs)
    assert (d / "files.json").exists() and plan["fixtures"][0]["files"] == []
    assert ensure_fixture_files(plan, tmp_path / "cache", rs) == d                       # cached, idempotent
    pkg = tmp_path / "package"
    pkg.mkdir()
    (pkg / "manifest.json").write_text(json.dumps({"files": {}}))

    class D:
        id, number = 7, 3

    def boom(*a, **k):
        raise RuntimeError("cache disk full")
    _package_for(None, D(), pkg, boom)
    md = (pkg / "assembly" / "assembly_work_instructions.md").read_text()
    assert "WORK_INSTRUCTIONS_NOT_RUN" in md and "cache disk full" in md
    assert "assembly/assembly_work_instructions.json" in json.loads((pkg / "manifest.json").read_text())["files"]
