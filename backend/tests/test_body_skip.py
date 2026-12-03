"""Skip / delete / restore of unwanted bodies of an imported assembly (docs/ASSEMBLY_SKIP.md).

Hand-checked masses: B001 and B002 are 200 x 60 x 3 mm ribs (36 000 mm3 each), B005 is a 6 x 6 x 40 mm pin (1 440 mm3); all three are
birch plywood, 680 kg/m3 + 5 % allowance = 714 kg/m3 effective, so 1 mm3 = 0.000714 g:
    B001 + B002 + B005 = 73 440 mm3 -> 52.43616 g     skip B002 -> 37 440 mm3 -> 26.73216 g     delete B005 as well -> 36 000 -> 25.704 g
Every other body is confirmed excluded (so the arithmetic above is the whole model).
"""
import hashlib
import shutil

import pygltflib
import pytest
from fastapi.testclient import TestClient

from dronecad.app.accounts_db import AuditEntry
from dronecad.app.db import Design, Upload
from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG
from test_assembly_import import make_step  # noqa: F401  (also provides the module-scoped `step` fixture below)

G = 0.000714          # g per mm3 of birch plywood incl. allowance
FULL, NO_B002, ONLY_B001 = 73440 * G, 37440 * G, 36000 * G
KEEP = {0, 1, 4}      # B001 B002 B005 included


@pytest.fixture(scope="module")
def step(tmp_path_factory):
    return make_step(tmp_path_factory.mktemp("skip") / "multi_shell.step")


def make_client(tmp_path, auth="off"):
    cfg = tmp_path / "config"
    if not cfg.exists():
        shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth=auth)
    c = TestClient(create_app(st))
    if auth == "off":
        c.pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    return c


@pytest.fixture()
def client(tmp_path):
    return make_client(tmp_path)


def confirm_body(**extra):
    return {"confirmed_by": "alice", "default_material_id": "birch_ply",
            "bodies": [{"index": i, "material_id": "birch_ply", "include": i in KEEP} for i in range(8)], **extra}


def upload(client, step, confirm=True):
    r = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("asm.step", step.read_bytes())})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    if confirm:
        v = client.put(f"/api/uploads/{uid}/bodies", json=confirm_body())
        assert v.status_code == 200 and v.json()["status"] == "READY", v.text
    return uid


def view(client, uid):
    return client.get(f"/api/uploads/{uid}/bodies").json()


def total(v):
    return v["mass"]["mass_g"]


def labels(v):
    return [b["label"] for b in v["bodies"]]


def audit_rows(client):
    with client.app.state.sm() as s:
        return [(e.action, e.actor, e.entity_id, e.detail) for e in s.query(AuditEntry).order_by(AuditEntry.seq).all()]


def add_design(client, uid, state, status="READY"):
    with client.app.state.sm() as s:
        d = Design(project_id=client.pid, upload_id=uid, number=1, method="print", status=status, state=state, created_by="dan", options={})
        s.add(d); s.commit()
        return d.id


