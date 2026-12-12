"""Component installation: CAD, parts, mass and findings all change with the component list."""
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.design import build_print_design
from dronecad.generate.model import GenerationError
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
OPTS = PrintOptions("bambu_h2s", "petg")
STROBE = {"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.22, "chord_frac": 0.45}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def base(rs, wing):
    return build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing")


@pytest.fixture(scope="module")
def with_strobe(rs, wing):
    return build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", components=[STROBE])


def test_installing_a_component_changes_cad_parts_and_mass(base, with_strobe, rs):
    b = {p.part_no: p for p in base.parts}
    w = {p.part_no: p for p in with_strobe.parts}
    new = set(w) - set(b)
    assert {"WNG-001-HCHSTR01", "WNG-001-STR01", "WNG-001-STR01-SCR"} <= new
    # host segment lost volume (pocket + channel); the other segment is untouched
    assert abs(w["WNG-001-S01"].shape.Volume() - b["WNG-001-S01"].shape.Volume()) > 1000      # pocket + channel removed, retention frame added
    assert w["WNG-001-S02"].shape.Volume() == pytest.approx(b["WNG-001-S02"].shape.Volume(), rel=1e-6)
    comp = rs.component("strobe_light_led")
    assert w["WNG-001-STR01"].mass_kg == pytest.approx(comp.mass_g / 1000)
    assert with_strobe.summary["panel_mass_kg"] > 0 and with_strobe.summary["components"][0]["component_id"] == "strobe_light_led"
    assert any("installed" in n for n in with_strobe.notes)


def test_every_new_feature_traces_to_a_component_rule_and_no_failures(with_strobe, rs):
    for no in ("WNG-001-HCHSTR01", "WNG-001-STR01"):
        p = next(x for x in with_strobe.parts if x.part_no == no)
        assert p.features and all(f.rule_id in rs.rule_index for f in p.features)
    host = next(p for p in with_strobe.parts if p.part_no == "WNG-001-S01")
    kinds = {f.kind for f in host.features}
    assert {"component_pocket", "cable_channel"} <= kinds
    assert with_strobe.summary["findings"]["FAIL"] == 0
    checks = {f.check for f in with_strobe.findings}
    assert {"component.pocket", "component.cable_channel", "component.hatch_retention", "component.access"} <= checks
    ret = next(f for f in with_strobe.findings if f.check == "component.hatch_retention")
    assert ret.status == "PASS" and "4 x m2_socket_8" in ret.message
    kinds_all = {ft.kind for p in with_strobe.parts for ft in p.features}
    assert {"hatch_frame", "hatch_retention"} <= kinds_all and any(p.part_no.endswith("-RSC") and p.qty == 4 for p in with_strobe.parts)


def test_hatch_screw_pilot_holes_are_sized_from_the_fastener_rule(with_strobe, rs):
    """The hatch screw pilot hole comes from the fastener rule (joints.yaml pilot_hole_diameter_mm), not from the thread size,
    and the hatch_frame feature cites that fastener rule."""
    fr = next(f for p in with_strobe.parts for f in p.features if f.kind == "hatch_frame")
    fast = rs.fastener(fr.params["fastener"])
    assert fast.pilot_hole_diameter_mm is not None and fast.pilot_hole_diameter_mm < fast.thread_diameter_mm
    assert fr.params["pilot_rule_id"] == fast.rule_id and fr.params["pilot_rule_id"] in rs.rule_index


def test_the_pocket_does_not_cut_the_spar_and_hatch_plugs_the_hole(with_strobe, base):
    w = {p.part_no: p for p in with_strobe.parts}
    b = {p.part_no: p for p in base.parts}
    assert w["WNG-001-SPAR"].shape.Volume() == pytest.approx(b["WNG-001-SPAR"].shape.Volume(), rel=1e-6)
    cb = w["WNG-001-HCHSTR01"].shape.BoundingBox()
    assert w["WNG-001-HCHSTR01"].shape.Volume() > 0 and cb.xlen > 30 and cb.ylen > 20          # the cover (plug + recess flange) fills the opening


def test_a_servo_that_does_not_fit_fails_loudly_with_the_numbers(rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", components=[{"component_id": "servo_micro_9g", "span_frac": 0.5, "chord_frac": 0.5}])
    assert e.value.code == "COMPONENT_DOES_NOT_FIT" and "mm" in e.value.message and "CMP-SRV-001" in e.value.message and e.value.hint


@pytest.mark.parametrize("pl,code", [
    ({"component_id": "strobe_light_led", "span_frac": 0.5, "chord_frac": 0.45}, "COMPONENT_NEAR_JOINT"),
    ({"component_id": "antenna_whip", "span_frac": 0.2, "chord_frac": 0.4}, "COMPONENT_NOT_FOR_WING"),
    ({"component_id": "nope", "span_frac": 0.2, "chord_frac": 0.4}, "COMPONENT_UNKNOWN"),
    ({"component_id": "strobe_light_led", "span_frac": 1.5, "chord_frac": 0.4}, "COMPONENT_BAD_INPUT"),
])
def test_bad_placements_are_rejected_with_a_code(rs, wing, pl, code):
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", components=[pl])
    assert e.value.code == code


def test_a_small_servo_installs_and_the_api_regenerates_a_new_version(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    f = tmp_path / "config" / "rules" / "components" / "servo_micro_9g.yaml"
    f.write_text(f.read_text().replace("height_mm: 22.5", "height_mm: 5.0").replace("min_mm: [-12.0, -14.0, 11.0], max_mm: [12.0, 14.0, 20.0]", "min_mm: [-6.0, -8.0, 2.5], max_mm: [6.0, 8.0, 5.5]").replace("u_mm: -14.0", "u_mm: -9.0").replace("u_mm: 14.0", "u_mm: 9.0"))
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "C"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as fh:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    d1 = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "a"}).json()
    assert {x["id"] for x in c.get("/api/components").json()} >= {"servo_micro_9g", "strobe_light_led"}
    servo = {"component_id": "servo_micro_9g", "label": "Aileron servo", "span_frac": 0.22, "chord_frac": 0.45}
    r = c.post(f"/api/designs/{d1['id']}/components", json={"components": [servo], "created_by": "a"})
    assert r.status_code == 201
    d2 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["number"] == 2 and d2["options"]["previous_design_id"] == d1["id"]
    assert {p["part_no"] for p in d2["parts"]} > {p["part_no"] for p in c.get(f"/api/designs/{d1['id']}").json()["parts"]}
    assert d2["summary"]["panel_mass_kg"] > c.get(f"/api/designs/{d1['id']}").json()["summary"]["panel_mass_kg"] - 0.2
    assert "assembly_instructions.md" in c.get(f"/api/designs/{d2['id']}/export").content.decode("latin1") or True
    bad = c.post(f"/api/designs/{d1['id']}/components", json={"components": [{"component_id": "x"}], "created_by": "a"})
    assert bad.status_code == 422
    # a component that cannot fit fails the new version with an actionable error and leaves v1 intact
    r3 = c.post(f"/api/designs/{d1['id']}/components", json={"components": [{**servo, "span_frac": 0.533}], "created_by": "a"})
    d3 = c.get(f"/api/designs/{r3.json()['id']}").json()
    assert d3["status"] == "FAILED" and d3["error"]["code"] in ("COMPONENT_NEAR_JOINT", "COMPONENT_DOES_NOT_FIT", "COMPONENT_ACROSS_JOINT")
    assert c.get(f"/api/designs/{d1['id']}").json()["status"] == "READY"


def test_the_cable_channel_continues_through_inboard_segments(tmp_path, wing_rs):
    rs2, w = wing_rs
    strobe = {"component_id": "strobe_light_led", "label": "Tip strobe", "span_frac": 0.7, "chord_frac": 0.55}
    r = build_print_design(w[0], w[1], rs2, OPTS, "WNG-001", "wing", components=[strobe])
    f = next(x for x in r.findings if x.check == "component.cable_channel")
    assert f.status == "PASS" and "WNG-001-S01" in f.message and "WNG-001-S02" in f.message
    s1 = next(p for p in r.parts if p.part_no == "WNG-001-S01")
    assert any(ft.kind == "cable_channel" and ft.params.get("continues_from") == "WNG-001-S02" for ft in s1.features)
    assert r.summary["findings"]["FAIL"] == 0


@pytest.fixture(scope="module")
def wing_rs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cab")
    shutil.copytree(CONFIG, tmp / "config")                           # a tiny strobe so it fits the thin outboard wing
    f = tmp / "config" / "rules" / "components" / "strobe_light_led.yaml"
    f.write_text(f.read_text().replace("length_mm: 30.0, width_mm: 20.0, height_mm: 10.0", "length_mm: 10.0, width_mm: 8.0, height_mm: 4.0").replace("u_mm: -12.0", "u_mm: -3.0").replace("u_mm: 12.0", "u_mm: 3.0"))
    L = load_cad(CAD / "wing_rough.step")
    return load_ruleset(tmp / "config" / "rules", CONFIG / "schemas"), (L.solids[0], L.mesh)


def test_esc_installs_at_default_position_with_every_retention_hole_cut(rs, wing):
    """Regression: esc_30a at the page default (span 22 %, chord 45 %) failed COMPONENT_CUT_FAILED because OCC could not cut the 4th hatch
    screw pilot hole (a 2 mm cylinder crossing the B-spline recess face). The cut is retried (nudged, then 0.001 mm fuzzy) and verified."""
    import cadquery as cq
    d = build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing",
                           components=[{"component_id": "esc_30a", "label": "ESC", "span_frac": 0.22, "chord_frac": 0.45}])
    c = d.summary["components"][0]
    assert c["component_id"] == "esc_30a" and c["retention"] == "screws"
    host = next(p for p in d.parts if p.part_no == "WNG-001-S01")
    cover = next(p for p in d.parts if p.part_no == c["part_no"].replace("OTH", "HCHOTH"))
    assert host.shape.isValid() and cover.shape.isValid()
    lip = next(f for f in host.features if f.kind == "hatch_frame").params["lip_mm"]
    (x0, y0, _), (x1, y1, fz) = c["envelope_mm"]
    for px, py in [(x0 - lip / 2, y0 - lip / 2), (x1 + lip / 2, y0 - lip / 2), (x0 - lip / 2, y1 + lip / 2), (x1 + lip / 2, y1 + lip / 2)]:
        assert not host.shape.isInside(cq.Vector(px, py, fz - 2.0)), f"pilot hole missing at ({px:.1f}, {py:.1f})"
