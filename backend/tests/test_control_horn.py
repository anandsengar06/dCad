"""Control horn (rule JNT-HRN-001, generate/horn.py): its own printed part with a base plate seated on the lower skin, a tapered
arm with root fillets and a full-round tip centred on the clevis hole; bad rule values are rejected."""
import numpy as np
import pytest
import trimesh
import cadquery as cq

from dronecad.generate.horn import build_control_horn
from dronecad.generate.model import GenerationError
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def hh():
    rs = load_ruleset(CONFIG / "rules", CONFIG / "schemas")
    return next(j for j in rs.joints.joint_types if j.joint_type == "control_horn").typed_parameters()


def _slab(hh, **kw):
    """A flat 12 mm slab (lower skin at z = 0), hinge line along y at x = 100, axis at mid thickness."""
    env = cq.Solid.makeBox(200, 200, 12, cq.Vector(0, 0, 0))
    mesh = trimesh.creation.box(extents=(200, 200, 12)); mesh.apply_translation((100, 100, 6))
    return build_control_horn(hh, hinge_a=np.array([100.0, 20, 6]), hinge_b=np.array([100.0, 180, 6]), y_station=100.0,
                              seat_from_hinge_mm=0.0, envelope=env, mesh=mesh, name="Test", **kw)


def _mesh(shape):
    v, f = shape.tessellate(0.01, 0.05)
    return trimesh.Trimesh(np.array([(p.x, p.y, p.z) for p in v]), np.array(f))


def _section_width(shape, x, z):
    """Width along y of the horn at (x, z): bbox of a tiny probe bar through the solid."""
    ix = shape.intersect(cq.Solid.makeBox(0.02, 400, 0.02, cq.Vector(x - 0.01, -100, z - 0.01)))
    return ix.BoundingBox().ylen if ix.Solids() else 0.0


def test_horn_has_base_plate_fillets_tapered_arm_and_round_tip(hh):
    g = _slab(hh)
    s = g.shape
    assert s.isValid() and len(s.Solids()) == 1
    bb = s.BoundingBox()
    # base plate seated on the skin (z = 0), uniform thickness, footprint base_length x base_width
    assert bb.zmax == pytest.approx(0.0, abs=0.01)
    assert bb.xmax - 100.0 == pytest.approx(hh.base_length_mm, abs=0.05)
    assert bb.ylen == pytest.approx(hh.base_width_mm, abs=0.05)
    assert _section_width(s, 100 + hh.base_length_mm - hh.base_corner_radius_mm - 0.5, -hh.base_thickness_mm / 2) == pytest.approx(hh.base_width_mm, abs=0.05)
    # the base plate has rounded corners: nothing at the exact footprint corner
    assert _section_width(s, 100 + hh.base_length_mm - 0.05, -0.6) < hh.base_width_mm - 1.0
    # root fillets: just under the plate the arm is wider than its thickness, further down it is exactly the arm thickness
    x_mid = 100 + hh.base_length_mm / 2
    assert _section_width(s, x_mid, -hh.base_thickness_mm - 0.2) > hh.horn_thickness_mm + 1.0
    assert _section_width(s, x_mid, -hh.base_thickness_mm - hh.root_fillet_radius_mm - 0.5) == pytest.approx(hh.horn_thickness_mm, abs=0.05)
    # full-round tip centred on the primary hole: lowest point = hole depth + tip radius (horn_width / 2), at the hole's x
    assert g.hole_xyz == pytest.approx([100.0 + hh.hole_aft_of_hinge_line_mm, 100.0, -hh.hole_from_surface_mm], abs=1e-6)
    assert bb.zmin == pytest.approx(-hh.hole_from_surface_mm - hh.horn_width_mm / 2, abs=0.02)
    assert bb.zmin >= -hh.horn_height_mm - 1e-6
    # tapered: the arm is much longer at its root than across the tip
    m = _mesh(s)
    def xlen(z):
        sec = m.section(plane_origin=(0, 100, z), plane_normal=(0, 0, 1))
        pts = np.vstack(sec.discrete)
        return float(np.ptp(pts[:, 0]))
    assert xlen(-hh.base_thickness_mm - hh.root_fillet_radius_mm - 0.3) > 1.5 * hh.horn_width_mm         # root vs the round tip diameter
    # clevis holes: hole_count holes of the rule diameter, hole_pitch apart along the arm
    assert len(g.holes_xyz) == hh.hole_count
    if hh.hole_count > 1:
        assert np.linalg.norm(np.subtract(g.holes_xyz[1], g.holes_xyz[0])) == pytest.approx(hh.hole_pitch_mm, abs=1e-6)
    for hc in g.holes_xyz:
        probe = cq.Solid.makeCylinder(hh.hole_diameter_mm / 2 - 0.05, 2.0, cq.Vector(hc[0], hc[1] - 1.0, hc[2]), cq.Vector(0, 1, 0))
        ix = s.intersect(probe)
        assert (ix.Volume() if ix.Solids() else 0.0) < 1e-3          # the hole is open
    assert g.params["hole_count"] == hh.hole_count and g.params["tip_radius_mm"] == hh.horn_width_mm / 2


def test_horn_is_deterministic(hh):
    a, b = _slab(hh), _slab(hh)
    assert a.shape.Volume() == pytest.approx(b.shape.Volume(), rel=1e-9) and a.holes_xyz == b.holes_xyz


def test_horn_refuses_to_cover_a_hinge_slot(hh):
    with pytest.raises(GenerationError) as e:
        _slab(hh, keep_clear_t=[(-1.0, 1.0)])
    assert e.value.code == "COS_HORN_HITS_HINGE" and e.value.hint


@pytest.mark.parametrize("old,new,msg", [
    ("      hole_diameter_mm: 2              #", "      hole_diameter_mm: 6.5            #", "hole_diameter_mm"),
    ("      base_corner_radius_mm: 2         #", "      base_corner_radius_mm: 5         #", "base_corner_radius_mm"),
    ("      hole_count: 2                    #", "      hole_count: 3                    #", "base plate"),
    ("      hole_count: 2                    #", "      hole_count: 4                    #", "hole_count"),
    ("      base_width_mm: 8                 #", "      base_width_mm: 5                 #", "base_width_mm"),
    ("      horn_height_mm: 12               #", "      horn_height_mm: 11               #", "horn_height_mm"),
    ("      hole_aft_of_hinge_line_mm: 0     #", "      hole_aft_of_hinge_line_mm: 80    #", "hole_aft_of_hinge_line_mm"),
])
def test_bad_horn_rule_values_are_rejected(texts, schema_dir, old, new, msg):
    t = dict(texts)
    assert old in t["joints.yaml"]
    t["joints.yaml"] = t["joints.yaml"].replace(old, new)
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is None
    assert any(i.file == "joints.yaml" and msg in (i.message + str(getattr(i, "path", ""))) for i in issues), [i.format() for i in issues]


def test_missing_new_horn_parameter_is_rejected(texts, schema_dir):
    t = dict(texts)
    t["joints.yaml"] = "\n".join(ln for ln in t["joints.yaml"].splitlines() if not ln.strip().startswith("root_fillet_radius_mm:"))
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is None and any(i.file == "joints.yaml" and "root_fillet_radius_mm" in (i.message + str(getattr(i, "path", ""))) for i in issues)
