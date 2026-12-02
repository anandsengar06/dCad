"""Material library (roadmap item 7): import validation (CSV / YAML, row-level errors), the proposals store that never touches
materials.yaml, release / revoke by the engineer role (auth on / off / local), per-body assignment on a small sample assembly
(mass and process choice change, MAT-IMP findings, audit entries) and unchanged results when nothing is assigned."""
import hashlib
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.materials.library import parse_library
from dronecad.rules import load_ruleset

from conftest import CONFIG
from test_assembly_import import make_step

GOOD_CSV = (b"id,name,family,density_kg_m3,thickness_min_mm,allowable_tensile_mpa,mass_allowance_pct,shrinkage_pct,processes,requires_hardened_nozzle\n"
            b"abs_x1,ABS test grade,ABS,1040,1.2,40,2,0.6,print;sheet,false\n"
            b"epp_x2,EPP test grade,EPP,45,,,,,foam,\n")
GOOD_YAML = b"""materials:
  - {id: abs_x1, name: ABS test grade, family: ABS, density_kg_m3: 1040, thickness_min_mm: 1.2, allowable_tensile_mpa: 40,
     mass_allowance_pct: 2, shrinkage_pct: 0.6, processes: [print, sheet], requires_hardened_nozzle: false}
  - {id: epp_x2, name: EPP test grade, family: EPP, density_kg_m3: 45, processes: [foam]}
"""
NOTE = "datasheet TEST-1 (placeholder numbers for the test)"


def parse(name, data, rule_ids=("abs", "epo_30")):
    return parse_library(name, data, max_rows=500, max_chars=400000, existing_rule_ids=set(rule_ids))


def mk(tmp_path, auth="off", mutate=None, **kw):
    cfg = tmp_path / "config"
    if not cfg.exists():
        shutil.copytree(CONFIG, cfg)
        if mutate:
            mutate(cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth=auth, **kw)
    return TestClient(create_app(st))


def imp(c, data=GOOD_CSV, name="m.csv", by="importer", note=NOTE, headers=None, **form):
    return c.post("/api/materials/import", files={"file": (name, data)}, data={"source_note": note, "imported_by": by, **{k: str(v) for k, v in form.items()}}, headers=headers)


def audit(c, action):
    return [e for e in c.get("/api/audit?limit=500").json()["entries"] if e["action"] == action]


# ---------------------------------------------------------------- parsing and validation (pure)
def test_good_csv_and_yaml_give_the_same_entries():
    a, b = parse("m.csv", GOOD_CSV), parse("m.yaml", GOOD_YAML)
    assert a.ok and b.ok, ([e.to_dict() for e in a.errors], [e.to_dict() for e in b.errors])
    assert a.entries == b.entries
    e = {x["id"]: x for x in a.entries}
    assert e["abs_x1"]["family"] == "polymer" and e["abs_x1"]["family_label"] == "ABS" and e["abs_x1"]["density_kg_m3"] == 1040.0
    assert e["abs_x1"]["shrink_pct"] == 0.6 and e["abs_x1"]["processes"] == ["print", "sheet"] and e["abs_x1"]["requires_hardened_nozzle"] is False
    assert e["epp_x2"]["family"] == "foam" and "mass_allowance_pct" not in e["epp_x2"] and "allowable_tensile_mpa" not in e["epp_x2"]   # absent stays absent
    assert {"column": "shrinkage_pct", "used_as": "shrink_pct"} in a.aliases_applied
    assert parse("m.csv", GOOD_CSV).sha256 == a.sha256 and parse("m.csv", GOOD_CSV).entries == a.entries     # deterministic


