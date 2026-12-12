"""Wing mounted on a fuselage: components, control surfaces and quick-release (segment joints + tool-free root pin with its access hatch)."""
import copy
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.joint_wf import build_wing_fuselage_design
from dronecad.generate.model import GenerationError
from dronecad.generate.orientation import tessellate
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT, with_joint_classes

CAD = ROOT / "samples" / "cad"
OPTS = PrintOptions("bambu_h2s", "petg")
STROBE = {"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.22, "chord_frac": 0.45}
AIL = {"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.92, "hinge_chord_frac": 0.72}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def fuse():
    L = load_cad(CAD / "fuselage_section_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def base(rs, wing, fuse):
    return build_wing_fuselage_design(*wing, *fuse, rs, OPTS, "WNG-001", "FUS-001")


@pytest.fixture(scope="module")
def full(rs, wing, fuse):
    """Control surface + quick-release (segment joints and tool-free root)."""
    return build_wing_fuselage_design(*wing, *fuse, with_joint_classes(rs, wing_segment="field"), OPTS, "WNG-001", "FUS-001", control_surfaces=[AIL], quick_release=True)


@pytest.fixture(scope="module")
def comp(rs, wing, fuse):
    """Component installed in the mounted wing (with quick-release). Returns the design or the GenerationError."""
    try:
        return build_wing_fuselage_design(*wing, *fuse, with_joint_classes(rs, wing_segment="field"), OPTS, "WNG-001", "FUS-001", components=[STROBE], quick_release=True)
    except GenerationError as e:
        return e


def need_comp(d):
    """generate/components.py (hatch retention, owned and being reworked outside joint_wf.py) currently leaves the host
    segment invalid / inside-out (negative volume), in a stand-alone wing too. joint_wf refuses such a wing with INVALID_PART
    instead of mounting garbage; until components.py is fixed these tests report XFAIL rather than hiding it."""
    if isinstance(d, GenerationError):
        assert d.code == "INVALID_PART" and "installing components" in d.message, d.message
        pytest.xfail(f"components.py hatch retention produces an invalid host segment: {d.message}")
    return d


def by_no(d):
    return {p.part_no: p for p in d.parts}


def feats(d, kind):
    return [(p, f) for p in d.parts for f in p.features if f.kind == kind]


def no_fails(d):
    return [f.message for f in d.findings if f.status == "FAIL"]


# ---------------------------------------------------------------- control surface + quick-release
def test_full_assembly_has_all_parts_and_no_failures(full, rs):
    assert no_fails(full) == []
    names = set(by_no(full))
    assert {"WNG-001-CS01", "WNG-001-CS01-PIN", "WNG-001-QR01", "WNG-001-QR00", "WNG-001-SLV", "FUS-001-S01", "WNG-001-S01", "WNG-001-S02",
            "FUS-001-ACC01", "FUS-001-ACC01-SCR"} <= names
    assert not any(n.startswith(("WNG-001-BLT", "WNG-001-INS")) for n in names)        # root screws replaced by the cross pin
    assert full.summary["bolts"] == 0 and full.summary["root_quick_release"] is True and full.summary["assembly"] is True
    assert [c["name"] for c in full.summary["control_surfaces"]] == ["Aileron"]
    assert [q["joint"] for q in full.summary["quick_release"]] == [0, 1]
    for p in full.parts:
        assert p.shape.isValid() and p.shape.Volume() > 0 and len(p.shape.Solids()) == 1 and p.mass_kg > 0, p.part_no
        assert p.features and all(f.rule_id in rs.rule_index and rs.trace(f.rule_id).version == f.rule_version for f in p.features), p.part_no
    assert any(f.check == "geometry.interference" and f.status == "PASS" for f in full.findings)


def test_wing_extras_are_generated_in_the_wing_frame_and_moved_with_it(full, base):
    off = full.summary["wing_offset_mm"]
    assert off == base.summary["wing_offset_mm"]
    cs = tessellate(by_no(full)["WNG-001-CS01"].shape).bounds
    lo, hi = full.summary["control_surfaces"][0]["span_mm"]             # summary: wing frame (span from the root)
    assert lo + off[1] - 1 <= cs[0][1] and cs[1][1] <= hi + off[1] + 1  # solid: assembly frame
    y_seat = full.summary["seat_plane_y_mm"]
    for p in full.parts:
        if p.part_no.startswith(("WNG-001-S0", "WNG-001-CS")):
            assert tessellate(p.shape).bounds[0][1] >= y_seat - 0.05, p.part_no
    # the wing structure is the same as on the plain assembly except where the extras cut/add material
    b, w = by_no(base), by_no(full)
    assert w["WNG-001-S01"].shape.Volume() == pytest.approx(b["WNG-001-S01"].shape.Volume() + sum(
        3.14159 * (f.params["depth_mm"]) * (f.params["diameter_mm"] / 2) ** 2 for f in b["WNG-001-S01"].features if f.kind == "insert_hole"), abs=5.0)    # only the root insert holes differ


# ---------------------------------------------------------------- components
def test_component_pocket_and_cable_pass_into_the_fuselage(comp, base, rs):
    d = need_comp(comp)
    assert no_fails(d) == []
    b, w = by_no(base), by_no(d)
    assert {"WNG-001-STR01", "WNG-001-HCHSTR01", "WNG-001-STR01-SCR"} <= set(w)
    assert [c["component_id"] for c in d.summary["components"]] == ["strobe_light_led"]
    for p in d.parts:
        assert p.shape.isValid() and p.shape.Volume() > 0, p.part_no
        assert all(f.rule_id in rs.rule_index for f in p.features), p.part_no
    kinds = {f.kind for f in w["WNG-001-S01"].features}
    assert {"component_pocket", "cable_channel", "hatch_frame"} <= kinds
    off = d.summary["wing_offset_mm"]
    c0 = d.summary["components"][0]
    body = tessellate(w["WNG-001-STR01"].shape).bounds
    assert body[:, 1].mean() == pytest.approx(c0["span_mm"] + off[1], abs=0.5) and body[:, 0].mean() == pytest.approx(c0["chord_x_mm"] + off[0], abs=0.5)
    cr = rs.component("strobe_light_led")
    passes = [(p, f) for p, f in feats(d, "cable_channel") if p.part_no.startswith("FUS")]
    assert len(passes) == 1 and passes[0][1].rule_id == cr.rule_id
    # the pass-through hole really is in the fuselage seat pad: material there in the plain assembly, none here
    import cadquery as cq
    fp, ff = passes[0]
    x, y, z = ff.location_mm
    probe = cq.Solid.makeCylinder(ff.params["diameter_mm"] / 2 * 0.9, 1.2, cq.Vector(x, y - 1.4, z), cq.Vector(0, 1, 0))
    vol = lambda s: (lambda i: i.Volume() if i.Solids() else 0.0)(s.intersect(probe))
    assert vol(b[fp.part_no].shape) > 0.5 * probe.Volume() and vol(fp.shape) < 0.01
    assert any(f.check == "component.cable_channel" and f.part_no == "FUS-001" for f in d.findings)


def test_control_surface_on_the_mounted_wing(full, rs):
    cs = by_no(full)["WNG-001-CS01"]
    assert {"hinge_nose", "hinge_slot"} <= {f.kind for f in cs.features} and "control_horn" not in {f.kind for f in cs.features}
    assert any(f.kind == "control_horn" for f in by_no(full)["WNG-001-CS01-HRN"].features)   # the horn is its own part
    f = next(f for f in full.findings if f.check == "control_surface.clearance")
    assert f.status == "PASS" and f.rule_id == "AWC-CSC-001"
    host = by_no(full)[f"WNG-001-S0{full.summary['control_surfaces'][0]['segment']}"]
    assert any(x.kind == "control_surface_cut" for x in host.features)


def test_segment_quick_release_on_the_mounted_wing(full):
    q1 = next(q for q in full.summary["quick_release"] if q["joint"] == 1)
    s2 = by_no(full)["WNG-001-S02"]
    assert {"quick_release_boss", "quick_release_hole"} <= {f.kind for f in s2.features if f.rule_id == "JNT-QR-001"}
    tube = by_no(full)["WNG-001-SPAR"]
    holes = [f for f in tube.features if f.kind == "tube_cross_hole"]
    assert {f.rule_id for f in holes} == {"JNT-QR-001", "JNT-QR-002"}
    # drill positions are measured from the tube's real root end (inside the fuselage sleeve)
    t0 = tessellate(tube.shape).bounds[0][1]
    for f in holes:
        assert f.location_mm[1] - t0 == pytest.approx(f.params["from_root_end_mm"], abs=0.3)
    assert next(f for f in holes if f.rule_id == "JNT-QR-001").params["from_root_end_mm"] == q1["tube_drill_from_root_end_mm"]


def test_root_cross_pin_goes_through_collar_sleeve_and_tube(full, base, rs):
    w, b = by_no(full), by_no(base)
    q0 = full.summary["quick_release"][0]
    assert q0["rule_id"] == "JNT-QR-002" and q0["pin"] == "qr_pin_3"
    fseg = next(p for p in full.parts if p.part_no.startswith("FUS") and any(f.rule_id == "JNT-QR-002" for f in p.features))
    assert {f.kind for f in fseg.features if f.rule_id == "JNT-QR-002"} == {"quick_release_boss", "quick_release_hole"}
    pin = w["WNG-001-QR00"]
    lib = rs.fastener("qr_pin_3")
    assert pin.mass_kg == pytest.approx(lib.mass_g / 1000) and pin.features[0].rule_id == lib.rule_id
    # the pin sits inside the fuselage, between the sleeve inner end and the seat plane
    pb = tessellate(pin.shape).bounds
    y_seat = full.summary["seat_plane_y_mm"]
    assert y_seat - 40 < pb[0][1] and pb[1][1] < y_seat
    assert pb[1][2] - pb[0][2] == pytest.approx(lib.length_mm + lib.head_height_mm, abs=0.05)
    # drilled: pin passes through the sleeve, the tube and the collar without overlap
    for no in ("WNG-001-SLV", "WNG-001-SPAR", fseg.part_no):
        v = pin.shape.intersect(w[no].shape)
        assert (v.Volume() if v.Solids() else 0.0) < 0.05, no
    assert w["WNG-001-SLV"].shape.Volume() < b["WNG-001-SLV"].shape.Volume() - 1.0
    # edge distance from the seat face is at least the printed-material and sleeve-material rules
    ed_p = next(e for e in rs.joints.edge_distance_rules if e.material == "petg").min_edge_distance_diameters
    ed_s = next(e for e in rs.joints.edge_distance_rules if e.material == "al_6061_t6").min_edge_distance_diameters
    assert q0["edge_distance_mm"] >= max(ed_p, ed_s) * lib.thread_diameter_mm - 1e-6
    f = {x.check: x for x in full.findings if x.rule_id in ("JNT-QR-002", "JNT-ACC-001")}
    assert f["joint.quick_release"].status == "PASS" and "Drill the spar tube" in f["joint.quick_release"].message
    assert f["joint.quick_release_capture"].status == "PASS"
    acc = f["joint.quick_release_access"]                 # was a WARN ("no access hatch generated") before JNT-ACC-001
    assert acc.status == "PASS" and acc.rule_id == "JNT-ACC-001" and "28 x 28 mm" in acc.message and "JNT-QR-002" in acc.message
    assert not any(x.status == "WARN" and x.check == "joint.quick_release_access" for x in full.findings)
    # dowels still locate the wing; no screws/inserts at the root
    assert sum(1 for p, x in feats(full, "pin_hole") if x.rule_id == "JNT-WF-003") == 4
    assert not feats(full, "insert_hole") and not feats(full, "bolt_hole")


def test_base_assembly_is_unchanged_by_the_new_options(base):
    assert base.summary["bolts"] == 2 and "quick_release" not in base.summary and "components" not in base.summary
    assert base.summary["findings"]["FAIL"] == 0
    assert not any(f.rule_id in ("JNT-QR-002", "JNT-ACC-001") for p in base.parts for f in p.features)
    assert "root_pin_access" not in base.summary and not any(p.part_no.startswith("FUS-001-ACC") for p in base.parts)


# ---------------------------------------------------------------- access hatch over the root pin (JNT-ACC-001)
def _vol(a, b):
    i = a.intersect(b)
    return i.Volume() if i.Solids() else 0.0


def test_root_pin_access_hatch_parts_are_valid_traced_and_in_the_documents(full, rs):
    from dronecad.export.documents import nomenclature_rows
    w = by_no(full)
    acc_rule = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-ACC-001")
    ap = acc_rule.typed_parameters()
    scr_lib = rs.fastener(ap.fastener)
    cover, screws = w["FUS-001-ACC01"], w["FUS-001-ACC01-SCR"]
    assert cover.process == "print" and cover.material_id == "petg" and cover.shape.isValid() and len(cover.shape.Solids()) == 1
    assert 500 < cover.shape.Volume() < 10000 and cover.mass_kg > 0
    assert {f.kind for f in cover.features} == {"hatch_cover", "hatch_retention"} and all(f.rule_id == "JNT-ACC-001" and f.rule_version == acc_rule.version for f in cover.features)
    assert screws.qty == ap.fastener_count == 4 and screws.mass_kg == pytest.approx(scr_lib.mass_g / 1000) and screws.features[0].rule_id == scr_lib.rule_id
    host = w[full.summary["root_pin_access"]["host_part_no"]]
    assert {"access_opening", "hatch_frame"} <= {f.kind for f in host.features if f.rule_id == "JNT-ACC-001"}
    hf = next(f for f in host.features if f.kind == "hatch_frame")     # pilot holes sized from the fastener rule, which is cited
    assert hf.params["pilot_diameter_mm"] == pytest.approx(scr_lib.pilot_hole_diameter_mm) and hf.params["pilot_rule_id"] == scr_lib.rule_id
    assert host.shape.isValid() and len(host.shape.Solids()) == 1
    # opening size from the rules: pin head (fastener library) + 2 x hand clearance (JNT-ACC-001)
    pin = rs.fastener("qr_pin_3")
    s = pin.head_diameter_mm + 2 * ap.hand_clearance_mm
    ra = full.summary["root_pin_access"]
    assert ra["opening_mm"] == [pytest.approx(s), pytest.approx(s)] and ra["rule_id"] == "JNT-ACC-001" and ra["part_no"] == "FUS-001-ACC01"
    # clear of the fuselage frames: no frame plane inside the opening (with the frame thickness)
    op = next(f for f in host.features if f.kind == "access_opening")
    ox = op.location_mm[0]
    rib_t = next(f for f in host.features if f.kind == "rib").params["thickness_mm"]
    for f in host.features:
        if f.kind == "rib":
            assert abs(f.location_mm[0] - ox) >= s / 2 + rib_t / 2, f.location_mm
    # retention: edge distance from the printed-material rule, PASS finding
    ed = next(e for e in rs.joints.edge_distance_rules if e.material == "petg")
    ret = next(f for f in full.findings if f.check == "joint.access_hatch_retention")
    assert ret.status == "PASS" and ret.rule_id == "JNT-ACC-001" and ed.rule_id in ret.message
    assert next(f for f in cover.features if f.kind == "hatch_retention").params["edge_distance_mm"] == pytest.approx(ed.min_edge_distance_diameters * scr_lib.thread_diameter_mm)
    # mass and documents: the cover is a printed fuselage part in the section mass, the BOM rows carry it
    assert full.summary["printed_mass_kg"] == pytest.approx(sum(p.mass_kg for p in full.parts if p.process == "print"))
    rows = {r["part_no"]: r for r in nomenclature_rows(full)}
    assert rows["FUS-001-ACC01"]["make_buy"] == "Make" and "JNT-ACC-001" in rows["FUS-001-ACC01"]["rules"]
    assert rows["FUS-001-ACC01-SCR"]["make_buy"] == "Buy" and rows["FUS-001-ACC01-SCR"]["qty"] == 4
    fus_row = next(r for r in nomenclature_rows(full) if r["level"] == 0 and r["name"] == "Fuselage")      # assembly rows carry the roll-up (no part_no)
    assert fus_row["mass_g_total"] == pytest.approx(sum(p.mass_kg * p.qty for p in full.parts if p.part_no.startswith("FUS")) * 1000, abs=0.01)


def test_root_pin_is_reachable_through_the_hatch_and_the_cover_closes_it_flush(full, base):
    import cadquery as cq
    w, b = by_no(full), by_no(base)
    cover = w["FUS-001-ACC01"]
    host = w[full.summary["root_pin_access"]["host_part_no"]]
    pin = w["WNG-001-QR00"]
    pb = tessellate(pin.shape).bounds
    x, y = (pb[0][0] + pb[1][0]) / 2, (pb[0][1] + pb[1][1]) / 2
    head_r = (pb[1][0] - pb[0][0]) / 2
    top = float(tessellate(b["FUS-001-S01"].shape).bounds[1][2]) + 5
    # a finger-sized column over the whole pin head, from the head straight up out of the fuselage
    probe = cq.Solid.makeCylinder(head_r, top - pb[1][2], cq.Vector(x, y, pb[1][2]), cq.Vector(0, 0, 1))
    assert _vol(b["FUS-001-S01"].shape, probe) > 20.0               # without the hatch the top skin is in the way
    assert _vol(host.shape, probe) < 0.01                            # with it nothing of the fuselage is
    assert _vol(cover.shape, probe) == pytest.approx(_vol(b["FUS-001-S01"].shape, probe), rel=0.05)   # ...until the cover is fitted
    # the hand room: the whole opening column down to the head is free
    ra = full.summary["root_pin_access"]
    cx, cy, _ = ra["opening_center_mm"]
    sx, sy = ra["opening_mm"]
    room = cq.Solid.makeBox(sx - 1.0, sy - 1.0, top - pb[1][2] - 1.0, cq.Vector(cx - sx / 2 + 0.5, cy - sy / 2 + 0.5, pb[1][2] + 1.0))
    assert _vol(host.shape, room) < 0.01
    # flush: the cover's outer surface is the original skin (same top height over the opening), and it does not overlap the host
    lid = cq.Solid.makeBox(sx - 2.0, sy - 2.0, top, cq.Vector(cx - sx / 2 + 1.0, cy - sy / 2 + 1.0, 0.0))
    assert cover.shape.intersect(lid).BoundingBox().zmax == pytest.approx(b["FUS-001-S01"].shape.intersect(lid).BoundingBox().zmax, abs=0.05)
    assert _vol(host.shape, cover.shape) < 0.01
    # the fuselage lost the skin plug and gained the retention frame; the frame never reaches the pin collar
    assert host.shape.Volume() != pytest.approx(b["FUS-001-S01"].shape.Volume(), abs=1.0)
    collar = next(f for f in host.features if f.kind == "quick_release_boss")
    assert tessellate(cover.shape).bounds[0][2] > collar.location_mm[2] + collar.params["boss_radius_mm"]
    assert not any(f.check == "geometry.interference" and f.status != "PASS" for f in full.findings)


# ---------------------------------------------------------------- refusals
def test_bad_inputs_fail_before_any_cad(rs, wing, fuse):
    import time
    t0 = time.time()
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, rs, OPTS, "W", "F", components=[{"component_id": "strobe_light_led", "span_frac": 2.0}])
    assert e.value.code == "COMPONENT_BAD_INPUT"
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, rs, OPTS, "W", "F", control_surfaces=[{"name": "x", "span_from_frac": 0.9, "span_to_frac": 0.5}])
    assert e.value.code == "COS_BAD_INPUT"
    assert time.time() - t0 < 10


def test_root_pin_too_short_is_refused_with_numbers_before_any_cad(rs, wing, fuse):
    import time
    rs2 = copy.deepcopy(rs)
    j = next(j for j in rs2.joints.joint_types if j.rule_id == "JNT-QR-002")
    object.__setattr__(j, "parameters", {**j.parameters, "boss_wall_mm": 12})   # ~37 mm collar: a 24 mm pin cannot pass it (rule models are frozen)
    t0 = time.time()
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, rs2, OPTS, "W", "F", quick_release=True)
    assert e.value.code == "QR_ROOT_PIN_TOO_SHORT" and "JNT-QR-002" in e.value.message and "pin_fastener" in e.value.hint
    assert time.time() - t0 < 10


