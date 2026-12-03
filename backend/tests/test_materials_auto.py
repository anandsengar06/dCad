"""Auto-assign of released library materials to assembly bodies (MAT-AUTO-001 / 002): hand-checked suggestions, preference and tie-break
order, no match / ambiguous, manual choices kept unless asked, excluded bodies skipped, PREVIEW -> confirmed APPLY with a stale-hash
refusal, audit, exact undo, determinism, permissions and "released materials only"."""
import copy
import shutil
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.materials.auto import Candidate, find_mapping, suggest
from dronecad.rules import load_ruleset
from dronecad.rules.material_import_model import AutoMapping, AutoAssign, AutoUnmatched

from conftest import CONFIG
from test_assembly_import import make_step
from test_materials_library import PW, _login, audit, imp, mk, upload_confirm, NOTE

# Library used below. Names / numbers are clearly fake EXAMPLE values (no engineering data).
LIB_CSV = (b"id,name,family,density_kg_m3,processes\n"
           b"epp_x2,EXAMPLE foam two,EPP,45,foam\n"
           b"epp_x1,EXAMPLE foam one,EPP,40,foam\n"
           b"abs_x1,EXAMPLE polymer,ABS,1040,print;sheet\n"
           b"cf_x1,EXAMPLE carbon laminate,CFRP,1500,composite\n"
           b"ply_x1,EXAMPLE plywood,plywood,680,sheet\n"
           b"al_x1,EXAMPLE aluminium,aluminium,2700,metal\n")
ALL = ("epp_x2", "epp_x1", "abs_x1", "cf_x1", "ply_x1", "al_x1")

# index: (role, process_family, include)          expected suggestion with LIB_CSV all released, default rule file
BODIES = {0: ("core", "foam_moulded", True), 1: ("block", None, True), 2: ("skin", "composite", True), 3: ("rib_plate", "plate_cut", True),
          4: ("hardware", None, True), 5: ("spar_tube", "machined", True), 6: ("rib_plate", "printed", True), 7: ("core", "foam_moulded", False)}
EXPECT = {0: "epp_x1", 1: "epp_x1", 2: "cf_x1", 3: "abs_x1", 4: None, 5: "al_x1", 6: "abs_x1", 7: None}


@pytest.fixture(scope="module")
def step(tmp_path_factory):
    return make_step(tmp_path_factory.mktemp("asm") / "multi_shell.step")


def confirm(c, uid, bodies=BODIES, default="epo_30"):
    items = [{"index": i, "role": r, "process_family": pf, "include": inc} for i, (r, pf, inc) in bodies.items()]
    r = c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": default, "bodies": items})
    assert r.status_code == 200, r.text


def release(c, *ids):
    for i in ids:
        r = c.post(f"/api/materials/{i}/release", json={"released_by": "eng", "note": "checked against datasheet EXAMPLE-1"})
        assert r.status_code == 200, r.text


def setup(tmp_path, step, released=ALL, mutate=None, **kw):
    c = mk(tmp_path, mutate=mutate, **kw)
    uid, _ = upload_confirm(c, step, confirm=False)
    confirm(c, uid)
    assert imp(c, LIB_CSV).status_code == 201
    release(c, *released)
    return c, uid


def pv(c, uid, **b):
    r = c.post(f"/api/uploads/{uid}/materials/auto-preview", json=b)
    assert r.status_code == 200, r.text
    return r.json()


def rows(p):
    return {r["index"]: r for r in p["rows"]}


def apply(c, uid, p, **b):
    body = {"scope": p["scope"], "replace_manual": p["replace_manual"], "preview_hash": p["preview_hash"], "confirm": True, "assigned_by": "eve", **b}
    for k in ("indexes", "roles", "process_families"):
        if k in p.get("_scope", {}):
            body[k] = p["_scope"][k]
    return c.post(f"/api/uploads/{uid}/materials/auto-apply", json=body)


def edit_rules(old, new):
    def f(cfg):
        p = cfg / "rules" / "material_import.yaml"
        t = p.read_text()
        assert old in t, old
        p.write_text(t.replace(old, new))
    return f


def assignments(c, uid):
    return {b["index"]: b["assignment"] for b in c.get(f"/api/uploads/{uid}/materials").json()["bodies"]}


# ---------------------------------------------------------------- pure rule logic (hand-checked)
def _rules(mappings, policy="lowest_id"):
    return (SimpleNamespace(mappings=[AutoMapping(**m) for m in mappings]), SimpleNamespace(ambiguous_policy=policy))


