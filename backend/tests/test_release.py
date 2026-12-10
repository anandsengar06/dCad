"""Release sign-off: the one-person Release (shipped policy REL-SOD-001) in auth on / off / desktop local mode, and the
multi-step flow with a company-configured two-person policy (separation of duties): blocking checks and waivers, frozen versions, the release record and
its hashes, supersede/withdraw, the approvals inbox, and the hash-chained audit trail (verification + tamper detection).

Most tests use stored design rows with a small package on disk (fast). test_release_of_a_generated_design builds a real
printed wing (heavy CAD): run this file under the heavy-test lock."""
import hashlib
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from dronecad.app.db import Design, Upload
from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

PW = "correct horse battery"
FAIL = {"check": "print.wall", "status": "FAIL", "rule_id": "STR-SKN-001", "rule_version": 1, "part_no": "WNG-R-S01",
        "location_mm": None, "message": "Wall thinner than the minimum", "suggested_fix": "thicken"}
PASS = {**FAIL, "status": "PASS", "check": "print.fit", "message": "fits"}


SHIPPED_POLICY = ("  required_reviews_count: 0\n", "  author_may_review: true\n", "  author_may_approve: true\n", "  submitter_may_approve: true\n")


def two_person_policy(cfg):
    """A company that configures separation of duties in its own roles.yaml (the shipped policy is one person)."""
    p = cfg / "rules" / "roles.yaml"
    t = p.read_text()
    for line in SHIPPED_POLICY:
        assert line in t, line
        t = t.replace(line, line.replace("true", "false").replace(": 0", ": 1"))
    p.write_text(t)


def make_env(tmp_path, *, strict: bool):
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    if strict:
        two_person_policy(cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/t.db", auth="on")
    c = TestClient(create_app(st))
    root = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW}).json()["token"]
    c.cookies.clear()
    H = {"root": {"Authorization": f"Bearer {root}"}}
    for name, role in (("dan", "designer"), ("rita", "reviewer"), ("alex", "approver"), ("bea", "approver"), ("vic", "viewer")):
        assert c.post("/api/users", json={"username": name, "display_name": name.title(), "role": role, "password": PW}, headers=H["root"]).status_code == 201
        H[name] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": name, "password": PW}).json()["token"]}
        c.cookies.clear()
    c.H, c.st = H, st
    c.pid = c.post("/api/projects", json={"name": "Wing"}, headers=H["dan"]).json()["id"]
    return c


@pytest.fixture()
def env(tmp_path):
    """Auth on, with a company-configured two-person policy: the multi-step submit / review / approve / release flow."""
    return make_env(tmp_path, strict=True)


@pytest.fixture()
def one(tmp_path):
    """Auth on, shipped policy: one person releases their own design."""
    return make_env(tmp_path, strict=False)


