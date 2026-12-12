"""Control surfaces on COMPOSITE and FOAM+PLASTIC wings (generate/control_surface_cf.py).

The wing is split at the hinge line: skins, ribs and foam core are cut with the AWC-CSC-001 gap, the cut-out is closed by a
printed wing hinge fitting carrying the JNT-HNG-001 lugs, the surface gets its own skins, end ribs, rib/core pieces and a
printed slotted nose on a purchased pin, a printed horn (JNT-HRN-001), and the result is swept through +/-max_deflection_deg.
Builds are slow (minutes), so there are exactly two design builds (module fixtures; the composite one uses the API pipeline's
inputs: normalized STEP re-import + 0.05 mm tessellation); the refusal tests run the pre-CAD checks
on a stand-in part list (they must raise before any CAD work, so no geometry is needed)."""
import shutil

import numpy as np
import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.composite_design import build_composite_design
from dronecad.generate.composite_wing import pick_composite_rules
from dronecad.generate.control_surface import CSSpec
from dronecad.generate.control_surface_cf import integrate_control_surfaces_cf
from dronecad.generate.foam_design import build_foam_design
from dronecad.generate.model import Feature, GenerationError, GenPart
from dronecad.generate.print_wing import _spar_axis
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
AIL = {"name": "Aileron", "span_from_frac": 0.55, "span_to_frac": 0.92, "hinge_chord_frac": 0.75}
CORE = {"WNG-001-HF01", "WNG-001-CS01-SKU", "WNG-001-CS01-SKL", "WNG-001-CS01-NOS", "WNG-001-CS01-RE1", "WNG-001-CS01-RE2", "WNG-001-CS01-HRN", "WNG-001-CS01-PIN", "WNG-001-CS01-CAP"}
SUMMARY_KEYS = {"name", "part_no", "span_mm", "hinge_line_x_mm", "nose_radius_mm", "gap_mm", "hinges", "pin", "deflection_checked_deg", "segment", "polygon_mm",
                "method", "hinge_type", "wing_fitting", "parts", "clearance", "max_overlap_mm", "mass_g"}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def api_wing(tmp_path_factory):
    """The wing exactly as the API pipeline builds from it: the normalized STEP re-imported and tessellated at 0.05 mm
    (pipeline.run_design). Its mesh differs from load_cad's, and so do the lofted skins built from it."""
    import cadquery as cq
    from dronecad.generate.orientation import tessellate
    step = tmp_path_factory.mktemp("api_wing") / "normalized.step"
    cq.exporters.export(cq.Workplane(obj=cq.Compound.makeCompound([load_cad(CAD / "wing_rough.step").solids[0]])), str(step), exportType="STEP")
    solid = cq.importers.importStep(str(step)).val().Solids()[0]
    return solid, tessellate(solid, 0.05)


@pytest.fixture(scope="module")
def comp_cs(rs, api_wing):
    return build_composite_design(*api_wing, rs, "WNG-001", control_surfaces=[AIL])


@pytest.fixture(scope="module")
def foam_cs(rs, wing):
    return build_foam_design(*wing, rs, "WNG-001", control_surfaces=[AIL])


def _rules(rs):
    hj = next(j for j in rs.joints.joint_types if j.joint_type == "pin_hinge")
    chk = next(c for c in rs.checks.checks if c.check_type == "control_surface_clearance")
    hr = next(j for j in rs.joints.joint_types if j.joint_type == "control_horn")
    return hj, chk, hr