LIB = [Candidate("b_foam", "B", "foam", ("foam",)), Candidate("a_foam", "A", "foam", ("foam",)), Candidate("p_abs", "P", "polymer", ("print",)),
       Candidate("p_noproc", "Q", "polymer", ())]


def test_first_matching_mapping_wins_and_needs_both_selectors():
    maps = [{"role": "skin", "process_family": "composite", "accepts_families": ["composite"]}, {"process_family": "composite", "accepts_families": ["polymer"]},
            {"role": "skin", "accepts_families": ["foam"]}]
    ms = AutoAssign(rule_id="MAT-AUTO-001", version=1, description="x" * 12, mappings=maps).mappings
    assert find_mapping(ms, "skin", "composite") == 0 and find_mapping(ms, "core", "composite") == 1 and find_mapping(ms, "skin", None) == 2
    assert find_mapping(ms, "core", None) is None and find_mapping(ms, "skin", "printed") == 2


def test_preference_then_lowest_id_then_policy():
    aa, un = _rules([{"role": "core", "accepts_families": ["foam"], "requires_processes_any": ["foam"]}])
    s = suggest(aa, un, "core", None, LIB)
    assert (s.status, s.material_id, s.rule_id, s.candidates) == ("will_assign", "a_foam", "MAT-AUTO-001", ["a_foam", "b_foam"]) and "lowest id a_foam" in s.reason
    aa, un = _rules([{"role": "core", "accepts_families": ["foam"], "requires_processes_any": ["foam"], "preferred_ids": ["zzz", "b_foam", "a_foam"]}])
    assert suggest(aa, un, "core", None, LIB).material_id == "b_foam"                 # explicit order beats the lowest id; an id that is no candidate is skipped
    aa, un = _rules([{"role": "core", "accepts_families": ["foam"], "requires_processes_any": ["foam"]}], policy="leave_unassigned")
    s = suggest(aa, un, "core", None, LIB)
    assert (s.status, s.material_id, s.rule_id) == ("ambiguous", None, "MAT-AUTO-002") and "a_foam, b_foam" in s.reason and s.hint
    aa, un = _rules([{"role": "core", "accepts_families": ["foam"], "requires_processes_any": ["foam"], "preferred_ids": ["b_foam"]}], policy="leave_unassigned")
    assert suggest(aa, un, "core", None, LIB).material_id == "b_foam"                 # a preference resolves the ambiguity even under leave_unassigned


def test_process_tag_is_required_when_the_mapping_asks_for_it():
    aa, un = _rules([{"process_family": "printed", "accepts_families": ["polymer"], "requires_processes_any": ["print"]}])
    s = suggest(aa, un, "rib_plate", "printed", LIB)
    assert s.material_id == "p_abs"                                                   # p_noproc has no process tags: not eligible, never guessed
    aa, un = _rules([{"process_family": "printed", "accepts_families": ["polymer"]}])
    assert suggest(aa, un, "rib_plate", "printed", LIB).material_id == "p_abs"       # lowest id among p_abs, p_noproc when no tag is required


def test_no_match_messages():
    aa, un = _rules([{"process_family": "machined", "accepts_families": ["metal"], "requires_processes_any": ["metal"]}])
    s = suggest(aa, un, "spar_tube", "machined", LIB)
    assert s.status == "no_match" and s.rule_id == "MAT-AUTO-002" and "No released material for process family machined: import and release one on the Materials page." == s.hint
    s = suggest(aa, un, "hardware", None, LIB)
    assert s.status == "no_match" and "no mapping" in s.reason and s.material_id is None


def test_shipped_rules_are_placeholder_versioned_and_complete():
    rs = load_ruleset(CONFIG / "rules", CONFIG / "schemas")
    mi = rs.material_import
    assert (mi.auto_assign.rule_id, mi.auto_assign.version, mi.auto_unmatched.rule_id, mi.auto_unmatched.version) == ("MAT-AUTO-001", 1, "MAT-AUTO-002", 1)
    assert "material_import.yaml" in rs.placeholder_files
    assert rs.trace("MAT-AUTO-001").file == "material_import.yaml" and rs.trace("MAT-AUTO-002").path == "auto_unmatched"
    assert len(mi.auto_assign.mappings) >= 10 and mi.auto_unmatched.ambiguous_policy == "lowest_id"


