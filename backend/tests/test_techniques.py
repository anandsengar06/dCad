"""Manufacturing technique catalogue + selector (techniques.yaml, docs/TECHNIQUES.md) and the epp.yaml rule file. Fast tests:
rule validation, hand-checked suitability verdicts, the DFM envelope check through the existing feasibility code, API round trips,
choice storage and determinism. The heavy EPP generation test is tests/test_epp_design.py."""
import json
import shutil

import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.rules import load_ruleset
from dronecad.rules.loader import validate_texts
from dronecad.techniques import TechniqueError
from dronecad.techniques.catalogue import evaluate

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def verdicts(rs, vpm, part_class=None, part=None):
    return {t["id"]: t["verdict"] for t in evaluate(rs, volume_per_month=vpm, part_class=part_class, part=part)["techniques"]}


def part_in(dims, no="P1"):
    from dronecad.dfm.geometry import analyse
    from dronecad.dfm.plan import PartIn
    m = trimesh.creation.box(dims)
    m.apply_translation([d / 2 for d in dims])
    return PartIn(no, "box", 1, "epp_30", None, analyse(m, "auto", [1.0]).to_dict(), float(m.volume) / 1000, None, "")


# ---------------------------------------------------------------- rules
def test_rule_files_valid_counted_and_placeholder(rs):
    assert rs.techniques is not None and rs.epp is not None
    assert {"techniques.yaml", "epp.yaml"} <= set(rs.placeholder_files)
    # TEC-SEL-001 + the 7 techniques of this module (+ any techniques other modules add, e.g. TEC-CNC-* from cnc.yaml's module)
    assert sum(1 for r in rs.rule_index.values() if r.file == "techniques.yaml") == 1 + 1 + len(rs.techniques.techniques)      # TEC-SEL-001 + TEC-MAKE-001 + one per technique
    assert sum(1 for r in rs.rule_index.values() if r.file == "epp.yaml") == 6 + 2 + 1 + 1 + 1  # SHL SPR BOM PKT FIT CS + LNK RJT + KEY + CVR + HNG (plastic hinges)
    assert [t.id for t in rs.techniques.techniques][:7] == ["3d_printed", "composite_layup", "foam_core_hotwire", "epp_moulded",
                                                             "injection_moulded_shell", "plate_cut_ribs", "purchased_tube_spar"]
    assert rs.techniques.for_method("epp_moulded").rule_id == "TEC-EPP-001" and rs.trace("EPP-SPR-001").file == "epp.yaml"


@pytest.mark.parametrize("file,old,new,needle,rule_id", [
    ("techniques.yaml", "    volume_min_per_month_count: 300\n", "    volume_min_per_month_count: 30000\n", "volume_min_per_month_count must be <=", "TEC-EPP-001"),
    ("techniques.yaml", "    dfm_processes: [epp_foam_moulding]\n", "    dfm_processes: [steam_magic]\n", "steam_magic", "TEC-EPP-001"),
    ("techniques.yaml", "    use_instead: 3d_printed\n", "", "must name use_instead", "TEC-INJ-001"),
    ("techniques.yaml", "    generator_method: epp_moulded\n", "    generator_method: laser_sintering\n", "laser_sintering", "TEC-EPP-001"),
    ("techniques.yaml", "    materials: [epp_30, epo_30]\n", "    materials: [epp_30, unobtainium]\n", "unobtainium", "TEC-EPP-001"),
    ("epp.yaml", "  spar_rule_id: STR-SPR-001 ", "  spar_rule_id: STR-SPR-002 ", "cap_and_web", "EPP-SPR-001"),
    ("epp.yaml", "  material: epp_30\n", "  material: petg\n", "expected a foam material", "EPP-SHL-001"),
    ("epp.yaml", "  moulded_skin_thickness_mm: 0.5 ", "  moulded_skin_thickness_mm: 9 ", "moulded_skin_thickness_mm must be thinner", None),
    ("epp.yaml", "  fit_allowance_mm: 0.2 ", "  fit_allowance_mm: 5 ", "maximum of 2", "EPP-PKT-001"),
    ("epp.yaml", "  key_height_mm: 1.5 ", "  key_height_mm: 9 ", "key_height_mm must be smaller", None),
    ("epp.yaml", "  horn_material: petg ", "  horn_material: epp_30 ", "polymer", "EPP-LNK-001"),
    ("epp.yaml", "  base_length_mm: 16 ", "  base_length_mm: 2 ", "smaller than the printed horn", "EPP-LNK-001"),
])
def test_invalid_rule_files_are_rejected_with_rule_ids(texts, schema_dir, file, old, new, needle, rule_id):
    assert old in texts[file], old
    bad = dict(texts)
    bad[file] = bad[file].replace(old, new, 1)
    r, issues = validate_texts(bad, schema_dir)
    hits = [i for i in issues if i.file == file and i.severity == "ERROR" and needle in i.message]
    assert r is None and hits, [str(i) for i in issues if i.severity == "ERROR"]
    if rule_id:
        assert any(i.rule_id == rule_id for i in hits)


