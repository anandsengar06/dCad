"""Fill in real rule values: value catalogue, validation (same as the loader), proposal -> second-person approval -> file
written (version bump, per-value source / approver / date, audit), RELEASED only when every value is confirmed, the rule set
id changes. Every test works on a temp copy of config/; the repository's rule files are never modified (checked)."""
import hashlib
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.rules.loader import load_ruleset, read_texts
from dronecad.rules.values import catalogue, confirmations, is_confirmed, number_token, rewrite

from conftest import CONFIG

PW = "correct horse battery"
SRC = "CG test report TR-12 rev B, table 3"
REPO_HASH = hashlib.sha256((CONFIG / "rules" / "balance.yaml").read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def repo_untouched():
    yield
    assert hashlib.sha256((CONFIG / "rules" / "balance.yaml").read_bytes()).hexdigest() == REPO_HASH


def make(tmp_path, auth="on"):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/t.db", auth=auth)
    c = TestClient(create_app(st))
    c.cfg = cfg
    return c


@pytest.fixture()
def env(tmp_path):
    c = make(tmp_path)
    root = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW}).json()["token"]
    c.cookies.clear()
    H = {"root": {"Authorization": f"Bearer {root}"}}
    for name, role in (("ana", "rule_admin"), ("ben", "rule_admin"), ("vic", "viewer")):
        assert c.post("/api/users", json={"username": name, "display_name": name.title(), "role": role, "password": PW}, headers=H["root"]).status_code == 201
        H[name] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": name, "password": PW}).json()["token"]}
        c.cookies.clear()
    c.H = H
    return c


def edit(rule_id, field, value, source=SRC):
    return {"rule_id": rule_id, "field": field, "value": value, "source": source}


def balance_text(c):
    return (c.cfg / "rules" / "balance.yaml").read_text()


# ------------------------------------------------------------------ pure functions
def test_catalogue_lists_every_value_with_a_unit():
    texts = read_texts(CONFIG / "rules")
    vals = catalogue("balance.yaml", texts["balance.yaml"])
    assert [(v.rule_id, v.field, v.unit) for v in vals][:3] == [("BAL-CG-001", "forward_limit_pct_mac", "% MAC"),
                                                                ("BAL-CG-001", "aft_limit_pct_mac", "% MAC"), ("BAL-CG-001", "warn_margin_pct_mac", "% MAC")]
    assert len(vals) == 9 and all(v.unit_suffix for v in vals)
    con = catalogue("connectors.yaml", texts["connectors.yaml"])
    assert any(v.field == "housing_mm[2]" and v.value == "PLACEHOLDER" and v.unit == "mm" for v in con)   # PLACEHOLDER slots count
    for rel, txt in texts.items():                                       # every value of every shipped file has a unit
        assert all(v.unit_suffix for v in catalogue(rel, txt)), rel


def test_number_tokens_are_plain_numbers():
    assert [number_token(x) for x in ("27", "+3", "1e-5", "1.50", "-.5", 2.0)] == ["27", "3", "0.00001", "1.5", "-0.5", "2.0"]
    for bad in ("abc", "1,5", "", "nan", "1e400x", True):
        with pytest.raises(Exception):
            number_token(bad)


def test_rewrite_keeps_comments_and_unconfirms_hand_edits():
    t = read_texts(CONFIG / "rules")["balance.yaml"]
    conf = {"rule": "BAL-CG-001", "field": "forward_limit_pct_mac", "value": "24.5", "unit": "% MAC", "source": SRC,
            "proposed_by": "ana", "approved_by": "ben", "approved_at": "2026-12-09T10:00:00+00:00", "change_id": "RVC-1"}
    new = rewrite("balance.yaml", t, [("BAL-CG-001", "forward_limit_pct_mac", "24.5")], [conf], file_version="0.1.1")
    assert [l for l in t.splitlines() if l.startswith("#")] == [l for l in new.splitlines() if l.startswith("#")]
    v = next(x for x in catalogue("balance.yaml", new) if x.field == "forward_limit_pct_mac")
    from dronecad.rules.yamlio import parse
    data = parse(new)[0]
    assert v.value == 24.5 and is_confirmed(v, confirmations(data))
    hand = new.replace("forward_limit_pct_mac: 24.5", "forward_limit_pct_mac: 26")
    v2 = next(x for x in catalogue("balance.yaml", hand) if x.field == "forward_limit_pct_mac")
    assert is_confirmed(v2, confirmations(parse(hand)[0])) is None   # someone changed the number by hand: no longer confirmed


