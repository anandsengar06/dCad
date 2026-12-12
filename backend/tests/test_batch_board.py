"""Batch status board (roadmap item 7): every part of the made designs with process, material, status, planned monthly quantity
(feature 4), rule-check counts with rule ids, mould pack status from the CACHE only, and shop-floor progress (feature 6). Read-only,
deterministic, 'not set' instead of invented values, errors as CODE + message + hint."""
import csv
import io
import json

import pytest
import trimesh
from sqlalchemy import text

from test_workinst import _seed_design


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from fastapi.testclient import TestClient
    from dronecad.app.db import Design, DesignPart, Part, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    app, did, nrid, out = _seed_design(tmp_path_factory.mktemp("board"))
    st = app.state.settings
    foam = trimesh.creation.box([300, 200, 40]); foam.apply_translation([0, 300, 20])
    with app.state.sm() as s:
        d0 = s.get(Design, did)
        pid = d0.project_id
        # an EPP design in the same project (one foam shell + one bought screw)
        up = Upload(project_id=pid, filename="fuselage.step", ext=".step", sha256="2" * 64, status="READY", ingest={}, confirm={"part_class": "fuselage"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-002", name="Fuselage", part_class="fuselage"))
        e = Design(project_id=pid, upload_id=up.id, number=2, method="epp", status="READY", ruleset_id=app.state.rules.active.ruleset_id, options={},
                   summary={"mirror_factor": 1}, findings=[{"check": "epp.wall", "status": "WARN", "message": "thin", "rule_id": "EPP-WALL-001", "part_no": "FUS-002-SHU"},
                                                           {"check": "analysis.structural", "status": "WARN", "message": "no structural analysis", "rule_id": None, "part_no": None}],
                   created_by="t")
        s.add(e); s.flush()
        s.add(DesignPart(design_id=e.id, part_no="FUS-002-SHU", name="Upper EPP shell", kind="foam_shell", material_id="epp_30", process="foam", standard=False,
                         qty=1, volume_m3=foam.volume * 1e-9, bbox_mm=[float(v) for v in foam.bounds.flatten()], features=[]))
        # a confirmed upload with no design yet (not made), with a confirmed process tag and no material
        nm = Upload(project_id=pid, filename="tail.step", ext=".step", sha256="3" * 64, status="READY", ingest={}, confirm={"part_class": "horizontal_tail"})
        s.add(nm); s.flush()
        s.add(Part(upload_id=nm.id, part_no="TAL-001", name="Tail", part_class="horizontal_tail", process_family="injection_moulded"))
        s.commit()
        eid, upid = e.id, up.id
    eo = st.state_dir / "designs" / str(eid)
    (eo / "package").mkdir(parents=True)
    export_glb([PartGeo("FUS-002-SHU", foam)], eo / "model.glb")
    (eo / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    return TestClient(app), app, did, eid, pid, out


def rows_by(j):
    return {r["part_no"]: r for r in j["rows"]}


def test_every_part_with_process_material_status_and_quantity_not_set(env):
    c, app, did, eid, pid, _ = env
    r = c.get("/api/board")
    assert r.status_code == 200, r.text
    j = r.json()
    R = rows_by(j)
    # the print design: printed segments, bought spar and fasteners. Mirror factor 2: a handed printed segment gets its own
    # port part number (WI-HAND-001), qty 1 each; identical bought parts keep one part number with qty 2 per aircraft
    s1 = R["WNG-001-S01"]
    assert s1["process"] == "print" and s1["process_label"] == "3D print" and s1["material_id"] == "petg"
    assert s1["status"] == "ready" and s1["status_label"] == "Made, not released" and s1["design_id"] == did and s1["design_kind"] == "single"
    assert s1["qty_per_aircraft"] == 1 and s1["hand_rule_id"] == "WI-HAND-001" and s1["mirror_of"] is None
    p1 = R["WNG-001-S01-P"]
    assert p1["qty_per_aircraft"] == 1 and p1["mirror_of"] == "WNG-001-S01" and p1["process"] == "print" and "port (left)" in p1["name"]
    assert R["WNG-001-SPAR"]["qty_per_aircraft"] == 2 and "WNG-001-SPAR-P" not in R
    assert R["WNG-001-SPAR"]["process"] == "bought" and R["WNG-001-BLT01"]["process"] == "bought"
    # EPP shell -> EPP mould
    assert R["FUS-002-SHU"]["process"] == "epp_mould" and R["FUS-002-SHU"]["qty_per_aircraft"] == 1
    # the not-made upload: listed, its confirmed tag gives the process, no material and no quantity -> not set (never invented)
    t = R["TAL-001"]
    assert t["status"] == "not_made" and t["process"] == "injection_mould" and t["material_id"] is None and t["qty_per_aircraft"] is None
    assert t["design_id"] is None and t["mould"] == "not_made"
    # the upload awaiting confirmation is not listed (no confirmed parts)
    assert all(x["filename"] != "other.step" for x in j["rows"])
    # no monthly quantity on the project -> not set, with the reason
    assert all(x["aircraft_per_month"] is None and x["parts_per_month"] is None and x["quantity_rule_id"] is None for x in j["rows"])
    assert "monthly quantity" in j["not_set"]["monthly"] and "not set" in j["note"]
    assert "not structural analysis" in j["note"] and "not airworthiness" in j["note"] and "PLACEHOLDER" in j["note"]
    assert j["total"] == j["count"] == len(j["rows"]) == 6 + 2 + 1 + 1        # + 2 port (handed) printed segments, WI-HAND-001


def test_rule_check_counts_carry_rule_ids(env):
    c, *_ = env
    R = rows_by(c.get("/api/board").json())
    shu = R["FUS-002-SHU"]
    assert shu["warn"] == 1 and shu["fail"] == 0 and shu["check_rule_ids"] == ["EPP-WALL-001"] and shu["other_checks"] == []
    d = next(x for x in c.get("/api/board").json()["designs"] if x["number"] == 2)
    assert d["design_findings"]["warn"] == 1                     # the design-level finding is counted on the design, not on a part
    assert d["design_findings"]["rule_ids"] == [] and d["design_findings"]["other_checks"] == ["analysis.structural"]   # no rule: check name, no invented id


def test_monthly_quantity_from_the_project_drives_parts_per_month(env):
    c, app, did, eid, pid, _ = env
    r = c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 1500, "updated_by": "Owner"})
    assert r.status_code == 200, r.text
    try:
        R = rows_by(c.get("/api/board").json())
        # handed segment: one starboard + one port part number per aircraft (WI-HAND-001); the identical bought spar keeps qty 2
        assert R["WNG-001-S01"]["aircraft_per_month"] == 1500 and R["WNG-001-S01"]["parts_per_month"] == 1500
        assert R["WNG-001-S01-P"]["parts_per_month"] == 1500 and R["WNG-001-SPAR"]["parts_per_month"] == 3000
        assert R["WNG-001-S01"]["quantity_rule_id"] == "QTY-INP-001"
        assert R["FUS-002-SHU"]["parts_per_month"] == 1500
        assert R["TAL-001"]["aircraft_per_month"] == 1500 and R["TAL-001"]["parts_per_month"] is None     # qty unknown until made
        sm = c.get("/api/board", params={"sort": "monthly"}).json()["rows"]
        assert sm[0]["parts_per_month"] == 3000 and sm[-1]["parts_per_month"] is None
    finally:
        assert c.delete(f"/api/projects/{pid}/monthly-quantity").status_code == 200


def test_mould_status_only_from_the_cache_never_computed(env):
    c, app, did, eid, pid, _ = env
    st = app.state.settings
    cache = st.state_dir / "moulding_cache"
    before = sorted(p.name for p in cache.glob("*")) if cache.exists() else []
    R = rows_by(c.get("/api/board").json())
    assert R["FUS-002-SHU"]["mould"] == "not_checked" and R["FUS-002-SHU"]["mould_label"] == "Not checked yet"
    assert R["WNG-001-S01"]["mould"] == "not_moulded"            # printed: not a moulded process on the board
    after = sorted(p.name for p in cache.glob("*")) if cache.exists() else []
    assert after == before, "the board must not run the moulding analysis"
    # once the Moulding tab / pack has run, the board shows the same status as the pack, with its rule ids
    pk = c.get(f"/api/designs/{eid}/moulding/pack")
    assert pk.status_code == 200, pk.text
    pp = next(x for x in pk.json()["parts"] if x["part_no"] == "FUS-002-SHU")
    R = rows_by(c.get("/api/board").json())
    shu = R["FUS-002-SHU"]
    assert shu["mould"] == pp["status"] and shu["mould_attention"] == pp["attention_count"]
    assert "MLD-PACK-001" in shu["mould_rule_ids"]
    issue_rules = {g["rule_id"] for g in pk.json()["issues"] if g["part_no"] == "FUS-002-SHU" and g["rule_id"]}
    assert issue_rules <= set(shu["mould_rule_ids"])
    d = next(x for x in c.get("/api/board").json()["designs"] if x["id"] == eid)
    assert d["mould"]["status"] == pk.json()["status"]
    # the memory cache gone (server restart): the disk cache still answers
    from dronecad.app import moulding_service
    moulding_service._MEM.clear()
    assert rows_by(c.get("/api/board").json())["FUS-002-SHU"]["mould"] == pp["status"]


def test_shop_floor_progress_read_only(env):
    c, app, did, eid, pid, _ = env
    from dronecad.app.db import ShopFloorTick
    from dronecad.app.shopfloor_service import _PLANS
    _PLANS.clear()
    with app.state.sm() as s:                                    # a tick recorded before anyone opened the page since the restart
        s.add(ShopFloorTick(design_id=did, unit="SN-0100", step_id="KIT-01", done=True, by="Dana", plan_sha="x" * 64)); s.commit()
    d = next(x for x in c.get("/api/board").json()["designs"] if x["id"] == did)
    assert d["shop"]["units"] == 1 and d["shop"]["complete"] is None and d["shop"]["steps_total"] is None     # not checked yet, never computed
    assert not _PLANS
    sf = c.get(f"/api/designs/{did}/shop-floor").json()                                                     # the shop-floor page opened once
    ids = [x["id"] for x in sf["steps"]]
    for sid in ids:
        assert c.post(f"/api/designs/{did}/shop-floor/ticks", json={"unit": "SN-0200", "step_id": sid, "done": True, "by": "Eli"}).status_code == 201
    d = next(x for x in c.get("/api/board").json()["designs"] if x["id"] == did)
    assert d["shop"]["steps_total"] == len(ids) and d["shop"]["units"] == 2 and d["shop"]["complete"] == 1
    e = next(x for x in c.get("/api/board").json()["designs"] if x["id"] == eid)
    assert e["shop"]["units"] == 0 and e["shop"]["complete"] == 0                # nothing ticked: zero, not 'not checked'
    csvt = c.get("/api/board", params={"format": "csv", "q": "WNG-001-S01"}).text
    row = next(csv.DictReader(io.StringIO(csvt)))
    assert row["units_started"] == "2" and row["units_complete"] == "1"


def test_released_version_is_shown_and_a_newer_one_is_named(env):
    c, app, did, eid, pid, _ = env
    from dronecad.app.db import Design
    with app.state.sm() as s:
        d = s.get(Design, did)
        d.state = "RELEASED"
        n = Design(project_id=d.project_id, upload_id=d.upload_id, number=7, method="print", status="GENERATING", options={}, created_by="t")
        s.add(n); s.commit(); nid = n.id
    try:
        j = c.get("/api/board").json()
        s1 = rows_by(j)["WNG-001-S01"]
        assert s1["status"] == "released" and s1["design_id"] == did and "v7 is being made" in s1["note"]
        dd = next(x for x in j["designs"] if x["id"] == did)
        assert dd["released"] is True and dd["newer"]["id"] == nid
        assert c.get("/api/board", params={"status": "released"}).json()["count"] == 6 + 2     # + the 2 port segments
    finally:
        with app.state.sm() as s:
            s.get(Design, did).state = "DRAFT"
            s.execute(text("UPDATE designs SET deleted_at = CURRENT_TIMESTAMP WHERE id = :i"), {"i": nid}); s.commit()     # to the trash: hidden again
    assert rows_by(c.get("/api/board").json())["WNG-001-S01"]["note"] == "Handed: the port copy is WNG-001-S01-P (WI-HAND-001)."


def test_failed_newest_version_without_a_made_one_lists_the_upload_parts(env):
    c, app, *_ = env
    from dronecad.app.db import Design, Part, Upload
    with app.state.sm() as s:
        pid = s.query(Upload).filter(Upload.filename == "tail.step").one().project_id
        up = Upload(project_id=pid, filename="boom.step", ext=".step", sha256="4" * 64, status="READY", ingest={}, confirm={})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="BOM-001", name="Boom", part_class="component", material_id="petg"))
        s.add(Design(project_id=pid, upload_id=up.id, number=8, method="print", status="FAILED", options={}, created_by="t",
                     error={"code": "GEN_FAILED", "message": "no solid", "hint": "fix the CAD"}))
        s.commit()
    R = rows_by(c.get("/api/board").json())
    b = R["BOM-001"]
    assert b["status"] == "failed" and "GEN_FAILED" in b["note"] and b["mould"] == "not_made" and b["material_id"] == "petg"
    att = c.get("/api/board", params={"status": "attention"}).json()
    assert "BOM-001" in rows_by(att)


