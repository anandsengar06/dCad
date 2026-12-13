"""How the tip itself is made on an EPP moulded or composite wing (winglets.yaml WGL-MFG-002, docs/WINGLETS.md): 3D printed (the default,
its own printed part glued on a plug into the wing tip) or the same way as the wing (moulded / laid up with it). A printed tip runs through
the print rules like a printed wing segment, has handed left / right part numbers, a printed BOM line, plug-bond joints and work-instruction
steps; switching the make is a NEW design version; reruns are identical; a tip that cannot be printed fails loudly.
Sample: samples/cad/wing_rough.step. HEAVY (several CAD generations): run alone under the heavy-test lock."""
import hashlib
import re
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.generate import wingtip as wt
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    return load_cad(CAD / "wing_rough.step")


def _printed(rs, tid="blended"):
    return wt.resolve_spec(rs, {"type_id": tid, "make": "print"})


def _shape_hash(shape) -> str:
    vs = sorted((round(v.X, 3), round(v.Y, 3), round(v.Z, 3)) for v in shape.Vertices())
    return hashlib.sha256(repr((vs, round(wt._avol(shape), 1))).encode()).hexdigest()


def _check_printed(res, method_hosts):
    tip = next(p for p in res.parts if p.part_no.endswith("-TIP"))
    assert tip.process == "print" and tip.kind == "wingtip" and tip.material_id == "petg" and tip.shape.isValid()
    assert tip.mass_kg and tip.mass_kg > 0 and "infill" in tip.mass_note                      # the printed-part mass estimate
    assert tip.orientation and tip.orientation["fits"]
    F = {}
    for f in res.findings:
        if f.part_no in (tip.part_no, None) or f.check.startswith("wingtip."):
            F.setdefault(f.check, f)
    for chk in ("print.material_on_printer", "print.nozzle", "print.build_volume", "print.supports", "print.plates",
                "wingtip.thickness", "wingtip.fit", "wingtip.joint", "wingtip.mirror", "wingtip.smoothness"):
        assert chk in F, chk
        assert F[chk].rule_id, chk
    assert F["wingtip.thickness"].rule_id == "WGL-MFG-001" and "print needs at least" in F["wingtip.thickness"].message
    assert F["wingtip.joint"].rule_id == "WGL-MFG-002" and F["wingtip.joint"].status == "PASS"
    assert F["wingtip.fit"].status == "PASS"
    s = res.summary["wingtip"]
    assert s["make"] == "print" and s["attach"] == "printed_plug_bond" and s["parts"] == [tip.part_no] and s["make_rule_id"] == "WGL-MFG-002"
    assert s["material_id"] == "petg" and s["mass_g"] > 0 and "airworthiness" in s["disclaimer"]
    J = [(j.joint_type, j.part_a, j.part_b, j.rule_id) for p in res.parts for j in p.joints if j.joint_type == "wingtip_plug_bond"]
    assert sorted(J) == sorted(("wingtip_plug_bond", h, tip.part_no, "WGL-MFG-002") for h in method_hosts)
    assert not [f for f in res.findings if f.check == "geometry.interference" and f.status == "FAIL"]
    return tip, F


# ------------------------------------------------------------------ the rule: default print, PLACEHOLDER, editable values
def test_default_make_is_print_placeholder_rule(rs):
    from types import SimpleNamespace

    from dronecad.app.winglet_service import make_out, tip_make_of
    T = rs.winglets.tip_make
    assert T.rule_id == "WGL-MFG-002" and T.default_make == "print" and T.material_id == "petg"
    assert rs.data["winglets.yaml"]["meta"]["status"] == "PLACEHOLDER"
    assert tip_make_of(rs.winglets, SimpleNamespace(method="epp_moulded"), None) == ("print", {"make": "print", "make_rule_id": "WGL-MFG-002",
                                                                                                "make_rule_version": T.version})
    assert tip_make_of(rs.winglets, SimpleNamespace(method="composite"), "same_as_wing")[0] == "same_as_wing"
    assert tip_make_of(rs.winglets, SimpleNamespace(method="print"), "same_as_wing")[0] == "print"         # a printed wing: always printed
    m = make_out(rs, SimpleNamespace(method="epp_moulded", options={}))
    assert m["choosable"] and m["default"] == "print" and [o["id"] for o in m["options"]] == ["print", "same_as_wing"] and m["current"] is None
    assert not make_out(rs, SimpleNamespace(method="print", options={}))["choosable"]
    # a version made before WGL-MFG-002 (no make stored) rebuilds the way it was made: like the wing
    assert wt.resolve_spec(rs, {"type_id": "blended"}).make == "same_as_wing"
    with pytest.raises(GenerationError) as e:
        wt.resolve_spec(rs, {"type_id": "blended", "make": "cnc"})
    assert e.value.code == "WINGLET_MAKE_UNKNOWN" and e.value.hint