def _common_checks(d, rs, method):
    hj, chk, hr = _rules(rs)
    by = {p.part_no: p for p in d.parts}
    assert CORE <= set(by), sorted(set(CORE) - set(by))
    # every part is a valid solid and every feature traces to a rule
    for p in d.parts:
        assert p.shape.isValid() and p.shape.Volume() > 0, p.part_no
        assert p.mass_kg is not None and p.mass_kg > 0, p.part_no
        for f in p.features:
            assert f.rule_id and f.rule_version, (p.part_no, f.kind)
    # printed hinge hardware: printer default material, solid mass from its rule density
    pmat = rs.material(rs.printer().supported_materials[0])
    for no in ("WNG-001-HF01", "WNG-001-CS01-NOS", "WNG-001-CS01-HRN", "WNG-001-CS01-CAP"):
        p = by[no]
        assert p.process == "print" and p.material_id == pmat.id
        assert p.mass_kg == pytest.approx(p.shape.Volume() * 1e-9 * pmat.density_kg_m3 * (1 + pmat.mass_allowance_pct / 100))
    fit = by["WNG-001-HF01"]
    assert sum(f.kind == "hinge_lug" and f.rule_id == hj.rule_id for f in fit.features) == hj.typed_parameters().hinge_count
    nose = by["WNG-001-CS01-NOS"]
    assert {"hinge_nose", "hinge_slot"} <= {f.kind for f in nose.features}
    assert any(f.kind == "control_horn" and f.rule_id == hr.rule_id for f in by["WNG-001-CS01-HRN"].features)
    # purchased steel pin, mass = volume x the pin material density
    pin = by["WNG-001-CS01-PIN"]
    pm = rs.material(hj.typed_parameters().pin_material)
    assert pin.process == "purchased" and pin.material_id == pm.id
    assert pin.mass_kg == pytest.approx(pin.shape.Volume() * 1e-9 * pm.density_kg_m3 * (1 + pm.mass_allowance_pct / 100))
    assert pin.shape.Volume() == pytest.approx(np.pi * (hj.typed_parameters().pin_diameter_mm / 2) ** 2 * float(pin.features[0].params["length_mm"]), rel=1e-3)
    # pin retention: blind bore at the tip end of the hinge fitting, printed snap cap seated in the fitting at the root end (JNT-HNG-001)
    cap = by["WNG-001-CS01-CAP"]
    fc = next(f for f in cap.features if f.kind == "hinge_cap")
    assert fc.rule_id == hj.rule_id and fc.params["seated_in"] == "WNG-001-HF01" and fc.params["retains"] == pin.part_no and pin.features[0].params["retained_by"] == cap.part_no
    for other in (fit, pin, nose):
        assert cap.shape.intersect(other.shape).Volume() < 1e-3, other.part_no
    assert pin.shape.intersect(fit.shape).Volume() < 1e-3
    # the spar is never cut; wing skins are cut and their ply area follows
    for p in d.parts:
        if p.kind in ("spar_tube", "spar_web", "spar_cap"):
            assert not any(f.kind == "control_surface_cut" for f in p.features), p.part_no
    for no in ("WNG-001-SKU", "WNG-001-SKL"):
        cut = [f for f in by[no].features if f.kind == "control_surface_cut"]
        assert cut and cut[0].params["removed_mm3"] > 0 and cut[0].rule_id == hj.rule_id
    lay = {e["part_no"]: e for e in d.summary["layup"]}
    for no in ("WNG-001-SKU", "WNG-001-SKL", "WNG-001-CS01-SKU", "WNG-001-CS01-SKL"):
        assert lay[no]["area_mm2_per_ply"] == pytest.approx(by[no].shape.Volume() / lay[no]["target_thickness_mm"], rel=1e-3)
    # findings: clearance through the full rule deflection, hinge, bond warning, linkage, no FAIL anywhere, no interference
    F = {f.check: f for f in d.findings}
    assert F["control_surface.clearance"].status == "PASS" and F["control_surface.clearance"].rule_id == chk.rule_id
    assert f"+/-{chk.parameters['max_deflection_deg']:g} deg" in F["control_surface.clearance"].message
    assert F["control_surface.hinge"].rule_id == hj.rule_id and F["control_surface.hinge_bond"].status == "WARN"
    assert F["control_surface.linkage"].rule_id == hr.rule_id and F["control_surface.spar"].status == "PASS"
    assert F["geometry.interference"].status == "PASS"
    assert d.summary["findings"]["FAIL"] == 0, [f.message for f in d.findings if f.status == "FAIL"]
    # summary: same shape as the printed version plus the method details; mass of the moving surface
    cs = d.summary["control_surfaces"]
    assert len(cs) == 1 and SUMMARY_KEYS <= set(cs[0])
    s = cs[0]
    assert s["method"] == method and s["clearance"] == "PASS" and s["gap_mm"] == chk.parameters["min_clearance_mm"] and s["hinges"] == hj.typed_parameters().hinge_count
    assert s["deflection_checked_deg"] == chk.parameters["max_deflection_deg"] and s["wing_fitting"] == "WNG-001-HF01"
    assert s["mass_g"] == pytest.approx(sum(by[n].mass_kg * by[n].qty for n in s["parts"]) * 1000, abs=0.01)
    tot = sum(p.mass_kg * p.qty for p in d.parts)
    assert d.summary["panel_mass_kg"] == pytest.approx(tot) and d.summary["parts_count"] == len(d.parts)
    assert any("control surface" in n for n in d.notes)
    return by


