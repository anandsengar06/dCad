"""Move to trash, restore and delete forever (docs/TRASH.md): soft delete hides everywhere, blocks protect released evidence,
restore brings back exactly the batch, purge needs the exact name and leaves a tombstone in the hash-chained audit trail.

Fast tests with fabricated rows and small files on disk (no CAD)."""
import copy
import json
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func

from dronecad.app import audit
from dronecad.app.db import Design, DesignPart, Part, Project, Upload
from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG
from test_release import fake_design, post, to_approved

PW = "correct horse battery"


@pytest.fixture()
def env(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth="on")
    c = TestClient(create_app(st))
    root = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW}).json()["token"]
    c.cookies.clear()
    H = {"root": {"Authorization": f"Bearer {root}"}}
    for name, role in (("dan", "designer"), ("eng", "engineer"), ("rita", "reviewer"), ("alex", "approver"), ("bea", "approver"), ("vic", "viewer")):
        assert c.post("/api/users", json={"username": name, "display_name": name.title(), "role": role, "password": PW}, headers=H["root"]).status_code == 201
        H[name] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": name, "password": PW}).json()["token"]}
        c.cookies.clear()
    c.H, c.st = H, st
    c.pid = c.post("/api/projects", json={"name": "Wing"}, headers=H["dan"]).json()["id"]
    return c


# ---------------------------------------------------------------- builders
def mk_project(c, name, parent=None, kind="project", who="dan"):
    r = c.post("/api/projects", json={"name": name, "parent_id": parent, "kind": kind}, headers=c.H[who])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def mk_upload(c, pid, filename="wing.step", status="READY"):
    """A confirmed upload with one part and an original file on disk."""
    with c.app.state.sm() as s:
        up = Upload(project_id=pid, filename=filename, ext=".step", sha256="ab" * 32, status=status)
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no=f"WNG-{up.id:03d}", name="wing", part_class="wing", material_id="pla", volume_m3=1e-4,
                   centroid_m=[0.1, 0, 0], bbox_mm=[0, 0, 0, 10, 10, 10]))
        s.commit(); uid = up.id
    d = c.st.state_dir / "uploads" / str(uid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "original.step").write_text(f"ISO-10303-21; upload {uid}")
    return uid


def mk_design(c, pid, uid, **kw):
    keep, c.pid = c.pid, pid
    did, _ = fake_design(c, upload_id=uid, **kw)
    c.pid = keep
    with c.app.state.sm() as s:
        for i in range(2):
            s.add(DesignPart(design_id=did, part_no=f"WNG-{did}-{i}", name="rib", kind="rib", material_id="pla", process="print", qty=2, mass_kg=0.1))
        d = s.get(Design, did)
        d.summary = {**(d.summary or {}), "panel_mass_kg": 0.4}
        top = s.query(func.max(Design.number)).filter(Design.project_id == pid, Design.id != did).execution_options(include_trashed=True).scalar()
        d.number = (top or 0) + 1                                    # the real allocator (db.next_design_number) counts trashed versions too
        s.commit()
    return did