# ------------------------------------------------------------------ API
def test_invalid_values_are_refused_with_code_message_hint(env):
    c, H = env, env.H
    before = balance_text(c)
    r = c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", "abc")]}, headers=H["ana"]).json()
    assert not r["valid"] and r["issues"][0]["code"] == "RULE_VALUE_NOT_NUMBER" and r["issues"][0]["hint"]
    r = c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 24, source="")]}, headers=H["ana"]).json()
    assert r["issues"][0]["code"] == "RULE_VALUE_SOURCE_MISSING"
    r = c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 500)]}, headers=H["ana"]).json()
    assert not r["valid"] and r["issues"][0]["code"] == "RULE_SCHEMA_INVALID" and "BAL-CG-001" in r["issues"][0]["message"]
    r = c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 40)]}, headers=H["ana"]).json()
    assert not r["valid"] and r["issues"][0]["code"] == "RULE_MODEL_INVALID"          # forward limit behind the aft limit
    s = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 500)]}, headers=H["ana"])
    assert s.status_code == 422 and s.json()["detail"]["code"] == "RULE_VALUES_INVALID" and s.json()["detail"]["issues"]
    assert c.get("/api/rules/values/changes", headers=H["ana"]).json() == []           # nothing stored
    assert balance_text(c) == before
    ok = c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 24)]}, headers=H["ana"]).json()
    assert ok["valid"] and ok["rule_changes"][0]["rule_id"] == "BAL-CG-001" and ok["affected_parts"]["method"] == "trace"
    assert c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 24)]}, headers=H["vic"]).status_code == 403


def test_author_cannot_approve_own_change(env):
    c, H = env, env.H
    ch = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit("BAL-MASS-001", "max_total_mass_g", 12000)]}, headers=H["ana"])
    assert ch.status_code == 201, ch.text
    cid = ch.json()["id"]
    assert ch.json()["you_can"]["approve"]["allowed"] is False
    r = c.post(f"/api/rules/values/changes/{cid}/approve", json={}, headers=H["ana"])
    assert r.status_code == 403 and r.json()["detail"].startswith("SEPARATION_OF_DUTIES")
    assert "max_total_mass_g: 5000" in balance_text(c)                              # nothing written
    dup = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit("BAL-MASS-001", "max_total_mass_g", 11000)]}, headers=H["ben"])
    assert dup.status_code == 422 and dup.json()["detail"]["issues"][0]["code"] == "RULE_VALUE_ALREADY_PENDING"
    audit = c.get("/api/audit?entity_type=rule_file", headers=H["root"]).json()["entries"]
    assert any(e["action"] == "rule_values.refused" and e["actor"] == "ana" for e in audit)
    rj = c.post(f"/api/rules/values/changes/{cid}/reject", json={"comment": "wrong unit"}, headers=H["ana"])
    assert rj.status_code == 403
    assert c.post(f"/api/rules/values/changes/{cid}/withdraw", json={}, headers=H["ana"]).json()["status"] == "WITHDRAWN"


