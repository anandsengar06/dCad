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
    return {"c": c, "pid": pid, "u": u, "d1": d1}


def test_failed_v1_offers_automatic_segments_and_v2_is_made(pr):
    c, d1 = pr["c"], pr["d1"]
    assert d1["status"] == "FAILED" and d1["error"]["code"] == "SEGMENTS_DO_NOT_FIT"
    fx = c.get(f"/api/designs/{d1['id']}/fixes").json()
    assert [f["fix_id"] for f in fx["fixes"]] == ["segments:auto"] and fx["fix_all"]["fix_ids"] == ["segments:auto"]
    seg = fx["fixes"][0]
    assert seg["changes"][0]["option"] == "segments" and seg["changes"][0]["old"] == 1 and seg["changes"][0]["new"] is None
    assert "automatic" in seg["changes"][0]["text"] and seg["rule_id"].startswith("PRN-") and seg["changes_geometry"] is True
    assert c.get(f"/api/designs/{d1['id']}/fixes").json() == fx, "deterministic preview"
    r = _apply(c, d1["id"], ["segments:auto"])
    assert r.status_code == 201, r.text
    assert r.json()["note"].startswith("Corrected copy of v1: Split into as many segments") and "PRN-" in r.json()["note"]
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["number"] == 2 and d2["upload_id"] == d1["upload_id"] and d2["method"] == "print"
    o2 = {k: v for k, v in d2["options"].items() if k not in ("corrected_copy", "previous_design_id")}
    assert o2 == {**d1["options"], "segments": None}
    assert d2["options"]["previous_design_id"] == d1["id"] and d2["notes"][0] == r.json()["note"]
    assert d2["summary"]["segments"] >= 2
    res = c.get(f"/api/designs/{d2['id']}/fix-result").json()
    assert res["ready"] and res["fixed"] == 1 and res["fixes"][0]["cleared"] is True and res["of_number"] == 1
    after = c.get(f"/api/designs/{d1['id']}").json()
    assert {k: after[k] for k in ("options", "status", "error")} == {k: d1[k] for k in ("options", "status", "error")}, "the failed v1 is unchanged"
    pr["d2"] = d2
    pr["fx2"] = c.get(f"/api/designs/{d2['id']}/fixes").json()


def test_print_v2_has_the_fixable_findings(pr):
    d2, fx = pr["d2"], pr["fx2"]
    assert _open(d2, "print.supports") and _open(d2, "balance.cg_envelope")
    ids = [f["fix_id"] for f in fx["fixes"]]
    sup = [f["part_no"] for f in _open(d2, "print.supports")]
    assert ids == [f"supports:{p}" for p in sorted(sup)] + ["ballast:BAL-CG-001"]
    s0 = fx["fixes"][0]
    assert s0["rule_id"] == "PRC-PRINT-001" and s0["changes"][0]["option"] == "supports_accepted" and s0["changes"][0]["old"] == [] and not s0["changes_geometry"]
    assert fx["fix_all"]["fix_ids"] == ids and fx["fix_all"]["left_out"] == []
    codes = {u["check"]: u["code"] for u in fx["unavailable"]}
    assert codes["analysis.structural"] == "ALWAYS_SHOWN" and codes["balance.point_masses"] == "NEEDS_YOU"
    assert "not a structural analysis or airworthiness certification" in fx["disclaimer"]
    assert pr["c"].get(f"/api/designs/{d2['id']}/fixes").json() == fx, "deterministic preview"


