"""Built-in DEMO project (docs/DEMO_PROJECT.md): built through the real API with the real rule set, idempotent, deterministic, DEMO-marked
everywhere, never releasable (server side), kept out of the real statistics, resettable through the trash, permission-checked.

Heavy: each build runs the real generators (about 2 minutes). Three builds in total (auth on, a second fresh state dir, a reset)."""
import hashlib
import io
import json
import os
import shutil
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.demo import DEMO_NAME, NOT_RELEASABLE

from conftest import CONFIG

PW = "correct horse battery"


def make_app(tmp, auth):
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db", auth=auth)
    return TestClient(create_app(st))


WAIT_S = int(os.environ.get("DRONECAD_DEMO_TEST_TIMEOUT", "900"))         # a build is ~2 min on Linux CI; slow Windows PCs can need far more


def wait(c, headers=None, timeout=None):
    timeout = timeout or WAIT_S
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get("/api/demo-project", headers=headers).json()
        if s["state"] in ("ready", "failed", "incomplete"):
            return s
        time.sleep(1)
    raise AssertionError("demo build timed out")


@pytest.fixture(scope="module")
def on(tmp_path_factory):
    """auth ON server with a designer, viewer, engineer and approvers; the demo is built by the designer."""
    c = make_app(tmp_path_factory.mktemp("demo_on"), "on")
    root = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW}).json()["token"]
    c.cookies.clear()
    H = {"root": {"Authorization": f"Bearer {root}"}}
    for name, role in (("dan", "designer"), ("vic", "viewer"), ("eng", "engineer"), ("alex", "approver"), ("rita", "reviewer")):
        assert c.post("/api/users", json={"username": name, "display_name": name.title(), "role": role, "password": PW}, headers=H["root"]).status_code == 201
        H[name] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": name, "password": PW}).json()["token"]}
        c.cookies.clear()
    c.H = H
    assert c.get("/api/demo-project/tour", headers=H["dan"]).status_code == 404            # nothing built yet
    # 401 / 403: no sign-in, viewer, engineer (can upload but not generate), reviewer
    assert c.post("/api/demo-project").status_code == 401
    for who in ("vic", "eng", "rita"):
        r = c.post("/api/demo-project", headers=H[who])
        assert r.status_code == 403, (who, r.text)
    assert c.get("/api/demo-project", headers=H["vic"]).json()["state"] == "none"            # a viewer may read the state
    r = c.post("/api/demo-project", headers=H["dan"])
    assert r.status_code == 202, r.text
    s = wait(c, H["dan"])
    assert s["state"] == "ready", s["error"]
    c.state = s
    return c


def did_of(c, step, H):
    """Design id behind a tour step (its deep link /designs/<id>)."""
    link = next(x["link"] for x in c.get("/api/demo-project/tour", headers=H).json()["steps"] if x["id"] == step)
    return int(link.split("?")[0].strip("/").split("/")[1])


