"""Fill in real rule values (one person, no approval step): value catalogue, validation (same as the loader), Apply writes the
file (version bump, per-value source / who / date, audit) in every auth mode, RELEASED only when every value is confirmed, the
rule set id changes. Every test works on a temp copy of config/; the repository's rule files are never modified (checked)."""
import hashlib
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.rules.loader import load_ruleset, read_texts
from dronecad.rules.values import catalogue, confirmations, is_confirmed, number_token, rewrite, same_value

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
def signed_in(tmp_path):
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


def test_same_value_compares_numbers_sent_as_text():
    # the page sends the value it showed as text ("25"); the file holds the number 25
    assert same_value(25, "25") and same_value("25", 25) and same_value(25.0, " 25 ") and same_value(25, 25.0)
    assert not same_value(25, "24") and not same_value(25, "abc") and not same_value("PLACEHOLDER", 0)
    assert same_value("PLACEHOLDER", "PLACEHOLDER")


def test_rewrite_keeps_comments_and_unconfirms_hand_edits():
    t = read_texts(CONFIG / "rules")["balance.yaml"]
    conf = {"rule": "BAL-CG-001", "field": "forward_limit_pct_mac", "value": "24.5", "unit": "% MAC", "source": SRC,
            "entered_by": "ana", "entered_at": "2026-12-09T10:00:00+00:00", "change_id": "RVC-1"}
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
def apply(c, edits, headers=None, **extra):
    return c.post("/api/rules/values/apply", json={"file": "balance.yaml", "edits": edits, **extra}, headers=headers or {})


def test_invalid_values_are_refused_and_nothing_is_written(tmp_path):
    c = make(tmp_path, auth="off")
    before = balance_text(c)
    pv = lambda e: c.post("/api/rules/values/preview", json={"file": "balance.yaml", "edits": [e]}).json()
    r = pv(edit("BAL-CG-001", "forward_limit_pct_mac", "abc"))
    assert not r["valid"] and r["issues"][0]["code"] == "RULE_VALUE_NOT_NUMBER" and r["issues"][0]["hint"]
    assert pv(edit("BAL-CG-001", "forward_limit_pct_mac", 24, source=""))["issues"][0]["code"] == "RULE_VALUE_SOURCE_MISSING"
    r = pv(edit("BAL-CG-001", "forward_limit_pct_mac", 500))
    assert not r["valid"] and r["issues"][0]["code"] == "RULE_SCHEMA_INVALID" and "BAL-CG-001" in r["issues"][0]["message"]
    r = pv(edit("BAL-CG-001", "forward_limit_pct_mac", 40))
    assert not r["valid"] and r["issues"][0]["code"] == "RULE_MODEL_INVALID"          # forward limit behind the aft limit
    for bad, code in ((500, "RULE_SCHEMA_INVALID"), (40, "RULE_MODEL_INVALID"), ("abc", "RULE_VALUE_NOT_NUMBER")):
        a = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", bad)])
        assert a.status_code == 422 and a.json()["detail"]["code"] == "RULE_VALUES_INVALID" and a.json()["detail"]["issues"][0]["code"] == code
    a = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", 24, source="")])
    assert a.status_code == 422 and a.json()["detail"]["issues"][0]["code"] == "RULE_VALUE_SOURCE_MISSING"
    assert balance_text(c) == before and c.get("/api/rules/values/changes").json() == []       # nothing written, nothing recorded
    ok = pv(edit("BAL-CG-001", "forward_limit_pct_mac", 24))
    assert ok["valid"] and ok["rule_changes"][0]["rule_id"] == "BAL-CG-001" and ok["affected_parts"]["method"] == "trace"


def test_apply_works_with_auth_off_and_records_source_who_date(tmp_path):
    c = make(tmp_path, auth="off")
    old_id = c.get("/api/health").json()["ruleset_id"]
    r = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", "24.5", ) | {"expected": "25"}, edit("BAL-MASS-001", "max_total_mass_g", 12000)],
              reason="first real CG envelope", name="Ana Engineer")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "APPLIED" and out["from_ruleset_id"] == old_id and out["ruleset_id"] != old_id and out["author"] == "Ana Engineer"
    assert c.get("/api/health").json()["ruleset_id"] == out["ruleset_id"]            # designs generated now record the new set
    text = balance_text(c)
    assert "forward_limit_pct_mac: 24.5" in text and "max_total_mass_g: 12000" in text and "file_version: 0.1.1" in text
    assert text.startswith("# PLACEHOLDER EXAMPLE VALUES")                            # comments kept; still PLACEHOLDER until released
    rs = load_ruleset(c.cfg / "rules", c.cfg / "schemas")                              # the written file loads like any other
    conf = confirmations(rs.data["balance.yaml"])[("BAL-CG-001", "forward_limit_pct_mac")]
    assert conf["source"] == SRC and conf["entered_by"] == "Ana Engineer" and conf["change_id"] == out["change_id"] and conf["entered_at"]
    assert rs.ruleset_id == out["ruleset_id"]
    assert c.app.state.rules.get_snapshot(old_id).ruleset_id == old_id                # the old set stays reproducible
    audit = c.get("/api/audit?entity_type=rule_file&entity_id=balance.yaml").json()["entries"]
    applied = next(e for e in audit if e["action"] == "rule_values.applied")
    assert applied["actor"] == "Ana Engineer" and applied["detail"]["to_ruleset_id"] == out["ruleset_id"] and applied["detail"]["to_file_version"] == "0.1.1"
    f = c.get("/api/rules/values/file?file=balance.yaml").json()
    assert f["confirmed"] == 2 and f["total"] == 9 and f["file_version"] == "0.1.1"
    row = next(v for v in f["values"] if v["field"] == "forward_limit_pct_mac")
    assert row["confirmed"]["entered_by"] == "Ana Engineer" and row["unit"] == "% MAC"
    anon = apply(c, [edit("BAL-TGT-001", "default_tolerance_mm", 12)]).json()     # no name typed
    assert anon["author"] == "not named (authentication off)"


