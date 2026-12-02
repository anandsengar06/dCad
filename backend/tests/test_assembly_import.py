"""Multi-body (assembly) import: shells/surfaces per body, orientation repair logged, open surfaces diagnosed, roles proposed
(never applied before confirmation), mirror pairs / duplicates, API flow upload -> bodies -> confirm -> mass -> GLB.

The synthetic STEP is built here from cadquery solids written as SHELLS (like SolidWorks surface exports): two mirrored ribs,
an inverted tube, a thin rectangular skin, a hardware pin and its near-duplicate, an open box (top face missing) and a lone face.
The optional slow test runs the real customer file when it exists at /tmp/is_in/Internal structure.STEP.
"""
import copy
import hashlib
import os
import time
from pathlib import Path

import pygltflib
import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.geometry.assembly import fingerprint, load_assembly
from dronecad.geometry.errors import IngestError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

REAL = Path("/tmp/is_in/Internal structure.STEP")


def make_step(path: Path) -> Path:
    import cadquery as cq
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TopoDS import TopoDS, TopoDS_Compound

    def shell(s):
        return s.Shells()[0].wrapped

    items = [
        shell(cq.Solid.makeBox(200, 60, 3, cq.Vector(0, 0, 197))),                                  # B001 rib, +Z
        shell(cq.Solid.makeBox(200, 60, 3, cq.Vector(0, 0, -200))),                                 # B002 rib, mirrored about Z=0
        TopoDS.Shell_s(shell(cq.Solid.makeCylinder(9, 500, cq.Vector(50, 30, -250), cq.Vector(0, 0, 1))).Reversed()),  # B003 tube, INVERTED
        shell(cq.Workplane("XY").rect(80, 60).extrude(300).faces(">Z or <Z").shell(-1).val()),     # B004 thin skin (1 mm wall)
        shell(cq.Solid.makeBox(6, 6, 40, cq.Vector(400, 0, 0))),                                    # B005 hardware pin
        shell(cq.Solid.makeBox(6, 6, 40, cq.Vector(400.1, 0, 0))),                                  # B006 near-duplicate of B005
    ]
    box = cq.Solid.makeBox(100, 100, 100, cq.Vector(600, 0, 0))
    sew = BRepBuilderAPI_Sewing(1e-6)
    for f in box.Faces():
        if f.Center().z < 99:                                                                       # top face missing
            sew.Add(f.wrapped)
    sew.Perform()
    items.append(TopoDS.Shell_s(cq.Shape.cast(sew.SewedShape()).Shells()[0].wrapped))              # B007 open shell
    items.append(cq.Face.makePlane(150, 80, cq.Vector(900, 0, 0)).wrapped)                         # B008 lone face
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for it in items:
        b.Add(c, it)
    w = STEPControl_Writer()
    w.Transfer(c, STEPControl_AsIs)
    w.Write(str(path))
    return path


@pytest.fixture(scope="module")
def step(tmp_path_factory):
    return make_step(tmp_path_factory.mktemp("asm") / "multi_shell.step")


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def A(step, rs):
    return load_assembly(step, rs)


def strip_timing(d):
    d = copy.deepcopy(d)
    d.pop("timing_s", None)
    return d


# ---------------------------------------------------------------- ingest / repair / diagnosis
def test_every_body_is_kept_in_file_order(A):
    assert [b.label for b in A.bodies] == [f"B{i:03d}" for i in range(1, 9)]
    s = A.summary()
    assert (s["bodies"], s["closed"], s["open_surfaces"]) == (8, 6, 2)
    # names the file provides are kept (here the per-shell product names OCCT's writer gave); never invented
    assert all(b.name_source == "file" and b.name.startswith("Open CASCADE STEP translator") for b in A.bodies)
    assert len({b.name for b in A.bodies}) == 8


