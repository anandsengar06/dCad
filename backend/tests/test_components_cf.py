"""Component installation in COMPOSITE and FOAM+PLASTIC wings: pockets cut through every host part, never the spar,
hatch cover from the lower-skin laminate, cable channel to the root, purchased parts with rule masses, same summary format.
Hatch retention (JNT-HCH-001): bonded laminate doubler ring inside the lower skin, flush cover with a flange in a skin-thick recess,
4 screws tapped into the doubler at the edge distance; WARN with the reason when it cannot be generated."""
import io
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.composite_design import build_composite_design
from dronecad.generate.foam_design import build_foam_design
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
# y = 160 mm: the pocket straddles composite rib 3 (fore piece) and sits inside foam piece 2 (150..300 mm); chord 0.45 is between the tube (25%) and the rear spar (65%)
STROBE = {"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.267, "chord_frac": 0.45}
NEW_PARTS = {"WNG-001-HCHSTR01", "WNG-001-STR01", "WNG-001-STR01-SCR", "WNG-001-HDBSTR01", "WNG-001-STR01-RSC", "WNG-001-STR01-RNT"}
SUMMARY_KEYS = {"component_id", "type", "arm_point_mm", "label", "part_no", "segment", "span_mm", "chord_x_mm", "mass_g", "rule_id", "envelope_mm", "channel_xy_mm",
                "span_frac", "chord_frac", "rotate_90"}


@pytest.fixture(scope="module")
def rs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cfc")
    shutil.copytree(CONFIG, tmp / "config")                           # a small strobe, as in test_components.py
    f = tmp / "config" / "rules" / "components" / "strobe_light_led.yaml"
    f.write_text(f.read_text().replace("length_mm: 30.0, width_mm: 20.0, height_mm: 10.0", "length_mm: 10.0, width_mm: 8.0, height_mm: 4.0")
                 .replace("u_mm: -12.0", "u_mm: -3.0").replace("u_mm: 12.0", "u_mm: 3.0"))
    return load_ruleset(tmp / "config" / "rules", CONFIG / "schemas")


def _small_strobe(cfg):
    f = cfg / "rules" / "components" / "strobe_light_led.yaml"
    f.write_text(f.read_text().replace("length_mm: 30.0, width_mm: 20.0, height_mm: 10.0", "length_mm: 10.0, width_mm: 8.0, height_mm: 4.0")
                 .replace("u_mm: -12.0", "u_mm: -3.0").replace("u_mm: 12.0", "u_mm: 3.0"))


@pytest.fixture(scope="module")
def rs_wide_doubler(tmp_path_factory):
    """Same rules, but a 30 mm doubler bond width: the doubler ring would reach the spar tube, so retention must fall back to a WARN."""
    tmp = tmp_path_factory.mktemp("cfw")
    shutil.copytree(CONFIG, tmp / "config")
    _small_strobe(tmp / "config")
    j = tmp / "config" / "rules" / "joints.yaml"
    assert "doubler_bond_width_mm: 6" in j.read_text()
    j.write_text(j.read_text().replace("doubler_bond_width_mm: 6", "doubler_bond_width_mm: 30"))
    return load_ruleset(tmp / "config" / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def comp_base(rs, wing):
    return build_composite_design(*wing, rs, "WNG-001")


@pytest.fixture(scope="module")
def comp_with(rs, wing):
    return build_composite_design(*wing, rs, "WNG-001", components=[STROBE])


@pytest.fixture(scope="module")
def foam_base(rs, wing):
    return build_foam_design(*wing, rs, "WNG-001")


@pytest.fixture(scope="module")
def foam_with(rs, wing):
    return build_foam_design(*wing, rs, "WNG-001", components=[STROBE])


def _vols(d):
    return {p.part_no: p.shape.Volume() for p in d.parts}


def _common(base, w, rs):
    b, a = _vols(base), _vols(w)
    new = set(a) - set(b)
    assert new == NEW_PARTS
    by = {p.part_no: p for p in w.parts}
    c = rs.component("strobe_light_led")
    assert by["WNG-001-STR01"].process == "purchased" and by["WNG-001-STR01"].mass_kg == pytest.approx(c.mass_g / 1000)
    scr = by["WNG-001-STR01-SCR"]
    assert scr.process == "purchased" and scr.qty == 2 and scr.mass_kg == pytest.approx(rs.fastener("m2_socket_8").mass_g / 1000)
    # spar parts are never cut
    for p in w.parts:
        if p.kind in ("spar_tube", "spar_web", "spar_cap"):
            assert a[p.part_no] == pytest.approx(b[p.part_no], rel=1e-9), p.part_no
    # the lower skin lost the opening; the hatch cover is that laminate (mass from the skin material) with the mounting holes
    lost = b["WNG-001-SKL"] - a["WNG-001-SKL"]
    cover = by["WNG-001-HCHSTR01"]
    assert lost > 0 and cover.shape.Volume() == pytest.approx(lost, rel=0.15) and cover.material_id == by["WNG-001-SKL"].material_id
    assert cover.shape.Volume() < lost                                                 # mounting holes drilled
    m = rs.material(cover.material_id)
    assert cover.mass_kg == pytest.approx(cover.shape.Volume() * 1e-9 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100))
    assert sum(f.kind == "mount_hole" for f in cover.features) == 2
    _retention(w, b, a, by, rs, cover, lost)
    assert a["WNG-001-SKU"] == pytest.approx(b["WNG-001-SKU"], rel=1e-9)               # the upper skin is untouched
    # every part valid, every changed part lost material (no OCC garbage that grows a part)
    for no, v in a.items():
        assert by[no].shape.isValid()
        if no in b:
            assert v <= b[no] + 1e-6, no
    # summary in the print format, mass, findings
    s = w.summary["components"][0]
    assert set(s) == SUMMARY_KEYS and s["component_id"] == "strobe_light_led" and s["rule_id"] == c.rule_id
    assert w.summary["panel_mass_kg"] == pytest.approx(sum(p.mass_kg * p.qty for p in w.parts))
    assert w.summary["purchased_mass_kg"] > base.summary["purchased_mass_kg"]
    assert w.summary["findings"]["FAIL"] == 0, [f.message for f in w.findings if f.status == "FAIL"]
    checks = {f.check: f for f in w.findings}
    hr = checks["component.hatch_retention"]
    assert hr.status == "PASS" and hr.rule_id == "JNT-HCH-001" and hr.part_no == "WNG-001-HCHSTR01", hr.message
    for txt in ("4 x m2_socket_8", "JNT-ED-002", "JNT-HCH-001", "6.0 mm from the opening", "WNG-001-HDBSTR01"):
        assert txt in hr.message, (txt, hr.message)
    assert {"component.pocket", "component.cable_channel", "component.hatch_retention", "component.access"} <= set(checks)
    assert checks["geometry.interference"].status == "PASS", checks["geometry.interference"].message
    for p in w.parts:
        for f in p.features:
            assert rs.trace(f.rule_id).version == f.rule_version
    assert any("installed" in n for n in w.notes)
    return a, b, by, checks


def _retention(w, b, a, by, rs, cover, lost):
    """Doubler ring, recess + flange, 4 retention screws: sizes from the rules (fastener library, edge distance, JNT-HCH-001)."""
    jp = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-HCH-001").typed_parameters()
    rf = rs.fastener(jp.fastener)
    ed = next(e for e in rs.joints.edge_distance_rules if e.material == jp.doubler_material)
    lip = 2 * ed.min_edge_distance_diameters * rf.thread_diameter_mm                       # 12 mm: screw centres one edge distance from both edges
    env = w.summary["components"][0]["envelope_mm"]
    ox, oy = env[1][0] - env[0][0], env[1][1] - env[0][1]
    # doubler ring: own laminate part, footprint = opening + lip + bond width, thickness from the rule, tapped holes for 4 screws
    dbl = by["WNG-001-HDBSTR01"]
    assert dbl.kind == "hatch_doubler" and dbl.process == "composite" and dbl.material_id == jp.doubler_material and dbl.shape.isValid() and len(dbl.shape.Solids()) == 1
    ring_area = (ox + 2 * lip + 2 * jp.doubler_bond_width_mm) * (oy + 2 * lip + 2 * jp.doubler_bond_width_mm) - ox * oy
    assert dbl.shape.Volume() == pytest.approx(ring_area * jp.doubler_thickness_mm, rel=0.05)
    m = rs.material(dbl.material_id)
    assert dbl.mass_kg == pytest.approx(dbl.shape.Volume() * 1e-9 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100))
    fd = next(f for f in dbl.features if f.kind == "hatch_doubler")
    assert fd.rule_id == "JNT-HCH-001" and fd.params["screws"] == 4 and fd.params["lip_mm"] == pytest.approx(lip)
    # captive nuts (generic ISO 4032 M2 size from JNT-HCH-001): 4 bonded flat nuts on the doubler's inner face, mass from volume x density
    assert jp.nut_across_flats_mm == 4.0 and jp.nut_thickness_mm == 1.6
    nuts = by["WNG-001-STR01-RNT"]
    assert nuts.qty == 4 and nuts.process == "purchased" and len(nuts.shape.Solids()) == 4 and nuts.mass_kg > 0
    assert nuts.shape.BoundingBox().zlen > 0 and any(f.kind == "captive_nut" for f in nuts.features)
    assert fd.params["captive_nut"] == "ISO 4032" and fd.params["tapped"] is None
    lay = {e["part_no"]: e for e in w.summary["layup"]}
    assert lay["WNG-001-HDBSTR01"]["laminate_thickness_mm"] == pytest.approx(jp.doubler_thickness_mm) and lay["WNG-001-HDBSTR01"]["area_mm2_per_ply"] == pytest.approx(dbl.shape.Volume() / jp.doubler_thickness_mm, rel=1e-3)
    assert lay["WNG-001-HCHSTR01"]["area_mm2_per_ply"] < lay["WNG-001-HDBSTR01"]["area_mm2_per_ply"]
    # recess + flange: the skin opening (and so the cover) is the opening grown by the lip on every side
    skin_t = next(f for f in by["WNG-001-SKL"].features if f.kind == "skin").params["thickness_mm"]
    assert lost == pytest.approx((ox + 2 * lip) * (oy + 2 * lip) * skin_t, rel=0.1)
    assert any(f.kind == "hatch_recess" and f.rule_id == "JNT-HCH-001" for f in by["WNG-001-SKL"].features)
    hf = next(f for f in cover.features if f.kind == "hatch_retention")
    assert hf.params["screws"] == 4 and hf.params["fastener"] == rf.id and hf.params["edge_distance_mm"] == pytest.approx(lip / 2) and hf.params["edge_distance_rule"] == ed.rule_id
    shs = [f for f in cover.features if f.kind == "screw_hole"]
    assert len(shs) == 4
    # screws respect the edge distance to the opening and to the cover edge, and the minimum spacing
    for f in shs:
        x, y = f.location_mm[0], f.location_mm[1]
        dx = max(env[0][0] - x, x - env[1][0])                         # distance outside the opening in x
        assert dx == pytest.approx(lip / 2, abs=0.01)                  # every screw sits in a side lip, one edge distance from opening and cover edge
        assert env[0][1] - lip + lip / 2 - 0.01 <= y <= env[1][1] + lip - lip / 2 + 0.01
    pts = [f.location_mm[:2] for f in shs]
    assert min(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5 for i, p in enumerate(pts) for q in pts[i + 1:]) >= ed.min_spacing_diameters * rf.thread_diameter_mm
    rsc = by["WNG-001-STR01-RSC"]
    assert rsc.process == "purchased" and rsc.qty == 4 and len(rsc.shape.Solids()) == 4 and rsc.mass_kg == pytest.approx(rf.mass_g / 1000)
    # parts relieved over the doubler lost material and say so
    for p in w.parts:
        if any(f.kind == "hatch_doubler_relief" for f in p.features):
            assert a[p.part_no] < b[p.part_no] and p.kind in ("rib", "foam_core"), p.part_no


