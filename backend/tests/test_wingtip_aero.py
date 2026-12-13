"""Wingtip cruise estimate (backend/dronecad/analysis/wingtip_aero.py, winglets.yaml WGL-AERO-001, docs/WINGLETS.md "Cruise estimate"):
the vortex lattice against known results (elliptic wing e = 1, rectangular wings against lifting-line theory), a winglet lowers the
induced drag, the estimate is deterministic, and wrong inputs fail loudly. An estimate only: not CFD or flight test.
HEAVY (tip generation and one wing design through the API): run alone, e.g.
  flock /tmp/heavy_tests.lock python -m pytest tests/test_wingtip_aero.py -q"""
import json
import math
import shutil

import numpy as np
import pytest
from fastapi.testclient import TestClient

from dronecad.analysis import wingtip_aero as wa
from dronecad.generate import wingtip as wt
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def A(rs):
    return rs.winglets.aero


def _rect(ar, c=0.2, n=3):
    s = ar * c / 2.0
    y = np.linspace(0.0, s, n)
    z = np.zeros(n)
    return wa.Surface(np.column_stack([z, y, z]), np.column_stack([np.full(n, c), y, z]))


def _ellipse(ar, n=400):
    s = 1.0
    c0 = 8.0 * s / (math.pi * ar)
    th = np.linspace(0.0, math.pi / 2.0, n)
    y, c = s * np.sin(th), c0 * np.cos(th)
    z = np.zeros(n)
    return wa.Surface(np.column_stack([-c / 4.0, y, z]), np.column_stack([3.0 * c / 4.0, y, z]))


def _e(surf, A, lift=10.0):
    S, b = wa.ref_geometry(surf)
    fine, coarse = wa.unit_solutions(surf, A)
    return wa.solve_cruise(fine, lift, 1.2, 15.0, S, b, coarse)


def _lifting_line_e(ar, n=80):
    """Prandtl lifting line (Glauert's method, 2 pi section lift slope) for a rectangular wing: the reference e."""
    th = np.arange(1, n + 1) * math.pi / (2 * n + 1)
    k = np.arange(1, 2 * n, 2)
    mu = 2.0 * math.pi / (4.0 * ar)
    M = np.sin(np.outer(th, k)) * (mu * k[None, :] + np.sin(th)[:, None])
    a = np.linalg.solve(M, mu * np.sin(th))
    return 1.0 / (1.0 + float(np.sum(k[1:] * (a[1:] / a[0]) ** 2)))


# ------------------------------------------------------------------ the lattice against known results
def test_elliptic_wing_has_span_efficiency_one(A):
    for ar in (5, 8):
        r = _e(_ellipse(ar), A)
        assert r.e == pytest.approx(1.0, abs=0.01), (ar, r.e)
        assert r.cdi == pytest.approx(r.cl ** 2 / (math.pi * ar), rel=0.01)


@pytest.mark.parametrize("ar", [6, 8, 10])
def test_rectangular_wing_matches_lifting_line(A, ar):
    """Rectangular wings: e below 1 and within 0.045 of Prandtl's lifting line (a lifting-surface model sits a few hundredths above
    lifting-line theory for rectangular wings); higher aspect ratio, lower e."""
    r = _e(_rect(ar), A)
    ll = _lifting_line_e(ar)
    assert r.e < 1.0 and abs(r.e - ll) <= 0.045, (ar, r.e, ll)
    assert r.e > _e(_rect(ar + 2), A).e


