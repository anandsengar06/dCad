"""RMN-NXT-001 'what next' suggestions: deterministic, rule-cited, advice only."""
from types import SimpleNamespace as NS

import pytest

from dronecad.remaining import nextsteps
from dronecad.remaining import RemainingError

R = NS(rule_id="RMN-NXT-001", version=1, stuck_after_s=120.0, max_suggestions_count=4)


def D(**k):
    base = dict(id=7, status="READY", state="DRAFT", error=None, findings=[], parts=[1, 2])
    base.update(k)
    return NS(**base)


def ids(r):
    return [x["id"] for x in r["suggestions"]]


def test_clean_draft_suggests_pack_release_and_part_count():
    r = nextsteps.suggest(D(), R)
    assert ids(r) == ["pack", "release", "part_count"] and r["stuck"] is False and r["rule_id"] == "RMN-NXT-001"
    assert all(x["rule_id"] == "RMN-NXT-001" for x in r["suggestions"]) and "airworthiness" in r["disclaimer"]


def test_failing_checks_come_first_and_block_release_suggestion():
    r = nextsteps.suggest(D(findings=[{"status": "FAIL"}, {"status": "FAIL"}, {"status": "WARN"}]), R)
    assert ids(r)[:2] == ["fix_fail", "review_warn"] and "release" not in ids(r) and r["suggestions"][0]["title"] == "Fix 2 failing checks"


def test_released_design_points_to_shop_floor():
    r = nextsteps.suggest(D(state="RELEASED"), R)
    assert ids(r) == ["part_count", "shop_floor"] and r["suggestions"][1]["action"]["route"] == "/designs/7/shop-floor"


def test_being_made_says_wait_and_never_stuck():
    r = nextsteps.suggest(D(status="GENERATING"), R, idle_s=9999)
    assert ids(r) == ["wait"] and r["stuck"] is False


def test_failed_design_shows_the_server_error():
    r = nextsteps.suggest(D(status="FAILED", error={"code": "X_1", "message": "boom", "hint": "retry"}), R)
    assert ids(r) == ["failed"] and "X_1: boom retry" in r["suggestions"][0]["why"]


def test_stuck_only_after_the_rule_threshold_and_names_the_top_step():
    assert nextsteps.suggest(D(), R, idle_s=119)["stuck"] is False
    r = nextsteps.suggest(D(), R, idle_s=120)
    assert r["stuck"] is True and "Download the production pack" in r["stuck_message"]


def test_list_is_capped_and_deterministic():
    d = D(findings=[{"status": "FAIL"}, {"status": "WARN"}], state="RELEASED")
    a, b = nextsteps.suggest(d, NS(**{**R.__dict__, "max_suggestions_count": 2})), nextsteps.suggest(d, NS(**{**R.__dict__, "max_suggestions_count": 2}))
    assert a == b and len(a["suggestions"]) == 2


def test_missing_rule_fails_loudly():
    with pytest.raises(RemainingError) as e:
        nextsteps.suggest(D(), None)
    assert e.value.code == "NEXT_STEPS_RULE_MISSING"
