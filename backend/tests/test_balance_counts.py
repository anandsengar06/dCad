"""Every pass / review / fail count and design status includes the balance (CG) findings the release gate blocks on (BAL-CG-001 ...),
computed once on the server (balance_service.balance_check / check_counts), so the dashboard, project tree, design list, variant
comparison and change-request comparison agree with the design page. A balance check that cannot run is reported as
'not_checked' with its code, never as zero findings. Fabricated designs (no CAD build)."""
import shutil

import pytest
from fastapi.testclient import TestClient

from conftest import CONFIG

WING = {"analysis": {"part_class": "wing", "unit_scale": 1.0, "flags": [],
                     "params": {"semispan_mm": 800.0, "root_chord_mm": 200.0, "tip_chord_mm": 200.0, "le_sweep_deg": 0.0}}}
CONFIRM = {"part_class": "wing", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t", "confirmed_at": "2026-12-01T00:00:00+00:00"}
DFIND = [{"check": "x", "status": "PASS", "message": "ok", "rule_id": "R-1"}, {"check": "y", "status": "WARN", "message": "w", "rule_id": "R-2"}]
AFT_BATTERY = [{"name": "Battery", "mass_g": 1000, "x_mm": 130, "y_mm": 0, "z_mm": 0}]      # CG far aft of 25-35 % MAC: BAL-CG-001 FAIL


def add_design(s, rs, pid, uid, number, *, point_masses=None, findings=DFIND):
    from dronecad.app.db import Design, DesignPart
    d = Design(project_id=pid, upload_id=uid, number=number, method="print", status="READY", ruleset_id=rs.ruleset_id,
               options={"point_masses": point_masses} if point_masses else {},
               summary={"kind": "wing", "mirror_factor": 2, "panel_mass_kg": 1.0, "segments": 1,
                        "findings": {k: sum(1 for f in findings if f["status"] == k) for k in ("PASS", "WARN", "FAIL")}},
               findings=list(findings), created_by="t")
    s.add(d); s.flush()
    s.add(DesignPart(design_id=d.id, part_no="WNG-001-S01", name="Segment 1", kind="print_segment", material_id="pla", process="print",
                     mass_kg=0.5, centroid_m=[0.05, 0.2, 0.0], bbox_mm=[0, 0, -10, 200, 400, 10]))
    return d


@pytest.fixture()
def env(tmp_path):
    from dronecad.app.db import Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    rs = app.state.rules.active
    with app.state.sm() as s:
        master = Project(name="Aircraft", kind="master"); s.add(master); s.flush()
        pr = Project(name="Wing", parent_id=master.id); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="0" * 64, status="READY", ingest=WING, confirm=CONFIRM)
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        d1 = add_design(s, rs, pr.id, up.id, 1)                                   # balanced: design checks 1 PASS / 1 WARN, balance all PASS
        d2 = add_design(s, rs, pr.id, up.id, 2, point_masses=AFT_BATTERY)        # latest: BAL-CG-001 FAIL
        # a second sub-project whose balance cannot be computed (invalid planform: root chord 0)
        bad = Project(name="Tail", parent_id=master.id); s.add(bad); s.flush()
        ub = Upload(project_id=bad.id, filename="t.step", ext=".step", sha256="1" * 64, status="READY",
                    ingest={"analysis": {**WING["analysis"], "params": {**WING["analysis"]["params"], "root_chord_mm": 0.0}}}, confirm=CONFIRM)
        s.add(ub); s.flush()
        s.add(Part(upload_id=ub.id, part_no="WNG-002", name="Tail", part_class="wing"))
        d3 = add_design(s, rs, bad.id, ub.id, 1)
        s.commit()
        ids = {"master": master.id, "pid": pr.id, "uid": up.id, "d1": d1.id, "d2": d2.id, "bad": bad.id, "d3": d3.id}
    return TestClient(app), app, ids


def page_counts(c, did):
    """What the design page shows (frontend findingCounts): stored findings + balance_check findings."""
    d = c.get(f"/api/designs/{did}").json()
    out = {k: 0 for k in ("PASS", "WARN", "FAIL")}
    for f in d["findings"] + (d["balance_check"] or {}).get("findings", []):
        out[f["status"]] += 1
    return d, out


