import numpy as np
import pytest
import yaml

from dronecad.geometry.analysis import analyse, apply_to_mesh
from dronecad.geometry.errors import IngestError
from dronecad.geometry.ingest import load_cad

from conftest import ROOT

CAD = ROOT / "samples" / "cad"
MAN = yaml.safe_load((CAD / "manifest.yaml").read_text())["files"]


# ---------------------------------------------------------------- loading / fail loudly
@pytest.mark.parametrize("name,code", [("bad_garbage.step", "NOT_STEP"), ("bad_open_shell.step", "OPEN_SHELL")])
def test_bad_files_fail_with_specific_actionable_error(name, code):
    with pytest.raises(IngestError) as e:
        load_cad(CAD / name)
    assert e.value.code == code
    assert e.value.hint and len(e.value.message) > 20


def test_open_shell_message_counts_free_edges():
    with pytest.raises(IngestError) as e:
        load_cad(CAD / "bad_open_shell.step")
    assert "free edge" in e.value.message and "enclose a volume" in e.value.message


def test_non_watertight_mesh_is_reported_and_volume_not_trusted():
    L = load_cad(CAD / "bad_mesh_holes.stl")
    assert L.volume_trusted is False
    assert any("MESH_NOT_WATERTIGHT" in w for w in L.warnings)


def test_unsupported_and_empty(tmp_path):
    f = tmp_path / "x.dwg"; f.write_bytes(b"abc")
    with pytest.raises(IngestError) as e:
        load_cad(f)
    assert e.value.code == "UNSUPPORTED_FORMAT"
    g = tmp_path / "e.stl"; g.write_bytes(b"")
    with pytest.raises(IngestError) as e:
        load_cad(g)
    assert e.value.code == "EMPTY_FILE"


def test_good_step_loads_without_changes_and_mesh_flagged_derived():
    L = load_cad(CAD / "wing_rough.step")
    assert L.changes == [] and not L.mesh_derived and len(L.solids) == 1
    M = load_cad(CAD / "wing_rough.stl")
    assert M.mesh_derived and any("MESH_DERIVED" in w for w in M.warnings)


# ---------------------------------------------------------------- classification + parameters vs ground truth
LIFTING = ["wing_rough.step", "wing_rough.stl", "wing_rough.obj", "wing_rough_misoriented.step",
           "wing_rough_in_metres.step", "htail_rough.step"]


@pytest.mark.parametrize("name", LIFTING)
def test_lifting_surface_parameters_match_truth(name):
    t = MAN[name]["truth"]
    a = analyse(load_cad(CAD / name).mesh)
    p = a.params
    assert a.part_class == t["classification"]
    assert p["semispan_mm"] == pytest.approx(t["semispan_mm"], abs=0.5)
    assert p["root_chord_mm"] == pytest.approx(t["root_chord_mm"], rel=0.01)
    assert p["tip_chord_mm"] == pytest.approx(t["tip_chord_mm"], rel=0.01)
    assert p["le_sweep_deg"] == pytest.approx(t.get("le_sweep_deg", 10.0), abs=0.3)
    if "dihedral_deg" in t:
        assert p["dihedral_deg"] == pytest.approx(t["dihedral_deg"], abs=0.3)
        assert p["tip_twist_deg"] == pytest.approx(t["tip_twist_deg"], abs=0.25)
    assert p["root_airfoil"]["designation"] == t["root_airfoil"]


def test_units_and_orientation_are_proposed_not_applied_silently():
    a = analyse(load_cad(CAD / "wing_rough_in_metres.step").mesh)
    assert a.unit_scale == 1000.0 and a.unit_needs_confirmation
    b = analyse(load_cad(CAD / "wing_rough_misoriented.step").mesh)
    assert not np.allclose(b.rotation, np.eye(3))
    c = analyse(load_cad(CAD / "wing_rough.step").mesh)
    assert np.allclose(c.rotation, np.eye(3)) and not c.unit_needs_confirmation


@pytest.mark.parametrize("name", ["wing_rough_misoriented.step", "wing_rough_in_metres.step"])
def test_applying_proposal_reaches_canonical_frame(name):
    ref = load_cad(CAD / "wing_rough.step").mesh
    L = load_cad(CAD / name)
    a = analyse(L.mesh)
    m = apply_to_mesh(L.mesh, a.unit_scale, a.rotation, a.translation_mm)
    assert m.bounds == pytest.approx(ref.bounds, abs=0.6)


def test_fuselage_and_components():
    f = analyse(load_cad(CAD / "fuselage_section_rough.step").mesh)
    assert f.part_class == "fuselage"
    assert f.params["length_mm"] == pytest.approx(300, abs=0.5)
    assert f.params["max_width_mm"] == pytest.approx(110, abs=0.5) and f.params["max_height_mm"] == pytest.approx(130, abs=0.5)
    assert any("NOSE_AND_UP" in x for x in f.flags)
    for n in ("servo_micro_9g.step", "strobe_light_led.step"):
        assert analyse(load_cad(CAD / n).mesh).part_class == "component"


def test_user_hint_overrides_class_and_is_noted():
    a = analyse(load_cad(CAD / "htail_rough.step").mesh, hint="wing")
    assert a.part_class == "wing" and any("overrides" in n for n in a.notes)