def fake_design(c, *, author="dan", findings=(PASS,), ruleset_id=None, upload_id=None, files=None):
    """A READY design version with a small package (files + manifest.json) on disk, as the generator leaves it."""
    with c.app.state.sm() as s:
        if upload_id is None:
            up = Upload(project_id=c.pid, filename="wing.step", ext=".step", sha256="ab" * 32, status="READY")
            s.add(up); s.flush(); upload_id = up.id
        n = s.query(Design).filter(Design.project_id == c.pid).count() + 1
        d = Design(project_id=c.pid, upload_id=upload_id, number=n, method="print", status="READY", created_by=author,
                   ruleset_id=ruleset_id or c.app.state.rules.active.ruleset_id, findings=list(findings), options={},
                   summary={"findings": {k: sum(1 for f in findings if f["status"] == k) for k in ("PASS", "WARN", "FAIL")}})
        s.add(d); s.commit(); did = d.id
    pkg = c.st.state_dir / "designs" / str(did) / "package"
    (pkg / "parts").mkdir(parents=True)
    for rel, txt in (files or {"bom.csv": f"part_no,qty\nWNG-{did},1\n", "parts/WNG.step": f"ISO-10303-21; design {did}", "README.txt": "DRAFT"}).items():
        (pkg / rel).write_text(txt)
    man = {"design": {"id": did}, "files": {q.relative_to(pkg).as_posix(): hashlib.sha256(q.read_bytes()).hexdigest()
                                            for q in sorted(pkg.rglob("*")) if q.is_file()}}
    (pkg / "manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True))
    return did, upload_id


def post(c, who, did, step, body=None):
    return c.post(f"/api/designs/{did}/release/{step}", json=body if body is not None else {}, headers=c.H[who])


def status(c, did, who="vic"):
    return c.get(f"/api/designs/{did}/release", headers=c.H[who]).json()


WAIVE_PH = {"blocker": "placeholder_rules", "reason": "Prototype test article only; placeholder rules accepted by engineering for ground test."}


def to_approved(c, did, approver="alex"):
    assert post(c, "dan", did, "submit", {"comment": "ready for review"}).status_code == 200
    assert post(c, "rita", did, "review", {"decision": "approve", "comment": "Checked BOM and findings."}).status_code == 200
    assert post(c, approver, did, "waivers", WAIVE_PH).status_code == 200
    r = post(c, approver, did, "approve", {"comment": "go"})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- happy path + record
def test_full_sign_off_and_release_record(env):
    c = env
    did, _ = fake_design(c)
    st = status(c, did)
    assert st["state"] == "READY" and st["author"] == "dan" and "RULE-CHECKED ONLY" in st["warning"]
    assert c.get(f"/api/designs/{did}", headers=c.H["vic"]).json()["state"] == "READY"
    # viewer and reviewer cannot submit; the designer can
    assert post(c, "vic", did, "submit").status_code == 403
    r = post(c, "dan", did, "submit", {"comment": "ready for review"})
    assert r.status_code == 200 and r.json()["state"] == "IN_REVIEW" and r.json()["submitted_by"] == "dan"
    # approval is blocked until a review and the placeholder waiver exist
    r = post(c, "alex", did, "approve")
    assert r.status_code == 409 and "RELEASE_BLOCKED" in r.json()["detail"] and "missing_reviews" in r.json()["detail"] and "placeholder_rules" in r.json()["detail"]
    r = post(c, "rita", did, "review", {"decision": "approve", "comment": ""})
    assert r.status_code == 422 and "COMMENT_REQUIRED" in r.json()["detail"]
    assert post(c, "rita", did, "review", {"decision": "approve", "comment": "Checked BOM and findings."}).status_code == 200
    assert post(c, "rita", did, "review", {"decision": "approve", "comment": "again"}).status_code == 409
    r = post(c, "alex", did, "waivers", {"blocker": "placeholder_rules", "reason": "fine"})
    assert r.status_code == 422 and "at least 20" in r.json()["detail"]
    assert post(c, "rita", did, "waivers", WAIVE_PH).status_code == 403                 # reviewers cannot waive
    st = post(c, "alex", did, "waivers", WAIVE_PH).json()
    ph = next(b for b in st["blockers"] if b["kind"] == "placeholder_rules")
    assert ph["waived"] and ph["waiver"]["actor"] == "alex"
    st = post(c, "alex", did, "approve", {"comment": "go"}).json()
    assert st["state"] == "APPROVED" and st["frozen"] and st["actions"]["release"]["allowed"] is True    # actions are for the caller (alex)
    # frozen: no edits to point masses / components / control surfaces
    for m, url, body in (("put", "point-masses", {"point_masses": [], "updated_by": "x"}), ("post", "components", {"components": [], "created_by": "x"}),
                         ("post", "control-surfaces", {"control_surfaces": [], "created_by": "x"})):
        r = getattr(c, m)(f"/api/designs/{did}/{url}", json=body, headers=c.H["root"])
        assert r.status_code == 409 and "DESIGN_FROZEN" in r.json()["detail"] and "new-version" in r.json()["detail"], url
    r = post(c, "bea", did, "release")
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["state"] == "RELEASED" and st["release_record"]["released_by"]["username"] == "bea"
    # the record
    rec = c.get(f"/api/designs/{did}/release/record", headers=c.H["vic"]).json()
    R = rec["record"]
    assert R["design"]["id"] == did and R["design"]["version"] == 1 and R["ruleset_id"] == c.app.state.rules.active.ruleset_id
    assert R["design"]["author"]["username"] == "dan" and R["submitted"]["by"]["username"] == "dan"
    assert [x["by"]["username"] for x in R["reviews"]] == ["rita"] and [x["by"]["username"] for x in R["approvals"]] == ["alex"]
    assert R["waivers"][0]["blocker"] == "placeholder_rules" and R["waivers"][0]["reason"] == WAIVE_PH["reason"]
    assert R["findings_summary"] == {"PASS": 1, "WARN": 0, "FAIL": 0} and "airworthiness certification" in R["warning"]
    assert "roles.yaml" in R["placeholder_rule_files"]
    # hashes in the record match the released files, which match the generator's manifest
    z = c.get(f"/api/designs/{did}/export", headers=c.H["vic"])
    assert z.status_code == 403                                                          # viewer: no export permission
    z = c.get(f"/api/designs/{did}/export", headers=c.H["dan"])
    assert z.status_code == 200 and "RELEASED" in z.headers["content-disposition"]
    assert hashlib.sha256(z.content).hexdigest() == rec["zip_sha256"]
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    for name, sha in R["package"]["files"].items():
        assert hashlib.sha256(zf.read(name)).hexdigest() == sha, name
    man = json.loads(zf.read("manifest.json"))
    assert all(R["package"]["files"][k] == v for k, v in man["files"].items())
    assert json.loads(zf.read("release_record.json")) == R
    assert hashlib.sha256(zf.read("release_record.json")).hexdigest() == rec["record_sha256"]
    md = zf.read("release_record.md").decode()
    assert "NOT an airworthiness certification" in md and "placeholder_rules" in md and "Bea (bea)" in md
    md2 = c.get(f"/api/designs/{did}/release/record.md", headers=c.H["dan"])
    assert md2.status_code == 200 and md2.text == md
    # release is final: changing the working package later does not change the released download
    (c.st.state_dir / "designs" / str(did) / "package" / "bom.csv").write_text("tampered")
    assert c.get(f"/api/designs/{did}/export", headers=c.H["dan"]).content == z.content
    # the audit trail has every step with who and from which state, and verifies
    ent = c.get("/api/audit", params={"entity_type": "design", "entity_id": did}, headers=c.H["vic"]).json()["entries"]
    steps = [(e["action"], e["actor"], e["from_state"], e["to_state"]) for e in reversed(ent) if e["action"].startswith("design.")]
    assert steps == [("design.submit", "dan", "READY", "IN_REVIEW"), ("design.review.approve", "rita", "IN_REVIEW", "IN_REVIEW"),
                     ("design.waiver", "alex", "IN_REVIEW", "IN_REVIEW"), ("design.approve", "alex", "IN_REVIEW", "APPROVED"),
                     ("design.release", "bea", "APPROVED", "RELEASED")]
    assert any(e["action"].startswith("refused PUT") for e in ent)                       # refused edits are audited too
    v = c.get("/api/audit/verify", headers=c.H["vic"]).json()
    assert v["ok"] and v["entries"] > 10


# ---------------------------------------------------------------- separation of duties (company-configured two-person policy)
def test_author_cannot_review_or_approve_and_submitter_cannot_approve(env):
    c = env
    did, _ = fake_design(c, author="root")                     # root is admin: has every permission, still bound by SoD
    assert post(c, "root", did, "submit").status_code == 200
    r = post(c, "root", did, "review", {"decision": "approve", "comment": "my own work is fine"})
    assert r.status_code == 403 and "SEPARATION_OF_DUTIES" in r.json()["detail"] and "author" in r.json()["detail"]
    assert post(c, "rita", did, "review", {"decision": "approve", "comment": "ok by me"}).status_code == 200
    r = post(c, "root", did, "waivers", WAIVE_PH)
    assert r.status_code == 403 and "SEPARATION_OF_DUTIES" in r.json()["detail"]
    r = post(c, "root", did, "approve")
    assert r.status_code == 403 and "SEPARATION_OF_DUTIES" in r.json()["detail"] and "author_may_approve" in r.json()["detail"]
    st = status(c, did, "root")
    assert not st["actions"]["approve"]["allowed"] and "SEPARATION_OF_DUTIES" in st["actions"]["approve"]["reason"]
    # submitter: dan authors, root submits; root still cannot approve
    did2, _ = fake_design(c, author="dan")
    assert post(c, "root", did2, "submit").status_code == 200
    assert post(c, "rita", did2, "review", {"decision": "approve", "comment": "fine"}).status_code == 200
    r = post(c, "root", did2, "approve")
    assert r.status_code == 403 and "submitted" in r.json()["detail"] and "submitter_may_approve" in r.json()["detail"]
    # an author matched by display name (legacy free-text created_by) is still the author
    did3, _ = fake_design(c, author="Alex")
    assert post(c, "dan", did3, "submit").status_code == 200
    assert post(c, "rita", did3, "review", {"decision": "approve", "comment": "fine"}).status_code == 200
    assert post(c, "alex", did3, "approve").json()["detail"].startswith("SEPARATION_OF_DUTIES")
    # the same approver cannot count twice; two approvals required -> two different people
    roles_yaml = c.st.config_dir / "rules" / "roles.yaml"
    mgr = c.app.state.rules
    p = mgr.propose("roles.yaml", roles_yaml.read_text().replace("required_approvals_count: 1", "required_approvals_count: 2"), "root")
    mgr.approve(p.proposal_id, "bea"); mgr.activate(p.proposal_id)
    did4, _ = fake_design(c)
    assert post(c, "dan", did4, "submit").status_code == 200
    assert post(c, "rita", did4, "review", {"decision": "approve", "comment": "fine"}).status_code == 200
    assert post(c, "alex", did4, "waivers", WAIVE_PH).status_code == 200
    assert post(c, "alex", did4, "approve").json()["state"] == "IN_REVIEW"
    assert "ALREADY_APPROVED" in post(c, "alex", did4, "approve").json()["detail"]
    assert post(c, "bea", did4, "approve").json()["state"] == "APPROVED"


# ---------------------------------------------------------------- blockers and waivers
def test_blocked_by_fail_and_stale_rules_until_waived(env):
    c = env
    did, _ = fake_design(c, findings=(PASS, FAIL), ruleset_id="rs-000000000000")
    assert post(c, "dan", did, "submit").status_code == 200
    assert post(c, "rita", did, "review", {"decision": "approve", "comment": "seen the FAIL; approver to decide"}).status_code == 200
    st = status(c, did)
    kinds = {b["kind"]: b for b in st["blockers"]}
    assert {"fail_findings", "stale_rules", "placeholder_rules", "missing_approvals"} <= set(kinds)
    assert kinds["fail_findings"]["items"][0]["rule_id"] == "STR-SKN-001" and kinds["fail_findings"]["waivable"]
    r = post(c, "alex", did, "approve")
    assert r.status_code == 409 and "fail_findings" in r.json()["detail"] and "stale_rules" in r.json()["detail"]
    assert post(c, "alex", did, "waivers", WAIVE_PH).status_code == 200
    assert post(c, "alex", did, "waivers", {"blocker": "fail_findings", "reason": "Skin wall FAIL accepted: part is a non-flying fit check article."}).status_code == 200
    r = post(c, "alex", did, "approve")
    assert r.status_code == 409 and "stale_rules" in r.json()["detail"] and "fail_findings" not in r.json()["detail"]
    assert post(c, "alex", did, "waivers", {"blocker": "stale_rules", "reason": "Rule change since generation only touched unrelated component files."}).status_code == 200
    assert post(c, "alex", did, "approve").json()["state"] == "APPROVED"
    # the stale-rules waiver is bound to the active rule set it was granted against: a further rule change blocks release again
    mgr = c.app.state.rules
    mat = c.st.config_dir / "rules" / "materials.yaml"
    p = mgr.propose("materials.yaml", mat.read_text().replace("density_kg_m3: 1550", "density_kg_m3: 1551"), "root")
    mgr.approve(p.proposal_id, "bea"); mgr.activate(p.proposal_id)
    r = post(c, "bea", did, "release")
    assert r.status_code == 409 and "stale_rules" in r.json()["detail"]
    assert post(c, "bea", did, "waivers", {"blocker": "stale_rules", "reason": "Material density change is irrelevant for this PETG part (re-checked)."}).status_code == 200
    r = post(c, "bea", did, "release")
    assert r.status_code == 200, r.text
    R = c.get(f"/api/designs/{did}/release/record", headers=c.H["vic"]).json()["record"]
    assert {w["blocker"] for w in R["waivers"]} == {"placeholder_rules", "fail_findings", "stale_rules"} and len(R["waivers"]) == 4
    assert R["fail_findings"][0]["rule_id"] == "STR-SKN-001" and R["findings_summary"]["FAIL"] == 1


def test_not_waivable_blocker_and_nothing_to_waive(env):
    c = env
    did, _ = fake_design(c)
    assert post(c, "dan", did, "submit").status_code == 200
    r = post(c, "alex", did, "waivers", {"blocker": "fail_findings", "reason": "x" * 30})
    assert r.status_code == 409 and "NOTHING_TO_WAIVE" in r.json()["detail"]
    roles_yaml = c.st.config_dir / "rules" / "roles.yaml"
    mgr = c.app.state.rules
    p = mgr.propose("roles.yaml", roles_yaml.read_text().replace("waivable_blockers: [fail_findings, stale_rules, placeholder_rules]",
                                                                 "waivable_blockers: [fail_findings, stale_rules]"), "root")
    mgr.approve(p.proposal_id, "bea"); mgr.activate(p.proposal_id)
    r = post(c, "alex", did, "waivers", WAIVE_PH)
    assert r.status_code == 403 and "NOT_WAIVABLE" in r.json()["detail"]


def test_reject_and_recall_return_to_ready(env):
    c = env
    did, _ = fake_design(c)
    assert post(c, "dan", did, "submit").status_code == 200
    r = post(c, "rita", did, "review", {"decision": "reject", "comment": "Hatch screws missing from the BOM."})
    assert r.json()["state"] == "READY" and r.json()["reviews"] == []
    assert post(c, "alex", did, "approve").status_code == 409
    assert c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [], "updated_by": "x"}, headers=c.H["dan"]).status_code != 409
    st = post(c, "dan", did, "submit").json()
    assert st["round"] == 2 and st["state"] == "IN_REVIEW"
    r = c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [], "updated_by": "x"}, headers=c.H["dan"])
    assert r.status_code == 409 and "Recall the submission" in r.json()["detail"]
    assert post(c, "vic", did, "recall").status_code == 403
    assert post(c, "dan", did, "recall", {"reason": "forgot the battery"}).json()["state"] == "READY"
    kinds = [e["kind"] for e in status(c, did)["timeline"]]
    assert kinds == ["submit", "review", "submit", "recall"]


