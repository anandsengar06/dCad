"""Generated wingtips (docs/WINGLETS.md, config/rules/winglets.yaml WGL-*): three built-in tips (plain cap, blended winglet - the
recommended default -, raked tip) for printed, EPP moulded and composite wings; a tip is always a NEW design version (the version it was
chosen on stays as it is); handed left / right parts; joints, BOM and work-instruction steps; deterministic geometry.
Sample: samples/cad/wing_rough.step (straight, cut-off tip, 140 mm tip chord, 600 mm half-span).
HEAVY (several CAD generations, a few minutes): run alone, e.g.
  flock /tmp/heavy_tests.lock python -m pytest tests/test_winglets.py -q"""
import copy
import hashlib
import re
import shutil

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from dronecad.generate import wingtip as wt
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
TIPS = ("plain", "blended", "raked")


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    return load_cad(CAD / "wing_rough.step")


def _spec(rs, tid):
    return wt.resolve_spec(rs, {"type_id": tid})


def _shape_hash(shape) -> str:
    """Geometry fingerprint: every vertex (rounded to 1 um) and the volume."""
    vs = sorted((round(v.X, 3), round(v.Y, 3), round(v.Z, 3)) for v in shape.Vertices())
    return hashlib.sha256(repr((vs, round(wt._avol(shape), 1))).encode()).hexdigest()


def _with_attach(rs, attach):
    rs2 = copy.deepcopy(rs)
    object.__setattr__(rs2.winglets.manufacturing, "print_attach", attach)     # rule models are frozen
    return rs2


def _tip_findings(res):
    return {f.check: f for f in res.findings if f.check.startswith("wingtip.")}


# ------------------------------------------------------------------ rules: three built-in tips, blended recommended, all placeholder
def test_three_builtin_tips_blended_recommended_and_placeholder(rs):
    from dronecad.app.winglet_service import types_out
    W = rs.winglets
    out = types_out(rs)
    assert out["available"] and out["recommended"] == "blended" and out["status"] == "PLACEHOLDER"
    assert [t["id"] for t in out["types"]] == list(TIPS)
    T = {t["id"]: t for t in out["types"]}
    assert [T[t]["rule_id"] for t in TIPS] == ["WGL-PLN-001", "WGL-BLD-001", "WGL-RKD-001"]
    assert T["blended"]["recommended"] and not T["raked"]["recommended"] and not T["plain"]["recommended"]
    b = T["blended"]["params"]
    assert (b["height_pct_semispan"], b["cant_deg"], b["sweep_deg"], b["tip_chord_pct"], b["toe_out_deg"]) == (12, 15, 35, 40, 2)
    r = T["raked"]["params"]
    assert (r["span_extension_pct_semispan"], r["sweep_deg"], r["tip_chord_pct"]) == (7, 55, 30)
    assert "not an aerodynamic or structural analysis" in out["disclaimer"] and "airworthiness" in out["disclaimer"]
    assert set(out["methods"]) == {"print", "epp_moulded", "composite"}
    text = (CONFIG / "rules" / "winglets.yaml").read_text()
    assert text.startswith("# PLACEHOLDER") and text.count("# PLACEHOLDER") >= 30
    assert W.selection.rule_id == "WGL-SEL-001" and W.ranges.rule_id == "WGL-RNG-001"


def test_unknown_type_fails_loudly(rs):
    with pytest.raises(GenerationError) as e:
        wt.resolve_spec(rs, {"type_id": "nope"})
    assert e.value.code == "WINGLET_TYPE_UNKNOWN" and "plain, blended, raked" in e.value.message and e.value.hint
    with pytest.raises(GenerationError) as e:
        wt.resolve_spec(rs, {"type_id": "step", "step_id": "abc"}, CONFIG)
    assert e.value.code == "WINGLET_STEP_MISSING"


def test_out_of_range_blend_radius_fails_with_code(rs, wing):
    s = _spec(rs, "blended")
    s.params["blend_radius_height_pct"] = 5                         # 3.6 mm radius on a 16.8 mm thick tip: the loft would fold
    with pytest.raises(GenerationError) as e:
        wt.build_tip(wing.mesh, s, rs.winglets)
    assert e.value.code == "WINGLET_PARAM_OUT_OF_RANGE" and "WGL-GEO-001" in e.value.message and e.value.hint