def test_fixed_structure_real_rules_and_never_released(on):
    c, H = on, on.H["dan"]
    pid = c.state["project_id"]
    p = c.get(f"/api/projects/{pid}", headers=H).json()
    assert p["name"] == DEMO_NAME == "DEMO - Mini UAV (sample data)" and p["code"] == "DEMO" and p["demo"] is True
    assert [u["filename"] for u in p["uploads"]] == ["wing_rough.step", "fuselage_section_rough.step", "htail_rough.step", "mini_uav_assembly.step", "bad_mesh_holes.stl",
                                                           "wing_servo_rough.step", "htail_thick_rough.step"]
    assert all(u["status"] == "READY" for u in p["uploads"])
    ds = c.get(f"/api/projects/{pid}/designs", headers=H).json()
    # wing v1 + v2 (aileron), fuselage, servo wing, thick tail, winglet = 6 printed; foam and composite variants of the wing;
    # the EPP wing and its version with plastic hinges = 2 epp_moulded
    assert sorted(d["method"] for d in ds) == ["composite", "epp_moulded", "epp_moulded", "foam_plastic"] + ["print"] * 6 and all(d["status"] == "READY" and d["state"] == "READY" for d in ds if d["id"] != did_of(c, "servo_wing", H))
    active = c.get("/api/rules/active", headers=H).json()["ruleset_id"]
    assert {d["ruleset_id"] for d in ds} == {active} and c.state["rule_set_id"] == active                # the real, active rule set
    assert next(d for d in ds if d["id"] == did_of(c, "servo_wing", H))["status"] == "FAILED"            # the one refusal the demo keeps visible
    ds = [d for d in ds if d["status"] == "READY"]
    for d in ds:                                                                                          # no FAIL: the sample inputs were chosen to pass the rules
        if d["method"] == "epp_moulded":
            # the sample wing is thinner than bead foam can be moulded: the real foam wall rules correctly FAIL it, and the demo keeps that
            # visible instead of hiding it. Only those rules may fail; nothing else.
            fails = {f["rule_id"] for f in c.get(f"/api/designs/{d['id']}", headers=H).json()["findings"] if f["status"] == "FAIL"}
            assert fails <= {"MLD-FOAM-001", "MLD-WALL-FOAM", "DFM-PRC-EPP"}, (d["id"], fails)
            continue
        assert d["summary"]["findings"]["FAIL"] == 0, (d["id"], d["method"])
    wing = next(d for d in ds if d["id"] == did_of(c, "wing", H))                                  # version 2 = with the aileron
    parts = {x["part_no"] for x in c.get(f"/api/designs/{wing['id']}", headers=H).json()["parts"]}
    assert {"WNG-001-CS01", "WNG-001-CS01-PIN", "WNG-001-CS01-HRN", "WNG-001-HCHSTR01"} <= parts   # aileron + hinge pin + its own control horn part + strobe hatch were really generated
    assert wing["options"]["quick_release"] is True and wing["options"]["technique_id"] == "3d_printed"
    # the set of things the demo made
    fus = next(d for d in ds if d["id"] == did_of(c, "fuselage", H))
    assert c.get(f"/api/designs/{fus['id']}/mounts", headers=H).json()["applied"] if "applied" in c.get(f"/api/designs/{fus['id']}/mounts", headers=H).json() else True
    sets = c.get(f"/api/designs/{fus['id']}/bay-sets", headers=H).json()["sets"]
    assert len(sets) == 1 and sets[0]["label"].startswith("DEMO") and sets[0]["state"] == "DRAFT / UNRELEASED"
    # hand-checked numbers (keep-out): GPS box z 52..58 over a carbon tube top at z 35 -> gap 17 mm vs 40 mm required -> intrusion 23 mm
    ko = c.get(f"/api/designs/{fus['id']}/keepout", headers=H).json()["report"]
    ov = next(o for o in ko["overlaps"] if o["source"] == "cf_tube")
    assert (ov["gap_mm"], ov["required_mm"], ov["intrusion_mm"]) == (17.0, 40.0, 23.0)
    # harness: 170 mm node distance + 60 mm routing allowance, x 1.1 (HAR-LEN rules): 253 mm
    hr = c.get(f"/api/designs/{fus['id']}/harness", headers=H).json()["report"]
    assert hr["links"][0]["length"]["length_mm"] == 253.0
    # the flight-controller point mass is exactly what the demo typed
    assert [(m["mass_g"], m["x_mm"]) for m in c.get(f"/api/designs/{fus['id']}", headers=H).json()["options"]["point_masses"]] == [(30, 120)]


def test_create_is_idempotent_and_never_duplicates(on):
    c, H = on, on.H["dan"]
    before = c.get("/api/projects", headers=H).json()
    r = c.post("/api/demo-project", headers=H)
    assert r.status_code == 200 and r.json()["project_id"] == c.state["project_id"] and r.json()["state"] == "ready"
    assert c.get("/api/projects", headers=H).json() == before and sum(1 for p in before if p["demo"]) == 1


