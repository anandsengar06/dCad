"""Remember decisions across revisions (docs/REMEMBER_DECISIONS.md, rule CHG-REM-001): a new revision uploaded into the same project is
matched body by body (name + fingerprint stored at ingest) against the latest confirmed revision; the earlier answers are offered, nothing is
applied until one confirmation by a person, changed / new bodies must be answered, removed bodies are listed, units and orientation carry
only when the evidence agrees, the link and an audit entry are stored, and the result is deterministic.

Revision files are written at run time from samples/demo/make_mini_assembly_rev.py (nothing big is committed)."""
import importlib.util
import json
from pathlib import Path

import pytest

from conftest import CONFIG  # noqa: F401
from test_materials_library import mk

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "demo" / "mini_uav_assembly.step"
WING = ROOT / "samples" / "cad" / "wing_rough.step"
WING_M = ROOT / "samples" / "cad" / "wing_rough_in_metres.step"


def _builder():
    spec = importlib.util.spec_from_file_location("make_mini_assembly_rev", ROOT / "samples" / "demo" / "make_mini_assembly_rev.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.build


@pytest.fixture(scope="module")
def revs(tmp_path_factory):
    d = tmp_path_factory.mktemp("revs")
    build = _builder()
    out = {}
    for v in ("a", "b", "inch"):
        p = d / f"rev_{v}.step"
        build(str(p), v)
        out[v] = p
    return out


def upload(c, pid, path, name=None):
    r = c.post(f"/api/projects/{pid}/uploads", files={"file": (name or path.name, path.read_bytes())})
    assert r.status_code == 201, r.text
    up = r.json()
    assert up["status"] == "AWAITING_CONFIRMATION", up
    return up["id"]


def match(c, uid, **q):
    r = c.get(f"/api/uploads/{uid}/revision-match", params=q)
    assert r.status_code == 200, r.text
    return r.json()


def by_label(rows):
    return {r["label"]: r for r in rows}


def audit(c, action):
    return [e for e in c.get("/api/audit?limit=500").json()["entries"] if e["action"] == action]


def confirm_rev_a(c, uid):
    """Revision A's answers: role override, a skipped and a deleted body, a non-default material, a saved orientation turn."""
    bodies = [{"index": 6, "role": "core", "material_id": "eps_20"},          # B007 Rib 1: role + material by the person
              {"index": 12, "include": False},                                 # B013 Rib 7 skipped
              {"index": 22, "deleted": True, "deleted_reason": "not used"}]    # B023 Plate 2 deleted
    r = c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "epp_30", "bodies": bodies})
    assert r.status_code == 200 and r.json()["status"] == "READY", r.text
    r = c.put(f"/api/uploads/{uid}/orientation", json={"steps": ["Z+90"], "confirmed_by": "alice", "note": "rev A"})
    assert r.status_code == 200, r.text


def fake_make(c, uid, changes: dict[str, str]):
    """Record revision A's Make confirmation the way POST /make stores it (options.assembly_make), without running the generators."""
    from dronecad.app.db import Design, next_design_number
    plan = c.get(f"/api/uploads/{uid}/make-plan").json()
    parts = []
    for p in plan["parts"]:
        e = {k: p.get(k) for k in ("index", "label", "name", "part_no", "role", "choice", "choice_label", "process_family", "build", "reason", "rule_id")}
        if p["label"] in changes:
            e.update({"choice": changes[p["label"]], "choice_label": "Bought" if changes[p["label"]] == "bought" else changes[p["label"]],
                      "build": None if changes[p["label"]] == "bought" else "as_drawn", "changed_by_person": True})
        parts.append(e)
    sm = c.app.state.sm
    with sm() as s:
        up = s.get(__import__("dronecad.app.db", fromlist=["Upload"]).Upload, uid)
        d = Design(project_id=up.project_id, upload_id=uid, number=next_design_number(s, up.project_id), method="assembly", status="READY",
                   created_by="alice", options={"assembly_make": {"confirmed_by": "alice", "parts": parts, "plan_hash": plan["plan_hash"]}})
        s.add(d)
        s.commit()
        return d.id


