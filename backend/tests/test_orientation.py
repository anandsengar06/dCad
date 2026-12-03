"""Saved model orientation (docs/ORIENTATION.md): exact 90-degree matrices, composition with the ingest proposal, validation with
CODEs, dependents refusal, audit, permissions, determinism, centre of gravity of a known assembly before / after a turn, original bytes
untouched.  Hand-computed values: a 100 x 40 x 10 mm box with a corner at the origin (centroid 50, 20, 5 mm).
Frame: X aft, Y starboard, Z up; right-handed rotations: Rx(90): (x,y,z)->(x,-z,y)  Ry(90): (x,y,z)->(z,y,-x)  Rz(90): (x,y,z)->(-y,x,z)."""
import hashlib
import io
import shutil

import numpy as np
import pytest
from fastapi.testclient import TestClient

from dronecad.app.db import Design
from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.geometry import orientation as ori

from conftest import CONFIG

PW = "correct horse battery"
ROT = {"X+90": lambda p: (p[0], -p[2], p[1]), "Y+90": lambda p: (p[2], p[1], -p[0]), "Z+90": lambda p: (-p[1], p[0], p[2])}


def make_steps(tmp_path):
    import cadquery as cq
    a = cq.Workplane("XY").box(100, 40, 10, centered=False)
    b = cq.Workplane("XY").box(20, 20, 20, centered=False).translate((200, 0, 50))
    cq.exporters.export(a, str(tmp_path / "box.step"))
    cq.exporters.export(cq.Workplane(obj=cq.Compound.makeCompound([a.val(), b.val()])), str(tmp_path / "two.step"))
    return (tmp_path / "box.step").read_bytes(), (tmp_path / "two.step").read_bytes()


@pytest.fixture(scope="module")
def steps(tmp_path_factory):
    return make_steps(tmp_path_factory.mktemp("ori"))


def make(tmp_path, auth="off"):
    cfg = tmp_path / "config"
    if not cfg.exists():
        shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth=auth)
    return TestClient(create_app(st))


@pytest.fixture()
def c(tmp_path):
    cl = make(tmp_path)
    cl.pid = cl.post("/api/projects", json={"name": "UAV"}).json()["id"]
    return cl