# ---------------------------------------------------------------- hand-checked masses: skip / include / delete / restore
def test_skip_include_delete_restore_masses_are_hand_checked_and_exact(client, step):
    uid = upload(client, step)
    v0 = view(client, uid)
    assert total(v0) == pytest.approx(FULL, abs=2e-3) and v0["body_counts"] == {"bodies": 8, "active": 8, "included": 3, "skipped": 5, "deleted": 0}
    # preview before acting: same function, deterministic, nothing written
    pv = client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "skip", "ids": "1"}).json()
    assert pv["mass"]["before"]["mass_g"] == pytest.approx(FULL, abs=2e-3) and pv["mass"]["after"]["mass_g"] == pytest.approx(NO_B002, abs=2e-3)
    assert pv["counts"]["before"]["included"] == 3 and pv["counts"]["after"]["included"] == 2 and pv["blockers"] == []
    assert client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "skip", "ids": "1"}).json() == pv
    assert view(client, uid)["body_counts"]["included"] == 3
    # skip B002
    r = client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True, "by": "bob"})
    assert r.status_code == 200 and r.json()["applied"] and r.json()["mass"]["after"]["mass_g"] == pytest.approx(NO_B002, abs=2e-3)
    v1 = view(client, uid)
    assert total(v1) == pytest.approx(NO_B002, abs=2e-3) and v1["bodies"][1]["state"] == {"include": False, "skipped": True, "deleted": False}
    assert v1["bodies"][1]["part_no"] is None and len(client.get(f"/api/uploads/{uid}/parts").json()["parts"]) == 2
    ex = next(f for f in v1["findings"] if f["check"] == "assembly.excluded")
    assert "B002" in ex["message"] and "B001" not in ex["message"]
    assert len(labels(v1)) == 8                                                    # still listed, reversible
    # include again: exactly the old mass and the same part number
    client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": False})
    v2 = view(client, uid)
    assert total(v2) == total(v0) and v2["bodies"][1]["part_no"] == "ASM-001-B002"
    # delete B005: leaves the table, counted as deleted, no part, mass down
    assert client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4], "reason": "stray pin"}).status_code == 422   # needs confirm=true
    r = client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4], "reason": "stray pin", "confirm": True, "by": "bob"})
    assert r.status_code == 200, r.text
    v3 = view(client, uid)
    assert "B005" not in labels(v3) and [d["label"] for d in v3["deleted"]] == ["B005"] and v3["body_counts"] == {"bodies": 8, "active": 7, "included": 2, "skipped": 5, "deleted": 1}
    assert total(v3) == pytest.approx(2 * 36000 * G, abs=2e-3)
    d = v3["deleted"][0]
    assert d["deleted_by"] == "bob" and d["deleted_reason"] == "stray pin" and d["restores_as"] == "included" and d["deleted_at"]
    assert any(f["check"] == "assembly.deleted" and "B005" in f["message"] for f in v3["findings"])
    assert not any(f["check"] == "assembly.excluded" and "B005" in f["message"] for f in v3["findings"])
    # restore: back to included, mass exact
    r = client.post(f"/api/uploads/{uid}/bodies/restore", json={"ids": [4]})
    assert r.status_code == 200
    v4 = view(client, uid)
    assert total(v4) == total(v0) and v4["deleted"] == [] and "B005" in labels(v4) and v4["bodies"][4]["part_no"] == "ASM-001-B005"
    # the project mass roll-up (existing function) agrees
    tree = client.get(f"/api/projects/{client.pid}/mass").json()["tree"]
    assert tree["children"][0]["mass_g"] == pytest.approx(FULL, abs=2e-3)


def test_restore_gives_back_the_previous_skip_state(client, step):
    uid = upload(client, step)
    client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True})
    client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [1, 5], "confirm": True})                  # B002 (was skipped) and B006 (was excluded)
    v = view(client, uid)
    assert {d["label"]: d["restores_as"] for d in v["deleted"]} == {"B002": "skipped", "B006": "skipped"}
    r = client.post(f"/api/uploads/{uid}/bodies/restore", json={"all": True})
    assert r.status_code == 200 and sorted(r.json()["changed"]) == [1, 5]
    v = view(client, uid)
    assert v["bodies"][1]["state"]["skipped"] and v["bodies"][5]["state"]["skipped"] and total(v) == pytest.approx(NO_B002, abs=2e-3)
    # restoring something that is not deleted changes nothing and writes no audit entry
    n = len(audit_rows(client))
    r = client.post(f"/api/uploads/{uid}/bodies/restore", json={"ids": [0]})
    assert r.status_code == 200 and not r.json()["applied"] and len(audit_rows(client)) == n


def test_re_confirmation_never_revives_a_deleted_body_and_unlisted_stays_deleted(client, step):
    uid = upload(client, step)
    client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4], "confirm": True})
    r = client.put(f"/api/uploads/{uid}/bodies", json=confirm_body())            # the old shape: body 4 listed with include true, no deleted flag
    assert r.status_code == 200 and "B005" not in labels(r.json()) and r.json()["deleted"][0]["label"] == "B005"
    r = client.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "birch_ply", "bodies": []})
    assert "B005" not in labels(r.json())
    r = client.put(f"/api/uploads/{uid}/bodies", json={**confirm_body(), "bodies": [{"index": 4, "material_id": "birch_ply", "deleted": False}]})   # explicit restore
    assert "B005" in labels(r.json()) and r.json()["deleted"] == []
    r = client.put(f"/api/uploads/{uid}/bodies", json={**confirm_body(), "bodies": [{"index": 4, "material_id": "birch_ply", "deleted": True, "deleted_reason": "x"}]})
    assert r.json()["deleted"][0]["deleted_reason"] == "x"