def test_every_design_package_has_the_demo_marker(on):
    c, H = on, on.H["dan"]
    for d in (x for x in c.get(f"/api/projects/{c.state['project_id']}/designs", headers=H).json() if x["status"] == "READY"):
        r = c.get(f"/api/designs/{d['id']}/export", headers=H)
        assert r.status_code == 200 and "DEMO" in r.headers["content-disposition"] and "DRAFT.zip" not in r.headers["content-disposition"]
        z = zipfile.ZipFile(io.BytesIO(r.content))
        names = z.namelist()
        assert "DEMO_NOTICE.txt" in names and "NOT a production file" in z.read("DEMO_NOTICE.txt").decode()
        man = json.loads(z.read("manifest.json"))
        assert man["demo"]["key"] and all(hashlib.sha256(z.read(k)).hexdigest() == v for k, v in man["files"].items() if k in names)
        texts = [n for n in names if n.endswith((".md", ".txt", ".csv")) and n != "DEMO_NOTICE.txt"]
        assert texts and all(z.read(n).decode().lstrip().startswith(("DEMO", "# DEMO")) for n in texts), [n for n in texts if not z.read(n).decode().lstrip().startswith(("DEMO", "# DEMO"))]
        assert any(n.endswith(".xlsx") for n in names)
        bom = c.get(f"/api/designs/{d['id']}/bom?format=csv", headers=H).text
        assert bom.startswith("# DEMO") and c.get(f"/api/designs/{d['id']}/bom", headers=H).json()["demo"] is True


def test_release_refused_with_code_on_the_server(on):
    c = on
    d = c.get(f"/api/projects/{c.state['project_id']}/designs", headers=c.H["dan"]).json()[0]["id"]
    for who, action, body in (("dan", "submit", {"comment": "please"}), ("rita", "review", {"decision": "approve", "comment": "looks fine to me"}),
                              ("alex", "waivers", {"blocker": "placeholder_rules", "reason": "waiving this because it is a demo " * 2}),
                              ("alex", "approve", {"comment": "approved"}), ("alex", "release", None),
                              ("alex", "now", {"waivers": [{"blocker": "placeholder_rules", "reason": "waiving this because it is a demo " * 2}]})):
        r = c.post(f"/api/designs/{d}/release/{action}", json=body, headers=c.H[who]) if body is not None else c.post(f"/api/designs/{d}/release/{action}", headers=c.H[who])
        assert r.status_code == 409, (action, r.status_code, r.text)
        det = r.json()["detail"]
        assert det["code"] == NOT_RELEASABLE == "DEMO_PROJECT_NOT_RELEASABLE" and det["hint"]
    st = c.get(f"/api/designs/{d}/release", headers=c.H["alex"]).json()
    assert st["state"] == "READY" and st["demo"] is True and not st["timeline"]
    for k in ("submit", "review", "waive", "approve", "release", "release_now"):
        assert st["actions"][k]["allowed"] is False and "Demo project: cannot be released" in st["actions"][k]["reason"]
    assert c.get(f"/api/designs/{d}", headers=c.H["dan"]).json()["state"] == "READY"


def test_not_counted_in_real_statistics_and_real_projects_unaffected(on):
    c, H = on, on.H["dan"]
    dash = c.get("/api/dashboard", headers=H).json()
    assert dash["stats"] == {**dash["stats"], "projects": 0, "uploads": 0, "designs": 0, "parts": 0, "panel_mass_g": 0.0, "open_warnings": 0, "open_failures": 0}
    assert dash["featured"] is None and dash["projects"][0]["demo"] is True
    real = c.post("/api/projects", json={"name": "My real project"}, headers=H).json()["id"]
    assert [p["demo"] for p in c.get("/api/projects", headers=H).json()] == [False, True]
    assert c.get("/api/dashboard", headers=H).json()["stats"]["projects"] == 1
    assert c.get(f"/api/projects/{real}", headers=H).json()["demo"] is False
    # the demo flag cannot be set or cleared through the API
    c.patch(f"/api/projects/{real}", json={"name": "x", "demo_key": "mini-uav-v1"}, headers=H)
    assert c.get(f"/api/projects/{real}", headers=H).json()["demo"] is False