def test_filters_search_sort_and_facets(env):
    c, *_ = env
    j = c.get("/api/board", params={"process": "bought"}).json()
    assert j["count"] == 4 and {r["process"] for r in j["rows"]} == {"bought"} and j["facets"]["process"]["bought"] == 4
    assert j["total"] > j["count"]
    assert [r["part_no"] for r in c.get("/api/board", params={"q": "epp shell"}).json()["rows"]] == ["FUS-002-SHU"]
    assert [r["part_no"] for r in c.get("/api/board", params={"q": "wng-001-s0", "sort": "name"}).json()["rows"]] == ["WNG-001-S01", "WNG-001-S01-P", "WNG-001-S02", "WNG-001-S02-P"]
    assert c.get("/api/board", params={"status": "not_made"}).json()["count"] == 1
    st = [r["status"] for r in c.get("/api/board", params={"sort": "status"}).json()["rows"]]
    from dronecad.app.board_service import STATUS_ORDER
    assert st == sorted(st, key=STATUS_ORDER.index)
    ck = c.get("/api/board", params={"sort": "checks"}).json()["rows"]
    assert ck[0]["warn"] >= ck[-1]["warn"]


def test_project_filter_and_errors_fail_loudly(env):
    c, app, did, eid, pid, _ = env
    assert c.get("/api/board", params={"project_id": pid}).json()["filters"]["project_id"] == pid
    r = c.get("/api/board", params={"project_id": 99999})
    assert r.status_code == 404 and r.json()["detail"].startswith("BOARD_PROJECT_NOT_FOUND: ") and " Hint: " in r.json()["detail"]
    for params, code in (({"process": "laser"}, "BOARD_BAD_PROCESS"), ({"status": "done"}, "BOARD_BAD_STATUS"), ({"sort": "price"}, "BOARD_BAD_SORT"),
                         ({"format": "xlsx"}, "BOARD_BAD_FORMAT"), ({"q": "x" * 201}, "BOARD_SEARCH_TOO_LONG")):
        r = c.get("/api/board", params=params)
        assert r.status_code == 422, (params, r.text)
        assert r.json()["detail"].startswith(code + ": ") and " Hint: " in r.json()["detail"]


