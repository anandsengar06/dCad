"""EPP moulded design method (epp_moulded) end to end on samples/cad/wing_rough.step: upload -> confirm -> design with two push-fit
components and a tape-hinged aileron -> READY; then the geometry, rule traceability, moulding checks, mass and package are checked.
HEAVY (CAD booleans + moulding analysis, ~1-2 min): run alone, e.g.
  flock /tmp/heavy_tests.lock python -m pytest tests/test_epp_design.py -o addopts="" -q -p no:cacheprovider"""
import csv
import hashlib
import shutil

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.epp_design import area, epp_mass, pick_epp_rules, vol
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
COMPONENTS = [{"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.25, "chord_frac": 0.42},
              {"component_id": "esc_30a", "label": "ESC", "span_frac": 0.12, "chord_frac": 0.42}]
AILERON = [{"name": "Aileron", "span_from_frac": 0.55, "span_to_frac": 0.95, "hinge_chord_frac": 0.75}]


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("epp")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "EPP"}).json()["id"]
    src = (CAD / "wing_rough.step").read_bytes()
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"], "accept_unit_scale": a["unit_needs_confirmation"],
                                                        "confirmed_by": "alice", "material_id": "epp_30"})
    assert r.json()["status"] == "READY", r.text
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "epp_moulded", "technique_id": "epp_moulded", "volume_per_month": 3000,
                                                        "components": COMPONENTS, "control_surfaces": AILERON, "created_by": "alice"})
    assert r.status_code == 201, r.text
    d = c.get(f"/api/designs/{r.json()['id']}").json()
    pkg = st.state_dir / "designs" / str(d["id"]) / "package"
    shapes = {p["part_no"]: cq.importers.importStep(str(pkg / "parts" / f"{p['part_no']}.step")).val() for p in d.get("parts", [])}
    return {"c": c, "st": st, "u": u, "d": d, "pkg": pkg, "shapes": shapes, "src_sha": hashlib.sha256(src).hexdigest()}


def test_design_is_ready_with_the_epp_part_set(flow):
    d = flow["d"]
    assert d["status"] == "READY", d.get("error")
    assert d["method"] == "epp_moulded" and d["options"]["technique_id"] == "epp_moulded" and d["summary"]["technique_id"] == "epp_moulded"
    kinds = sorted(p["kind"] for p in d["parts"])
    assert kinds == sorted(["foam_shell", "foam_shell", "spar_tube", "root_fitting", "hatch_cover", "hatch_cover", "component", "component", "control_surface",
                            "control_horn"])
    nos = {p["part_no"] for p in d["parts"]}
    assert {"WNG-001-SHU", "WNG-001-SHL", "WNG-001-SPAR", "WNG-001-RFT", "WNG-001-CS01"} <= nos
    labels = {p["part_no"]: p["label"] for p in d["parts"]}
    assert labels["WNG-001-SHU"] == "Upper foam shell" and labels["WNG-001-RFT"] == "Root fitting" and labels["WNG-001-CS01"] == "Aileron"
    assert flow["c"].get(f"/api/designs/{d['id']}/techniques/choices").json()["current"]["*"]["technique_id"] == "epp_moulded"


def test_solids_valid_and_shells_split_the_source(flow, rs):
    sh = flow["shapes"]
    for no, s in sh.items():
        assert s.isValid() and vol(s) > 0, no
    src = cq.importers.importStep(str(CAD / "wing_rough.step")).val()
    removed = sum(f["params"].get("removed_mm3", 0) for p in flow["d"]["parts"] for f in p["features"])
    total = vol(sh["WNG-001-SHU"]) + vol(sh["WNG-001-SHL"]) + vol(sh["WNG-001-CS01"])
    assert total < vol(src) and total > 0.9 * vol(src) and removed > 0       # channel, fitting pocket, pockets and hinge gap removed; nothing added
    assert flow["d"]["summary"]["parting"]["kind"] == "mid_thickness" and flow["d"]["summary"]["parting"]["volume_check_mm3"] < 1.0