def test_composite_pocket_cuts_every_host_part_not_the_spar(comp_base, comp_with, rs):
    a, b, by, checks = _common(comp_base, comp_with, rs)
    # the pocket column crosses rib 3 (fore piece, y=160) and the cable runs to the root through the fore ribs 1..3
    assert b["WNG-001-R03F"] - a["WNG-001-R03F"] > 10
    assert any(f.kind == "component_pocket" for f in by["WNG-001-R03F"].features)
    # cable channel: the root closeout is always crossed; every part it cut lost material and is named in the finding
    assert "WNG-001-R01F" in checks["component.cable_channel"].message
    cut = [no for no, p in by.items() if any(f.kind == "cable_channel" for f in p.features)]
    assert "WNG-001-R01F" in cut
    for no in cut:
        assert a[no] < b[no] and no in checks["component.cable_channel"].message, no
    for no in ("WNG-001-R04F", "WNG-001-R01A", "WNG-001-R03A"):
        assert a[no] == pytest.approx(b[no], rel=1e-9), no
    # the hatch cover is in the ply schedule like the skin it came from
    lay = {e["part_no"]: e for e in comp_with.summary["layup"]}
    assert lay["WNG-001-HCHSTR01"]["angles_deg"] == lay["WNG-001-SKL"]["angles_deg"]
    assert lay["WNG-001-SKL"]["area_mm2_per_ply"] < {e["part_no"]: e for e in comp_base.summary["layup"]}["WNG-001-SKL"]["area_mm2_per_ply"]
    assert comp_with.summary["total_plies"] == comp_base.summary["total_plies"] + lay["WNG-001-HCHSTR01"]["plies"] + lay["WNG-001-HDBSTR01"]["plies"]
    assert any(f.kind == "hatch_doubler_relief" for f in by["WNG-001-R03F"].features)    # the rib under the hatch is notched over the doubler


