"""Shop-floor mode: the work-instruction steps of a made design in station order (same plan, same rule ids), and the append-only tick
checklist per unit / batch (who typed, when, untick recorded as a new row, never changes the design, refused with CODE + message + hint)."""
import json

import pytest
from sqlalchemy import text

from test_workinst import _seed_design


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from fastapi.testclient import TestClient
    app, did, nrid, out = _seed_design(tmp_path_factory.mktemp("shop"))
    return TestClient(app), app, did, out


def tick(c, did, step, unit="SN-0001", done=True, by="Dana", **kw):
    return c.post(f"/api/designs/{did}/shop-floor/ticks", json={"unit": unit, "step_id": step, "done": done, "by": by, **kw})


def test_steps_are_the_work_instruction_steps_in_station_order(env):
    c, _, did, _ = env
    r = c.get(f"/api/designs/{did}/shop-floor")
    assert r.status_code == 200, r.text
    sf = r.json()
    wi = c.get(f"/api/designs/{did}/work-instructions").json()
    expect = [s["id"] for st in wi["stations"] for s in st["steps"]]
    assert [s["id"] for s in sf["steps"]] == expect and sf["total"] == len(expect) > 3
    assert [s["seq"] for s in sf["steps"]] == list(range(1, len(expect) + 1))
    wi_steps = {s["id"]: s for st in wi["stations"] for s in st["steps"]}
    for s in sf["steps"]:
        w = wi_steps[s["id"]]
        assert s["rule_ids"] == sorted(set(w["rule_ids"])) and s["rule_ids"], s["id"]     # every step traceable to the rules it came from
        assert s["rule_id"] == s["rule_ids"][0] and all(r in s["why"] for r in s["rule_ids"])
        # a port (handed) part is highlighted on its modelled starboard twin (WI-HAND-001)
        assert s["highlight"] == sorted({p.get("mirror_of") or p["part_no"] for p in w["parts"]})
        assert [p["qty"] for p in s["parts"]] == [p["qty"] for p in w["parts"]]
        assert s["title"] == w["title"] and s["instructions"] == w["instructions"]
    # the mirrored port wing station is flagged
    assert any(s["mirror"] and s["station"]["code"] == "WGL" for s in sf["steps"])
    # torque + threadlocker reach the shop floor (heat-set insert M3)
    tq = [t for s in sf["steps"] for t in s["torque"]]
    assert tq and tq[0]["torque_n_m"] == 0.6 and tq[0]["rule_id"]
    assert "PLACEHOLDER" in sf["note"] and "not airworthiness" in sf["note"] and "structural analysis" in sf["disclaimer"]
    assert sf["placeholder_rules"] is True and sf["design"]["released"] is False and sf["units"] == []


def test_deterministic(env):
    c, _, did, _ = env
    a, b = c.get(f"/api/designs/{did}/shop-floor").json(), c.get(f"/api/designs/{did}/shop-floor").json()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    from dronecad.app.shopfloor_service import _PLANS, shop_steps
    _PLANS.clear()
    assert c.get(f"/api/designs/{did}/shop-floor").json()["plan_sha"] == a["plan_sha"]
    wi = c.get(f"/api/designs/{did}/work-instructions").json()
    assert shop_steps(wi)["plan_sha"] == a["plan_sha"]


def test_tick_untick_progress_and_append_only_history(env):
    c, app, did, out = env
    glb_before = (out / "model.glb").read_bytes()
    with app.state.sm() as s:
        parts_before = [tuple(r) for r in s.execute(text("SELECT part_no, kind, material_id, bbox_mm FROM design_parts WHERE design_id = :d ORDER BY id"), {"d": did})]
        state_before = s.execute(text("SELECT state, status, summary FROM designs WHERE id = :d"), {"d": did}).one()
    steps = [s["id"] for s in c.get(f"/api/designs/{did}/shop-floor").json()["steps"]]
    r = tick(c, did, steps[0])
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["done"] == 1 and j["total"] == len(steps) and j["state"][steps[0]]["by"] == "Dana" and j["state"][steps[0]]["at"]
    assert tick(c, did, steps[1], by="  Eli  ").json()["state"][steps[1]]["by"] == "Eli"
    again = tick(c, did, steps[0])
    assert again.status_code == 409 and again.json()["detail"].startswith("SHOP_ALREADY_TICKED: ") and "Hint:" in again.json()["detail"]
    un = tick(c, did, steps[0], done=False, by="Fay", note="torque re-checked")
    assert un.status_code == 201 and un.json()["done"] == 1 and un.json()["state"][steps[0]]["done"] is False
    no = tick(c, did, steps[0], done=False)
    assert no.status_code == 409 and no.json()["detail"].startswith("SHOP_NOT_TICKED")
    # other units are independent
    assert tick(c, did, steps[0], unit="BATCH 2026-12/A").json()["done"] == 1
    g = c.get(f"/api/designs/{did}/shop-floor/ticks", params={"unit": "SN-0001"}).json()
    assert g["done"] == 1 and [h["done"] for h in g["history"]] == [False, True, True]                 # newest first, nothing erased
    assert g["history"][0]["by"] == "Fay" and g["history"][0]["note"] == "torque re-checked"
    units = {u["unit"]: u for u in c.get(f"/api/designs/{did}/shop-floor").json()["units"]}
    assert units["SN-0001"]["done"] == 1 and units["BATCH 2026-12/A"]["done"] == 1 and units["SN-0001"]["total"] == len(steps)
    # append-only at the database level
    with app.state.sm() as s:
        for sql in ("UPDATE shop_floor_ticks SET by = 'x'", "DELETE FROM shop_floor_ticks"):
            with pytest.raises(Exception, match="APPEND_ONLY"):
                s.execute(text(sql)); s.commit()
            s.rollback()
        assert s.execute(text("SELECT count(*) FROM shop_floor_ticks")).scalar() == 4
        # ticking never changes the design
        assert [tuple(r) for r in s.execute(text("SELECT part_no, kind, material_id, bbox_mm FROM design_parts WHERE design_id = :d ORDER BY id"), {"d": did})] == parts_before
        assert s.execute(text("SELECT state, status, summary FROM designs WHERE id = :d"), {"d": did}).one() == state_before
    assert (out / "model.glb").read_bytes() == glb_before