def test_inverted_shell_is_flipped_and_logged(A):
    tube = A.bodies[2]
    codes = [c["code"] for c in tube.changes]
    assert codes[0] == "ORIENTATION_FLIPPED" and tube.status == "REPAIRED"
    assert "no shape change" in tube.changes[0]["detail"] and tube.changes[0]["rule_id"] == "ING-ORI-001"
    assert tube.volume_mm3 == pytest.approx(3.14159265 * 81 * 500, rel=2e-3)     # positive after the flip
    assert sum(1 for c in A.changes if c["code"] == "ORIENTATION_FLIPPED") == 1
    assert any(f["check"] == "assembly.orientation" and f["status"] == "PASS" and "flipped" in f["message"] for f in A.findings)


def test_open_surface_diagnosis_counts_and_locates_free_edges(A):
    box, face = A.bodies[6], A.bodies[7]
    for b in (box, face):
        assert (b.kind, b.status, b.volume_mm3, b.volume_trusted) == ("surface", "OPEN_SURFACE", None, False)
    fe = box.free_edges
    assert fe["count"] == 4 and fe["total_length_mm"] == pytest.approx(400, abs=0.1)
    assert fe["bbox_mm"] == pytest.approx([600, 0, 100, 700, 100, 100], abs=0.01)      # exactly the missing top face's rim
    assert all(e["mid_mm"][2] == pytest.approx(100) for e in fe["edges"])
    iss = box.issues[0]
    assert iss["code"] == "OPEN_SURFACE" and iss["rule_id"] == "ING-OPEN-001" and "4 free edge" in iss["message"] and iss["hint"]
    assert face.free_edges["count"] == 4 and face.n_faces == 1
    assert sum(1 for f in A.findings if f["check"] == "assembly.open_surface" and f["status"] == "WARN") == 2


def test_classification_slab_tube_skin_hardware(A):
    roles = [b.role["role"] for b in A.bodies]
    assert roles[:6] == ["rib_plate", "rib_plate", "spar_tube", "skin", "hardware", "hardware"]
    assert roles[6:] == ["skin", "skin"]                                               # open surfaces: skin-like sheets
    for b in A.bodies:
        r = b.role
        assert r["rule_id"].startswith("ING-CLS-") and r["reason"].startswith(r["rule_id"] + ":")
        assert 0 < r["confidence"] <= 1 and r["confidence_label"] in ("high", "medium", "low")
    assert A.bodies[3].role["features"]["cavity"] is True and A.bodies[3].role["features"]["wall_mm"] == pytest.approx(1.0, abs=0.05)


def test_mirror_pair_and_duplicate(A):
    assert [(p["a"], p["b"], p["axis"], p["plane_mm"]) for p in A.mirror_pairs] == [(0, 1, "Z", 0.0)]
    assert A.bodies[0].mirror["partner_label"] == "B002"
    assert A.duplicates == [[4, 5]] and A.bodies[5].duplicate_of == 4
    assert any(i["code"] == "DUPLICATE_BODY" for i in A.bodies[5].issues)
    assert A.axes["span_axis"] == "Z" and A.axes["rule_id"] == "ING-AXES-001"


def test_deterministic_two_runs_identical(step, rs, A):
    B = load_assembly(step, rs)
    assert fingerprint(strip_timing(A.to_dict())) == fingerprint(strip_timing(B.to_dict()))


def test_without_rule_file_defaults_are_used(step):
    A0 = load_assembly(step, None, check_interference=False)
    assert A0.rules_from_file is False and [b.role["role"] for b in A0.bodies][:5] == ["rib_plate", "rib_plate", "spar_tube", "skin", "hardware"]


def test_legacy_single_body_paths_unchanged():
    with pytest.raises(IngestError) as e:                          # a lone open shell is still refused (nothing to import)
        load_cad(ROOT / "samples" / "cad" / "bad_open_shell.step", allow_assembly=True)
    assert e.value.code == "OPEN_SHELL"
    L = load_cad(ROOT / "samples" / "cad" / "wing_rough.step", allow_assembly=True)
    assert L.source_kind == "brep" and len(L.solids) == 1
    with pytest.raises(IngestError) as e:
        load_cad(ROOT / "samples" / "cad" / "bad_garbage.step", allow_assembly=True)
    assert e.value.code == "NOT_STEP"