def test_spar_channel_holds_the_tube_with_the_rule_clearance(flow, rs):
    R = pick_epp_rules(rs)
    sp = flow["d"]["summary"]["spar"]
    rt, clr = R.tube.outer_diameter_mm / 2, R.spar.channel_radial_clearance_mm
    assert sp["channel_diameter_mm"] == pytest.approx(2 * (rt + clr)) and sp["tube_diameter_mm"] == R.tube.outer_diameter_mm
    a0, a1 = (np.array(p) for p in flow["d"]["summary"]["spar_axis_mm"])
    at = lambda y: a0 + (a1 - a0) * (y - a0[1]) / (a1[1] - a0[1])
    p, q = at(200.0), at(300.0)                                   # a span away from the root fitting
    d = (q - p) / np.linalg.norm(q - p)
    cyl = lambda r: cq.Solid.makeCylinder(r, float(np.linalg.norm(q - p)), cq.Vector(*p), cq.Vector(*d))
    shells = [flow["shapes"]["WNG-001-SHU"], flow["shapes"]["WNG-001-SHL"]]
    inside = sum(vol(s.intersect(cyl(rt + clr - 0.02))) for s in shells)
    beyond = sum(vol(s.intersect(cyl(rt + clr + 0.3))) for s in shells)
    assert inside < 0.5 and beyond > 10.0                          # the channel radius is tube radius + clearance (to 0.02 mm)
    tube = flow["shapes"]["WNG-001-SPAR"]
    assert all(vol(s.intersect(tube)) < 1e-3 for s in shells)      # the tube is free in the channel (bonded later)
    assert sum(vol(s.intersect(cyl(rt + clr + 0.3))) > 0 for s in shells) == 2       # both shells hold the tube
    assert sp["channel_end_y_mm"] <= 600 - R.spar.tip_closure_mm + 1e-6 and sp["tube_end_y_mm"] == pytest.approx(sp["channel_end_y_mm"] - R.spar.axial_clearance_mm)


def test_mass_from_the_epp_density_rule(flow, rs):
    R = pick_epp_rules(rs)
    parts = {p["part_no"]: p for p in flow["d"]["parts"]}
    for no in ("WNG-001-SHU", "WNG-001-SHL", "WNG-001-CS01"):
        kg, _ = epp_mass(flow["shapes"][no], R)
        assert parts[no]["mass_g"] == pytest.approx(kg * 1000, rel=2e-3), no            # STEP round trip only
        s = flow["shapes"][no]
        rho = parts[no]["mass_g"] / 1000 / (vol(s) * 1e-9)
        assert R.core_mat.density_kg_m3 < rho < R.shell.moulded_skin_density_kg_m3       # core + denser moulded skin
        exp = (vol(s) - area(s) * R.shell.moulded_skin_thickness_mm) * 30e-9 + area(s) * R.shell.moulded_skin_thickness_mm * 60e-9
        assert parts[no]["mass_g"] == pytest.approx(exp * 1000, rel=2e-3)
        assert "EPP-SHL-001" in parts[no]["mass_note"] and "MAT-EPP30" in parts[no]["mass_note"]


def test_pockets_contain_the_components_with_the_fit_allowance(flow, rs):
    R = pick_epp_rules(rs)
    fit = R.pk.fit_allowance_mm
    shells = [flow["shapes"]["WNG-001-SHU"], flow["shapes"]["WNG-001-SHL"]]
    comps = flow["d"]["summary"]["components"]
    assert [c["component_id"] for c in comps] == ["strobe_light_led", "esc_30a"]
    for c in comps:
        blo, bhi = np.array(c["body_mm"][0]), np.array(c["body_mm"][1])
        plo, phi = np.array(c["pocket_mm"][0]), np.array(c["pocket_mm"][1])
        assert np.allclose(plo, blo - fit) and np.allclose(phi, bhi + fit)
        body = flow["shapes"][c["part_no"]].BoundingBox()
        assert np.allclose([body.xmin, body.ymin, body.zmin, body.xmax, body.ymax, body.zmax], [*blo, *bhi], atol=1e-3)
        inner = cq.Solid.makeBox(*(phi - plo - 0.04), cq.Vector(*(plo + 0.02)))              # the pocket is empty foam-free space
        assert sum(vol(s.intersect(inner)) for s in shells) < 0.5, c["label"]
        cov = next(p for p in flow["d"]["parts"] if p["part_no"] == c["cover"])
        assert cov["process"] == "print" and cov["material_id"] == R.pk.cover_material
        assert flow["shapes"][c["cover"]].BoundingBox().zmax < plo[2]                         # the cover sits below the pocket floor
    feats = [f for p in flow["d"]["parts"] for f in p["features"] if f["kind"] == "push_fit_pocket"]
    assert feats and all(f["rule_id"] == "EPP-PKT-001" and f["params"]["fit_allowance_mm"] == fit for f in feats)