# ---------------------------------------------------------------- safety
def test_empty_assembly_is_refused(client, step):
    uid = upload(client, step)
    r = client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [0, 1, 4], "confirm": True})
    d = r.json()["detail"]
    assert r.status_code == 409 and d["code"] == "ASSEMBLY_WOULD_BE_EMPTY" and d["hint"]
    r = client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [0, 1, 4], "skip": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ASSEMBLY_WOULD_BE_EMPTY"
    assert total(view(client, uid)) == pytest.approx(FULL, abs=2e-3)
    pv = client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "delete", "ids": "0,1,4"}).json()
    assert [b["code"] for b in pv["blockers"]] == ["ASSEMBLY_WOULD_BE_EMPTY"]


@pytest.mark.parametrize("state", ["IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"])
def test_frozen_dependents_always_refuse(client, step, state):
    uid = upload(client, step)
    did = add_design(client, uid, state)
    for path, body in (("skip", {"ids": [1], "skip": True, "confirm_dependents": True}), ("delete", {"ids": [1], "confirm": True, "confirm_dependents": True})):
        r = client.post(f"/api/uploads/{uid}/bodies/{path}", json=body)
        d = r.json()["detail"]
        assert r.status_code == 409 and d["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS" and d["can_override"] is False
        assert d["dependents"][0]["design_id"] == did and d["dependents"][0]["state"] == state and "new version" in d["hint"]
    assert view(client, uid)["bodies"][1]["state"]["include"] is True or view(client, uid)["bodies"][1]["state"]["skipped"]   # unchanged: B002 was included
    assert view(client, uid)["bodies"][1]["state"] == {"include": True, "skipped": False, "deleted": False}
    # the PUT bodies route cannot bypass the guard
    r = client.put(f"/api/uploads/{uid}/bodies", json={**confirm_body(), "bodies": [{"index": 1, "material_id": "birch_ply", "include": False}], "confirm_dependents": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS"
    # changing nothing that matters (a body that is already excluded) is not blocked
    assert client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [7], "skip": True}).status_code == 200


def test_draft_dependents_need_the_explicit_flag(client, step):
    uid = upload(client, step)
    add_design(client, uid, "DRAFT", status="READY")
    r = client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True})
    d = r.json()["detail"]
    assert r.status_code == 409 and d["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS" and d["can_override"] is True and "confirm_dependents" in d["hint"]
    pv = client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "skip", "ids": "1"}).json()
    assert pv["blockers"][0]["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS" and pv["dependents"][0]["state"] == "READY"
    r = client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True, "confirm_dependents": True})
    assert r.status_code == 200 and view(client, uid)["bodies"][1]["state"]["skipped"]
    assert any(a == "bodies.skipped" and d["dependents_acknowledged"] for a, _, _, d in audit_rows(client))


def test_errors_are_loud_with_code_message_hint(client, step):
    uid = upload(client, step)
    for r, code, status in (
        (client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [99], "skip": True}), "BODY_UNKNOWN", 422),
        (client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [1]}), "CONFIRM_REQUIRED", 422),
        (client.post(f"/api/uploads/{uid}/bodies/restore", json={}), "BODY_IDS_MISSING", 422),
        (client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "explode", "ids": "1"}), "BODY_ACTION_UNKNOWN", 422),
        (client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "skip", "ids": "a"}), "BODY_IDS_INVALID", 422),
    ):
        d = r.json()["detail"]
        assert r.status_code == status and d["code"] == code and d["message"], (code, r.text)
    client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [1], "confirm": True})
    r = client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "BODY_DELETED"
    r = client.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "x", "items": [{"index": 1, "material_id": "abs"}]})
    assert r.status_code == 409 and r.json()["detail"].startswith("BODY_DELETED:")