def test_csv_export_matches_the_view_and_says_not_set(env):
    c, *_ = env
    r = c.get("/api/board", params={"format": "csv", "process": "injection_mould"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="batch_status_board.csv"' in r.headers["content-disposition"]
    lines = r.text.splitlines()
    from dronecad.app.board_service import CSV_HEADER
    assert lines[0].split(",") == CSV_HEADER
    rows = list(csv.DictReader(io.StringIO(r.text)))
    data = [x for x in rows if x["project"] and not x["project"].startswith("#")]
    assert [x["part_no"] for x in data] == ["TAL-001"]
    assert data[0]["material"] == "not set" and data[0]["qty_per_aircraft"] == "not set" and data[0]["status"] == "Not made yet"
    assert lines[-1].lstrip('"').startswith("# ") and "airworthiness" in lines[-1]


def test_deterministic_and_read_only(env):
    c, app, *_ = env
    dump = lambda: {t: [tuple(x) for x in s.execute(text(f"SELECT * FROM {t} ORDER BY id"))] for t in
                    ("designs", "design_parts", "parts", "uploads", "projects", "shop_floor_ticks", "production_assumptions", "moulding_choices")}
    with app.state.sm() as s:
        before = dump()
    a, b = c.get("/api/board").json(), c.get("/api/board").json()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert c.get("/api/board", params={"format": "csv"}).text == c.get("/api/board", params={"format": "csv"}).text
    with app.state.sm() as s:
        assert dump() == before


def test_permission_is_view():
    from dronecad.app.access import permission_for
    assert permission_for("GET", "/api/board") == "view"


@pytest.mark.parametrize("args,key", [
    (("print", "print_segment", False, None), "print"), (("purchased", "spar_tube", True, None), "bought"),
    (("foam", "foam_shell", False, None), "epp_mould"), (("foam", "foam_core", False, None), "in_house"),
    (("as_drawn", "rib", False, "foam_moulded"), "epp_mould"), (("as_drawn", "rib", False, "injection_moulded"), "injection_mould"),
    (("composite", "skin", False, None), "composite"), (("sheet", "rib", False, None), "in_house"), (("x", "rib", False, "plate_cut"), "in_house"),
    (("as_drawn", "rib", False, None), "not_set"), ((None, "", False, None), "not_set"), (("print", "x", True, None), "bought"),
])
def test_process_of_pure(args, key):
    from dronecad.app.board_service import process_of
    assert process_of(*args)[0] == key


def test_pick_version_pure():
    from types import SimpleNamespace as N
    from dronecad.app.board_service import pick_version
    v1 = N(number=1, status="READY", state="RELEASED"); v2 = N(number=2, status="READY", state="DRAFT"); v3 = N(number=3, status="FAILED", state="DRAFT")
    assert pick_version([v3, v1, v2]) == (v1, v3)
    assert pick_version([v2, v3]) == (v2, v3)
    assert pick_version([v3]) == (v3, None)
    assert pick_version([v1]) == (v1, None)