def test_every_bad_row_is_reported_with_code_message_and_row():
    bad = (b"id,name,family,density_kg_m3,mass_allowance_pct,thickness_min_mm,thickness_max_mm\n"
           b"Bad Id,x,abs,1000,,,\n"                      # 2: bad id
           b"nan_d,x,abs,abc,,,\n"                         # 3: not a number
           b"low_d,x,abs,2,,,\n"                           # 4: density below the schema minimum (5)
           b"alw,x,abs,1000,80,,\n"                        # 5: allowance above 50
           b"fam,x,unobtainium,1000,,,\n"                  # 6: unknown family
           b"thk,x,abs,1000,,5,2\n"                        # 7: min > max
           b"abs,x,abs,1000,,,\n"                          # 8: clashes with the company rule file
           b"dup,x,abs,1000,,,\n"
           b"dup,y,abs,1000,,,\n"                          # 10: duplicate id
           b"comma,x,abs,\"1,5\",,,\n"                     # 11: decimal comma
           b"ok_row,x,abs,1000,,,\n")
    r = parse("m.csv", bad)
    assert not r.ok and r.entries == []                    # all or nothing
    by = {(e.row, e.code) for e in r.errors}
    assert {(1, "MAT_BAD_ID"), (2, "MAT_BAD_NUMBER"), (3, "MAT_OUT_OF_RANGE"), (4, "MAT_OUT_OF_RANGE"), (5, "MAT_FAMILY_UNKNOWN"), (6, "MAT_BAD_VALUE"),
            (7, "MAT_ID_CLASH_RULES"), (9, "MAT_DUPLICATE_ID"), (10, "MAT_BAD_NUMBER")} <= by, sorted(by)
    for e in r.errors:
        assert e.code and e.message and e.row >= 1 and e.line == e.row + 1
    assert any("decimal comma" in e.message for e in r.errors)
    assert not any(e.id == "ok_row" for e in r.errors)


def test_header_errors_unknown_unit_column_and_missing_required():
    r = parse("m.csv", b"id,name,family,density_g_cm3,weird\nx,y,abs,1.04,3\n")
    codes = {(e.code, e.field) for e in r.errors}
    assert ("MAT_UNKNOWN_COLUMN", "density_g_cm3") in codes and ("MAT_UNKNOWN_COLUMN", "weird") in codes and ("MAT_MISSING_COLUMN", "density_kg_m3") in codes
    assert any("unit suffix" in e.message for e in r.errors if e.field == "weird")
    assert all(e.hint for e in r.errors)


def test_yaml_errors_and_limits():
    assert parse("m.yaml", b"materials: [").errors[0].code == "MAT_PARSE_ERROR"
    assert parse("m.yaml", b"materials: []").errors[0].code == "MAT_FILE_EMPTY"
    assert parse("m.csv", b"").errors[0].code == "MAT_FILE_EMPTY"
    assert parse("m.csv", b"\xff\xfe\x00").errors[0].code == "MAT_PARSE_ERROR"
    assert parse_library("m.csv", GOOD_CSV, max_rows=1, max_chars=400000, existing_rule_ids=set()).errors[0].code == "MAT_TOO_MANY_ROWS"
    assert parse_library("m.csv", GOOD_CSV, max_rows=10, max_chars=50, existing_rule_ids=set()).errors[0].code == "MAT_FILE_TOO_LARGE"
    assert parse("m.txt", b"nothing here").errors[0].code == "MAT_FORMAT_UNKNOWN"
    y = parse("m.yaml", b"materials:\n  - {id: a1, name: A, family: ABS, density_kg_m3: 1000, tensile_strength: 5}\n")
    assert y.errors[0].code == "MAT_UNKNOWN_COLUMN" and y.errors[0].field == "tensile_strength"


# ---------------------------------------------------------------- import API, proposals store, audit
def test_import_stores_unverified_proposals_and_never_touches_the_rule_file(tmp_path):
    c = mk(tmp_path)
    rules_file = tmp_path / "config" / "rules" / "materials.yaml"
    before = hashlib.sha256(rules_file.read_bytes()).hexdigest()
    rs_id = c.get("/api/rules/active").json()["ruleset_id"]
    r = imp(c)
    assert r.status_code == 201, r.text
    assert r.json()["new"] == ["abs_x1", "epp_x2"] and r.json()["replaced"] == []
    lib = c.get("/api/materials").json()
    assert [m["id"] for m in lib["library"]] == ["abs_x1", "epp_x2"]
    m = lib["library"][0]
    assert m["status"] == "proposed" and m["verified"] is False and m["released"] is False and m["imported_by"] == "importer"
    assert m["source_note"] == NOTE and m["source_file"] == "m.csv" and len(m["source_sha256"]) == 64 and m["data"]["family_label"] == "ABS"
    assert hashlib.sha256(rules_file.read_bytes()).hexdigest() == before                 # the company's file is untouched
    assert c.get("/api/rules/active").json()["ruleset_id"] == rs_id                      # ... and so is the active rule set
    assert "abs_x1" not in {x["id"] for x in c.get("/api/rules/active").json()["materials"]}
    e = audit(c, "material.imported")
    assert len(e) == 1 and e[0]["actor"] == "importer"
    assert e[0]["detail"]["new"] == ["abs_x1", "epp_x2"] and e[0]["detail"]["source_note"] == NOTE and e[0]["detail"]["rule_id"] == "MAT-IMP-003"
    assert c.get("/api/audit/verify").json()["ok"]