def test_missing_optional_files_warn_and_fail_loudly(texts, schema_dir):
    gone = dict(texts)
    del gone["techniques.yaml"], gone["epp.yaml"]
    r, issues = validate_texts(gone, schema_dir)
    assert r is not None and r.techniques is None and r.epp is None
    assert {i.file for i in issues if i.severity == "WARNING"} >= {"techniques.yaml", "epp.yaml"}
    with pytest.raises(TechniqueError) as e:
        evaluate(r, volume_per_month=1000)
    assert e.value.code == "TECHNIQUES_RULES_MISSING" and e.value.status == 409
    from dronecad.generate.epp_design import pick_epp_rules
    from dronecad.generate.model import GenerationError
    with pytest.raises(GenerationError) as g:
        pick_epp_rules(r)
    assert g.value.code == "EPP_RULES_MISSING"


def test_schemas_match_models(schema_dir):
    from dronecad.rules import techniques_model as TM
    from dronecad.rules.loader import schema_set
    S = schema_set(schema_dir).schemas
    t, e = S["techniques"], S["epp"]
    assert set(t["properties"]) == set(TM.TechniquesFile.model_fields)
    assert set(t["properties"]["selection"]["properties"]) == set(TM.TecSelection.model_fields)
    assert set(t["properties"]["techniques"]["items"]["properties"]) == set(TM.Technique.model_fields)
    assert set(e["properties"]) == set(TM.EppFile.model_fields)
    for k, m in (("shell", TM.EppShell), ("spar", TM.EppSpar), ("manufacturing_bom", TM.EppBom), ("pockets", TM.EppPockets),
                 ("fittings", TM.EppFittings), ("control_surfaces", TM.EppControlSurfaces)):
        assert set(e["properties"][k]["properties"]) == set(m.model_fields), k
    import typing
    assert set(t["$defs"]["part_class"]["enum"]) == set(typing.get_args(TM.PartClassT))


# ---------------------------------------------------------------- suitability (hand-checked against the placeholder windows, factor 3)
# windows: printed 1-100, composite 1-500, hot-wire 1-400, EPP 300-10,000, injection 1,000-100,000, plate 1-100,000, tube 1-1,000,000
EXPECTED = {
    100: {"3d_printed": "recommended", "composite_layup": "recommended", "foam_core_hotwire": "recommended", "epp_moulded": "possible",
          "injection_moulded_shell": "not_suitable", "plate_cut_ribs": "recommended", "purchased_tube_spar": "recommended"},
    1000: {"3d_printed": "not_suitable", "composite_layup": "possible", "foam_core_hotwire": "possible", "epp_moulded": "recommended",
           "injection_moulded_shell": "recommended", "plate_cut_ribs": "recommended", "purchased_tube_spar": "recommended"},
    5000: {"3d_printed": "not_suitable", "composite_layup": "not_suitable", "foam_core_hotwire": "not_suitable", "epp_moulded": "recommended",
           "injection_moulded_shell": "recommended", "plate_cut_ribs": "recommended", "purchased_tube_spar": "recommended"},
}