@pytest.mark.parametrize("body,code", [
    ({"unit": "", "step_id": "KIT-01", "by": "a"}, "SHOP_UNIT_REQUIRED"),
    ({"unit": "  ", "step_id": "KIT-01", "by": "a"}, "SHOP_UNIT_REQUIRED"),
    ({"unit": "-bad", "step_id": "KIT-01", "by": "a"}, "SHOP_BAD_UNIT"),
    ({"unit": "SN<1>", "step_id": "KIT-01", "by": "a"}, "SHOP_BAD_UNIT"),
    ({"unit": "X" * 61, "step_id": "KIT-01", "by": "a"}, "SHOP_BAD_UNIT"),
    ({"unit": "SN-9", "step_id": "KIT-01", "by": ""}, "SHOP_NAME_REQUIRED"),
    ({"unit": "SN-9", "step_id": "KIT-01", "by": "n" * 101}, "SHOP_NAME_TOO_LONG"),
    ({"unit": "SN-9", "step_id": "KIT-01", "by": "a", "note": "n" * 501}, "SHOP_NOTE_TOO_LONG"),
    ({"unit": "SN-9", "step_id": "NOPE-99", "by": "a"}, "SHOP_UNKNOWN_STEP"),
])
def test_bad_input_fails_loudly(env, body, code):
    c, _, did, _ = env
    r = c.post(f"/api/designs/{did}/shop-floor/ticks", json=body)
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d.startswith(code + ": ") and " Hint: " in d


def test_not_found_and_not_ready(env):
    c, app, did, _ = env
    r = c.get("/api/designs/99999/shop-floor")
    assert r.status_code == 404 and r.json()["detail"].startswith("SHOP_DESIGN_NOT_FOUND")
    from dronecad.app.db import Design
    with app.state.sm() as s:
        d = s.get(Design, did)
        q = Design(project_id=d.project_id, upload_id=d.upload_id, number=9, method="print", status="GENERATING", options={}, created_by="t")
        s.add(q); s.commit(); qid = q.id
    r = c.get(f"/api/designs/{qid}/shop-floor")
    assert r.status_code == 409 and r.json()["detail"].startswith("SHOP_NOT_READY") and "Hint:" in r.json()["detail"]
    assert tick(c, qid, "KIT-01").status_code == 409
    r = c.get(f"/api/designs/{did}/shop-floor/ticks")
    assert r.status_code == 422 and r.json()["detail"].startswith("SHOP_UNIT_REQUIRED")


def test_ticks_allowed_on_a_released_design_and_marked_stale_when_steps_change(env):
    c, app, did, _ = env
    from dronecad.app.db import Design, ShopFloorTick
    with app.state.sm() as s:
        s.get(Design, did).state = "RELEASED"; s.commit()
    try:
        sf = c.get(f"/api/designs/{did}/shop-floor").json()
        assert sf["design"]["released"] is True
        assert tick(c, did, sf["steps"][2]["id"], unit="SN-0002").status_code == 201
        with app.state.sm() as s:                       # a tick made against an older step list (e.g. before a rule change) is flagged
            s.add(ShopFloorTick(design_id=did, unit="SN-0002", step_id=sf["steps"][3]["id"], done=True, by="old", plan_sha="0" * 64)); s.commit()
        g = c.get(f"/api/designs/{did}/shop-floor/ticks", params={"unit": "SN-0002"}).json()
        assert g["state"][sf["steps"][3]["id"]]["stale"] is True and g["state"][sf["steps"][2]["id"]]["stale"] is False
    finally:
        with app.state.sm() as s:
            s.get(Design, did).state = "DRAFT"; s.commit()


def test_unit_state_pure():
    from types import SimpleNamespace as N
    from datetime import datetime, timezone
    from dronecad.app.shopfloor_service import unit_state
    t = datetime(2026, 12, 11, tzinfo=timezone.utc)
    rows = [N(id=3, step_id="A", done=False, by="c", account="", note="", plan_sha="s", at=t), N(id=1, step_id="A", done=True, by="a", account="", note="", plan_sha="s", at=t),
            N(id=2, step_id="B", done=True, by="b", account="", note="", plan_sha="s", at=t), N(id=4, step_id="GONE", done=True, by="d", account="", note="", plan_sha="s", at=t)]
    u = unit_state(rows, ["A", "B", "C"], "s")
    assert u["done"] == 1 and u["total"] == 3 and u["state"]["A"]["done"] is False and u["orphans"] == ["GONE"]
    assert [h["id"] for h in u["history"]] == [4, 3, 2, 1]
