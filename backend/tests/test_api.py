import hashlib
import io

import pygltflib
import pytest
import yaml
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
MAN = yaml.safe_load((CAD / "manifest.yaml").read_text())["files"]


@pytest.fixture()
def client(tmp_path):
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)          # tests that activate rule edits must never touch the real config
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    c = TestClient(app)
    c.state = st
    c.pid = c.post("/api/projects", json={"name": "T"}).json()["id"]
    return c


def up(c, name, hint="auto"):
    with open(CAD / name, "rb") as f:
        r = c.post(f"/api/projects/{c.pid}/uploads", files={"file": (name, f)}, data={"part_hint": hint})
    assert r.status_code == 201, r.text
    return r.json()


def confirm(c, u, **kw):
    a = u["ingest"]["analysis"]
    body = {"part_class": a["part_class"], "unit_scale": a["unit_scale"], "accept_unit_scale": a["unit_needs_confirmation"],
            "confirmed_by": "alice", "material_id": "epp_30", **kw}
    r = c.post(f"/api/uploads/{u['id']}/confirm", json=body)
    return r


def test_full_flow_wing(client):
    u = up(client, "wing_rough.step")
    assert u["status"] == "AWAITING_CONFIRMATION"
    t = MAN["wing_rough.step"]["truth"]
    assert u["ingest"]["analysis"]["params"]["root_chord_mm"] == pytest.approx(t["root_chord_mm"], rel=0.01)
    r = confirm(client, u)
    assert r.status_code == 200 and r.json()["status"] == "READY"
    parts = client.get(f"/api/uploads/{u['id']}/parts").json()["parts"]
    assert [p["part_no"] for p in parts] == ["WNG-001"]
    m = parts[0]["mass"]
    expected_kg = MAN["wing_rough.step"]["volume_mm3"] * 1e-9 * 30            # epp_30 = 30 kg/m3, no allowance
    assert m["mass_kg"] == pytest.approx(expected_kg, rel=1e-3) and m["material_rule_id"] == "MAT-EPP30"
    # GLB: node per part + edge lines, metres, tracked metadata
    g = client.get(f"/api/uploads/{u['id']}/glb")
    assert g.status_code == 200
    gl = pygltflib.GLTF2.load_from_bytes(g.content)
    names = [n.name for n in gl.nodes]
    assert "WNG-001" in names and "WNG-001__edges" in names
    assert gl.scenes[0].extras["extras"]["unit"] == "m"
    # original untouched, confirmation recorded
    orig = client.get(f"/api/uploads/{u['id']}/original").content
    assert hashlib.sha256(orig).hexdigest() == u["sha256"] == hashlib.sha256((CAD / "wing_rough.step").read_bytes()).hexdigest()
    got = client.get(f"/api/uploads/{u['id']}").json()
    assert got["confirm"]["confirmed_by"] == "alice" and got["confirm"]["detected_params"]
    assert got["ruleset_id"] == client.get("/api/health").json()["ruleset_id"]


def test_misoriented_is_normalised_only_after_confirmation(client):
    u = up(client, "wing_rough_misoriented.step")
    ref = MAN["wing_rough.step"]["bbox_mm"]
    r = confirm(client, u, apply_orientation=True).json()
    bb = client.get(f"/api/uploads/{u['id']}/parts").json()["parts"][0]["bbox_mm"]
    # bounds flattened as [xmin,ymin,zmin,xmax,ymax,zmax]; manifest is [xmin,xmax,ymin,ymax,zmin,zmax]
    got = [bb[0], bb[3], bb[1], bb[4], bb[2], bb[5]]
    assert got == pytest.approx(ref, abs=0.6)


def test_unit_scale_needs_explicit_confirmation(client):
    u = up(client, "wing_rough_in_metres.step")
    a = u["ingest"]["analysis"]
    assert a["unit_scale"] == 1000.0 and a["unit_needs_confirmation"]
    bad = client.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1000.0,
                                                               "confirmed_by": "alice"})
    assert bad.status_code == 422 and "explicit confirmation" in bad.json()["detail"]
    assert client.get(f"/api/uploads/{u['id']}").json()["status"] == "AWAITING_CONFIRMATION"
    ok = confirm(client, u)
    assert ok.json()["status"] == "READY"
    p = client.get(f"/api/uploads/{u['id']}/parts").json()["parts"][0]
    assert p["volume_cm3"] == pytest.approx(MAN["wing_rough.step"]["volume_mm3"] / 1000, rel=1e-3)


