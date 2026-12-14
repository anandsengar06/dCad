"""DFM / production plan: hand-verifiable geometry cases, process feasibility with rule ids, cost ranking vs break-even,
determinism, rule-file validation and the API."""
import json
import math

import cadquery as cq
import numpy as np
import pytest
import trimesh

from dronecad.dfm import DfmError
from dronecad.dfm.geometry import analyse
from dronecad.dfm.plan import PartIn, production_plan
from dronecad.dfm.report import CSV_HEADER, plan_csv, plan_markdown
from dronecad.generate.orientation import tessellate
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def hollow_box(outer=100.0, wall=2.0):
    a = trimesh.creation.box([outer] * 3)
    b = trimesh.creation.box([outer - 2 * wall] * 3)
    b.invert()                                  # cavity: normals point into the hole (out of the material)
    return trimesh.util.concatenate([a, b])


def frustum(base=100.0, h=50.0, draft=5.0):
    d = h * math.tan(math.radians(draft))
    b, t = base / 2, base / 2 - d
    v = np.array([[-b, -b, 0], [b, -b, 0], [b, b, 0], [-b, b, 0], [-t, -t, h], [t, -t, h], [t, t, h], [-t, t, h]], float)
    return trimesh.convex.convex_hull(v)


def hook():
    """C-shaped section 40 wide x 35 high, 20 deep: the base top (x 10..30) sits under the overhang -> undercut along Z of
    20 x 20 (base top) + 20 x 20 (overhang underside) = 800 mm2. Along Y or X there is none."""
    pts = [(0, 0), (40, 0), (40, 10), (10, 10), (10, 30), (30, 30), (30, 35), (0, 35)]
    return tessellate(cq.Workplane("XZ").polyline(pts).close().extrude(20).val(), 0.01)


def part(no, mesh, **kw):
    return PartIn(no, no, geometry=analyse(mesh, kw.pop("pull", "auto"), [0.5, 1.0, 2.0]).to_dict(), **kw)


# ---------------------------------------------------------------- geometry, hand-verifiable
def test_box_walls_give_exact_wall_thickness():
    g = analyse(hollow_box(100, 2), "z", [1.0])
    assert g.wall["min_mm"] == pytest.approx(2.0, abs=1e-6)
    assert g.wall["median_mm"] == pytest.approx(2.0, abs=1e-6)
    assert g.wall["p90_mm"] == pytest.approx(2.0, abs=1e-6)
    assert g.volume_cm3 == pytest.approx((100 ** 3 - 96 ** 3) / 1000, rel=1e-9)
    assert g.sharp_corners["count"] == 12 and g.sharp_corners["length_mm"] == pytest.approx(12 * 96)   # the cavity's 12 inside edges


def test_tapered_box_has_known_draft():
    h, dr = 50.0, 5.0
    g = analyse(frustum(100, h, dr), "z", [1.0, 6.0])
    assert g.pull["min_draft_deg"] == pytest.approx(5.0, abs=1e-6)
    assert g.pull["low_draft_area_mm2"]["1"] == 0.0                     # every side face has 5 deg >= 1 deg
    top = 100 - 2 * h * math.tan(math.radians(dr))
    side = (100 + top) / 2 * h / math.cos(math.radians(dr))
    assert g.pull["low_draft_area_mm2"]["6"] == pytest.approx(4 * side, rel=1e-3)
    assert g.pull["undercut_area_mm2"] == pytest.approx(0.0, abs=0.5)


def test_known_undercut_along_pull_and_auto_axis():
    m = hook()
    g = analyse(m, "z", [1.0])
    assert g.pull["undercut_area_mm2"] == pytest.approx(800.0, rel=0.01)
    regs = g.pull["undercut_regions"]
    assert regs and regs[0]["area_mm2"] == pytest.approx(400.0, abs=5)          # a whole 20 x 20 face; the other is split by triangles
    auto = analyse(m, "auto", [1.0])
    assert auto.pull_axis in ("y", "x") and auto.pull["undercut_area_mm2"] < 1.0