# ---------------------------------------------------------------- supersede, withdraw, integrity, inbox, new version
def test_new_release_supersedes_previous_only_when_released(env):
    c = env
    d1, up = fake_design(c)
    to_approved(c, d1)
    assert post(c, "bea", d1, "release").status_code == 200
    d2, _ = fake_design(c, upload_id=up)
    to_approved(c, d2)
    assert status(c, d1)["state"] == "RELEASED"                    # v2 approved but not released yet
    other, _ = fake_design(c)                                      # another part: not superseded
    to_approved(c, other)
    assert post(c, "bea", other, "release").status_code == 200
    assert post(c, "bea", d2, "release").json()["state"] == "RELEASED"
    assert status(c, d1)["state"] == "SUPERSEDED" and status(c, other)["state"] == "RELEASED"
    R = c.get(f"/api/designs/{d2}/release/record", headers=c.H["vic"]).json()["record"]
    assert R["supersedes"] == [{"design_id": d1, "version": 1}]
    assert c.get(f"/api/designs/{d1}/export", headers=c.H["dan"]).status_code == 200          # superseded stays downloadable
    r = post(c, "alex", d2, "withdraw", {"reason": ""})
    assert r.status_code == 422
    assert post(c, "dan", d2, "withdraw", {"reason": "crack found"}).status_code == 403
    assert post(c, "alex", d2, "withdraw", {"reason": "Crack found in the spar joint during ground test."}).json()["state"] == "WITHDRAWN"


