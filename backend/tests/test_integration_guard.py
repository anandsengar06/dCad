"""Guards that keep a corrupted CAD result from ever becoming a design (fast, synthetic shapes).

Background (bug found while writing the user guide): a printed wing with a hatch-framed strobe showed segment WNG-001-S01 as
~605 mm long (it is 326 mm), print.build_volume FAILed and the balance front-most point moved to x = -119.7 mm. The B-rep
was correct (same volume as without the aileron); the TRIANGULATION was not: a 0.001 mm2 sliver face left by a hatch-frame
pilot hole was meshed by cadquery's relative-deflection mesher with nodes at the origin / uninitialised memory, and every
bbox, orientation, balance and export used that mesh. tests/data/sliver_face.brep.gz is that face, cut from the real part.
"""
import gzip
from pathlib import Path

import cadquery as cq
import numpy as np
import pytest
import trimesh

from dronecad.generate import geom
from dronecad.generate.model import Feature, GenerationError, GenPart
from dronecad.generate.orientation import tessellate

DATA = Path(__file__).parent / "data"


def _box(x0, x1, y0, y1, z0, z1):
    return geom.box_at(x0, x1, y0, y1, z0, z1)


def _sliver_face(tmp_path):
    p = tmp_path / "sliver_face.brep"
    p.write_bytes(gzip.decompress((DATA / "sliver_face.brep.gz").read_bytes()))
    return cq.Shape.importBrep(str(p))


def test_tessellate_meshes_a_sliver_face_on_the_face_not_at_the_origin(tmp_path):
    face = _sliver_face(tmp_path)
    exact = geom.exact_bbox(face)
    assert face.Area() < 0.01 and exact[0] > 150 and exact[1] > 147                     # a 0.001 mm2 sliver near x 151, y 148
    v, _ = face.tessellate(0.05, 0.1)                                                   # cadquery: relative deflection
    xs = [p.x for p in v]
    bad_cq = min(xs) < exact[0] - 1.0                                                   # documents the OCC behaviour; not asserted (kernel-dependent)
    m = tessellate(face)                                                                # ours: drops the stale triangulation, absolute deflection
    assert len(m.vertices) > 0
    lo, hi = m.bounds
    assert np.all(lo >= np.array(exact[:3]) - 0.1) and np.all(hi <= np.array(exact[3:]) + 0.1), (m.bounds, exact, bad_cq)
    # and the cadquery bounding box (used when parts are stored) now reads the clean triangulation
    bb = face.BoundingBox()
    assert bb.xmin > exact[0] - 1.0 and bb.ymin > exact[1] - 1.0


def test_a_cut_whose_result_grows_beyond_the_host_is_refused_with_a_code():
    host, tool = _box(0, 10, 0, 10, 0, 10), _box(4, 6, 4, 6, -1, 11)
    corrupted = _box(-100, 10, 0, 300, 0, 10)                                           # what OCC sometimes hands back: a bigger solid
    with pytest.raises(GenerationError) as e:
        geom.validate_boolean("cut", host, tool, corrupted, "CS_BOOLEAN_CORRUPTED", "cutting S01", "move it")
    assert e.value.code == "CS_BOOLEAN_CORRUPTED" and "bounding box" in e.value.message and e.value.hint == "move it"


def test_a_cut_that_removes_more_than_the_tool_or_adds_volume_is_refused():
    host, tool = _box(0, 10, 0, 10, 0, 10), _box(4, 6, 4, 6, -1, 11)                     # tool 48 mm3, host 1000 mm3
    with pytest.raises(GenerationError) as e:
        geom.validate_boolean("cut", host, tool, _box(0, 1, 0, 1, 0, 1), "CS_BOOLEAN_CORRUPTED", "cutting S01", "h")
    assert e.value.code == "CS_BOOLEAN_CORRUPTED" and "volume" in e.value.message
    with pytest.raises(GenerationError) as e:                                           # a fuse that lost volume
        geom.validate_boolean("fuse", host, _box(20, 30, 0, 10, 0, 10), _box(0, 5, 0, 10, 0, 10), "COMPONENT_BOOLEAN_CORRUPTED", "frame", "h")
    assert e.value.code == "COMPONENT_BOOLEAN_CORRUPTED"


def test_a_correct_cut_and_fuse_pass_the_check():
    host, tool = _box(0, 10, 0, 10, 0, 10), _box(4, 6, 4, 6, -1, 11)
    out = geom.checked_boolean("cut", host, tool, "X", "cut", "h")
    assert abs(out.Volume() - (1000 - 40)) < 1e-6
    out = geom.checked_boolean("fuse", host, _box(5, 15, 0, 10, 0, 10), "X", "fuse", "h")
    assert abs(out.Volume() - 1500) < 1e-6


def _part(no, shape, feats=()):
    return GenPart(no, no, "print_segment", shape, "petg", "print", features=list(feats))


def test_every_printed_part_must_stay_inside_the_original_wing():
    env = (0.0, 0.0, -10.0, 220.0, 600.0, 40.0)
    ok = _part("WNG-001-S01", _box(0, 220, 0, 326, -10, 30))
    geom.check_parts_inside([ok], env, "installing the components")
    bad = _part("WNG-001-S01", _box(-119.7, 220, 0, 605, -10, 30))                     # the reported corruption
    with pytest.raises(GenerationError) as e:
        geom.check_parts_inside([ok, bad], env, "adding the control surfaces")
    assert e.value.code == "GEOMETRY_OUTSIDE_ENVELOPE" and "WNG-001-S01" in e.value.message and "adding the control surfaces" in e.value.message and e.value.hint
    # purchased parts (pins, spar, screws) are not wing material and are not checked
    pin = GenPart("WNG-001-PIN01", "pin", "dowel_pin", _box(-50, 0, 0, 10, 0, 10), "steel", "purchased")
    geom.check_parts_inside([ok, pin], env, "x")


def test_a_control_horn_may_stand_proud_below_the_wing_but_nothing_else():
    from dronecad.generate.design import _proud_features
    env = (0.0, 0.0, -10.0, 220.0, 600.0, 40.0)
    horn = Feature("control_horn", "JNT-HRN-001", "1", {"height_mm": 12.0})
    cs = _part("WNG-001-CS01", _box(170, 220, 360, 570, -21, 38), [horn])
    geom.check_parts_inside([cs], env, "adding the control surfaces", allowance=_proud_features)
    too_low = _part("WNG-001-CS01", _box(170, 220, 360, 570, -40, 38), [horn])
    with pytest.raises(GenerationError):
        geom.check_parts_inside([too_low], env, "adding the control surfaces", allowance=_proud_features)


def test_a_triangulation_that_does_not_match_its_part_is_refused():
    s = _box(0, 220, 0, 326, -10, 30)
    m = tessellate(s)
    geom.check_mesh_matches(s, m, "WNG-001-S01")
    n = len(m.vertices)
    junk = trimesh.Trimesh(np.vstack([m.vertices, [[0.0, -3082.5, 0.0]]]), np.vstack([m.faces, [[n, 0, 1]]]), process=False)
    with pytest.raises(GenerationError) as e:
        geom.check_mesh_matches(s, junk, "WNG-001-S01")
    assert e.value.code == "MESH_CORRUPTED"
