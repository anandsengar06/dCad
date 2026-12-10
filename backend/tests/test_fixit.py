"""Fix-it buttons (docs/FIX_IT.md): a fix makes a CORRECTED COPY as version N+1 through the normal generation job, never changes the upload or
the current version, records 'Corrected copy of vN: ...' and an audit entry, and reports whether each fix cleared its finding.
Printed wing (samples/cad/wing_rough.step) with an explicit 1 segment -> print.build_volume FAIL, print.supports WARN, BAL-CG-001 FAIL;
EPP wing -> thin foam wall (as drawn, no fix) and BAL-CG-001 (ballast fix).
HEAVY (several CAD generations): run alone, e.g.
  flock /tmp/heavy_tests.lock python -m pytest tests/test_fixit.py -o addopts="" -q -p no:cacheprovider"""
import copy
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.fixit import BALLAST_NAME, apply_options, fix_all, propose
from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


def _client(tmp):
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    return TestClient(create_app(st))


def _wing(c, pid, material=None):
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"], "accept_unit_scale": a["unit_needs_confirmation"],
                                                        "confirmed_by": "alice", **({"material_id": material} if material else {})})
    assert r.json()["status"] == "READY", r.text
    return u


def _all(d):
    return d["findings"] + ((d.get("balance_check") or {}).get("findings") or [])


def _open(d, check, part=None):
    return [f for f in _all(d) if f["check"] == check and f["status"] in ("FAIL", "WARN") and (part is None or f["part_no"] == part)]


def _apply(c, did, ids, basis=None):
    b = basis or c.get(f"/api/designs/{did}/fixes").json()["basis"]
    return c.post(f"/api/designs/{did}/fixes/apply", json={"fix_ids": ids, "basis": b, "created_by": "bob"})


@pytest.fixture(scope="module")
def pr(tmp_path_factory):
    c = _client(tmp_path_factory.mktemp("fixp"))
    pid = c.post("/api/projects", json={"name": "Fix print"}).json()["id"]
    u = _wing(c, pid)
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "segments": 1, "created_by": "alice"})
    assert r.status_code == 201, r.text
    d1 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d1["status"] == "READY", d1.get("error")
    return {"c": c, "pid": pid, "u": u, "d1": d1, "fx1": c.get(f"/api/designs/{d1['id']}/fixes").json()}


def test_print_v1_has_the_fixable_findings(pr):
    d1, fx = pr["d1"], pr["fx1"]
    assert _open(d1, "print.build_volume") and _open(d1, "print.supports") and _open(d1, "balance.cg_envelope")
    ids = [f["fix_id"] for f in fx["fixes"]]
    sup = [f["part_no"] for f in _open(d1, "print.supports")]
    assert ids == ["segments:auto"] + [f"supports:{p}" for p in sorted(sup)] + ["ballast:BAL-CG-001"]
    seg = fx["fixes"][0]
    assert seg["changes"] == [{"option": "segments", "label": "Wing segments", "old": 1, "new": None, "unit": "segments",
                               "text": seg["changes"][0]["text"]}] and "automatic" in seg["changes"][0]["text"] and seg["rule_id"].startswith("PRN-")
    s0 = next(f for f in fx["fixes"] if f["kind"] == "accept_supports")
    assert s0["rule_id"] == "PRC-PRINT-001" and s0["changes"][0]["option"] == "supports_accepted" and s0["changes"][0]["old"] == []
    # fix all: everything except the ballast (another fix changes the parts, so the ballast is computed again on the copy)
    assert fx["fix_all"]["fix_ids"] == ids[:-1] and [x["fix_id"] for x in fx["fix_all"]["left_out"]] == ["ballast:BAL-CG-001"]
    codes = {u["check"]: u["code"] for u in fx["unavailable"]}
    assert codes["analysis.structural"] == "ALWAYS_SHOWN" and codes["balance.point_masses"] == "NEEDS_YOU"
    assert "not a structural analysis or airworthiness certification" in fx["disclaimer"]


def test_preview_is_deterministic(pr):
    c, d1 = pr["c"], pr["d1"]
    assert c.get(f"/api/designs/{d1['id']}/fixes").json() == pr["fx1"]


def test_refusals_fail_loudly(pr):
    c, d1, fx = pr["c"], pr["d1"], pr["fx1"]
    r = _apply(c, d1["id"], ["segments:auto"], basis="0" * 24)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "FIX_STALE" and r.json()["detail"]["hint"]
    r = _apply(c, d1["id"], ["thicken:WNG-001-S01"])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "FIX_NOT_AVAILABLE" and "thicken:WNG-001-S01" in r.json()["detail"]["message"]
    r = _apply(c, d1["id"], [])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "FIX_EMPTY"
    r = _apply(c, d1["id"], ["segments:auto", "ballast:BAL-CG-001"])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "FIX_CONFLICT"
    assert len(c.get(f"/api/projects/{pr['pid']}/designs").json()) == 1, "a refused fix makes no version"


