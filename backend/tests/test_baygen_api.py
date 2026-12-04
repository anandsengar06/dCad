"""Printable bay set API end to end on a fabricated fuselage design (shell 1000 g at x 300, box 0..600 x +-60 x +-50, CG target 300 +- 5):
generation (part numbers, mass, CG by hand, reuse, never changes the design), the explicit add-to-design action, downloads, the fit-check record
(print, PASS / FAIL, attachments, append-only tables, waivers, gate), error shapes and the auth-on role matrix."""
import hashlib
import io
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import CONFIG
from test_auth import PW, login, make

PACK = {"kind": "battery", "name": "Typed pouch pack (example)", "length_mm": 100, "width_mm": 40, "height_mm": 30, "mass_g": 200, "cell_format": "pouch"}
CHECK = {"custom": PACK, "position_mm": [300, 0, 0], "swappable": True, "retention": "latch"}
BODY = {"check": CHECK, "canopy": {"latch_type": "magnet_pin", "opening_style": "hinged", "sealing": "drip_lip"}, "fitcheck": True, "label": "test set"}
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


def fabricate(app):
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    rs = app.state.rules.active
    with app.state.sm() as s:
        pr = Project(name="Bay", cg_target={"mode": "x_mm", "value": 300.0, "tolerance": 5.0, "source": "test"}); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                    confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
                   summary={"kind": "fuselage", "mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Shell", kind="print_segment", material_id="pla", process="print",
                         mass_kg=1.0, centroid_m=[0.3, 0.0, 0.0], bbox_mm=[0, -60, -50, 600, 60, 50]))
        s.commit()
        return d.id


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    tmp = tmp_path_factory.mktemp("baygen")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    app = create_app(st)
    did = fabricate(app)
    c = TestClient(app)
    r = c.post(f"/api/designs/{did}/bay-sets", json=BODY)
    assert r.status_code == 200, r.text
    return c, did, r.json(), app


def test_generate_part_numbers_mass_cg_and_design_untouched(env):
    c, did, j, app = env
    assert j["id"] == 1 and j["reused"] is False and j["state"] == "DRAFT / UNRELEASED" and j["label"] == "test set"
    # set serial 001 -> part numbers BAY|CAN|FIT-001-*
    assert j["part_numbers"] == ["BAY-001-SHL", "BAY-001-TRY", "CAN-001-CVR", "CAN-001-FRM", "CAN-001-TPL", "FIT-001-BAY", "FIT-001-DTM", "FIT-001-GGO", "FIT-001-GNG", "FIT-001-GKO", "FIT-001-STP", "FIT-001-OPN", "FIT-001-CFC"]
    parts = j["summary"]["parts"]
    air = [p for p in parts if p["in_aircraft"]]
    assert {p["part_no"] for p in air} == {"BAY-001-SHL", "BAY-001-TRY", "CAN-001-CVR", "CAN-001-FRM"}      # template and fit-check tools are not fitted to the aircraft
    printed = sum(p["mass_g"] for p in air)
    assert j["printed_mass_g"] == pytest.approx(printed, abs=0.05) and printed > 0
    # CG by hand: before 1000 g at x 300; after = (300000 + sum m_i x_i) / (1000 + sum m_i)
    cg = j["cg"]
    assert cg["before"]["total_mass_g"] == 1000.0 and cg["before"]["cg_mm"][0] == 300.0
    tot = 1000.0 + printed
    x = (300000.0 + sum(p["mass_g"] * p["centroid_mm"][0] for p in air)) / tot
    assert cg["after"]["total_mass_g"] == pytest.approx(tot, abs=0.1) and cg["after"]["cg_mm"][0] == pytest.approx(x, abs=0.05)
    # BOM: printed parts are Make rows with the mass of the part; every part has one row; fit-check parts are not in the aircraft
    make = {b["part_no"]: b for b in j["bom"] if b["make_buy"] == "Make"}
    assert set(make) >= {p["part_no"] for p in parts if p["kind"] != "canopy_template"} - {"CAN-001-TPL"}
    assert make["BAY-001-SHL"]["mass_each_g"] == next(p["mass_g"] for p in parts if p["part_no"] == "BAY-001-SHL")
    assert make["FIT-001-GGO"]["in_aircraft"] is False
    # every non-PASS finding names its rule; the checklist flags are never PASS
    assert all(f["rule_id"] for f in j["findings"] if f["status"] in ("WARN", "FAIL"))
    assert j["flags"] and all(f["status"] in ("WARN", "INFO") for f in j["flags"]) and {"BGN-FLG-001", "BGN-FLG-002"} <= {f["rule_id"] for f in j["flags"]}
    assert "not" in j["disclaimer"].lower() and "airworthiness" in j["disclaimer"].lower()
    # the uploaded design is unchanged: same parts, no point masses, no options
    d = c.get(f"/api/designs/{did}").json()
    assert d["options"] == {} and [p["part_no"] for p in d["parts"]] == ["FUS-001-S01"]