# ------------------------------------------------------------------ tip geometry, each tip x each method's split
@pytest.mark.parametrize("tid", TIPS)
@pytest.mark.parametrize("method,halves,skin", [("print", None, None), ("epp_moulded", "mid_thickness", None), ("composite", "chord_plane", 0.5)])
def test_tip_geometry_each_tip_each_method(rs, wing, tid, method, halves, skin):
    """The tip solid (and for EPP / composite its two mould halves) is one valid, non-self-intersecting solid outboard of the wing."""
    W = rs.winglets
    F = wt.tip_frame(wing.mesh, W)
    tg = wt.build_tip(wing.mesh, _spec(rs, tid), W, halves=halves, skin_mm=skin)
    assert tg.solid.isValid() and len(tg.solid.Solids()) == 1 and wt._avol(tg.solid) > 1000
    bb = tg.solid.BoundingBox()
    assert bb.ymin == pytest.approx(F.y1, abs=0.05) and bb.ymax > F.y1 + 5
    assert tg.min_thickness_mm >= 3.0                                 # the sample's thinnest tip section (the raked end, about 4.9 mm)
    if halves:
        assert tg.upper.isValid() and tg.lower.isValid()
        vu, vl = wt._avol(tg.upper), wt._avol(tg.lower)
        if skin is None:                                              # solid halves add up to the tip
            assert vu + vl == pytest.approx(wt._avol(tg.solid), rel=0.02)
        else:                                                         # skin shells: far less than the solid tip
            assert 0 < vu + vl < 0.4 * wt._avol(tg.solid)
    if tid == "blended":
        e = tg.extents
        assert e["height_mm"] == pytest.approx(0.12 * F.semispan, rel=0.01)


def test_tip_geometry_is_deterministic(rs, wing):
    W = rs.winglets
    for tid in TIPS:
        a = wt.build_tip(wing.mesh, _spec(rs, tid), W)
        b = wt.build_tip(wing.mesh, _spec(rs, tid), W)
        assert _shape_hash(a.solid) == _shape_hash(b.solid), tid
        assert a.extents == b.extents and a.min_thickness_mm == b.min_thickness_mm


# ------------------------------------------------------------------ surface quality: smooth, closed, no flat end, tangent to the wing
def _faces_by_type(shape):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    out = []
    for f in shape.Faces():
        a = BRepAdaptor_Surface(f.wrapped)
        out.append((f, f.geomType(), a))
    return out


@pytest.mark.parametrize("tid", TIPS)
def test_tip_surface_is_one_smooth_closed_loft_with_a_rounded_end(rs, wing, tid):
    """Owner feedback (flat cut-off ends, creases, faceting): the tip is ONE bicubic, curvature-continuous (C2) B-spline face closed by
    a rounded end; the only flat face is the root face against the wing; the solid is valid and closed; the surface leaves the wing
    tangentially (joint bend within WGL-GEO-001 max_surface_kink_deg)."""
    from OCP.GeomAbs import GeomAbs_C2
    W = rs.winglets
    F = wt.tip_frame(wing.mesh, W)
    tg = wt.build_tip(wing.mesh, _spec(rs, tid), W)
    assert tg.solid.isValid() and len(tg.solid.Solids()) == 1
    assert tg.solid.Shells() and all(sh.Closed() for sh in tg.solid.Shells()), "closed (watertight) shell"
    faces = _faces_by_type(tg.solid)
    planes = [f for f, t, _ in faces if t == "PLANE"]
    assert len(planes) == 1, "no flat end face: only the root face against the wing is flat"
    c = planes[0].Center()
    assert c.y == pytest.approx(F.y1, abs=0.05) and abs(planes[0].normalAt().y) == pytest.approx(1.0, abs=1e-6)
    curved = [(t, a) for _, t, a in faces if t != "PLANE"]
    assert curved and all(t == "BSPLINE" for t, _ in curved), "smooth lofted surface, not ruled / faceted pieces"
    for _, a in curved:                                               # one face, so no face-to-face creases inside the tip at all
        assert int(a.UContinuity()) >= int(GeomAbs_C2) and int(a.VContinuity()) >= int(GeomAbs_C2)
        assert a.UDegree() == 3 and a.VDegree() == 3
    assert tg.joint_kink_deg is not None and tg.joint_kink_deg <= W.geometry.max_surface_kink_deg, tg.joint_kink_deg
    f = wt.smoothness_check(tg.joint_kink_deg, W, _spec(rs, tid), None)
    assert f.status == "PASS" and f.rule_id == "WGL-GEO-001" and "airworthiness" in f.message
    assert wt.smoothness_check(W.geometry.max_surface_kink_deg + 1, W, _spec(rs, tid), None).status == "WARN"