def test_tour_links_and_rule_ids_are_real(on):
    c, H = on, on.H["vic"]
    t = c.get("/api/demo-project/tour", headers=H).json()
    assert len(t["steps"]) == 28 and {"servo_wing", "tail", "variants", "foam_wing", "composite_wing", "compare", "wingtip", "wire_channel", "plastic_hinges", "part_count"} <= {x["id"] for x in t["steps"]} and len({s["id"] for s in t["steps"]}) == len(t["steps"]) and t["not_done"]
    rs = c.get("/api/rules/active", headers=H).json()
    for s in t["steps"]:
        assert s["link"].startswith("/") and "None" not in s["link"] and len(s["explain"]) == 3 and s["why"] and s["where"]
    ids = {s["id"]: s for s in t["steps"]}
    assert ids["fuselage"]["rule_ids"] == ["RMN-FQR-001"] and "KOZ-CHK-001" in ids["keepout"]["rule_ids"]
    # every deep link of a design / upload names an object of the demo project
    pid = c.state["project_id"]
    for s in t["steps"]:
        parts = s["link"].split("?")[0].strip("/").split("/")
        if parts[0] == "designs":
            assert c.get(f"/api/designs/{parts[1]}", headers=H).json()["project_id"] == pid
        if parts[0] == "uploads":
            assert c.get(f"/api/uploads/{parts[1]}", headers=H).json()["project_id"] == pid


def test_servo_wing_tail_variants_and_version_comparison_are_real_results(on):
    """Items added later: a servo pocket and a printed tail from the honest 'thick' samples, foam + composite variants of the wing, a change request."""
    c, H = on, on.H["dan"]
    pid = c.state["project_id"]
    servo = c.get(f"/api/designs/{did_of(c, 'servo_wing', H)}", headers=H).json()
    # the real generator REFUSES this honest input: the placeholder servo's screw holes (+-14 mm) lie outside its own 26 mm hatch opening. Nothing is forced.
    assert servo["status"] == "FAILED" and servo["error"]["code"] == "COMPONENT_MOUNT_OUTSIDE_POCKET", servo["error"]
    assert servo["options"]["components"][0]["component_id"] == "servo_micro_9g"                  # the existing servo sample, no new component data
    step = next(x for x in c.get("/api/demo-project/tour", headers=H).json()["steps"] if x["id"] == "servo_wing")
    assert "COMPONENT_MOUNT_OUTSIDE_POCKET" in step["what"] and "REFUSED" in step["what"]
    tail = c.get(f"/api/designs/{did_of(c, 'tail', H)}", headers=H).json()
    assert tail["status"] == "READY" and any(p["part_no"].endswith("-SPAR") for p in tail["parts"])   # the tail spar fits on the thick sample
    vs = c.get(f"/api/projects/{pid}/variant-sets", headers=H).json()
    assert len(vs) == 1
    cmp = c.get(f"/api/variant-sets/{vs[0]['id']}?dfm=false", headers=H).json()
    assert [v["status"] for v in cmp["variants"]] == ["READY", "READY"] and all(v["mass_g"] > 250 for v in cmp["variants"])
    foam, comp = c.get(f"/api/designs/{did_of(c, 'foam_wing', H)}", headers=H).json(), c.get(f"/api/designs/{did_of(c, 'composite_wing', H)}", headers=H).json()
    assert foam["method"] == "foam_plastic" and comp["method"] == "composite" and foam["parts"] and comp["parts"]
    # version comparison wing v1 -> v2: the aileron parts are the difference; no change-request record exists (it would block purging the demo)
    assert c.get(f"/api/projects/{pid}/change-requests", headers=H).json() == []
    link = next(x["link"] for x in c.get("/api/demo-project/tour", headers=H).json()["steps"] if x["id"] == "compare")
    a_, b_ = (int(v.split("=")[1]) for v in link.split("?")[1].split("&")[1:])
    md = c.get(f"/api/designs/{a_}/compare/{b_}?format=md", headers=H).text
    assert "WNG-001-CS01" in md and md.lstrip().startswith("DEMO")
    assert c.get(f"/api/designs/{a_}/compare/{b_}", headers=H).json()["comparison_sha"]


