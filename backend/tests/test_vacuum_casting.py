"""Vacuum casting rules (vacuum_casting.yaml, docs/VACUUM_CASTING.md WP-V1, test 1).

The shipped placeholder file validates and is traceable; the technique, PU materials and process it needs exist; bad ids, ratios,
missing Shore entries and other cross-file mistakes are rejected with the field and the rule id; a rule set without the file still
loads (with a warning) and the feature answers VACUUM_CASTING_RULES_MISSING instead of using a silent default."""
import pytest

from dronecad.rules import load_ruleset, validate_texts
from dronecad.rules.cr_common import CrRuleError, require_rules

from conftest import CONFIG

F = "vacuum_casting.yaml"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def _issues(texts, schema_dir, fname, old, new):
    t = dict(texts)
    assert old in t[fname], old
    t[fname] = t[fname].replace(old, new, 1)
    r, issues = validate_texts(t, schema_dir)
    return r, [i for i in issues if i.severity == "ERROR"]


def test_shipped_file_validates_placeholder_and_traceable(rs):
    v = rs.vacuum_casting
    assert v is not None and F in rs.placeholder_files
    ids = sorted(r.rule_id for r in rs.rule_index.values() if r.file == F)
    assert ids == sorted(["VCS-WSP-001", "VCS-SPL-001", "VCS-SIL-PT30", "VCS-SIL-PT40", "VCS-RES-ABS", "VCS-RES-PP", "VCS-RES-60A",
                          "VCS-MLD-001", "VCS-GAT-001", "VCS-UND-001", "VCS-PRT-001"])
    assert rs.trace("VCS-UND-001").path == "undercut"
    assert v.workshop.chamber_inner_mm == [400, 400, 450] and v.workshop.chamber_headroom_mm == 80
    assert v.silicone(v.default_silicone).hardness_shore_a == 30 and v.resin(v.default_resin).material == "pu_abs_like"
    assert v.undercut.depth_for(30) == 4 and v.undercut.depth_for(40) == 3 and v.undercut.depth_for(50) is None
    assert v.split.default_joint == "tongue_pins" and v.mould.default_method == "cut"


def test_technique_materials_and_process_exist(rs):
    t = rs.techniques.technique("vacuum_cast_silicone")
    assert t is not None and t.rule_id == "TEC-VCS-001" and t.process_family == "vacuum_cast"
    assert t.generator_method == "definition_only" and t.volume_max_per_month_count == 50
    mats = {m.id: m for m in rs.materials.materials}
    for rid in ("pu_abs_like", "pu_pp_like", "pu_rubber_60a"):
        assert mats[rid].processes == ["vacuum_cast"] and mats[rid].family == "polymer"
    assert rs.process("vacuum_cast").rule_id == "PRC-VCS-001"


@pytest.mark.parametrize("old,new,path,words,rule", [
    ("master_printers: [bambu_h2s, bambu_a1]", "master_printers: [bambu_h2s, nope_printer]", "workshop.master_printers[1]",
     "not defined in printers.yaml", "VCS-WSP-001"),
    ("tongue_joint: ss_tongue_groove", "tongue_joint: no_such_joint", "split.tongue_joint", "not defined in joints.yaml", "VCS-SPL-001"),
    ("    material: pu_abs_like\n", "    material: unobtainium\n", "resins[0].material", "not defined in materials.yaml", "VCS-RES-ABS"),
    ("    hardness_shore_a: 40\n", "    hardness_shore_a: 50\n", "silicones[1].hardness_shore_a", "no entry in undercut.max_undercut_depth",
     "VCS-SIL-PT40"),
])
def test_crossref_mistakes_name_field_and_rule(texts, schema_dir, old, new, path, words, rule):
    r, errs = _issues(texts, schema_dir, F, old, new)
    assert r is None
    assert any(i.file == F and i.path == path and words in i.message and i.rule_id == rule for i in errs), errs


@pytest.mark.parametrize("old,new,path,rule", [
    ("mix_b_per_a_by_weight_ratio: 0.1\n", "mix_b_per_a_by_weight_ratio: 0\n", "silicones[0].mix_b_per_a_by_weight_ratio", "VCS-SIL-PT30"),
    ("mix_b_per_a_by_weight_ratio: 1.0\n", "mix_b_per_a_by_weight_ratio: -1\n", "resins[0].mix_b_per_a_by_weight_ratio", "VCS-RES-ABS"),
    ("default_joint: tongue_pins", "default_joint: glue_only", "split.default_joint", "VCS-SPL-001"),
    ("  chamber_headroom_mm: 80\n", "  chamber_headroom_mm: 80\n  chamber_volume: 72\n", "workshop", "VCS-WSP-001"),
])
def test_schema_rejects_bad_values_with_field_and_rule(texts, schema_dir, old, new, path, rule):
    r, errs = _issues(texts, schema_dir, F, old, new)
    assert r is None
    assert any(i.file == F and i.path == path and i.rule_id == rule for i in errs), errs


@pytest.mark.parametrize("old,new,words", [
    ("default_resin: pu_abs_like", "default_resin: pu_nothing", "default_resin 'pu_nothing' is not one of the resins"),
    ("    min_wall_mm: 1.0\n    max_wall_mm: 8\n", "    min_wall_mm: 9.0\n    max_wall_mm: 8\n", "min_wall_mm must be <= max_wall_mm"),
    ("  chamber_headroom_mm: 80\n", "  chamber_headroom_mm: 450\n", "chamber_headroom_mm must be smaller"),
    ("    - {hardness_shore_a: 40, max_depth_mm: 3}\n", "    - {hardness_shore_a: 30, max_depth_mm: 3}\n", "same hardness_shore_a more than once"),
])
def test_model_rules(texts, schema_dir, old, new, words):
    r, errs = _issues(texts, schema_dir, F, old, new)
    assert r is None and any(i.file == F and words in i.message for i in errs), errs


def test_resin_material_must_allow_vacuum_cast(texts, schema_dir):
    t = dict(texts)
    block = t["materials.yaml"].split("    id: pu_pp_like\n", 1)
    block[1] = block[1].replace("processes: [vacuum_cast]", "processes: [print]", 1)
    t["materials.yaml"] = "    id: pu_pp_like\n".join(block)
    r, issues = validate_texts(t, schema_dir)
    assert r is None and any(i.file == F and i.path == "resins[1].material" and "does not list process 'vacuum_cast'" in i.message
                             for i in issues)


def test_missing_file_warns_and_feature_refuses(texts, schema_dir):
    t = dict(texts)
    del t[F]
    r, issues = validate_texts(t, schema_dir)
    assert r is not None and r.vacuum_casting is None
    assert any(i.file == F and i.severity == "WARNING" and "VCS-* rules" in i.message for i in issues)
    with pytest.raises(CrRuleError) as e:
        require_rules(r, "vacuum_casting")
    assert e.value.code == "VACUUM_CASTING_RULES_MISSING"