def test_tube_and_rod_detection():
    t = analyse(trimesh.creation.annulus(r_min=8, r_max=9, height=600, sections=64))
    assert t.tube["is_tube"] and t.tube["kind"] == "tube"
    assert (t.tube["od_mm"], t.tube["id_mm"], t.tube["wall_mm"], t.tube["length_mm"]) == pytest.approx((18, 16, 1, 600), abs=1e-3)
    r = analyse(trimesh.creation.cylinder(radius=5, height=300, sections=48))
    assert r.tube["kind"] == "rod" and r.tube["od_mm"] == pytest.approx(10, abs=1e-3)
    assert not analyse(trimesh.creation.box([100, 60, 20])).tube["is_tube"]


def test_determinism_two_runs(rs):
    a = analyse(hook(), "auto", [1.0]).to_dict()
    b = analyse(hook(), "auto", [1.0]).to_dict()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    parts = [part("P-1", hook()), part("P-2", hollow_box()), part("P-3", trimesh.creation.annulus(r_min=8, r_max=9, height=600, sections=64))]
    p1 = production_plan(parts, rs.dfm, rs, volume_per_month=3000)
    p2 = production_plan(parts, rs.dfm, rs, volume_per_month=3000)
    assert json.dumps(p1, sort_keys=True) == json.dumps(p2, sort_keys=True)
    assert plan_markdown(p1, "t") == plan_markdown(p2, "t") and plan_csv(p1) == plan_csv(p2)


# ---------------------------------------------------------------- feasibility with rule ids
def _opt(plan, no, proc):
    row = next(r for r in plan["parts"] if r["part_no"] == no)
    return row, next(o for o in row["options"] if o["process"] == proc)


def test_long_thin_plate_flagged_for_warpage_and_plate_cut_eligible(rs):
    plate = trimesh.creation.box([1200, 100, 2])
    plan = production_plan([part("PL-1", plate)], rs.dfm, rs, volume_per_month=1000)
    row, im = _opt(plan, "PL-1", "injection_moulding")
    w = [f for f in im["findings"] if f["check"] == "dfm.warpage"]
    assert w and w[0]["status"] == "WARN" and w[0]["rule_id"] == "DFM-PRC-IM" and "600:1" in w[0]["message"]
    assert im["status"] == "feasible_with_changes"
    assert row["geometry"]["plate"] and row["geometry"]["plate_thickness_mm"] == pytest.approx(2.0)
    _, cut = _opt(plan, "PL-1", "cnc_laser_plate_cut")
    assert cut["status"] == "feasible"
    _, tube = _opt(plan, "PL-1", "purchased_tube")
    assert tube["status"] == "infeasible" and any(f["check"] == "dfm.shape" and f["rule_id"] == "DFM-PRC-TUBE" for f in tube["findings"])


def test_tube_is_feasible_as_purchased_tube_and_bought(rs):
    plan = production_plan([part("T-1", trimesh.creation.annulus(r_min=8, r_max=9, height=600, sections=64))], rs.dfm, rs,
                           volume_per_month=1000, prefer="purchased_tube")
    row, o = _opt(plan, "T-1", "purchased_tube")
    assert o["status"] == "feasible" and row["chosen_process"] == "purchased_tube" and row["make_buy"] == "buy"
    assert o["facts"]["tube"]["od_mm"] == pytest.approx(18, abs=1e-3)