# ---------------------------------------------------------------- same file twice
@pytest.fixture(scope="module")
def same(tmp_path_factory):
    c = mk(tmp_path_factory.mktemp("rem_same"))
    pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    a = upload(c, pid, SAMPLE, "uav_rev1.step")
    confirm_rev_a(c, a)
    fake_make(c, a, {"B003": "bought"})
    b = upload(c, pid, SAMPLE, "uav_rev2.step")
    return c, pid, a, b


def test_report_writes_nothing_and_everything_is_same(same):
    c, pid, a, b = same
    before = c.get(f"/api/uploads/{b}").json()
    r = match(c, b)
    assert r["source"]["upload_id"] == a and r["source"]["rev"] == 1 and r["rev"] == 2 and r["source"]["picked_by"] == "latest"
    assert r["counts"] == {"same": 24, "changed": 0, "new": 0, "removed": 0} and r["needs_answer"] == []
    assert r["units"]["status"] == "same" and r["orientation"]["status"] == "same"
    assert r["orientation"]["carried"]["saved"]["steps"] == ["Z+90"]
    rows = by_label(r["bodies"])
    assert rows["B007"]["carried"]["role"] == "core" and rows["B007"]["carried"]["material_id"] == "eps_20"
    assert rows["B013"]["carried"]["include"] is False and rows["B023"]["carried"]["deleted"] is True
    assert rows["B003"]["carried"]["make"]["choice"] == "bought"
    assert all(x["rule_id"] == "CHG-REM-001" for x in r["bodies"]) and r["rule_id"] == "CHG-REM-001"
    # nothing applied by looking
    after = c.get(f"/api/uploads/{b}").json()
    assert after["status"] == "AWAITING_CONFIRMATION" and after["confirm"] is None and before["confirm"] is None
    assert c.get(f"/api/uploads/{b}/revision-link").json()["link"] is None
    assert c.get(f"/api/uploads/{b}/orientation").json()["is_default"] is True
    assert not audit(c, "upload.revision_carried_over")


def test_report_is_deterministic(same):
    c, pid, a, b = same
    r1, r2 = match(c, b), match(c, b)
    assert r1["match_hash"] == r2["match_hash"] and json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)


def test_confirm_refuses_stale_hash_and_bad_source(same, tmp_path):
    c, pid, a, b = same
    r = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": "0" * 16})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "REVISION_MATCH_STALE" and r.json()["detail"]["hint"]
    other = c.post("/api/projects", json={"name": "Other"}).json()["id"]
    o = upload(c, other, WING)
    r = c.get(f"/api/uploads/{b}/revision-match", params={"source_upload_id": o})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "REVISION_SOURCE_INVALID"
    r = c.get(f"/api/uploads/{b}/revision-match", params={"source_upload_id": b})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "REVISION_SOURCE_INVALID"
    assert c.get(f"/api/uploads/{b}").json()["status"] == "AWAITING_CONFIRMATION"