# ---------------------------------------------------------------- preview
def test_preview_gives_the_hand_checked_materials_rules_and_reasons(tmp_path, step):
    c, uid = setup(tmp_path, step)
    p = pv(c, uid)
    r = rows(p)
    assert {i: (x["suggestion"] or {}).get("material_id") for i, x in r.items()} == EXPECT
    assert {i: x["status"] for i, x in r.items()} == {0: "will_assign", 1: "will_assign", 2: "will_assign", 3: "will_assign", 4: "no_match", 5: "will_assign",
                                                      6: "will_assign", 7: "excluded"}
    assert r[0]["rule_id"] == "MAT-AUTO-001" and "mapping 1 (process family foam_moulded)" in r[0]["reason"] and "lowest id epp_x1" in r[0]["reason"]
    assert "mapping 11 (role core)" not in r[1]["reason"] and "role block" in r[1]["reason"]
    assert r[4]["rule_id"] == "MAT-AUTO-002" and "no mapping" in r[4]["reason"] and r[4]["hint"]
    assert r[7]["suggestion"] is None and "Excluded" in r[7]["reason"]
    assert p["counts"]["will_assign"] == 6 and p["counts"]["no_match"] == 1 and p["counts"]["excluded"] == 1 and p["counts"]["in_scope"] == 8
    assert p["rule_id"] == "MAT-AUTO-001" and p["rule_version"] == 1 and p["released_library_count"] == 6 and len(p["preview_hash"]) == 32
    assert not audit(c, "material.auto_assigned") and all(a is None for a in assignments(c, uid).values())     # a preview writes nothing
    assert c.get(f"/api/uploads/{uid}/materials").json()["counts"]["assigned"] == 0


def test_only_released_library_materials_are_ever_suggested(tmp_path, step):
    c, uid = setup(tmp_path, step, released=("epp_x2", "cf_x1"))                # epp_x1, abs_x1, ply_x1, al_x1 stay unreleased proposals
    r = rows(pv(c, uid))
    assert r[0]["suggestion"]["material_id"] == "epp_x2"                         # lowest id among RELEASED foam, not epp_x1
    assert r[2]["suggestion"]["material_id"] == "cf_x1"
    for i in (3, 5, 6):
        assert r[i]["status"] == "no_match" and r[i]["suggestion"] is None
    assert "No released material for process family plate_cut: import and release one on the Materials page." == r[3]["hint"]
    assert "process family machined" in r[5]["hint"] and "process family printed" in r[6]["hint"]
    assert c.post("/api/materials/epp_x2/revoke", json={"revoked_by": "eng", "note": "datasheet withdrawn for the test"}).status_code == 200
    r = rows(pv(c, uid))
    assert r[0]["status"] == "no_match" and r[1]["status"] == "no_match"         # revoked = not released = never suggested
    p = pv(c, uid)
    assert [g["count"] for g in p["groups"] if "foam_moulded" in g["reason"]] == [1]          # reasons are grouped for the summary chips


def test_no_released_material_at_all(tmp_path, step):
    c, uid = setup(tmp_path, step, released=())
    p = pv(c, uid)
    assert p["released_library_count"] == 0 and p["counts"]["will_assign"] == 0 and p["counts"]["no_match"] == 7
    assert all("import and release one on the Materials page" in r["hint"] for r in p["rows"] if r["status"] == "no_match" and r["rule_id"] == "MAT-AUTO-002" and "no mapping" not in r["reason"])
    r = apply(c, uid, p)
    assert r.status_code == 422 and r.json()["detail"].startswith("AUTO_NOTHING_TO_APPLY:") and "Hint:" in r.json()["detail"]
    assert c.get(f"/api/uploads/{uid}/materials").json()["auto"]["released_library_count"] == 0


def test_rule_file_materials_are_never_suggested(tmp_path, step):
    c, uid = setup(tmp_path, step, released=())
    assert {x["id"] for x in c.get(f"/api/uploads/{uid}/materials").json()["selectable"] if x["source"] == "rules"} >= {"epo_30", "birch_ply"}
    assert all((r["suggestion"] is None) for r in pv(c, uid)["rows"])           # birch_ply (wood, sheet) / epo_30 (foam) exist in materials.yaml but are not library entries


def test_preference_order_in_the_rule_file(tmp_path, step):
    mut = edit_rules("{process_family: plate_cut, accepts_families: [wood, composite, polymer, metal], requires_processes_any: [sheet], preferred_ids: []}",
                     "{process_family: plate_cut, accepts_families: [wood, composite, polymer, metal], requires_processes_any: [sheet], preferred_ids: [ply_x1, abs_x1]}")
    c, uid = setup(tmp_path, step, mutate=mut)
    assert rows(pv(c, uid))[3]["suggestion"]["material_id"] == "ply_x1"          # explicit preference beats the lowest id (abs_x1)
    assert "first preferred of 2 candidates (abs_x1, ply_x1)" in rows(pv(c, uid))[3]["reason"]