def test_envelope_too_large_is_infeasible_with_rule_id(rs):
    big = trimesh.creation.box([2000, 300, 300])
    plan = production_plan([part("B-1", big)], rs.dfm, rs, volume_per_month=1000)
    _, im = _opt(plan, "B-1", "injection_moulding")
    env = [f for f in im["findings"] if f["check"] == "dfm.envelope"]
    assert im["status"] == "infeasible" and env and env[0]["status"] == "FAIL" and env[0]["rule_id"] == "DFM-PRC-IM"
    assert "1400" in env[0]["message"] and env[0]["location_mm"] is not None
    _, fdm = _opt(plan, "B-1", "fdm_farm")
    assert fdm["status"] == "infeasible"


def test_hardware_is_bought_and_no_feasible_process_is_reported(rs):
    screw = trimesh.creation.cylinder(radius=1.5, height=12, sections=24)
    plan = production_plan([part("H-1", screw)], rs.dfm, rs, volume_per_month=1000)
    assert plan["parts"][0]["category"] == "purchased_hardware" and plan["parts"][0]["rule_id"] == "DFM-ASM-001"


# ---------------------------------------------------------------- cost ranking vs break-even
def test_ranking_flips_when_volume_crosses_break_even(rs):
    """A solid 100 x 60 x 20 block: FDM (no tooling, long cycle) vs EPP moulding (tooling, short cycle). Below the computed
    break-even FDM ranks first, above it EPP; one tool set at both volumes, so the closed-form break-even is exact."""
    blk = part("K-1", trimesh.creation.box([100, 60, 20]))
    base = production_plan([blk], rs.dfm, rs, volume_per_month=100)
    be = next(b for b in base["parts"][0]["break_even"] if {b["a"], b["b"]} == {"fdm_farm", "epp_foam_moulding"})
    n = be["aircraft_per_month"]
    assert be["below"] == "fdm_farm" and be["above"] == "epp_foam_moulding" and n > 0
    lo = production_plan([blk], rs.dfm, rs, volume_per_month=n * 0.5, scenarios=[])
    hi = production_plan([blk], rs.dfm, rs, volume_per_month=n * 2.0, scenarios=[])
    rk = lambda p: [x for x in p["parts"][0]["ranking"] if x in ("fdm_farm", "epp_foam_moulding")]
    assert rk(lo) == ["fdm_farm", "epp_foam_moulding"] and rk(hi) == ["epp_foam_moulding", "fdm_farm"]
    for p in (lo, hi):
        _, epp = _opt(p, "K-1", "epp_foam_moulding")
        assert epp["cost"]["tool_sets"] == 1
    # at the break-even the two mid estimates are equal
    eq = production_plan([blk], rs.dfm, rs, volume_per_month=n, scenarios=[])
    a = _opt(eq, "K-1", "fdm_farm")[1]["cost"]["unit_mid_eur"]
    b = _opt(eq, "K-1", "epp_foam_moulding")[1]["cost"]["unit_mid_eur"]
    assert a == pytest.approx(b, rel=1e-3)


def test_capacity_and_assembly_model(rs):
    parts = [part("A-1", trimesh.creation.box([100, 60, 20])), part("A-2", trimesh.creation.box([100, 60, 20]))]
    parts[1].geometry["bbox_mm"] = [-50, -30, 10, 50, 30, 30]      # touching A-1 (z 10 = its top): one joint
    plan = production_plan(parts, rs.dfm, rs, volume_per_month=3000)
    a = plan["assembly"]
    pl = rs.dfm.plant
    takt = pl.shifts_per_day_count * pl.hours_per_shift_h * pl.working_days_per_month_count * 3600 / 3000
    assert a["takt_s"] == pytest.approx(takt, abs=0.1) and a["joints"]["bonded_or_joined"] == 1
    fx = [f for f in a["fixtures"] if f["id"].startswith("FIX-BOND")]
    assert fx and fx[0]["quantity_in_loop"] == math.ceil(rs.dfm.assembly.bond_cure_s / takt)
    assert [s["aircraft_per_month"] for s in plan["scenarios"]] == [1000, 3000, 5000]
    assert "DFM-PLANT-001" in plan["rule_ids_used"] and plan["placeholder_rules"]
    csv_text = plan_csv(plan)
    assert csv_text.splitlines()[0] == ",".join(CSV_HEADER)
    assert "Not a quote" in plan["disclaimer"] and "not an airworthiness" in plan["disclaimer"]