def test_findings_no_interference_and_every_feature_traced(flow, rs):
    d = flow["d"]
    inter = [f for f in d["findings"] if f["check"] == "geometry.interference"]
    assert inter and not any(f["status"] == "FAIL" for f in inter)
    for p in d["parts"]:
        for f in p["features"]:
            assert f["rule_id"] and rs.trace(f["rule_id"]).version == f["rule_version"], (p["part_no"], f["kind"])
    for f in d["findings"]:
        if f["check"] != "analysis.structural":
            assert f["rule_id"], f
    checks = {f["check"] for f in d["findings"]}
    assert {"epp.spar_channel", "epp.pocket", "epp.pocket_fit", "epp.max_section", "epp.control_surface", "mass.section_budget"} <= checks
    assert any(f["check"] == "analysis.structural" and f["status"] == "WARN" for f in d["findings"])


def test_epp_horn_insert_in_a_moulded_recess(flow, rs):
    """EPP-LNK-001: the foam aileron gets a plastic insert horn (arm per JNT-HRN-001, larger bond plate) seated flush in a recess moulded
    into the surface; no overlap with the foam; the empty insert part number is a 'needs part data' finding, never an invented part."""
    R = pick_epp_rules(rs)
    d = flow["d"]
    parts = {p["part_no"]: p for p in d["parts"]}
    horn = parts["WNG-001-CS01-HRN"]
    assert horn["kind"] == "control_horn" and horn["material_id"] == R.lnk.horn_material == "petg"
    f = next(f for f in horn["features"] if f["kind"] == "control_horn")
    assert f["rule_id"] == "EPP-LNK-001" and f["params"]["base_mm"][:2] == [R.lnk.base_length_mm, R.lnk.base_width_mm]
    assert f["params"]["horn_type"] == R.lnk.horn_type and f["params"]["arm_rule_id"] == "JNT-HRN-001" and f["params"]["insert_part_number"] is None
    rec = next(f for f in parts["WNG-001-CS01"]["features"] if f["kind"] == "horn_recess")
    assert rec["rule_id"] == "EPP-LNK-001" and rec["params"]["clearance_mm"] == R.lnk.recess_clearance_mm and rec["params"]["moulded_in"] is True
    hs, cs = flow["shapes"]["WNG-001-CS01-HRN"], flow["shapes"]["WNG-001-CS01"]
    assert vol(hs.intersect(cs)) < 0.5 and all(vol(hs.intersect(flow["shapes"][n])) < 0.5 for n in ("WNG-001-SHU", "WNG-001-SHL"))
    hb, cb = hs.BoundingBox(), cs.BoundingBox()
    assert hb.zmax > cb.zmin + 0.5                                       # the plate sits up inside the recess, flush with the skin
    by = {(x["check"], x["status"]) for x in d["findings"] if x["part_no"] == "WNG-001-CS01-HRN"}
    assert ("epp.control_horn", "PASS") in by and ("epp.part_data", "WARN") in by and ("epp.linkage", "WARN") in by
    pdata = next(x for x in d["findings"] if x["check"] == "epp.part_data")
    assert "needs part data" in pdata["message"] and pdata["rule_id"] == "EPP-LNK-001"
    bom = {b["part_no"]: b for b in d["summary"]["bom"]}
    assert bom["WNG-001-CS01-HRN"]["process_family"] == "injection_moulded" and bom["WNG-001-CS01-HRN"]["make_buy"] == "make"


def test_root_fitting_is_a_keyed_insert(flow, rs):
    """EPP-RJT-001: the root fitting carries anti-rotation keys in the parting plane; each shell forms its half of every key slot."""
    R = pick_epp_rules(rs)
    parts = {p["part_no"]: p for p in flow["d"]["parts"]}
    rj = next(f for f in parts["WNG-001-RFT"]["features"] if f["kind"] == "root_joint")
    assert rj["rule_id"] == "EPP-RJT-001" and rj["params"]["anti_rotation_keys"] == R.rjt.anti_rotation_keys_count == 2
    assert rj["params"]["insert_type"] == "moulded_in" and sorted(rj["params"]["key_sides"]) == ["aft", "fore"]
    for n in ("WNG-001-SHU", "WNG-001-SHL"):
        slots = [f for f in parts[n]["features"] if f["kind"] == "root_key_slot"]
        assert len(slots) == 2 and all(f["rule_id"] == "EPP-RJT-001" for f in slots), n
        assert vol(flow["shapes"]["WNG-001-RFT"].intersect(flow["shapes"][n])) < 0.5
    ro = next(f for f in parts["WNG-001-RFT"]["features"] if f["kind"] == "root_fitting")["params"]
    plain = np.pi / 4 * (ro["outer_diameter_mm"] ** 2 - ro["inner_diameter_mm"] ** 2) * ro["length_mm"]
    keys = 2 * R.rjt.key_width_mm * R.rjt.key_height_mm * ro["length_mm"]
    assert vol(flow["shapes"]["WNG-001-RFT"]) == pytest.approx(plain + keys, rel=0.03)
    assert any(f["check"] == "epp.root_joint" and f["status"] == "PASS" for f in flow["d"]["findings"])


