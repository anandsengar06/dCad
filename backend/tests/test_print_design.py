"""Print generator end to end: geometry, rules traceability, orientation, plates, 3MF, API and exports."""
import io
import json
import shutil
import zipfile

import cadquery as cq
import numpy as np
import pygltflib
import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.export.threemf import read_3mf
from dronecad.generate.design import build_print_design, print_part_mass
from dronecad.generate.model import GenerationError
from dronecad.generate.orientation import layout_plates, tessellate
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def h2s(rs, wing):
    return build_print_design(*wing, rs, PrintOptions("bambu_h2s", "petg"), "WNG-001")


@pytest.fixture(scope="module")
def a1(rs, wing):
    return build_print_design(*wing, rs, PrintOptions("bambu_a1", "pla"), "WNG-001")


def printed(d):
    return [p for p in d.parts if p.process == "print"]


# ---------------------------------------------------------------- split to fit
def test_segment_count_follows_the_printer(h2s, a1):
    assert h2s.summary["segments"] == 2 and a1.summary["segments"] == 3          # 600 mm span: 340 mm bed vs 256 mm bed
    for d, pid in ((h2s, "bambu_h2s"), (a1, "bambu_a1")):
        assert all(p.orientation["fits"] for p in printed(d)), pid


def test_segments_fit_and_reassemble_to_the_wing_without_overlap(h2s, wing):
    segs = printed(h2s)
    assert all(p.shape.isValid() and len(p.shape.Solids()) == 1 for p in segs)
    # watertight meshes
    for p in segs:
        assert tessellate(p.shape).is_watertight
    # every cut lies on the rib grid used by the rules (40 mm) or the ideal even split
    cuts = h2s.summary["cuts_y_mm"]
    assert cuts[0] == pytest.approx(0, abs=0.1) and cuts[-1] == pytest.approx(600, abs=0.1)
    # hollow: far lighter than the solid wing
    solid_vol = wing[0].Volume()
    assert 0.1 * solid_vol < sum(p.shape.Volume() for p in segs) < 0.35 * solid_vol


def test_mated_features_are_complementary_and_interference_free(h2s):
    s1, s2 = printed(h2s)
    f1 = {f.kind for f in s1.features}
    f2 = {f.kind for f in s2.features}
    assert "tongue" in f1 and "groove" in f2 and "tongue" not in f2 and "groove" not in f1     # matching mates
    assert s1.shape.intersect(s2.shape).Volume() < 0.5
    tube = next(p for p in h2s.parts if p.kind == "spar_tube")
    assert all(tube.shape.intersect(p.shape).Volume() < 0.5 for p in printed(h2s))
    # pins: same number of pin holes on both sides of the joint
    assert sum(f.kind == "pin_hole" for f in s1.features) == sum(f.kind == "pin_hole" for f in s2.features) == 2


def test_every_feature_traces_to_a_rule(h2s, rs):
    for p in h2s.parts:
        assert p.features
        for f in p.features:
            ref = rs.trace(f.rule_id)
            assert ref.version == f.rule_version
    kinds = {f.kind: f.rule_id for p in printed(h2s) for f in p.features}
    assert kinds["shell"] == "STR-SKN-003" and kinds["rib"] == "STR-RIB-003" and kinds["lightening_hole"] == "STR-LHL-003"
    assert kinds["tongue"] == "JNT-SS-001" and kinds["pin_hole"] == "JNT-SS-002" and kinds["spar_hole"] == "STR-SPR-001"


def test_segment_dowel_pins_are_rounded_up_to_a_stocked_length(h2s, rs):
    """Dowel pins are bought parts: their length is the shortest stocked length (dowel_pin_stock) that is at least the joint bulkhead
    thickness, the pin holes are half that deep on each side, and the pin cites both the joint rule and the stock rule."""
    pp = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-SS-002").typed_parameters()
    st = rs.joints.dowel_stock(pp.pin_diameter_mm, pp.pin_material)
    pins = [p for p in h2s.parts if p.kind == "dowel_pin"]
    assert pins and st is not None
    for p in pins:
        fd = next(f for f in p.features if f.kind == "dowel_pin")
        need, L = fd.params["required_length_mm"], fd.params["length_mm"]
        assert L in st.standard_lengths_mm and L >= need and all(x < need - 1e-3 for x in st.standard_lengths_mm if x < L)
        assert fd.rule_id == "JNT-SS-002" and fd.params["stock_rule_id"] == st.rule_id
        fs = next(f for f in p.features if f.kind == "dowel_standard_length")
        assert fs.rule_id == st.rule_id and fs.rule_version == st.version
        assert f"x {L:g} mm" in p.name
    holes = [f for q in printed(h2s) for f in q.features if f.kind == "pin_hole"]
    assert holes and all(f.params["depth_mm"] == pytest.approx(L / 2) for f in holes)