def test_errors_are_loud(rs):
    blk = part("E-1", trimesh.creation.box([10, 10, 10]))
    with pytest.raises(DfmError) as e:
        production_plan([blk], None, rs, volume_per_month=10)
    assert e.value.code == "DFM_RULES_MISSING" and e.value.hint
    with pytest.raises(DfmError) as e:
        production_plan([blk], rs.dfm, rs, volume_per_month=10, prefer="unicorn_process")
    assert e.value.code == "UNKNOWN_PROCESS"
    with pytest.raises(DfmError) as e:
        production_plan([blk], rs.dfm, rs, volume_per_month=0)
    assert e.value.code == "BAD_VOLUME"


# ---------------------------------------------------------------- rule file validation
def test_dfm_rule_file_validation(texts, schema_dir):
    t = dict(texts)
    t["dfm_processes.yaml"] = t["dfm_processes.yaml"].replace("tooling_cost_min_eur: 15000", "tooling_cost_min_eur: 900000")
    rs, issues = validate_texts(t, schema_dir)
    err = [i for i in issues if i.severity == "ERROR"]
    assert rs is None and any(i.rule_id == "DFM-PRC-IM" and "tooling_cost_min_eur" in i.message for i in err)
    t = dict(texts)
    t["dfm_processes.yaml"] = t["dfm_processes.yaml"].replace("  - {rule_id: DFM-MAT-EPS20, version: 1, description: EPS bead price 20 g/l (placeholder)., material: eps_20, price_eur_per_kg: 3}\n", "")
    rs, issues = validate_texts(t, schema_dir)
    err = [i for i in issues if i.severity == "ERROR"]
    assert rs is None and any(i.rule_id == "DFM-PRC-EPP" and "eps_20" in i.message and i.source == "crossref" for i in err)
    t = dict(texts)
    del t["dfm_processes.yaml"]
    rs, issues = validate_texts(t, schema_dir)
    assert rs is not None and rs.dfm is None
    assert any(i.file == "dfm_processes.yaml" and i.severity == "WARNING" for i in issues)


# ---------------------------------------------------------------- API
def test_production_api_on_upload(tmp_path):
    from test_api import CAD
    import shutil
    from fastapi.testclient import TestClient
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "P"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    r = c.get(f"/api/uploads/{u['id']}/production")
    assert r.status_code == 409 and r.json()["detail"].startswith("PRODUCTION_NOT_READY")
    a = u["ingest"]["analysis"]
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                                                    "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "alice"})
    r = c.get(f"/api/uploads/{u['id']}/production", params={"volume_per_month": 3000})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["volume"]["aircraft_per_month"] == 3000 and p["parts"][0]["part_no"] == "WNG-001"
    assert {o["process"] for o in p["parts"][0]["options"]} >= {"fdm_farm", "epp_foam_moulding", "injection_moulding", "purchased_tube"}
    assert all(f["rule_id"] for o in p["parts"][0]["options"] for f in o["findings"])
    assert "Not a quote" in p["disclaimer"]
    assert c.get(f"/api/uploads/{u['id']}/production", params={"process": "nope"}).status_code == 422
    assert c.get(f"/api/uploads/{u['id']}/production", params={"volume": 12000, "volume_per_month": 1}).status_code == 422
    s = c.post(f"/api/uploads/{u['id']}/production/assumptions", json={"volume_per_month": 5000, "process": "epp_foam_moulding",
                                                                      "updated_by": "bob"})
    assert s.status_code == 201 and s.json()["current"]["by"] == "bob" and s.json()["current"]["at"]
    p2 = c.get(f"/api/uploads/{u['id']}/production").json()
    assert p2["volume"]["aircraft_per_month"] == 5000 and p2["preferred_process"] == "epp_foam_moulding"
    assert p2["assumptions"]["stored"]["by"] == "bob"
    md = c.get(f"/api/uploads/{u['id']}/production", params={"format": "md"})
    assert md.status_code == 200 and "Not a quote" in md.text and "PLACEHOLDER" in md.text
    csv_r = c.get(f"/api/uploads/{u['id']}/production", params={"format": "csv"})
    assert csv_r.text.splitlines()[0] == ",".join(CSV_HEADER)
    assert c.post(f"/api/uploads/{u['id']}/production/assumptions", json={"volume_per_month": 1, "process": "nope", "updated_by": "x"}).status_code == 422