def test_moulding_analysis_ran_on_every_epp_part(flow):
    m = flow["d"]["summary"]["moulding"]
    assert set(m) == {"WNG-001-SHU", "WNG-001-SHL", "WNG-001-CS01"}
    for no, r in m.items():
        assert r["pull"] == "z" and r["draft_rule"] == "MLD-DFT-FOAM" and r["fill_guns"] >= 1, no
    assert any(f["check"].startswith("mould.") and f["rule_id"] and f["rule_id"].startswith("MLD-") for f in flow["d"]["findings"])
    assert any(f["check"].startswith("dfm.") and f["rule_id"] == "DFM-PRC-EPP" for f in flow["d"]["findings"])
    bom = {b["part_no"]: b for b in flow["d"]["summary"]["bom"]}
    assert bom["WNG-001-SHU"]["process_family"] == "foam_moulded" and bom["WNG-001-SHU"]["dfm_process"] == "epp_foam_moulding"
    assert bom["WNG-001-SPAR"]["make_buy"] == "buy" and bom["WNG-001-RFT"]["process_family"] == "injection_moulded"


def test_package_and_source_untouched(flow):
    pkg = flow["pkg"]
    for n in ("assembly.step", "bom.csv", "bom.xlsx", "epp_moulding.csv", "parting.csv", "findings.csv", "nomenclature.csv", "design_document.md",
              "assembly_instructions.md", "manifest.json"):
        assert (pkg / n).exists(), n
    rows = list(csv.DictReader((pkg / "bom.csv").open()))
    assert {"make_buy", "process_family", "dfm_process"} <= set(rows[0])
    dd = (pkg / "design_document.md").read_text()
    assert "EPP moulded" in dd and "Upper foam shell" in dd and "Not a structural analysis" in dd
    assert "push-fit" in (pkg / "assembly_instructions.md").read_text()
    up = flow["c"].get(f"/api/uploads/{flow['u']['id']}").json()
    orig = flow["st"].state_dir / "uploads" / str(up["id"]) / "original.step"
    assert up["sha256"] == flow["src_sha"] == hashlib.sha256(orig.read_bytes()).hexdigest()
    assert hashlib.sha256((CAD / "wing_rough.step").read_bytes()).hexdigest() == flow["src_sha"]


def test_work_instructions_tape_the_surface_and_follow_the_spar_retention(flow, rs):
    """Real EPP design -> work instructions: the aileron is tape-hinged to the upper shell (WI-TAPE-001, never glued) and the spar
    tube step follows the retention chosen in epp.yaml (EPP-SPR-001 -> WI-SPR-001), not a fixed step."""
    r = flow["c"].get(f"/api/designs/{flow['d']['id']}/work-instructions", params={"volume_per_month": 3000})
    assert r.status_code == 200, r.text
    p = r.json()
    J = {j["key"]: j for j in p["joints"]}
    cs = [j for j in p["joints"] if "WNG-001-CS01" in (j["a"], j["b"]) and "WNG-001-CS01-HRN" not in (j["a"], j["b"])]
    assert cs and all(j["method"] == "tape_hinge" and j["adhesive"] is None for j in cs)
    assert J.get("WNG-001-CS01|WNG-001-SHU", {}).get("method") == "tape_hinge" and "WNG-001-CS01|WNG-001-SHL" not in J
    row = rs.workinst.spar_retention.for_value(rs.epp.spar.retention)
    tube = [j for j in p["joints"] if "WNG-001-SPAR" in (j["a"], j["b"]) and {j["a"], j["b"]} & {"WNG-001-SHU", "WNG-001-SHL"}]
    assert tube and all(j["method"] == row.method and j["adhesive"] == row.adhesive and "WI-SPR-001" in j["rule_ids"] for j in tube)