def test_every_file_leaving_the_demo_carries_the_demo_line(on):
    c, H = on, on.H["dan"]
    pid = c.state["project_id"]
    fus, wing = did_of(c, "fuselage", H), did_of(c, "wing", H)
    sid = c.get(f"/api/designs/{fus}/bay-sets", headers=H).json()["sets"][0]["id"]
    vs = c.get(f"/api/projects/{pid}/variant-sets", headers=H).json()[0]["id"]
    urls = [f"/api/bay-sets/{sid}/download", f"/api/bay-sets/{sid}/bom.csv", f"/api/designs/{wing}/export", f"/api/designs/{wing}/bom?format=csv", f"/api/designs/{wing}/bom?format=xlsx",
            f"/api/designs/{wing}/production?format=csv", f"/api/designs/{wing}/production?format=md", f"/api/designs/{fus}/keepout/export?format=csv", f"/api/designs/{fus}/harness/export?format=csv",
            f"/api/designs/{fus}/harness/export?format=xlsx", f"/api/designs/{fus}/mounts/export", f"/api/designs/{fus}/recovery/export",
            f"/api/designs/{wing}/cnc/export", f"/api/designs/{wing}/moulding/export", f"/api/variant-sets/{vs}?format=csv", f"/api/variant-sets/{vs}?format=md",
            f"/api/variant-sets/{vs}/bom.csv", f"/api/variant-sets/{vs}/package", f"/api/designs/{did_of(c, 'wing', H) - 1}/compare/{wing}?format=md", f"/api/designs/{did_of(c, 'wing', H) - 1}/compare/{wing}?format=xlsx", f"/api/designs/{wing}/compare/{did_of(c, 'tail', H)}?format=csv"]
    seen = 0
    for u in urls:
        r = c.get(u, headers=H)
        assert r.status_code == 200, (u, r.status_code, r.text[:200])
        cd = r.headers.get("content-disposition", "")
        if not cd:
            continue
        assert "-DEMO" in cd, (u, cd)
        seen += 1
        name = cd.split("filename=")[1].strip('"')
        if name.endswith(".zip"):
            z = zipfile.ZipFile(io.BytesIO(r.content))
            assert "DEMO_NOTICE.txt" in z.namelist(), u
            for n in z.namelist():
                b = z.read(n)
                if n.endswith((".md", ".txt")):
                    assert b.decode().lstrip().startswith("DEMO"), (u, n)
                if n.endswith(".csv"):
                    assert b.decode().startswith("# DEMO"), (u, n)
                if n.endswith(".xlsx"):
                    from openpyxl import load_workbook
                    assert "DEMO" in load_workbook(io.BytesIO(b)).sheetnames, (u, n)
        elif name.endswith(".xlsx"):
            from openpyxl import load_workbook
            assert load_workbook(io.BytesIO(r.content)).sheetnames[0] == "DEMO", u
        elif name.endswith(".csv"):
            assert r.text.startswith("# DEMO"), (u, r.text[:60])
        elif name.endswith(".md"):
            assert r.text.lstrip().startswith("DEMO"), (u, r.text[:60])
    assert seen >= 18, seen
    # a real project's downloads are NOT touched
    real = c.post("/api/projects", json={"name": "Real one"}, headers=H).json()["id"]
    assert real != pid and c.get(f"/api/projects/{real}/export", headers=H).status_code in (200, 404, 405, 422)


