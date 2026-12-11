"""Mould-ready output (roadmap item 5, docs/MOULD_READY.md): wall-thickness map, vents, draft / wall viewer maps and the mould pack.

Hand-verifiable parts: a 20 mm block is all thick wall for injection (sink), a 4 mm EPP slab is all below the 6 mm EPP minimum
(bead fill), a 2 mm plate passes; vent counts follow the rule spacing exactly. The mould pack: deterministic, every issue carries a
rule id, the PLACEHOLDER warning and the disclaimer wording are in the summary sheet, the part STEP is the package STEP byte for byte,
the draft-corrected copy is included only after a person accepts it, and the original geometry is never changed.
"""
import hashlib
import io
import json
import math
import zipfile

import numpy as np
import pytest
import trimesh

from dronecad.moulding import draftfix, pack, wallmap
from dronecad.moulding.tooling import part_report
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG
from test_moulding import _app


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def rep(m, rs, **kw):
    kw.setdefault("part_no", "P-1")
    kw.setdefault("name", "part")
    kw.setdefault("family", "injection")
    kw.setdefault("material_id", "abs")
    return part_report(m, rs=rs, **kw)


# ---------------------------------------------------------------- rules
def test_new_rules_load_and_are_placeholder(rs):
    M = rs.moulding
    assert {w.rule_id for w in M.wall} == {"MLD-WALL-INJ", "MLD-WALL-FOAM"} and {v.rule_id for v in M.vents} == {"MLD-VNT-INJ", "MLD-VNT-FOAM"}
    assert M.mould_pack.rule_id == "MLD-PACK-001" and "moulding.yaml" in rs.placeholder_files
    for rid in ("MLD-WALL-INJ", "MLD-WALL-FOAM", "MLD-VNT-INJ", "MLD-VNT-FOAM", "MLD-PACK-001"):
        assert rs.trace(rid).file == "moulding.yaml"
    text = (CONFIG / "rules" / "moulding.yaml").read_text()
    for key in ("min_wall_mm: 0.8", "spot_fail_area_pct: 25", "vent_spacing_mm: 50", "vent_size_mm: 0.4", "top_issues_count: 5"):
        line = next(x for x in text.splitlines() if key in x)
        assert "PLACEHOLDER" in line, line                                         # every new value is marked PLACEHOLDER