@pytest.mark.parametrize("vpm", [100, 1000, 5000])
def test_volume_verdicts_hand_checked(rs, vpm):
    got = verdicts(rs, vpm)
    assert {k: got[k] for k in EXPECTED[vpm]} == EXPECTED[vpm]


def test_part_class_sorting_reasons_and_generator_flags(rs):
    cat = evaluate(rs, volume_per_month=1000, part_class="wing")
    rows = {t["id"]: t for t in cat["techniques"]}
    assert rows["epp_moulded"]["verdict"] == "recommended" and cat["techniques"][0]["id"] == "epp_moulded"      # in-window first, catalogue order
    assert [t["verdict"] for t in cat["techniques"]] == sorted((t["verdict"] for t in cat["techniques"]),
                                                               key=["recommended", "possible", "not_suitable"].index)
    inj = rows["injection_moulded_shell"]
    assert inj["verdict"] == "not_suitable" and inj["generator_available"] is False and inj["use_instead"] == "3d_printed"
    assert any(r["code"] == "CLASS_NOT_MADE" and r["rule_id"] == "TEC-INJ-001" for r in inj["reasons"])
    assert any(r["code"] == "NO_GENERATOR" for r in inj["reasons"])
    for t in cat["techniques"]:
        assert all(r["rule_id"] for r in t["reasons"]), t["id"]
    fus = {t["id"]: t for t in evaluate(rs, volume_per_month=1000, part_class="fuselage")["techniques"]}
    assert fus["composite_layup"]["generator_available_for_class"] is False and fus["epp_moulded"]["generator_available_for_class"] is True
    assert any(r["code"] == "GENERATOR_CLASS" for r in fus["composite_layup"]["reasons"])
    near = rows["composite_layup"]
    assert near["verdict"] == "possible" and any(r["code"] == "VOLUME_NEAR_WINDOW" and r["rule_id"] == "TEC-SEL-001" for r in near["reasons"])
    assert rows["epp_moulded"]["dfm"][0]["process"] == "epp_foam_moulding" and rows["epp_moulded"]["dfm"][0]["tooling_lead_time_weeks"] == 10


def test_bad_inputs_fail_loudly(rs):
    for kw, code in (({"volume_per_month": 0}, "BAD_VOLUME"), ({"volume_per_month": -5}, "BAD_VOLUME"),
                     ({"volume_per_month": 100, "part_class": "propeller"}, "UNKNOWN_PART_CLASS")):
        with pytest.raises(TechniqueError) as e:
            evaluate(rs, **kw)
        assert e.value.code == code and e.value.status == 422


def test_dfm_envelope_check_reuses_feasibility(rs):
    big = {t["id"]: t for t in evaluate(rs, volume_per_month=1000, part_class="wing", part=part_in([1500, 300, 40]))["techniques"]}
    e = big["epp_moulded"]
    assert e["verdict"] == "not_suitable" and any(r["code"] == "DFM_BLOCKED" and r["rule_id"] == "DFM-PRC-EPP" and "1300" in r["text"] for r in e["reasons"])
    assert e["dfm_feasibility"][0]["fails"][0]["check"] == "dfm.envelope"
    assert any(r["code"] == "DFM_NOT_CHECKED" for r in big["foam_core_hotwire"]["reasons"])        # no DFM rule for hot-wire: info only
    ok = {t["id"]: t for t in evaluate(rs, volume_per_month=1000, part_class="wing", part=part_in([600, 200, 30]))["techniques"]}
    assert ok["epp_moulded"]["verdict"] == "recommended" and any(r["code"] == "DFM_FITS" for r in ok["epp_moulded"]["reasons"])
    assert ok["3d_printed"]["verdict"] == "not_suitable"                                               # volume, whatever the DFM says


def test_determinism(rs):
    a = json.dumps(evaluate(rs, volume_per_month=3000, part_class="wing", part=part_in([600, 200, 30])), sort_keys=True)
    b = json.dumps(evaluate(rs, volume_per_month=3000, part_class="wing", part=part_in([600, 200, 30])), sort_keys=True)
    assert a == b