def test_identical_request_is_reused_and_listed(env):
    c, did, j, app = env
    r = c.post(f"/api/designs/{did}/bay-sets", json={**BODY, "label": "other label"})
    assert r.status_code == 200 and r.json()["reused"] is True and r.json()["id"] == 1 and r.json()["input_hash"] == j["input_hash"]
    lst = c.get(f"/api/designs/{did}/bay-sets").json()["sets"]
    assert [s["id"] for s in lst] == [1] and lst[0]["gate"]["gate"] == "BLOCKED_OPEN"
    assert [s["id"] for s in c.get("/api/bay-sets").json()["sets"]] == [1]
    assert c.get("/api/bay-sets/1").json()["input_hash"] == j["input_hash"]


def test_downloads_and_manifest_hashes(env):
    c, did, j, app = env
    z = c.get("/api/bay-sets/1/download")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    names = set(zf.namelist())
    assert {"manifest.json", "bom.csv", "print_sheet.csv", "findings.csv", "fitcheck_checklist.md", "cutout_template.svg", "README.txt", "parts/BAY-001-SHL.step", "parts/BAY-001-TRY.stl", "plates/plate_01.3mf", "plates/fitcheck_plate_01.3mf"} <= names
    import json
    man = json.loads(zf.read("manifest.json"))
    for rel, sha in man["files"].items():
        assert hashlib.sha256(zf.read(rel)).hexdigest() == sha, rel
    assert "DRAFT / UNRELEASED" in zf.read("README.txt").decode()
    bom = c.get("/api/bay-sets/1/bom.csv").text.splitlines()
    assert bom[0].startswith("part_no,name,qty,make_buy") and any(l.startswith("BAY-001-SHL,") and ",Make," in l for l in bom)
    # the stored part hashes are the sha256 of the delivered STL files
    assert man["part_hashes"]["BAY-001-SHL"] == hashlib.sha256(zf.read("parts/BAY-001-SHL.stl")).hexdigest()