def test_foam_pocket_cuts_the_foam_and_updates_the_laser_patterns(foam_base, foam_with, rs):
    a, b, by, checks = _common(foam_base, foam_with, rs)
    assert b["WNG-001-F02"] - a["WNG-001-F02"] > 100                                  # pocket in foam piece 2
    pk = next(f for f in by["WNG-001-F02"].features if f.kind == "component_pocket")
    assert "hot-wire" in pk.params["secondary_operation"]
    assert foam_with.summary["components"][0]["segment"] == 2
    cut = [no for no, p in by.items() if any(f.kind == "cable_channel" for f in p.features)]
    assert {"WNG-001-F01", "WNG-001-F02"} <= set(cut)                                  # cable channel through the foam to the root
    for no in cut:
        assert a[no] < b[no] and no in checks["component.cable_channel"].message, no
    assert a["WNG-001-F03"] == pytest.approx(b["WNG-001-F03"], rel=1e-9)
    assert any(f.kind == "hatch_doubler_relief" for f in by["WNG-001-F02"].features)     # foam relieved over the doubler (secondary operation)
    fp = {f["part_no"]: f for f in foam_with.extra["flat_patterns"]}
    fb = {f["part_no"]: f for f in foam_base.extra["flat_patterns"]}
    for no in fp:                                                                      # laser DXFs follow the CAD: one extra hole per rib the cable crosses
        assert len(fp[no]["holes"]) == len(fb[no]["holes"]) + (1 if no in cut else 0), no
        assert min(2 * h[2] for h in fp[no]["holes"]) >= rs.process("sheet").min_feature_size_mm