def test_approval_writes_file_bumps_version_records_source_and_audits(env):
    c, H = env, env.H
    old_id = c.get("/api/health").json()["ruleset_id"]
    ch = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "reason": "first real CG envelope",
                                                   "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", "24.5"), edit("BAL-MASS-001", "max_total_mass_g", 12000)]},
                headers=H["ana"]).json()
    r = c.post(f"/api/rules/values/changes/{ch['id']}/approve", json={"comment": "checked against TR-12"}, headers=H["ben"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "APPLIED" and out["from_ruleset_id"] == old_id and out["ruleset_id"] != old_id
    assert c.get("/api/health").json()["ruleset_id"] == out["ruleset_id"]            # designs generated now record the new set
    text = balance_text(c)
    assert "forward_limit_pct_mac: 24.5" in text and "max_total_mass_g: 12000" in text and "file_version: 0.1.1" in text
    assert text.startswith("# PLACEHOLDER EXAMPLE VALUES")                            # comments kept; still PLACEHOLDER until released
    rs = load_ruleset(c.cfg / "rules", c.cfg / "schemas")                              # the written file loads like any other
    conf = confirmations(rs.data["balance.yaml"])[("BAL-CG-001", "forward_limit_pct_mac")]
    assert conf["source"] == SRC and conf["proposed_by"] == "ana" and conf["approved_by"] == "ben" and conf["change_id"] == f"RVC-{ch['id']}"
    assert rs.ruleset_id == out["ruleset_id"]
    assert c.app.state.rules.get_snapshot(old_id).ruleset_id == old_id                # the old set stays reproducible
    audit = c.get("/api/audit?entity_type=rule_file&entity_id=balance.yaml", headers=H["root"]).json()["entries"]
    applied = next(e for e in audit if e["action"] == "rule_values.applied")
    assert applied["actor"] == "ben" and applied["detail"]["to_ruleset_id"] == out["ruleset_id"] and applied["detail"]["to_file_version"] == "0.1.1"
    f = c.get("/api/rules/values/file?file=balance.yaml", headers=H["vic"]).json()
    assert f["confirmed"] == 2 and f["total"] == 9 and f["file_version"] == "0.1.1"
    row = next(v for v in f["values"] if v["field"] == "forward_limit_pct_mac")
    assert row["confirmed"]["approved_by"] == "ben" and row["unit"] == "% MAC"


def test_released_only_when_every_value_is_confirmed(env):
    c, H = env, env.H
    r = c.post("/api/rules/values/release", json={"file": "balance.yaml"}, headers=H["ana"])
    assert r.status_code == 409 and r.json()["detail"].startswith("RULE_VALUES_NOT_ALL_CONFIRMED")
    vals = c.get("/api/rules/values/file?file=balance.yaml", headers=H["ana"]).json()["values"]
    assert not c.get("/api/rules/values/file?file=balance.yaml", headers=H["ana"]).json()["release"]["allowed"]
    ch = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit(v["rule_id"], v["field"], v["value"]) for v in vals]},
                headers=H["ana"]).json()                                              # same numbers, now each with a source
    assert c.post(f"/api/rules/values/changes/{ch['id']}/approve", json={}, headers=H["ben"]).status_code == 200
    rel = c.post("/api/rules/values/release", json={"file": "balance.yaml", "reason": "all values sourced"}, headers=H["ana"])
    assert rel.status_code == 201, rel.text
    assert c.post(f"/api/rules/values/changes/{rel.json()['id']}/approve", json={}, headers=H["ana"]).status_code == 403
    before = c.get("/api/health").json()["ruleset_id"]
    done = c.post(f"/api/rules/values/changes/{rel.json()['id']}/approve", json={}, headers=H["ben"])
    assert done.status_code == 200 and done.json()["ruleset_id"] != before
    text = balance_text(c)
    assert "status: RELEASED" in text and "file_version: 1.0.0" in text and text.startswith("# RELEASED RULE VALUES")
    assert "balance.yaml" not in c.get("/api/rules/active", headers=H["vic"]).json()["placeholder_files"]
    ov = c.get("/api/rules/values", headers=H["vic"]).json()
    assert next(f for f in ov["files"] if f["file"] == "balance.yaml")["status"] == "RELEASED"
    assert any(e["action"] == "rule_file.released" for e in c.get("/api/audit?entity_type=rule_file", headers=H["root"]).json()["entries"])


def test_stale_change_is_refused(env):
    c, H = env, env.H
    a = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit("BAL-TGT-001", "default_tolerance_mm", 12)]}, headers=H["ana"]).json()
    p = c.cfg / "rules" / "balance.yaml"                                               # someone edits the file through another route
    rules = c.app.state.rules
    prop = rules.propose("balance.yaml", p.read_text().replace("default_tolerance_mm: 15", "default_tolerance_mm: 14"), author="root")
    rules.approve(prop.proposal_id, "ben")
    rules.activate(prop.proposal_id)
    r = c.post(f"/api/rules/values/changes/{a['id']}/approve", json={}, headers=H["ben"])
    assert r.status_code == 409 and r.json()["detail"].startswith("RULE_VALUES_STALE")
    assert "default_tolerance_mm: 14" in p.read_text()


def test_auth_off_previews_but_refuses_changes(tmp_path):
    c = make(tmp_path, auth="off")
    assert c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 24)]}).json()["valid"]
    r = c.post("/api/rules/values/changes", json={"file": "balance.yaml", "edits": [edit("BAL-CG-001", "forward_limit_pct_mac", 24)]})
    assert r.status_code == 403 and r.json()["detail"].startswith("RULE_VALUES_NEED_IDENTITY")
    ov = c.get("/api/rules/values").json()
    assert ov["you"]["can_submit"] is False and "RULE_VALUES_NEED_IDENTITY" in ov["you"]["reason"]
    assert ov["totals"]["values"] > 2000 and all(f["status"] == "PLACEHOLDER" for f in ov["files"])
    assert c.get("/api/rules/values/file?file=nope.yaml").status_code == 404