def test_import_refusals_are_422_with_code_message_hint_and_store_nothing(tmp_path):
    c = mk(tmp_path)
    bad = b"id,name,family,density_kg_m3\nabs,x,abs,1000\nok1,x,abs,1000\nok2,x,abs,zzz\n"
    r = imp(c, bad)
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "MATERIAL_IMPORT_INVALID" and d["message"] and d["hint"]
    assert {e["code"] for e in d["errors"]} == {"MAT_ID_CLASH_RULES", "MAT_BAD_NUMBER"} and all(e["row"] >= 1 and e["hint"] for e in d["errors"])
    assert c.get("/api/materials").json()["library"] == []                              # all or nothing: ok1 was not stored
    rej = audit(c, "material.import_rejected")
    assert len(rej) == 1 and rej[0]["detail"]["codes"] == ["MAT_BAD_NUMBER", "MAT_ID_CLASH_RULES"]
    short = imp(c, GOOD_CSV, note="x")
    assert short.status_code == 422 and short.json()["detail"].startswith("MAT_SOURCE_NOTE_MISSING:") and "Hint:" in short.json()["detail"]
    assert imp(c, GOOD_CSV, by="").status_code == 422
    assert c.get("/api/materials").json()["library"] == []
    dry = imp(c, dry_run="true")
    assert dry.status_code == 200 and dry.json()["dry_run"] is True and len(dry.json()["entries"]) == 2
    assert c.get("/api/materials").json()["library"] == [] and not audit(c, "material.imported")


def test_reimport_replaces_unreleased_but_never_a_released_entry(tmp_path):
    c = mk(tmp_path)
    assert imp(c).status_code == 201
    r2 = imp(c, GOOD_CSV.replace(b"1040", b"1050"))
    assert r2.status_code == 201 and r2.json()["replaced"] == ["abs_x1", "epp_x2"]
    m = {x["id"]: x for x in c.get("/api/materials").json()["library"]}
    assert m["abs_x1"]["revision"] == 2 and m["abs_x1"]["data"]["density_kg_m3"] == 1050.0
    assert c.post("/api/materials/abs_x1/release", json={"released_by": "eng", "note": "checked against datasheet"}).status_code == 200
    r3 = imp(c, GOOD_CSV.replace(b"1040", b"1060"))
    assert r3.status_code == 422 and [e["code"] for e in r3.json()["detail"]["errors"]] == ["MAT_ALREADY_RELEASED"]
    assert {x["id"]: x for x in c.get("/api/materials").json()["library"]}["abs_x1"]["data"]["density_kg_m3"] == 1050.0


def test_release_revoke_discard_flow_and_notes(tmp_path):
    c = mk(tmp_path)
    imp(c)
    assert c.post("/api/materials/nope/release", json={"released_by": "e", "note": "checked against datasheet"}).status_code == 404
    short = c.post("/api/materials/abs_x1/release", json={"released_by": "e", "note": "ok"})
    assert short.status_code == 422 and short.json()["detail"].startswith("MAT_RELEASE_NOTE_MISSING:")
    r = c.post("/api/materials/abs_x1/release", json={"released_by": "eng", "note": "checked against datasheet TEST-1"})
    m = r.json()
    assert r.status_code == 200 and m["status"] == "released" and m["verified"] is True and m["released_by"] == "eng" and m["released_fingerprint"] == m["fingerprint"]
    assert c.post("/api/materials/abs_x1/release", json={"released_by": "eng", "note": "again again again"}).json()["detail"].startswith("MAT_ALREADY_RELEASED:")
    assert c.post("/api/materials/epp_x2/revoke", json={"revoked_by": "eng", "note": "not released at all"}).status_code == 409
    rv = c.post("/api/materials/abs_x1/revoke", json={"revoked_by": "eng", "note": "datasheet superseded"})
    assert rv.status_code == 200 and rv.json()["status"] == "revoked" and rv.json()["verified"] is False
    assert c.post("/api/materials/epp_x2/discard", json={"discarded_by": "eng"}).json() == {"discarded": "epp_x2"}
    assert [m["id"] for m in c.get("/api/materials").json()["library"]] == ["abs_x1"]
    acts = [e["action"] for e in c.get("/api/audit?limit=500").json()["entries"]]
    assert {"material.imported", "material.released", "material.revoked", "material.discarded"} <= set(acts)
    rel = audit(c, "material.released")[0]
    assert rel["from_state"] == "proposed" and rel["to_state"] == "released" and rel["detail"]["values"]["density_kg_m3"] == 1040.0


