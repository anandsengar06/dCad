"""Mould-ready geometry and moulding checks (dronecad.moulding, moulding.yaml, /api/{uploads|designs}/{id}/moulding).

Hand-verifiable cases: a frustum with a known draft, the C-section hook with a known undercut, long thin plates whose gate count
follows the flow-length rule, clamp force = projected area x pressure x cavities x factor to the newton, exact shrink scaling,
exact prismatoid volume of the derived draft-corrected box, refusal on a curved face, through-hole shut-off and inserts whose
volumes are block - part, determinism, rule-file validation and an API round trip (upload and design, choices, viewer, export)."""
import hashlib
import io
import json
import math
import os
import shutil
import zipfile
from pathlib import Path

import cadquery as cq
import numpy as np
import pytest
import trimesh

from dronecad.generate.orientation import tessellate
from dronecad.moulding import MouldingError, draftfix, export, parting
from dronecad.moulding.gating import TONNE_N
from dronecad.moulding.tooling import mould_layout, part_report, spi_class, tooling_list
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def frustum(base=100.0, h=50.0, draft=5.0):
    d = h * math.tan(math.radians(draft))
    b, t = base / 2, base / 2 - d
    v = np.array([[-b, -b, 0], [b, -b, 0], [b, b, 0], [-b, b, 0], [-t, -t, h], [t, -t, h], [t, t, h], [-t, t, h]], float)
    return trimesh.convex.convex_hull(v)


def hook():
    pts = [(0, 0), (40, 0), (40, 10), (10, 10), (10, 30), (30, 30), (30, 35), (0, 35)]
    return tessellate(cq.Workplane("XZ").polyline(pts).close().extrude(20).val(), 0.01)


def plate_with_hole():
    return tessellate(cq.Workplane("XY").box(100, 60, 5).faces(">Z").workplane().hole(20).val(), 0.01)


def rep(m, rs, **kw):
    kw.setdefault("part_no", "P-1")
    kw.setdefault("name", "part")
    kw.setdefault("family", "injection")
    kw.setdefault("material_id", "abs")
    return part_report(m, rs=rs, **kw)


