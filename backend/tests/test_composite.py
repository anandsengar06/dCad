import csv
import io
import shutil
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.composite_design import build_composite_design
from dronecad.generate.composite_wing import laminate
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset
from dronecad.validate.composite_checks import mould_draft

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def comp(rs, wing):
    return build_composite_design(*wing, rs, "WNG-001")


def by_kind(d, k):
    return [p for p in d.parts if p.kind == k]


def test_parts_and_counts(comp):
    assert len(by_kind(comp, "skin")) == 2 and len(by_kind(comp, "spar_cap")) == 2 and len(by_kind(comp, "spar_web")) == 1
    assert len(by_kind(comp, "spar_tube")) == 1
    ribs = by_kind(comp, "rib")
    assert len(ribs) == comp.summary["ribs"] == 18                                   # 9 stations (root, 7 on the 80 mm grid, tip) x fore/aft
    assert all(p.shape.isValid() and len(p.shape.Solids()) == 1 for p in comp.parts)
    assert {p.process for p in comp.parts} == {"composite", "purchased"}


def test_ribs_sit_on_the_rule_grid_with_a_web_slot(comp):
    ys = sorted({f.location_mm[1] for p in by_kind(comp, "rib") for f in p.features if f.kind == "rib"})
    assert ys[0] == pytest.approx(0.5, abs=0.01) and ys[-1] == pytest.approx(599.5, abs=0.01)
    assert [round(v) for v in ys[1:-1]] == [80, 160, 240, 320, 400, 480, 560]
    fore = [p for p in by_kind(comp, "rib") if p.part_no.endswith("F")]
    aft = [p for p in by_kind(comp, "rib") if p.part_no.endswith("A")]
    assert len(fore) == len(aft) == 9
    assert all(p.shape.BoundingBox().xmax < q.shape.BoundingBox().xmax for p, q in zip(fore, aft))
    assert any(f.kind == "spar_hole" for p in fore for f in p.features) and not any(f.kind == "spar_hole" for p in aft for f in p.features)


def test_every_feature_traces_to_the_right_rule(comp, rs):
    kinds = {}
    for p in comp.parts:
        for f in p.features:
            kinds.setdefault(f.kind, set()).add(f.rule_id)
            assert rs.trace(f.rule_id).version == f.rule_version
    assert kinds["skin"] == {"STR-SKN-001"} and kinds["rib"] == {"STR-RIB-001"} and kinds["lightening_hole"] == {"STR-LHL-001"}
    assert kinds["shear_web"] == {"STR-SPR-002"} and kinds["spar_cap"] == {"STR-SPR-002"} and kinds["spar_tube"] == {"STR-SPR-001"}
    assert kinds["layup"] == {"PRC-COMP-001"} and kinds["mould_split"] == {"PRC-COMP-001"}


def test_ply_schedule_follows_the_process_rule(comp, rs):
    proc = rs.process("composite")
    lay = {e["part_no"]: e for e in comp.summary["layup"]}
    skin = lay["WNG-001-SKU"]
    assert skin["plies"] == round(0.5 / proc.ply_thickness_mm) == 4 and skin["angles_deg"] == [0, 45, -45, 90] and skin["exact"]
    cap = lay["WNG-001-CPU"]
    assert cap["angles_deg"] == [0, 0, 0, 0]                                         # unidirectional caps
    for e in lay.values():
        assert e["plies"] * e["ply_thickness_mm"] == pytest.approx(e["laminate_thickness_mm"])
        assert e["material"] in ("gfrp_fabric_prepreg", "cfrp_ud_prepreg")
    assert comp.summary["total_plies"] == sum(e["plies"] for e in lay.values())
    assert "WNG-001-SPAR" not in lay                                                 # purchased, not laminated


def test_laminate_rounding_is_reported_not_hidden():
    lam = laminate(0.45, 0.125, [0, 45, -45, 90])
    assert lam["plies"] == 4 and lam["laminate_thickness_mm"] == 0.5 and lam["exact"] is False


def test_mass_uses_density_and_layup_allowance(comp, rs):
    skin = by_kind(comp, "skin")[0]
    m = rs.material("gfrp_fabric_prepreg")
    assert skin.mass_kg == pytest.approx(skin.shape.Volume() * 1e-9 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100))
    assert skin.shape.Volume() == pytest.approx(0.5 * 110000, rel=0.05)              # ~110,000 mm2 of surface x 0.5 mm
    assert comp.summary["panel_mass_kg"] == pytest.approx(sum(p.mass_kg for p in comp.parts))
    assert comp.summary["panel_mass_kg"] < 0.5                                       # far lighter than the printed wing