@pytest.mark.parametrize("old,new,needle,rid", [
    ("    max_wall_mm: 4.0 ", "    max_wall_mm: 0.5 ", "max_wall_mm must be larger than min_wall_mm", None),
    ("    min_wall_mm: 6.0 ", "    min_wall_mm: 2.0 ", "cannot fill with beads", "MLD-WALL-FOAM"),
    ("    max_wall_mm: 60 ", "    max_wall_mm: 90 ", "exceeds max_thickness_mm", "MLD-WALL-FOAM"),
    ("    vent_size_mm: 0.4 ", "    vent_size_mm: 3.5 ", "beads would escape", "MLD-VNT-FOAM"),
    ("    vent_kind: air_vent\n", "    vent_kind: steam_vent\n", "vent_kind must be 'air_vent'", None),
    ("  top_issues_count: 5 ", "  top_issues_count: 0 ", "less than the minimum of 1", None),
    ("  summary_format: html ", "  summary_format: pdf ", "pdf", None),
])
def test_bad_rule_value_refuses_to_load(texts, schema_dir, old, new, needle, rid):
    bad = dict(texts)
    assert old in bad["moulding.yaml"]
    bad["moulding.yaml"] = bad["moulding.yaml"].replace(old, new, 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None, "an invalid moulding.yaml must never be used"
    hit = [i for i in issues if i.file == "moulding.yaml" and needle in i.message]
    assert hit, [i.message for i in issues if i.file == "moulding.yaml"]
    if rid:
        assert any(i.rule_id == rid for i in hit)


def test_missing_wall_section_refuses_to_load(texts, schema_dir):
    bad = dict(texts)
    t = bad["moulding.yaml"]
    bad["moulding.yaml"] = t[:t.index("\nwall:\n")] + t[t.index("\nvents:\n"):]
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any("wall" in i.message for i in issues if i.file == "moulding.yaml")


# ---------------------------------------------------------------- wall map, vents
def test_thick_block_is_sink_risk_for_injection(rs):
    r, i = rep(trimesh.creation.box([100, 60, 20]), rs, pull="z")
    w = r["wall_map"]
    assert w["rule_id"] == "MLD-WALL-INJ" and w["min_mm"] == pytest.approx(20, abs=0.05) and w["thick_pct"] > 50
    f = next(f for f in r["findings"] if f["check"] == "mould.wall_thick")
    assert f["status"] == "FAIL" and f["rule_id"] == "MLD-WALL-INJ" and "sink" in f["message"] and f["location_mm"]
    assert len(i["wall_tri"]) == 12 and len(i["wall_samples"]) == w["valid"]


def test_thin_epp_slab_is_bead_fill_risk(rs):
    r, _ = rep(trimesh.creation.box([200, 100, 4]), rs, family="foam", material_id="epp_30", pull="z")
    f = next(f for f in r["findings"] if f["check"] == "mould.wall_thin")
    assert f["status"] == "FAIL" and f["rule_id"] == "MLD-WALL-FOAM" and "bead fill" in f["message"] and "6 mm" in f["message"]


def test_uniform_plate_passes_and_vent_counts_follow_rule(rs):
    r, _ = rep(trimesh.creation.box([100, 60, 2]), rs, pull="z")
    assert any(f["check"] == "mould.wall_map" and f["status"] == "PASS" for f in r["findings"])
    assert not any(f["check"] in ("mould.wall_thin", "mould.wall_thick", "mould.wall_uniformity") for f in r["findings"])
    v = r["vents"]
    L = r["parting"]["length_mm"]
    assert v["rule_id"] == "MLD-VNT-INJ" and v["parting_line_vents"] == math.ceil(L / 50 - 1e-9) and v["count"] == v["parting_line_vents"] + v["weld_line_vents"]
    f, _ = rep(trimesh.creation.box([300, 200, 30]), rs, family="foam", material_id="epp_30", pull="z")
    per = math.ceil(300 * 200 / 30 ** 2 - 1e-9)
    assert f["vents"]["rule_id"] == "MLD-VNT-FOAM" and f["vents"]["per_half"] == per and f["vents"]["count"] == 2 * per


def test_findings_carry_rule_ids_and_are_deterministic(rs):
    m = trimesh.creation.box([120, 80, 12])
    a, ia = rep(m, rs, pull="z")
    b, ib = rep(m.copy(), rs, pull="z")
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert np.array_equal(ia["wall_tri"], ib["wall_tri"]) and ia["wall_samples"] == ib["wall_samples"]
    assert all(f["rule_id"] for f in a["findings"])
    assert {"MLD-WALL-INJ", "MLD-VNT-INJ"} <= set(a["rule_ids_used"])


def test_original_geometry_unchanged(rs, tmp_path):
    m = trimesh.creation.box([100, 60, 20])
    before = draftfix.mesh_hash(m)
    r, i = rep(m, rs, pull="z", eject="-", draft_fix=True)
    report = {"parts": [r], "not_moulded": [], "placeholder_rules": True, "ruleset_id": rs.ruleset_id, "rule_ids_used": r["rule_ids_used"],
              "volume": {"aircraft_per_month": 1000}, "disclaimer": "x"}
    step = tmp_path / "src.step"
    step.write_bytes(b"ISO-10303-21; original")
    pack.write(tmp_path / "mould_pack", report, {"P-1": i}, rs.moulding, {"P-1": {"draft_fix": True, "by": "erin", "at": "t"}}, {"P-1": step}, "t")
    assert draftfix.mesh_hash(m) == before and np.allclose(m.extents, [100, 60, 20])
    assert step.read_bytes() == b"ISO-10303-21; original"
    assert (tmp_path / "mould_pack" / "P-1" / "P-1.step").read_bytes() == step.read_bytes()
    d = trimesh.load(tmp_path / "mould_pack" / "P-1" / "P-1_draft_corrected.stl")
    assert d.volume < m.volume - 1.0 and m.volume == pytest.approx(120000.0)        # the derived copy differs, the original does not


# ---------------------------------------------------------------- pack summary
def _report(rs, parts):
    reps, ints = [], {}
    for no, m, kw in parts:
        r, i = rep(m, rs, part_no=no, name=no, **kw)
        reps.append(r)
        ints[no] = i
    from dronecad.moulding.tooling import moulding_report
    return moulding_report(reps, rs, volume_per_month=1000, mirror_pairs=[], not_moulded=[]), ints


def test_pack_summary_status_issues_and_files(rs):
    good = trimesh.convex.convex_hull(np.array([[-50, -30, 0], [50, -30, 0], [50, 30, 0], [-50, 30, 0],
                                                          [-47, -27, 2], [47, -27, 2], [47, 27, 2], [-47, 27, 2]], float))
    report, _ = _report(rs, [("A-1", trimesh.creation.box([100, 60, 20]), {"pull": "z"})])
    s = pack.summary(report, rs.moulding, {})
    assert s["status"] == "needs_attention" and s["attention_count"] == len(s["issues"]) >= 1 and s["fail_count"] >= 1
    from dronecad.moulding.pack import top_issues
    assert s["top_issues"] == top_issues(s["issues"], rs.moulding.mould_pack.top_issues_count)
    assert s["issues"][0]["status"] == "FAIL" and all(g["rule_id"] and g["plain"] for g in s["issues"])
    assert s["files"][:2] == ["mould_pack_summary.html", "mould_pack.json"] and "A-1/A-1.step" in s["files"] and "A-1/parting_pull.json" in s["files"]
    assert not any("draft_corrected" in f for f in s["files"])
    assert s["placeholder_rules"] and "PLACEHOLDER" in s["placeholder_note"] and "not a structural analysis" in s["wording"]
    empty = pack.summary({**report, "parts": []}, rs.moulding, {})
    assert empty["status"] == "no_moulded_parts" and empty["attention_count"] == 0
    ok, _ = _report(rs, [("B-1", good, {"pull": "z", "eject": "-"})])
    so = pack.summary(ok, rs.moulding, {})
    assert so["parts"][0]["family"] == "injection" and so["status"] in ("ready", "needs_attention")
    assert so["attention_count"] == sum(1 for p in ok["parts"] for _ in {(f["check"], f["rule_id"]) for f in p["findings"] if f["status"] != "PASS"})


def test_pack_write_is_deterministic(rs, tmp_path):
    report, ints = _report(rs, [("A-1", trimesh.creation.box([100, 60, 8]), {"pull": "z"}),
                                ("F-1", trimesh.creation.box([300, 200, 30]), {"pull": "z", "family": "foam", "material_id": "epp_30"})])
    a = pack.write(tmp_path / "a" / "mould_pack", report, ints, rs.moulding, {}, {}, "t")
    b = pack.write(tmp_path / "b" / "mould_pack", report, ints, rs.moulding, {}, {}, "t")
    assert a == b and "A-1/A-1.step" in a and "F-1/wall_map.json" in a
    html = (tmp_path / "a" / "mould_pack" / "mould_pack_summary.html").read_text()
    assert "PLACEHOLDER" in html and "not a structural analysis" in html and "airworthiness" in html
    for p in report["parts"]:
        for f in p["findings"]:
            assert f["rule_id"] in html                                            # every finding's rule id is on the sheet
    pp = json.loads((tmp_path / "a" / "mould_pack" / "A-1" / "parting_pull.json").read_text())
    assert pp["pull"]["axis"] == "z" and pp["parting"]["rule_id"] == "MLD-PL-001" and pp["draft"]["rule_id"] == "MLD-DFT-INJ"
    wm = json.loads((tmp_path / "a" / "mould_pack" / "F-1" / "wall_map.json").read_text())
    assert wm["rule_id"] == "MLD-WALL-FOAM" and len(wm["samples_mm"]) == wm["valid"] and len(wm["samples_mm"][0]) == 4


# ---------------------------------------------------------------- API: design production pack
def test_api_design_mould_pack(tmp_path):
    from fastapi.testclient import TestClient
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    app, st = _app(tmp_path)
    box = trimesh.creation.box([120, 80, 20]); box.apply_translation([0, 0, 10])
    foam = trimesh.creation.box([300, 200, 40]); foam.apply_translation([0, 300, 20])
    screw = trimesh.creation.cylinder(radius=1.5, height=12, sections=24)
    meshes = {"FUS-001-A": box, "FUS-001-F": foam, "FUS-001-M3": screw}
    with app.state.sm() as s:
        pr = Project(name="D"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="f.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "fuselage"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=app.state.rules.active.ruleset_id,
                   options={}, summary={"mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        for no, mat, std in (("FUS-001-A", "abs", False), ("FUS-001-F", "epp_30", False), ("FUS-001-M3", "stainless_a2", True)):
            m = meshes[no]
            s.add(DesignPart(design_id=d.id, part_no=no, name=no, kind="fastener" if std else "rib", material_id=mat, process="print",
                             standard=std, qty=1, volume_m3=m.volume * 1e-9, bbox_mm=[float(v) for v in m.bounds.flatten()]))
        s.commit()
        did = d.id
    out = st.state_dir / "designs" / str(did)
    (out / "package" / "parts").mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], out / "model.glb")
    glb_before = hashlib.sha256((out / "model.glb").read_bytes()).hexdigest()
    (out / "package" / "parts" / "FUS-001-A.step").write_bytes(b"ISO-10303-21; exact part A\n")
    (out / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    (out / "package" / "findings.csv").write_text("status\n")
    c = TestClient(app)
    p = c.get(f"/api/designs/{did}/moulding/pack")
    assert p.status_code == 200, p.text
    j = p.json()
    assert j["status"] in ("ready", "needs_attention") and j["folder"] == "mould_pack" and j["written"] is False
    assert {x["part_no"] for x in j["parts"]} == {"FUS-001-A", "FUS-001-F"} and j["rule_id"] == "MLD-PACK-001"
    assert all(g["rule_id"] for g in j["top_issues"]) and len(j["top_issues"]) <= 5 and j["placeholder_rules"]
    v = c.get(f"/api/designs/{did}/moulding/viewer", params={"part": "FUS-001-F"}).json()
    n = len(v["classes"])
    assert len(v["draft_deg"]) == n and len(v["required_deg"]) == n and len(v["wall_mm"]) == n
    assert v["wall_rule"]["rule_id"] == "MLD-WALL-FOAM" and v["draft_rule"]["rule_id"] == "MLD-DFT-FOAM"
    # the production pack carries mould_pack/; no draft-corrected copy before anyone accepts it
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    names = set(z.namelist())
    pre = next(n_[:-len("mould_pack/mould_pack.json")] for n_ in names if n_.endswith("mould_pack/mould_pack.json"))
    for f in ("mould_pack_summary.html", "FUS-001-A/FUS-001-A.step", "FUS-001-A/parting_pull.json", "FUS-001-A/wall_map.json",
              "FUS-001-F/FUS-001-F.step", "FUS-001-F/wall_map.json"):
        assert pre + "mould_pack/" + f in names, f
    assert not any("draft_corrected" in n_ for n_ in names)
    assert z.read(pre + "mould_pack/FUS-001-A/FUS-001-A.step") == b"ISO-10303-21; exact part A\n"     # the package STEP, byte for byte
    html = z.read(pre + "mould_pack/mould_pack_summary.html").decode()
    assert "PLACEHOLDER" in html and "MLD-WALL-INJ" in html and "MLD-PACK-001" in html
    man = json.loads((out / "package" / "manifest.json").read_text())["files"]
    assert man["mould_pack/mould_pack.json"] == hashlib.sha256((out / "package" / "mould_pack" / "mould_pack.json").read_bytes()).hexdigest()
    assert c.get(f"/api/designs/{did}/moulding/pack").json()["written"] is True
    # accept the derived draft-corrected copy for part A: only then is it in the pack, and the source model is unchanged
    assert c.post(f"/api/designs/{did}/moulding/choices", json={"part_no": "FUS-001-A", "pull": "z", "eject": "-", "draft_fix": True,
                                                                "accepted_by": "erin"}).status_code == 201
    z2 = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    n2 = set(z2.namelist())
    assert pre + "mould_pack/FUS-001-A/FUS-001-A_draft_corrected.stl" in n2 and pre + "mould_pack/FUS-001-A/draft_correction_change.json" in n2
    assert not any("FUS-001-F_draft_corrected" in n_ for n_ in n2)
    chg = json.loads(z2.read(pre + "mould_pack/FUS-001-A/draft_correction_change.json"))
    assert chg["accepted"]["by"] == "erin" and "unchanged" in chg["note"]
    assert hashlib.sha256((out / "model.glb").read_bytes()).hexdigest() == glb_before
    assert z2.read(pre + "mould_pack/FUS-001-A/FUS-001-A.step") == b"ISO-10303-21; exact part A\n"
    pk = c.get(f"/api/designs/{did}/moulding/pack").json()
    assert pk["written"] is True and "FUS-001-A/FUS-001-A_draft_corrected.stl" in pk["files"]
    assert next(x for x in pk["parts"] if x["part_no"] == "FUS-001-A")["draft_accepted"] is True


def test_upload_export_zip_has_mould_pack(tmp_path):
    from fastapi.testclient import TestClient
    from dronecad.app.db import Part, Project, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    app, st = _app(tmp_path)
    box = trimesh.creation.box([120, 80, 4])
    with app.state.sm() as s:
        pr = Project(name="P"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="a.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "unknown"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="ASM-001-B001", name="lid", part_class="unknown", material_id="abs", process_family="injection_moulded",
                   bbox_mm=[float(v) for v in box.bounds.flatten()]))
        s.commit()
        uid = up.id
    d = st.state_dir / "uploads" / str(uid)
    d.mkdir(parents=True)
    export_glb([PartGeo("ASM-001-B001", box)], d / "model.glb")
    c = TestClient(app)
    names = set(zipfile.ZipFile(io.BytesIO(c.get(f"/api/uploads/{uid}/moulding/export").content)).namelist())
    assert "mould_pack/mould_pack_summary.html" in names and "moulding/moulding_report.md" in names
    assert "mould_pack/ASM-001-B001/ASM-001-B001.step" in names or "mould_pack/ASM-001-B001/ASM-001-B001.stl" in names
    assert c.get(f"/api/uploads/{uid}/moulding/pack").json()["written"] is True


def test_top_issues_merge_same_problem_from_two_rules():
    from dronecad.moulding.pack import top_issues
    iss = [
        {"part_no": "A", "check": "mould.foam_wall", "rule_id": "MLD-FOAM-001", "status": "FAIL"},
        {"part_no": "A", "check": "mould.wall_thin", "rule_id": "MLD-WALL-FOAM", "status": "FAIL"},
        {"part_no": "B", "check": "mould.wall_thin", "rule_id": "MLD-WALL-FOAM", "status": "FAIL"},
        {"part_no": "A", "check": "mould.draft", "rule_id": "MLD-DFT-FOAM", "status": "WARN"},
    ]
    top = top_issues(iss, 10)
    assert [(g["part_no"], g["check"]) for g in top] == [("A", "mould.foam_wall"), ("B", "mould.wall_thin"), ("A", "mould.draft")]
    assert top[0]["also_rule_ids"] == ["MLD-WALL-FOAM"]
    assert top_issues(iss, 2) == top[:2]