def test_design_endpoint_counts_match_page_and_release_gate(env):
    c, _, ids = env
    d, want = page_counts(c, ids["d2"])
    fails = [f for f in d["balance_check"]["findings"] if f["status"] == "FAIL"]
    assert any(f["rule_id"] == "BAL-CG-001" for f in fails) and want["FAIL"] == len(fails) >= 1
    assert {k: d["checks"][k] for k in want} == want and d["checks"]["balance"] == "checked" and d["balance_check"]["code"] is None
    rel = c.get(f"/api/designs/{ids['d2']}/release").json()
    blk = next(b for b in rel["blockers"] if b["kind"] == "fail_findings")
    assert {i["rule_id"] for i in blk["items"]} >= {"BAL-CG-001"}


def test_dashboard_counts_include_balance(env):
    c, _, ids = env
    dash = c.get("/api/dashboard").json()
    row = next(p for p in dash["projects"] if p["id"] == ids["pid"])["latest_design"]
    _, want = page_counts(c, ids["d2"])
    assert row["id"] == ids["d2"] and row["fail"] == want["FAIL"] >= 1 and row["warn"] == want["WARN"]
    assert {k: row["checks"][k] for k in want} == want and row["checks"]["balance"] == "checked"
    _, want3 = page_counts(c, ids["d3"])
    assert dash["featured"]["design_id"] == ids["d3"]                                                  # newest READY design
    assert {k: dash["featured"]["checks"][k] for k in want3} == want3 and dash["featured"]["checks"]["balance"] == "not_checked"
    st = dash["stats"]
    assert st["open_failures"] == want["FAIL"] + want3["FAIL"] and st["open_warnings"] == want["WARN"] + want3["WARN"]
    assert st["checks_scope"] == "design + balance"
    assert st["balance_not_checked"] == [{"project_id": ids["bad"], "design_id": ids["d3"], "code": "WING_PLAN_INVALID"}]
    # deterministic: the same request gives the same numbers
    assert c.get("/api/dashboard").json()["stats"] == st


def test_balance_not_checked_is_explicit_not_zero(env):
    c, _, ids = env
    d = c.get(f"/api/designs/{ids['d3']}").json()
    assert d["balance_check"]["error"] and d["balance_check"]["code"] == "WING_PLAN_INVALID" and d["balance_check"]["findings"] == []
    assert d["checks"] == {"PASS": 1, "WARN": 1, "FAIL": 0, "balance": "not_checked", "balance_code": "WING_PLAN_INVALID",
                           "balance_error": d["balance_check"]["error"]}
    row = next(p for p in c.get("/api/dashboard").json()["projects"] if p["id"] == ids["bad"])["latest_design"]
    assert row["checks"]["balance"] == "not_checked" and row["checks"]["balance_code"] == "WING_PLAN_INVALID"
    node = c.get(f"/api/projects/{ids['bad']}/tree").json()
    assert node["own"]["balance_not_checked"] == "WING_PLAN_INVALID" and node["total"]["balance_not_checked"] == 1


def test_project_tree_and_master_rollup_include_balance(env):
    c, _, ids = env
    _, want2 = page_counts(c, ids["d2"])
    _, want3 = page_counts(c, ids["d3"])
    wing = c.get(f"/api/projects/{ids['pid']}/tree").json()
    assert wing["design"]["id"] == ids["d2"] and wing["own"]["fail"] == want2["FAIL"] >= 1 and wing["own"]["warn"] == want2["WARN"]
    assert wing["design"]["checks"]["balance"] == "checked" and wing["own"]["balance_not_checked"] is None
    m = c.get(f"/api/projects/{ids['master']}/tree").json()
    assert m["total"]["fail"] == want2["FAIL"] + want3["FAIL"] and m["total"]["warn"] == want2["WARN"] + want3["WARN"]
    assert m["total"]["balance_not_checked"] == 1 and m["total"]["checks_scope"] == "design + balance"
    top = next(n for n in c.get("/api/master-tree").json() if n["id"] == ids["master"])
    assert top["total"] == m["total"]
    z = c.get(f"/api/projects/{ids['master']}/master-package")
    assert z.status_code == 200, z.text
    import io, zipfile
    readme = next(zipfile.ZipFile(io.BytesIO(z.content)).read(n).decode() for n in zipfile.ZipFile(io.BytesIO(z.content)).namelist() if n.endswith("README.txt"))
    assert f"Checks (design + balance): {m['total']['fail']} FAIL" in readme and "not an airworthiness certification" in readme


def test_project_design_list_counts_every_version(env):
    c, _, ids = env
    rows = {r["id"]: r for r in c.get(f"/api/projects/{ids['pid']}/designs").json()}
    for did in (ids["d1"], ids["d2"]):
        _, want = page_counts(c, did)
        assert {k: rows[did]["checks"][k] for k in want} == want
    assert rows[ids["d1"]]["checks"]["FAIL"] == 0 and rows[ids["d2"]]["checks"]["FAIL"] >= 1