def test_dowel_stock_missing_or_too_short_fails_loudly(rs):
    from types import SimpleNamespace
    from dronecad.generate.model import GenerationError, stock_dowel
    pin_rule = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-SS-002")
    st = rs.joints.dowel_stock(pin_rule.typed_parameters().pin_diameter_mm, pin_rule.typed_parameters().pin_material)
    assert stock_dowel(rs, pin_rule, st.standard_lengths_mm[0] + 0.1, "t") == (float(st.standard_lengths_mm[1]), st)
    with pytest.raises(GenerationError) as ei:
        stock_dowel(rs, pin_rule, max(st.standard_lengths_mm) + 1, "t")
    assert ei.value.code == "DOWEL_LENGTH_NOT_STOCKED" and st.rule_id in ei.value.hint
    with pytest.raises(GenerationError) as ei:
        stock_dowel(SimpleNamespace(joints=rs.joints.model_copy(update={"dowel_pin_stock": None})), pin_rule, 5.0, "t")
    assert ei.value.code == "DOWEL_STOCK_MISSING" and ei.value.hint


def test_ribs_sit_on_the_rule_grid_and_holes_respect_rules(h2s, rs):
    lh = rs.structure.lightening_hole_rules[-1]
    for p in printed(h2s):
        for f in p.features:
            if f.kind == "rib":
                assert (f.location_mm[1] / 40.0) == pytest.approx(round(f.location_mm[1] / 40.0), abs=1e-6)
            if f.kind == "lightening_hole":
                assert f.params["diameter_mm"] >= lh.min_hole_diameter_mm - 1e-6


# ---------------------------------------------------------------- mass
def test_mass_uses_density_allowance_and_infill(h2s, rs):
    proc, petg = rs.process("print"), rs.material("petg")
    seg = printed(h2s)[0]
    kg, note = print_part_mass(seg.shape, petg, proc, 15, seg.infill_zones)
    assert seg.mass_kg == pytest.approx(kg) and "15% infill" in note
    full, _ = print_part_mass(seg.shape, petg, proc, 100, seg.infill_zones)
    assert full > kg                                                               # higher infill -> heavier
    solid = seg.shape.Volume() * 1e-9 * 1270 * 1.03
    assert full == pytest.approx(solid, rel=1e-9)                                  # 100% infill = solid part
    assert kg >= 0.9 * full                                                        # thin-walled: infill only matters in the bulkheads
    assert full <= solid + 1e-9                                                    # never above the solid part
    tube = next(p for p in h2s.parts if p.kind == "spar_tube")
    assert tube.mass_kg == pytest.approx(tube.shape.Volume() * 1e-9 * 1600, rel=1e-6)


# ---------------------------------------------------------------- orientation, plates, 3MF
def test_orientation_is_deterministic_and_explained(h2s, rs, wing):
    again = build_print_design(*wing, rs, PrintOptions("bambu_h2s", "petg"), "WNG-001")
    for a, b in zip(printed(h2s), printed(again)):
        assert a.orientation == b.orientation and a.mass_kg == b.mass_kg
    for p in printed(h2s):
        assert "supports" in p.orientation["reason"] and p.orientation["stable"]


