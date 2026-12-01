"""EPP moulded design method (epp_moulded) end to end on samples/cad/wing_rough.step: upload -> confirm -> design with two push-fit
components and a tape-hinged aileron -> READY; then the geometry, rule traceability, moulding checks, mass and package are checked.
HEAVY (CAD booleans + moulding analysis, ~1-2 min): run alone, e.g.
  flock /tmp/heavy_tests.lock python -m pytest tests/test_epp_design.py -o addopts="" -q -p no:cacheprovider"""
import csv
import hashlib
import shutil

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.epp_design import area, epp_mass, pick_epp_rules, vol
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
COMPONENTS = [{"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.25, "chord_frac": 0.42},
              {"component_id": "esc_30a", "label": "ESC", "span_frac": 0.12, "chord_frac": 0.42}]
AILERON = [{"name": "Aileron", "span_from_frac": 0.55, "span_to_frac": 0.95, "hinge_chord_frac": 0.75}]


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("epp")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "EPP"}).json()["id"]
    src = (CAD / "wing_rough.step").read_bytes()
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"], "accept_unit_scale": a["unit_needs_confirmation"],
                                                        "confirmed_by": "alice", "material_id": "epp_30"})
    assert r.json()["status"] == "READY", r.text
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "epp_moulded", "technique_id": "epp_moulded", "volume_per_month": 3000,
                                                        "components": COMPONENTS, "control_surfaces": AILERON, "created_by": "alice"})
    assert r.status_code == 201, r.text
    d = c.get(f"/api/designs/{r.json()['id']}").json()
    pkg = st.state_dir / "designs" / str(d["id"]) / "package"
    shapes = {p["part_no"]: cq.importers.importStep(str(pkg / "parts" / f"{p['part_no']}.step")).val() for p in d.get("parts", [])}
    return {"c": c, "st": st, "u": u, "d": d, "pkg": pkg, "shapes": shapes, "src_sha": hashlib.sha256(src).hexdigest()}


def test_design_is_ready_with_the_epp_part_set(flow):
    d = flow["d"]
    assert d["status"] == "READY", d.get("error")
    assert d["method"] == "epp_moulded" and d["options"]["technique_id"] == "epp_moulded" and d["summary"]["technique_id"] == "epp_moulded"
    kinds = sorted(p["kind"] for p in d["parts"])
    assert kinds == sorted(["foam_shell", "foam_shell", "spar_tube", "root_fitting", "hatch_cover", "hatch_cover", "component", "component", "control_surface"])
    nos = {p["part_no"] for p in d["parts"]}
    assert {"WNG-001-SHU", "WNG-001-SHL", "WNG-001-SPAR", "WNG-001-RFT", "WNG-001-CS01"} <= nos
    labels = {p["part_no"]: p["label"] for p in d["parts"]}
    assert labels["WNG-001-SHU"] == "Upper foam shell" and labels["WNG-001-RFT"] == "Root fitting" and labels["WNG-001-CS01"] == "Aileron"
    assert flow["c"].get(f"/api/designs/{d['id']}/techniques/choices").json()["current"]["*"]["technique_id"] == "epp_moulded"


def test_solids_valid_and_shells_split_the_source(flow, rs):
    sh = flow["shapes"]
    for no, s in sh.items():
        assert s.isValid() and vol(s) > 0, no
    src = cq.importers.importStep(str(CAD / "wing_rough.step")).val()
    removed = sum(f["params"].get("removed_mm3", 0) for p in flow["d"]["parts"] for f in p["features"])
    total = vol(sh["WNG-001-SHU"]) + vol(sh["WNG-001-SHL"]) + vol(sh["WNG-001-CS01"])
    assert total < vol(src) and total > 0.9 * vol(src) and removed > 0       # channel, fitting pocket, pockets and hinge gap removed; nothing added
    assert flow["d"]["summary"]["parting"]["kind"] == "mid_thickness" and flow["d"]["summary"]["parting"]["volume_check_mm3"] < 1.0


