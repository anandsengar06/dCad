"""Fewer rule values to fill in (roadmap item 8): "Processes we use" hides the rule files of processes the factory does not use
(view only: loaded, validated, editable and counted in the rule set exactly as before), and one typed source confirms many values
(each still recorded separately). Every test works on a temp copy of config/ (the repository's rule files are never modified)."""
import hashlib

import pytest

from dronecad.app.db import Design, DesignPart, Project, Upload
from dronecad.app.rule_values_service import PROCESS_FILES, PROCESSES, used_process
from dronecad.rules.loader import load_ruleset, read_texts
from dronecad.rules.values import confirmations

from conftest import CONFIG
from test_rule_values import SRC, balance_text, edit, make, signed_in  # noqa: F401  (fixture re-used)

REPO = {f: hashlib.sha256((CONFIG / "rules" / f).read_bytes()).hexdigest() for f in ("balance.yaml", "fitcheck.yaml", "cnc.yaml")}


@pytest.fixture(autouse=True)
def repo_untouched():
    yield
    for f, h in REPO.items():
        assert hashlib.sha256((CONFIG / "rules" / f).read_bytes()).hexdigest() == h, f


def ov(c):
    return c.get("/api/rules/values").json()


def files(c):
    return {f["file"]: f for f in ov(c)["files"]}


def put(c, processes, **extra):
    return c.put("/api/rules/values/processes", json={"processes": processes, **extra})


def ready_design(c, rule_id=None, process="print", kind="print_segment"):
    """A READY stored design citing rule_id in its findings, with one part made by `process`."""
    with c.app.state.sm() as s:
        pr = Project(name="P"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="w.step", ext=".step", sha256="0" * 64, status="READY"); s.add(up); s.flush()
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", options={}, created_by="t",
                   findings=[{"status": "WARN", "check": "x", "rule_id": rule_id}] if rule_id else [])
        s.add(d); s.flush()
        s.add(DesignPart(design_id=d.id, part_no="P-001", name="Part", kind=kind, material_id="pla", process=process))
        s.commit()
        return d.id


# ------------------------------------------------------------------ the mapping
def test_every_mapped_file_exists_and_maps_to_a_known_process():
    texts = read_texts(CONFIG / "rules")
    assert set(PROCESS_FILES) == {"cnc.yaml", "vacuum_casting.yaml", "moulding.yaml", "epp.yaml", "printers.yaml", "fitcheck.yaml"}
    for f, p in PROCESS_FILES.items():
        assert f in texts, f"{f} is not in the shipped rule set"
        assert p in PROCESSES, p
    assert set(PROCESS_FILES.values()) == set(PROCESSES)               # every process on the checklist has files to hide
    assert PROCESS_FILES["printers.yaml"] == PROCESS_FILES["fitcheck.yaml"] == "printing_3d"
    assert PROCESS_FILES["moulding.yaml"] == "injection_moulding"


def test_stored_process_words_map_to_the_checklist():
    assert used_process("print") == used_process("printed") == "printing_3d"
    assert used_process("foam_moulded") == "epp" and used_process("foam", "foam_shell") == "epp"
    assert used_process("injection_moulded") == "injection_moulding"
    assert used_process(None, tag="machined") == used_process(None, tag="plate_cut") == "cnc"
    assert used_process(None, tag="vacuum_cast") == "vacuum_casting"
    assert used_process("composite") is None and used_process("purchased") is None and used_process("foam", "foam_core") is None
    assert used_process("print", standard=True) is None and used_process("") is None


# ------------------------------------------------------------------ processes we use
def test_default_hides_nothing(tmp_path):
    c = make(tmp_path, auth="off")
    o = ov(c)
    assert o["processes"]["chosen"] is False and o["processes"]["processes"] is None
    assert not any(f["hidden"] for f in o["files"]) and o["totals"]["hidden_files"] == 0
    t = o["totals"]
    assert t["to_fill"] == t["to_fill_all"] == t["values"] - t["confirmed"]
    assert [x["key"] for x in o["processes"]["options"]] == list(PROCESSES)
    assert next(x for x in o["processes"]["options"] if x["key"] == "printing_3d")["files"] == ["fitcheck.yaml", "printers.yaml"]