def test_release_refuses_a_package_that_differs_from_its_manifest(env):
    c = env
    did, _ = fake_design(c)
    to_approved(c, did)
    (c.st.state_dir / "designs" / str(did) / "package" / "bom.csv").write_text("edited by hand")
    r = post(c, "bea", did, "release")
    assert r.status_code == 409 and "PACKAGE_INTEGRITY_FAILED" in r.json()["detail"] and "bom.csv" in r.json()["detail"]
    assert status(c, did)["state"] == "APPROVED"


def test_inbox_and_new_version(env):
    c = env
    d1, _ = fake_design(c)
    d2, _ = fake_design(c)
    assert post(c, "dan", d1, "submit").status_code == 200
    box = c.get("/api/release/inbox", headers=c.H["rita"]).json()
    assert [x["design_id"] for x in box] == [d1] and box[0]["you_can"] == ["review"] and box[0]["submitted_by"] == "dan"
    assert "missing_reviews" in box[0]["blocking"]
    assert c.get("/api/release/inbox", headers=c.H["dan"]).json()[0]["you_can"] == []
    to_approved_from_review = post(c, "rita", d1, "review", {"decision": "approve", "comment": "fine"})
    assert to_approved_from_review.status_code == 200
    box = c.get("/api/release/inbox", headers=c.H["alex"]).json()
    assert "waive" in box[0]["you_can"] and "approve" not in box[0]["you_can"]        # placeholder rules must be waived first
    r = c.post(f"/api/designs/{d2}/new-version", headers=c.H["dan"])
    assert r.status_code == 201 and r.json()["previous_design_id"] == d2 and r.json()["number"] == 3
    with c.app.state.sm() as s:
        assert s.get(Design, r.json()["id"]).created_by == "dan"
    assert c.post(f"/api/designs/{d2}/new-version", headers=c.H["rita"]).status_code == 403