def test_releaser_may_be_importer_policy_is_a_rule(tmp_path):
    def strict(cfg):
        f = cfg / "rules" / "material_import.yaml"
        f.write_text(f.read_text().replace("releaser_may_be_importer: true", "releaser_may_be_importer: false"))
    c = mk(tmp_path, mutate=strict)
    imp(c, by="ann")
    r = c.post("/api/materials/abs_x1/release", json={"released_by": "ann", "note": "checked against datasheet"})
    assert r.status_code == 403 and r.json()["detail"].startswith("MAT_RELEASE_SELF:")
    assert c.post("/api/materials/abs_x1/release", json={"released_by": "ben", "note": "checked against datasheet"}).status_code == 200


def test_missing_rule_file_fails_loudly_and_old_rule_sets_still_load(tmp_path):
    def drop(cfg):
        (cfg / "rules" / "material_import.yaml").unlink()
    c = mk(tmp_path, mutate=drop)
    r = imp(c)
    assert r.status_code == 409 and r.json()["detail"].startswith("MATERIAL_IMPORT_RULES_MISSING:") and "Hint:" in r.json()["detail"]
    assert c.get("/api/materials").json()["rules_file"] is False
    assert c.get("/api/health").json()["ok"]


# ---------------------------------------------------------------- roles and auth modes
PW = "correct horse battery"


def _login(c, user):
    r = c.post("/api/auth/login", json={"username": user, "password": PW})
    assert r.status_code == 200, r.text
    c.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_roles_engineer_releases_designer_imports_viewer_cannot(tmp_path):
    c = mk(tmp_path, auth="on")
    r = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW})
    assert r.status_code == 201
    c.cookies.clear()
    admin = {"Authorization": f"Bearer {r.json()['token']}"}
    hs = {"admin": admin}
    for role in ("viewer", "designer", "engineer"):
        assert c.post("/api/users", json={"username": role, "display_name": role.title(), "role": role, "password": PW}, headers=admin).status_code == 201
        hs[role] = _login(c, role)
    assert c.get("/api/materials").status_code == 401                                   # auth on: sign in first
    assert imp(c, headers=hs["viewer"]).status_code == 403                              # viewer: no 'upload'
    ok = imp(c, headers=hs["designer"], by="spoofed-name")
    assert ok.status_code == 201
    assert c.get("/api/materials", headers=hs["viewer"]).json()["library"][0]["imported_by"] == "designer"     # identity comes from the session, not the form
    body = {"released_by": "spoofed", "note": "checked against datasheet TEST-1"}
    d = c.post("/api/materials/abs_x1/release", json=body, headers=hs["designer"])
    assert d.status_code == 403 and "release_materials" in d.json()["detail"]
    assert c.post("/api/materials/abs_x1/release", json=body, headers=hs["viewer"]).status_code == 403
    e = c.post("/api/materials/abs_x1/release", json=body, headers=hs["engineer"])
    assert e.status_code == 200 and e.json()["released_by"] == "engineer"
    assert c.post("/api/materials/abs_x1/revoke", json={"revoked_by": "x", "note": "withdrawn for the test"}, headers=hs["designer"]).status_code == 403
    assert c.post("/api/materials/abs_x1/revoke", json={"revoked_by": "x", "note": "withdrawn for the test"}, headers=hs["admin"]).status_code == 200
    me = c.get("/api/auth/me", headers=hs["engineer"]).json()
    assert "release_materials" in me["user"]["permissions"] and "generate_design" not in me["user"]["permissions"]
    trail = c.get("/api/audit?limit=500", headers=hs["admin"]).json()["entries"]
    assert any(t["action"].startswith("denied POST /api/materials/{mid}/release") and t["actor"] == "designer" for t in trail)     # a refused release is on the record
    assert {"material.imported", "material.released", "material.revoked"} <= {t["action"] for t in trail}
    assert c.get("/api/audit/verify", headers=hs["admin"]).json()["ok"]