def test_spar_channel_holds_the_tube_with_the_rule_clearance(flow, rs):
    R = pick_epp_rules(rs)
    sp = flow["d"]["summary"]["spar"]
    rt, clr = R.tube.outer_diameter_mm / 2, R.spar.channel_radial_clearance_mm
    assert sp["channel_diameter_mm"] == pytest.approx(2 * (rt + clr)) and sp["tube_diameter_mm"] == R.tube.outer_diameter_mm
    a0, a1 = (np.array(p) for p in flow["d"]["summary"]["spar_axis_mm"])
    at = lambda y: a0 + (a1 - a0) * (y - a0[1]) / (a1[1] - a0[1])
    p, q = at(200.0), at(300.0)                                   # a span away from the root fitting
    d = (q - p) / np.linalg.norm(q - p)
    cyl = lambda r: cq.Solid.makeCylinder(r, float(np.linalg.norm(q - p)), cq.Vector(*p), cq.Vector(*d))
    shells = [flow["shapes"]["WNG-001-SHU"], flow["shapes"]["WNG-001-SHL"]]
    inside = sum(vol(s.intersect(cyl(rt + clr - 0.02))) for s in shells)
    beyond = sum(vol(s.intersect(cyl(rt + clr + 0.3))) for s in shells)
    assert inside < 0.5 and beyond > 10.0                          # the channel radius is tube radius + clearance (to 0.02 mm)
    tube = flow["shapes"]["WNG-001-SPAR"]
    assert all(vol(s.intersect(tube)) < 1e-3 for s in shells)      # the tube is free in the channel (bonded later)
    assert sum(vol(s.intersect(cyl(rt + clr + 0.3))) > 0 for s in shells) == 2       # both shells hold the tube
    assert sp["channel_end_y_mm"] <= 600 - R.spar.tip_closure_mm + 1e-6 and sp["tube_end_y_mm"] == pytest.approx(sp["channel_end_y_mm"] - R.spar.axial_clearance_mm)


def test_mass_from_the_epp_density_rule(flow, rs):
    R = pick_epp_rules(rs)
    parts = {p["part_no"]: p for p in flow["d"]["parts"]}
    for no in ("WNG-001-SHU", "WNG-001-SHL", "WNG-001-CS01"):
        kg, _ = epp_mass(flow["shapes"][no], R)
        assert parts[no]["mass_g"] == pytest.approx(kg * 1000, rel=2e-3), no            # STEP round trip only
        s = flow["shapes"][no]
        rho = parts[no]["mass_g"] / 1000 / (vol(s) * 1e-9)
        assert R.core_mat.density_kg_m3 < rho < R.shell.moulded_skin_density_kg_m3       # core + denser moulded skin
        exp = (vol(s) - area(s) * R.shell.moulded_skin_thickness_mm) * 30e-9 + area(s) * R.shell.moulded_skin_thickness_mm * 60e-9
        assert parts[no]["mass_g"] == pytest.approx(exp * 1000, rel=2e-3)
        assert "EPP-SHL-001" in parts[no]["mass_note"] and "MAT-EPP30" in parts[no]["mass_note"]


def test_pockets_contain_the_components_with_the_fit_allowance(flow, rs):
    R = pick_epp_rules(rs)
    fit = R.pk.fit_allowance_mm
    shells = [flow["shapes"]["WNG-001-SHU"], flow["shapes"]["WNG-001-SHL"]]
    comps = flow["d"]["summary"]["components"]
    assert [c["component_id"] for c in comps] == ["strobe_light_led", "esc_30a"]
    for c in comps:
        blo, bhi = np.array(c["body_mm"][0]), np.array(c["body_mm"][1])
        plo, phi = np.array(c["pocket_mm"][0]), np.array(c["pocket_mm"][1])
        assert np.allclose(plo, blo - fit) and np.allclose(phi, bhi + fit)
        body = flow["shapes"][c["part_no"]].BoundingBox()
        assert np.allclose([body.xmin, body.ymin, body.zmin, body.xmax, body.ymax, body.zmax], [*blo, *bhi], atol=1e-3)
        inner = cq.Solid.makeBox(*(phi - plo - 0.04), cq.Vector(*(plo + 0.02)))              # the pocket is empty foam-free space
        assert sum(vol(s.intersect(inner)) for s in shells) < 0.5, c["label"]
        cov = next(p for p in flow["d"]["parts"] if p["part_no"] == c["cover"])
        assert cov["process"] == "print" and cov["material_id"] == R.pk.cover_material
        assert flow["shapes"][c["cover"]].BoundingBox().zmax < plo[2]                         # the cover sits below the pocket floor
    feats = [f for p in flow["d"]["parts"] for f in p["features"] if f["kind"] == "push_fit_pocket"]
    assert feats and all(f["rule_id"] == "EPP-PKT-001" and f["params"]["fit_allowance_mm"] == fit for f in feats)