# ---------------------------------------------------------------- audit chain
def test_audit_chain_detects_tampering(env):
    c = env
    did, _ = fake_design(c)
    post(c, "dan", did, "submit")
    from sqlalchemy import text
    from dronecad.app import audit
    v = c.get("/api/audit/verify", headers=c.H["vic"]).json()
    assert v["ok"] and v["problems"] == []
    sm = c.app.state.sm
    with sm() as s:                                    # the database itself refuses edits ...
        with pytest.raises(Exception, match="APPEND_ONLY"):
            s.execute(text("UPDATE audit_log SET actor='mallory' WHERE seq=2")); s.commit()
        s.rollback()
        with pytest.raises(Exception, match="APPEND_ONLY"):
            s.execute(text("DELETE FROM audit_log WHERE seq=2")); s.commit()
        s.rollback()
    with sm() as s:                                    # ... and an attacker who drops the trigger is still caught
        s.execute(text("DROP TRIGGER audit_log_no_update")); s.execute(text("DROP TRIGGER audit_log_no_delete"))
        s.execute(text("UPDATE audit_log SET detail='{\"comment\": \"nothing to see\"}' WHERE seq=3")); s.commit()
    v = c.get("/api/audit/verify", headers=c.H["vic"]).json()
    assert not v["ok"] and v["problems"][0] == {"seq": 3, "code": "AUDIT_HASH_MISMATCH", "message": "entry 3 was altered after it was written"}
    with sm() as s:
        s.execute(text("DELETE FROM audit_log WHERE seq=5")); s.commit()
    codes = {(p["seq"], p["code"]) for p in c.get("/api/audit/verify", headers=c.H["vic"]).json()["problems"]}
    assert (6, "AUDIT_SEQ_GAP") in codes and (6, "AUDIT_CHAIN_BROKEN") in codes
    # CLI
    assert audit.main(["verify", "--db", c.st.database_url]) == 1