def test_auth_off_and_local_modes_release_without_login(tmp_path):
    off = mk(tmp_path / "off", auth="off")
    imp(off)
    assert off.post("/api/materials/abs_x1/release", json={"released_by": "eng", "note": "checked against datasheet"}).status_code == 200
    local = mk(tmp_path / "loc", auth="local", local_user="Desk Owner")
    assert imp(local, by="ignored").status_code == 201
    r = local.post("/api/materials/abs_x1/release", json={"released_by": "ignored", "note": "checked against datasheet"})
    assert r.status_code == 200 and r.json()["released_by"] == local.get("/api/auth/me").json()["user"]["username"]


# ---------------------------------------------------------------- per-body assignment on a small sample assembly
@pytest.fixture(scope="module")
def step(tmp_path_factory):
    return make_step(tmp_path_factory.mktemp("asm") / "multi_shell.step")


def upload_confirm(c, step, confirm=True, default="epo_30"):
    pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    up = c.post(f"/api/projects/{pid}/uploads", files={"file": ("asm.step", step.read_bytes())}).json()
    assert up["status"] == "AWAITING_CONFIRMATION", up
    if confirm:
        r = c.put(f"/api/uploads/{up['id']}/bodies", json={"confirmed_by": "alice", "default_material_id": default})
        assert r.status_code == 200 and r.json()["status"] == "READY", r.text
    return up["id"], pid


def strip(o):
    """Drop volatile / rule-set-dependent keys so two runs compare byte for byte."""
    if isinstance(o, dict):
        return {k: strip(v) for k, v in o.items() if k not in ("confirmed_at", "created_at", "ruleset_id", "timing_s", "at")}
    return [strip(x) for x in o] if isinstance(o, list) else o


def test_nothing_assigned_means_identical_results_even_with_a_library(tmp_path, step):
    """Importing (even releasing) a library material changes nothing until a body is assigned: bodies, parts, project mass and the
    production plan are equal before and after, and carry no MAT-IMP content."""
    c = mk(tmp_path)
    uid, pid = upload_confirm(c, step)
    snap = lambda: strip({"bodies": c.get(f"/api/uploads/{uid}/bodies").json(), "parts": c.get(f"/api/uploads/{uid}/parts").json(),
                          "mass": c.get(f"/api/projects/{pid}/mass").json(), "prod": c.get(f"/api/uploads/{uid}/production?volume_per_month=1000").json()})
    before = snap()
    assert "MAT-IMP" not in repr(before) and "material_findings" not in repr(before)
    imp(c)
    c.post("/api/materials/abs_x1/release", json={"released_by": "eng", "note": "checked against datasheet"})
    assert snap() == before
    v = c.get(f"/api/uploads/{uid}/materials").json()
    assert v["counts"]["assigned"] == 0 and v["counts"]["on_placeholder"] == v["counts"]["included"] == 8
    assert {f["rule_id"] for f in v["findings"]} == {"MAT-IMP-005"} and v["placeholder_material_id"] == "epo_30"