@pytest.mark.parametrize("halves,skin", [("mid_thickness", None), ("chord_plane", 0.5)])
def test_split_halves_are_smooth_too(rs, wing, halves, skin):
    """EPP / composite halves: smooth lofted faces (no ruled, faceted bend), each half valid and closed, no flat face on the outside but
    the root face (a composite skin's hollow may end in a flat face, inside the laminate where the tip gets thinner than two skins)."""
    W = rs.winglets
    F = wt.tip_frame(wing.mesh, W)
    tg = wt.build_tip(wing.mesh, _spec(rs, "blended"), W, halves=halves, skin_mm=skin)
    outer = tg.solid.Shells()[0]
    for h in (tg.upper, tg.lower):
        assert h.isValid() and all(sh.Closed() for sh in h.Shells())
        faces = _faces_by_type(h)
        assert all(t in ("BSPLINE", "PLANE") for _, t, _ in faces), sorted({t for _, t, _ in faces})
        planes = [f for f, t, _ in faces if t == "PLANE"]
        root = [f for f in planes if abs(f.Center().y - F.y1) < 0.05 and abs(f.normalAt().y) > 1 - 1e-6]
        assert len(root) == 1
        for f in planes:
            if f in root:
                continue
            assert skin is not None, "a solid half has no flat face but the root"
            c = f.Center()
            assert outer.distance(cq.Vertex.makeVertex(c.x, c.y, c.z)) >= 0.4 * skin, "a flat face inside the laminate only, never on the outside"


def test_a_failed_smooth_loft_fails_loudly_never_falls_back(rs):
    with pytest.raises(GenerationError) as e:
        wt._loft([], None, "test tip")
    assert e.value.code == "WINGLET_LOFT_FAILED" and e.value.hint


def test_mirror_check_left_and_right_are_mirror_images(rs, wing):
    tg = wt.build_tip(wing.mesh, _spec(rs, "blended"), rs.winglets)
    f = wt.mirror_check(tg.solid, _spec(rs, "blended"), "WI-HAND-001")
    assert f.status == "PASS" and f.rule_id == "WI-HAND-001" and "-P" not in f.message and "toe-out" in f.message


# ------------------------------------------------------------------ the three generators (print, EPP moulded, composite)
def _check_common(res, tid, method):
    F = _tip_findings(res)
    assert {"wingtip.parameters", "wingtip.thickness", "wingtip.mirror", "wingtip.fit", "wingtip.smoothness"} <= set(F)
    assert all(f.rule_id for f in F.values()), "every wingtip finding names its rule"
    assert F["wingtip.parameters"].status == "PASS" and F["wingtip.mirror"].status == "PASS"
    sm = F["wingtip.smoothness"]
    assert sm.status == "PASS" and sm.rule_id == "WGL-GEO-001" and "not an aerodynamic or structural analysis" in sm.message
    s = res.summary["wingtip"]
    assert s["type_id"] == tid and s["rule_id"].startswith("WGL-") and "airworthiness" in s["disclaimer"]
    assert "wingtip" in res.extra and res.extra["wingtip"]["tip"].isValid()
    return F, s


def test_print_raked_merged_into_outboard_segment(rs, wing):
    from dronecad.generate.design import build_print_design
    from dronecad.generate.print_wing import PrintOptions
    res = build_print_design(wing.solids[0], wing.mesh, rs, PrintOptions("bambu_h2s", "petg"), "WNG-001", wingtip=_spec(rs, "raked"))
    F, s = _check_common(res, "raked", "print")
    assert s["attach"] == "merged" and len(s["parts"]) == 1 and "merge_if_fits" in s["reason"]
    seg = next(p for p in res.parts if p.part_no == s["parts"][0])
    assert any(f.kind == "wingtip" and f.rule_id == "WGL-RKD-001" for f in seg.features)
    assert not any(p.part_no.endswith("-TIP") for p in res.parts)
    assert F["wingtip.fit"].status == "PASS" and F["wingtip.thickness"].status == "PASS"
    assert not [f for f in res.findings if f.status == "FAIL"], [f.message for f in res.findings if f.status == "FAIL"]