def test_original_bytes_untouched(step, rs):
    before = hashlib.sha256(step.read_bytes()).hexdigest()
    load_cad(step, rs=rs, allow_assembly=True)
    assert hashlib.sha256(step.read_bytes()).hexdigest() == before


# ---------------------------------------------------------------- API flow
@pytest.fixture()
def client(tmp_path):
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    c.pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    return c


def test_api_upload_bodies_confirm_mass_glb(client, step):
    data = step.read_bytes()
    r = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("Internal structure.STEP", data)})
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["status"] == "AWAITING_CONFIRMATION" and u["ingest"]["source_kind"] == "assembly"
    assert u["ingest"]["n_solids"] == 6 and any(c["kind"] == "orientation_flipped" for c in u["ingest"]["changes"])
    uid = u["id"]
    # the single-body confirm refuses with a pointer to the bodies endpoint; design generation is refused too
    assert client.post(f"/api/uploads/{uid}/confirm", json={"part_class": "wing", "unit_scale": 1, "confirmed_by": "a"}).status_code == 409
    # preview GLB exists before confirmation, one node per body label
    g = client.get(f"/api/uploads/{uid}/glb")
    assert g.status_code == 200 and "B001" in [n.name for n in pygltflib.GLTF2.load_from_bytes(g.content).nodes]
    b = client.get(f"/api/uploads/{uid}/bodies").json()
    assert len(b["bodies"]) == 8 and b["summary"]["mirror_pairs"] == 1 and b["mass"] is None
    row = b["bodies"][2]
    assert row["role"]["role"] == "spar_tube" and row["status"] == "REPAIRED" and row["confirmed"] is None and row["part_no"] is None
    assert b["bodies"][0]["mirror"]["partner"] == 1
    assert any(f["status"] == "WARN" and f["check"] == "assembly.open_surface" and f["rule_id"] == "ING-OPEN-001" for f in b["findings"])
    # bad input is refused with a reason
    assert client.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "a", "bodies": [{"index": 99}]}).status_code == 422
    assert client.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "a", "default_material_id": "unobtainium"}).status_code == 422
    assert client.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "a", "bodies": [{"index": 0, "role": "wing"}]}).status_code == 422
    # confirm: default EPP, ribs plywood (override role of the skin to core), duplicate excluded, process families
    body = {"confirmed_by": "alice", "default_material_id": "epp_30", "bodies": [
        {"index": 0, "material_id": "birch_ply", "process_family": "plate_cut"},
        {"index": 1, "material_id": "birch_ply", "process_family": "plate_cut"},
        {"index": 2, "material_id": "cf_tube_pultruded", "process_family": "purchased"},
        {"index": 3, "role": "core", "process_family": "foam_moulded"},
        {"index": 4, "material_id": "abs", "process_family": "injection_moulded"},
        {"index": 5, "include": False}]}
    r = client.put(f"/api/uploads/{uid}/bodies", json=body)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["status"] == "READY" and v["confirm"]["confirmed_by"] == "alice"
    rows = v["bodies"]
    assert rows[3]["confirmed"]["role"] == "core" and rows[3]["confirmed"]["role_source"] == "override"
    assert rows[0]["confirmed"]["role_source"] == "proposal_confirmed"
    assert rows[0]["part_no"] == "ASM-001-B001" and rows[7]["part_no"] == "ASM-001-B008" and rows[5]["part_no"] is None
    # mass from the confirmed density: rib 200x60x3 mm birch ply (680 kg/m3, +5% allowance)
    assert rows[0]["mass"]["mass_kg"] == pytest.approx(36000e-9 * 680 * 1.05, rel=1e-4) and rows[0]["mass"]["material_rule_id"] == "MAT-PLY"
    assert rows[6]["mass"]["mass_kg"] is None and not rows[6]["mass"]["complete"]          # open surface excluded from mass
    assert v["mass"]["complete"] is False and v["mass"]["mass_kg"] > 0
    assert any(f["check"] == "assembly.mass" and f["status"] == "WARN" and "B007" in f["message"] for f in v["findings"])
    assert any(f["check"] == "assembly.excluded" and "B006" in f["message"] for f in v["findings"])
    parts = client.get(f"/api/uploads/{uid}/parts").json()["parts"]
    assert len(parts) == 7 and {p["process_family"] for p in parts} >= {"plate_cut", "purchased", "foam_moulded", "injection_moulded"}
    assert {p["part_class"] for p in parts} >= {"rib_plate", "spar_tube", "core", "hardware", "skin"}
    # project mass roll-up uses the existing roll-up
    m = client.get(f"/api/projects/{client.pid}/mass").json()["tree"]
    assert m["children"][0]["name"] == "Internal structure.STEP" and len(m["children"][0]["children"]) == 7
    # GLB: one node per part_no
    gl = pygltflib.GLTF2.load_from_bytes(client.get(f"/api/uploads/{uid}/glb").content)
    names = {n.name for n in gl.nodes}
    assert {p["part_no"] for p in parts} <= names
    # design generation refuses the assembly with a clear message (no crash)
    d = client.post(f"/api/uploads/{uid}/designs", json={"method": "print", "created_by": "alice"})
    assert d.status_code == 422 and "ASSEMBLY_NOT_SUPPORTED" in d.json()["detail"]
    # original untouched
    assert hashlib.sha256(client.get(f"/api/uploads/{uid}/original").content).hexdigest() == hashlib.sha256(data).hexdigest() == u["sha256"]
    # re-confirm keeps part numbers stable
    r2 = client.put(f"/api/uploads/{uid}/bodies", json=body).json()
    assert [x["part_no"] for x in r2["bodies"]] == [x["part_no"] for x in rows]