def test_assignment_changes_mass_and_process_choice_and_is_audited(tmp_path, step):
    c = mk(tmp_path)
    uid, pid = upload_confirm(c, step)
    bodies0 = c.get(f"/api/uploads/{uid}/bodies").json()["bodies"]
    plan0 = {x["part_no"]: x for x in c.get(f"/api/uploads/{uid}/production?volume_per_month=1000").json()["parts"]}
    v = c.get(f"/api/uploads/{uid}/materials").json()
    assert v["counts"]["on_placeholder"] == 8 and all(b["material_id"] == "epo_30" for b in v["bodies"] if b["include"])
    # rule-file material to a role in bulk: mass follows the new density, placeholder count drops
    r = c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "eve", "bulk": {"material_id": "birch_ply", "roles": ["rib_plate"]}, "note": "ribs are plywood"})
    assert r.status_code == 200, r.text
    out = r.json()
    ribs = [b["index"] for b in v["bodies"] if b["role"] == "rib_plate"]
    assert ribs and [c_["index"] for c_ in out["changed"]] == ribs and out["parts_updated"] == len(ribs)
    assert out["counts"]["assigned"] == len(ribs) and out["counts"]["on_placeholder"] == 8 - len(ribs)
    b1 = c.get(f"/api/uploads/{uid}/bodies").json()["bodies"]
    for i in ribs:
        assert b1[i]["mass"]["mass_kg"] == pytest.approx(36000e-9 * 680 * 1.05, rel=1e-4) and b1[i]["mass"]["material_rule_id"] == "MAT-PLY"
        assert b1[i]["mass"]["mass_kg"] != bodies0[i]["mass"]["mass_kg"]
    others = [i for i in range(8) if i not in ribs]
    assert all(b1[i]["mass"] == bodies0[i]["mass"] for i in others if b1[i]["mass"])                  # untouched bodies unchanged
    # the process choice follows the material the plan is given (nylon_pa12 is a printed / moulded material, epo_30 is foam)
    pj = c.get(f"/api/uploads/{uid}/production?volume_per_month=1000").json()
    assert [f["rule_id"] for f in pj["material_findings"]] == ["MAT-IMP-005"] and any("MAT-IMP-005" in n for n in pj["notes"])      # partly assigned: the rest is loud
    plan1 = {x["part_no"]: x for x in pj["parts"]}
    changed_cost = [no for no in plan1 if plan1[no].get("chosen_process") and plan0[no].get("chosen_process") and
                    (plan1[no]["options"] != plan0[no]["options"])]
    assert changed_cost, "assigning a different rule-file material must change the production options of those parts"
    # clear: back to the placeholder confirmation
    r = c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "eve", "items": [{"index": ribs[0], "material_id": None}]}).json()
    assert r["counts"]["assigned"] == len(ribs) - 1 and r["bodies"][ribs[0]]["material_id"] == "epo_30"
    # audit: one entry per call, with the per-body before / after
    a = audit(c, "material.assigned")
    assert len(a) == 2 and a[1]["detail"]["count"] == len(ribs) and a[1]["detail"]["note"] == "ribs are plywood" and a[1]["entity_id"] == str(uid)
    ch = a[1]["detail"]["changes"][0]
    assert ch["to"] == "birch_ply" and ch["from"].startswith("(confirmation: epo_30") and a[1]["actor"] == "eve"
    assert c.get("/api/audit/verify").json()["ok"]


def test_assignment_validation_unreleased_unknown_and_bad_index(tmp_path, step):
    c = mk(tmp_path)
    uid, _ = upload_confirm(c, step)
    imp(c)
    base = {"assigned_by": "eve"}
    r = c.put(f"/api/uploads/{uid}/materials/assignments", json={**base, "items": [{"index": 0, "material_id": "abs_x1"}]})
    assert r.status_code == 422 and r.json()["detail"].startswith("MAT_NOT_RELEASED:") and "release_materials" in r.json()["detail"] and "Hint:" in r.json()["detail"]
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={**base, "items": [{"index": 0, "material_id": "unobtainium"}]}).json()["detail"].startswith("MAT_UNKNOWN:")
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={**base, "items": [{"index": 99, "material_id": "birch_ply"}]}).json()["detail"].startswith("BODY_UNKNOWN:")
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={**base, "items": [{"index": 0, "material_id": "birch_ply"}, {"index": 0, "material_id": None}]}).status_code == 422
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={**base}).json()["detail"].startswith("ASSIGN_EMPTY:")
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={**base, "bulk": {"material_id": "birch_ply"}}).json()["detail"].startswith("BULK_NEEDS_SELECTOR:")
    assert not audit(c, "material.assigned")                                                        # refusals change nothing and log no assignment
    assert c.get(f"/api/uploads/{uid}/materials").json()["counts"]["assigned"] == 0