def test_ticking_processes_hides_the_right_files_and_changes_nothing_else(tmp_path):
    c = make(tmp_path, auth="off")
    rs_before = c.get("/api/health").json()["ruleset_id"]
    texts_before = {p.name: p.read_text() for p in (c.cfg / "rules").glob("*.yaml")}
    all_before = ov(c)["totals"]
    r = put(c, ["epp", "injection_moulding", "printing_3d", "epp"])         # duplicates are fine
    assert r.status_code == 200, r.text
    assert r.json()["chosen"] and r.json()["processes"] == ["printing_3d", "epp", "injection_moulding"]
    o = ov(c)
    hidden = sorted(f["file"] for f in o["files"] if f["hidden"])
    assert hidden == ["cnc.yaml", "vacuum_casting.yaml"]
    fs = {f["file"]: f for f in o["files"]}
    assert fs["cnc.yaml"]["process"] == "cnc" and fs["cnc.yaml"]["process_label"] == "CNC machining" and fs["cnc.yaml"]["process_off"]
    assert fs["balance.yaml"]["process"] is None and not fs["balance.yaml"]["hidden"]
    # totals: both all values and the values to fill for the processes in use
    t = o["totals"]
    hidden_left = sum(fs[f]["total"] - fs[f]["confirmed"] for f in hidden)
    assert t["values"] == all_before["values"] and t["to_fill_all"] == all_before["to_fill_all"]
    assert t["to_fill"] == t["to_fill_all"] - hidden_left and t["to_fill"] < t["to_fill_all"]
    assert t["hidden_files"] == 2 and t["hidden_values"] == fs["cnc.yaml"]["total"] + fs["vacuum_casting.yaml"]["total"]
    # a hidden file is still listed, openable, editable and loaded; the rule set and every file are unchanged
    assert c.get("/api/health").json()["ruleset_id"] == rs_before
    assert {p.name: p.read_text() for p in (c.cfg / "rules").glob("*.yaml")} == texts_before
    assert "cnc.yaml" in c.app.state.rules.active.texts and c.app.state.rules.active.cnc is not None
    f = c.get("/api/rules/values/file?file=cnc.yaml").json()
    assert f["hidden"] is True and f["values"]
    v = next(x for x in f["values"] if not x["placeholder"])
    pv = c.post("/api/rules/values/preview", json={"file": "cnc.yaml", "edits": [edit(v["rule_id"], v["field"], v["value"])]}).json()
    assert pv["valid"], pv
    # nothing ticked: every process file is hidden, general files never
    assert put(c, []).status_code == 200
    assert sorted(f["file"] for f in ov(c)["files"] if f["hidden"]) == sorted(PROCESS_FILES)
    assert put(c, list(PROCESSES)).status_code == 200
    assert not any(f["hidden"] for f in ov(c)["files"])


def test_a_file_used_by_a_ready_design_is_not_hidden(tmp_path):
    c = make(tmp_path, auth="off")
    ready_design(c, "CNC-CLS-001")
    ready_design(c, "CNC-SET-001")
    with c.app.state.sm() as s:                                  # a design that is not READY does not count
        d = s.get(Design, ready_design(c, "VCS-WSP-001"))
        d.status = "FAILED"
        s.commit()
    assert put(c, ["printing_3d"]).status_code == 200
    fs = files(c)
    assert fs["cnc.yaml"]["process_off"] and not fs["cnc.yaml"]["hidden"] and fs["cnc.yaml"]["designs_using"] == 2
    assert fs["vacuum_casting.yaml"]["hidden"] and fs["vacuum_casting.yaml"]["designs_using"] == 0
    assert fs["epp.yaml"]["hidden"] and fs["moulding.yaml"]["hidden"]
    assert c.get("/api/rules/values/file?file=cnc.yaml").json()["designs_using"] == 2


