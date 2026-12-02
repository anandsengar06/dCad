"""CNC machining (dronecad.cnc, cnc.yaml, /api/{uploads|designs}/{id}/cnc).

Hand-verifiable cases: a plate with a known sharp-cornered cut-out (corners flagged at their positions) and a filleted one (radius
measured), hole -> tap-drill matching from the rule table (M3 = 2.5 mm, M4 = 3.3 mm), a block with features on three faces (three
access directions + the facing flip), stock selection and buy-to-fly on a known box, a turned pin with a groove, removal volume =
stock - part exactly, the cycle time rebuilt by hand from the cutting data, shelf nesting of rectangles with a hand-checked layout,
byte-identical DXF, rule-file validation errors and an API round trip (report, brief, CSV, nesting SVG / DXF, choices, export,
production plan, quality plan, work instructions). Sample parts: an aluminium wing-joiner / spar-socket block and a 3-rib plywood set
(cadquery, `joiner_block()` / `rib_set()`; also used for the screenshots)."""
import hashlib
import io
import json
import math
import shutil
import zipfile

import cadquery as cq
import numpy as np
import pytest
import trimesh

from dronecad.cnc import CncError
from dronecad.cnc.nesting import kits_per_sheet, nest, normalise, write_sheet_dxf
from dronecad.cnc.report import part_report
from dronecad.generate.orientation import tessellate
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def mesh(wp, tol=0.01):
    return tessellate(wp.val() if hasattr(wp, "val") else wp, tol)


# ---------------------------------------------------------------- sample parts (also used for the screenshots)
def joiner_block():
    """Aluminium wing joiner / spar socket block 70 x 40 x 30 mm: a blind 12 mm spar-tube socket from +Y (28 mm deep), a 10 mm deep
    lightening pocket with 6 mm corner radii from +Z, two M4 tap-drill holes (3.3 mm, 12 mm deep) from +Z for the root bolts and two
    6 mm dowel holes through Z."""
    b = cq.Workplane("XY").box(70, 40, 30)
    b = b.cut(cq.Workplane("XY").box(36, 14, 10).edges("|Z").fillet(6).translate((0, -6, 10)))
    b = b.cut(cq.Workplane().add(cq.Solid.makeCylinder(6, 28, cq.Vector(0, -8, -6), cq.Vector(0, 1, 0))))
    for x in (-27.0, 27.0):
        b = b.cut(cq.Workplane().add(cq.Solid.makeCylinder(1.65, 12, cq.Vector(x, 10, 3), cq.Vector(0, 0, 1))))
        b = b.cut(cq.Workplane().add(cq.Solid.makeCylinder(3.0, 30, cq.Vector(x, -12, -15), cq.Vector(0, 0, 1))))
    return b


def naca00(t: float, chord: float, n: int = 40):
    xs = [chord * (1 - math.cos(math.pi * i / n)) / 2 for i in range(n + 1)]
    yt = lambda x: 5 * t * chord * (0.2969 * math.sqrt(x / chord) - 0.1260 * x / chord - 0.3516 * (x / chord) ** 2
                                     + 0.2843 * (x / chord) ** 3 - 0.1036 * (x / chord) ** 4)
    up = [(x, yt(x)) for x in xs]
    lo = [(x, -yt(x)) for x in reversed(xs[1:-1])]
    return up + lo


def rib(chord: float, y: float):
    """Plywood rib 3 mm thick in the XZ plane at station y: NACA 0012 outline, 10 mm spar hole at 25 % chord, one lightening hole."""
    w = cq.Workplane("XZ").polyline(naca00(0.12, chord)).close().extrude(-3)
    w = w.cut(cq.Workplane("XZ").center(0.25 * chord, 0).circle(5).extrude(-3))
    w = w.cut(cq.Workplane("XZ").center(0.55 * chord, 0).slot2D(0.18 * chord, 0.05 * chord).extrude(-3))
    return w.translate((0, y, 0))


def rib_set():
    return [rib(c, y) for c, y in ((180.0, 0.0), (160.0, 120.0), (140.0, 240.0))]