def test_production_api_on_design_and_package(tmp_path):
    """Seeded READY design (no CAD generation): printed segment + spar tube (mirrored wing: qty x2) + screw; plan, stored
    assumptions and the package files production_plan.md / .csv with manifest hashes."""
    import hashlib
    import io
    import shutil
    import zipfile
    from fastapi.testclient import TestClient
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    from dronecad.geometry.gltf import PartGeo, export_glb
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    seg = trimesh.creation.box([200, 300, 20]); seg.apply_translation([100, 150, 0])
    tube = trimesh.creation.annulus(r_min=8, r_max=9, height=600, sections=64)
    tube.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0])); tube.apply_translation([60, 300, 0])
    screw = trimesh.creation.cylinder(radius=1.5, height=12, sections=24); screw.apply_translation([60, 20, 12])
    meshes = {"WNG-001-S01": seg, "WNG-001-SPAR": tube, "WNG-001-M3": screw}
    with app.state.sm() as s:
        pr = Project(name="Prod"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "wing"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=app.state.rules.active.ruleset_id,
                   options={}, summary={"mirror_factor": 2, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        for no, kind, mat, std in (("WNG-001-S01", "print_segment", "petg", False), ("WNG-001-SPAR", "spar_tube", "cf_tube_pultruded", True),
                                   ("WNG-001-M3", "fastener", "stainless_a2", True)):
            m = meshes[no]
            s.add(DesignPart(design_id=d.id, part_no=no, name=no, kind=kind, material_id=mat, process="print", standard=std, qty=1,
                             volume_m3=m.volume * 1e-9, bbox_mm=[float(v) for v in m.bounds.flatten()]))
        s.commit()
        did = d.id
    out = st.state_dir / "designs" / str(did)
    (out / "package").mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], out / "model.glb")
    (out / "package" / "design_document.md").write_text("# Design document\n")
    (out / "package" / "findings.csv").write_text("status,check,rule_id,rule_version,part_no,location_mm,message,suggested_fix\n")
    (out / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    c = TestClient(app)
    p = c.get(f"/api/designs/{did}/production", params={"volume_per_month": 1000}).json()
    rows = {r["part_no"]: r for r in p["parts"]}
    assert set(rows) == set(meshes) | {"WNG-001-S01-P"}                    # the handed segment also gets its own port part number (WI-HAND-001)
    assert rows["WNG-001-SPAR"]["qty"] == 2 and rows["WNG-001-SPAR"]["geometry"]["tube"]["od_mm"] == pytest.approx(18, abs=1e-3)
    assert rows["WNG-001-M3"]["category"] == "purchased_hardware" and rows["WNG-001-M3"]["make_buy"] == "buy"
    assert rows["WNG-001-S01"]["chosen_process"] and rows["WNG-001-S01"]["ranking"]
    assert p["assembly"]["joints"]["fastened"] == 2                               # the screw, mirrored
    assert c.post(f"/api/designs/{did}/production/assumptions", json={"volume_per_month": 5000, "updated_by": "carol"}).status_code == 201
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    names = set(z.namelist())
    md_name = next(n for n in names if n.endswith("production_plan.md"))
    md = z.read(md_name).decode()
    assert "5,000 aircraft/month" in md and "Not a quote" in md and "carol" in md
    assert any(n.endswith("production_plan.csv") for n in names)
    man = json.loads((out / "package" / "manifest.json").read_text())
    assert man["files"]["production_plan.md"] == hashlib.sha256((out / "package" / "production_plan.md").read_bytes()).hexdigest()


# ---------------------------------------------------------------- regressions from the real customer file (Internal structure.STEP)
def _step_block(roll=1):
    """Lower step (x 0..20, z 0..3) next to a tall block (x 20..40, z 0..12): fully demouldable along Z (no undercut). With the
    vertex order rolled by one, the first R2 sample of the lower top face sits exactly on its x = 20 edge, where the ray up
    the step wall grazes the tall block's top-face edge."""
    a = trimesh.creation.box(bounds=[[0, 0, 0], [20, 10, 3]])
    b = trimesh.creation.box(bounds=[[20, 0, 0], [40, 10, 12]])
    m = trimesh.util.concatenate([a, b])
    return trimesh.Trimesh(m.vertices, np.roll(m.faces, roll, axis=1), process=False)


def test_no_false_undercut_from_a_sample_on_a_step_edge():
    from dronecad.dfm.geometry import GeoConfig, pull_report, undercuts
    for roll in (0, 1, 2):
        m = _step_block(roll)
        for cfg in (GeoConfig(), GeoConfig(max_visibility_rays=4)):          # 4 rays: one sample per triangle (the old 100 mm2 case)
            frac, _ = undercuts(m, "z", cfg)
            assert not frac.any(), (roll, cfg.max_visibility_rays)
            assert pull_report(m, "z", [1.0], cfg)["undercut_area_mm2"] == 0.0


def test_tube_shape_without_side_faces_does_not_crash():
    from dronecad.dfm.geometry import tube_shape
    m = trimesh.Trimesh(np.array([[0, 0, 0], [100, 10, 10.0]]), np.zeros((0, 3), int), process=False)
    r = tube_shape(m, np.eye(3), np.array([100.0, 10, 10]), np.array([50.0, 5, 5]))    # was: ValueError zero-size array
    assert r["is_tube"] is False


def test_not_costed_parts_are_listed_with_their_reason_not_priced(rs):
    blk = trimesh.creation.box([120, 80, 40])
    sheet = trimesh.Trimesh(np.array([[0, 0, 0], [300, 0, 0], [300, 200, 0], [0, 200, 0.0]]), np.array([[0, 1, 2], [0, 2, 3]]))
    parts = [part("P-1", blk), PartIn("S-1", "open skin", geometry=None, not_costed="not costed: open surface (B091, no volume)"),
             PartIn("S-2", "sheet", geometry=analyse(sheet, "z", [1.0]).to_dict(), not_costed="not costed: open surface (B092)")]
    plan = production_plan(parts, rs.dfm, rs, volume_per_month=1000)
    rows = {r["part_no"]: r for r in plan["parts"]}
    for no in ("S-1", "S-2"):
        assert rows[no]["category"] == "not_costed" and rows[no]["options"] == [] and "open surface" in rows[no]["reason"]
        assert no in plan["totals"]["not_costed"] and "open surface" in plan["totals"]["not_costed_reasons"][no]
        assert all(no in s["not_costed"] for s in plan["scenarios"])
    assert rows["P-1"]["category"] not in ("not_costed", "no_feasible_process")
    assert all(math.isfinite(v) and v > 0 for v in plan["totals"]["parts_cost_eur_per_aircraft"])
    md = plan_markdown(plan, "t")
    assert "## Not costed" in md and "S-1" in md
    plan_csv(plan)


def test_confirmed_hardware_role_is_bought(rs):
    pin = trimesh.creation.cylinder(radius=3, height=40, sections=24)                  # 40 mm: above the 25 mm size rule
    plan = production_plan([part("H-2", pin, kind="hardware")], rs.dfm, rs, volume_per_month=1000)
    assert plan["parts"][0]["category"] == "purchased_hardware"


def _mirror_y(m, plane):
    v = m.vertices.copy()
    v[:, 1] = 2 * plane - v[:, 1]
    return trimesh.Trimesh(v, m.faces[:, ::-1], process=False)


def test_identical_and_mirrored_parts_share_tools(rs):
    """92-body customer file: every body got its own tool (81-119 tool sets) and machines were summed per part. Identical parts
    share one tool; a mirror pair (here about Y = 300 mm, not Y = 0, so the bbox test alone misses it) shares a family mould where
    moulding.yaml allows it; machines come from the summed hours."""
    from dronecad.app.production_service import family_mould_processes
    # a chiral block (one raised top corner): its mirror image is not a translated copy, so it needs its own tool or a family mould
    v = np.array([[0, 0, 0], [60, 0, 0], [60, 40, 0], [0, 40, 0], [0, 0, 20], [60, 0, 20], [60, 40, 35], [0, 40, 20]], float)
    left = trimesh.convex.convex_hull(v)
    left.apply_translation([0, 400, 0])
    right = _mirror_y(left, 300.0)
    blk = trimesh.creation.box([120, 80, 40])
    b1, b2 = blk.copy(), blk.copy()
    b1.apply_translation([500, 0, 0])
    b2.apply_translation([800, 0, 0])
    parts = [part("L", left), part("R", right), part("B1", b1), part("B2", b2)]
    fam = family_mould_processes(rs)
    assert "injection_moulding" in fam and "epp_foam_moulding" in fam
    plan = production_plan(parts, rs.dfm, rs, volume_per_month=1000, prefer="epp_foam_moulding", mirror_pairs=[["L", "R"]],
                           family_mould_processes=fam)
    assert plan["mirror_pairs"] == [["L", "R"]]
    t = plan["totals"]
    assert {r["chosen_process"] for r in plan["parts"]} == {"epp_foam_moulding"}
    kinds = {tuple(g["parts"]): g["kind"] for g in t["tool_groups"]}
    assert kinds[("L", "R")].startswith("family mould") and kinds[("B1", "B2")] == "one tool for 2 identical parts"
    assert t["tool_sets"] == 2 and t["tool_sets_if_dedicated"] == 4
    assert t["tooling_eur"][0] < t["tooling_eur_if_dedicated"][0]
    assert t["machines_needed"] <= t["machines_needed_if_dedicated"]
    bp = next(b for b in t["by_process"] if b["process"] == "epp_foam_moulding")
    assert bp["tool_sets"] == 2 and bp["tool_sets_if_dedicated"] == 4
    assert t["parts_cost_eur_per_aircraft"][0] < sum(r["options"][0]["cost"]["unit_eur"][1] for r in plan["parts"]) * 10
    # without the known pair the generic test (plane Y = 0) finds none and the mirror parts keep their own tools
    p2 = production_plan(parts, rs.dfm, rs, volume_per_month=1000, prefer="epp_foam_moulding", family_mould_processes=fam)
    assert p2["mirror_pairs"] == [] and p2["totals"]["tool_sets"] == 3
    # a process whose family rule does not allow family moulds: the hands stay separate
    p3 = production_plan(parts, rs.dfm, rs, volume_per_month=1000, prefer="epp_foam_moulding", mirror_pairs=[["L", "R"]],
                         family_mould_processes=set())
    assert p3["totals"]["tool_sets"] == 3


def test_upload_exclusions_and_importer_mirror_pairs():
    from types import SimpleNamespace as NS
    from dronecad.app.production_service import upload_exclusions, upload_mirror_pairs
    bodies = [{"index": 0, "label": "B001", "kind": "solid", "status": "OK", "volume_mm3": 10.0, "n_faces": 6},
              {"index": 1, "label": "B002", "kind": "surface", "status": "OPEN_SURFACE", "volume_mm3": None, "n_faces": 1},
              {"index": 2, "label": "B003", "kind": "solid", "status": "INVALID", "volume_mm3": 5.0, "n_faces": 643},
              {"index": 3, "label": "B004", "kind": "solid", "status": "INVALID", "volume_mm3": 5.0, "n_faces": 9}]
    parts = [NS(part_no=f"ASM-001-B{i + 1:03d}", volume_trusted=i in (0, 3)) for i in range(4)]
    up = NS(ingest={"assembly": {"bodies": bodies, "mirror_pairs": [{"a": 0, "b": 3}, {"a": 1, "b": 9}]}},
            confirm={"bodies": [{"index": 3, "accept_volume": True}]}, parts=parts)
    ex = upload_exclusions(up)
    assert set(ex) == {"ASM-001-B002", "ASM-001-B003"}
    assert ex["ASM-001-B002"].startswith("not costed: open surface") and ex["ASM-001-B003"].startswith("not costed: invalid body")
    assert upload_mirror_pairs(up) == [["ASM-001-B001", "ASM-001-B004"]]


def test_one_unmeasurable_part_does_not_abort_the_plan(rs, tmp_path, monkeypatch):
    import dronecad.app.production_service as ps
    from dronecad.geometry.gltf import PartGeo, export_glb
    a, b = trimesh.creation.box([50, 40, 30]), trimesh.creation.box([60, 40, 30])
    b.apply_translation([200, 0, 0])
    glb = tmp_path / "model.glb"
    export_glb([PartGeo("P-1", a), PartGeo("P-2", b)], glb)
    real = ps.analyse

    def boom(m, *a_, **k):
        if float(m.extents.max()) > 55.0:                       # the 60 mm box (GLB float32 round trip)
            raise ValueError("zero-size array to reduction operation maximum which has no identity")
        return real(m, *a_, **k)
    monkeypatch.setattr(ps, "analyse", boom)
    monkeypatch.setenv("DRONECAD_WORKERS", "1")                      # the stand-in lives in this process only (worker processes import the real one)
    ps._MEM.clear()
    geo = ps.measure(glb, ["P-1", "P-2"], "auto", [1.0], None)
    assert "error" in geo["P-2"] and "MEASUREMENT_FAILED" in geo["P-2"]["error"] and "error" not in geo["P-1"]
    g, notes = ps._split_geo(geo["P-2"])
    assert g is None and "could not be measured" in notes[0]
    ps._MEM.clear()


def test_confirmed_spar_tube_role_is_bought_as_tube_when_feasible(rs):
    """Real file: 980 mm, 18 x 1 mm carbon spars (confirmed role spar_tube) were planned as 'injection moulded', the cheapest mid
    estimate. A confirmed spar_tube role takes purchased tube stock whenever that is feasible, and says what was cheaper."""
    t = trimesh.creation.annulus(r_min=8.0, r_max=9.0, height=980.0, sections=48)
    plan = production_plan([part("SP-1", t, kind="spar_tube"), part("SP-2", t)], rs.dfm, rs, volume_per_month=1000)
    rows = {r["part_no"]: r for r in plan["parts"]}
    assert rows["SP-1"]["chosen_process"] == "purchased_tube" and rows["SP-1"]["make_buy"] == "buy"
    assert rows["SP-1"]["reason"].startswith("Confirmed role spar_tube")
    p2 = production_plan([part("SP-1", t, kind="spar_tube")], rs.dfm, rs, volume_per_month=1000, prefer="injection_moulding")
    assert "injection_moulding" in rows["SP-2"]["ranking"] and rows["SP-2"]["ranking"][0] != "purchased_tube"   # the old outcome
    assert p2["parts"][0]["chosen_process"] == "injection_moulding"                         # an explicit request still wins