def test_print_plain_own_part_with_locating_key_joint(rs, wing):
    from dronecad.generate.design import build_print_design
    from dronecad.generate.print_wing import PrintOptions
    rs2 = _with_attach(rs, "own_part")
    res = build_print_design(wing.solids[0], wing.mesh, rs2, PrintOptions("bambu_h2s", "petg"), "WNG-001", wingtip=_spec(rs2, "plain"))
    F, s = _check_common(res, "plain", "print")
    assert s["attach"] == "own_part" and s["parts"] == ["WNG-001-TIP"]
    tip = next(p for p in res.parts if p.part_no == "WNG-001-TIP")
    assert tip.kind == "wingtip" and tip.shape.isValid()
    j = [j for j in res.joints if (j.get("params") or {}).get("wingtip")]
    assert len(j) == 1 and j[0]["joint_type"] == "wingtip_key_bond" and "WNG-001-TIP" in (j[0]["part_a"], j[0]["part_b"])
    assert j[0]["rule_id"] == "WGL-MFG-001"
    assert not [f for f in res.findings if f.status == "FAIL" and f.check.startswith(("wingtip", "geometry"))]


def test_epp_blended_moulded_with_the_shells(rs, wing):
    from dronecad.generate.epp_design import build_epp_design
    res = build_epp_design(wing.solids[0], wing.mesh, rs, "WNG-001", "wing", wingtip=_spec(rs, "blended"))
    F, s = _check_common(res, "blended", "epp_moulded")
    assert s["attach"] == "moulded_with_shells" and s["parts"] == ["WNG-001-SHU", "WNG-001-SHL"]
    # the sample's 16.8 mm thick tip makes a 6.5 mm fin end: thinner than the 8 mm EPP minimum, said plainly (not hidden, not reshaped)
    assert F["wingtip.thickness"].status == "FAIL" and "8 mm" in F["wingtip.thickness"].message and F["wingtip.thickness"].rule_id == "WGL-MFG-001"
    assert F["wingtip.fit"].rule_id == "MLD-FOAM-001"
    assert not [f for f in res.findings if f.check == "geometry.interference" and f.status == "FAIL"]
    for no in s["parts"]:
        p = next(p for p in res.parts if p.part_no == no)
        assert p.shape.isValid() and any(f.kind == "wingtip" for f in p.features)


def test_composite_raked_laid_up_with_the_skins(rs, wing):
    from dronecad.generate.composite_design import build_composite_design
    plain = build_composite_design(wing.solids[0], wing.mesh, rs, "WNG-001")
    res = build_composite_design(wing.solids[0], wing.mesh, rs, "WNG-001", wingtip=_spec(rs, "raked"))
    F, s = _check_common(res, "raked", "composite")
    assert s["attach"] == "laid_up_with_skins" and s["parts"] == ["WNG-001-SKU", "WNG-001-SKL"]
    assert F["wingtip.fit"].status == "WARN" and F["wingtip.fit"].rule_id == "WGL-MFG-001"   # no composite mould size rule: said, not hidden
    v0 = {p.part_no: p.shape.Volume() for p in plain.parts}
    for no in s["parts"]:
        p = next(p for p in res.parts if p.part_no == no)
        assert p.shape.isValid() and p.shape.Volume() > v0[no]           # the tip skin is part of the panel skin (one layup)
    assert "wingtip" not in (plain.summary or {})                        # without a tip nothing changes


def test_foam_plastic_and_fuselage_refuse_a_tip(rs, wing):
    from dronecad.app.pipeline import build_section
    with pytest.raises(GenerationError) as e:
        build_section("foam_plastic", wing.solids[0], wing.mesh, rs, "WNG-001", "wing", {}, wingtip=_spec(rs, "raked"))
    assert e.value.code == "WINGLET_METHOD_NOT_SUPPORTED"
    with pytest.raises(GenerationError) as e:
        wt._check_target(rs, rs.winglets, "print", "fuselage")
    assert e.value.code == "WINGLET_PART_CLASS_NOT_SUPPORTED"