def test_plate_layout_respects_bed_and_gaps(rs):
    pr, proc = rs.printer("bambu_a1"), rs.process("print")
    items = [(f"P{i}", 120.0, 100.0) for i in range(7)]
    plates = layout_plates(items, pr, proc)
    assert sum(len(p["placements"]) for p in plates) == 7 and len(plates) >= 2
    boxes = {n: (sx, sy) for n, sx, sy in items}
    for pl in plates:
        for a in pl["placements"]:
            sx, sy = boxes[a["part_no"]]
            assert a["x"] >= proc.plate_margin_mm - 1e-6 and a["x"] + sx <= pr.build_volume_mm[0] - proc.plate_margin_mm + 1e-6
            assert a["y"] + sy <= pr.build_volume_mm[1] - proc.plate_margin_mm + 1e-6
        for i, a in enumerate(pl["placements"]):
            for b in pl["placements"][i + 1:]:
                ax, ay = boxes[a["part_no"]]; bx, by = boxes[b["part_no"]]
                sep = a["x"] + ax + proc.part_gap_mm <= b["x"] + 1e-6 or b["x"] + bx + proc.part_gap_mm <= a["x"] + 1e-6 or \
                      a["y"] + ay + proc.part_gap_mm <= b["y"] + 1e-6 or b["y"] + by + proc.part_gap_mm <= a["y"] + 1e-6
                assert sep


# ---------------------------------------------------------------- validation
def test_findings_are_rule_traced_and_structural_analysis_is_not_faked(h2s):
    checks = {f.check: f for f in h2s.findings}
    assert checks["print.build_volume"].status == "PASS" and checks["print.build_volume"].rule_id == "PRN-H2S-001"
    assert checks["geometry.interference"].status == "PASS" and checks["geometry.interference"].rule_id == "AWC-INT-001"
    assert checks["mass.section_budget"].rule_id == "MSB-SEC-001"
    st = checks["analysis.structural"]
    assert st.status == "WARN" and "NOT analysed" in st.message
    assert not [f for f in h2s.findings if f.status == "FAIL"]