def test_findings_no_interference_and_every_feature_traced(flow, rs):
    d = flow["d"]
    inter = [f for f in d["findings"] if f["check"] == "geometry.interference"]
    assert inter and not any(f["status"] == "FAIL" for f in inter)
    for p in d["parts"]:
        for f in p["features"]:
            assert f["rule_id"] and rs.trace(f["rule_id"]).version == f["rule_version"], (p["part_no"], f["kind"])
    for f in d["findings"]:
        if f["check"] != "analysis.structural":
            assert f["rule_id"], f
    checks = {f["check"] for f in d["findings"]}
    assert {"epp.spar_channel", "epp.pocket", "epp.pocket_fit", "epp.max_section", "epp.control_surface", "mass.section_budget"} <= checks
    assert any(f["check"] == "analysis.structural" and f["status"] == "WARN" for f in d["findings"])


def test_moulding_analysis_ran_on_every_epp_part(flow):
    m = flow["d"]["summary"]["moulding"]
    assert set(m) == {"WNG-001-SHU", "WNG-001-SHL", "WNG-001-CS01"}
    for no, r in m.items():
        assert r["pull"] == "z" and r["draft_rule"] == "MLD-DFT-FOAM" and r["fill_guns"] >= 1, no
    assert any(f["check"].startswith("mould.") and f["rule_id"] and f["rule_id"].startswith("MLD-") for f in flow["d"]["findings"])
    assert any(f["check"].startswith("dfm.") and f["rule_id"] == "DFM-PRC-EPP" for f in flow["d"]["findings"])
    bom = {b["part_no"]: b for b in flow["d"]["summary"]["bom"]}
    assert bom["WNG-001-SHU"]["process_family"] == "foam_moulded" and bom["WNG-001-SHU"]["dfm_process"] == "epp_foam_moulding"
    assert bom["WNG-001-SPAR"]["make_buy"] == "buy" and bom["WNG-001-RFT"]["process_family"] == "injection_moulded"


def test_package_and_source_untouched(flow):
    pkg = flow["pkg"]
    for n in ("assembly.step", "bom.csv", "bom.xlsx", "epp_moulding.csv", "parting.csv", "findings.csv", "nomenclature.csv", "design_document.md",
              "assembly_instructions.md", "manifest.json"):
        assert (pkg / n).exists(), n
    rows = list(csv.DictReader((pkg / "bom.csv").open()))
    assert {"make_buy", "process_family", "dfm_process"} <= set(rows[0])
    dd = (pkg / "design_document.md").read_text()
    assert "EPP moulded" in dd and "Upper foam shell" in dd and "Not a structural analysis" in dd
    assert "push-fit" in (pkg / "assembly_instructions.md").read_text()
    up = flow["c"].get(f"/api/uploads/{flow['u']['id']}").json()
    orig = flow["st"].state_dir / "uploads" / str(up["id"]) / "original.step"
    assert up["sha256"] == flow["src_sha"] == hashlib.sha256(orig.read_bytes()).hexdigest()
    assert hashlib.sha256((CAD / "wing_rough.step").read_bytes()).hexdigest() == flow["src_sha"]