def _with_acc_params(rs, **kw):
    rs2 = copy.deepcopy(rs)
    j = next(j for j in rs2.joints.joint_types if j.rule_id == "JNT-ACC-001")
    object.__setattr__(j, "parameters", {**j.parameters, **kw})        # rule models are frozen
    return rs2


def test_access_hatch_rule_problems_are_refused_before_any_cad(rs, wing, fuse):
    import time
    t0 = time.time()
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, _with_acc_params(rs, fastener="m9_unobtainium"), OPTS, "W", "F", quick_release=True)
    assert e.value.code == "RULE_MISSING" and "JNT-ACC-001" in e.value.message and "m9_unobtainium" in e.value.message
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, _with_acc_params(rs, fit_clearance_mm=1.0), OPTS, "W", "F", quick_release=True)
    assert e.value.code == "RULE_UNSUPPORTED" and "fit_clearance_mm" in e.value.message
    assert time.time() - t0 < 10


def test_access_opening_that_cannot_clear_the_frames_is_refused_with_a_hint(rs, wing, fuse):
    # 2 x 20 mm hand clearance + 8 mm pin head = 48 mm opening: wider than the 40 mm frame pitch of the sample fuselage
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, _with_acc_params(rs, hand_clearance_mm=20), OPTS, "W", "F", quick_release=True)
    assert e.value.code == "QR_ROOT_ACCESS_NO_ROOM" and "JNT-ACC-001" in e.value.message and "48 mm opening" in e.value.message and "frames" in e.value.message
    assert "wing_x_mm" in e.value.hint and "hand_clearance_mm" in e.value.hint