def test_ambiguous_policy_leaves_the_body_alone(tmp_path, step):
    c, uid = setup(tmp_path, step, mutate=edit_rules("ambiguous_policy: lowest_id", "ambiguous_policy: leave_unassigned"))
    p = pv(c, uid)
    r = rows(p)
    assert r[0]["status"] == "ambiguous" and r[0]["rule_id"] == "MAT-AUTO-002" and r[0]["candidates"] == ["epp_x1", "epp_x2"] and r[0]["suggestion"] is None
    assert [i for i, x in r.items() if x["status"] == "ambiguous"] == [0, 1, 3]            # two foam candidates; abs_x1 / ply_x1 for the plate
    assert [i for i, x in r.items() if x["status"] == "will_assign"] == [2, 5, 6] and p["counts"]["ambiguous"] == 3
    res = apply(c, uid, p)
    assert res.status_code == 200
    a = assignments(c, uid)
    assert a[0] is None and a[1] is None and a[3] is None and a[2]["material_id"] == "cf_x1"      # ambiguous bodies were not assigned


def test_manual_choices_are_kept_unless_replace_is_ticked(tmp_path, step):
    c, uid = setup(tmp_path, step)
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 0, "material_id": "birch_ply"}]}).status_code == 200
    p = pv(c, uid, scope="all")
    r = rows(p)
    assert r[0]["status"] == "keep_manual" and r[0]["suggestion"] is None and "birch_ply" in r[0]["reason"] and "also replace manual choices" in r[0]["hint"]
    assert apply(c, uid, p).status_code == 200
    assert assignments(c, uid)[0]["material_id"] == "birch_ply" and assignments(c, uid)[0]["basis"] == "manual"       # untouched
    p = pv(c, uid, scope="all", replace_manual=True)
    assert rows(p)[0]["status"] == "will_assign" and rows(p)[0]["replaces"] == "manual" and p["counts"]["replaces_manual"] == 1
    assert apply(c, uid, p).status_code == 200
    assert assignments(c, uid)[0]["material_id"] == "epp_x1" and assignments(c, uid)[0]["basis"] == "auto"


def test_default_scope_is_unassigned_only_and_confirmation_material_counts_as_a_choice(tmp_path, step):
    c, uid = setup(tmp_path, step)
    c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 1, "material_id": "birch_ply"}]})
    p = pv(c, uid)                                                                # scope omitted = unassigned
    assert p["scope"] == "unassigned" and 1 not in rows(p) and p["counts"]["not_in_scope"] == 1 and p["counts"]["in_scope"] == 7
    # a body whose confirmation chose a real material (not the placeholder) is not silently replaced either
    c2, uid2 = setup(tmp_path / "b", step)
    c2.put(f"/api/uploads/{uid2}/bodies", json={"confirmed_by": "alice", "default_material_id": "epo_30", "bodies": [
        {"index": i, "role": r_, "process_family": pf, "include": inc, **({"material_id": "birch_ply"} if i == 3 else {})} for i, (r_, pf, inc) in BODIES.items()]})
    r = rows(pv(c2, uid2))
    assert r[3]["status"] == "keep_manual" and "birch_ply" in r[3]["reason"] and r[0]["status"] == "will_assign"
    assert rows(pv(c2, uid2, replace_manual=True))[3]["status"] == "will_assign"


def test_excluded_bodies_are_never_touched(tmp_path, step):
    c, uid = setup(tmp_path, step)
    for kw in ({}, {"scope": "all", "replace_manual": True}, {"scope": "selected", "indexes": [7]}, {"scope": "role", "roles": ["core"]}):
        p = pv(c, uid, **kw)
        assert rows(p)[7]["status"] == "excluded" and rows(p)[7]["suggestion"] is None
    p = pv(c, uid, scope="all", replace_manual=True)
    assert apply(c, uid, p).status_code == 200
    assert assignments(c, uid)[7] is None


def test_scopes_and_selector_errors(tmp_path, step):
    c, uid = setup(tmp_path, step)
    assert sorted(rows(pv(c, uid, scope="selected", indexes=[2, 3]))) == [2, 3]
    assert sorted(rows(pv(c, uid, scope="role", roles=["rib_plate"]))) == [3, 6]
    assert sorted(rows(pv(c, uid, scope="process_family", process_families=["foam_moulded"]))) == [0, 7]
    assert len(pv(c, uid, scope="all")["rows"]) == 8
    for b, code in (({"scope": "selected"}, "AUTO_SCOPE_NEEDS_SELECTOR"), ({"scope": "role"}, "AUTO_SCOPE_NEEDS_SELECTOR"), ({"scope": "selected", "indexes": [99]}, "BODY_UNKNOWN")):
        r = c.post(f"/api/uploads/{uid}/materials/auto-preview", json=b)
        assert r.status_code == 422 and r.json()["detail"].startswith(code + ":") and "Hint:" in r.json()["detail"]
    assert c.post(f"/api/uploads/{uid}/materials/auto-preview", json={"scope": "everything"}).status_code == 422
    assert c.post("/api/uploads/9999/materials/auto-preview", json={}).status_code == 404