def test_one_confirm_carries_everything(same):
    c, pid, a, b = same
    r = match(c, b)
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"]})
    assert res.status_code == 200, res.text
    link = res.json()["link"]
    assert link["source_upload_id"] == a and link["rev"] == 2 and link["source_rev"] == 1 and link["confirmed_by"] == "bob" and link["picked_by"] == "latest"
    assert link["rule_id"] == "CHG-REM-001" and link["counts"]["same"] == 24
    up = c.get(f"/api/uploads/{b}").json()
    assert up["status"] == "READY" and up["confirm"]["carried_from"]["upload_id"] == a and up["confirm"]["confirmed_by"] == "bob"
    va, vb = c.get(f"/api/uploads/{a}/bodies").json(), c.get(f"/api/uploads/{b}/bodies").json()
    key = lambda v: [(x["label"], x["confirmed"]["role"], x["confirmed"]["include"], x["state"]) for x in v["bodies"]]
    assert key(va) == key(vb)
    assert [d["label"] for d in vb["deleted"]] == ["B023"] and vb["body_counts"] == va["body_counts"]
    pa = {p["name"].split(" ", 1)[0]: p["material_id"] for p in c.get(f"/api/uploads/{a}/parts").json()["parts"]}
    pb = {p["name"].split(" ", 1)[0]: p["material_id"] for p in c.get(f"/api/uploads/{b}/parts").json()["parts"]}
    assert pa == pb and pb["B007"] == "eps_20"
    assert c.get(f"/api/uploads/{b}/orientation").json()["steps"] == ["Z+90"]           # saved orientation carried (evidence agreed)
    # the make plan offers revision 1's choices, marked, with the rule id
    plan = c.get(f"/api/uploads/{b}/make-plan").json()
    rows = by_label(plan["parts"])
    assert rows["B003"]["choice"] == "bought" and rows["B003"]["rule_id"] == "CHG-REM-001" and rows["B003"]["carried_from"]["rev"] == 1
    assert "Same as revision 1" in rows["B003"]["reason"] and plan["revision"]["source_rev"] == 1
    assert all(r["carried_from"] for r in plan["parts"]) and plan["revision"]["carried"] == len(plan["parts"])
    # traceable: link stored, one audit entry
    assert c.get(f"/api/uploads/{b}/revision-link").json()["link"]["id"] == link["id"]
    e = audit(c, "upload.revision_carried_over")
    assert len(e) == 1 and e[0]["detail"]["source_upload_id"] == a and e[0]["detail"]["rule_id"] == "CHG-REM-001" and e[0]["actor"] == "bob"
    # once only
    r2 = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"]})
    assert r2.status_code == 409 and r2.json()["detail"]["code"] == "REVISION_ALREADY_CONFIRMED"


# ---------------------------------------------------------------- modified revision
@pytest.fixture(scope="module")
def modified(tmp_path_factory, revs):
    c = mk(tmp_path_factory.mktemp("rem_mod"))
    pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    a = upload(c, pid, revs["a"])
    assert c.put(f"/api/uploads/{a}/bodies", json={"confirmed_by": "alice", "default_material_id": "epp_30",
                                                    "bodies": [{"index": 8, "role": "core"}]}).status_code == 200
    b = upload(c, pid, revs["b"])
    return c, pid, a, b


def test_modified_bodies_are_changed_new_or_removed(modified):
    c, pid, a, b = modified
    r = match(c, b)
    rows = by_label(r["bodies"])
    assert r["counts"] == {"same": 21, "changed": 1, "new": 2, "removed": 2}
    rib = rows["B009"]
    assert rib["name"] == "Rib 3" and rib["status"] == "changed" and rib["carried"] is None and rib["earlier"]["role"] == "core"
    what = {d["what"] for d in rib["diffs"]}
    assert {"volume", "size x"} <= what and all(d["rule_id"] == "CHG-REM-001" for d in rib["diffs"])
    vol = next(d for d in rib["diffs"] if d["what"] == "volume")
    assert vol["source"] == 1200.0 and vol["new"] == 2000.0
    tube = next(x for x in r["bodies"] if x["name"] == "Tube A")
    assert tube["status"] == "new" and tube["carried"] is None and tube["possible_rename_of"]["name"] == "Tube 1"     # renamed: asked, hint only
    assert next(x for x in r["bodies"] if x["name"] == "Bracket 1")["status"] == "new"
    assert sorted(x["name"] for x in r["removed"]) == ["Plate 3", "Tube 1"]
    assert sorted(r["needs_answer"]) == sorted(x["index"] for x in r["bodies"] if x["status"] != "same")
    assert all(x["carried"] for x in r["bodies"] if x["status"] == "same")
    assert "21 parts same as before" in r["summary"] and "1 changed" in r["summary"] and "2 new" in r["summary"] and "2 removed" in r["summary"]


