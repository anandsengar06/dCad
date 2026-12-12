"""Assembly Make: a control surface modelled as its own body is made WITH its wing in the first Make (ING-CLS-CSB), so it gets its hinge,
pins and horn from the joint rules without a second pass, and it keeps its own line in the parts status and the BOM."""
from types import SimpleNamespace

import cadquery as cq
import pytest

from dronecad.app.assembly_make import pair_control_surfaces
from dronecad.geometry.ingest import load_cad

from conftest import ROOT
from test_assembly_make import by_label, make, pack, plan, rows_csv
from test_materials_library import mk, upload_confirm

RULE = SimpleNamespace(rule_id="ING-CLS-CSB", version=1, contact_tolerance_mm=0.5, max_span_ratio=0.9, max_chord_ratio=0.6)


def _b(i, bbox):
    return {"index": i, "bbox_mm": bbox, "extents_mm": [bbox[3] - bbox[0], bbox[4] - bbox[1], bbox[5] - bbox[2]]}


def _r(i, cls="wing", choice="3d_printed", build="generate"):
    return {"index": i, "shape_class": cls, "choice": choice, "build": build}


def test_pairing_by_rule_is_deterministic_and_needs_the_same_technique():
    bodies = [_b(0, [0, 0, 0, 220, 600, 40]), _b(1, [150, 380, 0, 224, 540, 25]), _b(2, [400, 0, 0, 500, 300, 20]), _b(3, [150, 100, 0, 224, 200, 25])]
    rows = [_r(0), _r(1, "horizontal_tail"), _r(2, "horizontal_tail"), _r(3, "horizontal_tail", choice="epp_moulded")]
    assert pair_control_surfaces(rows, bodies, RULE) == {1: 0}                  # 2 does not touch the wing; 3 is made with another technique
    assert pair_control_surfaces(list(reversed(rows)), bodies, RULE) == {1: 0}
    assert pair_control_surfaces(rows, bodies, None) == {}                        # no rule: every body on its own
    rows[1]["build"] = "as_drawn"
    assert pair_control_surfaces(rows, bodies, RULE) == {}                        # only bodies built by a generator are paired


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("asm_cs")
    w = load_cad(ROOT / "samples" / "cad" / "wing_rough.step").solids[0]
    box = cq.Solid.makeBox(200, 160, 120, cq.Vector(150, 380, -60))           # aileron: 380..540 mm span, aft of x = 150 mm (touches the wing)
    a = cq.Assembly(name="wing_with_aileron")
    a.add(w.cut(box), name="Wing")
    a.add(w.intersect(box), name="Aileron")
    step = tmp / "wing_aileron.step"
    a.save(str(step), exportType="STEP")
    c = mk(tmp)
    uid, _ = upload_confirm(c, step)
    p0 = plan(c, uid)
    rows = by_label(p0["parts"])
    assert len(rows) == 2, rows
    wing, ail = sorted(rows.values(), key=lambda r: -r["extents_mm"][0])
    assert ail["shape_class"] in ("horizontal_tail", "wing") and wing["shape_class"] == "wing", (ail, wing)
    p, d = make(c, uid, [{"part_no": r["part_no"], "choice": "3d_printed", "build": "generate"} for r in (wing, ail)])
    return c, wing, ail, d, pack(c, d["id"])


def test_control_surface_body_is_made_with_its_wing_in_one_make(made):
    c, wing, ail, d, z = made
    st = {r["part_no"]: r for r in d["summary"]["assembly_make"]["parts"]}
    sw, sa = st[wing["part_no"]], st[ail["part_no"]]
    assert sw["error"] is None and sa["error"] is None, (sw, sa)
    assert sa["made_with"] == {"label": wing["label"], "part_no": wing["part_no"], "rule_id": "ING-CLS-CSB"}
    cs = f"{wing['part_no']}-CS01"
    assert cs in sa["parts"] and f"{cs}-HRN" in sa["parts"] and not any(x.startswith(cs) for x in sw["parts"])   # listed once, on its own body
    f = next(f for f in d["findings"] if f["check"] == "asm.control_surface")
    assert f["status"] == "PASS" and f["rule_id"] == "ING-CLS-CSB" and wing["label"] in f["message"]
    bom = {r["part_no"] for r in rows_csv(z, "bom.csv")}
    assert cs in bom and f"{cs}-HRN" in bom and not any(n.startswith(ail["part_no"] + "-S") for n in bom)   # no separate wing made of the aileron
    ps = {r["part_no"]: r for r in rows_csv(z, "parts_status.csv")}
    assert cs in ps[ail["part_no"]]["parts"].split()
    assert any(x["check"] == "control_surface.hinge" for x in d["findings"])