def upload(c, name, data, headers=None):
    r = c.post(f"/api/projects/{c.pid}/uploads", files={"file": (name, io.BytesIO(data))}, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()


def confirm_box(c, up, apply_orientation=False, part_class="component"):
    r = c.post(f"/api/uploads/{up['id']}/confirm", json={"part_class": part_class, "unit_scale": 1, "apply_orientation": apply_orientation, "confirmed_by": "alice"})
    assert r.status_code == 200 and r.json()["status"] == "READY", r.text
    return r.json()


def part(c, uid):
    ps = c.get(f"/api/uploads/{uid}/parts").json()["parts"]
    assert len(ps) == 1
    return ps[0]


def stored_part(c, uid):
    from dronecad.app.db import Part
    with c.app.state.sm() as s:
        p = s.query(Part).filter(Part.upload_id == uid).one()
        return {"bbox": list(p.bbox_mm), "centroid_mm": [v * 1000 for v in p.centroid_m], "vol": p.volume_m3}


def rot_bbox(fn, bb):
    pts = [fn((x, y, z)) for x in (bb[0], bb[3]) for y in (bb[1], bb[4]) for z in (bb[2], bb[5])]
    a = np.array(pts)
    return list(a.min(axis=0)) + list(a.max(axis=0))


# ------------------------------------------------------------------ pure math
def test_24_rotations_exact_integer_and_step_roundtrip():
    allr = ori.all_orientations()
    assert len(allr) == 24
    for M in allr:
        assert M.dtype == np.int64 and set(M.flatten()) <= {-1, 0, 1} and round(np.linalg.det(M)) == 1
        assert np.array_equal(ori.parse_steps(ori.to_steps(M)), M)
    assert len({tuple(M.flatten()) for M in allr}) == 24


def test_hand_computed_axis_matrices_and_labels():
    assert ori.parse_steps(["X+90"]).tolist() == [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    assert ori.parse_steps(["Y+90"]).tolist() == [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]
    assert ori.parse_steps(["Z+90"]).tolist() == [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
    assert np.array_equal(ori.parse_steps(["X+90"] * 4), np.eye(3, dtype=int))
    assert np.array_equal(ori.parse_steps(["Z+90", "Z+90"]), ori.parse_steps(["Z+180"])) and np.array_equal(ori.parse_steps(["Z-90"]), ori.parse_steps(["Z+270"]))
    assert ori.label(np.eye(3)) == "as imported" and ori.label(ori.parse_steps(["Z+90"])) == "custom (Z+90)"
    assert ori.to_steps(ori.parse_steps(["X+90", "X+90"])) == ["X+180"]
    # the order of steps matters: X then Z  !=  Z then X
    assert not np.array_equal(ori.parse_steps(["X+90", "Z+90"]), ori.parse_steps(["Z+90", "X+90"]))
    assert ori.parse_steps(["X+90", "Z+90"]).tolist() == (ori.parse_steps(["Z+90"]) @ ori.parse_steps(["X+90"])).tolist()


@pytest.mark.parametrize("bad,code", [
    ([[1, 0, 0], [0, 1, 0]], "ORIENTATION_SHAPE"),
    ([[1, 0, 0], [0, 0.7071, -0.7071], [0, 0.7071, 0.7071]], "ORIENTATION_NOT_INTEGER"),
    ([[1, 0, 0], [0, 1, 0], [0, 0, -1]], "ORIENTATION_MIRROR"),
    ([[-1, 0, 0], [0, 1, 0], [0, 0, 1]], "ORIENTATION_MIRROR"),
    ([[1, 1, 0], [0, 1, 0], [0, 0, 1]], "ORIENTATION_NOT_ROTATION"),
    ([[1, 0, 0], [1, 0, 0], [0, 0, 1]], "ORIENTATION_NOT_ROTATION"),
    ([[1, 0, 0], [0, 1, 0], [0, 0, "a"]], "ORIENTATION_SHAPE"),
])
def test_matrix_validation_codes(bad, code):
    with pytest.raises(ori.OrientationError) as e:
        ori.validate_matrix(bad)
    assert e.value.code == code and e.value.hint


def test_step_parsing_errors():
    for bad, code in ((["X+45"], "ORIENTATION_NOT_INTEGER"), (["Q+90"], "ORIENTATION_STEPS"), ("X+90", "ORIENTATION_STEPS"), (["X+"], "ORIENTATION_STEPS")):
        with pytest.raises(ori.OrientationError) as e:
            ori.parse_steps(bad)
        assert e.value.code == code


def test_composition_order_saved_after_proposal():
    A = np.array([[0.0, 1, 0], [1, 0, 0], [0, 0, -1]])          # a proposal (permutation)
    S = ori.parse_steps(["X+90"])
    T = ori.compose(S, A)
    assert T.tolist() == (S @ A).tolist() and not np.array_equal(T, A @ S)
    p = np.array([3.0, 5.0, 7.0])
    assert (T @ p).tolist() == (S @ (A @ p)).tolist()           # hand: A p = (5, 3, -7); X+90 -> (5, 7, 3)
    assert (T @ p).tolist() == [5.0, 7.0, 3.0]


# ------------------------------------------------------------------ API: a box turned about each axis
@pytest.mark.parametrize("step", ["X+90", "Y+90", "Z+90"])
def test_box_turned_about_each_axis_matches_hand_values(c, steps, step):
    box, _ = steps
    up = upload(c, "box.step", box)
    uid = up["id"]
    r = c.put(f"/api/uploads/{uid}/orientation", json={"steps": [step], "confirmed_by": "alice"})
    assert r.status_code == 200 and r.json()["steps"] == [step] and r.json()["changed"] and not r.json()["republished"]     # AWAITING: stored, applied at confirm
    confirm_box(c, c.get(f"/api/uploads/{uid}").json())
    p = stored_part(c, uid)
    fn = ROT[step]
    assert p["bbox"] == pytest.approx(rot_bbox(fn, [0, 0, 0, 100, 40, 10]), abs=1e-6)
    assert p["centroid_mm"] == pytest.approx(list(fn((50, 20, 5))), abs=1e-6)
    assert p["vol"] == pytest.approx(100 * 40 * 10 * 1e-9, rel=1e-9)
    assert c.get(f"/api/uploads/{uid}").json()["confirm"]["orientation_applied"]["steps"] == [step]
    assert c.get(f"/api/uploads/{uid}/glb").status_code == 200


def test_resave_on_ready_upload_republishes_and_reset_restores(c, steps):
    box, _ = steps
    uid = upload(c, "box.step", box)["id"]
    confirm_box(c, {"id": uid})
    base = stored_part(c, uid)
    assert base["bbox"] == pytest.approx([0, 0, 0, 100, 40, 10])
    r = c.put(f"/api/uploads/{uid}/orientation", json={"steps": ["X+90", "Z+180"], "confirmed_by": "alice", "note": "nose was +Y"})
    assert r.status_code == 200 and r.json()["republished"] and r.json()["label"] == "custom (X+90, Z+180)"
    assert c.get(f"/api/uploads/{uid}").json()["status"] == "READY"
    p = stored_part(c, uid)
    M = ori.parse_steps(["X+90", "Z+180"])
    assert p["centroid_mm"] == pytest.approx((M @ np.array([50, 20, 5])).tolist(), abs=1e-9)
    assert p["bbox"] == pytest.approx(rot_bbox(lambda q: tuple(M @ np.array(q)), [0, 0, 0, 100, 40, 10]), abs=1e-9)
    d = c.delete(f"/api/uploads/{uid}/orientation", params={"confirmed_by": "alice"})
    assert d.status_code == 200 and d.json()["is_default"] and d.json()["label"] == "as imported"
    again = stored_part(c, uid)
    assert again["bbox"] == base["bbox"] and again["centroid_mm"] == base["centroid_mm"]          # exact, no drift
    h = c.get(f"/api/uploads/{uid}/orientation").json()["history"]
    assert [x["kind"] for x in h] == ["set", "reset"] and h[0]["note"] == "nose was +Y" and h[0]["saved_by"] == "alice"


def test_composition_with_ingest_proposal_is_saved_after_proposal(c, steps):
    box, _ = steps
    up = upload(c, "box.step", box)
    uid = up["id"]
    A = np.array(up["ingest"]["analysis"]["rotation"])
    assert not np.array_equal(A, np.eye(3))                      # the proposal permutes axes for this box
    confirm_box(c, up, apply_orientation=True, part_class="horizontal_tail")      # the class the ingest proposed: its proposal A is the one applied
    p0 = stored_part(c, uid)
    S = ori.parse_steps(["X+90"])
    c.put(f"/api/uploads/{uid}/orientation", json={"matrix": S.tolist(), "confirmed_by": "alice"})
    p1 = stored_part(c, uid)
    assert p1["centroid_mm"] == pytest.approx((S @ np.array(p0["centroid_mm"])).tolist(), abs=1e-9)          # S applied after the proposal and its shift
    assert p1["bbox"] == pytest.approx(rot_bbox(lambda q: tuple(S @ np.array(q)), p0["bbox"]), abs=1e-9)
    # hand: file box 100 x 40 x 10; A swaps X/Y and flips Z -> extents (40, 100, 10); then X+90 swaps Y/Z -> (40, 10, 100).
    ext = lambda bb: [bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]
    assert ext(p0["bbox"]) == pytest.approx([40, 100, 10]) and ext(p1["bbox"]) == pytest.approx([40, 10, 100])
    # the other order (proposal after the saved turn) would give: X+90 first (100, 10, 40), then A (10, 100, 40): not what is published
    assert ext(p1["bbox"]) != pytest.approx([10, 100, 40])


# ------------------------------------------------------------------ API errors, dependents, audit
def test_api_422_codes_with_message_and_hint(c, steps):
    uid = upload(c, "box.step", steps[0])["id"]
    for body, code in (({"matrix": [[1, 0, 0], [0, 1, 0], [0, 0, -1]]}, "ORIENTATION_MIRROR"),
                       ({"matrix": [[1, 0, 0], [0, 0.5, -0.8], [0, 0.8, 0.5]]}, "ORIENTATION_NOT_INTEGER"),
                       ({"matrix": [[1, 1, 0], [0, 1, 0], [0, 0, 1]]}, "ORIENTATION_NOT_ROTATION"),
                       ({"steps": ["X+30"]}, "ORIENTATION_NOT_INTEGER"), ({"steps": ["bogus"]}, "ORIENTATION_STEPS"),
                       ({}, "ORIENTATION_BODY"), ({"steps": ["X+90"], "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}, "ORIENTATION_BODY")):
        r = c.put(f"/api/uploads/{uid}/orientation", json={**body, "confirmed_by": "alice"})
        assert r.status_code == 422 and r.json()["detail"].startswith(code) and "Hint:" in r.json()["detail"], (body, r.text)
    assert c.get(f"/api/uploads/{uid}/orientation").json()["is_default"]                        # nothing was stored
    assert c.put("/api/uploads/9999/orientation", json={"steps": [], "confirmed_by": "a"}).status_code == 404
    ref = upload(c, "sketch.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    r = c.put(f"/api/uploads/{ref['id']}/orientation", json={"steps": ["X+90"], "confirmed_by": "alice"})
    assert r.status_code == 409 and r.json()["detail"].startswith("ORIENTATION_NOT_3D")


def test_dependents_refuse_change_and_reset_and_are_audited(c, steps):
    uid = upload(c, "box.step", steps[0])["id"]
    confirm_box(c, {"id": uid})
    assert c.put(f"/api/uploads/{uid}/orientation", json={"steps": ["Z+90"], "confirmed_by": "alice"}).status_code == 200
    before = stored_part(c, uid)
    with c.app.state.sm() as s:                                   # a released design built from this upload
        s.add(Design(project_id=c.pid, upload_id=uid, number=1, method="print", status="READY", state="RELEASED", created_by="bob"))
        s.commit()
    for call in (lambda: c.put(f"/api/uploads/{uid}/orientation", json={"steps": ["X+90"], "confirmed_by": "alice"}),
                 lambda: c.delete(f"/api/uploads/{uid}/orientation", params={"confirmed_by": "alice"})):
        r = call()
        d = r.json()["detail"]
        assert r.status_code == 409 and d.startswith("ORIENTATION_HAS_DEPENDENTS") and "design v1 (print)" in d and "[RELEASED]" in d and "Hint:" in d
    assert stored_part(c, uid) == before                          # nothing changed
    g = c.get(f"/api/uploads/{uid}/orientation").json()
    assert g["steps"] == ["Z+90"] and g["dependents"][0]["state"] == "RELEASED"
    assert c.put(f"/api/uploads/{uid}/orientation", json={"steps": ["Z+90"], "confirmed_by": "alice"}).json()["changed"] is False       # same orientation: no-op
    ent = c.get("/api/audit", params={"entity_type": "upload", "limit": 100}).json()["entries"]
    acts = [(e["action"], e["actor"]) for e in ent]
    assert ("upload.orientation_saved", "alice") in acts and ("upload.orientation_refused", "alice") in acts
    saved = next(e for e in ent if e["action"] == "upload.orientation_saved")
    assert saved["detail"]["to_matrix"] == ori.parse_steps(["Z+90"]).tolist() and saved["detail"]["from_matrix"] == np.eye(3, dtype=int).tolist() and saved["from_state"] == "as imported"


# ------------------------------------------------------------------ permissions
def test_permissions_401_403_and_identity_from_login(tmp_path, steps):
    c = make(tmp_path, auth="on")
    r = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW})
    adm = {"Authorization": f"Bearer {r.json()['token']}"}
    c.cookies.clear()
    hs = {}
    for role in ("viewer", "designer"):
        c.post("/api/users", json={"username": role, "display_name": role, "role": role, "password": PW}, headers=adm)
        hs[role] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": role, "password": PW}).json()["token"]}
        c.cookies.clear()
    pid = c.post("/api/projects", json={"name": "P"}, headers=hs["designer"]).json()["id"]
    uid = c.post(f"/api/projects/{pid}/uploads", files={"file": ("box.step", io.BytesIO(steps[0]))}, headers=hs["designer"]).json()["id"]
    body = {"steps": ["Y+90"], "confirmed_by": "spoof"}
    assert c.put(f"/api/uploads/{uid}/orientation", json=body).status_code == 401
    r = c.put(f"/api/uploads/{uid}/orientation", json=body, headers=hs["viewer"])
    assert r.status_code == 403 and "PERMISSION_DENIED" in r.json()["detail"] and "'upload'" in r.json()["detail"]
    assert c.delete(f"/api/uploads/{uid}/orientation", params={"confirmed_by": "x"}, headers=hs["viewer"]).status_code == 403
    assert c.get(f"/api/uploads/{uid}/orientation", headers=hs["viewer"]).status_code == 200            # viewing is allowed
    assert c.put(f"/api/uploads/{uid}/orientation", json=body, headers=hs["designer"]).status_code == 200
    h = c.get(f"/api/uploads/{uid}/orientation", headers=hs["viewer"]).json()["history"]
    assert h[0]["saved_by"] == "designer"                                                             # the login, not the claim
    ent = c.get("/api/audit", params={"entity_type": "upload"}, headers=hs["viewer"]).json()["entries"]
    assert any(e["action"] == "upload.orientation_saved" and e["actor"] == "designer" and e["actor_role"] == "designer" for e in ent)


# ------------------------------------------------------------------ determinism, original bytes, balance
def test_deterministic_and_original_bytes_unchanged(tmp_path, steps):
    box, _ = steps
    outs = []
    for k in range(2):
        d = tmp_path / f"r{k}"
        d.mkdir()
        c = make(d)
        c.pid = c.post("/api/projects", json={"name": "P"}).json()["id"]
        up = upload(c, "box.step", box)
        c.put(f"/api/uploads/{up['id']}/orientation", json={"steps": ["X+90", "Y-90", "Z+180"], "confirmed_by": "a"})
        confirm_box(c, up, apply_orientation=True)
        orig = c.get(f"/api/uploads/{up['id']}/original").content
        assert hashlib.sha256(orig).hexdigest() == hashlib.sha256(box).hexdigest() == up["sha256"]
        outs.append((stored_part(c, up["id"]), hashlib.sha256(c.get(f"/api/uploads/{up['id']}/glb").content).hexdigest(),
                     c.get(f"/api/uploads/{up['id']}/orientation").json()["matrix"]))
    assert outs[0] == outs[1]
    assert all(isinstance(v, int) for row in outs[0][2] for v in row)


def test_cg_of_known_assembly_equals_hand_rotated_values(c, steps):
    _, two = steps
    up = upload(c, "two.step", two)
    assert up["ingest"]["source_kind"] == "assembly"
    uid = up["id"]
    def cg(dep):
        r = c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": "alice", "default_material_id": "epp_30", "apply_orientation": False})
        assert r.status_code == 200 and r.json()["status"] == "READY", r.text
        tree = c.get(f"/api/projects/{c.pid}/mass").json()["tree"]
        return np.array(tree["children"][0]["cg_mm"]), tree["children"][0]["mass_kg"]
    cg0, m0 = cg(0)
    # hand: same material and allowance, so mass ~ volume: 40000 mm3 box at (50,20,5), 8000 mm3 cube at (210,10,60)
    assert cg0 == pytest.approx([(50 * 40000 + 210 * 8000) / 48000, (20 * 40000 + 10 * 8000) / 48000, (5 * 40000 + 60 * 8000) / 48000], abs=0.01)      # API rounds cg to 0.01 mm
    r = c.put(f"/api/uploads/{uid}/orientation", json={"steps": ["Z+90"], "confirmed_by": "alice"})
    assert r.status_code == 200 and r.json()["republished"]
    cg1, m1 = np.array(c.get(f"/api/projects/{c.pid}/mass").json()["tree"]["children"][0]["cg_mm"]), None
    assert cg1 == pytest.approx([-cg0[1], cg0[0], cg0[2]], abs=0.02)               # Rz(90): (x,y,z) -> (-y, x, z)
    assert c.get(f"/api/projects/{c.pid}/mass").json()["tree"]["children"][0]["mass_kg"] == pytest.approx(m0)      # mass unchanged by a turn
    # the original file is not touched
    assert hashlib.sha256(c.get(f"/api/uploads/{uid}/original").content).hexdigest() == hashlib.sha256(two).hexdigest()


def test_wing_mac_is_withheld_when_the_model_was_turned():
    from types import SimpleNamespace as NS
    from dronecad.app.balance_service import wing_plan
    prm = {"semispan_mm": 800, "root_chord_mm": 200, "tip_chord_mm": 200, "le_sweep_deg": 0}
    mk = lambda oa: NS(confirm={"part_class": "wing", "apply_orientation": True, "orientation_applied": oa}, ingest={"analysis": {"params": prm, "unit_scale": 1.0, "flags": []}}, parts=[])
    plan, why, _ = wing_plan(mk({"identity": True, "label": "as imported", "matrix": np.eye(3, dtype=int).tolist()}), {})
    assert plan is not None and not why
    plan, why, _ = wing_plan(mk({"identity": False, "label": "custom (Z+90)", "matrix": ori.parse_steps(["Z+90"]).tolist()}), {})
    assert plan is None and "custom (Z+90)" in why and "no wing MAC" in why