def test_audit_cli_ok(tmp_path, capsys):
    from dronecad.app import audit
    from dronecad.app.db import make_engine, make_sessionmaker
    from dronecad.app import accounts_db  # noqa: F401
    url = f"sqlite:///{tmp_path}/a.db"
    sm = make_sessionmaker(make_engine(url))
    with sm() as s:
        for i in range(3):
            audit.append(s, actor="a", action="x", detail={"i": i, "password": "hunter2"})
        assert "hunter2" not in json.dumps([audit.entry_dict(e) for e in s.query(accounts_db.AuditEntry)])
    assert audit.main(["verify", "--db", url]) == 0 and "audit chain OK: 3 entries" in capsys.readouterr().out


# ---------------------------------------------------------------- one person (shipped policy REL-SOD-001)
def now(c, did, body=None, headers=None):
    return c.post(f"/api/designs/{did}/release/now", json=body or {}, headers=headers or {})


def design_steps(c, did, headers=None):
    ent = c.get("/api/audit", params={"entity_type": "design", "entity_id": did}, headers=headers or {}).json()["entries"]
    return [(e["action"], e["actor"], e["from_state"], e["to_state"]) for e in reversed(ent) if e["action"].startswith("design.")]


def test_shipped_policy_is_one_person():
    from dronecad.rules.roles import default_roles
    pol = default_roles().release_policy
    assert pol.rule_id == "REL-SOD-001" and pol.required_reviews_count == 0 and pol.required_approvals_count == 1
    assert pol.author_may_review and pol.author_may_approve and pol.submitter_may_approve
    assert pol.block_on_fail_findings and pol.block_on_stale_rules and pol.block_on_placeholder_rules


