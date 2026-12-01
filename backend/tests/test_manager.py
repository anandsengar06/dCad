import json

import pytest

from dronecad.rules import RuleSetManager, RuleValidationError
from dronecad.rules.manager import ApprovalError

from conftest import CONFIG


@pytest.fixture()
def mgr(rules_copy, tmp_path, schema_dir):
    return RuleSetManager(rules_copy, schema_dir, tmp_path / "state")


def edit(mgr, rel, old, new):
    return mgr.active.texts[rel].replace(old, new)


def test_invalid_edit_refused_active_unchanged(mgr):
    before = mgr.active.ruleset_id
    bad = edit(mgr, "materials.yaml", "density_kg_m3: 1550", "density_kg_m3: -5")
    issues = mgr.validate_edit("materials.yaml", bad)
    assert any(i.path == "materials[0].density_kg_m3" for i in issues)
    with pytest.raises(RuleValidationError) as ei:
        mgr.propose("materials.yaml", bad, author="alice")
    assert "materials[0].density_kg_m3" in str(ei.value)
    assert mgr.active.ruleset_id == before
    assert mgr.audit()[-1]["event"] == "rejected"


def test_full_lifecycle_propose_approve_activate(mgr, rules_copy):
    old_id = mgr.active.ruleset_id
    new_text = edit(mgr, "structure.yaml", "rib_spacing_mm: 80", "rib_spacing_mm: 70")
    p = mgr.propose("structure.yaml", new_text, author="alice", note="tighter ribs")
    prev = p.preview()
    assert prev["candidate_ruleset_id"] != old_id
    ch = prev["rule_changes"]
    assert len(ch) == 1 and ch[0]["rule_id"] == "STR-RIB-001" and ch[0]["kind"] == "changed"
    assert ch[0]["fields"]["rib_spacing_mm"] == {"old": 80, "new": 70}
    assert "-    rib_spacing_mm: 80" in p.text_diff and "+    rib_spacing_mm: 70" in p.text_diff

    with pytest.raises(ApprovalError):                    # not approved yet
        mgr.activate(p.proposal_id)
    with pytest.raises(ApprovalError):                    # author cannot self-approve
        mgr.approve(p.proposal_id, "alice")
    assert mgr.active.ruleset_id == old_id                # still nothing changed

    mgr.approve(p.proposal_id, "bob")
    rs = mgr.activate(p.proposal_id)
    assert rs.ruleset_id == prev["candidate_ruleset_id"] == mgr.active.ruleset_id
    assert "rib_spacing_mm: 70" in (rules_copy / "structure.yaml").read_text()
    events = [e["event"] for e in mgr.audit()]
    assert events[-3:] == ["proposed", "approved", "activated"]
    act = mgr.audit()[-1]
    assert act["author"] == "alice" and act["approver"] == "bob" and act["ts"]


def test_old_ruleset_can_be_reproduced_from_snapshot(mgr):
    old_id = mgr.active.ruleset_id
    p = mgr.propose("structure.yaml", edit(mgr, "structure.yaml", "rib_spacing_mm: 80", "rib_spacing_mm: 70"), "alice")
    mgr.approve(p.proposal_id, "bob"); mgr.activate(p.proposal_id)
    old = mgr.get_snapshot(old_id)
    assert old.structure.rib_rules[0].rib_spacing_mm == 80
    assert mgr.active.structure.rib_rules[0].rib_spacing_mm == 70


def test_stale_proposal_cannot_activate(mgr):
    a = mgr.propose("structure.yaml", edit(mgr, "structure.yaml", "rib_spacing_mm: 80", "rib_spacing_mm: 70"), "alice")
    b = mgr.propose("mass_budget.yaml", edit(mgr, "mass_budget.yaml", "max_mass_g: 1200", "max_mass_g: 1100"), "carol")
    mgr.approve(a.proposal_id, "bob"); mgr.approve(b.proposal_id, "bob")
    mgr.activate(a.proposal_id)
    with pytest.raises(ApprovalError, match="stale"):
        mgr.activate(b.proposal_id)


def test_cross_file_edit_that_breaks_another_file_is_refused(mgr):
    # removing a material still referenced by structure.yaml must be refused
    text = mgr.active.texts["materials.yaml"]
    start = text.index("  - rule_id: MAT-CFRP-UD")
    end = text.index("  - rule_id: MAT-GFRP-FAB")
    with pytest.raises(RuleValidationError) as ei:
        mgr.propose("materials.yaml", text[:start] + text[end:], "alice")
    assert "cfrp_ud_prepreg" in str(ei.value)


def test_startup_with_invalid_files_falls_back_to_last_valid(rules_copy, tmp_path, schema_dir):
    state = tmp_path / "state"
    m1 = RuleSetManager(rules_copy, schema_dir, state)
    good_id = m1.active.ruleset_id
    (rules_copy / "materials.yaml").write_text("materials: [broken")          # corrupt on disk
    m2 = RuleSetManager(rules_copy, schema_dir, state)
    assert m2.active.ruleset_id == good_id                                   # last valid kept
    assert any(i.file == "materials.yaml" for i in m2.startup_issues)        # exact error is surfaced
    assert [e["event"] for e in m2.audit()][-2:] == ["startup_invalid", "startup_fallback"]


def test_startup_invalid_without_history_refuses(rules_copy, tmp_path, schema_dir):
    (rules_copy / "materials.yaml").write_text("not: valid")
    with pytest.raises(RuleValidationError):
        RuleSetManager(rules_copy, schema_dir, tmp_path / "fresh")
