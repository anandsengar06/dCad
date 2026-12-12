"""Snap-fit hatch cover retention (rule JNT-SNP-001): in-plane cantilever beams in a flat printed cover plate, barbs into grooves in
the solid printed frame. Selectable per placement (retention screws | snap | auto) with a design default. New designs default to 'auto' (snap-fit where the check passes, else screws); a direct
generator placement without a default keeps 'screws'."""
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.export.documents import RATIONALE
from dronecad.generate.components import Placement, with_default_retention
from dronecad.generate.design import build_print_design
from dronecad.generate.model import GenerationError
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
OPTS = PrintOptions("bambu_h2s", "petg")
ESC = {"component_id": "esc_30a", "label": "ESC", "span_frac": 0.15, "chord_frac": 0.5, "retention": "auto"}
STROBE = {"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.3, "chord_frac": 0.45, "retention": "snap"}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def snap(rs, wing):
    # ESC first: the strobe's cable channel toward the root then runs through the ESC frame after it exists
    return build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", components=[ESC, STROBE])


def _snap_rule(rs):
    return next(j for j in rs.joints.joint_types if j.joint_type == "snap_fit" and j.applies_to == "component_hatch")


def _tmp_rules(tmp_path_factory, name, old, new):
    tmp = tmp_path_factory.mktemp(name)
    shutil.copytree(CONFIG, tmp / "config")
    f = tmp / "config" / "rules" / "joints.yaml"
    txt = f.read_text()
    assert old in txt
    f.write_text(txt.replace(old, new))
    return load_ruleset(tmp / "config" / "rules", CONFIG / "schemas")


# ------------------------------------------------------------------ rule + input parsing (cheap)
def test_snap_rule_is_loaded_and_typed(rs):
    j = _snap_rule(rs)
    p = j.typed_parameters()
    assert j.rule_id == "JNT-SNP-001" and p.beam_count in (2, 4)
    lim = {m.material: m.allowable_strain_pct for m in p.material_limits}
    assert lim["pla"] < lim["petg"]                                   # PLA is the more brittle print material
    assert rs.component("esc_30a").rule_id == "CMP-ESC-001" and "wing" in rs.component("esc_30a").installable_in_sections


def test_snap_material_limit_must_name_a_known_material(texts):
    texts["joints.yaml"] = texts["joints.yaml"].replace("{material: pla, allowable_strain_pct", "{material: unobtainium, allowable_strain_pct")
    rs2, issues = validate_texts(texts, CONFIG / "schemas")
    errs = [i for i in issues if i.severity == "ERROR"]
    assert rs2 is None and any("material_limits" in e.path and "unobtainium" in e.message for e in errs)


def test_retention_parsing_default_and_rejection():
    ps = Placement.parse([{"component_id": "a"}, {"component_id": "b", "retention": "SNAP"}])
    assert [p.retention for p in ps] == ["screws", "snap"]                    # default unchanged: screws
    assert [p.retention for p in Placement.parse([{"component_id": "a"}], "auto")] == ["auto"]
    assert with_default_retention([{"component_id": "a"}, {"component_id": "b", "retention": "screws"}], "snap") == [
        {"component_id": "a", "retention": "snap"}, {"component_id": "b", "retention": "screws"}]
    for bad in ({"component_id": "a", "retention": "glue"},):
        with pytest.raises(GenerationError) as e:
            Placement.parse([bad])
        assert e.value.code == "COMPONENT_BAD_RETENTION" and "snap" in e.value.hint
    with pytest.raises(GenerationError):
        Placement.parse([{"component_id": "a"}], "velcro")


def test_api_rejects_unknown_retention_values(tmp_path):
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=CONFIG, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "S"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as fh:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    base = {"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "a"}
    r1 = c.post(f"/api/uploads/{u['id']}/designs", json={**base, "default_retention": "glue"})
    assert r1.status_code == 422
    r2 = c.post(f"/api/uploads/{u['id']}/designs", json={**base, "components": [{**STROBE, "retention": "glue"}]})
    assert r2.status_code == 422 and "retention" in r2.text and "snap" in r2.text



def test_new_designs_default_to_snap_fit_where_it_passes_and_screws_stay_selectable():
    from dronecad.app.main import DesignIn, _with_retention
    from dronecad.generate.components import DEFAULT_RETENTION
    from dronecad.variants.propagation import DEFAULTS
    assert DEFAULT_RETENTION == "auto" and DesignIn(created_by="a").default_retention == "auto" and DEFAULTS["default_retention"] == "auto"
    assert _with_retention([{"component_id": "a"}, {"component_id": "b", "retention": "screws"}], None) == [
        {"component_id": "a", "retention": "auto"}, {"component_id": "b", "retention": "screws"}]
    assert _with_retention([{"component_id": "a"}], "screws") == [{"component_id": "a", "retention": "screws"}]

# ------------------------------------------------------------------ the snap design
def test_snap_covers_have_beams_barbs_grooves_traced_to_the_rule(snap, rs):
    j = _snap_rule(rs)
    parts = {p.part_no: p for p in snap.parts}
    for cover_no in ("WNG-001-HCHOTH01", "WNG-001-HCHSTR01"):                   # ESC cover plate and strobe cover plate
        cov = parts[cover_no]
        beams = [f for f in cov.features if f.kind == "snap_beam"]
        barbs = [f for f in cov.features if f.kind == "snap_barb"]
        assert len(beams) == len(barbs) == j.typed_parameters().beam_count
        assert all(f.rule_id == j.rule_id and f.rule_id in rs.rule_index for f in beams + barbs)
        for f in beams:
            assert f.params["strain_pct"] <= f.params["allowable_strain_pct"]
            t, y, L = f.params["thickness_mm"], f.params["deflection_mm"], f.params["length_mm"]
            assert f.params["strain_pct"] == pytest.approx(100 * 1.5 * t * y / L ** 2, rel=1e-3)
        ret = next(f for f in cov.features if f.kind == "hatch_retention")
        assert ret.params["mode"] == "snap" and ret.rule_id == j.rule_id
    host = parts["WNG-001-S01"]
    assert sum(1 for f in host.features if f.kind == "snap_groove") == 4
    assert all(f.rule_id in rs.rule_index for p in snap.parts for f in p.features)


def test_snap_findings_pass_with_strain_and_auto_reason(snap):
    rets = [f for f in snap.findings if f.check == "component.hatch_retention"]
    assert len(rets) == 2 and all(f.status == "PASS" and f.rule_id == "JNT-SNP-001" for f in rets)
    esc = next(f for f in rets if "'ESC'" in f.message)
    assert "auto" in esc.message and "chose snap-fit" in esc.message and "allowable" in esc.message and "2 in-plane cantilever beams" in esc.message
    assert "estimate" in esc.message and "No retention screws" in esc.message
    assert snap.summary["findings"]["FAIL"] == 0
    inter = next(f for f in snap.findings if f.check == "geometry.interference")
    assert inter.status == "PASS"
    summ = {c["label"]: c for c in snap.summary["components"]}
    assert summ["ESC"]["retention"] == "snap" and summ["ESC"]["retention_requested"] == "auto"
    assert summ["Wing strobe"]["retention"] == "snap" and "JNT-SNP-001" in summ["Wing strobe"]["retention_reason"]


def test_no_retention_screws_parts_valid_and_masses(snap, rs):
    assert not any(p.part_no.endswith("-RSC") for p in snap.parts)
    assert not any(f.kind == "hatch_frame" and f.params.get("mode") != "snap" for p in snap.parts for f in p.features)
    for p in snap.parts:
        assert p.shape.isValid(), p.part_no
        assert p.mass_kg is not None and p.mass_kg > 0, p.part_no
    parts = {p.part_no: p for p in snap.parts}
    cov = parts["WNG-001-HCHOTH01"]
    dens = rs.material("petg").density_kg_m3
    assert cov.mass_kg == pytest.approx(cov.shape.Volume() * 1e-9 * dens, rel=0.25)   # print mass from the real (slotted) plate volume
    assert parts["WNG-001-OTH01-SCR"].qty == 2                 # the ESC's own mounting screws stay


def test_barbs_reach_past_the_opening_by_the_undercut(snap, rs):
    p = _snap_rule(rs).typed_parameters()
    env = next(c for c in snap.summary["components"] if c["label"] == "Wing strobe")["envelope_mm"]
    cb = next(x for x in snap.parts if x.part_no == "WNG-001-HCHSTR01").shape.BoundingBox()
    open_y = env[1][1] - env[0][1]
    assert cb.ylen == pytest.approx(open_y + 2 * p.undercut_depth_mm, abs=0.1)        # barbs overlap the frame wall on both long edges
    assert cb.xlen == pytest.approx((env[1][0] - env[0][0]) - 2 * p.fit_clearance_mm, abs=0.1)        # OCC boxes of curved faces are slightly loose


def test_snap_rationale_in_documents():
    for k in ("snap_beam", "snap_barb", "snap_groove"):
        assert k in RATIONALE and len(RATIONALE[k]) > 40


# ------------------------------------------------------------------ rule-driven refusal / fallback
@pytest.fixture(scope="module")
def stiff_rs(tmp_path_factory):
    """PETG allowable strain lowered so the 8 mm beam (1.69 % strain) is no longer allowed."""
    return _tmp_rules(tmp_path_factory, "stiff", "{material: petg, allowable_strain_pct: 2.5", "{material: petg, allowable_strain_pct: 1.0")


def test_snap_refused_when_strain_exceeds_allowable(stiff_rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], stiff_rs, OPTS, "WNG-001", "wing", components=[STROBE])
    assert e.value.code == "SNAP_FIT_STRAIN_EXCEEDED" and "allowable 1 %" in e.value.message and "JNT-SNP-001" in e.value.message
    assert "Lengthen the beam" in e.value.hint


def test_auto_falls_back_to_unchanged_screws_with_the_reason(stiff_rs, wing):
    r = build_print_design(wing[0], wing[1], stiff_rs, OPTS, "WNG-001", "wing", components=[{**STROBE, "span_frac": 0.22, "retention": "auto"}])   # 0.22: where test_components proves the screw hatch clean
    ret = next(f for f in r.findings if f.check == "component.hatch_retention")
    assert ret.status == "PASS" and "4 x m2_socket_8" in ret.message and "auto' chose screws" in ret.message and "SNAP_FIT_STRAIN_EXCEEDED" in ret.message
    assert any(p.part_no.endswith("-RSC") and p.qty == 4 for p in r.parts)
    assert not any(f.kind.startswith("snap_") for p in r.parts for f in p.features)
    assert r.summary["components"][0]["retention"] == "screws" and r.summary["findings"]["FAIL"] == 0


def test_positive_clamp_flag_refuses_snap(tmp_path_factory, wing):
    rs2 = _tmp_rules(tmp_path_factory, "clamp", "positive_clamp_component_types: [battery]", "positive_clamp_component_types: [battery, strobe_light]")
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs2, OPTS, "WNG-001", "wing", components=[STROBE])
    assert e.value.code == "SNAP_FIT_CLAMP_REQUIRED" and "screws" in e.value.hint