def test_composite_wing_gets_a_hinged_aileron(comp_cs, rs):
    by = _common_checks(comp_cs, rs, "composite")
    R = pick_composite_rules(rs)
    # control-surface skins are the wing laminate (in the ply schedule), its ribs come from the wing ribs aft of the nose
    for no in ("WNG-001-CS01-SKU", "WNG-001-CS01-SKL"):
        assert by[no].process == "composite" and by[no].material_id == R.skin_mat.id
    lay = {e["part_no"] for e in comp_cs.summary["layup"]}
    assert {"WNG-001-CS01-SKU", "WNG-001-CS01-SKL", "WNG-001-CS01-RE1", "WNG-001-CS01-RE2"} <= lay
    cs_ribs = [p for p in comp_cs.parts if p.part_no.startswith("WNG-001-CS01-R") and p.kind == "rib"]
    assert len(cs_ribs) >= 3 and all(p.material_id == R.rib_mat.id for p in cs_ribs)
    # the aft rib pieces of the wing inside the surface span lost their aft part to the surface
    froms = {f.params["from"] for p in cs_ribs for f in p.features if f.kind == "rib" and "from" in f.params}
    assert froms and all(n.endswith("A") for n in froms)
    # the cove + fitting is aft of the rear spar caps everywhere
    s = comp_cs.summary["control_surfaces"][0]
    assert comp_cs.summary["made_mass_kg"] == pytest.approx(sum(p.mass_kg * p.qty for p in comp_cs.parts if p.process != "purchased"))
    assert s["span_mm"][0] == pytest.approx(330.0, abs=0.5) and s["span_mm"][1] == pytest.approx(552.0, abs=0.5)


def test_composite_aileron_bonded_contacts_do_not_interfere(comp_cs):
    """Regression (API build, aileron 0.55-0.92 span, hinge 0.75 chord): the horn was trimmed to the B-rep and sat ~0.29 mm
    into the lofted control-surface skin, and the wing rib cut short at the hinge kept only the deepest ~0.06 mm of its
    pre-existing overlap with the lofted wing skin. Both are now trimmed to the skins as built."""
    bad = [f.message for f in comp_cs.findings if f.check == "geometry.interference" and f.status != "PASS"]
    assert not bad, bad
    by = {p.part_no: p for p in comp_cs.parts}
    horn = by["WNG-001-CS01-HRN"]
    skl = by["WNG-001-CS01-SKL"]
    ix = horn.shape.intersect(skl.shape)
    assert (ix.Volume() if ix.Solids() else 0.0) < 0.05
    assert next(f for f in horn.features if f.kind == "control_horn").params["bonded_to"] == skl.part_no
    for p in comp_cs.parts:                                               # every rib trim is traceable to the rib rule
        for f in p.features:
            if f.kind == "fit_to_skin":
                assert p.kind == "rib" and f.rule_id and f.params["removed_mm3"] > 0 and any(g.kind == "control_surface_cut" for g in p.features)