def test_segments_fix_makes_v2_with_exactly_that_change(pr):
    c, d1 = pr["c"], pr["d1"]
    before = c.get(f"/api/designs/{d1['id']}").json()
    r = _apply(c, d1["id"], ["segments:auto"])
    assert r.status_code == 201, r.text
    assert r.json()["note"].startswith("Corrected copy of v1: Split into as many segments") and "PRN-" in r.json()["note"]
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["number"] == 2 and d2["upload_id"] == d1["upload_id"] and d2["method"] == "print"
    o1 = {k: v for k, v in d1["options"].items()}
    o2 = {k: v for k, v in d2["options"].items() if k not in ("corrected_copy", "previous_design_id")}
    assert o2 == {**o1, "segments": None}
    assert d2["options"]["previous_design_id"] == d1["id"] and d2["options"]["corrected_copy"]["fix_ids"] == ["segments:auto"]
    assert d2["notes"][0] == r.json()["note"]
    assert d2["summary"]["segments"] >= 2 and not _open(d2, "print.build_volume")
    res = c.get(f"/api/designs/{d2['id']}/fix-result").json()
    assert res["ready"] and res["fixed"] == 1 and res["not_cleared"] == 0 and res["fixes"][0]["cleared"] is True and res["of_number"] == 1
    assert res["before"]["FAIL"] > res["after"]["FAIL"] - 1
    # the original version is unchanged
    after = c.get(f"/api/designs/{d1['id']}").json()
    assert {k: after[k] for k in ("options", "findings", "status", "summary", "parts")} == {k: before[k] for k in ("options", "findings", "status", "summary", "parts")}
    # audit entry with the fix and the option change
    au = c.get("/api/audit", params={"entity_type": "design", "entity_id": d2["id"]}).json()["entries"]
    e = next(x for x in au if x["action"] == "design.corrected_copy")
    assert e["detail"]["from_design_id"] == d1["id"] and e["detail"]["fixes"][0]["changes"] == [{"option": "segments", "old": 1, "new": None}]
    assert c.get("/api/audit/verify").json().get("ok", True)
    # the same copy again is refused (no loops, no duplicates)
    r = _apply(c, d1["id"], ["segments:auto"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "FIX_ALREADY_MADE" and r.json()["detail"]["design_id"] == d2["id"]
    pr["d2"] = d2


def test_ballast_fix_adds_the_exact_suggested_point_mass(pr):
    c, d2 = pr["c"], pr["d2"]
    fx = c.get(f"/api/designs/{d2['id']}/fixes").json()
    assert "segments:auto" not in [f["fix_id"] for f in fx["fixes"]], "segments are automatic now: no segment fix"
    bal = c.get(f"/api/designs/{d2['id']}/balance", params={"target": "nearest"}).json()
    sug = bal["suggestion"]["ballast"]
    b = next(f for f in fx["fixes"] if f["kind"] == "ballast")
    want = {"name": BALLAST_NAME, "mass_g": sug["mass_g"], "x_mm": sug["arm_x_mm"], "y_mm": 0.0, "z_mm": round(bal["cg_mm"][2], 2)}
    assert b["changes"][0]["new"] == want and b["rule_id"] == "BAL-CG-001" and "Suggestion only" in b["note"]
    r = _apply(c, d2["id"], ["ballast:BAL-CG-001"])
    assert r.status_code == 201, r.text
    d3 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d3["status"] == "READY", d3.get("error")
    assert d3["options"]["point_masses"] == [want]
    assert {k: v for k, v in d3["options"].items() if k not in ("corrected_copy", "previous_design_id", "point_masses", "point_masses_updated")} == \
           {k: v for k, v in d2["options"].items() if k not in ("corrected_copy", "previous_design_id", "point_masses", "point_masses_updated")}
    assert not [f for f in _open(d3, "balance.cg_envelope") if f["status"] == "FAIL"]
    res = c.get(f"/api/designs/{d3['id']}/fix-result").json()
    assert res["fixes"][0]["fix_id"] == "ballast:BAL-CG-001"
    assert res["fixes"][0]["cleared"] == (not _open(d3, "balance.cg_envelope"))
    # the ballast is a point mass, so the parts and the stored checks are the same as v2 (deterministic regeneration)
    assert [(p["part_no"], p["mass_g"]) for p in d3["parts"]] == [(p["part_no"], p["mass_g"]) for p in d2["parts"]]
    assert d3["findings"] == d2["findings"]
    # with a suggested ballast in the version, no second ballast is offered (never a chain)
    assert "ballast:BAL-CG-001" not in [f["fix_id"] for f in c.get(f"/api/designs/{d3['id']}/fixes").json()["fixes"]]


def test_fix_all_applies_every_independent_fix_in_one_version(pr):
    c, d1, fx = pr["c"], pr["d1"], pr["fx1"]
    ids = fx["fix_all"]["fix_ids"]
    r = _apply(c, d1["id"], ids)
    assert r.status_code == 201, r.text
    d4 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d4["status"] == "READY", d4.get("error")
    sup = sorted(f["part_no"] for f in _open(d1, "print.supports"))
    assert d4["options"]["segments"] is None and d4["options"]["supports_accepted"] == sup
    assert d4["options"]["corrected_copy"]["fix_ids"] == ids
    res = c.get(f"/api/designs/{d4['id']}/fix-result").json()
    assert res["ready"] and len(res["fixes"]) == len(ids)
    for x in res["fixes"]:
        assert isinstance(x["cleared"], bool) and (x["cleared"] or x["still"]), x     # cleared, or the remaining finding is named
    assert next(x for x in res["fixes"] if x["fix_id"] == "segments:auto")["cleared"] is True
    # with more segments the part numbers can change: a supports fix whose part no longer needs supports (or no longer exists) is cleared
    for p in sup:
        assert not _open(d4, "print.supports", p)
    assert any(f["check"] == "print.supports" and f["status"] == "PASS" and "accepted" in f["message"] for f in d4["findings"]) or not _open(d4, "print.supports")


# ------------------------------------------------------------------ EPP wing: thin wall as drawn (no fix), ballast fix
@pytest.fixture(scope="module")
def epp(tmp_path_factory):
    c = _client(tmp_path_factory.mktemp("fixe"))
    pid = c.post("/api/projects", json={"name": "Fix EPP"}).json()["id"]
    u = _wing(c, pid, "epp_30")
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "epp_moulded", "technique_id": "epp_moulded", "volume_per_month": 3000, "created_by": "alice"})
    d1 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d1["status"] == "READY", d1.get("error")
    return {"c": c, "d1": d1}