def test_refusals_fail_loudly(pr):
    c, d2 = pr["c"], pr["d2"]
    n0 = len(c.get(f"/api/projects/{pr['pid']}/designs").json())
    r = _apply(c, d2["id"], ["ballast:BAL-CG-001"], basis="0" * 24)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "FIX_STALE" and r.json()["detail"]["hint"]
    r = _apply(c, d2["id"], ["thicken:WNG-001-S01"])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "FIX_NOT_AVAILABLE" and "thicken:WNG-001-S01" in r.json()["detail"]["message"]
    r = _apply(c, d2["id"], [])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "FIX_EMPTY"
    r = _apply(c, pr["d1"]["id"], ["segments:auto"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "FIX_ALREADY_MADE" and r.json()["detail"]["design_id"] == d2["id"]
    assert len(c.get(f"/api/projects/{pr['pid']}/designs").json()) == n0, "a refused fix makes no version"


def test_supports_fix_makes_a_copy_with_exactly_that_change(pr):
    c, d2 = pr["c"], pr["d2"]
    fid = pr["fx2"]["fixes"][0]["fix_id"]
    part = fid.split(":", 1)[1]
    before = c.get(f"/api/designs/{d2['id']}").json()
    r = _apply(c, d2["id"], [fid])
    assert r.status_code == 201, r.text
    d3 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d3["status"] == "READY", d3.get("error")
    o3 = {k: v for k, v in d3["options"].items() if k not in ("corrected_copy", "previous_design_id")}
    o2 = {k: v for k, v in d2["options"].items() if k not in ("corrected_copy", "previous_design_id")}
    assert o3 == {**o2, "supports_accepted": [part]}
    assert d3["notes"][0] == f"Corrected copy of v2: {pr['fx2']['fixes'][0]['title']} (PRC-PRINT-001)"
    assert not _open(d3, "print.supports", part)
    acc = [f for f in d3["findings"] if f["check"] == "print.supports" and f["part_no"] == part]
    assert acc and acc[0]["status"] == "PASS" and "accepted" in acc[0]["message"] and acc[0]["rule_id"] == "PRC-PRINT-001"
    assert [(p["part_no"], p["mass_g"]) for p in d3["parts"]] == [(p["part_no"], p["mass_g"]) for p in d2["parts"]], "no geometry change"
    res = c.get(f"/api/designs/{d3['id']}/fix-result").json()
    assert res["fixed"] == 1 and res["fixes"][0]["cleared"] is True
    after = c.get(f"/api/designs/{d2['id']}").json()
    assert {k: after[k] for k in ("options", "findings", "status", "summary", "parts")} == {k: before[k] for k in ("options", "findings", "status", "summary", "parts")}
    au = c.get("/api/audit", params={"entity_type": "design", "entity_id": d3["id"]}).json()["entries"]
    e = next(x for x in au if x["action"] == "design.corrected_copy")
    assert e["detail"]["from_design_id"] == d2["id"] and e["detail"]["fixes"][0]["changes"] == [{"option": "supports_accepted", "old": [], "new": [part]}]
    assert e["detail"]["note"] == d3["notes"][0]
    r = _apply(c, d2["id"], [fid])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "FIX_ALREADY_MADE"


def test_ballast_fix_adds_the_exact_suggested_point_mass(pr):
    c, d2 = pr["c"], pr["d2"]
    bal = c.get(f"/api/designs/{d2['id']}/balance", params={"target": "nearest"}).json()
    sug = bal["suggestion"]["ballast"]
    b = next(f for f in pr["fx2"]["fixes"] if f["kind"] == "ballast")
    want = {"name": BALLAST_NAME, "mass_g": sug["mass_g"], "x_mm": sug["arm_x_mm"], "y_mm": 0.0, "z_mm": round(bal["cg_mm"][2], 2)}
    assert b["changes"][0]["new"] == want and b["rule_id"] == "BAL-CG-001" and "Suggestion only" in b["note"]
    r = _apply(c, d2["id"], ["ballast:BAL-CG-001"])
    assert r.status_code == 201, r.text
    d4 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d4["status"] == "READY", d4.get("error")
    assert d4["options"]["point_masses"] == [want]
    strip = ("corrected_copy", "previous_design_id", "point_masses", "point_masses_updated")
    assert {k: v for k, v in d4["options"].items() if k not in strip} == {k: v for k, v in d2["options"].items() if k not in strip}
    assert sug["rounding"] == "ceil" and sug["mass_g"] == int(sug["mass_g"]) and sug["mass_g"] >= sug["exact_mass_g"]
    assert "rounds the exact" in b["value_source"]
    assert not _open(d4, "balance.cg_envelope"), "the rounded-up ballast lands the CG clear of the warn margin: BAL-CG-001 PASS"
    b4 = c.get(f"/api/designs/{d4['id']}/balance").json()
    assert [f["status"] for f in b4["findings"] if f["check"] == "balance.cg_envelope"] == ["PASS"]
    res = c.get(f"/api/designs/{d4['id']}/fix-result").json()
    assert res["fixes"][0]["fix_id"] == "ballast:BAL-CG-001" and res["fixes"][0]["cleared"] is True and res["fixed"] == 1
    assert res["fixes"][0]["was"] == "FAIL" and res["fixes"][0]["now"] == "PASS"
    assert [(p["part_no"], p["mass_g"]) for p in d4["parts"]] == [(p["part_no"], p["mass_g"]) for p in d2["parts"]]
    assert d4["findings"] == d2["findings"], "a point mass changes no geometry: the regenerated checks are identical (deterministic)"
    assert "ballast:BAL-CG-001" not in [f["fix_id"] for f in c.get(f"/api/designs/{d4['id']}/fixes").json()["fixes"]], "never a second ballast"
    pr["d4"] = d4


def test_fix_all_applies_every_independent_fix_in_one_version(pr):
    c, d2, fx = pr["c"], pr["d2"], pr["fx2"]
    ids = fx["fix_all"]["fix_ids"]
    r = _apply(c, d2["id"], ids)
    assert r.status_code == 201, r.text
    d5 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d5["status"] == "READY", d5.get("error")
    sup = sorted(f["part_no"] for f in _open(d2, "print.supports"))
    assert d5["options"]["supports_accepted"] == sup and d5["options"]["point_masses"] == pr["d4"]["options"]["point_masses"]
    assert d5["options"]["corrected_copy"]["fix_ids"] == ids
    res = c.get(f"/api/designs/{d5['id']}/fix-result").json()
    assert res["ready"] and [x["fix_id"] for x in res["fixes"]] == ids
    for p in sup:
        assert not _open(d5, "print.supports", p)
    assert res["fixed"] == sum(1 for x in res["fixes"] if x["cleared"]) and res["fixed"] >= len(sup)
    assert res["after"]["FAIL"] <= res["before"]["FAIL"]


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


def test_epp_thin_wall_offers_thicker_wing_and_ballast_clears_the_cg(epp):
    c, d1 = epp["c"], epp["d1"]
    walls = _open(d1, "mould.foam_wall")
    assert walls and walls[0]["status"] == "FAIL"
    fx = c.get(f"/api/designs/{d1['id']}/fixes").json()
    # the sample wing's thinnest wall is ~2.5 mm against a 6 mm minimum: x2.5 is a different aerofoil, so the thicker copy is NOT offered
    assert [f["fix_id"] for f in fx["fixes"]] == ["ballast:BAL-CG-001"]
    un = [u for u in fx["unavailable"] if u["check"] in ("mould.foam_wall", "dfm.wall")]
    assert all(u["code"] == "AS_DRAWN_SHAPE" and "drawn" in u["reason"] for u in un)
    r = _apply(c, d1["id"], ["ballast:BAL-CG-001"])
    assert r.status_code == 201, r.text
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["findings"] == d1["findings"], "a point mass changes no geometry: the stored checks are identical"
    assert [p["name"] for p in d2["options"]["point_masses"]] == [BALLAST_NAME]
    res = c.get(f"/api/designs/{d2['id']}/fix-result").json()
    assert not _open(d2, "balance.cg_envelope"), "BAL-CG-001 PASS on the copy"
    f0 = res["fixes"][0]
    assert f0["was"] == "FAIL" and f0["now"] == "PASS" and f0["cleared"] is True and res["fixed"] == 1, res


def test_too_large_a_thickening_is_not_offered_on_the_real_sample_wing(epp):
    c, d1 = epp["c"], epp["d1"]
    fx = c.get(f"/api/designs/{d1['id']}/fixes").json()
    assert not [f for f in fx["fixes"] if f["kind"] == "thicken_wall"]
    assert any(u["check"] == "mould.foam_wall" and u["status"] == "FAIL" for u in fx["unavailable"]), "stays listed (with a How to fix)"


def test_thicken_geometry_scales_only_the_thickness():
    import cadquery as cq
    import numpy as np
    import trimesh
    from dronecad.app.pipeline import _thicken_geometry
    box = cq.Workplane("XY").box(100, 300, 10).val()
    mesh = trimesh.creation.box((100, 300, 10))
    sh, m = _thicken_geometry(box, mesh, 1.5)
    bb = sh.BoundingBox()
    assert abs(bb.xlen - 100) < 1e-6 and abs(bb.ylen - 300) < 1e-6 and abs(bb.zlen - 15) < 1e-6
    assert abs(sh.Center().z - box.Center().z) < 1e-6, "scaled about the mid-plane"
    assert np.allclose(m.extents, [100, 300, 15]) and np.allclose(m.bounds.mean(axis=0), mesh.bounds.mean(axis=0))


def test_thicken_is_pure_deterministic_and_bounded():
    msg = "Wall 1.2 mm (10th percentile) is below the bead-foam minimum 2.0 mm (3 bead layers x 0.7 mm, MLD-FOAM-001)."
    f = [{"check": "mould.foam_wall", "status": "FAIL", "message": msg, "rule_id": "MLD-FOAM-001", "rule_version": 1, "part_no": "W-U"}]
    a = propose(method="epp_moulded", options={}, findings=copy.deepcopy(f), balance=None, parts=[], part_class="wing")
    assert [x["fix_id"] for x in a["fixes"]] == ["thicken:wing"] and a["fixes"][0]["changes"][0]["new"] == 1.75     # 2.0/1.2*1.05 = 1.75
    assert a == propose(method="epp_moulded", options={}, findings=copy.deepcopy(f), balance=None, parts=[], part_class="wing")
    assert apply_options({}, a["fixes"]) == {"thickness_scale": 1.75}
    for kw in ({"part_class": "vertical_tail"}, {"part_class": "fuselage"}, {"part_class": None}):          # thickness axis not known: not offered
        assert propose(method="epp_moulded", options={}, findings=f, balance=None, parts=[], **kw)["fixes"] == []
    assert propose(method="print", options={}, findings=f, balance=None, parts=[], part_class="wing")["fixes"] == []
    assert propose(method="epp_moulded", options={"thickness_scale": 1.5}, findings=f, balance=None, parts=[], part_class="wing")["fixes"] == [], "not offered twice"
    far = [dict(f[0], message=msg.replace("Wall 1.2", "Wall 0.5"))]                                           # 2.0/0.5 = x4.2: beyond the cap
    out = propose(method="epp_moulded", options={}, findings=far, balance=None, parts=[], part_class="wing")
    assert out["fixes"] == [] and out["unavailable"], "too far to scale: falls back to 'how to fix'"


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


# ------------------------------------------------------------------ pure: the suggested ballast is rounded UP to clear the warn margin
def test_ballast_is_rounded_up_to_whole_grams_clear_of_the_warn_margin():
    from types import SimpleNamespace
    from dronecad.mass.balance import round_up_ballast
    mac = SimpleNamespace(pct_at_x=lambda x: x * 100.0)                  # x in m -> % MAC, LE at 0
    env = SimpleNamespace(forward_pct=25.0, aft_pct=35.0, margin_pct=2.0)
    # CG at 40% MAC, 1 kg; ballast at the LE (x 0): exact m = 1 (0.33 - 0.40) / (0 - 0.33) = 0.212121 kg -> 213 g (ceil)
    g, how = round_up_ballast(1.0, 0.40, 0.0, 0.07 / 0.33, mac, env, "nearest")
    assert (g, how) == (213.0, "ceil")
    assert 27.0 < mac.pct_at_x(0.40 / (1 + g / 1000.0)) < 33.0
    # an exact whole-gram mass lands ON the 33% edge (a WARN): one more gram is added
    g, how = round_up_ballast(0.33, 0.40, 0.0, 0.07, mac, env, "nearest")
    assert how == "ceil" and g in (71.0, 72.0) and mac.pct_at_x(0.33 * 0.40 / (0.33 + g / 1000.0)) < 33.0
    # an arm inside the warn margin can never land the CG clear: keep the plain rounded-up value and say so
    g, how = round_up_ballast(1.0, 0.40, 0.34, 1.2345, mac, env, "nearest")
    assert (g, how) == (1235.0, "not_clear")
    # deterministic
    assert round_up_ballast(1.0, 0.40, 0.0, 0.07 / 0.33, mac, env, "nearest") == (213.0, "ceil")