# ---------------------------------------------------------------- API
def _client(tmp_path, monkeypatch, drop=()):
    from dronecad.app.jobs import JobRunner
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    monkeypatch.setattr(JobRunner, "enqueue", lambda self, *a, **k: None)          # no geometry jobs in these API tests
    shutil.copytree(CONFIG, tmp_path / "config")
    for f in drop:
        (tmp_path / "config" / "rules" / f).unlink()
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    return TestClient(app), app, st


def _fake_upload(app, st, parts):
    """A READY upload with given (part_no, part_class, material, mesh) rows and its model GLB (no CAD job needed)."""
    from dronecad.app.db import Part, Project, Upload
    from dronecad.app.pipeline import upload_dir
    from dronecad.geometry.gltf import PartGeo, export_glb
    with app.state.sm() as s:
        pr = Project(name="P"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="x.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": parts[0][1]})
        s.add(up); s.flush()
        for no, cls, mat, m in parts:
            b = m.bounds
            s.add(Part(upload_id=up.id, part_no=no, name=no, part_class=cls, material_id=mat, volume_m3=float(m.volume) * 1e-9, centroid_m=[0, 0, 0],
                       bbox_mm=[float(v) for v in b.flatten()], volume_trusted=True))
        s.commit()
        uid = up.id
    export_glb([PartGeo(no, m, None, {}) for no, _, _, m in parts], upload_dir(st.state_dir, uid) / "model.glb")
    return uid


def _box(dims, at=(0, 0, 0)):
    m = trimesh.creation.box(dims)
    m.apply_translation([a + d / 2 for a, d in zip(at, dims)])
    return m


