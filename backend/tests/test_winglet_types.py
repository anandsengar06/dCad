"""The owner's winglet types (Winglet types page, docs/WINGLETS.md): added and edited by one person through the rule-value flow
(source required, validated exactly like the loader, version bump, RVC change record, audit). Each type gets its own rule id
WGL-OWN-nnn; a type that fails validation is never written, never offered and never used. Light (no CAD generation)."""
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.generate import wingtip as wt
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset, validate_texts

from dronecad.rules.winglets_model import PARAMS

from conftest import CONFIG, ROOT

TALL = {"id": "tall_blend", "label": "Tall blend", "description": "Taller blended winglet for the long-range wing.", "shape": "blended",
        "params": {"height_pct_semispan": 15, "cant_deg": 10, "sweep_deg": 30, "tip_chord_pct": 35, "toe_out_deg": 1.5, "blend_radius_height_pct": 35}}
SRC = "Drawing WL-12 rev B, 2026-11-30 (placeholder test values)"


@pytest.fixture()
def app(tmp_path):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    return TestClient(create_app(st)), tmp_path / "config" / "rules" / "winglets.yaml"


def _body(t=None, source=SRC, **kw):
    return {"type": {**TALL, **(t or {})}, "source": source, "reason": "longer range", "name": "Owner", **kw}


def _ids(c):
    return [t["id"] for t in c.get("/api/winglets/types").json()["types"]]


def test_page_lists_types_and_the_form_with_ranges(app):
    c, _ = app
    p = c.get("/api/rules/values/winglet-types").json()
    assert [t["id"] for t in p["types"]] == ["plain", "blended", "raked"] and p["recommended"] == "blended"
    f = p["form"]
    assert f["ranges_rule_id"] == "WGL-RNG-001" and f["shapes"]["blended"]["optional"] == ["lower_fin_height_pct_semispan", "lower_fin_cant_deg"]
    assert f["params"]["height_pct_semispan"] == {"words": "height (% of half-span)", "unit": f["params"]["height_pct_semispan"]["unit"], "min": 2, "max": 30}
    assert f["params"]["cant_deg"]["min"] == -20 and f["params"]["cant_deg"]["max"] == 60


def test_add_validates_writes_one_rule_and_offers_the_type(app):
    c, f = app
    before = f.read_text()
    pv = c.post("/api/rules/values/winglet-types/preview", json=_body())
    assert pv.status_code == 200 and pv.json()["valid"], pv.json()["issues"]
    assert pv.json()["type"]["rule_id"] == "WGL-OWN-001" and f.read_text() == before, "a preview stores nothing"
    r = c.post("/api/rules/values/winglet-types", json=_body())
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["change_id"].startswith("RVC-") and out["type"]["rule_id"] == "WGL-OWN-001" and out["type"]["version"] == 1
    assert out["file_version"] != "0.1.0" and "airworthiness" in out["disclaimer"]
    text = f.read_text()
    assert "rule_id: WGL-OWN-001" in text and "id: tall_blend" in text and SRC in text and "# PLACEHOLDER" in text
    mid = lambda t: t[t.index("\nselection:"):t.index("\nowner_types:")]
    assert mid(text) == mid(before), "built-in tips and every other rule untouched"
    assert "value_confirmations:" in text and 'rule: "WGL-OWN-001"' in text           # each value with its source, as on the Rule values page
    T = {t["id"]: t for t in c.get("/api/winglets/types").json()["types"]}
    assert T["tall_blend"]["owner_type"] and T["tall_blend"]["rule_id"] == "WGL-OWN-001" and T["tall_blend"]["source"] == SRC
    assert T["tall_blend"]["params"]["height_pct_semispan"] == 15 and not T["tall_blend"]["recommended"]
    a = c.get("/api/audit", params={"action": "rule_values.winglet_type_added"})
    if a.status_code == 200:
        assert out["change_id"] in a.text
    # a second type takes the next rule id; the same id twice is refused
    r = c.post("/api/rules/values/winglet-types", json=_body({"id": "short_rake", "label": "Short rake", "shape": "raked",
                                                               "params": {"span_extension_pct_semispan": 4, "sweep_deg": 45, "tip_chord_pct": 40}}))
    assert r.status_code == 200 and r.json()["type"]["rule_id"] == "WGL-OWN-002"
    r = c.post("/api/rules/values/winglet-types", json=_body())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WINGLET_TYPE_EXISTS"


def test_edit_bumps_the_type_version_and_builtins_are_refused(app):
    c, f = app
    assert c.post("/api/rules/values/winglet-types", json=_body()).status_code == 200
    r = c.put("/api/rules/values/winglet-types/tall_blend", json=_body({"params": {**TALL["params"], "cant_deg": 20}}))
    assert r.status_code == 200, r.text
    assert r.json()["type"]["version"] == 2 and r.json()["type"]["rule_id"] == "WGL-OWN-001"
    T = {t["id"]: t for t in c.get("/api/winglets/types").json()["types"]}
    assert T["tall_blend"]["params"]["cant_deg"] == 20 and T["tall_blend"]["version"] == 2
    r = c.put("/api/rules/values/winglet-types/blended", json=_body({"id": "blended"}))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WINGLET_TYPE_BUILTIN"
    r = c.put("/api/rules/values/winglet-types/ghost", json=_body({"id": "ghost"}))
    assert r.status_code == 404 and r.json()["detail"]["code"] == "WINGLET_TYPE_UNKNOWN"


