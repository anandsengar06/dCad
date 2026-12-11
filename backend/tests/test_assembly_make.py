"""One Make for a whole airframe (docs/ASSEMBLY_MAKE.md) on the demo mini UAV assembly with the EXAMPLE materials library:
the proposal per body, one confirmation, one production pack with every made part, BOM rows for all, work instructions, a body that
fails without stopping the others, deterministic part numbers and file lists, and the single-design endpoints unchanged."""
import csv
import io
import zipfile
from pathlib import Path

import pytest

from conftest import CONFIG  # noqa: F401  (same rule files as every other test)
from test_materials_library import imp, mk, upload_confirm

ROOT = Path(__file__).resolve().parents[2]
STEP = ROOT / "samples" / "demo" / "mini_uav_assembly.step"
MATS = ROOT / "samples" / "demo" / "EXAMPLE_materials.csv"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    c = mk(tmp_path_factory.mktemp("asm_make"))
    uid, _ = upload_confirm(c, STEP, confirm=False)
    assert c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice"}).status_code == 200
    assert imp(c, MATS.read_bytes(), name="EXAMPLE_materials.csv").status_code == 201
    for m in ("epp_x1", "abs_x1", "cf_x1", "ply_x1", "al_x1"):
        r = c.post(f"/api/materials/{m}/release", json={"released_by": "eng", "note": "checked against datasheet EXAMPLE-1"})
        assert r.status_code == 200, r.text
    p = c.post(f"/api/uploads/{uid}/materials/auto-preview", json={"scope": "unassigned", "replace_manual": False}).json()
    r = c.post(f"/api/uploads/{uid}/materials/auto-apply", json={"scope": "unassigned", "replace_manual": False, "preview_hash": p["preview_hash"],
                                                                "confirm": True, "assigned_by": "eve"})
    assert r.status_code == 200, r.text
    return c, uid


def plan(c, uid):
    r = c.get(f"/api/uploads/{uid}/make-plan")
    assert r.status_code == 200, r.text
    return r.json()


def by_label(rows):
    return {r["label"]: r for r in rows}


def make(c, uid, parts=(), **kw):
    p = plan(c, uid)
    r = c.post(f"/api/uploads/{uid}/make", json={"confirmed_by": "alice", "plan_hash": p["plan_hash"], "parts": list(parts), **kw})
    assert r.status_code == 201, r.text
    d = c.get(f"/api/designs/{r.json()['id']}").json()
    assert d["status"] == "READY" and d["method"] == "assembly", d.get("error")
    return p, d


def pack(c, did) -> zipfile.ZipFile:
    r = c.get(f"/api/designs/{did}/export")
    assert r.status_code == 200, r.text
    return zipfile.ZipFile(io.BytesIO(r.content))


def rows_csv(z, name):
    return list(csv.DictReader(io.StringIO(z.read(name).decode())))


# ---------------------------------------------------------------- proposal
def test_plan_proposes_a_process_for_every_body(env):
    c, uid = env
    p = plan(c, uid)
    rows = by_label(p["parts"])
    assert p["counts"]["parts"] == 24 and len(rows) == 24 and p["counts"]["skipped"] == 0
    assert [r["index"] for r in p["parts"]] == sorted(r["index"] for r in p["parts"])           # stable order: file order
    # the airframe sections go through their generator with the moulded-foam technique (EPP material from the library)
    for lab in ("B001", "B002"):
        assert rows[lab]["choice"] == "epp_moulded" and rows[lab]["build"] == "generate" and rows[lab]["rule_id"].startswith("TEC-"), rows[lab]
    assert rows["B002"]["part_class"] == "wing" and rows["B001"]["part_class"] == "fuselage"
    # ribs and plates are made in-house (owner decision): small flat bodies are rib / plate (ING-CLS-SPLATE), not hardware; ribs get a
    # plate technique from the catalogue, plates smaller than the hardware size rule are kept in-house by TEC-MAKE-001
    plate_techs = {"plate_cut_ribs", "cnc_routed_plate"}
    for i in range(7, 15):
        r = rows[f"B{i:03d}"]
        assert r["role"] == "rib_plate" and r["part_class"] == "rib_plate", r
        assert r["choice"] in plate_techs and r["build"] == "as_drawn" and r["rule_id"] in ("TEC-PLT-001", "TEC-CNC-PLATE"), r
        assert r["rule_id"] in r["reason"] or "Plate" in r["reason"], r
    for i in range(22, 25):
        r = rows[f"B{i:03d}"]
        assert r["role"] == "rib_plate" and r["choice"] in plate_techs and r["build"] == "as_drawn" and r["rule_id"] == "TEC-MAKE-001", r
        assert "TEC-MAKE-001" in r["reason"] and "DFM-ASM-001" in r["reason"], r
    # pins and tubes stay bought, with the DFM hardware rule as the reason
    for i in range(15, 22):
        r = rows[f"B{i:03d}"]
        assert r["role"] == "hardware" and r["choice"] == "bought" and r["build"] is None and r["rule_id"] == "DFM-ASM-001", r
    assert p["counts"]["bought"] == 7 and p["counts"]["as_drawn"] == 3 + 11
    # every made body says why and offers only techniques that make its part class
    for r in p["parts"]:
        assert r["reason"] and (r["choice"] == "bought" or r["choice"] in r["options"])
    assert "not a structural analysis" in p["disclaimer"]
    assert plan(c, uid)["plan_hash"] == p["plan_hash"]                                           # same inputs, same plan