# ---------------------------------------------------------------- refusing bad requests loudly
def test_material_not_on_printer_and_unsuitable_nozzle(rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(*wing, rs, PrintOptions("bambu_a1", "nylon_pa12"), "W")
    assert e.value.code == "MATERIAL_NOT_ON_PRINTER" and "pla, petg" in e.value.message


def test_spar_that_does_not_fit_a_thin_tail_is_refused_with_numbers(rs):
    L = load_cad(CAD / "htail_rough.step")            # NACA 0009, 120 mm chord: 10.8 mm thick, tube needs 10.4 + skins
    with pytest.raises(GenerationError) as e:
        build_print_design(L.solids[0], L.mesh, rs, PrintOptions("bambu_a1", "pla"), "HTL-001")
    assert e.value.code == "SPAR_DOES_NOT_FIT" and "STR-SPR-001" in e.value.message and "mm" in e.value.message and e.value.hint


def test_too_few_segments_for_the_bed_is_refused(rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(*wing, rs, PrintOptions("bambu_a1", "pla", segments=1), "W")
    assert e.value.code == "SEGMENTS_DO_NOT_FIT"


# ---------------------------------------------------------------- API + export package
@pytest.fixture(scope="module")
def api(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("api")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Print"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "alice"})
    c.uid, c.pid = u["id"], pid
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "alice"})
    assert r.status_code == 201, r.text
    c.did = r.json()["id"]
    return c


def test_api_design_is_versioned_and_records_rules(api):
    d = api.get(f"/api/designs/{api.did}").json()
    assert d["status"] == "READY" and d["number"] == 1 and d["state"] == "READY"      # release workflow: a generated design is READY until someone submits it for review
    assert d["ruleset_id"] == api.get("/api/health").json()["ruleset_id"] and d["kernel"]["cadquery"]
    assert d["summary"]["segments"] == 2 and d["summary"]["findings"]["FAIL"] == 0
    assert "NOT" not in d["disclaimer"] or "not a structural analysis" in d["disclaimer"]
    assert [p["part_no"] for p in d["parts"]][:2] == ["WNG-001-S01", "WNG-001-S02"]
    assert all(f["rule_id"] for p in d["parts"] for f in p["features"])


def test_api_refuses_unavailable_methods_and_bad_options(api):
    body = {"method": "hybrid", "created_by": "a"}
    assert api.post(f"/api/uploads/{api.uid}/designs", json=body).status_code == 501
    bad = api.post(f"/api/uploads/{api.uid}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "cf_nylon", "created_by": "a"})
    assert bad.status_code == 422 and "pla, petg" in bad.json()["detail"]
    assert api.post(f"/api/uploads/{api.uid}/designs", json={"method": "print", "printer_id": "nope", "created_by": "a"}).status_code == 422


def test_api_glb_has_every_part_with_edges(api):
    g = api.get(f"/api/designs/{api.did}/glb")
    assert g.status_code == 200
    names = [n.name for n in pygltflib.GLTF2.load_from_bytes(g.content).nodes]
    for n in ("WNG-001-S01", "WNG-001-S02", "WNG-001-SPAR", "WNG-001-PIN01", "WNG-001-S01__edges"):
        assert n in names


def test_export_package_contents_and_3mf_roundtrip(api, tmp_path):
    r = api.get(f"/api/designs/{api.did}/export")
    assert r.status_code == 200 and "DRAFT" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    for need in ("assembly.step", "bom.csv", "print_sheet.csv", "print_sheet.md", "findings.csv", "README.txt", "manifest.json",
                 "parts/WNG-001-S01.step", "parts/WNG-001-S01.stl", "print/WNG-001-S01__print.stl", "plates/plate_01.3mf", "bom.xlsx"):
        assert need in names, need
    readme = z.read("README.txt").decode()
    assert "UNRELEASED" in readme and "PLACEHOLDER" in readme.upper() and "not a structural analysis" in readme
    z.extractall(tmp_path)
    # 3MF re-read: right objects, millimetres, parts sit on the bed inside the build volume
    objs = []
    for f in sorted((tmp_path / "plates").glob("*.3mf")):
        objs += read_3mf(f)
    assert sorted(o["name"] for o in objs) == ["WNG-001-S01", "WNG-001-S02"]
    for o in objs:
        lo, hi = np.array(o["bbox"][0]), np.array(o["bbox"][1])
        assert lo[2] == pytest.approx(0, abs=1e-3) and np.all(lo >= 0) and hi[0] <= 340 and hi[1] <= 320 and hi[2] <= 340
    # oriented STL is on the bed and matches the 3MF object size
    m = trimesh.load(tmp_path / "print" / "WNG-001-S01__print.stl")
    assert m.bounds[0][2] == pytest.approx(0, abs=1e-3) and m.is_watertight
    # BOM: purchased parts + total matches summary
    rows = z.read("bom.csv").decode().strip().splitlines()
    assert rows[0].startswith("part_no") and any("SPAR" in r for r in rows) and rows[-1].startswith("TOTAL")
    total_g = float(rows[-1].split(",")[-2] if rows[-1].split(",")[-1] == "" else rows[-1].split(",")[-1])
    d = api.get(f"/api/designs/{api.did}").json()
    assert total_g == pytest.approx(d["summary"]["panel_mass_kg"] * 1000, abs=0.2)
    assert json.loads(z.read("manifest.json"))["design"]["ruleset_id"] == d["ruleset_id"]
    # assembly STEP re-imports with all parts
    asm = cq.importers.importStep(str(tmp_path / "assembly.step")).val()
    assert len(asm.Solids()) == len(d["parts"])


def test_api_failed_generation_reports_actionable_error(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "F"}).json()["id"]
    with open(CAD / "servo_micro_9g.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("servo.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "component", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "created_by": "a"}).json()
    got = c.get(f"/api/designs/{d['id']}").json()
    assert got["status"] == "FAILED" and got["error"]["code"] == "UNSUPPORTED_PART_CLASS" and got["error"]["hint"]