def test_one_person_releases_own_design_auth_on(one):
    c = one
    did, _ = fake_design(c, author="root")
    st = status(c, did, "root")
    assert st["actions"]["release_now"]["allowed"] and st["you"] == {"recorded_as": "root", "name_field": False}
    assert not status(c, did, "vic")["actions"]["release_now"]["allowed"]
    assert now(c, did, headers=c.H["vic"]).status_code == 403                                  # viewers still cannot release
    # blockers still block: without the placeholder waiver nothing is written
    r = now(c, did, {"comment": "go"}, c.H["root"])
    assert r.status_code == 409 and "RELEASE_BLOCKED" in r.json()["detail"] and "placeholder_rules" in r.json()["detail"]
    r = now(c, did, {"waivers": [{"blocker": "placeholder_rules", "reason": "too short"}]}, c.H["root"])
    assert r.status_code == 422 and "COMMENT_REQUIRED" in r.json()["detail"]
    st = status(c, did, "root")
    assert st["state"] == "READY" and st["timeline"] == [] and design_steps(c, did, c.H["vic"]) == []    # all or nothing
    r = now(c, did, {"comment": "Own design, checked.", "waivers": [WAIVE_PH]}, c.H["root"])
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["state"] == "RELEASED" and st["release_record"]["released_by"]["username"] == "root"
    R = c.get(f"/api/designs/{did}/release/record", headers=c.H["vic"]).json()["record"]
    assert R["design"]["author"]["username"] == "root" and R["submitted"]["by"]["username"] == "root"
    assert [x["by"]["username"] for x in R["approvals"]] == ["root"] and R["reviews"] == []
    assert R["waivers"][0]["blocker"] == "placeholder_rules" and R["waivers"][0]["by"]["username"] == "root"
    assert R["release_policy"]["author_may_approve"] is True and "airworthiness certification" in R["warning"]
    assert design_steps(c, did, c.H["vic"]) == [("design.submit", "root", "READY", "IN_REVIEW"), ("design.waiver", "root", "IN_REVIEW", "IN_REVIEW"),
                                               ("design.approve", "root", "IN_REVIEW", "APPROVED"), ("design.release", "root", "APPROVED", "RELEASED")]
    assert c.get("/api/audit/verify", headers=c.H["vic"]).json()["ok"]
    # the separate steps work for one person too (no separation of duties): the author submits, approves and releases
    d2, _ = fake_design(c, author="dan")
    assert post(c, "root", d2, "submit").status_code == 200
    assert post(c, "root", d2, "waivers", WAIVE_PH).status_code == 200
    assert post(c, "root", d2, "approve").json()["state"] == "APPROVED"
    assert post(c, "root", d2, "release").json()["state"] == "RELEASED"


def test_one_person_blockers_still_block(one):
    c = one
    did, _ = fake_design(c, author="root", findings=(PASS, FAIL), ruleset_id="rs-000000000000")
    r = now(c, did, {"waivers": [WAIVE_PH]}, c.H["root"])
    assert r.status_code == 409 and "fail_findings" in r.json()["detail"] and "stale_rules" in r.json()["detail"]
    assert status(c, did)["state"] == "READY"
    r = now(c, did, {"waivers": [WAIVE_PH, {"blocker": "fail_findings", "reason": "Skin wall FAIL accepted: non-flying fit check article."},
                                 {"blocker": "stale_rules", "reason": "Rule change since generation only touched unrelated files."}]}, c.H["root"])
    assert r.status_code == 200 and r.json()["state"] == "RELEASED", r.text
    R = c.get(f"/api/designs/{did}/release/record", headers=c.H["vic"]).json()["record"]
    assert {w["blocker"] for w in R["waivers"]} == {"placeholder_rules", "fail_findings", "stale_rules"}
    assert R["fail_findings"][0]["rule_id"] == "STR-SKN-001"
    # a design that was not generated cannot be released at all, and a tampered package is refused
    with c.app.state.sm() as s:
        up = s.get(Design, did).upload_id
    d2, _ = fake_design(c, author="root", upload_id=up)
    with c.app.state.sm() as s:
        s.get(Design, d2).status = "FAILED"; s.commit()
    r = now(c, d2, {"waivers": [WAIVE_PH]}, c.H["root"])
    assert r.status_code == 409 and "RELEASE_WRONG_STATE" in r.json()["detail"] and "DRAFT" in r.json()["detail"]   # not generated: never releasable
    d3, _ = fake_design(c, author="root")
    (c.st.state_dir / "designs" / str(d3) / "package" / "bom.csv").write_text("edited by hand")
    r = now(c, d3, {"waivers": [WAIVE_PH]}, c.H["root"])
    assert r.status_code == 409 and "PACKAGE_INTEGRITY_FAILED" in r.json()["detail"]
    assert status(c, d3)["state"] == "READY" and status(c, d3)["timeline"] == []