def test_component_in_the_root_joint_zone_is_refused(rs, wing, fuse):
    with pytest.raises(GenerationError) as e:
        build_wing_fuselage_design(*wing, *fuse, rs, OPTS, "W", "F", components=[{**STROBE, "span_frac": 0.0}])
    assert e.value.code == "COMPONENT_NEAR_JOINT" and "span_frac" in e.value.hint


# ---------------------------------------------------------------- API
def test_api_quick_release_and_component_and_control_surface_versions_on_a_mounted_wing(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    j = tmp_path / "config" / "rules" / "joints.yaml"                    # every wing segment joint a field joint (JNT-FLD-001), as the fixtures above
    j.write_text(j.read_text().replace("{location: wing_segment, joint_class: transport_split, max_transport_length_mm: 1500,", "{location: wing_segment, joint_class: field,"))
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "AsmX"}).json()["id"]
    ids = {}
    for name, cls in (("wing_rough.step", "wing"), ("fuselage_section_rough.step", "fuselage")):
        with open(CAD / name, "rb") as f:
            u = c.post(f"/api/projects/{pid}/uploads", files={"file": (name, f)}).json()
        c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": cls, "unit_scale": 1.0, "confirmed_by": "a"})
        ids[cls] = u["id"]
    r = c.post(f"/api/uploads/{ids['wing']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "fuselage_upload_id": ids["fuselage"],
                                                           "quick_release": True, "created_by": "a"})
    assert r.status_code == 201, r.text
    got = c.get(f"/api/designs/{r.json()['id']}").json()
    assert got["status"] == "READY", got.get("error")
    s = got["summary"]
    assert s["assembly"] is True and s["root_quick_release"] is True and s["bolts"] == 0 and s["findings"]["FAIL"] == 0
    names = {p["part_no"] for p in got["parts"]}
    assert {"WNG-001-QR00", "WNG-001-QR01", "FUS-001-S01", "FUS-001-ACC01", "FUS-001-ACC01-SCR"} <= names and not any(n.startswith("WNG-001-BLT") for n in names)
    # the component and control-surface endpoints now accept a mounted wing and passes the list through to the generator
    # (a reversed span fails at input parsing, before any CAD, so this stays fast)
    r2 = c.post(f"/api/designs/{got['id']}/control-surfaces", json={"control_surfaces": [{"name": "x", "span_from_frac": 0.9, "span_to_frac": 0.5}], "created_by": "a"})
    assert r2.status_code == 201, r2.text
    got2 = c.get(f"/api/designs/{r2.json()['id']}").json()
    assert got2["status"] == "FAILED" and got2["error"]["code"] == "COS_BAD_INPUT"
    r3 = c.post(f"/api/designs/{got['id']}/components", json={"components": [{"component_id": "strobe_light_led", "span_frac": 5}], "created_by": "a"})
    assert r3.status_code == 201, r3.text
    assert c.get(f"/api/designs/{r3.json()['id']}").json()["error"]["code"] == "COMPONENT_BAD_INPUT"