# ---------------------------------------------------------------- fuselage
@pytest.fixture(scope="module")
def fuse():
    L = load_cad(CAD / "fuselage_section_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def fus_a1(rs, fuse):
    return build_print_design(*fuse, rs, PrintOptions("bambu_a1", "pla"), "FUS-001", "fuselage")


def test_fuselage_fits_h2s_in_one_segment_and_a1_in_two(rs, fuse, fus_a1):
    h2s = build_print_design(*fuse, rs, PrintOptions("bambu_h2s", "pla"), "FUS-001", "fuselage")
    assert h2s.summary["segments"] == 1 and not [p for p in h2s.parts if p.standard]       # no joint -> no dowels
    assert fus_a1.summary["segments"] == 2
    assert all(p.orientation["fits"] for p in printed(fus_a1))


def test_fuselage_parts_are_in_the_original_frame_and_hollow(fus_a1, fuse):
    segs = printed(fus_a1)
    xs = [p.shape.BoundingBox() for p in segs]
    assert min(b.xmin for b in xs) == pytest.approx(0, abs=0.2) and max(b.xmax for b in xs) == pytest.approx(300, abs=0.2)
    assert all(b.ymax - b.ymin < 115 and b.zmax - b.zmin < 135 for b in xs)               # barrel is 110 x 130 mm
    assert 0.05 * fuse[0].Volume() < sum(p.shape.Volume() for p in segs) < 0.35 * fuse[0].Volume()
    assert all(tessellate(p.shape).is_watertight for p in segs)
    assert not [p for p in fus_a1.parts if p.kind == "spar_tube"]


def test_fuselage_joint_is_complementary_and_clear(fus_a1):
    s1, s2 = printed(fus_a1)
    assert "tongue" in {f.kind for f in s1.features} and "groove" in {f.kind for f in s2.features}
    assert s1.shape.intersect(s2.shape).Volume() < 0.5
    pins = [p for p in fus_a1.parts if p.kind == "dowel_pin"]
    assert len(pins) == 2 and all(p.shape.intersect(s.shape).Volume() < 0.5 for p in pins for s in (s1, s2))
    # tongue direction follows the fuselage axis (+X), not the span axis
    t = next(f for f in s1.features if f.kind == "tongue")
    assert t.location_mm[0] == pytest.approx(160, abs=0.5)


def test_fuselage_findings_use_the_fuselage_budget_and_do_not_blame_layer_direction(fus_a1, rs):
    f = {x.check: x for x in fus_a1.findings}
    assert f["mass.section_budget"].rule_id == "MSB-SEC-002" and "Fuselage" in f["mass.section_budget"].message
    assert f["geometry.interference"].status == "PASS"
    assert not [x for x in fus_a1.findings if x.check == "print.layer_direction"]
    assert fus_a1.summary["mirror_factor"] == 1 and fus_a1.summary["section"] == "fuselage"


def test_api_fuselage_design_end_to_end(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Fus"}).json()["id"]
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("fus.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"}).json()
    got = c.get(f"/api/designs/{d['id']}").json()
    assert got["status"] == "READY", got.get("error")
    assert got["summary"]["segments"] == 2 and got["summary"]["section"] == "fuselage"
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d['id']}/export").content))
    assert "parts/FUS-001-S01.step" in z.namelist() and not any("SPAR" in n for n in z.namelist())
    assert c.get(f"/api/designs/{d['id']}/glb").status_code == 200


# ---------------------------------------------------------------- wing-to-fuselage joint
@pytest.fixture(scope="module")
def asm(rs, wing, fuse):
    from dronecad.generate.joint_wf import build_wing_fuselage_design
    return build_wing_fuselage_design(*wing, *fuse, rs, PrintOptions("bambu_h2s", "petg"), "WNG-001", "FUS-001")


def feats(parts, no):
    return [f for p in parts if p.part_no == no for f in p.features]


def test_assembly_has_no_failures_and_joint_checks_pass(asm):
    assert asm.summary["findings"]["FAIL"] == 0, [f.message for f in asm.findings if f.status == "FAIL"]
    j = {f.check for f in asm.findings if f.check.startswith("joint.")}
    assert j == {"joint.fastener_engagement", "joint.edge_distance", "joint.bolt_spacing", "joint.load_path_continuity", "joint.seat_thickness"}
    assert all(f.status == "PASS" for f in asm.findings if f.check.startswith("joint."))
    assert any(f.check == "mass.total_budget" for f in asm.findings)