def test_make_refuses_bad_input_with_a_code(env):
    c, uid = env
    p = plan(c, uid)
    post = lambda parts, h=p["plan_hash"]: c.post(f"/api/uploads/{uid}/make", json={"confirmed_by": "alice", "plan_hash": h, "parts": parts})
    r = post([], "0" * 16)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "MAKE_PLAN_STALE" and r.json()["detail"]["hint"]
    r = post([{"part_no": "ASM-001-B999", "choice": "bought"}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "PART_NOT_FOUND"
    b2 = by_label(p["parts"])["B002"]
    r = post([{"part_no": b2["part_no"], "choice": "no_such_technique"}])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "UNKNOWN_CHOICE"
    b7 = by_label(p["parts"])["B007"]
    r = post([{"part_no": b7["part_no"], "choice": "3d_printed", "build": "generate"}])
    assert r.status_code == 422 and r.json()["detail"]["code"] in ("MAKE_CANNOT_GENERATE", "UNKNOWN_CHOICE")
    # no design was created by any refused request
    assert c.get("/api/designs/1").status_code == 404


def test_single_design_endpoints_unchanged(env):
    c, uid = env
    d = c.post(f"/api/uploads/{uid}/designs", json={"method": "print", "created_by": "alice"})
    assert d.status_code == 422 and "ASSEMBLY_NOT_SUPPORTED" in d.json()["detail"] and "/make" in d.json()["detail"]


# ---------------------------------------------------------------- one Make, one pack
@pytest.fixture(scope="module")
def made(env):
    """The proposal as confirmed, except the H tail forced through the EPP generator, which cannot fit its spar (a real per-part failure)."""
    c, uid = env
    p0 = plan(c, uid)
    b3 = by_label(p0["parts"])["B003"]
    assert "epp_moulded" in b3["generator_options"], b3
    p, d = make(c, uid, [{"part_no": b3["part_no"], "choice": "epp_moulded", "build": "generate"}])
    return c, uid, p, d, pack(c, d["id"])


def test_one_failing_part_does_not_stop_the_others(made):
    c, uid, p, d, z = made
    st = by_label(d["summary"]["assembly_make"]["parts"])
    assert st["B003"]["status"] == "failed" and st["B003"]["error"]["code"] == "SPAR_DOES_NOT_FIT" and st["B003"]["error"]["hint"]
    assert all(r["status"] != "failed" for k, r in st.items() if k != "B003"), {k: r["error"] for k, r in st.items() if r["error"]}
    assert st["B001"]["build"] == "generate" and st["B002"]["build"] == "generate" and len(st["B002"]["parts"]) >= 2
    fails = [f for f in d["findings"] if f["check"] == "assembly.make_failed"]
    assert len(fails) == 1 and fails[0]["status"] == "FAIL" and fails[0]["rule_id"] and "SPAR_DOES_NOT_FIT" in fails[0]["message"]
    readme = z.read("README.md").decode()
    assert "FAILED" in readme and "B003" in readme and "SPAR_DOES_NOT_FIT" in readme and "not a structural analysis" in readme
    counts = d["summary"]["assembly_make"]["counts"]
    assert counts["failed"] == 1 and counts["bought"] == 7 and counts["ready"] + counts["needs_attention"] == 16


def test_pack_has_every_part_bom_rows_and_work_instructions(made):
    c, uid, p, d, z = made
    names = set(z.namelist())
    st = d["summary"]["assembly_make"]["parts"]
    made_rows = [r for r in st if r["build"] in ("generate", "as_drawn") and r["status"] != "failed"]
    for r in made_rows:                                     # every non-bought, non-skipped part that could be made has its CAD in the pack
        if r["build"] == "as_drawn":
            assert {f"parts/{r['part_no']}.step", f"parts/{r['part_no']}.stl"} <= names, r
        else:
            assert any(n.startswith(f"parts/{r['part_no']}/") and n.endswith(".step") for n in names), r
    bought = [r for r in st if r["build"] == "bought"]
    assert not any(n.startswith(f"parts/{r['part_no']}.") for r in bought for n in names)          # bought: BOM only
    bom = rows_csv(z, "bom.csv")
    bom_nos = {r["part_no"] for r in bom}
    for r in st:                                            # a BOM row for every body (generated sections: every generated part)
        assert set(r["parts"] or [r["part_no"]]) <= bom_nos, r
    assert next(r for r in bom if r["part_no"] == by_label(st)["B003"]["part_no"])["status"] == "FAILED"
    assert all(r["status"] == "Bought" for r in bom if r["part_no"] in {b["part_no"] for b in bought})
    assert {"bom.xlsx", "parts_status.csv", "assembly_make.json", "findings.csv", "assembly.step", "manifest.json", "design_document.md",
            "nomenclature.csv", "assembly_instructions.md"} <= names
    assert any(n.startswith("assembly/") for n in names), sorted(names)[:50]                        # work instructions
    assert any(n.startswith("production_plan") for n in names)
    ps = rows_csv(z, "parts_status.csv")
    assert [r["body"] for r in ps] == [r["label"] for r in st]
    # findings keep their rule ids; counts include the balance the same way the design page does
    f = rows_csv(z, "findings.csv")
    assert any(x["check"] == "mass.total_budget" and x["rule_id"] == "MSB-TOT-001" for x in f)
    assert all(x["rule_id"] for x in f if x["check"].startswith("dfm.") or x["check"] == "assembly.make_failed")
    assert d["balance_check"] is not None and "counts" in d["balance_check"]


def test_release_gate_blocks_the_failed_pack(made):
    c, uid, p, d, z = made
    rel = c.get(f"/api/designs/{d['id']}/release").json()
    kinds = {b["kind"] for b in rel["blockers"]}
    assert "fail_findings" in kinds


# ---------------------------------------------------------------- determinism and skipped bodies
def test_two_runs_give_the_same_pack(env):
    c, uid = env
    r = c.post(f"/api/uploads/{uid}/bodies/skip", json={"ids": [5], "skip": True, "by": "alice", "confirm_dependents": True})
    assert r.status_code == 200, r.text
    p = plan(c, uid)
    assert [s["label"] for s in p["skipped"]] == ["B006"] and "B006" not in by_label(p["parts"])
    fast = [{"part_no": r["part_no"], "choice": r["choice"], "build": "as_drawn"} for r in p["parts"] if r["build"] == "generate"]
    out = []
    for _ in range(2):
        _, d = make(c, uid, fast)
        z = pack(c, d["id"])
        st = d["summary"]["assembly_make"]
        assert st["counts"]["skipped"] == 1 and "B006" not in {r["label"] for r in st["parts"]}
        assert "Skipped" in z.read("parts_status.csv").decode() and "B006" in z.read("README.md").decode()
        out.append((sorted(n for n in z.namelist()), sorted(x["part_no"] for x in d["parts"]), z.read("bom.csv"), z.read("parts_status.csv"),
                    [(r["label"], r["status"], r["parts"]) for r in st["parts"]]))
    assert out[0] == out[1]


# ---------------------------------------------------------------- ribs and plates are made in-house (owner decision)
def _small(dims, cyl=0.0):
    from types import SimpleNamespace
    d1, d2, d3 = dims
    return SimpleNamespace(kind="solid", box_dims_mm=list(dims), n_faces=6, surface_area_pct={"Cylinder": cyl}, volume_mm3=d1 * d2 * d3,
                           area_mm2=2 * (d1 * d2 + d1 * d3 + d2 * d3), mesh=None, inertia=None)


def test_small_flat_bodies_are_ribs_and_plates_not_hardware():
    """ING-CLS-SPLATE: small flat bodies with little round surface are rib / plate; pins, tubes, nuts and washers stay hardware.
    Without the rule (older rule sets) every small body is hardware as before."""
    from dronecad.geometry.assembly import _defaults, classify
    T = _defaults()
    role = lambda dims, cyl=0.0, t=T: classify(_small(dims, cyl), t)          # noqa: E731
    for dims in ([36.67, 8, 3], [56.67, 8, 3], [10, 10, 2], [10, 10, 4]):
        r = role(dims)
        assert r["role"] == "rib_plate" and r["rule_id"] == "ING-CLS-SPLATE" and "ING-CLS-SPLATE" in r["reason"], (dims, r)
    assert role([12, 5, 5], 82.8)["role"] == "hardware"           # pin
    assert role([25, 8, 8], 86.2)["role"] == "hardware"           # tube stub
    assert role([10, 10, 1.5], 37)["role"] == "hardware"          # washer: round surface above the limit
    assert role([6.4, 5.5, 2.4], 21)["role"] == "hardware"        # small nut: shorter than min_length_mm
    old = _defaults()
    del old.small_plate
    assert role([10, 10, 2], t=old)["role"] == "hardware" and role([36.67, 8, 3], t=old)["rule_id"] == "ING-CLS-HW"


def test_a_purchased_tag_still_wins_over_in_house(env):
    """A person's purchased tag beats the in-house default; the other plates stay made (TEC-MAKE-001)."""
    c, uid = env
    r = c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "confirm_dependents": True,
                                                       "bodies": [{"index": 21, "process_family": "purchased"}]})
    assert r.status_code == 200, r.text
    rows = by_label(plan(c, uid)["parts"])
    assert rows["B022"]["choice"] == "bought" and rows["B022"]["reason"] == "Tagged as purchased by a person.", rows["B022"]
    assert rows["B023"]["choice"] != "bought" and rows["B023"]["rule_id"] == "TEC-MAKE-001", rows["B023"]
    assert rows["B015"]["choice"] == "bought" and rows["B015"]["rule_id"] == "DFM-ASM-001"