def test_library_material_mass_findings_revoke_and_persistence(tmp_path, step):
    c = mk(tmp_path)
    uid, pid = upload_confirm(c, step, confirm=False)
    imp(c)
    c.post("/api/materials/abs_x1/release", json={"released_by": "eng", "note": "checked against datasheet"})
    # assigned BEFORE confirmation: stored, applied when the bodies are confirmed (survives the confirmation)
    r = c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "eve", "bulk": {"material_id": "abs_x1", "roles": ["rib_plate"]}})
    assert r.status_code == 200 and r.json()["parts_updated"] == 0 and r.json()["counts"]["assigned"] == 2
    r = c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "epo_30"})
    v = r.json()
    rib = v["bodies"][0]
    assert rib["mass"]["material_id"] == "abs_x1" and rib["mass"]["mass_kg"] == pytest.approx(36000e-9 * 1040 * 1.02, rel=1e-4)   # library density + its allowance
    assert rib["mass"]["material_rule_id"] == "MAT-IMP-002"
    f = [x for x in v["findings"] if x.get("rule_id") and x["rule_id"].startswith("MAT-IMP")]
    assert [x["rule_id"] for x in f] == ["MAT-IMP-002", "MAT-IMP-005"] and f[0]["status"] == "WARN"      # 005: some bodies assigned, the rest still placeholder
    # project mass and the production plan carry the finding too; process choice falls back to the rule default with a note
    pm = c.get(f"/api/projects/{pid}/mass").json()
    assert pm["material_findings"][0]["rule_id"] == "MAT-IMP-002"
    plan = c.get(f"/api/uploads/{uid}/production?volume_per_month=1000").json()
    assert plan["material_findings"][0]["rule_id"] == "MAT-IMP-002" and any("MAT-IMP-002" in n for n in plan["notes"])
    assert any("abs_x1" in n for x in plan["parts"] if x["part_no"].endswith("B001") for o in x["options"] for n in o["notes"])
    # re-confirmation keeps the assignment
    again = c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "epo_30"}).json()
    assert again["bodies"][0]["mass"]["material_id"] == "abs_x1"
    # revoke: still assigned, still computed, but now MAT-IMP-001 on every view
    assert c.post("/api/materials/abs_x1/revoke", json={"revoked_by": "eng", "note": "datasheet superseded"}).status_code == 200
    v2 = c.get(f"/api/uploads/{uid}/bodies").json()
    f2 = [x for x in v2["findings"] if x.get("rule_id") and x["rule_id"].startswith("MAT-IMP")]
    assert [x["rule_id"] for x in f2] == ["MAT-IMP-001", "MAT-IMP-005"] and "REVOKED" in f2[0]["message"]
    assert c.get(f"/api/uploads/{uid}/production?volume_per_month=1000").json()["material_findings"][0]["rule_id"] == "MAT-IMP-001"
    am = c.get(f"/api/uploads/{uid}/materials").json()
    assert "MAT-IMP-001" in {x["rule_id"] for x in am["findings"]} and "abs_x1" not in {s["id"] for s in am["selectable"]}
    assert c.post("/api/materials/abs_x1/discard", json={"discarded_by": "eng"}).json()["detail"].startswith("MAT_IN_USE:")
    # a re-import of the revoked id makes it a fresh unverified proposal (assignment stays, warns as unreleased)
    assert imp(c).status_code == 201
    assert c.get(f"/api/uploads/{uid}/materials").json()["bodies"][0]["assignment"]["material_id"] == "abs_x1"


def test_bulk_selectors_and_non_assembly(tmp_path, step):
    c = mk(tmp_path)
    uid, pid = upload_confirm(c, step)
    c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "epo_30", "bodies": [
        {"index": 0, "process_family": "plate_cut"}, {"index": 1, "process_family": "plate_cut"}, {"index": 5, "include": False}]})
    r = c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "eve", "bulk": {"material_id": "birch_ply", "process_families": ["plate_cut"]}}).json()
    assert [x["index"] for x in r["changed"]] == [0, 1]
    r = c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "eve", "bulk": {"material_id": "al_6061_t6", "all_bodies": True, "only_unassigned": True}}).json()
    assert 5 not in [x["index"] for x in r["changed"]] and r["skipped_excluded"] == ["B006"] and r["counts"]["on_placeholder"] == 0 and r["counts"]["assigned"] == 7
    rows = {b["index"]: b for b in r["bodies"]}
    assert rows[0]["assignment"]["material_id"] == "birch_ply" and rows[2]["assignment"]["material_id"] == "al_6061_t6"
    # no assembly -> clear refusal
    assert c.get("/api/uploads/9999/materials").status_code == 404