# ------------------------------------------------------------------ printed tip on an EPP wing and on a composite wing
def test_printed_tip_on_epp_wing_print_checks_socket_and_joints(rs, wing):
    from dronecad.generate.epp_design import build_epp_design
    res = build_epp_design(wing.solids[0], wing.mesh, rs, "WNG-001", "wing", wingtip=_printed(rs))
    tip, F = _check_printed(res, ["WNG-001-SHU", "WNG-001-SHL"])
    for no in ("WNG-001-SHU", "WNG-001-SHL"):                        # the socket is moulded into both shells, traced to the rule
        p = next(q for q in res.parts if q.part_no == no)
        assert any(f.kind == "wingtip_socket" and f.rule_id == "WGL-MFG-002" for f in p.features)
        assert not any(f.kind == "wingtip" for f in p.features), "the tip is not moulded with the shells"
    line = next(b for b in res.summary["bom"] if b["part_no"] == tip.part_no)
    assert line["process_family"] == "printed" and line["dfm_process"] == rs.winglets.tip_make.dfm_process and line["make_buy"] == "make"


@pytest.fixture(scope="module")
def comp_printed(rs, wing):
    from dronecad.generate.composite_design import build_composite_design
    return build_composite_design(wing.solids[0], wing.mesh, rs, "WNG-001", wingtip=_printed(rs))


def test_printed_tip_on_composite_wing_closes_the_panel_end(rs, wing, comp_printed):
    res = comp_printed
    tip, F = _check_printed(res, ["WNG-001-SKU", "WNG-001-SKL"])
    s = res.summary["wingtip"]
    assert s["closeout_ribs_left_out"], "the plug closes the panel end in place of the tip closeout rib"
    nos = {p.part_no for p in res.parts}
    assert not set(s["closeout_ribs_left_out"]) & nos
    assert not [e for e in res.summary["layup"] if e["part_no"] in s["closeout_ribs_left_out"]]
    assert "closeout rib" in F["wingtip.joint"].message
    sku = next(p for p in res.parts if p.part_no == "WNG-001-SKU")
    assert not any(f.kind == "wingtip" for f in sku.features), "the tip is not laid up with the skins"


def test_printed_tip_reruns_are_identical(rs, wing, comp_printed):
    from dronecad.generate.composite_design import build_composite_design
    again = build_composite_design(wing.solids[0], wing.mesh, rs, "WNG-001", wingtip=_printed(rs))
    a = next(p for p in comp_printed.parts if p.part_no.endswith("-TIP"))
    b = next(p for p in again.parts if p.part_no.endswith("-TIP"))
    assert _shape_hash(a.shape) == _shape_hash(b.shape) and a.mass_kg == b.mass_kg and a.orientation == b.orientation
    assert [(f.check, f.status, f.message) for f in comp_printed.findings] == [(f.check, f.status, f.message) for f in again.findings]


def test_a_tip_too_big_for_the_printer_fails_loudly(rs, wing, monkeypatch):
    from dronecad.generate.composite_wing import generate_composite_lifting_surface
    real = wt.tip_print_rules

    def tiny(rs_, T):
        R = real(rs_, T)
        R.printer = R.printer.model_copy(update={"build_volume_mm": [60.0, 60.0, 60.0]})
        return R
    monkeypatch.setattr(wt, "tip_print_rules", tiny)
    parts, _notes, info = generate_composite_lifting_surface(wing.solids[0], wing.mesh, rs, "WNG-001")
    with pytest.raises(GenerationError) as e:
        wt.integrate_printed_tip(parts, wing.mesh, rs, info, _printed(rs), "WNG-001", "composite")
    assert e.value.code == "WINGLET_TIP_TOO_BIG_TO_PRINT" and "WGL-MFG-002" in e.value.message and "same way as the wing" in e.value.hint


def test_same_as_wing_still_moulds_the_tip_with_the_shells(rs, wing):
    from dronecad.generate.composite_design import build_composite_design
    res = build_composite_design(wing.solids[0], wing.mesh, rs, "WNG-001", wingtip=wt.resolve_spec(rs, {"type_id": "raked", "make": "same_as_wing"}))
    s = res.summary["wingtip"]
    assert s["attach"] == "laid_up_with_skins" and s["make"] == "same_as_wing" and not any(p.part_no.endswith("-TIP") for p in res.parts)


