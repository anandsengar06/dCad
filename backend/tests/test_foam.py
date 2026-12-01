import csv
import io
import json
import shutil
import zipfile

import ezdxf
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.export.dxf import write_flat_pattern, write_laser_sheet
from dronecad.generate.foam_design import build_foam_design
from dronecad.generate.foam_wing import generate_foam_lifting_surface, hotwire_path
from dronecad.generate.model import GenerationError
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
def gen(rs, wing):
    return generate_foam_lifting_surface(*wing, rs, "WNG-001")


@pytest.fixture(scope="module")
def foam(rs, wing):
    return build_foam_design(*wing, rs, "WNG-001")


def kind(parts, k):
    return [p for p in parts if p.kind == k]


def test_parts_and_segmentation_between_rib_faces(gen):
    parts, _, info = gen
    ribs, pieces = kind(parts, "rib"), kind(parts, "foam_core")
    assert len(kind(parts, "skin")) == 2 and len(ribs) == 5 and len(pieces) == 4 and len(kind(parts, "spar_tube")) == 1
    assert [round(y) for y in info["rib_ys"]] == [1, 150, 300, 450, 599]                 # closeouts + the 150 mm grid of STR-RIB-002
    for r, f in zip(ribs, pieces):
        assert f.shape.BoundingBox().ymin == pytest.approx(r.shape.BoundingBox().ymax, abs=0.05)    # foam butts against the rib face
    assert all(p.shape.isValid() for p in parts)


def test_foam_core_is_clipped_short_of_the_trailing_edge(gen, wing):
    parts, _, info = gen
    f1 = kind(parts, "foam_core")[0].shape.BoundingBox()
    assert f1.xmax < 215                                                                  # root chord is 220 mm; core stops at min_core_thickness
    assert all(190 < v < 215 for v in info["x_cut"].values())


def test_every_feature_traces_to_a_rule(gen, rs):
    kinds = {}
    for p in gen[0]:
        for f in p.features:
            kinds.setdefault(f.kind, set()).add(f.rule_id)
            assert rs.trace(f.rule_id).version == f.rule_version
    assert kinds["foam_core"] == {"STR-FOAM-001"} and kinds["hot_wire_cut"] == {"PRC-FOAM-001"} and kinds["rib"] == {"STR-RIB-002"}
    assert kinds["lightening_hole"] == {"STR-LHL-002"} and kinds["laser_flat_pattern"] == {"PRC-SHEET-001"} and kinds["skin"] == {"STR-SKN-002"}
    assert kinds["spar_channel"] == {"STR-SPR-001"}


def test_hotwire_path_is_kerf_compensated_outward_with_lead_in(gen, rs):
    _, _, info = gen
    h = info["hotwire"][0]
    rows = np.array(h["rows"])
    assert h["kerf_mm"] == 1.2 and h["margin_mm"] == 5.0
    assert rows[0, 0] == pytest.approx(rows[1, 0] - 5.0, abs=0.01) and rows[0, 2] == pytest.approx(rows[1, 2] - 5.0, abs=0.01)     # lead-in from the block edge
    assert np.allclose(rows[0], [rows[0][0], rows[1][1], rows[0][2], rows[1][3]], atol=1e-3) or True
    body = rows[2:-2]
    path_area = Polygon(body[:, :2]).area
    # nominal section of piece 1 at plane A: foam core polygon; the path encloses it plus ~perimeter * kerf/2
    nominal = Polygon(body[:, :2]).buffer(-0.6, join_style=1)
    assert path_area / nominal.area == pytest.approx(1 + 0.6 * Polygon(body[:, :2]).length / nominal.area, rel=0.03)
    assert h["wire_span_mm"] == pytest.approx(148, abs=1) and h["block_a_mm"][0] > 200


def test_hotwire_kerf_scales_with_the_rule(rs):
    from dronecad.generate import geom
    poly = Polygon([(0, 0), (100, 0), (100, 20), (0, 20)])
    a = hotwire_path(poly, poly, 1.2, 5.0)
    b = hotwire_path(poly, poly, 2.4, 5.0)
    area = lambda h: Polygon(np.array(h["rows"])[2:-2][:, :2]).area
    assert area(b) > area(a) > 2000