# ---------------------------------------------------------------- rules
def test_moulding_rule_file_valid_and_placeholder(rs, texts, schema_dir):
    assert rs.moulding is not None and "moulding.yaml" in rs.placeholder_files
    assert sum(1 for r in rs.rule_index.values() if r.file == "moulding.yaml") == 27 + 5     # + MLD-WALL-INJ/FOAM, MLD-VNT-INJ/FOAM, MLD-PACK-001 (mould pack)
    assert rs.trace("MLD-DFT-INJ").file == "moulding.yaml"
    bad = dict(texts)
    bad["moulding.yaml"] = bad["moulding.yaml"].replace("min_draft_textured_deg: 3.0\n", "min_draft_textured_deg: 0.5\n", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any(i.file == "moulding.yaml" and "min_draft_textured_deg" in i.message and i.rule_id == "MLD-DFT-INJ" for i in issues)
    bad = dict(texts)
    bad["moulding.yaml"] = bad["moulding.yaml"].replace("material: abs\n", "material: unobtainium\n", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any("unobtainium" in i.message and i.rule_id == "MLD-MAT-ABS" for i in issues)
    bad = dict(texts)
    bad["moulding.yaml"] = bad["moulding.yaml"].replace("    max_flow_length_ratio: 150\n", "", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any("max_flow_length_ratio is required" in i.message for i in issues)
    gone = dict(texts)
    del gone["moulding.yaml"]
    r, issues = validate_texts(gone, schema_dir)
    assert r is not None and r.moulding is None
    assert any(i.file == "moulding.yaml" and i.severity == "WARNING" for i in issues)
    with pytest.raises(MouldingError) as e:
        part_report(trimesh.creation.box([10, 10, 10]), part_no="X", name="x", family="injection", material_id="abs", rs=r)
    assert e.value.code == "MOULDING_RULES_MISSING"


def test_moulding_schema_matches_models(schema_dir):
    """Drift guard (as test_schema_drift.py): schema field names == Pydantic model fields for every moulding.yaml section."""
    from dronecad.rules import moulding_model as MM
    from dronecad.rules.loader import schema_set
    s = schema_set(schema_dir).schemas["moulding"]
    obj = lambda k: set(s["properties"][k]["properties"])
    items = lambda k: set(s["properties"][k]["items"]["properties"])
    pairs = [(obj("parting"), MM.MldParting), (items("draft"), MM.MldDraft), (obj("draft_correction"), MM.MldDraftCorrection),
             (obj("injection"), MM.MldInjection), (obj("foam"), MM.MldFoam), (obj("composite"), MM.MldComposite),
             (items("presses"), MM.MldPress), (items("materials"), MM.MldMaterial), (items("ejection"), MM.MldEjection),
             (items("spi_classes"), MM.MldSpi), (items("wall"), MM.MldWall), (items("vents"), MM.MldVent), (obj("mould_pack"), MM.MldPack),
             (set(s["properties"]), MM.MouldingFile)]
    for fields, model in pairs:
        assert fields == set(model.model_fields), model.__name__


# ---------------------------------------------------------------- draft, parting, undercut
def test_frustum_known_draft_and_flat_parting_line(rs):
    r, _ = rep(frustum(100, 50, 5.0), rs, pull="z")
    assert r["pull"]["axis"] == "z" and r["eject"] == "-"                         # tie in recessed area -> -Z ejects
    assert r["draft"]["min_draft_deg"] == pytest.approx(5.0, abs=1e-6)
    assert r["draft"]["deficiency_count"] == 0
    assert r["parting"]["planar"] and r["parting"]["level_mm"] == pytest.approx(0.0)
    assert r["parting"]["length_mm"] == pytest.approx(400.0)                       # bottom square loop 4 x 100
    assert r["side_actions"] == [] and r["undercut_area_mm2"] == pytest.approx(0.0, abs=0.5)
    # 2 deg walls, textured cosmetic (cavity) side: required 3 deg -> the 4 walls are deficient by rule MLD-DFT-INJ
    t, _ = rep(frustum(100, 50, 2.0), rs, pull="z", finish="textured")
    d = t["draft"]
    assert d["deficiency_count"] == 1 and d["deficiencies"][0]["min_draft_deg"] == pytest.approx(2.0, abs=1e-6)
    assert d["deficiencies"][0]["required_deg"] == 3.0 and d["deficiencies"][0]["half"] == "cavity"
    side = (100 + 100 - 2 * 50 * math.tan(math.radians(2))) / 2 * 50 / math.cos(math.radians(2))
    assert d["deficient_area_mm2"] == pytest.approx(4 * side, rel=1e-3)
    assert all(f["rule_id"] == "MLD-DFT-INJ" for f in t["findings"] if f["check"] == "mould.draft")
    p, _ = rep(frustum(100, 50, 2.0), rs, pull="z", finish="polished")
    assert p["draft"]["deficiency_count"] == 0                                     # 2 deg >= 1 deg polished


def test_known_undercut_gets_slides(rs):
    r, _ = rep(hook(), rs, pull="z")
    assert r["undercut_area_mm2"] == pytest.approx(800.0, rel=0.01)                # same hand value as test_dfm
    acts = r["side_actions"]
    assert len(acts) == 2 and {a["action"] for a in acts} == {"slide"} and {a["direction"] for a in acts} == {"+x"}
    # regions are whole triangles that are >= 50 % occluded: the 20 x 20 overhang underside plus the shadowed part of the
    # 30 x 20 base top (its triangles straddle the shadow edge), so between 400 and 400 + 600 mm2
    assert 400.0 <= sum(a["area_mm2"] for a in acts) <= 1000.0
    assert r["tooling"]["slides"] == 1 and r["tooling"]["inputs"]["undercut_regions"] == 2   # one +X slide carries both regions
    assert [f for f in r["findings"] if f["check"] == "mould.undercut" and f["rule_id"] == "MLD-PL-001"]
    auto, _ = rep(hook(), rs, pull="auto")
    assert auto["pull"]["axis"] in ("x", "y") and auto["side_actions"] == []


def test_through_hole_shut_off_and_inserts_are_block_minus_part(rs, tmp_path):
    m = plate_with_hole()
    r, i = rep(m, rs, pull="z", eject="-")
    loops = r["parting"]["loops"]
    assert [L["role"] for L in loops] == ["outer", "shut_off"]
    assert loops[1]["length_mm"] == pytest.approx(2 * math.pi * 10, rel=0.01)
    so = r["shut_offs"][0]
    assert so["kind"] == "through_hole_shut_off" and so["risk"] == "high"           # straight hole wall < 3 deg shut-off rule
    assert any(w["kind"] == "behind_hole" for w in r["gating"]["weld_lines"])
    core, cav = export.inserts(m, i["part"], 25.0)
    assert core.is_watertight and cav.is_watertight
    assert core.volume == pytest.approx(150 * 110 * 25, rel=1e-9)                  # flat block below the parting plane
    assert cav.volume == pytest.approx(150 * 110 * 30 - m.volume, rel=1e-9)        # block above minus the part
    files = export.write_part_files(tmp_path, r, i, rs.moulding)
    assert {"P-1/core_insert.step", "P-1/cavity_insert.step", "P-1/tooling_brief.md", "P-1/cavity_shape_shrink_scaled.stl"} <= set(files)
    for n, h in files.items():
        assert hashlib.sha256((tmp_path / n).read_bytes()).hexdigest() == h
    back = cq.importers.importStep(str(tmp_path / "P-1" / "cavity_insert.step")).val()
    stl = trimesh.load(tmp_path / "P-1" / "cavity_insert.stl")                       # inserts are cut from the shrink-scaled part
    assert back.isValid() and back.Volume() == pytest.approx(stl.volume, rel=1e-6) and stl.volume > cav.volume
    brief = (tmp_path / "P-1" / "tooling_brief.md").read_text()
    assert "Pull axis **Z**" in brief and "Cooling" in brief and "PLACEHOLDER" in brief and "not a tool design" in brief.lower()


def test_stepped_parting_line_gets_surfaces_not_solids(rs, tmp_path):
    m = hook()                                         # along Z the C-section's halves meet at z = 0 and around the overhang
    r, i = rep(m, rs, pull="z", eject="-")
    assert not r["parting"]["planar"] and any(f["check"] == "mould.parting" and f["status"] == "WARN" for f in r["findings"])
    with pytest.raises(MouldingError) as e:
        export.inserts(m, i["part"], 10)
    assert e.value.code == "MOULD_PARTING_NOT_PLANAR"
    files = export.write_part_files(tmp_path, r, i, rs.moulding)
    assert "P-1/core_half_SURFACE.stl" in files and "P-1/core_insert.stl" not in files


# ---------------------------------------------------------------- gates, flow, clamp
@pytest.mark.parametrize("length,expected", [(500, 1), (1000, 2), (2000, 4)])
def test_long_thin_plate_needs_n_gates_by_flow_ratio(rs, length, expected):
    t = 2.0
    R = next(m for m in rs.moulding.materials if m.material == "abs").max_flow_length_ratio      # 150 (placeholder)
    assert math.ceil(length / (2 * R * t)) == expected                             # gates at segment centres: flow ~ L / 2N
    r, _ = rep(trimesh.creation.box([length, 20, t]), rs, pull="z")
    g = r["gating"]
    assert g["gate_count"] == expected and g["worst_flow_ratio"] <= R
    assert all(x["within_limit"] for x in g["gates"])
    assert len([w for w in g["weld_lines"] if w["kind"] == "gate_to_gate"]) == expected - 1
    if expected > 1:
        assert g["tried"][expected - 2]["max_ratio"] > R                            # one gate fewer would exceed the ratio


def test_clamp_force_is_projected_area_times_pressure_exactly(rs):
    r, _ = rep(trimesh.creation.box([100, 60, 20]), rs, pull="z")
    I = rs.moulding.injection
    t = r["tooling"]
    assert r["projected_area_mm2"] == pytest.approx(6000.0, abs=1e-6)
    force = 6000.0 * I.cavity_pressure_mpa * t["cavities_total"] * I.clamp_safety_factor
    assert t["clamp_force_n"] == round(force)                                     # 6000 x 40 x 1 x 1.1 = 264,000 N
    assert t["clamp_force_t"] == pytest.approx(round(force / TONNE_N, 2))
    part_g = 100 * 60 * 20 / 1000 * rs.material("abs").density_kg_m3 / 1000
    assert t["shot_weight_g"] == pytest.approx(round(part_g * t["cavities_total"] * (1 + I.runner_allowance_pct / 100), 1))
    press = next(p for p in rs.moulding.presses if p.id == t["press"])
    assert press.clamp_force_n >= force
    smaller = {p.id for p in rs.moulding.presses if p.clamp_force_n < press.clamp_force_n}
    assert smaller == {x["press"] for x in t["press_rejections"]}                  # every smaller press was rejected, with reasons


def test_cavities_layout_spi_and_family_mould(rs):
    assert mould_layout(4, 100, 50, 10, 20) == (2, 2, 250.0, 150.0)
    assert spi_class(rs.moulding, 50_000).spi_class == "104" and spi_class(rs.moulding, 2_000_000).spi_class == "101"
    left = trimesh.creation.box([120, 40, 10]); left.apply_translation([0, 100, 0])
    right = trimesh.creation.box([120, 40, 10]); right.apply_translation([0, -100, 0])
    a, _ = rep(left, rs, part_no="L", pull="z", volume_per_month=5000)
    b, _ = rep(right, rs, part_no="R", pull="z", volume_per_month=5000)
    tl = tooling_list([a, b], rs.moulding, rs.dfm, 5000, [["L", "R"]])
    assert len(tl) == 1 and tl[0]["parts"] == ["L", "R"] and "family mould" in tl[0]["kind"]
    assert tl[0]["cavities_total"] == 2 * tl[0]["cavities_per_part"]
    tl2 = tooling_list([a, b], rs.moulding, rs.dfm, 5000, [])
    assert len(tl2) == 1 and tl2[0]["kind"].startswith("one mould for 2 identical parts")


def test_stored_starboard_part_gets_a_two_cavity_left_right_mould(rs):
    """Owner item 12: a generated EPP wing stores ONE panel; its port twin is the mirror image. One family mould makes both in one shot."""
    m = trimesh.creation.box([300, 200, 40])
    a, _ = rep(m, rs, part_no="WNG-001-S01", pull="z", family="foam", material_id="epp_30", qty=2, volume_per_month=1500)
    tl = tooling_list([a], rs.moulding, rs.dfm, 1500, [], {"WNG-001-S01": "WNG-001-S01-P"})
    assert len(tl) == 1 and tl[0]["parts"] == ["WNG-001-S01", "WNG-001-S01-P"]
    assert "family mould" in tl[0]["kind"] and tl[0]["cavities_total"] == 2 * tl[0]["cavities_per_part"]
    assert tooling_list([a], rs.moulding, rs.dfm, 1500, [])[0]["parts"] == ["WNG-001-S01"]     # without twins nothing changes


# ---------------------------------------------------------------- shrink, ejection, foam
def test_shrink_scaling_is_exact(rs):
    m = trimesh.creation.box([100, 60, 20])
    r, _ = rep(m, rs, pull="z")
    s = r["shrink"]
    f = 1 + rs.moulding.material("abs", "injection").shrink_pct / 100
    assert s["scale_factor"] == f
    dims = {x["dimension"]: x for x in s["key_dimensions"]}
    assert dims["length_x_mm"]["cavity_mm"] == pytest.approx(100 * f) and dims["length_x_mm"]["change_mm"] == pytest.approx(100 * (f - 1))
    sc = export.scaled_copy(m, f, s["scale_about_mm"])
    assert np.allclose(sc.extents, m.extents * f) and np.allclose(sc.bounds.mean(0), m.bounds.mean(0))
    assert np.allclose(m.extents, [100, 60, 20])                                   # the source is untouched


def test_ejector_pins_only_on_core_flats_with_spacing(rs):
    r, _ = rep(trimesh.creation.box([200, 120, 20]), rs, pull="z", eject="-")
    ej = r["ejection"]
    rule = rs.moulding.ejection_rule("injection")
    pins = np.array([p["location_mm"] for p in ej["pins"]])
    assert ej["status"] == "PASS" and len(pins) >= rule.min_pins_count and ej["push_direction"] == "+z"
    assert np.allclose(pins[:, 2], -10.0)                                         # bottom (core) face only, never the cavity top
    D = ej["pin_diameter_mm"]
    gap = max(rule.min_pin_spacing_mm, D + rule.edge_clearance_mm)
    dd = np.linalg.norm(pins[:, None, :2] - pins[None, :, :2], axis=2) + np.eye(len(pins)) * 1e9
    assert dd.min() >= gap - 1e-9
    assert (np.abs(pins[:, 0]) <= 100 - D / 2 - rule.edge_clearance_mm + 1e-9).all()


def test_foam_block_fusion_and_fill_guns(rs):
    r, _ = rep(trimesh.creation.box([300, 200, 80]), rs, family="foam", material_id="epp_30", pull="z")
    f = r["foam"]
    assert any(x["check"] == "mould.foam_fusion" and x["status"] == "WARN" for x in r["findings"])
    s = rs.moulding.foam.fill_gun_spacing_mm
    assert len(f["fill_guns"]) == len(np.arange(-150 + s / 2, 150, s)) * len(np.arange(-100 + s / 2, 100, s))
    assert all(g["location_mm"][2] == pytest.approx(40.0) for g in f["fill_guns"])  # on the cavity (top) face
    assert r["shrink"]["shrink_pct"] == 1.8 and "gating" not in r
    thin, _ = rep(trimesh.creation.box([300, 200, 4]), rs, family="foam", material_id="epp_30", pull="z")
    assert any(x["check"] == "mould.foam_wall" and x["status"] == "FAIL" for x in thin["findings"])


# ---------------------------------------------------------------- derived draft correction
def test_draft_correction_box_exact_and_source_untouched(rs):
    m = trimesh.creation.box([100, 60, 20])
    before = draftfix.mesh_hash(m)
    r, i = rep(m, rs, pull="z", eject="-", draft_fix=True)
    dc = r["draft_correction"]
    assert dc["status"] == "derived" and dc["faces_changed_count"] == 4 and dc["source_sha256"] == before
    dl = 20 * math.tan(math.radians(1.0))                                         # 1 deg rule, hinge at the bottom (parting) edge
    A1, A2, Am = 100 * 60, (100 - 2 * dl) * (60 - 2 * dl), (100 - dl) * (60 - dl)
    assert dc["volume_before_mm3"] == pytest.approx(120000.0)
    assert dc["volume_after_mm3"] == pytest.approx(20 / 6 * (A1 + 4 * Am + A2), abs=0.06)   # prismatoid formula
    out = i["derived"]
    r2, _ = rep(out, rs, pull="z", eject="-")
    assert r2["draft"]["deficiency_count"] == 0 and r2["draft"]["min_draft_deg"] == pytest.approx(1.0, abs=1e-6)
    assert draftfix.mesh_hash(m) == before and np.allclose(m.extents, [100, 60, 20])


def test_draft_correction_refuses_curved_face(rs):
    r, _ = rep(trimesh.creation.cylinder(radius=20, height=30, sections=48), rs, pull="z", eject="-", draft_fix=True)
    dc = r["draft_correction"]
    assert dc["status"] == "refused" and dc["code"] == "MOULD_DRAFT_CURVED_FACE" and dc["hint"]
    assert any(f["check"] == "mould.draft_correction" and f["rule_id"] == "MLD-DCR-001" for f in r["findings"])


def test_draft_correction_refuses_large_change(rs):
    m = trimesh.creation.box([100, 60, 20])
    r, i = rep(m, rs, pull="z", eject="-", finish="textured")
    part = i["part"]
    part["_req"][:] = 20.0                                                        # far above max_correction_deg
    with pytest.raises(MouldingError) as e:
        draftfix.correct_draft(m, "z", part, rs.moulding)
    assert e.value.code == "MOULD_DRAFT_TOO_LARGE"


def test_determinism(rs):
    a = json.dumps(rep(hook(), rs, pull="auto")[0], sort_keys=True, default=str)
    b = json.dumps(rep(hook(), rs, pull="auto")[0], sort_keys=True, default=str)
    assert a == b
    c = json.dumps(rep(trimesh.creation.box([1000, 20, 2]), rs)[0], sort_keys=True, default=str)
    d = json.dumps(rep(trimesh.creation.box([1000, 20, 2]), rs)[0], sort_keys=True, default=str)
    assert c == d


def test_every_finding_has_a_rule_id(rs):
    for m, kw in ((hook(), {}), (plate_with_hole(), {}), (trimesh.creation.box([300, 200, 80]), {"family": "foam", "material_id": "epp_30"})):
        r, _ = rep(m, rs, pull="z", **kw)
        assert r["findings"] and all(f["rule_id"] for f in r["findings"])
    bad, _ = rep(trimesh.creation.box([50, 50, 5]), rs, material_id="pla", pull="z")
    assert any(f["check"] == "mould.material" and f["status"] == "FAIL" for f in bad["findings"])


# ---------------------------------------------------------------- API
def _app(tmp_path):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    return create_app(st), st


def test_api_round_trip_upload(tmp_path):
    from fastapi.testclient import TestClient
    from dronecad.app.db import Part, Project, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    app, st = _app(tmp_path)
    box = trimesh.creation.box([120, 80, 20]); box.apply_translation([0, 0, 10])
    foam = trimesh.creation.box([300, 200, 40]); foam.apply_translation([0, 300, 20])
    tube = trimesh.creation.annulus(r_min=8, r_max=9, height=300, sections=32); tube.apply_translation([0, -300, 150])
    meshes = {"ASM-001-B001": box, "ASM-001-B002": foam, "ASM-001-B003": tube}
    with app.state.sm() as s:
        pr = Project(name="P"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="asm.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "unknown"})
        s.add(up); s.flush()
        for no, fam, mat in (("ASM-001-B001", "injection_moulded", "abs"), ("ASM-001-B002", "foam_moulded", "epp_30"),
                             ("ASM-001-B003", "purchased", "cf_tube_pultruded")):
            s.add(Part(upload_id=up.id, part_no=no, name=no, part_class="unknown", material_id=mat, process_family=fam,
                       bbox_mm=[float(v) for v in meshes[no].bounds.flatten()]))
        s.commit()
        uid = up.id
    d = st.state_dir / "uploads" / str(uid)
    d.mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], d / "model.glb")
    c = TestClient(app)
    r = c.get(f"/api/uploads/{uid}/moulding")
    assert r.status_code == 200, r.text
    j = r.json()
    assert [p["part_no"] for p in j["parts"]] == ["ASM-001-B001", "ASM-001-B002"]
    assert {p["part_no"]: p["family"] for p in j["parts"]} == {"ASM-001-B001": "injection", "ASM-001-B002": "foam"}
    assert j["not_moulded"][0]["part_no"] == "ASM-001-B003" and "purchased" in j["not_moulded"][0]["reason"]
    assert len(j["tooling_list"]) == 2 and "not a tool design" in j["disclaimer"].lower() and j["placeholder_rules"]
    assert all(f["rule_id"] for p in j["parts"] for f in p["findings"])
    # query override for one part only
    r2 = c.get(f"/api/uploads/{uid}/moulding", params={"part": "ASM-001-B001", "pull": "x"}).json()
    by = {p["part_no"]: p for p in r2["parts"]}
    assert by["ASM-001-B001"]["pull"]["axis"] == "x" and by["ASM-001-B001"]["pull"]["chosen_by"] == "user"
    assert by["ASM-001-B002"]["pull"]["chosen_by"] == "rule"
    assert c.get(f"/api/uploads/{uid}/moulding", params={"part": "NOPE"}).status_code == 404
    assert c.get(f"/api/uploads/{uid}/moulding", params={"pull": "q"}).status_code == 422
    # choices: stored with who / when, applied afterwards
    s1 = c.post(f"/api/uploads/{uid}/moulding/choices", json={"part_no": "ASM-001-B001", "pull": "z", "eject": "-", "finish": "textured",
                                                               "draft_fix": True, "accepted_by": "dana"})
    assert s1.status_code == 201 and s1.json()["current"]["by"] == "dana" and s1.json()["current"]["at"]
    assert c.post(f"/api/uploads/{uid}/moulding/choices", json={"part_no": "X", "accepted_by": "d"}).status_code == 404
    assert c.post(f"/api/uploads/{uid}/moulding/choices", json={"part_no": "ASM-001-B001", "material": "nope", "accepted_by": "d"}).status_code == 422
    j3 = c.get(f"/api/uploads/{uid}/moulding").json()
    b1 = next(p for p in j3["parts"] if p["part_no"] == "ASM-001-B001")
    assert b1["finish"] == "textured" and b1["eject"] == "-" and b1["draft_correction"]["status"] == "derived"
    assert j3["choices"]["ASM-001-B001"]["by"] == "dana"
    # viewer overlay
    v = c.get(f"/api/uploads/{uid}/moulding/viewer", params={"part": "ASM-001-B001"}).json()
    assert len(v["positions"]) == 9 * len(v["classes"]) and v["gates"] and v["ejectors"] and v["parting_segments_mm"]
    assert c.get(f"/api/uploads/{uid}/moulding/viewer", params={"part": "ASM-001-B003"}).status_code == 409
    # md / csv
    md = c.get(f"/api/uploads/{uid}/moulding", params={"format": "md"}).text
    assert "Tooling list" in md and "PLACEHOLDER" in md and "dana" in md
    csv_t = c.get(f"/api/uploads/{uid}/moulding", params={"format": "csv"}).text
    from dronecad.moulding.export import TL_HEADER
    assert csv_t.splitlines()[0] == ",".join(TL_HEADER) and len(csv_t.splitlines()) >= 3
    # export zip with manifest hashes; derived draft-corrected copy only because it was accepted
    first = c.get(f"/api/uploads/{uid}/moulding/export").content
    assert c.get(f"/api/uploads/{uid}/moulding/export").content == first      # served from the content-keyed export cache
    assert list((st.state_dir / "moulding_cache").glob(f"export-upload-{uid}-*.zip"))
    z = zipfile.ZipFile(io.BytesIO(first))
    names = set(z.namelist())
    assert "moulding/ASM-001-B001/derived_draft_corrected.stl" in names and "moulding/ASM-001-B001/core_insert.stl" in names
    assert "moulding/ASM-001-B002/tooling_brief.md" in names and "moulding/tooling_list.csv" in names
    man = json.loads(z.read("moulding/moulding_manifest.json"))
    for n, h in man["files"].items():
        assert hashlib.sha256(z.read(f"moulding/{n}")).hexdigest() == h
    src = trimesh.load(io.BytesIO(z.read("moulding/ASM-001-B001/part_source.stl")), file_type="stl")
    assert np.allclose(src.extents, [120, 80, 20], atol=1e-4)                       # source copy unchanged


def test_api_design_package_and_not_ready(tmp_path):
    from fastapi.testclient import TestClient
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    app, st = _app(tmp_path)
    left = trimesh.creation.box([150, 50, 6]); left.apply_translation([100, 200, 0])
    right = trimesh.creation.box([150, 50, 6]); right.apply_translation([100, -200, 0])
    screw = trimesh.creation.cylinder(radius=1.5, height=12, sections=24)
    meshes = {"WNG-001-L": left, "WNG-001-R": right, "WNG-001-M3": screw}
    with app.state.sm() as s:
        pr = Project(name="D"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="w.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "wing"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=app.state.rules.active.ruleset_id,
                   options={}, summary={"mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        for no, mat, std in (("WNG-001-L", "abs", False), ("WNG-001-R", "abs", False), ("WNG-001-M3", "stainless_a2", True)):
            m = meshes[no]
            s.add(DesignPart(design_id=d.id, part_no=no, name=no, kind="fastener" if std else "rib", material_id=mat, process="print",
                             standard=std, qty=1, volume_m3=m.volume * 1e-9, bbox_mm=[float(v) for v in m.bounds.flatten()]))
        d2 = Design(project_id=pr.id, upload_id=up.id, number=2, method="print", status="GENERATING", options={}, created_by="t")
        s.add(d2)
        s.commit()
        did, did2 = d.id, d2.id
    out = st.state_dir / "designs" / str(did)
    (out / "package").mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], out / "model.glb")
    (out / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    (out / "package" / "findings.csv").write_text("status\n")
    c = TestClient(app)
    nr = c.get(f"/api/designs/{did2}/moulding")
    assert nr.status_code == 409 and nr.json()["detail"].startswith("MOULDING_NOT_READY")
    j = c.get(f"/api/designs/{did}/moulding", params={"volume_per_month": 2000}).json()
    assert [p["part_no"] for p in j["parts"]] == ["WNG-001-L", "WNG-001-R"] and j["volume"]["aircraft_per_month"] == 2000
    assert len(j["tooling_list"]) == 1 and j["tooling_list"][0]["parts"] == ["WNG-001-L", "WNG-001-R"]      # mirror pair -> family mould
    assert c.post(f"/api/designs/{did}/moulding/choices", json={"part_no": "WNG-001-L", "pull": "z", "accepted_by": "erin"}).status_code == 201
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    names = set(z.namelist())
    assert any(n.endswith("moulding/moulding_report.md") for n in names)
    assert any(n.endswith("moulding/WNG-001-L/tooling_brief.md") for n in names)
    man = json.loads((out / "package" / "manifest.json").read_text())
    assert man["files"]["moulding/tooling_list.csv"] == hashlib.sha256((out / "package" / "moulding" / "tooling_list.csv").read_bytes()).hexdigest()
    md = z.read(next(n for n in names if n.endswith("moulding/moulding_report.md"))).decode()
    assert "erin" in md and "family mould" in md


# ---------------------------------------------------------------- optional: one body of the real customer file
REAL = Path("/tmp/is_in/Internal structure.STEP")


# Opt-in (DRONECAD_REAL_FILE_TEST=1): reads the 60 MB customer STEP through the assembly importer (XCAF reader + its body
# tessellation, about 1 minute) - never through cq.importers.importStep, which took more than 15 CPU-minutes on this file.
@pytest.mark.skipif(not REAL.exists() or os.environ.get("DRONECAD_REAL_FILE_TEST") != "1",
                    reason="real customer STEP not present, or DRONECAD_REAL_FILE_TEST=1 not set (slow: about 1 min to read)")
def test_real_file_one_body(rs):
    from dronecad.geometry.assembly import load_assembly
    A = load_assembly(REAL, rs, check_interference=False)
    m = None
    for b in A.bodies:                                  # first closed body of a useful size, file order (importer meshes)
        t = b.mesh
        if b.kind == "solid" and b.status in ("OK", "REPAIRED") and t is not None and t.is_watertight and max(t.extents) >= 50 \
                and len(t.faces) <= 60000:
            m = t
            break
    if m is None:
        pytest.skip("no closed solid body of a useful size in the file")
    r, _ = rep(m, rs, part_no="REAL-B", pull="auto", family="foam", material_id="epp_30")
    print("REAL body", len(m.faces), "triangles, extents", r["geometry"]["extents_mm"], "pull", r["parting"]["axis"], r["summary"],
          "side actions", len(r["side_actions"]), "mould", r["tooling"]["mould_mm"], [f["message"][:120] for f in r["findings"] if f["status"] != "PASS"])
    assert r["parting"]["axis"] in ("x", "y", "z") and r["findings"] and all(f["rule_id"] for f in r["findings"])
    assert r["tooling"]["mould_mm"][0] > 0


def test_side_mechanisms_are_counted_per_direction_not_per_region():
    """Real customer file: a 0.6 mm tessellated skin had 260 single-triangle undercut regions -> '243 slides' on one foam mould."""
    from dronecad.moulding.tooling import side_mechanisms
    acts = [{"action": "slide", "direction": "-x"}] * 200 + [{"action": "slide", "direction": "+y"}] * 40 + \
           [{"action": "lifter", "direction": "+x"}] * 17
    assert side_mechanisms(acts) == {"slides": 2, "lifters": 1, "undercut_regions": 257}
    assert side_mechanisms([]) == {"slides": 0, "lifters": 0, "undercut_regions": 0}