# ---------------------------------------------------------------- apply
def test_apply_needs_confirm_and_matching_hash_and_is_audited(tmp_path, step):
    c, uid = setup(tmp_path, step)
    p = pv(c, uid)
    base = {"scope": "unassigned", "replace_manual": False, "preview_hash": p["preview_hash"], "assigned_by": "eve"}
    r = c.post(f"/api/uploads/{uid}/materials/auto-apply", json=base)                    # confirm missing
    assert r.status_code == 422 and r.json()["detail"].startswith("AUTO_CONFIRM_REQUIRED:") and "Hint:" in r.json()["detail"]
    assert all(a is None for a in assignments(c, uid).values())
    # the world changes after the preview: another material is released -> the hash differs -> refused, nothing written
    c.post("/api/materials/epp_x1/revoke", json={"revoked_by": "eng", "note": "datasheet withdrawn for the test"})
    r = c.post(f"/api/uploads/{uid}/materials/auto-apply", json={**base, "confirm": True})
    assert r.status_code == 409 and r.json()["detail"].startswith("AUTO_PREVIEW_STALE:") and "Preview again" in r.json()["detail"]
    assert all(a is None for a in assignments(c, uid).values()) and not audit(c, "material.auto_assigned")
    # a garbage hash is stale too
    assert c.post(f"/api/uploads/{uid}/materials/auto-apply", json={**base, "preview_hash": "0" * 32, "confirm": True}).status_code == 409
    p = pv(c, uid)
    r = c.post(f"/api/uploads/{uid}/materials/auto-apply", json={**base, "preview_hash": p["preview_hash"], "confirm": True, "note": "first pass"})
    assert r.status_code == 200, r.text
    out = r.json()
    got = {x["index"]: x["to"]["material_id"] for x in out["changed"]}
    assert got == {0: "epp_x2", 1: "epp_x2", 2: "cf_x1", 3: "abs_x1", 5: "al_x1", 6: "abs_x1"} and out["parts_updated"] == 6
    a = assignments(c, uid)
    assert a[0]["basis"] == "auto" and a[0]["rule_id"] == "MAT-AUTO-001" and a[0]["by"] == "eve" and a[0]["source"] == "library"
    assert a[4] is None and a[7] is None                                                  # no_match and excluded: untouched
    v = c.get(f"/api/uploads/{uid}/materials").json()
    assert v["counts"]["assigned"] == 6 and v["counts"]["auto_assigned"] == 6 and v["counts"]["on_placeholder"] == 1      # body 4 (hardware) still on the placeholder
    assert "MAT-IMP-005" in {f["rule_id"] for f in v["findings"]}                         # the placeholder warning stays while a body has no real assignment
    assert v["auto"]["can_undo"] and v["auto"]["last_run"]["count"] == 6
    parts = {x["part_no"].rsplit("-B", 1)[1]: x["material_id"] for x in c.get(f"/api/uploads/{uid}/parts").json()["parts"]}
    assert parts["001"] == "epp_x2" and parts["004"] == "abs_x1" and parts["005"] == "epo_30"            # body 4 / B005 (hardware) keeps the placeholder
    # audit: who (from the login), how many, rule version, rule-set id, the per-body before / after
    e = audit(c, "material.auto_assigned")
    assert len(e) == 1 and e[0]["actor"] == "eve" and e[0]["entity_id"] == str(uid)
    d = e[0]["detail"]
    assert d["count"] == 6 and d["rule_id"] == "MAT-AUTO-001" and d["rule_version"] == 1 and d["ruleset_id"] == out["ruleset_id"] and d["preview_hash"] == p["preview_hash"]
    assert d["note"] == "first pass" and d["changes"][0]["from"] is None and d["changes"][0]["to"]["basis"] == "auto" and d["not_assigned"]["no_match"] == 1
    assert c.get("/api/audit/verify").json()["ok"]
    # a second run of the same scope finds nothing left
    assert pv(c, uid)["counts"]["in_scope"] == 2 and apply(c, uid, pv(c, uid)).json()["detail"].startswith("AUTO_NOTHING_TO_APPLY:")