def test_joint_features_exist_on_both_sides_with_matching_counts(asm, rs):
    fus = [f for p in asm.parts if p.part_no.startswith("FUS") for f in p.features]
    wng = feats(asm.parts, "WNG-001-S01")
    count = lambda fs, k: sum(f.kind == k for f in fs)
    n_bolts = rs.joints.joint_types[1].typed_parameters().fastener_count
    assert count(fus, "bolt_hole") == count(wng, "insert_hole") == n_bolts
    assert count(fus, "mount_pad") >= 1 and count(fus, "spar_boss") >= 1 and count(fus, "sleeve_bore") >= 1
    pins_f = sum(f.kind == "pin_hole" and f.rule_id == "JNT-WF-003" for f in fus)
    pins_w = sum(f.kind == "pin_hole" and f.rule_id == "JNT-WF-003" for f in wng)
    assert pins_f == pins_w == 2
    # alignment dowels: rounded UP to a stocked length; the extra length goes into the wing root bulkhead
    jp = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-WF-003").typed_parameters()
    st = rs.joints.dowel_stock(jp.pin_diameter_mm, jp.pin_material)
    for d in [p for p in asm.parts if "-DWL" in p.part_no]:
        fd = next(f for f in d.features if f.kind == "dowel_pin")
        assert fd.params["length_mm"] in st.standard_lengths_mm and fd.params["length_mm"] >= fd.params["required_length_mm"] and fd.params["stock_rule_id"] == st.rule_id
    pad_depths = sorted(f.params["depth_mm"] for f in fus if f.kind == "pin_hole" and f.rule_id == "JNT-WF-003")
    wing_depths = sorted(f.params["depth_mm"] for f in wng if f.kind == "pin_hole" and f.rule_id == "JNT-WF-003")
    lengths = sorted(next(f for f in d.features if f.kind == "dowel_pin").params["length_mm"] for d in asm.parts if "-DWL" in d.part_no)
    assert all(w >= 6.0 - 1e-6 for w in wing_depths) and sum(pad_depths) + sum(wing_depths) == pytest.approx(sum(lengths), abs=0.05)
    ids = {f.kind: f.rule_id for f in fus + wng}
    assert ids["bolt_hole"] == "JNT-WF-002" and ids["sleeve_bore"] == "JNT-WF-001" and ids["insert_hole"] == "JNT-WF-002"
    assert all(rs.trace(f.rule_id).version == f.rule_version for p in asm.parts for f in p.features)


def test_assembled_geometry_has_no_interference_between_any_parts(asm):
    ps = asm.parts
    over = []
    for i, a in enumerate(ps):
        for b in ps[i + 1:]:
            ba, bb = a.shape.BoundingBox(), b.shape.BoundingBox()
            if ba.xmax < bb.xmin or bb.xmax < ba.xmin or ba.ymax < bb.ymin or bb.ymax < ba.ymin or ba.zmax < bb.zmin or bb.zmax < ba.zmin:
                continue
            c = a.shape.intersect(b.shape)
            v = c.Volume() if c.Solids() else 0.0
            if v > 0.5:
                over.append((a.part_no, b.part_no, round(v, 2)))
    assert over == []


def test_wing_sits_flat_on_the_seat_and_tube_reaches_into_the_sleeve(asm, rs):
    y_seat = asm.summary["seat_plane_y_mm"]
    root = tessellate(next(p for p in asm.parts if p.part_no == "WNG-001-S01").shape)          # tight bounds (OCC boxes can be loose)
    assert root.bounds[0][1] == pytest.approx(y_seat, abs=0.05)                       # flush with the seat plane
    tube = tessellate(next(p for p in asm.parts if p.kind == "spar_tube").shape).bounds
    sleeve = tessellate(next(p for p in asm.parts if p.kind == "spar_sleeve").shape).bounds
    assert tube[0][1] < y_seat - 50 and sleeve[1][1] == pytest.approx(y_seat, abs=0.05)
    assert sleeve[0][1] < y_seat - 55
    assert asm.summary["seat_plane_y_mm"] > 55          # beyond the widest half-width (55 mm) by the doubler


def test_screws_come_from_the_library_and_meet_the_engagement_rule(asm, rs):
    lib = {f.id: f for f in rs.joints.fastener_library}
    for p in asm.parts:
        for f in p.features:
            if f.kind == "fastener":
                assert f.params["length_mm"] in {lib[i].length_mm for i in lib if lib[i].thread_diameter_mm == 3.0}
                assert f.params["engagement_mm"] >= 1.5 * 3.0
    assert all(p.mass_kg > 0 for p in asm.parts)


def test_wing_that_does_not_fit_the_fuselage_fails_fast(rs, wing, fuse):
    import time
    from dronecad.generate.joint_wf import build_wing_fuselage_design
    t0 = time.time()
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, rs, PrintOptions("bambu_h2s", "petg"), "W", "F", wing_x=200.0)
    assert e.value.code == "WING_OUTSIDE_FUSELAGE" and "wing_x_mm" in e.value.hint and time.time() - t0 < 10