@pytest.mark.parametrize("name,code", [("bad_garbage.step", "NOT_STEP"), ("bad_open_shell.step", "OPEN_SHELL")])
def test_bad_uploads_fail_loudly(client, name, code):
    u = up(client, name)
    assert u["status"] == "FAILED" and u["error"]["code"] == code and u["error"]["hint"]
    assert client.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1, "confirmed_by": "a"}).status_code == 409
    assert client.get(f"/api/uploads/{u['id']}/glb").status_code == 409


def test_untrusted_mesh_gives_no_mass(client):
    u = up(client, "bad_mesh_holes.stl")
    assert u["status"] == "AWAITING_CONFIRMATION" and any("MESH_NOT_WATERTIGHT" in w for w in u["ingest"]["warnings"])
    confirm(client, u)
    p = client.get(f"/api/uploads/{u['id']}/parts").json()["parts"][0]
    assert p["mass"]["mass_kg"] is None and not p["mass"]["complete"] and "not trusted" in p["mass"]["note"]
    assert p["mesh_derived"] is True


def test_unsupported_type_rejected_with_message(client):
    r = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("a.exe", io.BytesIO(b"0"))})
    assert r.status_code == 415 and "not supported" in r.json()["detail"]


def test_native_cad_formats_get_export_instructions(client):
    for name, hint in (("left htail.SLDPRT", "Save As"), ("x.sldasm", "STEP AP214"), ("x.ipt", "Inventor"), ("x.CATPart", "CATIA")):
        r = client.post(f"/api/projects/{client.pid}/uploads", files={"file": (name, io.BytesIO(b"0"))})
        d = r.json()["detail"]
        assert r.status_code == 415 and "closed format" in d and hint in d and "STEP" in d, d
    assert client.get(f"/api/projects/{client.pid}").json()["uploads"] == []          # nothing half-stored


def test_mass_rollup_is_hierarchical_and_flags_incomplete(client):
    w = up(client, "wing_rough.step"); confirm(client, w)
    f = up(client, "fuselage_section_rough.step"); confirm(client, f, material_id=None)      # no material
    t = client.get(f"/api/projects/{client.pid}/mass").json()
    tree = t["tree"]
    assert tree["level"] == "assembly" and len(tree["children"]) == 2
    wing_sub = next(c for c in tree["children"] if c["id"] == "wing_rough.step")
    assert wing_sub["complete"] and wing_sub["mass_g"] == pytest.approx(48.7, abs=0.1)
    assert tree["complete"] is False and "INCOMPLETE" in tree["note"]
    assert tree["mass_g"] == pytest.approx(wing_sub["mass_g"], abs=0.01)           # unassigned part excluded, not guessed
    assert t["placeholder_rules"] is True
    # assigning a material completes it
    fno = client.get(f"/api/uploads/{f['id']}/parts").json()["parts"][0]["part_no"]
    r = client.put(f"/api/parts/{fno}/material", json={"material_id": "birch_ply"})
    assert r.status_code == 200
    t2 = client.get(f"/api/projects/{client.pid}/mass").json()["tree"]
    assert t2["complete"] is True and t2["mass_g"] > tree["mass_g"]
    assert client.put(f"/api/parts/{fno}/material", json={"material_id": "unobtainium"}).status_code == 422


def test_part_numbers_do_not_collide_across_uploads(client):
    a = up(client, "wing_rough.step"); confirm(client, a)
    b = up(client, "wing_rough.stl"); confirm(client, b)
    nos = [p["part_no"] for u in (a, b) for p in client.get(f"/api/uploads/{u['id']}/parts").json()["parts"]]
    assert nos == ["WNG-001", "WNG-002"]


def test_rules_changes_are_flagged_stale(client):
    u = up(client, "wing_rough.step"); confirm(client, u)
    mgr = client.app.state.rules
    txt = mgr.active.texts["materials.yaml"].replace("density_kg_m3: 30", "density_kg_m3: 31")
    p = mgr.propose("materials.yaml", txt, "alice"); mgr.approve(p.proposal_id, "bob"); mgr.activate(p.proposal_id)
    got = client.get(f"/api/uploads/{u['id']}").json()
    assert got["rules_stale"] is True
    part = client.get(f"/api/uploads/{u['id']}/parts").json()["parts"][0]
    assert part["mass"]["mass_g"] == pytest.approx(MAN["wing_rough.step"]["volume_mm3"] * 1e-9 * 31 * 1000, rel=1e-3)


def test_unknown_material_on_confirm_rejected(client):
    u = up(client, "wing_rough.step")
    assert confirm(client, u, material_id="nope").status_code == 422


def test_rules_endpoint_lists_materials_and_disclaimer(client):
    r = client.get("/api/rules/active").json()
    assert any(m["id"] == "epp_30" for m in r["materials"]) and "not a structural analysis" in r["disclaimer"]
    assert r["placeholder_files"]