def test_twisted_wing_is_stable_on_finer_grids(A):
    """A rectangular AR 7 wing with 2 deg washout (the trailing edge rises towards the tip): the same e on a coarse and a fine grid
    (the trailing legs follow the panels to the trailing edge, so they never pierce the panels behind)."""
    w = _rect(7, n=9)
    s = w.le[-1, 1]
    w.te[:, 2] = 0.2 * np.tan(np.radians(2.0)) * w.le[:, 1] / s
    S, b = wa.ref_geometry(w)
    es = [wa.solve_cruise(wa.vlm(w, n, 4), 10.0, 1.2, 15.0, S, b, wa.vlm(w, n // 2, 4)).e for n in (24, 48, 96)]
    assert max(es) - min(es) < 0.01 and 0.9 < es[-1] < 1.02, es


def test_lift_slope_is_sensible(A):
    """3D lift slope of an AR 8 elliptic wing: below 2 pi and close to 2 pi / (1 + 2 / AR)."""
    surf = _ellipse(8)
    S, b = wa.ref_geometry(surf)
    r = _e(surf, A, lift=0.5 * 1.2 * 15.0 ** 2 * S * 0.5)        # CL 0.5
    a = r.cl / math.radians(r.alpha_deg)
    assert r.cl == pytest.approx(0.5, rel=1e-6) and 0.85 * 2 * math.pi / 1.25 < a < 2 * math.pi / 1.25


def test_a_winglet_lowers_induced_drag(A):
    """A rectangular AR 8 wing with a vertical fin of 10 % of the half-span at its tip: less induced drag at the same lift."""
    w = _rect(8, n=3)
    s = w.le[-1, 1]
    fin_le = np.array([[0.0, s, 0.1 * s * k / 4.0] for k in range(1, 5)])
    fin_te = fin_le + np.array([0.2, 0.0, 0.0])
    wl = wa.Surface(np.vstack([w.le, fin_le]), np.vstack([w.te, fin_te]))
    S, b = wa.ref_geometry(w)
    f0, c0 = wa.unit_solutions(w, A)
    f1, c1 = wa.unit_solutions(wl, A, f0["root"])
    plain = wa.solve_cruise(f0, 10.0, 1.2, 15.0, S, b, c0)
    fin = wa.solve_cruise(f1, 10.0, 1.2, 15.0, S, b, c1)
    assert fin.di_n < 0.95 * plain.di_n and fin.lift_n == pytest.approx(plain.lift_n, rel=1e-9)
    assert fin.root_moment_nm > plain.root_moment_nm                      # the tip load moves outboard


# ------------------------------------------------------------------ inputs fail loudly
def test_wrong_inputs_fail_loudly(A):
    for kw, code in [({"mass_kg": "abc"}, "WINGTIP_AERO_INPUT_INVALID"), ({"mass_kg": 0}, "WINGTIP_AERO_INPUT_OUT_OF_RANGE"),
                     ({"mass_kg": float("nan")}, "WINGTIP_AERO_INPUT_OUT_OF_RANGE"), ({"speed_mps": 1000}, "WINGTIP_AERO_INPUT_OUT_OF_RANGE"),
                     ({"altitude_m": 90000}, "WINGTIP_AERO_INPUT_OUT_OF_RANGE"), ({"density_kg_m3": 5}, "WINGTIP_AERO_INPUT_OUT_OF_RANGE")]:
        with pytest.raises(GenerationError) as e:
            wa.resolve_inputs(A, **kw)
        assert e.value.code == code and e.value.hint and e.value.message, kw
    i = wa.resolve_inputs(A)
    assert "PLACEHOLDER" in i.mass_source and "WGL-AERO-001" in i.speed_source and i.density_kg_m3 == pytest.approx(wa.isa_density(A.default_altitude_m))
    assert wa.resolve_inputs(A, density_kg_m3="1.1").density_kg_m3 == 1.1


def test_isa_density():
    assert wa.isa_density(0.0) == pytest.approx(1.225) and wa.isa_density(1000.0) == pytest.approx(1.1117, abs=1e-3)


# ------------------------------------------------------------------ the sample wing with the real tips
@pytest.fixture(scope="module")
def sample(rs):
    W = rs.winglets
    L = load_cad(CAD / "wing_rough.step")
    wing, wet, tipface = wa.wing_surface(L.mesh, W)
    tips = []
    for t in ("plain", "blended", "raked"):
        sp = wt.resolve_spec(rs, {"type_id": t})
        g = wa.tip_geometry(L.mesh, sp, W, tipface)
        tips.append(wa.TipAero(t, sp.label, sp.rule_id, sp.rule_version, wa.join(wing, g), g["added_wetted_m2"], 0.0))
    return {"base": wa.TipAero("none", "No tip", "", 0, wing), "tips": tips, "wet": wet}


def test_sample_tips_lower_drag_and_cite_the_rule(rs, A, sample):
    out = wa.compare(sample["base"], sample["tips"], wa.resolve_inputs(A), A, sample["wet"])
    R = {r["type_id"]: r for r in out["rows"]}
    assert out["rule_id"] == "WGL-AERO-001" and out["rule_version"] == A.version and "not CFD or flight test" in out["note"]
    assert "airworthiness" in out["note"]
    assert R["none"]["vs_no_tip"]["induced_drag_pct"] == 0.0 and 0.6 < R["none"]["e"] < 1.0
    for t in ("plain", "blended", "raked"):
        v = R[t]["vs_no_tip"]
        assert v["induced_drag_pct"] < 0 and v["total_drag_pct"] < 0 and v["l_over_d_pct"] > 0 and v["range_endurance_pct"] > 0, (t, v)
        assert v["root_moment_pct"] > 0, "a tip carries load outboard: the root bending goes up"
        assert R[t]["rule_id"].startswith("WGL-") and R[t]["added_wetted_cm2"] > 0
    assert R["blended"]["vs_no_tip"]["induced_drag_pct"] < R["plain"]["vs_no_tip"]["induced_drag_pct"]


def test_estimate_is_byte_identical(rs, A, sample):
    a = json.dumps(wa.compare(sample["base"], sample["tips"], wa.resolve_inputs(A), A, sample["wet"]), sort_keys=True)
    b = json.dumps(wa.compare(sample["base"], sample["tips"], wa.resolve_inputs(A), A, sample["wet"]), sort_keys=True)
    assert a == b


def test_too_slow_or_too_heavy_fails_loudly(A, sample):
    with pytest.raises(GenerationError) as e:
        wa.compare(sample["base"], sample["tips"], wa.resolve_inputs(A, mass_kg=40, speed_mps=5), A, sample["wet"])
    assert e.value.code == "WINGTIP_AERO_CL_TOO_HIGH" and "WGL-AERO-001" in e.value.message and e.value.hint


# ------------------------------------------------------------------ through the API
@pytest.fixture(scope="module")
def api(tmp_path_factory):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    tmp = tmp_path_factory.mktemp("aero")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Aero"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                                                        "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "alice"})
    assert r.json()["status"] == "READY", r.text
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "alice"})
    d1 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d1["status"] == "READY", d1.get("error")
    return {"c": c, "d1": d1}


