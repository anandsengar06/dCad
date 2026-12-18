"""EPP control surface with plastic leaf hinges (EPP-HNG-001): hinge type "plastic" cuts pockets across the hinge gap and adds purchased hinge
parts instead of a tape hinge. HEAVY (CAD booleans + moulding analysis): run alone, e.g.
  flock /tmp/heavy_tests.lock python -m pytest tests/test_epp_plastic_hinge.py -o addopts="" -q -p no:cacheprovider"""
import shutil

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
AIL = {"name": "Aileron", "span_from_frac": 0.55, "span_to_frac": 0.95, "hinge_chord_frac": 0.5, "hinge": "plastic"}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("epph")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "EPP hinges"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"], "accept_unit_scale": a["unit_needs_confirmation"],
                                                        "confirmed_by": "alice", "material_id": "epp_30"})
    assert r.json()["status"] == "READY", r.text
    return {"c": c, "st": st, "u": u}


def make(app, cs):
    return app["c"].post(f"/api/uploads/{app['u']['id']}/designs", json={"method": "epp_moulded", "technique_id": "epp_moulded", "volume_per_month": 3000,
                                                                         "control_surfaces": cs, "created_by": "alice"})


@pytest.fixture(scope="module")
def flow(app):
    r = make(app, [AIL])
    assert r.status_code == 201, r.text
    d = app["c"].get(f"/api/designs/{r.json()['id']}").json()
    assert d["status"] == "READY", d.get("error")
    pkg = app["st"].state_dir / "designs" / str(d["id"]) / "package"
    shapes = {p["part_no"]: cq.importers.importStep(str(pkg / "parts" / f"{p['part_no']}.step")).val() for p in d["parts"]}
    return {**app, "d": d, "shapes": shapes}


def parts_of(flow, suffix):
    return [p for p in flow["d"]["parts"] if p["part_no"].split("-CS01-")[-1].startswith(suffix) and "-CS01-" in p["part_no"]]


def test_hinges_are_purchased_catalogue_parts_not_tape(flow, rs):
    H = rs.epp.plastic_hinge
    hinges = parts_of(flow, "HNG")
    assert len(hinges) >= H.min_count
    part = next(q for q in H.parts if q.id == H.default_part)
    for p in hinges:
        assert p["process"] == "purchased" and p["kind"] == "hinge_leaf"
        ft = next(f for f in p["features"] if f["kind"] == "plastic_hinge_leaf")
        assert ft["rule_id"] == "EPP-HNG-001" and ft["params"]["sku"] == part.sku
    cs = next(p for p in flow["d"]["parts"] if p["part_no"] == "WNG-001-CS01")
    assert not any(f["kind"] == "tape_hinge" for f in cs["features"]) and any(f["kind"] == "plastic_hinge" for f in cs["features"])
    s = flow["d"]["summary"]["control_surfaces"][0]
    assert s["hinge_type"] == "plastic" and s["hinges"] == len(hinges)


def test_pockets_hold_the_hinge_and_hinges_are_spaced_by_the_rule(flow, rs):
    H = rs.epp.plastic_hinge
    foam = [flow["shapes"][n] for n in ("WNG-001-SHU", "WNG-001-SHL", "WNG-001-CS01")]
    ys = []
    for p in parts_of(flow, "HNG"):
        h = flow["shapes"][p["part_no"]]
        assert h.isValid() and sum(f.intersect(h).Volume() for f in foam) < 0.5, f"{p['part_no']} overlaps foam (no pocket)"
        ys.append(h.Center().y)
        pockets = [n for n in ("WNG-001-SHU", "WNG-001-SHL", "WNG-001-CS01") if any(f["kind"] == "hinge_pocket" and f["params"]["for"] == p["part_no"]
                   for q in flow["d"]["parts"] if q["part_no"] == n for f in q["features"])]
        assert "WNG-001-CS01" in pockets and len(pockets) >= 2, "pocket in the surface and at least one wing shell"
    ys.sort()
    assert all(b - a <= H.max_pitch_mm + 1.0 for a, b in zip(ys, ys[1:]))


def test_findings_trace_to_the_rule_and_strength_is_marked_unknown(flow):
    F = {f["check"]: f for f in flow["d"]["findings"] if f["check"].startswith("epp.") and f["part_no"] in (None, "WNG-001-CS01") or f["check"] == "epp.plastic_hinge"}
    assert F["epp.plastic_hinge"]["status"] == "PASS" and F["epp.plastic_hinge"]["rule_id"] == "EPP-HNG-001"
    assert F["epp.hinge_strength"]["status"] == "WARN" and "NOT assessed" in F["epp.hinge_strength"]["message"]