def test_retention_that_would_reach_the_spar_falls_back_to_a_warn_with_the_reason(rs_wide_doubler, wing, comp_base):
    w = build_composite_design(*wing, rs_wide_doubler, "WNG-001", components=[STROBE])
    by, b = {p.part_no: p for p in w.parts}, _vols(comp_base)
    assert set(by) - set(b) == {"WNG-001-HCHSTR01", "WNG-001-STR01", "WNG-001-STR01-SCR"}          # no doubler, no retention screws
    for p in w.parts:
        if p.kind in ("spar_tube", "spar_web", "spar_cap"):
            assert p.shape.Volume() == pytest.approx(b[p.part_no], rel=1e-9), p.part_no
    checks = {f.check: f for f in w.findings}
    hr = checks["component.hatch_retention"]
    assert hr.status == "WARN" and hr.rule_id == "JNT-HCH-001" and "spar tube" in hr.message and "could not be generated" in hr.message and hr.suggested_fix
    lost = b["WNG-001-SKL"] - by["WNG-001-SKL"].shape.Volume()
    assert by["WNG-001-HCHSTR01"].shape.Volume() == pytest.approx(lost, rel=0.15)                    # flush plug of the opening only
    assert not any(f.kind == "hatch_retention" for f in by["WNG-001-HCHSTR01"].features)
    assert checks["geometry.interference"].status == "PASS" and w.summary["findings"]["FAIL"] == 0


@pytest.mark.parametrize("builder", [build_composite_design, build_foam_design])
def test_a_component_that_does_not_fit_fails_with_numbers_and_a_hint(rs, wing, builder):
    with pytest.raises(GenerationError) as e:
        builder(*wing, rs, "WNG-001", components=[{"component_id": "servo_micro_9g", "span_frac": 0.5, "chord_frac": 0.45}])
    assert e.value.code == "COMPONENT_DOES_NOT_FIT" and "CMP-SRV-001" in e.value.message and " mm" in e.value.message and e.value.hint


@pytest.mark.parametrize("builder,chord,code", [
    (build_composite_design, 0.25, "COMPONENT_HITS_SPAR"),          # on the spar tube
    (build_composite_design, 0.65, "COMPONENT_HITS_SPAR"),          # on the rear spar web/caps
    (build_foam_design, 0.25, "COMPONENT_HITS_SPAR"),
])
def test_the_spar_is_never_cut(rs, wing, builder, chord, code):
    with pytest.raises(GenerationError) as e:
        builder(*wing, rs, "WNG-001", components=[{"component_id": "strobe_light_led", "span_frac": 0.3, "chord_frac": chord}])
    assert e.value.code == code and "spar" in e.value.message and e.value.hint