def test_api_ingest_is_deterministic(client, step):
    a = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("a.step", step.read_bytes())}).json()
    b = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("a.step", step.read_bytes())}).json()
    assert fingerprint(a["ingest"]["assembly"]) == fingerprint(b["ingest"]["assembly"])


# ---------------------------------------------------------------- the real customer file (slow, optional)
@pytest.mark.skipif(not REAL.exists() or os.environ.get("DRONECAD_SKIP_REAL") == "1", reason="real customer file not present")
def test_real_internal_structure_file(rs):
    t0 = time.monotonic()
    before = hashlib.sha256(REAL.read_bytes()).hexdigest()
    L = load_cad(REAL, rs=rs, allow_assembly=True)
    dt = time.monotonic() - t0
    A = L.assembly
    assert L.source_kind == "assembly" and len(A.bodies) == 92
    s = A.summary()
    assert s["valid_closed"] >= 88 and s["closed"] == 90 and s["open_surfaces"] == 2
    opens = [b for b in A.bodies if b.kind == "surface"]
    assert all(b.free_edges["count"] > 0 and b.free_edges["bbox_mm"] and b.issues[0]["code"] == "OPEN_SURFACE" for b in opens)
    assert any(b.n_faces == 1 and b.free_edges["count"] >= 4 for b in opens)                   # the one-face wing skin surface
    assert sum(1 for c in A.changes if c["code"] == "ORIENTATION_FLIPPED") >= 5
    assert s["mirror_pairs"] >= 10 and A.axes["span_axis"] == "Z"
    assert all(A.bodies[p["a"]].role["role"] == A.bodies[p["b"]].role["role"] for p in A.mirror_pairs)   # mirror copies: same proposal
    assert dt < 180, f"took {dt:.0f} s"
    assert hashlib.sha256(REAL.read_bytes()).hexdigest() == before