def test_processes_in_stored_designs_are_information_only(tmp_path):
    c = make(tmp_path, auth="off")
    ready_design(c, None, process="print")
    ready_design(c, None, process="injection_moulded", kind="shell")
    ready_design(c, None, process="composite", kind="skin")
    p = c.get("/api/rules/values/processes").json()
    used = {x["key"]: x["designs"] for x in p["options"]}
    assert used == {"printing_3d": 1, "cnc": 0, "epp": 0, "injection_moulding": 1, "vacuum_casting": 0}
    assert p["chosen"] is False and not any(f["hidden"] for f in ov(c)["files"])     # never an automatic choice


def test_unknown_process_is_refused_and_audit_is_written(tmp_path):
    c = make(tmp_path, auth="off")
    r = put(c, ["cnc", "laser_sintering"])
    assert r.status_code == 422
    d = r.json()["detail"]
    assert d.startswith("RULE_PROCESS_UNKNOWN") and "laser_sintering" in d and "Hint:" in d
    assert ov(c)["processes"]["chosen"] is False                         # nothing stored
    assert put(c, ["cnc"], name="Owner").status_code == 200
    assert put(c, ["cnc", "epp"], name="Owner").status_code == 200
    ent = [e for e in c.get("/api/audit?entity_type=rule_settings").json()["entries"] if e["action"] == "rule_values.processes_set"]
    assert len(ent) == 2 and all(e["actor"] == "Owner" for e in ent)
    last = max(ent, key=lambda e: e["seq"])
    assert last["detail"]["from"] == ["cnc"] and last["detail"]["to"] == ["cnc", "epp"]
    first = min(ent, key=lambda e: e["seq"])
    assert first["detail"]["from"] is None
    assert c.get("/api/audit/verify").json()["ok"] is True
    p = ov(c)["processes"]
    assert p["updated_by"] == "Owner" and p["updated_at"]


def test_processes_need_edit_rules(signed_in):  # noqa: F811
    c, H = signed_in, signed_in.H
    assert c.put("/api/rules/values/processes", json={"processes": ["cnc"]}, headers=H["vic"]).status_code == 403
    r = c.put("/api/rules/values/processes", json={"processes": ["cnc"], "name": "Somebody"}, headers=H["ana"])
    assert r.status_code == 200 and r.json()["updated_by"] == "ana"
    assert c.get("/api/rules/values/processes", headers=H["vic"]).status_code == 200


# ------------------------------------------------------------------ one source for many values
def apply(c, edits, file="balance.yaml", **extra):
    return c.post("/api/rules/values/apply", json={"file": file, "edits": edits, **extra})


def test_source_all_confirms_many_values_each_recorded_separately(tmp_path):
    c = make(tmp_path, auth="off")
    vals = c.get("/api/rules/values/file?file=balance.yaml").json()["values"]
    edits = [{"rule_id": v["rule_id"], "field": v["field"], "value": v["value"], "expected": v["value"]} for v in vals[:4]]
    pv = c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": edits, "source_all": SRC}).json()
    assert pv["valid"] and all(e["source"] == SRC and e["unchanged"] for e in pv["edits"])
    r = apply(c, edits, source_all=SRC, name="Ana")
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["edits"]) == 4 and all(e["source"] == SRC for e in out["edits"])
    conf = confirmations(load_ruleset(c.cfg / "rules", c.cfg / "schemas").data["balance.yaml"])
    for v in vals[:4]:
        cf = conf[(v["rule_id"], v["field"])]
        assert cf["source"] == SRC and cf["entered_by"] == "Ana" and cf["change_id"] == out["change_id"] and cf["entered_at"]
    assert len(conf) == 4
    assert c.get("/api/rules/values/file?file=balance.yaml").json()["confirmed"] == 4
    assert len(c.get("/api/rules/values/changes?file=balance.yaml").json()) == 1          # ONE change