def test_api_catalogue_upload_envelope_and_errors(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch)
    r = c.get("/api/techniques", params={"volume_per_month": 5000, "part_class": "wing"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["volume_per_month"] == 5000 and j["selection_rule_id"] == "TEC-SEL-001" and j["placeholder"] is True and "not a quote" in j["disclaimer"].lower()
    assert {t["id"]: t["verdict"] for t in j["techniques"]}["epp_moulded"] == "recommended"
    assert c.get("/api/techniques").json()["volume_source"] == "rule default"
    assert c.get("/api/techniques", params={"volume_per_month": -1}).status_code == 422
    r = c.get("/api/techniques", params={"part_class": "propeller"})
    assert r.status_code == 422 and "UNKNOWN_PART_CLASS" in r.text
    one = c.get("/api/techniques/epp_moulded", params={"volume_per_month": 100}).json()
    assert one["technique"]["verdict"] == "possible"
    assert c.get("/api/techniques/warp_drive").status_code == 404
    # an upload: the part class comes from the confirmed part, the envelope from the stored model (DFM feasibility)
    uid = _fake_upload(app, st, [("WNG-001", "wing", "epp_30", _box([1500, 300, 40]))])
    j = c.get("/api/techniques", params={"volume_per_month": 1000, "upload_id": uid}).json()
    assert j["part"]["part_no"] == "WNG-001" and j["part_class"] == "wing" and j["part"]["measured"]
    epp = next(t for t in j["techniques"] if t["id"] == "epp_moulded")
    assert epp["verdict"] == "not_suitable" and any(r["code"] == "DFM_BLOCKED" for r in epp["reasons"])
    assert c.get("/api/techniques", params={"upload_id": uid, "part_no": "NOPE"}).status_code == 404


def test_api_choices_per_body_and_per_design(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch)
    uid = _fake_upload(app, st, [("ASM-001-B001", "rib_plate", "birch_ply", _box([200, 20, 3])), ("ASM-001-B002", "spar_tube", "cf_tube_pultruded", _box([10, 600, 10]))])
    r = c.post(f"/api/uploads/{uid}/techniques/choices", json={"part_no": "ASM-001-B001", "technique_id": "plate_cut_ribs", "accepted_by": "eve", "note": "laser"})
    assert r.status_code == 201, r.text
    cur = r.json()["current"]["ASM-001-B001"]
    assert (cur["technique_id"], cur["process_family"], cur["by"], cur["rule_id"], cur["previous_process_family"]) == ("plate_cut_ribs", "plate_cut", "eve", "TEC-PLT-001", None)
    parts = {p["part_no"]: p for p in c.get(f"/api/uploads/{uid}/parts").json()["parts"]}
    assert parts["ASM-001-B001"]["process_family"] == "plate_cut"                       # the existing body tag, extended with the technique id
    r = c.post(f"/api/uploads/{uid}/techniques/choices", json={"part_no": "ASM-001-B002", "technique_id": "epp_moulded", "accepted_by": "eve"})
    assert r.status_code == 422 and "TECHNIQUE_NOT_FOR_PART" in r.text
    assert c.post(f"/api/uploads/{uid}/techniques/choices", json={"part_no": "ASM-001-B002", "technique_id": "nope", "accepted_by": "eve"}).status_code == 422
    assert c.post(f"/api/uploads/{uid}/techniques/choices", json={"part_no": "ASM-009", "technique_id": "plate_cut_ribs", "accepted_by": "eve"}).status_code == 404
    assert c.post(f"/api/uploads/{uid}/techniques/choices", json={"part_no": "ASM-001-B001", "technique_id": "3d_printed", "accepted_by": "bob"}).status_code == 422
    r = c.post(f"/api/uploads/{uid}/techniques/choices", json={"part_no": "ASM-001-B002", "technique_id": "purchased_tube_spar", "accepted_by": "bob"})
    assert r.status_code == 201
    h = c.get(f"/api/uploads/{uid}/techniques/choices").json()
    assert [(x["part_no"], x["technique_id"], x["by"]) for x in h["history"]] == [("ASM-001-B001", "plate_cut_ribs", "eve"), ("ASM-001-B002", "purchased_tube_spar", "bob")]
    assert h["current"]["ASM-001-B002"]["process_family"] == "purchased"
    # designs: the picked technique is checked against the method and stored with who / when
    wid = _fake_upload(app, st, [("WNG-001", "wing", "epp_30", _box([220, 600, 26]))])
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "epp_moulded", "technique_id": "epp_moulded", "volume_per_month": 3000, "created_by": "ann"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["options"]["technique_id"] == "epp_moulded" and d["options"]["volume_per_month"] == 3000
    ch = c.get(f"/api/designs/{d['id']}/techniques/choices").json()
    assert ch["current"]["*"]["technique_id"] == "epp_moulded" and ch["current"]["*"]["by"] == "ann" and ch["current"]["*"]["rule_id"] == "TEC-EPP-001"
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "print", "created_by": "ann"})
    assert r.status_code == 201 and r.json()["options"]["technique_id"] == "3d_printed"
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "print", "technique_id": "epp_moulded", "created_by": "ann"})
    assert r.status_code == 422 and "TECHNIQUE_METHOD_MISMATCH" in r.text
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "print", "technique_id": "injection_moulded_shell", "created_by": "ann"})
    assert r.status_code == 422 and "TECHNIQUE_NO_GENERATOR" in r.text and "3D printed" in r.text
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "epp_moulded", "components": [{"component_id": "nope"}], "created_by": "ann"})
    assert r.status_code == 422


def test_api_missing_rule_files(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch, drop=("techniques.yaml", "epp.yaml"))
    r = c.get("/api/techniques")
    assert r.status_code == 409 and "TECHNIQUES_RULES_MISSING" in r.text
    wid = _fake_upload(app, st, [("WNG-001", "wing", "epp_30", _box([220, 600, 26]))])
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "epp_moulded", "created_by": "ann"})
    assert r.status_code == 409 and "EPP_RULES_MISSING" in r.text
    r = c.post(f"/api/uploads/{wid}/designs", json={"method": "print", "technique_id": "3d_printed", "created_by": "ann"})
    assert r.status_code == 409 and "TECHNIQUES_RULES_MISSING" in r.text