def test_epp_thin_wall_has_no_fix_and_ballast_clears_the_cg(epp):
    c, d1 = epp["c"], epp["d1"]
    walls = _open(d1, "mould.foam_wall")
    assert walls and walls[0]["status"] == "FAIL"
    fx = c.get(f"/api/designs/{d1['id']}/fixes").json()
    assert [f["fix_id"] for f in fx["fixes"]] == ["ballast:BAL-CG-001"]
    un = [u for u in fx["unavailable"] if u["check"] in ("mould.foam_wall", "dfm.wall")]
    assert un and all(u["code"] == "AS_DRAWN_SHAPE" and "drawn" in u["reason"] for u in un)
    r = _apply(c, d1["id"], ["ballast:BAL-CG-001"])
    assert r.status_code == 201, r.text
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["findings"] == d1["findings"], "a point mass changes no geometry: the stored checks are identical"
    assert [p["name"] for p in d2["options"]["point_masses"]] == [BALLAST_NAME]
    res = c.get(f"/api/designs/{d2['id']}/fix-result").json()
    assert res["fixes"][0]["cleared"] is True and res["fixed"] == 1, res
    assert not _open(d2, "balance.cg_envelope")


# ------------------------------------------------------------------ pure: as-drawn bodies get no fix
def test_as_drawn_parts_have_no_fix():
    findings = [{"check": "print.supports", "status": "WARN", "message": "B003 needs supports", "rule_id": "PRC-PRINT-001", "rule_version": 1, "part_no": "ASM-001-B003"},
                {"check": "mould.foam_wall", "status": "FAIL", "message": "thin", "rule_id": "MLD-FOAM-001", "rule_version": 1, "part_no": "ASM-001-B004"}]
    out = propose(method="assembly", options={}, findings=findings, balance=None, parts=[{"part_no": "ASM-001-B003"}, {"part_no": "ASM-001-B004"}],
                  as_drawn=["ASM-001-B003", "ASM-001-B004"])
    assert out["fixes"] == [] and [u["code"] for u in out["unavailable"]] == ["AS_DRAWN", "AS_DRAWN"]
    # the same finding on a generated print part IS fixable
    out = propose(method="print", options={}, findings=findings[:1], balance=None, parts=[{"part_no": "ASM-001-B003"}])
    assert [f["fix_id"] for f in out["fixes"]] == ["supports:ASM-001-B003"]


def test_pure_functions_are_deterministic():
    fs = [{"check": "print.supports", "status": "WARN", "message": "x", "rule_id": "PRC-PRINT-001", "rule_version": 1, "part_no": p} for p in ("W-S02", "W-S01")]
    a = propose(method="print", options={"segments": 3, "supports_accepted": ["W-S09"]}, findings=copy.deepcopy(fs), balance=None, parts=[])
    b = propose(method="print", options={"segments": 3, "supports_accepted": ["W-S09"]}, findings=copy.deepcopy(fs[::-1]), balance=None, parts=[])
    assert a == b and [f["fix_id"] for f in a["fixes"]] == ["supports:W-S01", "supports:W-S02"]
    o = apply_options({"segments": 3, "supports_accepted": ["W-S09"], "point_masses_log": [1]}, a["fixes"])
    assert o == {"segments": 3, "supports_accepted": ["W-S01", "W-S02", "W-S09"]}
    assert fix_all(a["fixes"]) == {"fix_ids": ["supports:W-S01", "supports:W-S02"], "left_out": []}