def test_change_request_compare_includes_balance_findings(env):
    c, _, ids = env
    r = c.get(f"/api/designs/{ids['d1']}/compare/{ids['d2']}")
    assert r.status_code == 200, r.text
    F = r.json()["findings"]
    _, want1 = page_counts(c, ids["d1"])
    _, want2 = page_counts(c, ids["d2"])
    assert F["counts_a"] == want1 and F["counts_b"] == want2 and F["scope"] == "design + balance"
    assert F["balance_a"]["status"] == F["balance_b"]["status"] == "checked"
    assert any(f["rule_id"] == "BAL-CG-001" and f.get("status", f.get("status_b")) == "FAIL" for f in F["new"] + F["changed"])
    md = c.get(f"/api/designs/{ids['d1']}/compare/{ids['d2']}?format=md")
    assert md.status_code == 200 and "Checks per version (design + balance)" in md.text
    # deterministic: same comparison hash twice
    assert c.get(f"/api/designs/{ids['d1']}/compare/{ids['d2']}").json()["comparison_sha"] == r.json()["comparison_sha"]


def test_variant_comparison_counts_include_balance(tmp_path):
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)

    class Stub:
        jobs = []
        def enqueue(self, name, oid): self.jobs.append((name, oid))
    app.state.variants.runner = Stub()
    with app.state.sm() as s:
        pr = Project(name="V"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="a" * 64, status="READY", ingest=WING, confirm=CONFIRM)
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        s.commit()
        uid = up.id
    c = TestClient(app)
    r = c.post(f"/api/uploads/{uid}/variants", json={"variants": ["composite", "foam_plastic"], "created_by": "ana",
                                                    "shared_inputs": {"point_masses": AFT_BATTERY}})
    assert r.status_code == 201, r.text
    vs = r.json()
    with app.state.sm() as s:
        for x in vs["designs"]:
            d = s.get(Design, x["design_id"])
            d.status, d.ruleset_id, d.findings = "READY", app.state.rules.active.ruleset_id, list(DFIND)
            d.summary = {"kind": d.method, "mirror_factor": 2, "control_surfaces": []}
            s.add(DesignPart(design_id=d.id, part_no="WNG-001-SKU", name="Skin", kind="skin", material_id="gfrp_fabric_prepreg", process="composite",
                             qty=1, mass_kg=0.5, volume_m3=1e-4, centroid_m=[0.05, 0.2, 0.0], bbox_mm=[0, 0, -10, 200, 400, 10], features=[]))
        s.commit()
    cmp = c.get(f"/api/variant-sets/{vs['id']}?dfm=false").json()
    for row in cmp["variants"]:
        _, want = page_counts(c, row["design_id"])
        assert {k: row["findings"][k] for k in want} == want and row["findings"]["balance"] == "checked"
        assert row["findings"]["FAIL"] >= 1                                     # BAL-CG-001 of the aft battery
    pkg = c.get(f"/api/variant-sets/{vs['id']}/package?dfm=false")
    assert pkg.status_code == 200, pkg.text[:300]
    import io, zipfile
    zf = zipfile.ZipFile(io.BytesIO(pkg.content))
    csv_name = next(n for n in zf.namelist() if n.endswith("variant_matrix.csv"))
    head = zf.read(csv_name).decode().splitlines()
    assert head[0].endswith(",balance_check") and all(line.endswith(",checked") for line in head[1:])
    md = zf.read(next(n for n in zf.namelist() if n.endswith("variant_matrix.md"))).decode()
    assert "Checks PASS/WARN/FAIL (design + balance)" in md


def test_check_counts_unit():
    from dronecad.app.balance_service import check_counts
    df = [{"status": "PASS"}, {"status": "FAIL"}]
    assert check_counts(df, None) == {"PASS": 1, "WARN": 0, "FAIL": 1, "balance": "not_ready", "balance_code": None, "balance_error": None}
    bc = {"findings": [], "counts": {"PASS": 2, "WARN": 1, "FAIL": 1}, "error": None, "code": None}
    assert check_counts(df, bc)["FAIL"] == 2 and check_counts(df, bc)["PASS"] == 3 and check_counts(df, bc)["balance"] == "checked"
    nc = {"findings": [], "counts": {"PASS": 0, "WARN": 0, "FAIL": 0}, "error": "x", "code": "BALANCE_RULES_MISSING"}
    assert check_counts(df, nc)["balance"] == "not_checked" and check_counts(df, nc)["balance_code"] == "BALANCE_RULES_MISSING"