def test_unticked_rows_are_not_assigned(tmp_path, step):
    c, uid = setup(tmp_path, step)
    p = pv(c, uid)
    r = apply(c, uid, p, skip_indexes=[0, 3])
    assert r.status_code == 200 and sorted(x["index"] for x in r.json()["changed"]) == [1, 2, 5, 6]
    assert assignments(c, uid)[0] is None and assignments(c, uid)[3] is None
    assert audit(c, "material.auto_assigned")[0]["detail"]["scope"]["skipped_by_person"] == [0, 3]
    p = pv(c, uid, scope="selected", indexes=[0])
    assert apply(c, uid, p, indexes=[0], skip_indexes=[0]).json()["detail"].startswith("AUTO_NOTHING_TO_APPLY:")        # everything unticked


def test_apply_with_scope_selected_by_role_and_after_manual_change_is_stale(tmp_path, step):
    c, uid = setup(tmp_path, step)
    p = pv(c, uid, scope="role", roles=["rib_plate"])
    c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 3, "material_id": "birch_ply"}]})
    r = c.post(f"/api/uploads/{uid}/materials/auto-apply", json={"scope": "role", "roles": ["rib_plate"], "preview_hash": p["preview_hash"], "confirm": True, "assigned_by": "eve"})
    assert r.status_code == 409 and r.json()["detail"].startswith("AUTO_PREVIEW_STALE:")
    p = pv(c, uid, scope="role", roles=["rib_plate"])
    assert rows(p)[3]["status"] == "keep_manual" and rows(p)[6]["status"] == "will_assign"
    r = c.post(f"/api/uploads/{uid}/materials/auto-apply", json={"scope": "role", "roles": ["rib_plate"], "preview_hash": p["preview_hash"], "confirm": True, "assigned_by": "eve"})
    assert r.status_code == 200 and [x["index"] for x in r.json()["changed"]] == [6]


def test_manual_assignment_marks_basis_manual_and_overrides_auto(tmp_path, step):
    c, uid = setup(tmp_path, step)
    apply(c, uid, pv(c, uid))
    assert assignments(c, uid)[2]["basis"] == "auto"
    c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 2, "material_id": "cf_x1"}]})       # the person confirms the same material by hand
    a = assignments(c, uid)[2]
    assert a["basis"] == "manual" and a["rule_id"] is None and a["by"] == "bob"
    c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 3, "material_id": "ply_x1"}]})
    assert assignments(c, uid)[3]["basis"] == "manual" and assignments(c, uid)[3]["material_id"] == "ply_x1"


# ---------------------------------------------------------------- undo
def test_undo_restores_exactly_the_rows_that_changed(tmp_path, step):
    c, uid = setup(tmp_path, step)
    c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 0, "material_id": "birch_ply"}, {"index": 6, "material_id": "al_6061_t6"}]})
    first = assignments(c, uid)
    parts0 = c.get(f"/api/uploads/{uid}/parts").json()["parts"]
    p = pv(c, uid, scope="all", replace_manual=True)
    assert p["counts"]["replaces_manual"] == 2
    assert apply(c, uid, p).status_code == 200
    assert assignments(c, uid)[0]["material_id"] == "epp_x1" and assignments(c, uid)[6]["basis"] == "auto"
    r = c.post(f"/api/uploads/{uid}/materials/auto-undo", json={"assigned_by": "eve", "confirm": True})
    assert r.status_code == 200, r.text
    assert sorted(x["index"] for x in r.json()["restored"]) == [0, 1, 2, 3, 5, 6] and r.json()["skipped"] == []
    after = assignments(c, uid)
    assert after == first                                                                   # the table is exactly what it was, manual rows incl. who / when / basis
    assert c.get(f"/api/uploads/{uid}/parts").json()["parts"] == parts0                     # and so are the parts (material ids, mass)
    u = audit(c, "material.auto_undone")
    assert len(u) == 1 and u[0]["actor"] == "eve" and len(u[0]["detail"]["restored"]) == 6
    assert c.get(f"/api/uploads/{uid}/materials").json()["auto"]["can_undo"] is False
    r = c.post(f"/api/uploads/{uid}/materials/auto-undo", json={"assigned_by": "eve", "confirm": True})
    assert r.status_code == 404 and r.json()["detail"].startswith("AUTO_NOTHING_TO_UNDO:")
    assert c.get("/api/audit/verify").json()["ok"]


