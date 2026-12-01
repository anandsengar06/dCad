import csv
import io
import shutil
import xml.dom.minidom as minidom
import zipfile

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def pkg(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("docs")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Docs"}).json()["id"]
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("f.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"}).json()
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d['id']}/export").content))
    return z


def test_documents_are_in_the_package_and_manifest(pkg):
    names = set(pkg.namelist())
    for n in ("nomenclature.csv", "wireframe_3view.svg", "exploded_view.svg", "design_document.md", "assembly_instructions.md"):
        assert n in names
    assert "nomenclature.csv" in pkg.read("manifest.json").decode()


def test_nomenclature_is_hierarchical_in_plain_words_and_matches_the_bom(pkg):
    rows = list(csv.DictReader(io.StringIO(pkg.read("nomenclature.csv").decode())))
    asm = [r for r in rows if r["level"] == "0"]
    sub = [r for r in rows if r["level"] == "1"]
    items = [r for r in rows if r["level"] == "2"]
    assert asm and all(r["item"].isdigit() for r in asm) and sub and all(r["item"].count(".") == 1 for r in sub)
    assert all(r["item"].count(".") == 2 and r["item"].startswith(r["item"].rsplit(".", 1)[0] + ".") for r in items)
    assert any(r["name"] == "Fuselage segment 1" for r in items)                          # plain words, not FUS-001-S01
    assert not any(r["name"].startswith(("FUS-", "WNG-")) for r in rows)
    bom = list(csv.DictReader(io.StringIO(pkg.read("bom.csv").decode())))
    assert {r["part_no"] for r in items} == {r["part_no"] for r in bom if not r["part_no"].startswith("TOTAL")}
    assert float(asm[0]["mass_g_total"]) == pytest.approx(sum(float(r["mass_g_total"]) for r in items), abs=0.05)


def test_svgs_are_well_formed_and_show_geometry(pkg):
    for n in ("wireframe_3view.svg", "exploded_view.svg"):
        doc = minidom.parseString(pkg.read(n))
        assert len(doc.getElementsByTagName("path")) > 0
    assert "TOP" in pkg.read("wireframe_3view.svg").decode()


def test_design_and_assembly_docs_trace_rules_and_carry_the_disclaimer(pkg):
    dd = pkg.read("design_document.md").decode()
    assert "airworthiness certification" in dd and "STR-" in dd and "DRAFT" in dd
    ai = pkg.read("assembly_instructions.md").decode()
    assert "1." in ai and "airworthiness" in ai
    assert "Fuselage segment 1 (FUS-001-S01)" in ai


def test_balance_section_and_findings_rows_are_in_the_package(pkg):
    dd = pkg.read("design_document.md").decode()
    assert dd.count("## 7. Centre of gravity and balance") == 1 and "Rule checks only" in dd
    assert "not a wing" in dd                                   # a fuselage-only design has no MAC: said so, not hidden
    rows = list(csv.DictReader(io.StringIO(pkg.read("findings.csv").decode())))
    bal = {r["check"]: r for r in rows if r["check"].startswith("balance.")}
    assert bal["balance.cg_envelope"]["status"] == "WARN" and bal["balance.cg_envelope"]["rule_id"] == "BAL-CG-001"
    assert bal["balance.total_mass"]["rule_id"] == "BAL-MASS-001" and "balance.json" in pkg.namelist()