def test_one_person_release_with_auth_off_records_the_typed_name(tmp_path):
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/t.db", auth="off")
    c = TestClient(create_app(st))
    c.st, c.pid = st, c.post("/api/projects", json={"name": "W"}).json()["id"]
    did, _ = fake_design(c, author="a")
    s0 = c.get(f"/api/designs/{did}/release").json()
    assert s0["actions"]["release_now"]["allowed"] and s0["you"] == {"recorded_as": "not named (authentication off)", "name_field": True}
    r = now(c, did, {"name": "Ana Engineer", "waivers": [WAIVE_PH]})
    assert r.status_code == 200 and r.json()["state"] == "RELEASED", r.text
    R = c.get(f"/api/designs/{did}/release/record").json()["record"]
    assert R["released_by"]["username"] == "Ana Engineer" and R["approvals"][0]["by"]["username"] == "Ana Engineer"
    assert [a for a, who, *_ in design_steps(c, did) if who == "Ana Engineer"] == ["design.submit", "design.waiver", "design.approve", "design.release"]
    d2, _ = fake_design(c, author="a")
    assert now(c, d2, {"waivers": [WAIVE_PH]}).json()["release_record"]["released_by"]["username"] == "not named (authentication off)"


def test_one_person_release_on_the_desktop_records_desktop_owner(tmp_path):
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/t.db", auth="local", local_user="Dana")
    c = TestClient(create_app(st))
    c.st, c.pid = st, c.post("/api/projects", json={"name": "W"}).json()["id"]
    owner = c.get("/api/auth/me").json()["user"]["username"]
    did, _ = fake_design(c, author=owner)
    s0 = c.get(f"/api/designs/{did}/release").json()
    assert s0["actions"]["release_now"]["allowed"] and s0["you"] == {"recorded_as": "Desktop owner", "name_field": True}
    r = now(c, did, {"waivers": [WAIVE_PH]})
    assert r.status_code == 200 and r.json()["state"] == "RELEASED", r.text
    assert r.json()["release_record"]["released_by"]["username"] == "Desktop owner"
    assert all(who == "Desktop owner" for _, who, *_ in design_steps(c, did))


def test_two_person_policy_still_works_and_refuses_the_one_step_release(env):
    c = env
    did, _ = fake_design(c, author="root")
    st = status(c, did, "root")
    assert not st["actions"]["release_now"]["allowed"] and "RELEASE_POLICY_NOT_ONE_PERSON" in st["actions"]["release_now"]["reason"]
    r = now(c, did, {"waivers": [WAIVE_PH]}, c.H["root"])
    assert r.status_code == 409 and "RELEASE_POLICY_NOT_ONE_PERSON" in r.json()["detail"]


# ---------------------------------------------------------------- heavy: a real generated design (CAD)
def test_release_of_a_generated_design(env):
    c = env
    with open(ROOT / "samples" / "cad" / "wing_rough.step", "rb") as f:
        up = c.post(f"/api/projects/{c.pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}, headers=c.H["dan"]).json()
    a = up["ingest"]["analysis"]
    assert c.post(f"/api/uploads/{up['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                  "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "x", "material_id": "epp_30"}, headers=c.H["dan"]).status_code == 200
    d = c.post(f"/api/uploads/{up['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "segments": 2,
                                                         "created_by": "spoofed"}, headers=c.H["dan"]).json()
    d = c.get(f"/api/designs/{d['id']}", headers=c.H["dan"]).json()
    assert d["status"] == "READY" and d["created_by"] == "dan" and d["state"] == "READY", d.get("error")
    did = d["id"]
    r = c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "battery", "mass_g": 50, "x_mm": 60, "y_mm": 0, "z_mm": 0}],
              "updated_by": "x"}, headers=c.H["dan"])
    assert r.status_code == 200
    assert post(c, "dan", did, "submit").status_code == 200
    assert post(c, "rita", did, "review", {"decision": "approve", "comment": "Plates and BOM checked."}).status_code == 200
    st = status(c, did, "alex")
    for b in st["blockers"]:
        if b["waivable"] and not b["waived"]:
            assert post(c, "alex", did, "waivers", {"blocker": b["kind"], "reason": "Ground-test article; accepted by engineering lead."}).status_code == 200
    assert post(c, "alex", did, "approve").json()["state"] == "APPROVED"
    r = post(c, "bea", did, "release")
    assert r.status_code == 200, r.text
    rec = c.get(f"/api/designs/{did}/release/record", headers=c.H["vic"]).json()
    zf = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export", headers=c.H["dan"]).content))
    files = rec["record"]["package"]["files"]
    assert "assembly.step" in files and "manifest.json" in files and any(k.startswith("plates/") for k in files)
    for name, sha in files.items():
        assert hashlib.sha256(zf.read(name)).hexdigest() == sha, name
    man = json.loads(zf.read("manifest.json"))
    assert all(files[k] == v for k, v in man["files"].items())
    assert c.get("/api/audit/verify", headers=c.H["vic"]).json()["ok"]