# ---------------------------------------------------------------- rules
def test_cnc_rule_file_valid_placeholder_and_errors(rs, texts, schema_dir):
    assert rs.cnc is not None and "cnc.yaml" in rs.placeholder_files
    assert sum(1 for r in rs.rule_index.values() if r.file == "cnc.yaml") == 61
    assert rs.trace("CNC-THR-M3").file == "cnc.yaml" and rs.cnc.thread_for_tap_drill(2.5, 0.05).thread == "M3"
    assert {p.id for p in rs.dfm.processes} >= {"cnc_milling_3axis", "cnc_turning", "cnc_router_plate"}
    bad = dict(texts)
    bad["cnc.yaml"] = bad["cnc.yaml"].replace("tap_drill_mm: 2.5,", "tap_drill_mm: 3.5,", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any(i.file == "cnc.yaml" and "tap_drill_mm" in i.message and i.rule_id == "CNC-THR-M3" for i in issues)
    bad = dict(texts)
    bad["cnc.yaml"] = bad["cnc.yaml"].replace("    material: al_6061_t6\n", "    material: unobtainium\n", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any("unobtainium" in i.message and i.rule_id == "CNC-STK-AL6061" and i.source == "crossref" for i in issues)
    bad = dict(texts)
    bad["cnc.yaml"] = bad["cnc.yaml"].replace("  part_spacing_mm: 6 ", "  part_spacing_mm: 2 ", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any("part_spacing_mm" in i.message and i.rule_id == "CNC-PLT-001" for i in issues)
    bad = dict(texts)
    bad["cnc.yaml"] = bad["cnc.yaml"].replace("  roughing_removal_rate_mm3_per_s: 800\n", "  roughing_removal_rate_mm3_per_s: -1\n", 1)
    r, issues = validate_texts(bad, schema_dir)
    assert r is None and any(i.file == "cnc.yaml" and i.rule_id == "CNC-CUT-AL" for i in issues)
    gone = dict(texts)
    del gone["cnc.yaml"]
    r, issues = validate_texts(gone, schema_dir)
    assert r is not None and r.cnc is None and any(i.file == "cnc.yaml" and i.severity == "WARNING" for i in issues)
    with pytest.raises(CncError) as e:
        part_report(trimesh.creation.box([10, 10, 10]), part_no="X", name="x", rs=r)
    assert e.value.code == "CNC_RULES_MISSING" and e.value.hint


def test_cnc_schema_matches_models(schema_dir):
    from dronecad.rules import cnc_model as CM
    from dronecad.rules.loader import schema_set
    s = schema_set(schema_dir).schemas["cnc"]
    obj = lambda k: set(s["properties"][k]["properties"])
    items = lambda k: set(s["properties"][k]["items"]["properties"])
    pairs = [(obj("classification"), CM.CncClassification), (obj("setups"), CM.CncSetups), (obj("allowances"), CM.CncAllowances),
             (items("machines"), CM.CncMachine), (items("stock_materials"), CM.CncStock), (obj("tooling"), CM.CncTooling),
             (items("threads"), CM.CncThread), (items("cutting"), CM.CncCutting), (obj("plate_cutting"), CM.CncPlateCutting),
             (items("finishes"), CM.CncFinish), (obj("cost"), CM.CncCost), (items("metal_joints"), CM.CncMetalJoint),
             (items("joint_adhesives"), CM.CncAdhesive), (items("joint_torque"), CM.CncTorque), (obj("machined_part_steps"), CM.CncPartSteps),
             (set(s["properties"]["machined_part_steps"]["properties"]["steps"]["items"]["properties"]), CM.CncStep),
             (items("inspection"), CM.CncInspection), (set(s["properties"]), CM.CncFile)]
    for fields, model in pairs:
        assert fields == set(model.model_fields), model.__name__


# ---------------------------------------------------------------- classification and DFM checks
def test_plate_sharp_corners_flagged_at_their_positions_and_fillet_measured(rs):
    p = cq.Workplane("XY").box(120, 60, 3)
    p = p.cut(cq.Workplane("XY").box(20, 20, 3).translate((-30, 0, 0)))                       # sharp square cut-out, corners (-40..-20, -10..10)
    p = p.cut(cq.Workplane("XY").box(20, 20, 3).edges("|Z").fillet(4).translate((30, 0, 0)))   # filleted r 4 cut-out
    r, _ = part_report(mesh(p), part_no="PL-1", name="plate", rs=rs, material_id="birch_ply")
    assert r["class"] == "plate" and r["plate"]["thickness_mm"] == pytest.approx(3.0) and r["machine"]["id"] == "router_2_5d"
    fails = [f for f in r["findings"] if f["check"] == "cnc.corner" and f["status"] == "FAIL"]
    assert len(fails) == 4 and all(f["rule_id"] == "CNC-PLT-001" for f in fails)
    got = sorted((round(f["location_mm"][0]), round(f["location_mm"][1])) for f in fails)
    assert got == [(-40, -10), (-40, 10), (-20, -10), (-20, 10)]
    fil = [c for c in r["corners"]["list"] if c["location_mm"][0] > 0]
    assert fil and min(c["radius_mm"] for c in fil) == pytest.approx(4.0, rel=0.05)              # tessellated fillet radius from its facets
    assert all(c["radius_mm"] >= 1.5875 for c in fil)


def test_holes_match_tap_drills_and_clearance_from_the_rule_table(rs):
    b = cq.Workplane("XY").box(80, 40, 20)
    for x, d in ((-30, 2.5), (-15, 3.3), (0, 3.4), (15, 6.0), (30, 7.3)):
        b = b.cut(cq.Workplane("XY").circle(d / 2).extrude(20).translate((x, 0, -10)))
    r, _ = part_report(mesh(b), part_no="HB-1", name="holes", rs=rs, material_id="al_6061_t6")
    by = {h["diameter_mm"]: h for h in r["holes"]}
    assert set(by) == {2.5, 3.3, 3.4, 6.0, 7.3} and all(h["kind"] == "through" and h["axis"] == "Z" for h in r["holes"])
    assert by[2.5]["operation"] == "tap" and by[2.5]["thread"] == "M3" and by[2.5]["thread_rule_id"] == "CNC-THR-M3"
    assert by[3.3]["thread"] == "M4" and by[3.4]["clearance_for"] == "M3" and by[3.4]["operation"] == "drill"
    assert by[6.0]["operation"] == "drill" and by[6.0]["drill_mm"] == 6.0 and by[7.3]["operation"] == "nonstandard"
    th = [f for f in r["findings"] if f["check"] == "cnc.thread" and f["status"] == "INFO"]
    assert {f["rule_id"] for f in th} == {"CNC-THR-M3", "CNC-THR-M4"} and "go / no-go" in th[0]["message"]
    ns = [f for f in r["findings"] if f["check"] == "cnc.hole_size" and f["status"] == "WARN"]
    assert len(ns) == 1 and "7.3" in ns[0]["message"] and ns[0]["location_mm"][0] == pytest.approx(30, abs=0.01)
    kinds = {k["kind"] for k in r["critical_features"]}
    assert {"machined_thread", "machined_hole_diameter", "machined_hole_position", "machined_flatness"} <= kinds


def block_three_faces():
    b = cq.Workplane("XY").box(60, 40, 30)
    b = b.cut(cq.Workplane("XY").box(30, 20, 10).translate((0, 0, 10)))                     # pocket from +Z (sharp corners)
    b = b.cut(cq.Workplane("YZ").circle(2.5).extrude(12).translate((18, 0, -5)))            # blind 5 mm hole from +X
    b = b.cut(cq.Workplane("XZ").circle(1.25).extrude(-8).translate((-15, -20, -5)))        # blind 2.5 mm (M3 tap drill) from -Y
    return b


def test_setups_for_a_block_with_features_on_three_faces(rs):
    r, _ = part_report(mesh(block_three_faces()), part_no="BK-1", name="block", rs=rs, material_id="al_6061_t6")
    su = r["setups"]
    assert r["class"] == "prismatic" and set(su["feature_directions"]) == {"+Z", "+X", "-Y"}
    assert su["primary"] == "+Z" and [s["direction"] for s in su["setups"]] == ["+Z", "-Z", "+X", "-Y"] and su["count"] == 4   # + facing flip
    assert {h["id"]: h["open_directions"] for h in r["holes"]} == {"H1": ["+X"], "H2": ["-Y"]}
    corners = [f for f in r["findings"] if f["check"] == "cnc.corner" and f["status"] == "FAIL"]
    assert len(corners) == 4 and all(f["location_mm"][2] == pytest.approx(10.0, abs=0.01) for f in corners)   # pocket corners, mid-height


def test_stock_buy_to_fly_removal_and_cycle_time_by_hand(rs):
    box = trimesh.creation.box([50, 30, 20])
    r, _ = part_report(box, part_no="BX-1", name="box", rs=rs, material_id="al_6061_t6", volume_per_month=1000)
    s = r["stock"]
    a = rs.cnc.allowances.block_allowance_mm                                                # 1.5 per side
    T = min(t for t in rs.cnc.stock("al_6061_t6").plate_thicknesses_mm if t >= 20 + 2 * a)  # 25 mm plate
    assert T == 25 and s["blank_mm"] == [50 + 2 * a, 30 + 2 * a, 25] and s["thickness_axis"] == "Z"
    sv = 53 * 33 * 25
    assert s["volume_mm3"] == pytest.approx(sv) and s["removal_mm3"] == pytest.approx(sv - 30000.0)          # stock - part, exactly
    assert s["buy_to_fly"] == pytest.approx(sv / 30000.0, abs=1e-3)
    assert s["stock_mass_g"] == pytest.approx(sv * 1e-9 * 2700 * 1000, abs=1e-3)
    cut, m = rs.cnc.cutting_for("aluminium"), rs.cnc.machine("mill_3axis")
    setups = r["setups"]["count"]
    assert setups == 2                                                                      # OP10 +Z, OP20 flip to face the back
    tools = 3                                                                               # roughing, finishing, chamfer
    cutting = (sv - 30000.0) / cut.roughing_removal_rate_mm3_per_s + (2 * (50 * 30 + 50 * 20 + 30 * 20)) / cut.finishing_area_rate_mm2_per_s
    cycle = cutting * (1 + m.rapid_overhead_pct / 100) + (tools + 2 * (setups - 1)) * m.tool_change_s + setups * m.load_unload_s
    assert r["cycle"]["cycle_s"] == pytest.approx(cycle, abs=1e-3) and r["cycle"]["tool_changes"] == 5
    c = r["cost"]
    batch = math.ceil(1000 / rs.cnc.cost.batches_per_month_count)
    assert c["batch_size"] == batch and c["setup_eur"] == pytest.approx(setups * m.setup_s / batch / 3600 * m.machine_rate_eur_per_h, abs=1e-4)
    assert c["machine_eur"] == pytest.approx(cycle / 3600 * m.machine_rate_eur_per_h, abs=1e-3)
    hours = (cycle * 1000 + setups * m.setup_s * rs.cnc.cost.batches_per_month_count) / 3600
    assert c["machine_hours_per_month"] == pytest.approx(hours, abs=0.01)
    assert c["machines_needed"] == math.ceil(hours / (rs.dfm.plant.machine_hours_per_month * rs.dfm.plant.max_loading_pct / 100))


def test_turned_pin_with_groove_detected_and_bar_stock(rs):
    pin = cq.Workplane("XY").circle(10).extrude(50)
    pin = pin.cut(cq.Workplane("XY").workplane(offset=20).circle(11).circle(8).extrude(3))
    pin = pin.cut(cq.Workplane("XY").workplane(offset=35).circle(3).extrude(15))           # 6 mm axial bore from the top
    r, _ = part_report(mesh(pin), part_no="PN-1", name="pin", rs=rs, material_id="stainless_a2")
    assert r["class"] == "turned" and r["turned"]["axis"] == "Z" and r["turned"]["max_diameter_mm"] == pytest.approx(20.0, abs=1e-3)
    assert r["machine"]["id"] == "lathe" and r["stock"]["form"] == "bar" and r["stock"]["stock_id"] == "ss_304"
    assert r["stock"]["diameter_mm"] == min(d for d in rs.cnc.stock("ss_304").bar_diameters_mm if d >= 21) == 25
    assert r["stock"]["length_mm"] == pytest.approx(50 + rs.cnc.allowances.bar_length_allowance_mm)
    vol = abs(mesh(pin).volume)
    assert r["stock"]["removal_mm3"] == pytest.approx(math.pi * 25 ** 2 / 4 * 53 - vol, rel=1e-6)
    assert [h["open_directions"] for h in r["holes"]] == [["+Z"]] and r["setups"]["count"] == 1
    assert not [f for f in r["findings"] if f["status"] == "FAIL"]
    block = trimesh.creation.box([40, 20, 20])
    rb, _ = part_report(block, part_no="SQ-1", name="square bar", rs=rs)
    assert rb["class"] == "prismatic"                                                       # square section is not a turned part


def test_free_form_part_needs_5axis(rs):
    s = trimesh.creation.icosphere(subdivisions=3, radius=1.0)
    s.apply_scale([30.0, 20.0, 12.0])                       # ellipsoid: double-curved, not a body of revolution (a sphere would be turned)
    r, _ = part_report(s, part_no="SP-1", name="pebble", rs=rs, material_id="al_6061_t6")
    assert r["class"] == "needs_5axis" and any(f["check"] == "cnc.class" and f["status"] == "FAIL" for f in r["findings"])


# ---------------------------------------------------------------- nesting
def test_shelf_nesting_of_rectangles_hand_checked():
    from shapely.geometry import box
    items = [{"key": f"R{i}", "part_no": f"R{i}", "poly": normalise(box(0, 0, 300, 100))[0], "area_mm2": 30000.0} for i in range(4)]
    n = nest(items, 1000, 500, margin=10, spacing=6)
    sh = n["sheets"]
    assert len(sh) == 1 and [(p["x_mm"], p["y_mm"]) for p in sh[0]["placements"]] == [(10, 10), (316, 10), (622, 10), (10, 116)]
    assert sh[0]["utilisation_pct"] == pytest.approx(24.0)                                 # 4 x 30000 / 500000
    tall = [{"key": "T", "part_no": "T", "poly": normalise(box(0, 0, 50, 470))[0], "area_mm2": 23500.0}]
    nt = nest(tall, 1000, 500, 10, 6)
    assert nt["sheets"][0]["placements"][0]["w_mm"] == pytest.approx(470)                  # long side along X
    K, _ = kits_per_sheet(items, 1000, 500, 10, 6, [])
    assert K == 3                                       # 12 rectangles: 3 per shelf, shelves at y 10 / 116 / 222 / 328 (+100 <= 490); 16 need 6 shelves
    pair = nest([{"key": "L", "part_no": "L", "poly": normalise(box(0, 0, 200, 80))[0], "area_mm2": 16000.0},
                 {"key": "Z", "part_no": "Z", "poly": normalise(box(0, 0, 50, 50))[0], "area_mm2": 2500.0},
                 {"key": "R", "part_no": "R", "poly": normalise(box(0, 0, 200, 80))[0], "area_mm2": 16000.0}], 1000, 500, 10, 6, pairs=[("L", "R")])
    pl = {p["part_no"]: p for p in pair["sheets"][0]["placements"]}
    assert (pl["L"]["x_mm"], pl["R"]["x_mm"], pl["L"]["y_mm"], pl["R"]["y_mm"]) == (10, 216, 10, 10)        # mirror pair side by side


def test_kits_per_sheet_counts():
    from shapely.geometry import box
    kit = [{"key": "A", "part_no": "A", "poly": normalise(box(0, 0, 300, 100))[0], "area_mm2": 30000.0}]
    K, rep = kits_per_sheet(kit, 1000, 500, 10, 6, [])
    # 3 per shelf ((980 + 6) // 306), shelves: 10 + k x 106 <= 490 -> 4 shelves -> 12
    assert K == 12 and len(rep["sheets"]) == 1


def test_dxf_bytes_are_deterministic_and_layered(rs, tmp_path):
    rows = [part_report(mesh(r), part_no=f"RIB-{i + 1}", name="rib", rs=rs, material_id="birch_ply")[0] for i, r in enumerate(rib_set())]
    from dronecad.cnc.report import cnc_report, sheet_dxf
    rep = cnc_report(rows, rs, volume_per_month=1000, not_machined=[], mirror_pairs=[], scenarios=[1000, 3000])
    n = rep["nesting"][0]
    assert n["parts_per_aircraft"] == 3 and n["kits_per_sheet"] >= 1 and n["sheets_for"][0] == {"aircraft": 1, "sheets": 1}
    assert n["sheets_for"][3]["sheets"] == math.ceil(1000 / n["kits_per_sheet"])
    sh = n["production_layout"]["sheets"][0]
    a, b = tmp_path / "a.dxf", tmp_path / "b.dxf"
    sheet_dxf(a, n, sh, rep)
    sheet_dxf(b, n, sh, rep)
    assert a.read_bytes() == b.read_bytes()
    import ezdxf
    doc = ezdxf.readfile(str(a))
    layers = {e.dxf.layer for e in doc.modelspace()}
    assert {"CUT", "HOLES", "ENGRAVE", "TABS", "SHEET"} <= layers
    assert sum(1 for e in doc.modelspace() if e.dxftype() == "CIRCLE" and e.dxf.layer == "HOLES") == 3 * n["kits_per_sheet"]   # spar holes
    texts = {e.dxf.text for e in doc.modelspace() if e.dxftype() == "TEXT"}
    assert texts == {"RIB-1", "RIB-2", "RIB-3"}


def test_joiner_block_sample_and_determinism(rs):
    m = mesh(joiner_block())
    a, _ = part_report(m, part_no="JNR-1", name="wing joiner", rs=rs, material_id="al_6061_t6", scenarios=[1000, 3000, 5000])
    b, _ = part_report(m, part_no="JNR-1", name="wing joiner", rs=rs, material_id="al_6061_t6", scenarios=[1000, 3000, 5000])
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert a["class"] == "prismatic"
    by = {h["diameter_mm"]: h for h in a["holes"]}
    assert by[12.0]["kind"] == "blind" and by[12.0]["open_directions"] == ["+Y"] and by[12.0]["depth_mm"] == pytest.approx(28.0, abs=1e-3)
    assert by[3.3]["thread"] == "M4" and by[6.0]["kind"] == "through" and by[6.0]["operation"] == "drill"
    assert [s["direction"] for s in a["setups"]["setups"]] == ["+Z", "-Z", "+Y"]
    assert not [f for f in a["findings"] if f["status"] == "FAIL"] and not [f for f in a["findings"] if f["check"] == "cnc.pocket"]
    assert not [f for f in a["findings"] if f["check"] == "cnc.corner" and f["status"] == "FAIL"]       # r 6 pocket corners are fine
    assert any(k["kind"] == "machined_bore_diameter" and k["classification"] == "critical" for k in a["critical_features"])
    assert [s["aircraft_per_month"] for s in a["scenarios"]] == [1000, 3000, 5000]
    assert a["scenarios"][2]["machine_hours_per_month"] > a["scenarios"][0]["machine_hours_per_month"]
    assert all(f["rule_id"] for f in a["findings"])


def test_suggested_process_for_assembly_bodies(rs):
    from dronecad.cnc.suggest import suggest_process
    plate = {"kind": "solid", "role": {"role": "rib_plate", "features": {}}, "box_dims_mm": [180, 22, 3], "surface_area_pct": {"Plane": 80, "BSpline": 20}}
    pin = {"kind": "solid", "role": {"role": "hardware", "features": {}}, "box_dims_mm": [30, 8, 8], "surface_area_pct": {"Plane": 20, "Cylinder": 80}}
    blk = {"kind": "solid", "role": {"role": "block", "features": {"fill_ratio": 0.7}}, "box_dims_mm": [70, 40, 30], "surface_area_pct": {"Plane": 85, "Cylinder": 15}}
    foam = {"kind": "solid", "role": {"role": "core", "features": {}}, "box_dims_mm": [600, 200, 30], "surface_area_pct": {"BSpline": 90, "Plane": 10}}
    assert suggest_process(plate, rs)["process_family"] == "cnc_routed_plate"
    assert suggest_process(pin, rs)["process_family"] == "cnc_turned_hardware"
    assert suggest_process(blk, rs)["process_family"] == "cnc_milled_metal_fitting" and suggest_process(blk, rs)["rule_id"] == "CNC-CLS-001"
    assert suggest_process(foam, rs) is None


def test_variants_keep_machined_parts(rs):
    from dronecad.variants.assembly_map import map_parts
    vdef = rs.variants.variants[0]
    parts = [{"part_no": "A-B001", "name": "joiner", "role": "block", "material_id": "al_6061_t6", "process_family": "cnc_milled_metal_fitting",
              "volume_cm3": 10.0, "centroid_mm": [0, 0, 0], "bbox_mm": None},
             {"part_no": "A-B002", "name": "core", "role": "block", "material_id": "epp_30", "process_family": None, "volume_cm3": 10.0,
              "centroid_mm": [0, 0, 0], "bbox_mm": None}]
    rows = map_parts(parts, {}, vdef, {m.id: (m.density_kg_m3, m.mass_allowance_pct, m.rule_id) for m in rs.materials.materials})
    assert rows[0]["process_family"] == "cnc_milled_metal_fitting" and rows[0]["material_id"] == "al_6061_t6" and rows[0]["kept_machined"]
    remap = vdef.model_copy(update={"machined_parts": "remap"})
    rows2 = map_parts(parts, {}, remap, {m.id: (m.density_kg_m3, m.mass_allowance_pct, m.rule_id) for m in rs.materials.materials})
    assert not rows2[0]["kept_machined"] and rows2[0]["process_family"] == (vdef.role("block").process_family if vdef.role("block") else None)


# ---------------------------------------------------------------- API round trip
def _app(tmp_path):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    return create_app(st), st


NAMES = {"ASM-001-B001": "Wing joiner / spar socket block", "ASM-001-B002": "Root rib", "ASM-001-B003": "Mid rib", "ASM-001-B004": "Tip rib",
         "ASM-001-B005": "EPP wing core", "ASM-001-B006": "Hinge bushing"}


def sample_upload(app, st, tmp_path):
    from dronecad.app.db import Part, Project, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    jb = mesh(joiner_block())
    jb.apply_translation([0, 0, 15])
    ribs = [mesh(r) for r in rib_set()]
    foam = trimesh.creation.box([200, 260, 25])
    foam.apply_translation([80, 120, 0])
    bush = mesh(cq.Workplane("XY").circle(6).circle(3).extrude(16))
    bush.apply_translation([0, -60, 0])
    meshes = {"ASM-001-B001": jb, "ASM-001-B002": ribs[0], "ASM-001-B003": ribs[1], "ASM-001-B004": ribs[2], "ASM-001-B005": foam,
              "ASM-001-B006": bush}
    tags = {"ASM-001-B001": ("cnc_milled_metal_fitting", "al_6061_t6", "block"), "ASM-001-B002": ("plate_cut", "birch_ply", "rib_plate"),
            "ASM-001-B003": ("plate_cut", "birch_ply", "rib_plate"), "ASM-001-B004": ("plate_cut", "birch_ply", "rib_plate"),
            "ASM-001-B005": ("foam_moulded", "epp_30", "core"), "ASM-001-B006": ("machined", "stainless_a2", "hardware")}
    with app.state.sm() as s:
        pr = Project(name="CNC sample")
        s.add(pr)
        s.flush()
        up = Upload(project_id=pr.id, filename="joiner_and_ribs.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "unknown"})
        s.add(up)
        s.flush()
        for no, (fam, mat, role) in tags.items():
            m = meshes[no]
            s.add(Part(upload_id=up.id, part_no=no, name=NAMES[no], part_class=role, material_id=mat, process_family=fam, volume_m3=abs(m.volume) * 1e-9,
                       volume_trusted=True, centroid_m=[float(v) / 1000 for v in m.center_mass], bbox_mm=[float(v) for v in m.bounds.flatten()]))
        s.commit()
        uid = up.id
    d = st.state_dir / "uploads" / str(uid)
    d.mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], d / "model.glb")
    return uid


def test_api_round_trip_upload(tmp_path):
    from fastapi.testclient import TestClient
    app, st = _app(tmp_path)
    uid = sample_upload(app, st, tmp_path)
    c = TestClient(app)
    r = c.get(f"/api/uploads/{uid}/cnc")
    assert r.status_code == 200, r.text
    j = r.json()
    assert [p["part_no"] for p in j["parts"]] == ["ASM-001-B001", "ASM-001-B002", "ASM-001-B003", "ASM-001-B004", "ASM-001-B006"]
    assert [p["name"] for p in j["parts"]] == [NAMES[p["part_no"]] for p in j["parts"]]
    assert {p["part_no"]: p["class"] for p in j["parts"]} == {"ASM-001-B001": "prismatic", "ASM-001-B002": "plate", "ASM-001-B003": "plate",
                                                             "ASM-001-B004": "plate", "ASM-001-B006": "turned"}
    assert j["not_machined"][0]["part_no"] == "ASM-001-B005" and "foam" in j["not_machined"][0]["reason"]
    assert j["placeholder_rules"] and "not a cam program" in j["disclaimer"].lower() and "No G-code" in j["disclaimer"]
    assert [s["aircraft_per_month"] for s in j["scenarios"]] == [1000, 3000, 5000] and j["machine_hours"]
    assert j["nesting"] and j["nesting"][0]["parts_per_aircraft"] == 3 and all(f["rule_id"] for p in j["parts"] for f in p["findings"])
    # brief / md / csv
    brief = c.get(f"/api/uploads/{uid}/cnc", params={"part": "ASM-001-B001", "format": "md"}).text
    assert brief.startswith("# Machining brief - ASM-001-B001") and "OP10" in brief and "No G-code" in brief and "Datums" in brief
    from dronecad.cnc.report import CSV_HEADER
    csv_t = c.get(f"/api/uploads/{uid}/cnc", params={"format": "csv"}).text
    assert csv_t.splitlines()[0] == ",".join(CSV_HEADER) and len(csv_t.splitlines()) == 6
    assert c.get(f"/api/uploads/{uid}/cnc", params={"part": "NOPE"}).status_code == 404
    assert c.get(f"/api/uploads/{uid}/cnc", params={"volume_per_month": 0}).status_code == 422
    assert c.get(f"/api/uploads/{uid}/cnc", params={"part": "ASM-001-B001", "machine": "lathe"}).status_code == 422
    # nesting + DXF
    n = c.get(f"/api/uploads/{uid}/cnc/nesting").json()
    sh = n["groups"][0]["production_layout"]["sheets"][0]
    assert sh["svg"].startswith("<svg") and sh["utilisation_pct"] > 0
    dx = c.get(sh["dxf_url"])
    assert dx.status_code == 200 and b"ENGRAVE" in dx.content and dx.content == c.get(sh["dxf_url"]).content
    assert c.get(f"/api/uploads/{uid}/cnc/nesting/NOPE/1.dxf").status_code == 404
    # choices: who / when, applied
    s1 = c.post(f"/api/uploads/{uid}/cnc/choices", json={"part_no": "ASM-001-B001", "stock": "al_7075_t6", "finishes": ["anodise_hard"], "accepted_by": "dana"})
    assert s1.status_code == 201 and s1.json()["current"]["by"] == "dana" and s1.json()["current"]["at"]
    assert c.post(f"/api/uploads/{uid}/cnc/choices", json={"part_no": "ASM-001-B001", "stock": "nope", "accepted_by": "d"}).status_code == 422
    assert c.post(f"/api/uploads/{uid}/cnc/choices", json={"part_no": "X", "accepted_by": "d"}).status_code == 404
    c.post(f"/api/uploads/{uid}/cnc/choices", json={"part_no": "ASM-001-B005", "process": "none", "accepted_by": "dana"})
    j2 = c.get(f"/api/uploads/{uid}/cnc").json()
    b1 = next(p for p in j2["parts"] if p["part_no"] == "ASM-001-B001")
    assert b1["stock"]["stock_id"] == "al_7075_t6" and "anodise_hard" in b1["finishes"] and j2["choices"]["ASM-001-B001"]["by"] == "dana"
    # export zip with manifest hashes and derived blanks
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/uploads/{uid}/cnc/export").content))
    names = set(z.namelist())
    assert {"cnc/ASM-001-B001/machining_brief.md", "cnc/ASM-001-B001/stock_blank.step", "cnc/cnc_plan.csv", "cnc/cnc_manifest.json"} <= names
    assert any(x.startswith("cnc/nesting/") and x.endswith(".dxf") for x in names) and "cnc/ASM-001-B006/stock_blank.step" in names
    man = json.loads(z.read("cnc/cnc_manifest.json"))
    for k, h in man["files"].items():
        assert hashlib.sha256(z.read(f"cnc/{k}")).hexdigest() == h
    # production plan: machined parts compete with the CNC estimate
    pp = c.get(f"/api/uploads/{uid}/production").json()
    row = next(p for p in pp["parts"] if p["part_no"] == "ASM-001-B001")
    mill = next(o for o in row["options"] if o["process"] == "cnc_milling_3axis")
    assert mill["cost"]["estimate_source"] == "cnc" and row["make_buy"] == "make"
    bush = next(p for p in pp["parts"] if p["part_no"] == "ASM-001-B006")
    assert bush["category"] != "purchased_hardware" and any(o["process"] == "cnc_turning" and o["status"] != "infeasible" for o in bush["options"])
    assert any("CNC module" in n_ for n_ in pp.get("notes", []))
    assert any("machine_hours_per_month" in b for b in pp["totals"]["by_process"])
    # quality plan: machined characteristics with CNC tolerances and gauges
    q = c.get(f"/api/uploads/{uid}/quality").json()
    mk = [x for x in q["characteristics"] if x["kind"].startswith("machined_") or x["kind"] == "turned_diameter"]
    assert mk and any(x["kind"] == "machined_thread" and "thread plug gauge" in x["thread_gauge"] for x in mk)
    assert any(x["kind"] == "machined_bore_diameter" and x["classification"] == "critical" for x in mk)
    # work instructions: machined-part preparation and the metal joint rules
    w = c.get(f"/api/uploads/{uid}/work-instructions").json()
    kit = next(s for s in w["stations"] if s["id"] == "kitting")
    assert any(st_["title"].startswith("Prepare") and "CNC-WI-001" in st_["rule_ids"] for st_ in kit["steps"])
    assert any(r_.startswith("CNC-JNT-") for j_ in w["joints"] for r_ in j_["rule_ids"])


def test_api_design_package_has_cnc_folder(tmp_path):
    from fastapi.testclient import TestClient
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.geometry.gltf import PartGeo, export_glb
    app, st = _app(tmp_path)
    ribs = [mesh(r) for r in rib_set()]
    meshes = {"WNG-001-RIB01": ribs[0], "WNG-001-RIB02": ribs[1], "WNG-001-RIB03": ribs[2], "WNG-001-JNR": mesh(joiner_block())}
    with app.state.sm() as s:
        pr = Project(name="D")
        s.add(pr)
        s.flush()
        up = Upload(project_id=pr.id, filename="w.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": "wing"})
        s.add(up)
        s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="foam_plastic", status="READY", ruleset_id=app.state.rules.active.ruleset_id,
                   options={}, summary={"mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d)
        s.flush()
        for no, m in meshes.items():
            rib = "RIB" in no
            s.add(DesignPart(design_id=d.id, part_no=no, name="Rib" if rib else "Joiner", kind="rib" if rib else "fitting",
                             material_id="birch_ply" if rib else "al_6061_t6", process="laser" if rib else "metal", standard=False, qty=1,
                             volume_m3=abs(m.volume) * 1e-9, bbox_mm=[float(v) for v in m.bounds.flatten()]))
        s.commit()
        did = d.id
    out = st.state_dir / "designs" / str(did)
    (out / "package").mkdir(parents=True)
    export_glb([PartGeo(no, m) for no, m in meshes.items()], out / "model.glb")
    (out / "package" / "manifest.json").write_text(json.dumps({"design": {}, "files": {}}))
    c = TestClient(app)
    j = c.get(f"/api/designs/{did}/cnc").json()
    assert {p["part_no"]: p["class"] for p in j["parts"]} == {"WNG-001-JNR": "prismatic", "WNG-001-RIB01": "plate", "WNG-001-RIB02": "plate", "WNG-001-RIB03": "plate"}
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    names = set(z.namelist())
    assert any(n.endswith("cnc/cnc_plan.csv") for n in names) and any(n.endswith("cnc/WNG-001-JNR/stock_blank.step") for n in names)
    man = json.loads((out / "package" / "manifest.json").read_text())
    assert man["files"]["cnc/cnc_plan.csv"] == hashlib.sha256((out / "package" / "cnc" / "cnc_plan.csv").read_bytes()).hexdigest()
    assert any(k.startswith("cnc/nesting/") and k.endswith(".dxf") for k in man["files"])


def test_stored_unsuitable_machine_choice_does_not_break_the_report(tmp_path):
    """Real customer file: one stored 'router' choice on a part that turned out prismatic made GET /cnc, /cnc/nesting and
    /cnc/export all answer 422 for the whole 92-body upload. The part now falls back to the automatic machine and says so."""
    from fastapi.testclient import TestClient
    app, st = _app(tmp_path)
    uid = sample_upload(app, st, tmp_path)
    c = TestClient(app)
    assert c.post(f"/api/uploads/{uid}/cnc/choices", json={"part_no": "ASM-001-B001", "process": "machined", "machine": "router_2_5d",
                                                         "accepted_by": "robustness-run"}).status_code == 201
    r = c.get(f"/api/uploads/{uid}/cnc")
    assert r.status_code == 200, r.text
    b1 = next(p for p in r.json()["parts"] if p["part_no"] == "ASM-001-B001")
    assert b1["class"] == "prismatic" and any("router_2_5d" in n and "NOT applied" in n for n in b1["notes"])
    assert c.get(f"/api/uploads/{uid}/cnc/nesting").status_code == 200
    assert c.get(f"/api/uploads/{uid}/cnc/export").status_code == 200
    # asked for explicitly in the request: still refused with the reason
    assert c.get(f"/api/uploads/{uid}/cnc", params={"part": "ASM-001-B001", "machine": "router_2_5d"}).status_code == 422
