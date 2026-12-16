"""Part-count report (RMN-PCT-001). Expected values are worked out by hand."""
from types import SimpleNamespace as NS

import pytest

from dronecad.remaining import RemainingError, partcount
from dronecad.rules import load_ruleset

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def P(no, kind="rib", vol=1e-6, bb=(0, 0, 0, 100, 50, 2), mat="pla", proc="print", std=False, c=None):
    return NS(part_no=no, name=no, kind=kind, material_id=mat, process=proc, standard=std, qty=1, volume_m3=vol, bbox_mm=list(bb),
              centroid_m=c or [0.05, 0.025, 0.001], features=[], source=None)


def test_rule_exists_and_is_listed(rs):
    R = rs.remaining.part_count
    assert R.rule_id == "RMN-PCT-001" and R.rule_id in rs.rule_index


def test_near_identical_parts_group_and_different_ones_do_not(rs):
    R = rs.remaining.part_count
    # 100x50x2 vs 101x50x2 and +3 % volume: within 5 % / 2 mm -> one group; 140 mm long is outside 2 mm
    parts = [P("A"), P("B", vol=1.03e-6, bb=(0, 0, 0, 101, 50, 2)), P("C", bb=(0, 0, 0, 140, 50, 2)), P("D", mat="abs")]
    r = partcount.analyse(parts, R)
    assert [g["part_nos"] for g in r["merge_candidates"]] == [["A", "B"]]
    assert r["part_numbers_saved_if_merged"] == 1 and r["verdict"] == "WARN"


def test_symmetry_candidate_uses_centroid_offset(rs):
    R = rs.remaining.part_count
    hand = NS(rule_id="WI-HAND-001", default="handed", entries=[], port_suffix="P")
    sym = P("S", bb=(0, 0, 0, 100, 40, 2), c=[0.05, 0.020, 0.001])      # centroid at 20 mm = mid of 0..40 -> 0 %
    skew = P("K", bb=(0, 0, 0, 100, 40, 2), c=[0.05, 0.030, 0.001])     # 10 mm off of 40 -> 25 %
    r = partcount.analyse([sym, skew], R, hand, lambda n: True)
    assert [x["part_no"] for x in r["symmetry_candidates"]] == ["S"]


def test_variant_family_over_the_limit_is_flagged(rs):
    R = rs.remaining.part_count
    n = R.max_variants_per_family_count + 1
    parts = [P(f"M{i}", kind="fastener", std=True) for i in range(n)]
    r = partcount.analyse(parts, R)
    assert r["variant_families"][0]["variants"] == n


def test_missing_rule_fails_loudly():
    with pytest.raises(RemainingError) as e:
        partcount.analyse([], None)
    assert e.value.code == "PART_COUNT_RULE_MISSING"


def test_empty_design_passes(rs):
    assert partcount.analyse([], rs.remaining.part_count)["verdict"] == "PASS"