# ------------------------------------------------------------------ through the API: a NEW version, BOM, joints, work instructions
def _client(tmp):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp / "config")
    f = tmp / "config" / "rules" / "winglets.yaml"                      # own printed tip part, to exercise the joint and the handed part number
    f.write_text(re.sub(r"print_attach: merge_if_fits", "print_attach: own_part", f.read_text(), count=1))
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    return TestClient(create_app(st)), st


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("wgl")
    c, st = _client(tmp)
    pid = c.post("/api/projects", json={"name": "Wingtips"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                                                        "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "alice"})
    assert r.json()["status"] == "READY", r.text
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "alice"})
    assert r.status_code == 201, r.text
    d1 = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d1["status"] == "READY", d1.get("error")
    r = c.post(f"/api/designs/{d1['id']}/wingtip", json={"type_id": "raked", "created_by": "bob"})
    assert r.status_code in (200, 201), r.text
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    return {"c": c, "st": st, "d1": d1, "d2": d2, "choose": r.json()}


def test_api_choosing_a_tip_makes_a_new_version_and_keeps_the_old(api):
    c, d1, d2 = api["c"], api["d1"], api["d2"]
    assert d2["status"] == "READY", d2.get("error")
    assert d2["number"] == d1["number"] + 1 and d2["upload_id"] == d1["upload_id"] and d2["method"] == "print"
    assert d2["options"]["wingtip"]["type_id"] == "raked" and d2["options"]["wingtip"]["rule_id"] == "WGL-RKD-001"
    assert d2["options"]["previous_design_id"] == d1["id"]
    again = c.get(f"/api/designs/{d1['id']}").json()
    assert "wingtip" not in again["options"] and again["summary"] == d1["summary"], "the version the tip was chosen on never changes"
    assert "airworthiness" in api["choose"]["disclaimer"]
    t = c.get(f"/api/designs/{d2['id']}/wingtip").json()
    assert t["current"]["type_id"] == "raked" and t["summary"]["attach"] == "own_part" and t["recommended"] == "blended"
    r = c.post(f"/api/designs/{d2['id']}/wingtip", json={"type_id": "raked", "created_by": "bob"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WINGLET_ALREADY_CHOSEN"
    r = c.post(f"/api/designs/{d1['id']}/wingtip", json={"type_id": "shark_fin", "created_by": "bob"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "WINGLET_TYPE_UNKNOWN" and r.json()["detail"]["hint"]
    r = c.post(f"/api/designs/{d1['id']}/wingtip", json={"type_id": "none", "created_by": "bob"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WINGLET_ALREADY_CHOSEN"


def test_api_handed_tip_parts_bom_joint_and_work_instruction(api):
    c, d2 = api["c"], api["d2"]
    nos = [p["part_no"] for p in d2["parts"]]
    tip = next(n for n in nos if n.endswith("-TIP"))
    bom = c.get(f"/api/designs/{d2['id']}/bom", params={"format": "json"})
    assert bom.status_code == 200, bom.text
    text = bom.text
    assert tip in text and f"{tip}-P" in text, "left and right tips are different parts: the port tip has its own -P part number"
    wi = c.get(f"/api/designs/{d2['id']}/work-instructions", params={"volume_per_month": 100})
    assert wi.status_code == 200, wi.text
    p = wi.json()
    J = [j for j in p["joints"] if j.get("wingtip")]
    assert J and tip in J[0]["key"]
    assert "mirror images" in wi.text and "-P" in wi.text
    pkg = api["st"].state_dir / "designs" / str(d2["id"]) / "package" / "wingtip"
    assert (pkg / "tip.step").stat().st_size > 1000 and (pkg / "wing_with_tip.step").stat().st_size > 1000


def test_api_tip_preview_glb_is_cached_and_identical(api):
    c, d1 = api["c"], api["d1"]
    a = c.get(f"/api/designs/{d1['id']}/wingtip/preview/blended")
    assert a.status_code == 200 and a.content[:4] == b"glTF"
    b = c.get(f"/api/designs/{d1['id']}/wingtip/preview/blended")
    assert hashlib.sha256(a.content).hexdigest() == hashlib.sha256(b.content).hexdigest()
    assert c.get(f"/api/designs/{d1['id']}/wingtip/preview/nope").status_code == 404