# ---------------------------------------------------------------- audit
def test_every_action_is_audited_with_who_ids_counts_and_masses(client, step):
    uid = upload(client, step)
    client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True, "by": "bob"})
    client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4], "confirm": True, "reason": "stray", "by": "bob"})
    client.post(f"/api/uploads/{uid}/bodies/restore", json={"all": True, "by": "carol"})
    add_design(client, uid, "RELEASED")
    client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [0], "skip": True, "by": "bob"})              # refused: also audited
    rows = [r for r in audit_rows(client) if r[0].startswith("bodies.")]
    assert [(a, who) for a, who, _, _ in rows] == [("bodies.skipped", "bob"), ("bodies.deleted", "bob"), ("bodies.restored", "carol"), ("bodies.refused", "bob")]
    a, _, eid, d = rows[0]
    assert eid == str(uid) and d["body_ids"] == [1] and d["labels"] == ["B002"] and d["upload_id"] == uid
    assert d["mass_g"]["before"] == pytest.approx(FULL, abs=2e-3) and d["mass_g"]["after"] == pytest.approx(NO_B002, abs=2e-3)
    assert d["counts"]["before"]["included"] == 3 and d["counts"]["after"]["included"] == 2
    assert rows[1][3]["reason"] == "stray" and rows[1][3]["body_ids"] == [4]
    assert rows[3][3]["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS" and rows[3][3]["body_ids"] == [0]
    assert len([r for r in audit_rows(client) if r[0].startswith("api ") and "/bodies/" in r[0]]) == 0      # no second, generic entry
    with client.app.state.sm() as s:
        from dronecad.app import audit
        assert audit.verify_chain(s)["ok"]


# ---------------------------------------------------------------- permissions
def test_permissions_401_and_403(tmp_path):
    c = make_client(tmp_path, auth="on")
    r = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": "correct horse battery"})
    admin = {"Authorization": f"Bearer {r.json()['token']}"}
    c.cookies.clear()
    hs = {}
    for role in ("viewer", "designer"):
        c.post("/api/users", json={"username": role, "display_name": role, "role": role, "password": "correct horse battery"}, headers=admin)
        hs[role] = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'username': role, 'password': 'correct horse battery'}).json()['token']}"}
        c.cookies.clear()
    pid = c.post("/api/projects", json={"name": "P"}, headers=hs["designer"]).json()["id"]
    from test_assembly_import import make_step as ms
    f = ms(tmp_path / "a.step")
    uid = c.post(f"/api/projects/{pid}/uploads", files={"file": ("a.step", f.read_bytes())}, headers=hs["designer"]).json()["id"]
    assert c.put(f"/api/uploads/{uid}/bodies", json=confirm_body(), headers=hs["designer"]).status_code == 200
    for path, body in (("skip", {"ids": [1], "skip": True}), ("delete", {"ids": [1], "confirm": True}), ("restore", {"all": True})):
        assert c.post(f"/api/uploads/{uid}/bodies/{path}", json=body).status_code == 401
        r = c.post(f"/api/uploads/{uid}/bodies/{path}", json=body, headers=hs["viewer"])
        assert r.status_code == 403 and "upload" in r.json()["detail"], r.text
    assert c.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "skip", "ids": "1"}, headers=hs["viewer"]).status_code == 200      # read-only
    r = c.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [1], "confirm": True, "by": "spoof"}, headers=hs["designer"])
    assert r.status_code == 200
    d = c.get(f"/api/uploads/{uid}/bodies", headers=hs["viewer"]).json()["deleted"][0]
    assert d["deleted_by"] == "designer"                                          # the login wins over what the client sent


# ---------------------------------------------------------------- every consumer respects skipped / deleted
def test_consumers_respect_skipped_and_deleted(client, step):
    uid = upload(client, step)
    client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True})
    client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4, 6], "confirm": True})      # B005 and the open shell B007
    # parts, mass roll-up
    parts = [p["part_no"] for p in client.get(f"/api/uploads/{uid}/parts").json()["parts"]]
    assert parts == ["ASM-001-B001"]
    tree = client.get(f"/api/projects/{client.pid}/mass").json()["tree"]
    assert [c["name"] for c in tree["children"][0]["children"]] == ["ASM-001-B001 B001 " + view(client, uid)["bodies"][0]["name"]] or len(tree["children"][0]["children"]) == 1
    assert tree["children"][0]["mass_g"] == pytest.approx(ONLY_B001, abs=2e-3)
    # materials table: deleted not listed, skipped dimmed (include false), counts
    m = client.get(f"/api/uploads/{uid}/materials").json()
    assert [b["label"] for b in m["bodies"]] == ["B001", "B002", "B003", "B004", "B006", "B008"]
    assert m["counts"]["deleted"] == 2 and m["counts"]["included"] == 1 and m["counts"]["skipped"] == 5
    assert {b["label"]: b["include"] for b in m["bodies"]}["B002"] is False
    r = client.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "x", "bulk": {"material_id": "abs", "all_bodies": True}})
    assert r.status_code == 200 and "B005" not in [c["label"] for c in r.json()["changed"]] and r.json()["parts_updated"] == 1
    # production plan: only the included part
    plan = client.get(f"/api/uploads/{uid}/production?volume_per_month=1000").json()
    assert [p["part_no"] for p in plan["parts"]] == ["ASM-001-B001"]
    # model.glb: only included parts. with-skipped: skipped by label, deleted never
    names = {n.name for n in pygltflib.GLTF2.load_from_bytes(client.get(f"/api/uploads/{uid}/glb").content).nodes}
    assert "ASM-001-B001" in names and not names & {"ASM-001-B002", "ASM-001-B005", "ASM-001-B007"}
    ws = {n.name for n in pygltflib.GLTF2.load_from_bytes(client.get(f"/api/uploads/{uid}/glb-with-skipped").content).nodes}
    assert "ASM-001-B001" in ws and "B002" in ws and "B003" in ws and not ws & {"B005", "B007", "ASM-001-B005"}
    # the bodies view and its findings
    v = view(client, uid)
    assert labels(v) == ["B001", "B002", "B003", "B004", "B006", "B008"]
    assert any(f["check"] == "assembly.excluded" and "B002" in f["message"] and "B005" not in f["message"] for f in v["findings"])
    assert any(f["check"] == "assembly.deleted" and "B005" in f["message"] and "B007" in f["message"] for f in v["findings"])