# ------------------------------------------------------------------ through the API: default print, BOM, work instructions, switching
@pytest.fixture(scope="module")
def api(tmp_path_factory):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    tmp = tmp_path_factory.mktemp("wmk")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Printed tips"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                                                        "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "alice"})
    assert r.json()["status"] == "READY", r.text
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "composite", "created_by": "alice"})
    assert r.status_code == 201, r.text
    d1 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d1["status"] == "READY", d1.get("error")
    r = c.post(f"/api/designs/{d1['id']}/wingtip", json={"type_id": "blended", "created_by": "bob"})      # no make: the rule default
    assert r.status_code in (200, 201), r.text
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    return {"c": c, "st": st, "d1": d1, "d2": d2}


def test_api_default_make_is_print_with_bom_and_work_instructions(api):
    c, d1, d2 = api["c"], api["d1"], api["d2"]
    assert d2["status"] == "READY", d2.get("error")
    w = d2["options"]["wingtip"]
    assert w["make"] == "print" and w["make_rule_id"] == "WGL-MFG-002"
    t = c.get(f"/api/designs/{d1['id']}/wingtip").json()
    assert t["make"]["choosable"] and t["make"]["default"] == "print" and t["make"]["current"] is None
    assert c.get(f"/api/designs/{d2['id']}/wingtip").json()["make"]["current"] == "print"
    tip = next(p["part_no"] for p in d2["parts"] if p["part_no"].endswith("-TIP"))
    bom = c.get(f"/api/designs/{d2['id']}/bom", params={"format": "json"})
    assert bom.status_code == 200, bom.text
    assert tip in bom.text and f"{tip}-P" in bom.text and "petg" in bom.text, "handed printed tips in the BOM"
    wi = c.get(f"/api/designs/{d2['id']}/work-instructions", params={"volume_per_month": 100})
    assert wi.status_code == 200, wi.text
    J = [j for j in wi.json()["joints"] if j.get("wingtip")]
    assert J and J[0]["wingtip"]["plug"] and J[0]["wingtip"]["rule_id"] == "WGL-MFG-002"
    assert "plug" in wi.text and "WGL-MFG-002" in wi.text and "-P" in wi.text
    ae = c.get(f"/api/designs/{d2['id']}/wingtip/aero").json()
    assert ae["mass_estimate"]["make"] == "print" and "petg" in ae["mass_estimate"]["words"] and "WGL-MFG-002" in ae["mass_estimate"]["words"]
    same = c.get(f"/api/designs/{d2['id']}/wingtip/aero", params={"make": "same_as_wing"}).json()
    rows = {r["type_id"]: r["added_mass_g"] for r in ae["rows"] if r["type_id"] != "none"}
    same_rows = {r["type_id"]: r["added_mass_g"] for r in same["rows"] if r["type_id"] != "none"}
    assert rows and all(v > 0 for v in rows.values())
    assert all(rows[k] > same_rows[k] for k in rows), "a printed PETG tip weighs more than the same tip laid up with the skins"
    steps = [[x for x in st.get("instructions") or [] if "plug into the open tip end" in x] for stn in wi.json()["stations"] for st in stn["steps"]]
    assert any(steps) and all(len(x) <= 1 for x in steps), "one plug step per tip in a work step, not one per joint"
    m = re.search(r"inside the upper and lower skins \(([^)]*)\)", next(x[0] for x in steps if x))
    assert m and "-SKL" in m.group(1) and "-SKU" in m.group(1), "the step names both skins the plug goes into"


def test_api_switching_the_make_is_a_new_version(api):
    c, d2 = api["c"], api["d2"]
    r = c.post(f"/api/designs/{d2['id']}/wingtip", json={"type_id": "blended", "created_by": "bob", "make": "print"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WINGLET_ALREADY_CHOSEN" and r.json()["detail"]["hint"]
    r = c.post(f"/api/designs/{d2['id']}/wingtip", json={"type_id": "blended", "created_by": "bob", "make": "same_as_wing"})
    assert r.status_code in (200, 201), r.text
    d3 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d3["status"] == "READY", d3.get("error")
    assert d3["number"] == d2["number"] + 1 and d3["options"]["wingtip"]["make"] == "same_as_wing"
    assert d3["summary"]["wingtip"]["attach"] == "laid_up_with_skins" and not any(p["part_no"].endswith("-TIP") for p in d3["parts"])
    again = c.get(f"/api/designs/{d2['id']}").json()
    assert again["options"]["wingtip"]["make"] == "print", "the version the make was switched on never changes"
    r = c.post(f"/api/designs/{d2['id']}/wingtip", json={"type_id": "blended", "created_by": "bob", "make": "laser"})
    assert r.status_code == 422