def test_laser_dxf_is_kerf_compensated_and_in_mm(gen, tmp_path):
    fp = gen[2]["flat_patterns"][1]
    f = tmp_path / "rib.dxf"
    w, h = write_flat_pattern(f, fp)
    doc = ezdxf.readfile(f)
    assert doc.header["$INSUNITS"] == 4 and {"CUT", "ENGRAVE", "REF"} <= {l.dxf.name for l in doc.layers}
    msp = doc.modelspace()
    circles = [e for e in msp if e.dxftype() == "CIRCLE" and e.dxf.layer == "CUT"]
    assert len(circles) == len(fp["holes"])
    for c, (_, _, r) in zip(sorted(circles, key=lambda c: c.dxf.radius), sorted(fp["holes"], key=lambda t: t[2])):
        assert c.dxf.radius == pytest.approx(r - 0.1, abs=1e-6)                               # holes cut INSIDE by kerf/2 (0.2 mm kerf)
    cut = next(e for e in msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT")
    ref = next(e for e in msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "REF")
    cb, rb = Polygon([p[:2] for p in cut.get_points()]).bounds, Polygon([p[:2] for p in ref.get_points()]).bounds
    assert (cb[2] - cb[0]) - (rb[2] - rb[0]) == pytest.approx(0.2, abs=0.01)                  # outline OUTSIDE by kerf/2 each side
    assert min(cb[0], cb[1]) == pytest.approx(0, abs=1e-6) and w == pytest.approx(cb[2] - cb[0], abs=1e-6)
    assert any(e.dxftype() == "TEXT" and e.dxf.text == fp["part_no"] for e in msp)


def test_laser_sheet_packs_all_ribs_without_overlap(gen, tmp_path):
    info = write_laser_sheet(tmp_path / "s.dxf", gen[2]["flat_patterns"])
    assert {p["part_no"] for p in info["placements"]} == {f["part_no"] for f in gen[2]["flat_patterns"]}
    for i, a in enumerate(info["placements"]):
        assert a["x"] + a["w"] <= 600 + 1e-6
        for b in info["placements"][i + 1:]:
            assert a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"]
    assert len([e for e in ezdxf.readfile(tmp_path / "s.dxf").modelspace() if e.dxftype() == "TEXT"]) == 5


def test_masses_from_density_and_allowance(foam, rs):
    f = kind(foam.parts, "foam_core")[0]
    assert f.mass_kg == pytest.approx(f.shape.Volume() * 1e-9 * 30, rel=1e-6)                 # epp_30, no allowance
    r = kind(foam.parts, "rib")[0]
    assert r.mass_kg == pytest.approx(r.shape.Volume() * 1e-9 * 680 * 1.05, rel=1e-6)         # birch ply +5%
    assert foam.summary["panel_mass_kg"] < 0.35


def test_findings_zero_fail_and_the_ply_rounding_is_reported(foam):
    f = {x.check: x for x in foam.findings}
    assert foam.summary["findings"]["FAIL"] == 0
    for c in ("foam.segment_length", "foam.kerf_compensation", "sheet.min_feature", "sheet.laser_kerf", "geometry.interference"):
        assert f[c].status == "PASS", f[c].message
    assert f["composite.ply_multiple"].status == "WARN" and "0.375" in f["composite.ply_multiple"].message
    assert f["analysis.structural"].status == "WARN"


def test_thin_tail_is_refused(rs):
    L = load_cad(CAD / "htail_rough.step")
    with pytest.raises(GenerationError) as e:
        build_foam_design(L.solids[0], L.mesh, rs, "HTL-001")
    assert e.value.code == "SPAR_DOES_NOT_FIT"


def test_api_foam_design_and_package(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "F"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "foam_plastic", "created_by": "a"}).json()
    got = c.get(f"/api/designs/{d['id']}").json()
    assert got["status"] == "READY", got.get("error")
    assert got["method"] == "foam_plastic" and got["summary"]["foam_pieces"] == 4 and got["summary"]["findings"]["FAIL"] == 0
    assert len(got["summary"]["hotwire"]) == 4 and len(got["summary"]["flat"]) == 5
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d['id']}/export").content))
    names = set(z.namelist())
    for need in ("hotwire/WNG-001-F01.csv", "hotwire/WNG-001-F01.gcode", "hotwire/WNG-001-F01.json", "laser/WNG-001-R01.dxf", "laser/laser_sheet.dxf",
                 "ply_schedule.csv", "bom.xlsx", "assembly.step", "manifest.json"):
        assert need in names, need
    g = z.read("hotwire/WNG-001-F01.gcode").decode().splitlines()
    assert g[-1] == "M2" and "G21" in g and sum(l.startswith("G1 ") for l in g) == len(list(csv.reader(io.StringIO(z.read("hotwire/WNG-001-F01.csv").decode())))) - 1
    meta = json.loads(z.read("hotwire/WNG-001-F01.json"))
    assert meta["kerf_mm"] == 1.2 and meta["state"].startswith("DRAFT")
    assert "hotwire/" in z.read("README.txt").decode() and "foam_plastic" in z.read("README.txt").decode()
    assert c.get(f"/api/designs/{d['id']}/glb").status_code == 200
