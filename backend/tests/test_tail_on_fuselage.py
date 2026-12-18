"""Control surfaces on a fin / stabiliser that is part of a printed fuselage body (generate/tail_on_fuselage.py)."""
import cadquery as cq
import pytest

from dronecad.generate.design import build_print_design
from dronecad.generate.model import GenerationError
from dronecad.generate.orientation import tessellate
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

OPTS = PrintOptions("bambu_a1", "pla")


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def body():
    """The sample fuselage section with a lofted-ellipse fin standing on its top at the aft end (built here, not a supplied CAD)."""
    s = load_cad(ROOT / "samples" / "cad" / "fuselage_section_rough.step").solids[0]
    bb = s.BoundingBox()
    cx, zt = bb.xmax - 60, bb.zmax
    fin = cq.Workplane("XY").workplane(offset=zt - 5).center(cx, 0).ellipse(60, 14).workplane(offset=160).center(25, 0).ellipse(35, 9).loft().val()
    solid = s.fuse(fin).clean()
    return solid, tessellate(solid), [cx - 70, cx + 100, -30, 30, zt, zt + 160]


def _rudder(region, **kw):
    return [{"name": "Rudder", "tail_surface": "fin", "region_mm": region, "span_from_frac": 0.2, "span_to_frac": 0.9, "hinge_chord_frac": 0.6, **kw}]


@pytest.fixture(scope="module")
def built(rs, body):
    return build_print_design(body[0], body[1], rs, OPTS, "FUS-001", "fuselage", control_surfaces=_rudder(body[2]))


def test_rudder_on_a_fin_that_is_part_of_the_fuselage(built, body):
    by = {p.part_no: p for p in built.parts}
    assert {"FUS-001-S01", "FUS-001-S02", "VTL-001-S01", "VTL-001-CS01", "VTL-001-CS01-PIN", "VTL-001-CS01-HRN"} <= set(by)
    zt = body[2][4]
    for no in ("VTL-001-S01", "VTL-001-CS01"):                        # back in the fuselage frame: standing on top of the tube, not lying along Y
        b = by[no].shape.BoundingBox()
        assert b.zmin >= zt - 2 and b.zmax > zt + 100 and b.ymax - b.ymin < 40, no
    chk = {f.check: f for f in built.findings}
    assert chk["control_surface.clearance"].status == "PASS" and "30 deg" in chk["control_surface.clearance"].message
    assert chk["fuselage.tail_root_joint"].status == "WARN" and "not analysed" in chk["fuselage.tail_root_joint"].message
    assert any(j.joint_type == "bonded" and "fin root" in j.params.get("role", "") for p in built.parts for j in p.joints)
    cs = built.summary["control_surfaces"][0]
    assert cs["tail_surface"] == "fin" and "frame" in cs and built.summary["findings"]["FAIL"] == 0


def test_the_input_is_never_changed_and_the_run_is_deterministic(rs, body, built):
    v0 = body[0].Volume()
    again = build_print_design(body[0], body[1], rs, OPTS, "FUS-001", "fuselage", control_surfaces=_rudder(body[2]))
    assert body[0].Volume() == v0
    assert [(p.part_no, round(p.shape.Volume(), 3)) for p in again.parts] == [(p.part_no, round(p.shape.Volume(), 3)) for p in built.parts]


@pytest.mark.parametrize("spec,code", [
    ({"tail_surface": None}, "COS_FUSELAGE_NEEDS_TAIL_SURFACE"),
    ({"region_mm": [1, 0, 0, 1, 0, 1]}, "TAIL_REGION_INVALID"),
    ({"region_mm": [1000, 1100, -10, 10, 1000, 1100]}, "TAIL_REGION_EMPTY"),
])
def test_bad_region_fails_loudly_with_a_code(rs, body, spec, code):
    with pytest.raises(GenerationError) as e:
        build_print_design(body[0], body[1], rs, OPTS, "FUS-001", "fuselage", control_surfaces=_rudder(body[2], **spec))
    assert e.value.code == code and e.value.hint