@pytest.mark.parametrize("change,code_or_text", [
    ({"params": {**TALL["params"], "height_pct_semispan": 50}}, "height_pct_semispan"),          # outside WGL-RNG-001 (2..30)
    ({"params": {k: v for k, v in TALL["params"].items() if k != "sweep_deg"}}, "sweep_deg"),    # a parameter the shape needs is missing
    ({"params": {**TALL["params"], "cap_length_pct_chord": 10}}, "cap_length_pct_chord"),       # a parameter the shape cannot use
    ({"params": {**TALL["params"], "tip_chord_pct": 0}}, "tip_chord_pct"),                       # below the range
    ({"params": {**TALL["params"], "wobble_deg": 3}}, "WINGLET_PARAM_UNKNOWN"),
    ({"id": "Tall Blend"}, "WINGLET_TYPE_ID_INVALID"),
    ({"id": "step"}, "WINGLET_TYPE_ID_RESERVED"),
])
def test_an_invalid_type_is_never_written_or_offered(app, change, code_or_text):
    c, f = app
    before = f.read_text()
    pv = c.post("/api/rules/values/winglet-types/preview", json=_body(change)).json()
    said = lambda x: code_or_text in str(x) or PARAMS.get(code_or_text, "@@") in str(x)        # named by its field or its plain words
    assert pv["valid"] is False and said(pv["issues"])
    r = c.post("/api/rules/values/winglet-types", json=_body(change))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "WINGLET_TYPE_INVALID" and said(r.json()["detail"])
    assert f.read_text() == before and _ids(c) == ["plain", "blended", "raked"]


def test_source_is_required(app):
    c, f = app
    before = f.read_text()
    r = c.post("/api/rules/values/winglet-types", json=_body(source="x"))
    assert r.status_code == 422 and "RULE_VALUE_SOURCE_MISSING" in str(r.json()["detail"]) and f.read_text() == before


def test_hand_edited_invalid_owner_type_makes_the_file_invalid(texts, schema_dir):
    """The loader is the authority: one bad owner type and the whole file does not load (its types are never offered)."""
    bad = texts["winglets.yaml"].replace("owner_types: []", "\n".join([
        "owner_types:",
        "  - rule_id: WGL-OWN-001", "    version: 1", "    description: \"A winglet that is too tall\"", "    id: too_tall", "    label: \"Too tall\"",
        "    shape: blended", "    height_pct_semispan: 45", "    cant_deg: 10", "    sweep_deg: 30", "    tip_chord_pct: 35",
        "    toe_out_deg: 1", "    blend_radius_height_pct: 35", "    source: \"hand edit\""]))
    assert bad != texts["winglets.yaml"]
    rs_, issues = validate_texts({**texts, "winglets.yaml": bad}, schema_dir)
    assert rs_ is None and any(i.file == "winglets.yaml" and PARAMS["height_pct_semispan"] in i.message for i in issues)
    bad2 = bad.replace("height_pct_semispan: 45", "height_pct_semispan: 15").replace("rule_id: WGL-OWN-001", "rule_id: WGL-BLD-001")
    rs_, issues = validate_texts({**texts, "winglets.yaml": bad2}, schema_dir)
    assert rs_ is None and any(i.file == "winglets.yaml" for i in issues)          # duplicate rule id / wrong owner prefix
    good = bad.replace("height_pct_semispan: 45", "height_pct_semispan: 15")
    rs_, issues = validate_texts({**texts, "winglets.yaml": good}, schema_dir)
    assert rs_ is not None and rs_.winglets.type("too_tall").rule_id == "WGL-OWN-001"
    t = dict(texts)
    del t["winglets.yaml"]
    rs_, issues = validate_texts(t, schema_dir)
    assert rs_ is not None and rs_.winglets is None
    with pytest.raises(GenerationError) as e:
        wt.resolve_spec(rs_, {"type_id": "blended"})
    assert e.value.code == "WINGLET_RULES_MISSING" and e.value.hint


def test_an_owner_type_is_generated_like_a_builtin(app):
    c, f = app
    assert c.post("/api/rules/values/winglet-types", json=_body()).status_code == 200
    rs = load_ruleset(f.parent, f.parent.parent / "schemas")
    spec = wt.resolve_spec(rs, {"type_id": "tall_blend"})
    assert spec.owner_type and spec.rule_id == "WGL-OWN-001" and spec.shape == "blended"
    mesh = load_cad(ROOT / "samples" / "cad" / "wing_rough.step").mesh
    tg = wt.build_tip(mesh, spec, rs.winglets)
    assert tg.solid.isValid() and tg.extents["height_mm"] == pytest.approx(0.15 * tg.extents["semispan_mm"], rel=0.01)
    f2 = wt.params_check(spec, rs.winglets)
    assert f2.status == "PASS" and f2.rule_id == "WGL-OWN-001"