def test_apply_works_in_desktop_local_mode(tmp_path):
    c = make(tmp_path, auth="local")
    r = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", 24)])
    assert r.status_code == 200, r.text
    assert r.json()["author"] == "Desktop owner"
    assert "forward_limit_pct_mac: 24" in balance_text(c) and 'entered_by: "Desktop owner"' in balance_text(c)


def test_signed_in_user_is_recorded_and_viewer_refused(signed_in):
    c, H = signed_in, signed_in.H
    r = apply(c, [edit("BAL-CG-001", "forward_limit_pct_mac", 24)], headers=H["ana"], name="Somebody Else")
    assert r.status_code == 200 and r.json()["author"] == "ana"                       # a typed name never overrides a signed-in user
    assert apply(c, [edit("BAL-CG-001", "aft_limit_pct_mac", 36)], headers=H["vic"]).status_code == 403


def test_released_only_when_every_value_is_confirmed(tmp_path):
    c = make(tmp_path, auth="off")
    r = c.post("/api/rules/values/release", json={"file": "balance.yaml"})
    assert r.status_code == 409 and r.json()["detail"].startswith("RULE_VALUES_NOT_ALL_CONFIRMED")
    assert "status: PLACEHOLDER" in balance_text(c)
    vals = c.get("/api/rules/values/file?file=balance.yaml").json()["values"]
    assert apply(c, [edit(v["rule_id"], v["field"], v["value"]) for v in vals[:-1]]).status_code == 200   # all but one
    assert c.post("/api/rules/values/release", json={"file": "balance.yaml"}).status_code == 409
    assert apply(c, [edit(vals[-1]["rule_id"], vals[-1]["field"], vals[-1]["value"])]).status_code == 200
    before = c.get("/api/health").json()["ruleset_id"]
    done = c.post("/api/rules/values/release", json={"file": "balance.yaml", "reason": "all values sourced"})
    assert done.status_code == 200 and done.json()["ruleset_id"] != before
    text = balance_text(c)
    assert "status: RELEASED" in text and "file_version: 1.0.0" in text and text.startswith("# RELEASED RULE VALUES")
    assert "balance.yaml" not in c.get("/api/rules/active").json()["placeholder_files"]
    assert next(f for f in c.get("/api/rules/values").json()["files"] if f["file"] == "balance.yaml")["status"] == "RELEASED"
    assert any(e["action"] == "rule_file.released" for e in c.get("/api/audit?entity_type=rule_file").json()["entries"])
    hand = c.cfg / "rules" / "balance.yaml"                                           # an edit later by hand un-confirms that value
    rules = c.app.state.rules
    rules.apply_direct("balance.yaml", hand.read_text().replace("default_tolerance_mm: 15", "default_tolerance_mm: 14"), "root")
    assert c.get("/api/rules/values/file?file=balance.yaml").json()["confirmed"] == 8


def test_stale_value_is_refused(tmp_path):
    c = make(tmp_path, auth="off")
    p = c.cfg / "rules" / "balance.yaml"
    c.app.state.rules.apply_direct("balance.yaml", p.read_text().replace("default_tolerance_mm: 15", "default_tolerance_mm: 14"), "someone")
    r = apply(c, [edit("BAL-TGT-001", "default_tolerance_mm", 12) | {"expected": 15}])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "RULE_VALUES_STALE"
    assert "default_tolerance_mm: 14" in p.read_text()


def test_overview_and_unknown_file(tmp_path):
    c = make(tmp_path, auth="off")
    ov = c.get("/api/rules/values").json()
    assert ov["you"]["name_field"] is True and ov["totals"]["values"] > 2000 and all(f["status"] == "PLACEHOLDER" for f in ov["files"])
    assert c.get("/api/rules/values/file?file=nope.yaml").status_code == 404