def test_foam_wing_gets_a_hinged_aileron_with_laser_and_secondary_cuts(foam_cs, rs):
    _common_checks(foam_cs, rs, "foam_plastic")
    flat = {f["part_no"]: f for f in foam_cs.extra["flat_patterns"]}
    # every plywood rib (wing and control surface) has a laser pattern, and the end ribs are flat patterns of their own
    for p in foam_cs.parts:
        if p.kind == "rib":
            assert p.part_no in flat, p.part_no
    assert {"WNG-001-CS01-RE1", "WNG-001-CS01-RE2"} <= set(flat)
    # the wing rib inside the surface span was cut back: its pattern no longer reaches the trailing edge region
    cut_ribs = [p for p in foam_cs.parts if p.kind == "rib" and not p.part_no.startswith("WNG-001-CS") and any(f.kind == "control_surface_cut" for f in p.features)]
    assert cut_ribs
    for p in cut_ribs:
        xs = [x for x, _ in flat[p.part_no]["outline"]]
        assert max(xs) <= p.shape.BoundingBox().xmax + 0.5
    # the surface has its own foam pieces, cut from the hot-wire pieces as a documented secondary operation
    cores = [p for p in foam_cs.parts if p.part_no.startswith("WNG-001-CS01-F")]
    assert cores and all(any("secondary_operation" in f.params for f in p.features) for p in cores)
    hot = {h["part_no"] for h in foam_cs.extra["hotwire"]}
    assert not any(n.startswith("WNG-001-CS01") for n in hot)
    cut_cores = [p for p in foam_cs.parts if p.kind == "foam_core" and p.part_no in hot and any(f.kind == "control_surface_cut" for f in p.features)]
    assert cut_cores and all(any(f.params.get("secondary_operation") for f in p.features if f.kind == "control_surface_cut") for p in cut_cores)
    assert foam_cs.summary["flat"] and len(foam_cs.summary["flat"]) == len(foam_cs.extra["flat_patterns"])


def test_foam_package_and_documents_list_the_control_surface(foam_cs, rs, tmp_path):
    from dronecad.export.package import write_foam_package
    meta = {"design_label": "T / design v1 (WNG-001)", "ruleset_id": rs.ruleset_id, "placeholder_files": list(rs.placeholder_files), "method": "foam_plastic", "design_id": 1}
    write_foam_package(tmp_path, foam_cs, rs, meta)
    for no in CORE:
        assert (tmp_path / "parts" / f"{no}.step").exists(), no
    bom = (tmp_path / "bom.csv").read_text()
    assert all(no in bom for no in CORE)
    assert "WNG-001-CS01-SKU" in (tmp_path / "ply_schedule.csv").read_text()
    assert (tmp_path / "laser" / "WNG-001-CS01-RE1.dxf").exists()
    doc = (tmp_path / "design_document.md").read_text()
    assert "JNT-HNG-001" in doc and "hinge lug" in doc and "AWC-CSC-001" in doc
    assert "WNG-001-CS01-NOS" in (tmp_path / "nomenclature.csv").read_text()
    assert "control_surface.clearance" in (tmp_path / "findings.csv").read_text()


# ---------------------------------------------------------------- refusals: all raised before any CAD work
@pytest.fixture(scope="module")
def standin(rs, wing):
    """The inputs integrate_control_surfaces_cf reads before CAD: two skins (side features only), the spar axis, rules."""
    mesh = wing[1]
    R = pick_composite_rules(rs)
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    ax = _spar_axis(mesh, y0, y1, R.tube.location_pct_chord)
    info = {"axis": [ax.p0.tolist(), ax.p1.tolist()], "layup": [], "rules": R}
    return mesh, R, info


def _skins():
    return [GenPart("WNG-001-SKU", "Upper skin", "skin", None, "x", "composite", features=[Feature("skin", "R", 1, {"side": "upper"})]),
            GenPart("WNG-001-SKL", "Lower skin", "skin", None, "x", "composite", features=[Feature("skin", "R", 1, {"side": "lower"})])]


def _refuse(rs, wing, standin, items, comps=()):
    mesh, R, info = standin
    parts = _skins()
    with pytest.raises(GenerationError) as e:
        integrate_control_surfaces_cf(parts, wing[0], mesh, rs, R, dict(info), CSSpec.parse(items, mesh), "WNG-001", "composite", list(comps))
    assert len(parts) == 2 and all(p.shape is None for p in parts)          # nothing was touched
    return e.value