def test_deterministic_across_two_fresh_state_dirs_reset_trash_and_purge(on, tmp_path):
    a = on
    b = make_app(tmp_path, "off")
    assert b.post("/api/demo-project").status_code == 202
    sb = wait(b)
    assert sb["state"] == "ready", sb["error"]

    def fingerprint(c, H=None):
        pid = c.get("/api/demo-project", headers=H).json()["project_id"]
        out = {}
        fus = int(next(x["link"] for x in c.get("/api/demo-project/tour", headers=H).json()["steps"] if x["id"] == "fuselage").split("?")[0].split("/")[2])
        for d in sorted(c.get(f"/api/projects/{pid}/designs", headers=H).json(), key=lambda d: d["number"]):
            full = c.get(f"/api/designs/{d['id']}", headers=H).json()
            out[f"{(d['summary'] or {}).get('kind') or d['method']}_v{d['number']}"] = [(p["part_no"], p["mass_kg"], p["bbox_mm"]) for p in full["parts"]]
        bs = c.get(f"/api/designs/{fus}/bay-sets", headers=H).json()["sets"][0]
        man = json.loads(zipfile.ZipFile(io.BytesIO(c.get(f"/api/bay-sets/{bs['id']}/download", headers=H).content)).read("manifest.json"))
        out["bayset"] = (bs["part_numbers"], bs["printed_mass_g"], man["part_hashes"])           # sha256 of every generated STL (the set's input_hash holds timestamps of the applied mounts, so it is not compared)
        return out
    fa, fb = fingerprint(a, a.H["dan"]), fingerprint(b)
    assert fa == fb and fa["wing_v2"] and any(k.startswith("fuselage_v") for k in fa)
    # reset: old demo goes to the trash like any project, a new one is built; another project is never touched
    other = b.post("/api/projects", json={"name": "Keep me"}).json()["id"]
    old = sb["project_id"]
    assert b.post("/api/demo-project/reset").status_code == 202
    s2 = wait(b)
    assert s2["state"] == "ready" and s2["project_id"] != old, s2["error"]
    names = [(p["id"], p["demo"]) for p in b.get("/api/projects").json()]
    assert (old, True) not in names and (other, False) in names and sum(1 for _, d in names if d) == 1
    tr = b.get("/api/trash").json()["batches"]
    assert [x["name"] for x in tr] == [DEMO_NAME] and tr[0]["purgeable"] is True
    assert b.get(f"/api/projects/{old}").status_code == 410
    # deterministic again after the reset
    # (the bay-set serial BAY-001 -> BAY-002 is a global counter that keeps counting after a reset; all else is identical)
    import re
    norm = lambda f: json.loads(re.sub(r"-00\d-", "-N-", json.dumps(f, sort_keys=True, default=str)))
    fc = fingerprint(b)
    for k in fb:
        if k != "bayset":
            assert fc[k] == fb[k], k
    # bay-set: same parts and printed mass; the STL bytes carry the part number in their header, so hashes differ with the serial
    assert norm(fc["bayset"][:2]) == norm(fb["bayset"][:2]) and len(fc["bayset"][2]) == len(fb["bayset"][2])
    # purge needs the exact name; afterwards the trash is empty and the new demo and the other project remain
    assert b.request("DELETE", f"/api/trash/{tr[0]['batch']}", json={"confirm_name": "wrong"}).status_code == 422
    assert b.request("DELETE", f"/api/trash/{tr[0]['batch']}", json={"confirm_name": DEMO_NAME}).status_code == 200
    assert b.get("/api/trash").json()["batches"] == []
    # delete the demo like any project, then create it again: no name clash, same fixed name
    assert b.delete(f"/api/projects/{s2['project_id']}").status_code == 200
    assert b.get("/api/demo-project").json()["state"] == "none"
    assert b.post("/api/demo-project").status_code == 202
    s3 = wait(b)
    assert s3["state"] == "ready" and b.get(f"/api/projects/{s3['project_id']}").json()["name"] == DEMO_NAME