def test_fitcheck_record_flow_gate_attachments_and_append_only(env):
    c, did, j, app = env
    g = c.get("/api/bay-sets/1/fitcheck/gate").json()
    assert g["gate"] == "BLOCKED_OPEN" and g["epp_step_allowed"] is False and g["epp_step_built"] is False
    st = c.get("/api/bay-sets/1/fitcheck").json()["state"]
    ids = {i["id"]: i for i in st["items"]}
    assert {"battery_go", "battery_nogo", "connector_footprint", "connector_mating"} <= set(ids) and all(ids[k]["mandatory"] for k in ("battery_go", "battery_nogo", "connector_footprint", "connector_mating"))
    assert {"latch", "tray_travel", "canopy_finger"} <= set(ids)                          # swappable bay with a canopy
    blocked = [k for k, v in ids.items() if not v["testable"]]
    assert set(blocked) == {"connector_footprint", "connector_mating"}                      # no footprint was typed: no gauge, cannot be passed
    # who: auth is off, so a name is needed
    e = c.post("/api/bay-sets/1/fitcheck/events", json={"item": "battery_go", "status": "PASS"})
    assert e.status_code == 409 and e.json()["detail"]["code"] == "FITCHECK_PRINT_NOT_RECORDED"
    e = c.post("/api/bay-sets/1/fitcheck/print", json={"printed_by": "Ben"})
    assert e.status_code == 422 and e.json()["detail"]["code"] == "ACTOR_MISSING"
    r = c.post("/api/bay-sets/1/fitcheck/print", json={"printed_by": "Ben", "created_by": "ana"})
    assert r.status_code == 200 and r.json()["state"]["header"]["detail"]["printer_id"] == j["summary"]["printer_id"] and r.json()["state"]["header"]["actor"] == "ana"
    assert r.json()["state"]["header"]["detail"]["part_hashes"]["FIT-001-GGO"]
    # errors with code + message + hint
    for body, code, status in (({"item": "nope", "status": "PASS", "created_by": "ana"}, "FITCHECK_ITEM_UNKNOWN", 422),
                               ({"item": "battery_go", "status": "FAIL", "created_by": "ana"}, "FITCHECK_INPUT_INVALID", 422),
                               ({"item": "connector_footprint", "status": "PASS", "created_by": "ana"}, "FITCHECK_ITEM_NOT_TESTABLE", 409),
                               ({"item": "battery_go", "status": "PASS", "attachment_id": 99, "created_by": "ana"}, "FITCHECK_ATTACHMENT_UNKNOWN", 422)):
        e = c.post("/api/bay-sets/1/fitcheck/events", json=body)
        assert e.status_code == status and e.json()["detail"]["code"] == code and e.json()["detail"]["hint"], (body, e.text)
    # attachments: type, size and content hash
    bad = c.post("/api/bay-sets/1/fitcheck/attachments?filename=x.exe&by=ana", content=b"MZ", headers={"Content-Type": "application/x-msdownload"})
    assert bad.status_code == 415 and bad.json()["detail"]["code"] == "FITCHECK_ATTACHMENT_TYPE"
    big = c.post("/api/bay-sets/1/fitcheck/attachments?filename=big.pdf&by=ana", content=b"0" * (10 * 1024 * 1024 + 1), headers={"Content-Type": "application/pdf"})
    assert big.status_code == 413 and big.json()["detail"]["code"] == "FITCHECK_ATTACHMENT_TOO_LARGE"
    a = c.post("/api/bay-sets/1/fitcheck/attachments?filename=../../photo one.png&by=ana", content=PNG, headers={"Content-Type": "image/png"})
    assert a.status_code == 200 and a.json()["sha256"] == hashlib.sha256(PNG).hexdigest() and "/" not in a.json()["filename"] and a.json()["size_bytes"] == len(PNG)
    got = c.get(f"/api/bay-sets/1/fitcheck/attachments/{a.json()['id']}")
    assert got.status_code == 200 and got.content == PNG
    # FAIL then re-PASS: the latest event decides
    r = c.post("/api/bay-sets/1/fitcheck/events", json={"item": "battery_go", "status": "FAIL", "note": "pack 0.6 mm too wide at the connector end", "measured_value": 41.4, "unit": "mm", "created_by": "ana"})
    assert r.status_code == 200 and r.json()["state"]["gate"] == "BLOCKED_FAILED" and r.json()["state"]["failed"] == ["battery_go"]
    r = c.post("/api/bay-sets/1/fitcheck/events", json={"item": "battery_go", "status": "PASS", "measured_value": 40.9, "unit": "mm", "attachment_id": a.json()["id"], "created_by": "ana"})
    row = next(i for i in r.json()["state"]["items"] if i["id"] == "battery_go")
    assert r.json()["state"]["gate"] == "BLOCKED_OPEN" and row["status"] == "passed" and row["measured_value"] == 40.9 and row["attachment_id"] == a.json()["id"] and row["by"] == "ana"
    c.post("/api/bay-sets/1/fitcheck/events", json={"item": "battery_nogo", "status": "PASS", "created_by": "ana"})
    # tray_travel: expected minimum is the travel the bay check says is needed; a smaller measured value cannot be a PASS
    need = ids["tray_travel"]["expected"]["min"]
    assert need > 0
    e = c.post("/api/bay-sets/1/fitcheck/events", json={"item": "tray_travel", "status": "PASS", "measured_value": need - 0.1, "unit": "mm", "created_by": "ana"})
    assert e.status_code == 422 and e.json()["detail"]["code"] == "FITCHECK_VALUE_OUT_OF_BAND"
    # waivers: reason length, then both connector items waived -> WAIVED (never PASSED)
    e = c.post("/api/bay-sets/1/fitcheck/waivers", json={"item": "connector_footprint", "reason": "too short", "created_by": "boss"})
    assert e.status_code == 422
    for it in ("connector_footprint", "connector_mating"):
        w = c.post("/api/bay-sets/1/fitcheck/waivers", json={"item": it, "reason": "Connector size will be measured on the real harness later", "created_by": "boss"})
        assert w.status_code == 200, w.text
    g = c.get("/api/bay-sets/1/fitcheck/gate").json()
    assert g["gate"] == "WAIVED" and g["epp_step_allowed"] is True and g["epp_step_built"] is False and set(g["waived"]) == {"connector_footprint", "connector_mating"}
    # a new failure blocks again; the history keeps everything (who / when / role)
    c.post("/api/bay-sets/1/fitcheck/events", json={"item": "battery_nogo", "status": "FAIL", "note": "NO-GO gauge entered the pocket", "created_by": "cy"})
    assert c.get("/api/bay-sets/1/fitcheck/gate").json()["gate"] == "BLOCKED_FAILED"
    ev = c.get("/api/bay-sets/1/fitcheck").json()["events"]
    assert [e["kind"] for e in ev] == ["print", "result", "result", "result", "waiver", "waiver", "result"] and ev[0]["actor"] == "ana" and all(e["at"] for e in ev)
    # append-only: the database refuses UPDATE and DELETE of events and attachments
    with app.state.sm() as s:
        for sql in ("UPDATE bay_fit_events SET note='edited' WHERE id=1", "DELETE FROM bay_fit_events WHERE id=1",
                    "UPDATE bay_fit_attachments SET filename='x' WHERE id=1", "DELETE FROM bay_fit_attachments WHERE id=1"):
            with pytest.raises(Exception) as ex:
                s.execute(text(sql))
                s.commit()
            assert "APPEND_ONLY" in str(ex.value)
            s.rollback()
        assert s.execute(text("SELECT count(*) FROM bay_fit_events")).scalar() == 7
    # the audit trail has the generation and every record entry
    aud = c.get("/api/audit?limit=500&entity_type=bay_set").json()
    rows = aud["entries"] if isinstance(aud, dict) else aud
    actions = [x["action"] for x in rows]
    assert "baygen.generate" in actions and actions.count("baygen.fitcheck.result") >= 5 and actions.count("baygen.fitcheck.waiver") == 2 and "baygen.fitcheck.attachment" in actions
    assert c.get("/api/audit/verify").json()["ok"] is True


