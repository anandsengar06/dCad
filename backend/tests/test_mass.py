import pytest

from dronecad.mass.rollup import PartMassInput, rollup
from dronecad.rules import load_ruleset

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def test_mass_is_volume_times_density_with_allowance(rs):
    # 1 L of balsa (160 kg/m3, +5% allowance) = 168 g
    n = rollup([PartMassInput("A", "a", 1e-3, (0, 0, 0), "balsa", parent="s")], rs)
    assert n.mass_kg == pytest.approx(0.168)
    assert n.children[0].children[0].material_rule_id == "MAT-BALSA"


def test_cg_is_mass_weighted_and_hierarchical(rs):
    parts = [PartMassInput("A", "a", 1e-3, (0.0, 0.0, 0.0), "epp_30", parent="s1"),       # 30 g at x=0
             PartMassInput("B", "b", 1e-3, (1.0, 0.0, 0.0), "epp_30", parent="s1"),       # 30 g at x=1
             PartMassInput("C", "c", 1e-3, (1.0, 0.0, 0.0), "al_6061_t6", parent="s2")]   # 2700 g at x=1
    n = rollup(parts, rs)
    s1 = next(c for c in n.children if c.id == "s1")
    assert s1.mass_kg == pytest.approx(0.06) and s1.cg_m[0] == pytest.approx(0.5)
    assert n.mass_kg == pytest.approx(2.76)
    assert n.cg_m[0] == pytest.approx((0.03 * 1 + 2.7 * 1) / 2.76)


def test_missing_inputs_are_excluded_not_guessed(rs):
    parts = [PartMassInput("A", "a", 1e-3, (0, 0, 0), "epp_30", parent="s"),
             PartMassInput("B", "b", 1e-3, (0, 0, 0), None, parent="s"),
             PartMassInput("C", "c", None, (0, 0, 0), "epp_30", volume_trusted=False, parent="s"),
             PartMassInput("D", "d", 1e-3, (0, 0, 0), "ghost", parent="s")]
    n = rollup(parts, rs)
    assert n.mass_kg == pytest.approx(0.03) and not n.complete and "INCOMPLETE" in n.note
    notes = [c.note for c in n.children[0].children]
    assert "No material" in notes[1] and "not trusted" in notes[2] and "ghost" in notes[3]