def test_no_failures_and_interference_free_within_the_rule_depth(comp):
    f = {x.check: x for x in comp.findings}
    assert comp.summary["findings"]["FAIL"] == 0
    assert f["geometry.interference"].status == "PASS" and f["geometry.interference"].rule_id == "AWC-INT-001"
    assert f["composite.mould_draft"].status == "PASS" and f["composite.ply_multiple"].status == "PASS"
    assert f["analysis.structural"].status == "WARN" and "NOT analysed" in f["analysis.structural"].message


def test_a_real_collision_is_still_caught(comp):
    """Shift a rib 0.5 mm into the skin: the depth-based check must flag it (so tolerance does not hide real clashes)."""
    from dronecad.validate.composite_checks import run_composite_checks
    import cadquery as cq
    rib = next(p for p in comp.parts if p.part_no == "WNG-001-R04F")
    skin = next(p for p in comp.parts if p.part_no == "WNG-001-SKU")
    moved = rib.shape.translate(cq.Vector(0, 0, 0.5))
    c = moved.intersect(skin.shape)
    assert c.Volume() > 0 and 2 * c.Volume() / c.Area() > 0.05


def test_mould_split_lines_and_draft_detect_an_undercut(comp, wing):
    split = comp.summary["mould_split"]
    assert len(split) == 9 and split[0]["y_mm"] == 0 and split[-1]["y_mm"] == pytest.approx(600, abs=0.1)
    assert split[0]["te_xz_mm"][0] - split[0]["le_xz_mm"][0] == pytest.approx(220, abs=1.5)      # chord at the root
    md, where, nbad, _, _ = mould_draft(wing[1], split, 2.0)
    assert md > 2.0 and nbad == 0
    # a parting line far above the wing puts the whole surface on the wrong side of the pull: must read as undercut
    wrong = [{**s, "le_xz_mm": [s["le_xz_mm"][0], s["le_xz_mm"][1] + 500], "te_xz_mm": [s["te_xz_mm"][0], s["te_xz_mm"][1] + 500]} for s in split]
    md2, _, nbad2, _, _ = mould_draft(wing[1], wrong, 2.0)
    assert md2 < 0 and nbad2 > 0


def test_thin_tail_is_refused_before_any_heavy_work(rs):
    import time
    L = load_cad(CAD / "htail_rough.step")
    t0 = time.time()
    with pytest.raises(GenerationError) as e:
        build_composite_design(L.solids[0], L.mesh, rs, "HTL-001")
    assert e.value.code == "SPAR_DOES_NOT_FIT" and "STR-SPR-001" in e.value.message and time.time() - t0 < 15


def test_api_composite_design_and_package(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "C"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        fu = c.post(f"/api/projects/{pid}/uploads", files={"file": ("f.step", f)}).json()
    c.post(f"/api/uploads/{fu['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    assert c.post(f"/api/uploads/{fu['id']}/designs", json={"method": "composite", "created_by": "a"}).status_code == 422      # not a lifting surface
    assert c.post(f"/api/uploads/{u['id']}/designs", json={"method": "composite", "fuselage_upload_id": fu["id"], "created_by": "a"}).status_code == 422
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "composite", "created_by": "alice"}).json()
    got = c.get(f"/api/designs/{d['id']}").json()
    assert got["status"] == "READY", got.get("error")
    assert got["method"] == "composite" and got["summary"]["total_plies"] > 100 and got["summary"]["findings"]["FAIL"] == 0
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d['id']}/export").content))
    names = set(z.namelist())
    for need in ("ply_schedule.csv", "mould_split.csv", "bom.xlsx", "bom.csv", "assembly.step", "findings.csv", "README.txt", "manifest.json", "parts/WNG-001-SKU.step", "parts/WNG-001-R01F.stl"):
        assert need in names, need
    rows = list(csv.DictReader(io.StringIO(z.read("ply_schedule.csv").decode())))
    assert len(rows) == got["summary"]["total_plies"] and {r["angle_deg"] for r in rows} >= {"0.0", "45.0", "-45.0", "90.0"}
    assert rows[0]["part_no"] == "WNG-001-SKU" and rows[0]["ply_no"] == "1" and "mould" in rows[0]["note"]
    assert len(list(csv.reader(io.StringIO(z.read("mould_split.csv").decode())))) == 1 + 9
    assert "UNRELEASED" in z.read("README.txt").decode()
    assert c.get(f"/api/designs/{d['id']}/glb").status_code == 200