def test_api_estimate_per_tip_with_inputs_and_mass(api):
    c, d1 = api["c"], api["d1"]
    r = c.get(f"/api/designs/{d1['id']}/wingtip/aero")
    assert r.status_code == 200, r.text
    out = r.json()
    ids = [x["type_id"] for x in out["rows"]]
    assert ids[0] == "none" and {"plain", "blended", "raked"} <= set(ids)
    assert out["inputs"]["mass_source"].startswith("default mass (WGL-AERO-001") and out["status"] == "PLACEHOLDER"
    B = next(x for x in out["rows"] if x["type_id"] == "blended")
    assert B["added_mass_g"] > 0 and B["added_mass_g"] == pytest.approx(2 * B["added_mass_per_tip_g"], abs=0.11)
    me = out["mass_estimate"]                         # a printed wing: the tip is printed like its segments (WGL-MFG-002), mass from the print settings
    assert me["make"] == "print" and "printed in petg" in me["words"] and "WGL-MFG-002" in me["words"] and "not CFD" in out["note"]
    again = c.get(f"/api/designs/{d1['id']}/wingtip/aero")
    assert again.content == r.content, "cached geometry, same bytes"
    r2 = c.get(f"/api/designs/{d1['id']}/wingtip/aero", params={"mass_kg": "3", "speed_mps": "18", "altitude_m": "500"}).json()
    assert r2["inputs"]["mass_source"] == "typed in" and r2["inputs"]["speed_mps"] == 18
    bad = c.get(f"/api/designs/{d1['id']}/wingtip/aero", params={"speed_mps": "fast"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "WINGTIP_AERO_INPUT_INVALID" and bad.json()["detail"]["hint"]
    bad = c.get(f"/api/designs/{d1['id']}/wingtip/aero", params={"mass_kg": "500"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "WINGTIP_AERO_INPUT_OUT_OF_RANGE"