def test_bad_inputs_are_rejected(rs, wing):
    for pl, code in (({"component_id": "nope"}, "COMPONENT_UNKNOWN"), ({"component_id": "antenna_whip"}, "COMPONENT_NOT_FOR_WING"),
                     ({"component_id": "strobe_light_led", "span_frac": 2}, "COMPONENT_BAD_INPUT")):
        with pytest.raises(GenerationError) as e:
            build_composite_design(*wing, rs, "WNG-001", components=[pl])
        assert e.value.code == code


def test_api_foam_design_with_a_component_and_a_new_version(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    f = tmp_path / "config" / "rules" / "components" / "strobe_light_led.yaml"
    f.write_text(f.read_text().replace("length_mm: 30.0, width_mm: 20.0, height_mm: 10.0", "length_mm: 10.0, width_mm: 8.0, height_mm: 4.0")
                 .replace("u_mm: -12.0", "u_mm: -3.0").replace("u_mm: 12.0", "u_mm: 3.0"))
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "F"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as fh:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    assert c.post(f"/api/uploads/{u['id']}/designs", json={"method": "foam_plastic", "components": [{"component_id": "x"}], "created_by": "a"}).status_code == 422
    d1 = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "foam_plastic", "components": [STROBE], "created_by": "a"}).json()
    g1 = c.get(f"/api/designs/{d1['id']}").json()
    assert g1["status"] == "READY", g1.get("error")
    assert [{k: v for k, v in o.items() if k in STROBE} for o in g1["options"]["components"]] == [STROBE]           # the API may add option defaults
    assert g1["summary"]["components"][0]["part_no"] == "WNG-001-STR01"
    assert NEW_PARTS <= {p["part_no"] for p in g1["parts"]}
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d1['id']}/export").content))
    names = set(z.namelist())
    assert {"parts/WNG-001-HCHSTR01.step", "parts/WNG-001-STR01.step", "laser/WNG-001-R01.dxf", "hotwire/WNG-001-F02.csv"} <= names
    assert "WNG-001-STR01" in z.read("bom.csv").decode() and "WNG-001-HCHSTR01" in z.read("ply_schedule.csv").decode()
    assert "WNG-001-STR01-RSC" in z.read("bom.csv").decode() and "WNG-001-HDBSTR01" in z.read("ply_schedule.csv").decode()
    assert "WNG-001-HCHSTR01" in z.read("nomenclature.csv").decode()
    # removing the component through the versioning endpoint gives a new READY version without it
    r = c.post(f"/api/designs/{d1['id']}/components", json={"components": [], "created_by": "a"})
    assert r.status_code == 201
    g2 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert g2["status"] == "READY", g2.get("error")
    assert "WNG-001-STR01" not in {p["part_no"] for p in g2["parts"]} and g2["options"]["previous_design_id"] == d1["id"]


def test_api_foam_full_size_strobe_has_no_interference_fail_and_says_why_retention_is_missing(tmp_path):
    """Regression: full-size strobe (30x20x10 mm) at span 0.22 / chord 0.45, generated through the API (the B-rep comes from normalized.step,
    the mesh from tessellate). Identical pocket cuts in the lower skin and the foam left coincident faces, and the interference check then
    reported SKL/F01 at 0.065 mm (FAIL). The pocket in parts behind the skin is now POCKET_OFFSET_MM larger. Retention is not possible
    there: the corner and chordwise layouts reach the spar tube and the spanwise-lip screws land on plywood rib R02 (y=150), so a WARN says why."""
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "F"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as fh:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "foam_plastic", "components": [{"component_id": "strobe_light_led", "span_frac": 0.22, "chord_frac": 0.45}],
                                                         "created_by": "a"}).json()
    g = c.get(f"/api/designs/{d['id']}").json()
    assert g["status"] == "READY", g.get("error")
    fs = g.get("findings") or c.get(f"/api/designs/{d['id']}/findings").json()
    fs = fs if isinstance(fs, list) else fs.get("findings", [])
    assert g["summary"]["findings"]["FAIL"] == 0, [f["message"] for f in fs if f["status"] == "FAIL"]
    by = {f["check"]: f for f in fs}
    assert by["geometry.interference"]["status"] == "PASS"
    hr = by["component.hatch_retention"]
    assert hr["status"] == "WARN" and "spar tube" in hr["message"] and "rib WNG-001-R02" in hr["message"], hr["message"]
    assert not {"WNG-001-HDBSTR01", "WNG-001-STR01-RSC"} & {p["part_no"] for p in g["parts"]}