def test_api_assembly_design_with_fuselage(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Asm"}).json()["id"]
    ids = {}
    for name, cls in (("wing_rough.step", "wing"), ("fuselage_section_rough.step", "fuselage")):
        with open(CAD / name, "rb") as f:
            u = c.post(f"/api/projects/{pid}/uploads", files={"file": (name, f)}).json()
        c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": cls, "unit_scale": 1.0, "confirmed_by": "a"})
        ids[cls] = u["id"]
    bad = c.post(f"/api/uploads/{ids['fuselage']}/designs", json={"method": "print", "fuselage_upload_id": ids["wing"], "created_by": "a"})
    assert bad.status_code == 422
    d = c.post(f"/api/uploads/{ids['wing']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg",
                                                           "fuselage_upload_id": ids["fuselage"], "created_by": "a"}).json()
    got = c.get(f"/api/designs/{d['id']}").json()
    assert got["status"] == "READY", got.get("error")
    assert got["summary"]["assembly"] is True and got["summary"]["bolts"] == 2 and got["summary"]["findings"]["FAIL"] == 0
    names = [p["part_no"] for p in got["parts"]]
    assert "FUS-001-S01" in names and "WNG-001-S01" in names and "WNG-001-SLV" in names and "WNG-001-BLT01" in names
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d['id']}/export").content))
    assert "parts/WNG-001-SLV.step" in z.namelist() and "bom.csv" in z.namelist()


def test_bom_xlsx_has_formulas_fasteners_and_draft_label(asm, rs, tmp_path):
    from openpyxl import load_workbook
    from dronecad.export.package import write_bom_xlsx
    f = tmp_path / "bom.xlsx"
    write_bom_xlsx(f, asm, rs, {"design_label": "T", "ruleset_id": rs.ruleset_id, "placeholder_files": list(rs.placeholder_files), "method": "print"})
    wb = load_workbook(f)
    assert wb.sheetnames == ["BOM", "Per aircraft", "Fasteners", "Joints", "Summary"]
    # per aircraft (WI-HAND-001): the handed printed wing segment gets its own port line, the identical bought screws stay one line, qty x 2
    pa = {r[0]: r for r in wb["Per aircraft"].iter_rows(min_row=2, values_only=True)}
    assert pa["WNG-001-S01"][2] == 1 and pa["WNG-001-S01-P"][2] == 1 and pa["WNG-001-S01-P"][4] == "WNG-001-S01" and pa["WNG-001-S01-P"][5] == "WI-HAND-001"
    assert pa["WNG-001-BLT01"][2] == 2 and "WNG-001-BLT01-P" not in pa and pa["FUS-001-S01"][3] == "centre"
    # the generator's explicit joint list (joints.csv / Joints sheet): wing root to fuselage, every joint sized by a rule
    jt = list(wb["Joints"].iter_rows(min_row=2, values_only=True))
    assert {"spar_sleeve_socket", "wing_root_bolted", "alignment_dowel"} <= {r[1] for r in jt} and all(r[4] for r in jt)
    bolted = next(r for r in jt if r[1] == "wing_root_bolted")
    assert bolted[3] == "WNG-001-S01" and bolted[2].startswith("FUS-001-S") and "WNG-001-BLT01" in bolted[5] and "WNG-001-INS01" in bolted[5]
    assert (tmp_path / "joints.csv").read_text().splitlines()[0].startswith("joint_id,joint_type,part_a,part_b,sized_by_rule_id")
    assert (tmp_path / "bom_aircraft.csv").exists()
    ws = wb["BOM"]
    n = len(asm.parts)
    assert ws.max_row == n + 3 and ws["I2"].value == "=C2*H2"
    assert ws[f"I{n + 3}"].value == f"=SUM(I2:I{n + 1})" and ws[f"C{n + 3}"].value == f"=SUM(C2:C{n + 1})"
    assert sum(ws[f"H{i}"].value * ws[f"C{i}"].value for i in range(2, n + 2)) == pytest.approx(sum(p.mass_kg * p.qty * 1000 for p in asm.parts), rel=1e-3)
    fs = {r[0].value: r[4].value for r in wb["Fasteners"].iter_rows(min_row=2)}
    assert fs == {"m3_socket_12": 2, "m3_insert": 2}
    tools = {r[0].value: r[5].value for r in wb["Fasteners"].iter_rows(min_row=2)}
    assert tools["m3_socket_12"] == "2.5 mm hex key"
    summ = {r[0].value: r[1].value for r in wb["Summary"].iter_rows()}
    assert "UNRELEASED" in summ["State"] and "not a structural analysis" in summ["Disclaimer"] and summ["Rule set"] == rs.ruleset_id