def test_add_masses_is_explicit_idempotent_and_locked_when_approved(env):
    c, did, j, app = env
    assert c.get(f"/api/designs/{did}").json()["options"] == {}                           # generating changed nothing
    r = c.post("/api/bay-sets/1/point-masses", json={})
    assert r.status_code == 200, r.text
    names = [a["name"] for a in r.json()["added"]]
    assert names == ["BAY-001-SHL", "BAY-001-TRY", "CAN-001-CVR", "CAN-001-FRM"]
    pm = c.get(f"/api/designs/{did}").json()["options"]["point_masses"]
    assert [p["name"] for p in pm] == names and sum(p["mass_g"] for p in pm) == pytest.approx(j["printed_mass_g"], abs=0.05)
    again = c.post("/api/bay-sets/1/point-masses", json={}).json()
    assert again["point_masses_total"] == 4                                                 # replaced, not duplicated
    from dronecad.app.db import Design
    with app.state.sm() as s:
        s.get(Design, did).state = "APPROVED"
        s.commit()
    e = c.post("/api/bay-sets/1/point-masses", json={})
    assert e.status_code == 409 and e.json()["detail"]["code"] == "POINT_MASSES_LOCKED" and e.json()["detail"]["hint"]
    with app.state.sm() as s:
        s.get(Design, did).state = "DRAFT"
        s.commit()


def test_errors_are_loud_and_nothing_is_stored(env):
    c, did, j, app = env
    def code(r, status):
        assert r.status_code == status, r.text
        d = r.json()["detail"]
        assert set(d) == {"code", "message", "hint"} and d["hint"]
        return d["code"]
    assert code(c.post("/api/designs/9999/bay-sets", json=BODY), 404) == "DESIGN_NOT_FOUND"
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"check": CHECK, "bogus": 1}), 422) == "BAYSET_INPUT_INVALID"
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"fitcheck": True}), 422) == "BAYSET_INPUT_INVALID"
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"check": CHECK, "bay": {"mount": "glue"}}), 422) == "BAYSET_INPUT_INVALID"
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"check": CHECK, "canopy": {"latch_type": "velcro"}}), 422).startswith("CANOPY_OPTION")
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"check": CHECK, "canopy": {"swap_direction": "front"}}), 409) == "CANOPY_DIRECTION_NOT_GENERATED"
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"check": {**CHECK, "position_mm": [595, 0, 0]}}), 409) in ("BAY_ENVELOPE_DOES_NOT_FIT", "BAY_SHELL_DOES_NOT_FIT")
    assert code(c.post(f"/api/designs/{did}/bay-sets", json={"check": CHECK, "printer_id": "laser_pointer"}), 422) == "PRINTER_UNKNOWN"
    assert code(c.get("/api/bay-sets/999"), 404) == "BAYSET_NOT_FOUND"
    assert [s["id"] for s in c.get("/api/bay-sets").json()["sets"]] == [1]               # refused requests stored nothing
    assert code(c.post("/api/bay-sets/1/fitcheck/events", json={"item": "battery_go", "status": "maybe", "created_by": "a"}), 422) == "FITCHECK_INPUT_INVALID"