# ---------------------------------------------------------------- interference coverage (real file: only 25 of 516 pairs checked)
def test_mesh_penetration_screen_flags_overlap_not_bonded_contact():
    import trimesh
    from dronecad.geometry.assembly import mesh_penetration
    a = trimesh.creation.box(bounds=[[0, 0, 0], [100, 50, 20]])
    deep = trimesh.creation.box(bounds=[[40, 10, 5], [60, 30, 60]])          # pin pushed 15 mm into the block
    touch = trimesh.creation.box(bounds=[[0, 0, 20], [100, 50, 30]])         # coincident face: a bonded contact
    r = mesh_penetration(a, deep, 0.05)
    assert r["penetrating_points"] > 0 and 5.0 <= r["deepest_mm_approx"] <= 25.0
    assert mesh_penetration(a, touch, 0.05)["penetrating_points"] == 0


def test_interference_screens_every_overlapping_pair_and_checks_penetrating_ones_first(A, rs):
    from types import SimpleNamespace as NS
    from dronecad.geometry import assembly as asm
    st = A.interference_stats
    assert st["screened"] == st["overlapping_pairs"] > 0 and st["not_screened"] == 0
    flagged = {(p["a_label"], p["b_label"]) for p in st["screen_flagged_pairs"]}
    assert ("B001", "B003") in flagged and ("B002", "B003") in flagged          # the tube runs through both ribs
    # with an exact-check budget of one pair, that pair is a penetrating one (not merely the largest box overlap)
    T = asm.thresholds(rs)
    T1 = NS(**{**vars(T), "interference": NS(**{**vars(T.interference), "max_pairs_count": 1})})
    out, st1 = asm.interference(A.bodies, T1, rs)
    assert st1["checked"] == 1
    assert any(f["status"] == "FAIL" and f["check"] == "assembly.interference" for f in out)
    assert st1["flagged_unconfirmed"] == st1["screen_flagged"] - 1
    assert any(f["check"] == "assembly.interference_screen" and f["status"] == "WARN" for f in out) == (st1["flagged_unconfirmed"] > 0)


def test_api_open_surfaces_are_not_costed_moulded_or_picked_by_techniques(client, step):
    """Open surfaces (B007 open shell, B008 lone face) have no volume: the production plan lists them as 'not costed: open
    surface', the moulding report does not mould them, and the techniques picker does not take one as its default part."""
    uid = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("asm.step", step.read_bytes())}).json()["id"]
    r = client.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "robustness-run", "default_material_id": "epo_30"})
    assert r.status_code == 200 and r.json()["status"] == "READY", r.text
    p = client.get(f"/api/uploads/{uid}/production?volume_per_month=1000")
    assert p.status_code == 200, p.text
    plan = p.json()
    rows = {x["part_no"].rsplit("-", 1)[1]: x for x in plan["parts"]}
    for lab in ("B007", "B008"):
        assert rows[lab]["category"] == "not_costed" and "open surface" in rows[lab]["reason"]
        assert rows[lab]["part_no"] in plan["totals"]["not_costed"]
    assert plan["mirror_pairs"] and plan["totals"]["tool_sets"] <= plan["totals"]["tool_sets_if_dedicated"]
    m = client.get(f"/api/uploads/{uid}/moulding?volume_per_month=1000")
    assert m.status_code == 200, m.text
    nm = {x["part_no"].rsplit("-", 1)[1]: x["reason"] for x in m.json()["not_moulded"]}
    assert "open surface" in nm["B007"] and "open surface" in nm["B008"]
    t = client.get(f"/api/techniques?upload_id={uid}&volume_per_month=1000")
    assert t.status_code == 200, t.text
    assert t.json()["part"]["part_no"].rsplit("-", 1)[1] not in ("B007", "B008")
    q = client.get(f"/api/uploads/{uid}/quality?volume_per_month=1000")
    assert q.status_code == 200, q.text
    walls = [c for c in q.json()["characteristics"] if c["name"].startswith("Wall / skin thickness")]
    assert walls and not [c for c in walls if c["part_no"].rsplit("-", 1)[1] in ("B007", "B008")]
