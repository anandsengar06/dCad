import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("impact")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "I"}).json()["id"]
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("f.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"}).json()
    assert c.get(f"/api/designs/{d['id']}").json()["status"] == "READY"
    c.did = d["id"]
    c.mgr = c.app.state.rules
    return c


def preview(api, rel, old, new):
    text = api.mgr.active.texts[rel].replace(old, new)
    return api.post("/api/rules/preview", json={"file": rel, "yaml_text": text}).json()


def test_material_change_lists_every_part_made_of_it_with_a_mass_estimate(api):
    r = preview(api, "materials.yaml", "density_kg_m3: 1240", "density_kg_m3: 1364")          # PLA +10%
    assert r["valid"] and [c["rule_id"] for c in r["rule_changes"]] == ["MAT-PLA"]
    imp = r["affected_parts"]
    assert imp["method"] == "trace" and imp["designs_checked"] == 1 and len(imp["designs_affected"]) == 1
    d = imp["designs_affected"][0]
    pla_parts = [p for p in d["affected_parts"]]
    assert {p["part_no"] for p in pla_parts} == {"FUS-001-S01", "FUS-001-S02"}
    for p in pla_parts:
        assert p["mass_g_after_estimate"] == pytest.approx(p["mass_g_before"] * 1.1, rel=1e-3)
        assert p["rules"][0]["rule_id"] == "MAT-PLA" and "density_kg_m3" in p["rules"][0]["fields"]
    assert d["mass_delta_g_estimate"] > 0 and d["needs_regeneration"]


def test_joint_rule_change_hits_only_parts_with_that_feature(api):
    r = preview(api, "joints.yaml", "tongue_width_mm: 4", "tongue_width_mm: 5")
    d = r["affected_parts"]["designs_affected"][0]
    assert {p["part_no"] for p in d["affected_parts"]} == {"FUS-001-S01", "FUS-001-S02"}              # tongue on S01, groove on S02
    assert all(any(x["rule_id"] == "JNT-SS-001" for x in p["rules"]) for p in d["affected_parts"])


def test_design_level_rule_change_is_reported_without_blaming_parts(api):
    r = preview(api, "mass_budget.yaml", "max_mass_g: 1400", "max_mass_g: 100")                     # fuselage budget rule
    d = r["affected_parts"]["designs_affected"][0]
    assert d["affected_parts"] == [] and d["design_level_rules"] == [{"rule_id": "MSB-SEC-002", "change": "changed"}]


def test_unrelated_rule_change_affects_nothing(api):
    r = preview(api, "structure.yaml", "max_tip_deflection_pct_semispan: 15", "max_tip_deflection_pct_semispan: 12")
    assert r["valid"] and r["affected_parts"]["designs_affected"] == []


def test_invalid_edit_returns_exact_issues_and_no_impact(api):
    r = preview(api, "materials.yaml", "density_kg_m3: 1240", "density_kg_m3: -5")
    assert not r["valid"] and r["affected_parts"] is None
    assert any(i["path"].endswith("density_kg_m3") for i in r["issues"])


def test_removing_a_used_rule_is_flagged_as_breaking_if_the_set_is_still_valid(api):
    # removing an unused-by-others edge-distance rule keeps the set valid but is a removal in the diff
    text = api.mgr.active.texts["joints.yaml"]
    start = text.index("  - {rule_id: JNT-ED-001")
    end = text.index("\n", start) + 1
    r = api.post("/api/rules/preview", json={"file": "joints.yaml", "yaml_text": text[:start] + text[end:]}).json()
    assert r["valid"] and r["rule_changes"][0]["kind"] == "removed" and r["affected_parts"]["designs_affected"] == []


def test_preview_changes_nothing_and_propose_carries_the_same_impact(api):
    before = api.mgr.active.ruleset_id
    n_audit = len(api.mgr.audit())
    preview(api, "materials.yaml", "density_kg_m3: 1240", "density_kg_m3: 1300")
    assert api.mgr.active.ruleset_id == before and len(api.mgr.audit()) == n_audit               # pure
    text = api.mgr.active.texts["materials.yaml"].replace("density_kg_m3: 1240", "density_kg_m3: 1300")
    p = api.mgr.propose("materials.yaml", text, "alice")
    assert p.preview()["affected_parts"]["designs_affected"][0]["design_id"] == api.did