def test_undo_needs_confirm_and_leaves_rows_changed_since(tmp_path, step):
    c, uid = setup(tmp_path, step)
    apply(c, uid, pv(c, uid))
    assert c.post(f"/api/uploads/{uid}/materials/auto-undo", json={"assigned_by": "eve"}).json()["detail"].startswith("AUTO_CONFIRM_REQUIRED:")
    c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "bob", "items": [{"index": 3, "material_id": "birch_ply"}]})      # a person changes a row afterwards
    r = c.post(f"/api/uploads/{uid}/materials/auto-undo", json={"assigned_by": "eve", "confirm": True}).json()
    assert [x["index"] for x in r["skipped"]] == [3] and "changed since" in r["skipped"][0]["reason"]
    a = assignments(c, uid)
    assert a[3]["material_id"] == "birch_ply" and a[3]["basis"] == "manual"                  # their later choice survives the undo
    assert all(a[i] is None for i in (0, 1, 2, 5, 6))


def test_two_runs_undo_in_reverse_order(tmp_path, step):
    c, uid = setup(tmp_path, step)
    apply(c, uid, pv(c, uid, scope="role", roles=["rib_plate"]), roles=["rib_plate"])
    apply(c, uid, pv(c, uid, scope="selected", indexes=[0]), indexes=[0])
    assert {i for i, a in assignments(c, uid).items() if a} == {0, 3, 6}
    c.post(f"/api/uploads/{uid}/materials/auto-undo", json={"assigned_by": "eve", "confirm": True})
    assert {i for i, a in assignments(c, uid).items() if a} == {3, 6}
    c.post(f"/api/uploads/{uid}/materials/auto-undo", json={"assigned_by": "eve", "confirm": True})
    assert not any(assignments(c, uid).values())


# ---------------------------------------------------------------- determinism, rules, permissions
def test_same_inputs_same_suggestion_and_hash_regardless_of_import_order(tmp_path, step):
    c1, u1 = setup(tmp_path / "a", step)
    shuffled = b"id,name,family,density_kg_m3,processes\n" + b"\n".join(reversed([l for l in LIB_CSV.split(b"\n")[1:] if l]))
    c2 = mk(tmp_path / "b")
    u2, _ = upload_confirm(c2, step, confirm=False)
    confirm(c2, u2)
    assert imp(c2, shuffled + b"\n").status_code == 201
    release(c2, *reversed(ALL))
    a, b = pv(c1, u1), pv(c2, u2)
    assert [(r["index"], r["status"], (r["suggestion"] or {}).get("material_id"), r["rule_id"], r["reason"]) for r in a["rows"]] == \
           [(r["index"], r["status"], (r["suggestion"] or {}).get("material_id"), r["rule_id"], r["reason"]) for r in b["rows"]]
    assert pv(c1, u1) == a                                                                  # byte-identical on a repeat
    assert a["preview_hash"] == pv(c1, u1)["preview_hash"]


def test_old_rule_file_without_the_auto_sections_answers_loudly(tmp_path, step):
    def cut(cfg):
        p = cfg / "rules" / "material_import.yaml"
        t = p.read_text()
        p.write_text(t[:t.index("\nauto_assign:")])
    c, uid = setup(tmp_path, step, mutate=cut)
    r = c.post(f"/api/uploads/{uid}/materials/auto-preview", json={})
    assert r.status_code == 409 and r.json()["detail"].startswith("MATERIAL_AUTO_RULES_MISSING:") and "Hint:" in r.json()["detail"]
    v = c.get(f"/api/uploads/{uid}/materials").json()
    assert v["auto"]["available"] is False and v["counts"]["assigned"] == 0                  # the normal assignment view still works


def test_bad_rule_values_are_refused_at_load(tmp_path):
    for old, new in (("accepts_families: [foam], requires_processes_any: [foam], preferred_ids: []}\n    - {process_family: foam_cut", "accepts_families: [], requires_processes_any: [foam], preferred_ids: []}\n    - {process_family: foam_cut"),
                     ("{process_family: foam_moulded,", "{process_family: bogus_family,"), ("ambiguous_policy: lowest_id", "ambiguous_policy: guess")):
        cfg = tmp_path / old[:6].replace(" ", "_").replace("{", "")
        shutil.copytree(CONFIG, cfg)
        p = cfg / "rules" / "material_import.yaml"
        p.write_text(p.read_text().replace(old, new, 1))
        with pytest.raises(Exception):
            load_ruleset(cfg / "rules", cfg / "schemas")