def test_shells_carry_moulded_locating_keys_that_fit(flow, rs):
    """EPP-KEY-001: male drafted bosses on the lower shell register in sockets (+ clearance) in the upper shell; every key is a reported,
    rule-traced feature, placed only where it fits the foam, and the boss never touches the socket (clearance kept)."""
    K = rs.epp.locating_keys
    d = flow["d"]
    lk = d["summary"]["locating_keys"]
    assert lk["rule_id"] == "EPP-KEY-001" and lk["male_on"] == "WNG-001-SHL" and lk["female_on"] == "WNG-001-SHU" and lk["count"] >= K.min_count
    parts = {p["part_no"]: p for p in d["parts"]}
    male = [f for f in parts["WNG-001-SHL"]["features"] if f["kind"] == "locating_key"]
    female = [f for f in parts["WNG-001-SHU"]["features"] if f["kind"] == "locating_socket"]
    assert len(male) == len(female) == lk["count"] and all(f["rule_id"] == "EPP-KEY-001" for f in male + female)
    assert [f["location_mm"] for f in male] == [f["location_mm"] for f in female]
    assert female[0]["params"]["diameter_mm"] == pytest.approx(K.male_diameter_mm + 2 * K.clearance_mm)
    assert vol(flow["shapes"]["WNG-001-SHL"].intersect(flow["shapes"]["WNG-001-SHU"])) < 0.5
    ok = [f for f in d["findings"] if f["check"] == "epp.locating_keys"]
    assert len(ok) == 1 and ok[0]["status"] == "PASS" and ok[0]["rule_id"] == "EPP-KEY-001"
    assert all(f["rule_id"] == "EPP-KEY-001" for f in d["findings"] if f["check"] == "epp.locating_key")


def test_generator_joint_list_reaches_the_work_instructions(flow):
    """The EPP generator's explicit joint list rides on the design summary; the work instructions mark those joints 'generator' and the
    shell joint tells the operator to seat the locating keys."""
    gj = flow["d"]["summary"]["joints"]
    types = {j["joint_type"] for j in gj}
    assert {"shell_parting", "spar_in_part", "root_fitting_socket", "pocket_cover", "component_in_pocket", "tape_hinge", "horn_insert"} <= types
    assert all(j["rule_id"] and j["id"].startswith("GJ-") for j in gj)
    p = flow["c"].get(f"/api/designs/{flow['d']['id']}/work-instructions", params={"volume_per_month": 3000}).json()
    sh = next(j for j in p["joints"] if j["key"] == "WNG-001-SHL|WNG-001-SHU")
    assert sh["source"] == "generator" and sh["locating_keys"]["rule_id"] == "EPP-KEY-001"
    st = next(s for x in p["stations"] for s in x["steps"] if sh["id"] in s["joints"])
    assert any("moulded locating keys (EPP-KEY-001)" in t for t in st["instructions"])
    assert all(g["wi_joint"] for g in p["generator_joints"]), [g for g in p["generator_joints"] if not g["wi_joint"]]


def test_pocket_covers_are_standard_sizes_or_say_why_not(flow, rs):
    """EPP-CVR-001: each pocket cover is the smallest standard size that exposes the pocket and keeps the foam rules (reported, the
    opening enlarged to it), or a WARN says why no standard size fits."""
    fam = rs.epp.cover_family
    sizes = {tuple(float(v) for v in s) for s in fam.sizes_mm} | ({(float(b), float(a)) for a, b in fam.sizes_mm} if fam.allow_rotation else set())
    comps = flow["d"]["summary"]["components"]
    fs = [f for f in flow["d"]["findings"] if f["check"] == "epp.cover_standard"]
    assert len(fs) == len(comps) and all(f["rule_id"] == "EPP-CVR-001" for f in fs)
    for c in comps:
        cov = next(p for p in flow["d"]["parts"] if p["part_no"] == c["cover"])
        f = next(f for f in fs if f["part_no"] == c["cover"])
        std = next((x for x in cov["features"] if x["kind"] == "standard_cover"), None)
        if f["status"] == "PASS":
            assert std is not None and tuple(std["params"]["size_mm"]) in sizes and "Standard access cover" in cov["name"]
            sx, sy = std["params"]["size_mm"]
            px, py = std["params"]["pocket_opening_mm"]
            assert sx >= px - 1e-6 and sy >= py - 1e-6                                       # exposes the whole pocket
            bb = flow["shapes"][c["cover"]].BoundingBox()
            cc = rs.epp.pockets.cover_clearance_mm
            assert bb.xlen == pytest.approx(sx - 2 * cc, abs=0.05) and bb.ylen == pytest.approx(sy - 2 * cc, abs=0.05)
        else:
            assert f["status"] == "WARN" and std is None and f["suggested_fix"]