def delete(c, kind, tid, who="eng", **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return c.delete(f"/api/{kind}/{tid}" + (f"?{q}" if q else ""), headers=c.H[who])


def purge(c, batch, name, who="root"):
    return c.request("DELETE", f"/api/trash/{batch}", json={"confirm_name": name}, headers=c.H[who])


def get_ok(c, url, who="root"):
    r = c.get(url, headers=c.H[who])
    assert r.status_code == 200, (url, r.status_code, r.text)
    return r.json()


def tree(c):
    """A master with two sub-projects, uploads and designs everywhere."""
    t = {"master": mk_project(c, "Master UAV", kind="master")}
    t["wing"] = mk_project(c, "Wing sub", t["master"])
    t["tail"] = mk_project(c, "Tail sub", t["master"])
    t["u_wing"] = mk_upload(c, t["wing"], "wing.step")
    t["u_tail"] = mk_upload(c, t["tail"], "tail.step")
    t["d_wing"] = mk_design(c, t["wing"], t["u_wing"])
    t["d_tail"] = mk_design(c, t["tail"], t["u_tail"])
    return t


def snapshot(c):
    """Everything the user can see in lists and totals."""
    dash = get_ok(c, "/api/dashboard")
    return {"stats": dash["stats"], "dash_projects": [(p["id"], p["name"], [u["filename"] for u in p["uploads"]], p["designs"]) for p in dash["projects"]],
            "activity": [a["text"] for a in dash["activity"]],
            "projects": get_ok(c, "/api/projects"), "tree": get_ok(c, "/api/master-tree"), "inbox": get_ok(c, "/api/release/inbox")}


# ---------------------------------------------------------------- soft delete hides everywhere
def test_project_with_subprojects_goes_to_trash_and_disappears_from_every_view(env):
    c = env
    t = tree(c)
    before = snapshot(c)
    assert before["stats"]["projects"] >= 4 and before["stats"]["uploads"] == 2 and before["stats"]["designs"] == 2 and before["stats"]["parts"] == 2
    mt = get_ok(c, f"/api/projects/{t['master']}/tree")
    assert mt["total"]["subprojects"] == 2 and mt["total"]["designs"] == 2 and mt["total"]["parts"] == 8

    pv = get_ok(c, f"/api/projects/{t['master']}/delete-preview")
    assert pv["can_delete"] and pv["counts"] == {"projects": 3, "uploads": 2, "designs": 2, "variant_sets": 0, "parts": 2}
    assert [p["name"] for p in pv["will_trash"]["projects"]] == ["Master UAV", "Wing sub", "Tail sub"]
    assert pv == get_ok(c, f"/api/projects/{t['master']}/delete-preview")                       # deterministic
    # the dry run changed nothing
    assert snapshot(c) == before

    r = delete(c, "projects", t["master"], reason="wrong aircraft")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"]["projects"] == 3 and body["deleted_by"] == "eng" and body["batch"].startswith(f"project-{t['master']}-")

    after = snapshot(c)
    assert after["stats"]["uploads"] == 0 and after["stats"]["designs"] == 0 and after["stats"]["parts"] == 0 and after["stats"]["panel_mass_g"] == 0
    assert after["stats"]["projects"] == before["stats"]["projects"] - 3
    assert all(p["id"] not in (t["master"], t["wing"], t["tail"]) for p in after["projects"])
    assert after["tree"] == [x for x in before["tree"] if x["id"] != t["master"]]
    assert not any("tail.step" in a or "wing.step" in a for a in after["activity"])
    # direct access by id: 410 ITEM_IN_TRASH with a hint (not a vague 404), for projects, uploads and designs
    for url in (f"/api/projects/{t['master']}", f"/api/projects/{t['wing']}/tree", f"/api/projects/{t['wing']}/designs", f"/api/uploads/{t['u_wing']}",
                f"/api/uploads/{t['u_wing']}/parts", f"/api/designs/{t['d_wing']}", f"/api/designs/{t['d_wing']}/bom", f"/api/designs/{t['d_tail']}/glb",
                f"/api/projects/{t['wing']}/mass", f"/api/projects/{t['wing']}/change-requests"):
        r = c.get(url, headers=c.H["root"])
        assert r.status_code == 410, (url, r.status_code, r.text)
        d = r.json()["detail"]
        assert d["code"] == "ITEM_IN_TRASH" and "Restore" in d["hint"] and d["trash_batch"] == body["batch"], url
    # nothing could be created under a trashed project
    assert c.post(f"/api/projects/{t['wing']}/uploads", files={"file": ("a.step", b"x")}, headers=c.H["dan"]).status_code == 410
    assert c.post("/api/projects", json={"name": "child", "parent_id": t["wing"]}, headers=c.H["dan"]).status_code == 404

    tr = get_ok(c, "/api/trash")
    assert tr["count"] == 1 and tr["batches"][0]["name"] == "Master UAV" and tr["batches"][0]["deleted_by"] == "eng"
    assert tr["batches"][0]["reason"] == "wrong aircraft" and tr["batches"][0]["purgeable"] is True


def test_restore_brings_back_exactly_the_batch_and_loses_nothing(env):
    c = env
    t = tree(c)
    other = mk_project(c, "Other wing")
    u_o = mk_upload(c, other, "other.step")
    d_o = mk_design(c, other, u_o)
    with c.app.state.sm() as s:                                                    # a separate, earlier trashed design stays trashed
        pass
    d_extra = mk_design(c, t["wing"], t["u_wing"])
    assert delete(c, "designs", d_extra).status_code == 200
    detail_before = {k: get_ok(c, url) for k, url in (("wing", f"/api/projects/{t['wing']}"), ("tail", f"/api/projects/{t['tail']}"),
                                                      ("d_wing", f"/api/designs/{t['d_wing']}"), ("d_tail", f"/api/designs/{t['d_tail']}"),
                                                      ("u_wing", f"/api/uploads/{t['u_wing']}"), ("parts", f"/api/uploads/{t['u_wing']}/parts"))}
    snap_before = snapshot(c)
    batch = delete(c, "projects", t["master"]).json()["batch"]
    assert snapshot(c) != snap_before
    r = c.post(f"/api/trash/{batch}/restore", headers=c.H["eng"])
    assert r.status_code == 200 and r.json()["counts"]["projects"] == 3
    assert snapshot(c) == snap_before
    for k, url in (("wing", f"/api/projects/{t['wing']}"), ("tail", f"/api/projects/{t['tail']}"), ("d_wing", f"/api/designs/{t['d_wing']}"),
                   ("d_tail", f"/api/designs/{t['d_tail']}"), ("u_wing", f"/api/uploads/{t['u_wing']}"), ("parts", f"/api/uploads/{t['u_wing']}/parts")):
        assert get_ok(c, url) == detail_before[k], k
    # the earlier, separate trash entry (the extra design) was not touched by the restore
    assert [b["kind"] for b in get_ok(c, "/api/trash")["batches"]] == ["design"]
    assert c.get(f"/api/designs/{d_extra}", headers=c.H["root"]).status_code == 410
    assert c.post(f"/api/trash/{batch}/restore", headers=c.H["eng"]).status_code == 404            # already restored


def test_restore_refused_while_the_parent_is_in_the_trash(env):
    c = env
    t = tree(c)
    b_design = delete(c, "designs", t["d_wing"]).json()["batch"]
    b_sub = delete(c, "projects", t["wing"]).json()["batch"]               # sub-project (its upload comes along; the design was already trashed)
    r = c.post(f"/api/trash/{b_design}/restore", headers=c.H["eng"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ITEM_PARENT_IN_TRASH" and b_sub in r.json()["detail"]["hint"]
    b_master = delete(c, "projects", t["master"]).json()["batch"]
    r = c.post(f"/api/trash/{b_sub}/restore", headers=c.H["eng"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ITEM_PARENT_IN_TRASH"
    assert c.post(f"/api/trash/{b_master}/restore", headers=c.H["eng"]).status_code == 200
    assert c.post(f"/api/trash/{b_sub}/restore", headers=c.H["eng"]).status_code == 200
    assert c.post(f"/api/trash/{b_design}/restore", headers=c.H["eng"]).status_code == 200
    assert get_ok(c, f"/api/designs/{t['d_wing']}")["id"] == t["d_wing"]
    assert get_ok(c, "/api/trash")["count"] == 0


def test_numbers_never_clash_after_trash_and_restore(env):
    c = env
    uid = mk_upload(c, c.pid)
    d1, d2 = mk_design(c, c.pid, uid), mk_design(c, c.pid, uid)
    assert delete(c, "designs", d2).status_code == 200
    d3 = mk_design(c, c.pid, uid)
    nums = {}
    with c.app.state.sm() as s:
        for d in s.query(Design).execution_options(include_trashed=True).filter(Design.project_id == c.pid):
            nums[d.id] = d.number
    assert nums[d1] == 1 and nums[d2] == 2 and nums[d3] == 3


def test_deleting_a_single_upload_and_a_design(env):
    c = env
    t = tree(c)
    # a design built from the upload uses it: refused with the 'used by' list, nothing changes
    pv = get_ok(c, f"/api/uploads/{t['u_wing']}/delete-preview")
    assert not pv["can_delete"] and pv["can_delete_with_dependents"] and [u["id"] for u in pv["used_by"]] == [t["d_wing"]]
    r = delete(c, "uploads", t["u_wing"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "DELETE_BLOCKED_IN_USE"
    assert r.json()["detail"]["used_by"][0]["id"] == t["d_wing"] and "also_dependents" in r.json()["detail"]["hint"]
    assert get_ok(c, f"/api/uploads/{t['u_wing']}")["id"] == t["u_wing"]
    # the explicit confirm takes the dependents along, as ONE batch
    r = delete(c, "uploads", t["u_wing"], also_dependents="true")
    assert r.status_code == 200 and r.json()["counts"]["designs"] == 1 and r.json()["counts"]["uploads"] == 1
    assert c.get(f"/api/designs/{t['d_wing']}", headers=c.H["root"]).status_code == 410
    assert get_ok(c, f"/api/projects/{t['wing']}")["uploads"] == []
    assert c.post(f"/api/trash/{r.json()['batch']}/restore", headers=c.H["eng"]).status_code == 200
    assert get_ok(c, f"/api/designs/{t['d_wing']}")["id"] == t["d_wing"]
    # a design alone, and a design that is not READY
    assert delete(c, "designs", t["d_tail"]).status_code == 200
    assert get_ok(c, f"/api/projects/{t['tail']}/designs") == []
    # an upload nothing is built from is deleted directly
    solo = mk_upload(c, t["tail"], "solo.step")
    assert get_ok(c, f"/api/uploads/{solo}/delete-preview")["can_delete"]
    assert delete(c, "uploads", solo).status_code == 200


def test_fuselage_upload_used_by_a_wing_design_is_reported(env):
    c = env
    fus, wing = mk_upload(c, c.pid, "fus.step"), mk_upload(c, c.pid, "wing.step")
    d = mk_design(c, c.pid, wing)
    with c.app.state.sm() as s:
        x = s.get(Design, d)
        x.options = {"fuselage_upload_id": fus}
        s.commit()
    r = delete(c, "uploads", fus)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "DELETE_BLOCKED_IN_USE" and r.json()["detail"]["used_by"][0]["id"] == d


def test_jobs_in_progress_block_the_delete(env):
    c = env
    uid = mk_upload(c, c.pid, status="INGESTING")
    r = delete(c, "uploads", uid)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "DELETE_BLOCKED_BUSY"
    r = delete(c, "projects", c.pid)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "DELETE_BLOCKED_BUSY"


# ---------------------------------------------------------------- blocks that protect released evidence
def test_released_approved_and_in_review_versions_block_the_delete(env):
    c = env
    uid = mk_upload(c, c.pid)
    d_rel, d_app, d_rev, d_draft = (mk_design(c, c.pid, uid) for _ in range(4))
    to_approved(c, d_rel)
    assert post(c, "bea", d_rel, "release").status_code == 200
    to_approved(c, d_app)
    assert post(c, "dan", d_rev, "submit", {"comment": "please review"}).status_code == 200
    for did, word in ((d_rel, "RELEASED"), (d_app, "APPROVED"), (d_rev, "IN_REVIEW")):
        pv = get_ok(c, f"/api/designs/{did}/delete-preview")
        assert not pv["can_delete"] and pv["blockers"][0]["code"] == "DELETE_BLOCKED_RELEASED" and word in pv["blockers"][0]["message"]
        r = delete(c, "designs", did)
        d = r.json()["detail"]
        assert r.status_code == 409 and d["code"] == "DELETE_BLOCKED_RELEASED" and d["blockers"][0]["id"] == did
        assert "release workflow" in d["hint"] and "withdraw" in d["hint"].lower()
        assert get_ok(c, f"/api/designs/{did}")["id"] == did                          # untouched
    # the whole project and the upload they are built from are refused too, listing every blocker
    for kind, tid in (("projects", c.pid), ("uploads", uid)):
        r = delete(c, kind, tid, **({"also_dependents": "true"} if kind == "uploads" else {}))
        assert r.status_code == 409 and r.json()["detail"]["code"] == "DELETE_BLOCKED_RELEASED"
        assert sorted(b["id"] for b in r.json()["detail"]["blockers"]) == sorted([d_rel, d_app, d_rev])
    # a recalled / draft version is deletable; the recalled one keeps its release history, so it can never be purged
    assert post(c, "dan", d_rev, "recall", {"comment": "not yet"}).status_code == 200
    assert delete(c, "designs", d_draft).status_code == 200
    b = delete(c, "designs", d_rev).json()["batch"]
    pb = [x for x in get_ok(c, "/api/trash")["batches"] if x["batch"] == b][0]
    assert pb["restorable"] and not pb["purgeable"] and pb["purge_blockers"][0]["code"] == "PURGE_BLOCKED_RELEASE_HISTORY"
    r = purge(c, b, "v3")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "PURGE_BLOCKED"
    # withdrawing a release does not make it deletable: the release record is evidence
    assert post(c, "bea", d_rel, "withdraw", {"comment": "recalled from use, defect found"}).status_code in (200, 422)
    assert delete(c, "designs", d_rel).status_code == 409


def test_change_request_references_block_the_delete_until_closed(env):
    c = env
    uid = mk_upload(c, c.pid)
    d1, d2 = mk_design(c, c.pid, uid), mk_design(c, c.pid, uid)
    r = c.post(f"/api/designs/{d1}/change-requests", json={"title": "Bigger battery", "reason": "Needs more endurance for the mission.",
                                                           "patch": {"battery": "4S -> 6S"}, "new_design_id": d2}, headers=c.H["dan"])
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    for did in (d1, d2):
        r = delete(c, "designs", did)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "DELETE_BLOCKED_CHANGE_REQUEST", r.text
    assert delete(c, "projects", c.pid).status_code == 409
    # closed: the version can go to the trash; the closed request is hidden with it and comes back with it; purge stays refused
    assert c.patch(f"/api/change-requests/{cid}", json={"status": "closed", "note": "dropped", "updated_by": "x"}, headers=c.H["dan"]).status_code == 200
    b = delete(c, "designs", d2).json()["batch"]
    assert get_ok(c, f"/api/projects/{c.pid}/change-requests") == []
    assert c.get(f"/api/change-requests/{cid}", headers=c.H["root"]).status_code == 404
    pb = [x for x in get_ok(c, "/api/trash")["batches"] if x["batch"] == b][0]
    assert not pb["purgeable"] and pb["purge_blockers"][0]["code"] == "PURGE_BLOCKED_CHANGE_REQUEST"
    assert c.post(f"/api/trash/{b}/restore", headers=c.H["eng"]).status_code == 200
    assert [x["id"] for x in get_ok(c, f"/api/projects/{c.pid}/change-requests")] == [cid]


# ---------------------------------------------------------------- permissions
def test_permissions_per_role(env):
    c = env
    uid = mk_upload(c, c.pid)
    d = mk_design(c, c.pid, uid)
    assert c.delete(f"/api/designs/{d}").status_code == 401                                             # not signed in
    for who in ("vic", "rita", "alex"):                                                                  # no 'trash' permission
        r = delete(c, "designs", d, who=who)
        assert r.status_code == 403 and "'trash'" in r.json()["detail"], who
        assert c.post("/api/trash/x/restore", headers=c.H[who]).status_code == 403
        assert c.get(f"/api/designs/{d}/delete-preview", headers=c.H[who]).status_code == 200             # dry run is read-only
    for who in ("dan", "eng", "root"):                                                                   # designer, engineer, admin may trash
        pid = mk_project(c, f"P-{who}")
        assert delete(c, "projects", pid, who=who).status_code == 200, who
    # purge: admin only
    b = delete(c, "designs", d).json()["batch"]
    for who in ("dan", "eng", "vic", "rita"):
        r = purge(c, b, "v1", who=who)
        assert r.status_code == 403 and "'purge'" in r.json()["detail"], who
        assert c.request("DELETE", "/api/trash", headers=c.H[who]).status_code == 403
    assert purge(c, b, "v1", who="root").status_code == 200
    # the actor comes from the login, never from the request
    r = c.request("DELETE", f"/api/projects/{c.pid}?reason=x", headers=c.H["dan"], json={"deleted_by": "somebody-else", "created_by": "mallory"})
    assert r.json()["deleted_by"] == "dan"


def test_trashing_is_audited_and_the_chain_verifies(env):
    c = env
    t = tree(c)
    bt = delete(c, "projects", t["master"], reason="test").json()["batch"]
    assert delete(c, "designs", t["d_wing"]).status_code == 410                      # already in the trash
    assert c.post(f"/api/trash/{bt}/restore", headers=c.H["eng"]).status_code == 200
    with c.app.state.sm() as s:
        acts = [(e.action, e.actor, e.entity_type) for e in s.query(audit.AuditEntry).order_by(audit.AuditEntry.seq) if e.action.startswith(("trash", "refused", "denied", "api DELETE"))]
        assert ("trash.moved", "eng", "project") in acts and ("trash.restored", "eng", "project") in acts
        assert not any(a[0].startswith("api DELETE") for a in acts)                  # one rich entry, no duplicate generic one
        assert audit.verify_chain(s)["ok"]
    # a refused delete (viewer) is audited as 'denied'
    delete(c, "projects", c.pid, who="vic")
    with c.app.state.sm() as s:
        assert any(e.action == "denied DELETE /api/projects/{pid}" and e.actor == "vic" for e in s.query(audit.AuditEntry))
        assert audit.verify_chain(s)["ok"]


# ---------------------------------------------------------------- delete forever
def test_purge_needs_the_exact_name_removes_files_and_leaves_a_tombstone(env):
    c = env
    t = tree(c)
    uploads = [c.st.state_dir / "uploads" / str(t["u_wing"]), c.st.state_dir / "uploads" / str(t["u_tail"])]
    designs = [c.st.state_dir / "designs" / str(t["d_wing"]), c.st.state_dir / "designs" / str(t["d_tail"])]
    outside = c.st.state_dir / "uploads" / "keep-me.txt"
    outside.write_text("not part of any batch")
    survivor = mk_upload(c, c.pid, "survivor.step")
    assert all(p.exists() for p in uploads + designs)
    # not in the trash yet: no batch to purge
    assert purge(c, "project-1-x", "Master UAV").status_code == 404
    b = delete(c, "projects", t["master"]).json()["batch"]
    r = purge(c, b, "master uav")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "CONFIRM_NAME_MISMATCH" and all(p.exists() for p in uploads + designs)
    assert c.request("DELETE", f"/api/trash/{b}", headers=c.H["root"]).status_code == 422                # no body at all
    r = purge(c, b, "Master UAV")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["counts"]["projects"] == 3 and out["files_left"] == [] and out["files_removed"] >= 4 and len(out["files_sha256"]) == 64
    assert not any(p.exists() for p in uploads + designs)
    assert outside.exists() and (c.st.state_dir / "uploads" / str(survivor)).exists()                     # nothing else was touched
    with c.app.state.sm() as s:
        for model, ids in ((Project, [t["master"], t["wing"], t["tail"]]), (Upload, [t["u_wing"], t["u_tail"]]), (Design, [t["d_wing"], t["d_tail"]])):
            assert s.query(model).execution_options(include_trashed=True).filter(model.id.in_(ids)).count() == 0
        assert s.query(Part).execution_options(include_trashed=True).filter(Part.upload_id.in_([t["u_wing"], t["u_tail"]])).count() == 0
        assert s.query(DesignPart).execution_options(include_trashed=True).filter(DesignPart.design_id.in_([t["d_wing"], t["d_tail"]])).count() == 0
        tomb = [e for e in s.query(audit.AuditEntry).order_by(audit.AuditEntry.seq) if e.action == "trash.purged"]
        assert len(tomb) == 1 and tomb[0].actor == "root" and tomb[0].entity_id == str(t["master"])
        dt = tomb[0].detail
        assert dt["name"] == "Master UAV" and dt["counts"]["designs"] == 2 and dt["files_sha256"] == out["files_sha256"] and dt["deleted_by"] == "eng"
        assert {u["filename"] for u in dt["uploads"]} == {"wing.step", "tail.step"} and all(u["sha256"] == "ab" * 32 for u in dt["uploads"])
        assert audit.verify_chain(s)["ok"]
    assert get_ok(c, "/api/trash")["count"] == 0
    assert c.get(f"/api/projects/{t['master']}", headers=c.H["root"]).status_code == 404                 # gone for good


def test_purge_refuses_released_items_and_empty_trash_reports_skipped(env):
    c = env
    uid = mk_upload(c, c.pid)
    d_ok, d_rel = mk_design(c, c.pid, uid), mk_design(c, c.pid, uid)
    to_approved(c, d_rel)
    assert post(c, "bea", d_rel, "release").status_code == 200
    # a released design can never be trashed, so reach the trash through a project that held only a draft ...
    p2 = mk_project(c, "Scratch")
    u2 = mk_upload(c, p2)
    d2 = mk_design(c, p2, u2)
    p3 = mk_project(c, "Empty one")
    assert delete(c, "projects", p2).status_code == 200 and delete(c, "projects", p3).status_code == 200
    assert delete(c, "designs", d_ok).status_code == 200
    # ... and force a release record onto the trashed design (as if released before) to prove the purge guard itself
    from dronecad.app.accounts_db import ReleaseRecord
    with c.app.state.sm() as s:
        s.add(ReleaseRecord(design_id=d2, record={}, record_sha256="0" * 64, zip_sha256="1" * 64))
        s.commit()
    tr = get_ok(c, "/api/trash")
    by = {b["name"]: b for b in tr["batches"]}
    assert by["Scratch"]["purgeable"] is False and by["Scratch"]["purge_blockers"][0]["code"] == "PURGE_BLOCKED_RELEASED"
    assert by["Empty one"]["purgeable"] and by["v1"]["purgeable"]
    r = purge(c, by["Scratch"]["batch"], "Scratch")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "PURGE_BLOCKED"
    r = c.request("DELETE", "/api/trash", headers=c.H["root"])
    assert r.status_code == 200
    out = r.json()
    assert sorted(x["name"] for x in out["purged"]) == ["Empty one", "v1"]
    assert [x["name"] for x in out["skipped"]] == ["Scratch"] and "release record" in out["skipped"][0]["reasons"][0]
    assert [b["name"] for b in get_ok(c, "/api/trash")["batches"]] == ["Scratch"]
    assert (c.st.state_dir / "uploads" / str(u2)).exists()                                  # the protected batch kept its files
    with c.app.state.sm() as s:
        assert audit.verify_chain(s)["ok"]
        assert any(e.action == "trash.emptied" for e in s.query(audit.AuditEntry))


def test_purge_path_safety_never_follows_a_symlink(env, tmp_path):
    c = env
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep")
    uid = mk_upload(c, c.pid, "linked.step")
    link_dir = c.st.state_dir / "uploads" / str(uid)
    shutil.rmtree(link_dir)
    try:
        link_dir.symlink_to(victim, target_is_directory=True)                              # a planted link where the upload folder should be
    except OSError as e:                                                                   # Windows without Developer Mode / admin: WinError 1314
        pytest.skip(f"cannot create symlinks here: {e}")
    b = delete(c, "uploads", uid).json()["batch"]
    assert purge(c, b, "linked.step").status_code == 200
    assert (victim / "precious.txt").read_text() == "keep"


# ---------------------------------------------------------------- visibility in aggregations
def test_trashed_items_leave_pickers_totals_and_aggregations(env):
    c = env
    t = tree(c)
    assert {x["id"] for x in get_ok(c, f"/api/projects/{t['wing']}/designs")} == {t["d_wing"]}
    with c.app.state.sm() as s:
        from dronecad.variants.db import VariantSet
        s.add(VariantSet(project_id=t["wing"], upload_id=t["u_wing"], name="Wing variants", source_kind="design", source={}, reference_variant="a",
                         variants=[], ruleset_id="x", created_by="dan"))
        s.commit()
    assert delete(c, "uploads", t["u_wing"]).status_code == 409                      # the variant set and the design depend on it
    pv = get_ok(c, f"/api/uploads/{t['u_wing']}/delete-preview")
    assert {u["kind"] for u in pv["used_by"]} == {"design", "variant_set"}
    r = delete(c, "uploads", t["u_wing"], also_dependents="true")
    assert r.status_code == 200 and r.json()["counts"]["variant_sets"] == 1
    with c.app.state.sm() as s:
        assert s.query(Part).filter(Part.upload_id == t["u_wing"]).count() == 0       # parts of a trashed upload are invisible
        from dronecad.variants.db import VariantSet
        assert s.query(VariantSet).count() == 0
    assert get_ok(c, f"/api/projects/{t['master']}/tree")["total"]["designs"] == 1
    assert get_ok(c, "/api/dashboard")["stats"]["parts"] == 1
    # the restored upload brings its variant set back
    assert c.post(f"/api/trash/{r.json()['batch']}/restore", headers=c.H["eng"]).status_code == 200
    with c.app.state.sm() as s:
        assert s.query(VariantSet).count() == 1 and s.query(Part).filter(Part.upload_id == t["u_wing"]).count() == 1


def test_inbox_and_design_lists_skip_trashed(env):
    c = env
    uid = mk_upload(c, c.pid)
    d = mk_design(c, c.pid, uid)
    assert post(c, "dan", d, "submit", {"comment": "ready"}).status_code == 200
    assert [x["design_id"] for x in get_ok(c, "/api/release/inbox")] == [d]
    assert post(c, "dan", d, "recall", {"comment": "oops"}).status_code == 200
    assert delete(c, "designs", d).status_code == 200
    assert get_ok(c, "/api/release/inbox") == []


# ---------------------------------------------------------------- migration of a database made before the trash existed
def test_old_database_is_migrated_without_data_loss(tmp_path):
    """A database created by the previous version (no soft-delete columns) opens, keeps every row, and the trash works on it."""
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE projects (id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL, created_at DATETIME, parent_id INTEGER, kind VARCHAR(10), code VARCHAR(20), description VARCHAR(1000), cg_target JSON);
    CREATE TABLE uploads (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, filename VARCHAR(300) NOT NULL, ext VARCHAR(10) NOT NULL, sha256 VARCHAR(64) NOT NULL,
        status VARCHAR(30), part_hint VARCHAR(30), error JSON, ingest JSON, confirm JSON, ruleset_id VARCHAR(30), created_at DATETIME);
    CREATE TABLE designs (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, upload_id INTEGER NOT NULL, number INTEGER NOT NULL, method VARCHAR(20) NOT NULL,
        status VARCHAR(20), state VARCHAR(20), options JSON, ruleset_id VARCHAR(30), kernel JSON, summary JSON, findings JSON, notes JSON, plates JSON, error JSON,
        created_by VARCHAR(100), created_at DATETIME);
    INSERT INTO projects (id, name, created_at, kind, code, description) VALUES (1, 'Old wing project', '2026-01-01 00:00:00', 'project', '', '');
    INSERT INTO uploads (id, project_id, filename, ext, sha256, status, part_hint, created_at) VALUES (1, 1, 'old.step', '.step', 'aa', 'READY', 'auto', '2026-01-01 00:00:00');
    INSERT INTO designs (id, project_id, upload_id, number, method, status, state, options, created_by, created_at)
        VALUES (1, 1, 1, 1, 'print', 'READY', 'DRAFT', '{}', 'dan', '2026-01-02 00:00:00');
    """)
    con.commit()
    con.close()
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    mk = lambda: Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{db}", auth="off")
    c = TestClient(create_app(mk()))
    assert c.get("/api/projects").json()[0]["name"] == "Old wing project"
    assert c.get("/api/designs/1").json()["number"] == 1 and c.get("/api/uploads/1").json()["filename"] == "old.step"
    cols = {r[1] for t in ("projects", "uploads", "designs") for r in sqlite3.connect(db).execute(f"PRAGMA table_info({t})")}
    assert {"deleted_at", "deleted_by", "deleted_reason", "trash_batch"} <= cols
    r = c.delete("/api/projects/1")
    assert r.status_code == 200 and c.get("/api/projects").json() == [] and c.get("/api/designs/1").status_code == 410
    assert c.post(f"/api/trash/{r.json()['batch']}/restore").status_code == 200
    # starting again on the migrated file is idempotent and still has the data
    c2 = TestClient(create_app(mk()))
    assert c2.get("/api/projects").json()[0]["name"] == "Old wing project" and c2.get("/api/designs/1").json()["number"] == 1


def test_auth_off_works_and_names_the_actor(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth="off")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Dev"}).json()["id"]
    r = c.delete(f"/api/projects/{pid}")
    assert r.status_code == 200 and r.json()["deleted_by"] == "anonymous"
    assert c.get("/api/trash").json()["batches"][0]["name"] == "Dev"