def test_hinge_line_too_far_forward_hits_the_rear_spar(rs, wing, standin):
    e = _refuse(rs, wing, standin, [{**AIL, "hinge_chord_frac": 0.68}])
    assert e.code == "COS_HITS_SPAR" and "STR-SPR-002" in e.message and "hinge_chord_frac" in e.hint


def test_surface_must_stay_clear_of_the_root_closeout(rs, wing, standin):
    e = _refuse(rs, wing, standin, [{"name": "Flap", "span_from_frac": 0.0, "span_to_frac": 0.3, "hinge_chord_frac": 0.75}])
    assert e.code in ("COS_ACROSS_JOINT", "COS_OUTSIDE_WING")
    e = _refuse(rs, wing, standin, [{"name": "Flap", "span_from_frac": 0.003, "span_to_frac": 0.3, "hinge_chord_frac": 0.75}])
    assert e.code == "COS_ACROSS_JOINT" and "root" in e.message


def test_component_and_cable_conflicts_and_overlaps_are_refused(rs, wing, standin):
    servo = {"component_id": "servo_micro_9g", "label": "Servo", "type": "servo", "envelope_mm": [[190.0, 400.0, 10.0], [210.0, 420.0, 20.0]], "channel_xy_mm": [200.0, 400.0]}
    assert _refuse(rs, wing, standin, [AIL], [servo]).code == "COS_HITS_COMPONENT"
    outboard = {"component_id": "strobe_light_led", "label": "Tip strobe", "type": "light", "envelope_mm": [[100.0, 570.0, 30.0], [110.0, 580.0, 34.0]], "channel_xy_mm": [200.0, 570.0]}
    e = _refuse(rs, wing, standin, [AIL], [outboard])
    assert e.code == "COS_CUTS_CABLE" and "Tip strobe" in e.message
    e = _refuse(rs, wing, standin, [AIL, {**AIL, "name": "Second", "span_from_frac": 0.8, "span_to_frac": 0.9}])
    assert e.code == "COS_OVERLAP"


def test_bent_hinge_line_and_outline_outside_the_wing_are_refused(rs, wing, standin):
    bent = [[330.0, 180.0], [440.0, 190.0], [552.0, 186.0], [552.0, 223.0], [330.0, 222.0]]
    assert _refuse(rs, wing, standin, [{"name": "Bent", "polygon_mm": bent}]).code == "COS_HINGE_NOT_STRAIGHT"
    out = [[330.0, 180.0], [552.0, 188.0], [552.0, 260.0], [330.0, 260.0]]
    assert _refuse(rs, wing, standin, [{"name": "Out", "polygon_mm": out}]).code == "COS_OUTSIDE_WING"


def test_api_stores_control_surfaces_for_composite_and_foam_and_versions_them(tmp_path):
    """Wiring only (bad spans fail at input parsing, before any CAD, so this stays fast): create_design stores the list for
    composite/foam designs, the generator receives it, and the versioning endpoint accepts composite/foam designs."""
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "CS"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as fh:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    bad = [{"name": "x", "span_from_frac": 0.9, "span_to_frac": 0.5}]
    for method in ("composite", "foam_plastic"):
        r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": method, "control_surfaces": bad, "created_by": "a"})
        assert r.status_code == 201, r.text
        g = c.get(f"/api/designs/{r.json()['id']}").json()
        assert g["options"]["control_surfaces"] == bad
        assert g["status"] == "FAILED" and g["error"]["code"] == "COS_BAD_INPUT", g
        r2 = c.post(f"/api/designs/{g['id']}/control-surfaces", json={"control_surfaces": bad + [{"name": "y"}], "created_by": "a"})
        assert r2.status_code == 201, r2.text
        g2 = c.get(f"/api/designs/{r2.json()['id']}").json()
        assert g2["method"] == method and g2["options"]["previous_design_id"] == g["id"] and len(g2["options"]["control_surfaces"]) == 2
        assert g2["status"] == "FAILED" and g2["error"]["code"] == "COS_BAD_INPUT"