def test_work_instructions_join_surface_by_hinges_never_foam_to_foam(flow):
    r = flow["c"].get(f"/api/designs/{flow['d']['id']}/work-instructions", params={"volume_per_month": 3000})
    assert r.status_code == 200, r.text
    J = r.json()["joints"]
    pairs = {frozenset((j["a"], j["b"])): j for j in J}
    assert frozenset(("WNG-001-CS01", "WNG-001-SHU")) not in pairs and frozenset(("WNG-001-CS01", "WNG-001-SHL")) not in pairs, "foam is free across the hinge gap"
    hn = [j for j in J if any(str(x).startswith("WNG-001-CS01-HNG") for x in (j["a"], j["b"]))]
    assert hn, "the hinges are joined to the surface / wing"


def test_bad_choices_fail_loudly(app):
    r = make(app, [{**AIL, "hinge_part": "no_such_hinge"}])
    d = app["c"].get(f"/api/designs/{r.json()['id']}").json() if r.status_code == 201 else None
    msg = r.text if d is None else str(d.get("error"))
    assert "EPP_HINGE_PART_UNKNOWN" in msg and "dubro_257" in msg
    r = make(app, [{**AIL, "hinge": "living"}])
    d = app["c"].get(f"/api/designs/{r.json()['id']}").json() if r.status_code == 201 else None
    assert "EPP_LIVING_HINGE_NOT_SUPPORTED" in (r.text if d is None else str(d.get("error")))


def test_hinge_is_a_pinned_two_leaf_hinge_not_a_flat_plate(flow):
    """Each purchased hinge is drawn as two leaves with interleaved knuckles and a pin, so the surface can turn on it."""
    hn = [p for p in flow["d"]["parts"] if "-HNG" in p["part_no"]]
    assert hn
    for p in hn:
        sol = flow["shapes"][p["part_no"]].Solids()
        assert len(sol) == 3, (p["part_no"], len(sol))                      # leaf A, leaf B, pin
        assert all(s.isValid() for s in sol)


def test_swing_through_the_full_throw_is_checked_and_not_obstructed(flow):
    f = [x for x in flow["d"]["findings"] if x["check"] == "epp.control_surface_motion"]
    assert len(f) == 1 and f[0]["status"] == "PASS", f
    assert "30 deg" in f[0]["message"] and f[0]["rule_id"] == "AWC-CSC-001"
    cs = next(c for c in flow["d"]["summary"]["control_surfaces"] if c["name"] == "Aileron")
    assert cs["deflection_checked_deg"] == 30


def test_wing_gets_a_cove_about_the_hinge_axis(flow):
    shells = [p for p in flow["d"]["parts"] if p["part_no"].endswith(("-SHU", "-SHL"))]
    assert any(any(ft["kind"] == "hinge_cove" for ft in p["features"]) for p in shells)


def test_round_nose_is_offered_applied_and_still_swings_through_the_full_throw(flow):
    c, d = flow["c"], flow["d"]
    cs0 = d["summary"]["control_surfaces"][0]
    assert cs0["nose_radius_mm"] == 0.0
    fx = c.get(f"/api/designs/{d['id']}/fixes").json()
    nz = [f for f in fx["fixes"] if f["kind"] == "round_nose"]
    assert [f["fix_id"] for f in nz] == ["nose:round"] and nz[0]["changes_geometry"] is True
    r = c.post(f"/api/designs/{d['id']}/fixes/apply", json={"fix_ids": ["nose:round"], "basis": fx["basis"], "created_by": "alice"})
    assert r.status_code == 201, r.text
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["options"]["round_nose"] is True
    cs2 = d2["summary"]["control_surfaces"][0]
    assert cs2["nose_radius_mm"] > 1.0, cs2
    mo = [f for f in d2["findings"] if f["check"] == "epp.control_surface_motion"]
    assert mo and mo[0]["status"] == "PASS", mo
    fx2 = c.get(f"/api/designs/{d2['id']}/fixes").json()
    assert not [f for f in fx2["fixes"] if f["kind"] == "round_nose"], "not offered twice"
    cove = [f for p in d2["parts"] if p["part_no"].endswith(("SHU", "SHL")) for f in p.get("features", []) if f.get("kind") == "hinge_cove"]
    cove0 = [f for p in d["parts"] if p["part_no"].endswith(("SHU", "SHL")) for f in p.get("features", []) if f.get("kind") == "hinge_cove"]
    if cove and cove0:
        assert max(f["params"]["radius_mm"] for f in cove) <= max(f["params"]["radius_mm"] for f in cove0) + 1e-6
