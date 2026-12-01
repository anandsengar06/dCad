"""Golden sample CAD set: files are valid, match the manifest ground truth, and regenerate identically."""
import importlib.util
import math
from pathlib import Path

import cadquery as cq
import ezdxf
import pytest
import trimesh
import yaml
from PIL import Image

from conftest import ROOT

SAMPLES = ROOT / "samples" / "cad"
MANIFEST = yaml.safe_load((SAMPLES / "manifest.yaml").read_text())["files"]


def load_step(name):
    return cq.importers.importStep(str(SAMPLES / name)).val()


def bbox(shape):
    b = shape.BoundingBox()
    return [b.xmin, b.xmax, b.ymin, b.ymax, b.zmin, b.zmax]


@pytest.mark.parametrize("name", [n for n, f in MANIFEST.items()
                                  if f["kind"] == "step" and f.get("is_solid") is True])
def test_solid_steps_match_manifest(name):
    f = MANIFEST[name]
    s = load_step(name)
    assert s.ShapeType() == "Solid" and s.isValid()
    if "metres" not in name:                                  # volume would be 1e-9 of nominal
        assert s.Volume() == pytest.approx(f["volume_mm3"], rel=1e-3)
    assert bbox(s) == pytest.approx(f["bbox_mm"], abs=0.05)


def test_wing_ground_truth_is_consistent_with_geometry():
    t = MANIFEST["wing_rough.step"]["truth"]
    b = bbox(load_step("wing_rough.step"))
    assert b[3] - b[2] == pytest.approx(t["semispan_mm"], abs=0.05)                   # span along Y
    sweep = t["semispan_mm"] * math.tan(math.radians(t["le_sweep_deg"]))
    assert b[1] - b[0] == pytest.approx(sweep + t["tip_chord_mm"], abs=0.5)           # TE of tip, chord along X
    assert t["taper_ratio"] == pytest.approx(140 / 220, abs=1e-3)


def test_orientation_and_unit_variants_are_what_they_claim():
    ref = bbox(load_step("wing_rough.step"))
    mis = bbox(load_step("wing_rough_misoriented.step"))
    assert (mis[1] - mis[0]) == pytest.approx(ref[1] - ref[0], abs=0.05)
    assert (mis[5] - mis[4]) == pytest.approx(ref[3] - ref[2], abs=0.05)              # span now along Z
    small = bbox(load_step("wing_rough_in_metres.step"))
    assert (small[3] - small[2]) == pytest.approx(0.6, abs=1e-3)


def test_meshes():
    ok = trimesh.load(SAMPLES / "wing_rough.stl")
    assert ok.is_watertight and ok.volume == pytest.approx(MANIFEST["wing_rough.stl"]["volume_mm3"], rel=2e-3)
    assert trimesh.load(SAMPLES / "wing_rough.obj").is_watertight
    assert not trimesh.load(SAMPLES / "bad_mesh_holes.stl").is_watertight


def test_bad_inputs_are_really_bad():
    assert load_step("bad_open_shell.step").ShapeType() == "Shell"                    # not a solid
    with pytest.raises(Exception):
        cq.importers.importStep(str(SAMPLES / "bad_garbage.step"))


def test_airfoil_dxf_is_mm_and_is_a_2412():
    doc = ezdxf.readfile(SAMPLES / "airfoil_naca2412.dxf")
    assert doc.header["$INSUNITS"] == 4
    pts = [(x, y) for x, y, *_ in next(e for e in doc.modelspace() if e.dxftype() == "LWPOLYLINE").get_points()]
    xs = [p[0] for p in pts]
    assert (min(xs), max(xs)) == pytest.approx((0.0, 220.0), abs=0.5)
    thickness = (max(p[1] for p in pts) - min(p[1] for p in pts)) / 220
    assert thickness == pytest.approx(0.12, abs=0.01)


def test_sketch_scale_bar_matches_manifest_scale():
    f = MANIFEST["wing_planform_sketch.png"]
    img = Image.open(SAMPLES / "wing_planform_sketch.png").convert("L")
    w, h = img.size
    row = h - 40                                                                       # scale bar row
    dark = [x for x in range(w) if img.getpixel((x, row)) < 100]
    assert (max(dark) - min(dark)) / f["scale_px_per_mm"] == pytest.approx(f["scale_bar_mm"], abs=2)


def test_regeneration_is_deterministic(tmp_path):
    spec = importlib.util.spec_from_file_location("gen", ROOT / "samples" / "generate.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.main(tmp_path)
    new = yaml.safe_load((tmp_path / "manifest.yaml").read_text())["files"]
    assert new == MANIFEST                                                             # same ground truth, same geometry numbers