# ---------------------------------------------------------------- never touches the file or the stored geometry
def test_original_and_stored_geometry_are_untouched(client, step):
    uid = upload(client, step)
    h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    d = client.app.state.settings.state_dir / "uploads" / str(uid)
    before = {f.name: h(f) for f in d.iterdir() if f.name in ("preview.glb", "assembly_meshes.npz") or f.name.startswith("original")}
    assert before
    client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4, 1], "confirm": True})
    client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [0], "skip": True})
    client.post(f"/api/uploads/{uid}/bodies/restore", json={"all": True})
    after = {f.name: h(f) for f in d.iterdir() if f.name in before}
    assert after == before
    assert hashlib.sha256(client.get(f"/api/uploads/{uid}/original").content).hexdigest() == hashlib.sha256(step.read_bytes()).hexdigest()


# ---------------------------------------------------------------- determinism
def test_same_actions_same_numbers_in_two_uploads(client, step):
    out = []
    for _ in range(2):
        uid = upload(client, step)
        client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True})
        client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [4], "confirm": True})
        pv = client.get(f"/api/uploads/{uid}/bodies/preview-change", params={"action": "restore", "ids": "4"}).json()
        v = view(client, uid)
        out.append((total(v), pv["mass"], pv["counts"], v["body_counts"], [b["state"] for b in v["bodies"]]))
    assert out[0] == out[1]


# ---------------------------------------------------------------- before confirmation, and old records
def test_skip_and_delete_before_confirmation_are_kept_and_folded_into_the_confirmation(client, step):
    uid = upload(client, step, confirm=False)
    assert client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [5], "skip": True}).status_code == 200     # B006 (a near duplicate)
    assert client.post(f"/api/uploads/{uid}/bodies/delete", json={"ids": [7], "confirm": True, "by": "bob"}).status_code == 200
    v = view(client, uid)
    assert v["status"] == "AWAITING_CONFIRMATION" and "B008" not in labels(v) and v["deleted"][0]["label"] == "B008" and v["bodies"][5]["state"]["skipped"]
    assert v["bodies"][6]["state"]["include"] is True                      # nothing else changed
    assert client.get(f"/api/uploads/{uid}/materials").json()["counts"]["deleted"] == 1
    r = client.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "birch_ply", "bodies": []})    # unlisted bodies
    v = r.json()
    assert v["status"] == "READY" and v["deleted"][0]["label"] == "B008" and v["deleted"][0]["deleted_by"] == "bob"
    assert "B008" not in labels(v)
    with client.app.state.sm() as s:
        assert s.get(Upload, uid).confirm["bodies"][7]["deleted"] is True


def test_records_stored_before_this_feature_still_load_and_work(client, step):
    uid = upload(client, step)
    with client.app.state.sm() as s:
        up = s.get(Upload, uid)
        c = dict(up.confirm)
        c["bodies"] = [{k: v for k, v in cb.items() if k not in ("deleted", "deleted_by", "deleted_at", "deleted_reason", "prev_include")} for cb in c["bodies"]]
        up.confirm = c
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(up, "confirm"); s.commit()
        assert "deleted" not in s.get(Upload, uid).confirm["bodies"][0]
    v = view(client, uid)
    assert v["deleted"] == [] and len(v["bodies"]) == 8 and total(v) == pytest.approx(FULL, abs=2e-3)
    assert client.get(f"/api/uploads/{uid}/materials").json()["counts"]["deleted"] == 0
    assert client.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [1], "skip": True}).status_code == 200
    assert total(view(client, uid)) == pytest.approx(NO_B002, abs=2e-3)