def test_options_list_every_canopy_option_with_its_flag(env):
    c, did, j, app = env
    o = c.get("/api/baygen/options").json()
    cn = o["canopy"]
    assert {x["id"] for x in cn["latch_types"]} == {"magnet_pin", "quarter_turn", "cam", "hook", "screws", "snap"}
    assert {x["id"] for x in cn["opening_styles"]} == {"hinged", "removable"} and {x["id"] for x in cn["sealing"]} >= {"drip_lip", "gasket_groove"}
    assert all(x["enabled"] for x in cn["latch_types"]) and cn["generated_swap_directions"] == ["top"]
    assert o["fitcheck"]["waiver_roles"] == ["approver"] and o["fitcheck"]["mandatory_items"] == ["battery_go", "battery_nogo", "connector_footprint", "connector_mating"]
    assert "bay_generator.yaml" in o["placeholder_files"] and "airworthiness" in o["disclaimer"].lower()


def test_auth_on_roles_for_generate_waive_and_download(tmp_path):
    c = make(tmp_path)
    r = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW})
    admin = {"Authorization": f"Bearer {r.json()['token']}"}
    c.cookies.clear()
    hs = {}
    for role in ("viewer", "designer", "reviewer", "approver"):
        assert c.post("/api/users", json={"username": role, "display_name": role, "role": role, "password": PW}, headers=admin).status_code == 201
        hs[role] = login(c, role)
        c.cookies.clear()
    did = fabricate(c.app)
    body = {"check": CHECK, "fitcheck": True}
    assert c.post(f"/api/designs/{did}/bay-sets", json=body, headers=hs["viewer"]).status_code == 403
    assert c.post(f"/api/designs/{did}/bay-sets", json=body).status_code == 401
    g = c.post(f"/api/designs/{did}/bay-sets", json=body, headers=hs["designer"])
    assert g.status_code == 200, g.text
    assert g.json()["created_by"] == "designer"
    assert c.get("/api/bay-sets/1", headers=hs["viewer"]).status_code == 200 and c.get("/api/bay-sets/1/fitcheck/gate", headers=hs["viewer"]).status_code == 200
    assert c.get("/api/bay-sets/1/download", headers=hs["viewer"]).status_code == 403          # export permission
    assert c.get("/api/bay-sets/1/download", headers=hs["designer"]).status_code == 200
    # the actor is the signed-in user, whatever the body says
    p = c.post("/api/bay-sets/1/fitcheck/print", json={"printed_by": "Ben", "created_by": "somebody else"}, headers=hs["designer"])
    assert p.status_code == 200 and p.json()["state"]["header"]["actor"] == "designer"
    w = {"item": "battery_go", "reason": "Verified by the supplier drawing instead of a print"}
    assert c.post("/api/bay-sets/1/fitcheck/waivers", json=w, headers=hs["designer"]).status_code == 403          # no approve_release
    assert c.post("/api/bay-sets/1/fitcheck/waivers", json=w, headers=hs["viewer"]).status_code == 403
    ok = c.post("/api/bay-sets/1/fitcheck/waivers", json=w, headers=hs["approver"])
    assert ok.status_code == 200 and ok.json()["state"]["waived"] == ["battery_go"]
    ev = c.get("/api/bay-sets/1/fitcheck", headers=hs["viewer"]).json()["events"]
    assert ev[-1]["actor"] == "approver" and ev[-1]["actor_role"] == "approver" and ev[-1]["kind"] == "waiver"