def test_changed_and_new_must_be_answered(modified):
    c, pid, a, b = modified
    r = match(c, b)
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"]})
    assert res.status_code == 422
    d = res.json()["detail"]
    assert d["code"] == "REVISION_ANSWERS_MISSING" and d["hint"] and set(d["labels"]) == {x["label"] for x in r["bodies"] if x["status"] != "same"}
    assert c.get(f"/api/uploads/{b}").json()["status"] == "AWAITING_CONFIRMATION"                     # nothing applied
    bad = [{"index": i, "role": "no_such_role"} for i in r["needs_answer"]]
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"], "answers": bad})
    assert res.status_code == 422 and res.json()["detail"]["code"] == "UNKNOWN_ROLE"
    answers = [{"index": i, "role": "rib_plate", "material_id": "petg", "include": True} for i in r["needs_answer"]]
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"], "answers": answers})
    assert res.status_code == 200, res.text
    v = c.get(f"/api/uploads/{b}/bodies").json()
    rows = by_label(v["bodies"])
    assert v["status"] == "READY"
    assert rows["B009"]["confirmed"]["role"] == "rib_plate" and rows["B009"]["confirmed"]["material_id"] == "petg"     # the answer, not revision A's 'core'
    same_row = next(x for x in match(c, b)["bodies"] if x["status"] == "same")
    assert rows[same_row["label"]]["confirmed"]["material_id"] == "epp_30"                                         # carried
    link = res.json()["link"]
    assert set(link["answered"]["bodies"]) == {str(i) for i in r["needs_answer"]} and len(link["carried"]["bodies"]) == 21


def test_units_mismatch_is_asked_again(tmp_path, revs):
    c = mk(tmp_path)
    pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    a = upload(c, pid, revs["a"])
    assert c.put(f"/api/uploads/{a}/bodies", json={"confirmed_by": "alice"}).status_code == 200
    b = upload(c, pid, revs["inch"])
    r = match(c, b)
    assert r["units"]["status"] == "changed" and r["units"]["carried"] is None and abs(r["units"]["evidence"]["size_ratio"] - 25.4) < 0.01
    assert r["counts"]["same"] == 0 and all(x["carried"] is None for x in r["bodies"])
    answers = [{"index": i} for i in r["needs_answer"]]
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"], "answers": answers})
    assert res.status_code == 422 and res.json()["detail"]["code"] == "REVISION_UNITS_UNCONFIRMED"
    assert c.get(f"/api/uploads/{b}").json()["status"] == "AWAITING_CONFIRMATION"
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": r["match_hash"],
                                                                   "answers": answers, "accept_units": True})
    assert res.status_code == 200, res.text
    assert res.json()["link"]["carried"]["units"] is None and res.json()["link"]["answered"]["accept_units"] is True


# ---------------------------------------------------------------- single parts
def test_single_part_same_and_units_changed(tmp_path):
    c = mk(tmp_path)
    pid = c.post("/api/projects", json={"name": "Wing"}).json()["id"]
    a = upload(c, pid, WING)
    assert c.get(f"/api/uploads/{a}").json()["ingest"]["fingerprint"]["volume_mm3"] > 0
    r = c.post(f"/api/uploads/{a}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "accept_unit_scale": True, "apply_orientation": True,
                                                   "material_id": "epp_30", "confirmed_by": "alice"})
    assert r.status_code == 200 and c.get(f"/api/uploads/{a}").json()["status"] == "READY"
    b = upload(c, pid, WING, "wing_v2.step")
    rep = match(c, b)
    assert rep["counts"]["same"] == 1 and rep["units"]["status"] == "same" and rep["bodies"][0]["carried"]["part_class"] == "wing"
    res = c.post(f"/api/uploads/{b}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": a, "match_hash": rep["match_hash"]})
    assert res.status_code == 200, res.text
    cb = c.get(f"/api/uploads/{b}").json()
    assert cb["status"] == "READY" and cb["confirm"]["part_class"] == "wing" and cb["confirm"]["material_id"] == "epp_30" and cb["confirm"]["unit_scale"] == 1.0
    m = upload(c, pid, WING_M)                                     # the same wing drawn in metres: the units are asked again
    rep = match(c, m)
    assert rep["source"]["upload_id"] == b and rep["units"]["status"] == "changed" and rep["bodies"][0]["status"] == "changed"
    res = c.post(f"/api/uploads/{m}/revision-match/confirm", json={"confirmed_by": "bob", "source_upload_id": b, "match_hash": rep["match_hash"]})
    assert res.status_code == 422 and res.json()["detail"]["code"] in ("REVISION_UNITS_UNCONFIRMED", "REVISION_ANSWERS_MISSING")
    assert c.get(f"/api/uploads/{m}").json()["status"] == "AWAITING_CONFIRMATION"
    # an assembly is never offered as the source of a single part
    asm_up = upload(c, pid, SAMPLE)
    r = c.get(f"/api/uploads/{m}/revision-match", params={"source_upload_id": asm_up})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "REVISION_SOURCE_INVALID"