def test_per_edit_source_overrides_source_all(tmp_path):
    c = make(tmp_path, auth="off")
    own = "Drawing D-100 rev C, note 4"
    r = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", 24, source=own), edit("BAL-CG-001", "aft_limit_pct_mac", 35, source="")],
              source_all=SRC)
    assert r.status_code == 200, r.text
    by = {e["field"]: e["source"] for e in r.json()["edits"]}
    assert by == {"forward_limit_pct_mac": own, "aft_limit_pct_mac": SRC}


def test_no_source_and_no_source_all_is_refused(tmp_path):
    c = make(tmp_path, auth="off")
    before = balance_text(c)
    for extra in ({}, {"source_all": ""}, {"source_all": "  ab "}):
        r = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", 24, source=""), edit("BAL-CG-001", "aft_limit_pct_mac", 35)], **extra)
        assert r.status_code == 422
        iss = r.json()["detail"]["issues"]
        assert [i["code"] for i in iss] == ["RULE_VALUE_SOURCE_MISSING"] and iss[0]["field"] == "forward_limit_pct_mac" and iss[0]["hint"]
    assert balance_text(c) == before


def test_confirm_unchanged_value_keeps_its_number_as_written(tmp_path):
    c = make(tmp_path, auth="off")
    p = c.cfg / "rules" / "fitcheck.yaml"
    before = p.read_text()
    assert "  infill_pct: 10.0\n" in before
    old_id = c.get("/api/health").json()["ruleset_id"]
    # the page shows 10.0 as "10" and sends it back unchanged
    r = apply(c, [{"rule_id": "FIT-PRT-001", "field": "infill_pct", "value": "10", "expected": "10", "source": SRC}], file="fitcheck.yaml")
    assert r.status_code == 200, r.text
    after = p.read_text()
    assert "  infill_pct: 10.0\n" in after                                   # number token not rewritten
    assert "file_version: 0.1.1" in after and "value_confirmations:" in after
    f = c.get("/api/rules/values/file?file=fitcheck.yaml").json()
    row = next(v for v in f["values"] if v["rule_id"] == "FIT-PRT-001" and v["field"] == "infill_pct")
    assert row["confirmed"]["source"] == SRC and f["confirmed"] == 1
    assert c.get("/api/health").json()["ruleset_id"] != old_id               # the confirmation is part of the file, so the id changes
    # a PLACEHOLDER slot cannot be "confirmed unchanged": it has no number yet
    bal = c.get("/api/rules/values/file?file=connectors.yaml").json()["values"]
    ph = next(v for v in bal if v["placeholder"])
    r = apply(c, [{"rule_id": ph["rule_id"], "field": ph["field"], "value": "PLACEHOLDER", "source": SRC}], file="connectors.yaml")
    assert r.status_code == 422 and r.json()["detail"]["issues"][0]["code"] == "RULE_VALUE_NOT_NUMBER"


def test_mixed_change_and_unchanged_in_one_apply(tmp_path):
    c = make(tmp_path, auth="off")
    r = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", 24, source=""), edit("BAL-CG-001", "aft_limit_pct_mac", 35, source="")],
              source_all=SRC)
    assert r.status_code == 200
    text = balance_text(c)
    assert "forward_limit_pct_mac: 24" in text
    ed = {e["field"]: e["unchanged"] for e in r.json()["edits"]}
    vals = {v["field"]: v for v in c.get("/api/rules/values/file?file=balance.yaml").json()["values"]}
    assert ed["forward_limit_pct_mac"] is False and vals["forward_limit_pct_mac"]["confirmed"] and vals["aft_limit_pct_mac"]["confirmed"]
    assert ed["aft_limit_pct_mac"] is (vals["aft_limit_pct_mac"]["value"] == 35)