def test_permissions_401_403_and_identity_from_the_session(tmp_path, step):
    c = mk(tmp_path, auth="on")
    r = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW})
    c.cookies.clear()
    admin = {"Authorization": f"Bearer {r.json()['token']}"}
    hs = {"admin": admin}
    for role in ("viewer", "designer", "engineer"):
        assert c.post("/api/users", json={"username": role, "display_name": role.title(), "role": role, "password": PW}, headers=admin).status_code == 201
        hs[role] = _login(c, role)
    pid = c.post("/api/projects", json={"name": "UAV"}, headers=hs["designer"]).json()["id"]
    up = c.post(f"/api/projects/{pid}/uploads", files={"file": ("asm.step", step.read_bytes())}, headers=hs["designer"]).json()
    uid = up["id"]
    assert c.put(f"/api/uploads/{uid}/bodies", headers=hs["designer"], json={"confirmed_by": "x", "default_material_id": "epo_30", "bodies": [
        {"index": i, "role": r_, "process_family": pf, "include": inc} for i, (r_, pf, inc) in BODIES.items()]}).status_code == 200
    assert imp(c, LIB_CSV, headers=hs["designer"]).status_code == 201
    for m in ALL:
        assert c.post(f"/api/materials/{m}/release", json={"released_by": "x", "note": "checked against datasheet EXAMPLE-1"}, headers=hs["engineer"]).status_code == 200
    P, A, U = (f"/api/uploads/{uid}/materials/auto-{x}" for x in ("preview", "apply", "undo"))
    body = {"scope": "unassigned", "replace_manual": False, "preview_hash": "0" * 32, "confirm": True, "assigned_by": "spoof"}
    for url, b in ((P, {}), (A, body), (U, {"assigned_by": "x", "confirm": True})):
        assert c.post(url, json=b).status_code == 401                                         # not signed in
        assert c.post(url, json=b, headers=hs["viewer"]).status_code == 403                  # viewer: no 'upload' (same as manual assignment)
    assert c.put(f"/api/uploads/{uid}/materials/assignments", json={"assigned_by": "x", "items": [{"index": 0, "material_id": "birch_ply"}]}, headers=hs["viewer"]).status_code == 403
    p = c.post(P, json={}, headers=hs["designer"])
    assert p.status_code == 200
    ok = c.post(A, json={**body, "preview_hash": p.json()["preview_hash"]}, headers=hs["designer"])
    assert ok.status_code == 200 and ok.json()["changed"][0]["to"]["by"] == "designer"        # identity comes from the session, not from assigned_by
    d = audit_as(c, hs["admin"], "material.auto_assigned")
    assert d[0]["actor"] == "designer" and d[0]["actor_role"] == "designer"
    assert c.post(U, json={"assigned_by": "spoof", "confirm": True}, headers=hs["engineer"]).status_code == 200
    denied = [t for t in c.get("/api/audit?limit=500", headers=hs["admin"]).json()["entries"] if t["action"].startswith("denied POST") and "auto-" in t["action"]]
    assert sum(1 for t in denied if t["actor"] == "viewer") == 3                              # all three refused viewer calls are on the record
    assert c.get("/api/audit/verify", headers=hs["admin"]).json()["ok"]


def audit_as(c, h, action):
    return [e for e in c.get("/api/audit?limit=500", headers=h).json()["entries"] if e["action"] == action]


def test_auth_off_and_local_modes_work_without_login(tmp_path, step):
    c, uid = setup(tmp_path / "loc", step, auth="local", local_user="Desk Owner")
    p = pv(c, uid)
    r = apply(c, uid, p, assigned_by="ignored")
    assert r.status_code == 200 and r.json()["changed"][0]["to"]["by"] == c.get("/api/auth/me").json()["user"]["username"]


def test_old_database_gets_the_new_columns(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from dronecad.app.db import make_sessionmaker
    eng = create_engine(f"sqlite:///{tmp_path}/old.db")
    with eng.begin() as cx:
        cx.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name VARCHAR(100), parent_id INTEGER, kind VARCHAR(10), code VARCHAR(20), description VARCHAR(1000), cg_target JSON)"))
        cx.execute(text("CREATE TABLE body_material_assignments (id INTEGER PRIMARY KEY, upload_id INTEGER, body_index INTEGER, material_id VARCHAR(64), source VARCHAR(10), "
                        "assigned_by VARCHAR(100), assigned_at DATETIME)"))
        cx.execute(text("INSERT INTO body_material_assignments VALUES (1, 1, 0, 'birch_ply', 'rules', 'bob', '2025-01-01 00:00:00')"))
    make_sessionmaker(eng)
    assert {"basis", "basis_rule_id"} <= {c["name"] for c in inspect(eng).get_columns("body_material_assignments")}
    with eng.begin() as cx:
        assert cx.execute(text("SELECT basis FROM body_material_assignments")).scalar() == "manual"          # old assignments are manual