def test_no_earlier_revision_and_rules_missing(tmp_path, texts, schema_dir):
    c = mk(tmp_path)
    pid = c.post("/api/projects", json={"name": "Wing"}).json()["id"]
    a = upload(c, pid, WING)
    r = match(c, a)
    assert r["source"] is None and r["candidates"] == [] and r["match_hash"] is None
    from dronecad.rules.loader import validate_texts
    from dronecad.app.remember_service import RememberError, rules_of
    t = dict(texts)
    t["changereq.yaml"] = t["changereq.yaml"].split("\nrevision_match:")[0] + "\n"
    rs, issues = validate_texts(t, schema_dir)
    assert rs is not None and rs.changereq.revision_match is None
    with pytest.raises(RememberError) as e:
        rules_of(rs)
    assert e.value.code == "REMEMBER_RULES_MISSING" and e.value.status == 409 and e.value.hint


def test_matching_is_pure_and_order_stable():
    from types import SimpleNamespace
    from dronecad.app.remember_service import match_bodies
    T = SimpleNamespace(volume_tol_pct=0.5, area_tol_pct=0.5, extent_tol_mm=0.1, extent_tol_pct=0.2, centroid_tol_mm=0.1)
    fp = lambda x: {"kind": "solid", "volume_mm3": 100.0, "area_mm2": 50.0, "extents_mm": [1, 2, 3], "centroid_mm": [x, 0, 0]}
    old = [{"index": i, "key": "pin", "fp": fp(10 * i)} for i in range(4)]
    new = [{"index": i, "key": "pin", "fp": fp(10 * (3 - i))} for i in range(4)]               # same pins, listed in the other order
    pairs, removed = match_bodies(new, old, T)
    assert [(n, o, s) for n, o, s, _ in pairs] == [(0, 3, "same"), (1, 2, "same"), (2, 1, "same"), (3, 0, "same")] and removed == []
    moved = [{"index": 0, "key": "pin", "fp": fp(5)}]
    pairs, removed = match_bodies(moved, old[:1], T)
    assert pairs[0][2] == "changed" and pairs[0][3][0]["what"] == "position" and pairs[0][3][0]["moved_mm"] == 5.0


def test_92_bodies_match_fast():
    """Matching uses only the fingerprints stored at ingest: 92 bodies (half of them unnamed) match in well under a second."""
    import time
    from types import SimpleNamespace
    from dronecad.app.remember_service import match_bodies
    T = SimpleNamespace(volume_tol_pct=0.5, area_tol_pct=0.5, extent_tol_mm=0.1, extent_tol_pct=0.2, centroid_tol_mm=0.1)
    fp = lambda i: {"kind": "solid", "volume_mm3": 100.0 + i, "area_mm2": 50.0 + i, "extents_mm": [1, 2, 3 + i], "centroid_mm": [i * 7.0, 0, 0]}
    old = [{"index": i, "key": None if i % 2 else f"part {i}", "fp": fp(i)} for i in range(92)]
    new = [dict(b) for b in old]
    t = time.perf_counter()
    pairs, removed = match_bodies(new, old, T)
    assert time.perf_counter() - t < 1.0
    assert all(s == "same" and n == o for n, o, s, _ in pairs) and removed == []
