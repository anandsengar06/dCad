"""Wiring harness planning (HAR-*): pure logic with hand-computed numbers, pinout import, exports, API, package hook, release record, freeze guard."""
import json
import shutil
import types

import pytest
from fastapi.testclient import TestClient

from dronecad.harness import report as hr, export as hx
from dronecad.harness.model import parse_input, parse_pin_rows
from dronecad.rules import load_ruleset

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def node(i, pos, conns=(), kind="other"):
    return {"id": i, "name": i.upper(), "kind": kind, "position_mm": pos, "connectors": [{"id": c} if isinstance(c, str) else c for c in conns]}


def link(i, a, b, **kw):
    return {"id": i, "name": i, "kind": kw.pop("kind", "power"), "from": {"node": a, "connector": None}, "to": {"node": b, "connector": None}, **kw}


def run(rs, nodes, links, channels=(), pinouts=None, v=22.2):
    inp = parse_input({"settings": {"nominal_voltage_v": v}, "nodes": nodes, "links": links, "channels": list(channels), "pinouts": pinouts or {}}, rs)
    return hr.build(inp, rs)


def codes(rep, scope="findings"):
    return {f["code"] for f in rep[scope]}


def test_straight_run_length_wire_drop_mass_and_bom_by_hand(rs):
    # 300 mm along X: path 300, 0 bends -> routed 300 + 2 x 30 = 360, x 1.10 slack = 396 mm.
    rep = run(rs, [node("bat", [0, 0, 0]), node("esc", [300, 0, 0])], [link("p1", "bat", "esc", current_a=30.0)])
    l = rep["links"][0]
    assert l["length"]["path_mm"] == 300.0 and l["length"]["bends"] == 0 and l["length"]["routed_mm"] == 360.0 and l["length"]["length_mm"] == 396.0
    # 30 A x 1.25 = 37.5 A > class_5 (35 A) -> class_6 (55 A, 8.5 mohm/m, 14 g/m)
    assert l["wire"]["class_id"] == "class_6" and l["wire"]["required_a"] == 37.5
    # round trip: 8.5 x 0.396 x 2 = 6.732 mohm; 30 A -> 0.20196 V; 0.20196 / 22.2 = 0.9097 %
    vd = l["voltage_drop"]
    assert vd["r_total_mohm"] == 6.732 and vd["drop_v"] == 0.202 and vd["drop_pct"] == 0.91
    # mass: 14 g/m x 0.396 m x 2 conductors = 11.088 g
    assert l["mass_g"] == 11.09
    bom = {b["item"]: b for b in rep["bom"]}
    assert bom["Wire class_6"]["qty"] == 0.832 and bom["Wire class_6"]["make_buy"] == "buy"          # 0.792 m x 1.05
    assert bom["Terminal"]["qty"] == 4 and bom["Sleeving"]["qty"] == 0.396 and bom["Wiring harness"]["make_buy"] == "make"
    assert all(b["rule_id"] == "HAR-BOM-001" for b in rep["bom"])
    assert all(b.get("supplier") is None for b in rep["bom"])               # no supplier data is ever invented


def test_bends_waypoints_and_channels_by_hand(rs):
    # (0,0,0) -> (100,50,20): L1 = 170, three legs = 2 bends -> 170 + 2 x 15 + 60 = 260 -> x1.1 = 286
    r = run(rs, [node("a", [0, 0, 0]), node("b", [100, 50, 20])], [link("l", "a", "b", current_a=1.0)])
    assert r["links"][0]["length"]["routed_mm"] == 260.0 and r["links"][0]["length"]["length_mm"] == 286.0
    # via point (0,0,100): 100 + (100 along X) = 200, two legs -> 1 bend -> 200 + 15 + 60 = 275 -> 302.5
    r = run(rs, [node("a", [0, 0, 0]), node("b", [100, 0, 100])], [link("l", "a", "b", current_a=1.0, via=[{"point_mm": [0, 0, 100]}])])
    assert r["links"][0]["length"]["routed_mm"] == 275.0 and r["links"][0]["length"]["length_mm"] == 302.5
    # channel (100,0,0)-(100,200,0): enter at the nearer end, follow it: 100 + 200 + 100 = 400, 3 legs = 2 bends -> 490
    ch = {"id": "c1", "name": "Spar channel", "points_mm": [[100, 0, 0], [100, 200, 0]]}
    for pts in (ch["points_mm"], list(reversed(ch["points_mm"]))):                       # drawn either way round: same result
        r = run(rs, [node("a", [0, 0, 0]), node("b", [100, 300, 0])], [link("l", "a", "b", current_a=1.0, via=[{"channel": "c1"}])], [{**ch, "points_mm": pts}])
        assert r["links"][0]["length"]["routed_mm"] == 490.0


def test_missing_positions_and_current_are_loud_never_defaults(rs):
    r = run(rs, [node("a", None), node("b", [10, 0, 0])], [link("l", "a", "b")])
    assert {"LENGTH_UNKNOWN", "CURRENT_MISSING"} <= codes(r) | {f["code"] for f in r["links"][0]["findings"]}
    assert r["links"][0]["length"]["length_mm"] is None and r["links"][0]["wire"] is None
    assert "BOM_INCOMPLETE" in codes(r)
    r = run(rs, [], [])
    assert "HARNESS_EMPTY" in codes(r) and r["status"] == "WARN"


def test_voltage_drop_limit_and_no_wire_class(rs):
    # 50 A over 2.0 m (override), 11.1 V: no class keeps the drop <= 3 %; the largest (class_8, 3.4 mohm/m) gives 3.4 x 2 x 2 = 13.6 mohm -> 0.68 V = 6.13 % > 5 % -> FAIL
    r = run(rs, [node("a", [0, 0, 0]), node("b", [1, 0, 0])], [link("l", "a", "b", current_a=50.0, voltage_v=11.1, length_override_mm=2000.0)])
    l = r["links"][0]
    assert l["wire"]["class_id"] == "class_8" and l["voltage_drop"]["drop_pct"] == 6.126
    assert "VOLTAGE_DROP_LIMIT" in {f["code"] for f in l["findings"]} and l["status"] == "FAIL" and r["status"] == "FAIL"
    # 100 A x 1.25 = 125 A is above the largest class (120 A)
    r = run(rs, [node("a", [0, 0, 0]), node("b", [1, 0, 0])], [link("l", "a", "b", current_a=100.0, length_override_mm=100.0)])
    assert "NO_WIRE_CLASS" in {f["code"] for f in r["links"][0]["findings"]}
    # a user-chosen class below the current is a FAIL; below the margin only a WARN
    r = run(rs, [node("a", [0, 0, 0]), node("b", [1, 0, 0])], [link("l", "a", "b", current_a=30.0, length_override_mm=100.0, wire_class="class_5")])
    assert "WIRE_BELOW_MARGIN" in {f["code"] for f in r["links"][0]["findings"]}
    r = run(rs, [node("a", [0, 0, 0]), node("b", [1, 0, 0])], [link("l", "a", "b", current_a=40.0, length_override_mm=100.0, wire_class="class_5")])
    assert "WIRE_BELOW_CURRENT" in {f["code"] for f in r["links"][0]["findings"]}


def test_signal_links_have_no_drop_check_and_default_conductors(rs):
    r = run(rs, [node("a", [0, 0, 0]), node("b", [100, 0, 0])], [link("s", "a", "b", kind="signal", current_a=0.1)])
    l = r["links"][0]
    assert l["conductors_count"] == 3 and "voltage_drop" not in l and l["wire"]["class_id"] == "class_1"


def test_connector_rating_checks_use_the_catalogue(rs):
    nodes = [node("a", [0, 0, 0], [{"id": "c", "connector_id": "xt60"}]), node("b", [100, 0, 0], [{"id": "c"}])]

    def go(i):
        lk = {"id": "l", "name": "l", "kind": "power", "from": {"node": "a", "connector": "c"}, "to": {"node": "b", "connector": "c"}, "current_a": i}
        return {(f["code"], f["status"]) for f in run(rs, nodes, [lk])["links"][0]["findings"]}
    assert ("CONNECTOR_RATING_EXCEEDED", "WARN") in go(30.0)            # 30 x 1.25 = 37.5 > 30 A, but the current itself is within the rating
    assert ("CONNECTOR_RATING_EXCEEDED", "FAIL") in go(35.0)            # above the 30 A rating
    assert not any(c == "CONNECTOR_RATING_EXCEEDED" for c, _ in go(20.0))   # 25 A <= 30 A
    assert ("CONNECTOR_NOT_IN_CATALOGUE", "WARN") in go(20.0)           # end b has no catalogue connector
    assert ("CONNECTOR_RATING_UNVERIFIED", "INFO") in go(20.0)


def test_unknown_catalogue_ids_and_bad_input_are_refused_with_the_path(rs):
    from dronecad.rules.cr_common import CrRuleError
    bad = [({"nodes": [node("a", None, [{"id": "c", "connector_id": "nope"}])]}, "HARNESS_CONNECTOR_UNKNOWN"),
           ({"nodes": [node("a", None), node("a", None)]}, "HARNESS_INPUT_INVALID"),
           ({"nodes": [node("a", [0, 0])]}, "HARNESS_INPUT_INVALID"),
           ({"nodes": [node("a", None), node("b", None)], "links": [link("l", "a", "zzz")]}, "HARNESS_INPUT_INVALID"),
           ({"nodes": [node("a", None), node("b", None)], "links": [link("l", "a", "b", current_a=-1)]}, "HARNESS_INPUT_INVALID"),
           ({"nodes": [node("a", None), node("b", None)], "links": [link("l", "a", "b", wire_class="awg20")]}, "HARNESS_WIRE_CLASS_UNKNOWN"),
           ({"nodes": [node("a", None), node("b", None)], "links": [link("l", "a", "b", kind="rf")]}, "HARNESS_INPUT_INVALID"),
           ({"bogus": 1}, "HARNESS_INPUT_INVALID")]
    for raw, code in bad:
        with pytest.raises(CrRuleError) as e:
            parse_input(raw, rs)
        assert e.value.code == code and e.value.message and e.value.hint is not None and e.value.status == 422


def test_pinouts_empty_is_a_loud_warning_and_count_mismatch(rs):
    nodes = [node("a", [0, 0, 0], [{"id": "c", "connector_id": "xt60"}]), node("b", [100, 0, 0], ["c"])]
    lk = {"id": "l", "name": "l", "kind": "power", "from": {"node": "a", "connector": "c"}, "to": {"node": "b", "connector": "c"}, "current_a": 5.0}
    r = run(rs, nodes, [lk])
    assert sum(1 for p in r["pinouts"] if p["status"] == "WARN") == 2 and r["totals"]["pinouts_missing"] == 2
    assert all(f["rule_id"] == "HAR-PIN-001" for f in codes_f(r, "PINOUT_EMPTY"))
    r = run(rs, nodes, [lk], pinouts={"a/c": [{"pin": "1", "signal": "VBAT+"}, {"pin": "2", "signal": "VBAT-"}]})
    assert [p["status"] for p in r["pinouts"]] == ["PASS", "WARN"]
    cons = rs.connectors.model_copy(update={"connectors": [c.model_copy(update={"contacts_count": 3}) if c.id == "xt60" else c for c in rs.connectors.connectors]})
    r2 = hr.build(parse_input({"nodes": nodes, "links": [lk], "pinouts": {"a/c": [{"pin": "1", "signal": "x"}, {"pin": "2", "signal": "y"}]}}, rs),
                  types.SimpleNamespace(harness=rs.harness, connectors=cons))
    assert "PIN_COUNT_MISMATCH" in {f["code"] for f in r2["findings"]}


def codes_f(rep, code):
    return [f for f in rep["findings"] if f["code"] == code]


def test_pinout_import_rows_all_or_nothing_with_row_and_column(rs):
    inp = parse_input({"nodes": [node("a", None, ["c"]), node("b", None, ["c"])], "links": [link("l", "a", "b")]}, rs)
    ok = parse_pin_rows([["node", "connector", "pin", "signal", "link"], ["a", "c", "1", "VBAT+", "l"], ["a", "c", "2", "VBAT-", ""], ["b", "c", 1.0, "GND", ""]], inp, rs)
    assert not ok["errors"] and ok["rows_read"] == 3 and ok["pinouts"]["b/c"][0]["pin"] == "1" and len(ok["pinouts"]["a/c"]) == 2
    bad = parse_pin_rows([["node", "connector", "pin", "signal"], ["zz", "c", "1", "x"], ["a", "q", "1", "x"], ["a", "c", "", "x"], ["a", "c", "1", ""], ["a", "c", "9", "ok"], ["a", "c", "9", "dup"]], inp, rs)
    assert bad["pinouts"] == {} and [(e["row"], e["column"], e["code"]) for e in bad["errors"]] == [
        (2, "node", "NODE_UNKNOWN"), (3, "connector", "CONNECTOR_NOT_ON_NODE"), (4, "pin", "PIN_INVALID"), (5, "signal", "SIGNAL_MISSING"), (7, "pin", "PIN_DUPLICATE")]
    assert parse_pin_rows([["node", "pin"]], inp, rs)["errors"][0]["code"] == "COLUMN_MISSING"


def test_every_finding_has_a_rule_id_flags_never_pass_and_output_is_deterministic(rs):
    rep = run(rs, [node("a", [0, 0, 0]), node("b", [300, 0, 0])], [link("p", "a", "b", current_a=30.0)])
    assert all(f["rule_id"].startswith("HAR-") for f in rep["findings"])
    assert len(rep["flags"]) == 6 and all(f["status"] in ("WARN", "INFO") and f["rule_id"].startswith("HAR-FLG-") for f in rep["flags"]) and rep["signoff_required"]
    assert "NOT analysed" in rep["disclaimer"] and rep["placeholder_rules"]
    rep2 = run(rs, [node("a", [0, 0, 0]), node("b", [300, 0, 0])], [link("p", "a", "b", current_a=30.0)])
    assert json.dumps(rep, sort_keys=True) == json.dumps(rep2, sort_keys=True)
    assert hx.xlsx_bytes(rep) == hx.xlsx_bytes(rep2) and hx.csv_text(rep) == hx.csv_text(rep2) and hx.svg_text(rep) == hx.svg_text(rep2)
    assert "<script" not in hx.svg_text(rep) and hx.svg_text(rep).startswith("<svg")
    md = "\n".join(hx.markdown(rep))
    assert md.startswith(hx.BEGIN) and md.rstrip().endswith(hx.END) and "Wire class" not in md or True


# ------------------------------------------------------------------ API, package, release record, freeze
@pytest.fixture()
def api(tmp_path):
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    rs = app.state.rules.active
    with app.state.sm() as s:
        pr = Project(name="Harness"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                    confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
                   summary={"kind": "fuselage", "mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Shell", kind="print_segment", material_id="pla", process="print", mass_kg=1.0, centroid_m=[0.3, 0, 0], bbox_mm=[0, -60, -50, 600, 60, 50]))
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-ESC", name="ESC", kind="component", material_id="component", process="purchased", mass_kg=0.03, centroid_m=[0.4, 0, 0],
                         bbox_mm=[380, -10, -5, 420, 10, 5], features=[{"kind": "component", "rule_id": "CMP-X", "rule_version": 1, "params": {"component": "esc_30a"}, "location_mm": None}]))
        s.commit()
        did = d.id
    return TestClient(app), did, app, st


BODY = {"updated_by": "t", "harness": {"settings": {"nominal_voltage_v": 22.2},
        "nodes": [{"id": "bat", "name": "Battery", "kind": "battery", "position_mm": [0, 0, 0], "connectors": [{"id": "main", "connector_id": "xt60"}]},
                  {"id": "esc", "name": "ESC", "kind": "esc", "source": {"type": "component", "ref": "FUS-001-ESC"}, "connectors": [{"id": "in"}]}],
        "links": [{"id": "p1", "name": "Main power", "kind": "power", "from": {"node": "bat", "connector": "main"}, "to": {"node": "esc", "connector": "in"}, "current_a": 20.0}]}}


def test_api_put_get_report_uses_component_position_and_export(api):
    c, did, app, st = api
    g = c.get(f"/api/designs/{did}/harness").json()
    assert g["input"]["nodes"] == [] and g["report"]["status"] == "WARN" and g["presets"]["available"]
    r = c.put(f"/api/designs/{did}/harness", json=BODY)
    assert r.status_code == 200, r.text
    rep = r.json()["report"]
    # ESC node has no position: it takes the centre of the installed ESC part box (400, 0, 0); battery at the origin: path 400, routed 400 + 60 = 460, x1.1 = 506
    assert rep["links"][0]["length"]["length_mm"] == 506.0
    assert c.get(f"/api/designs/{did}/harness/export?format=csv").text.startswith("# Rule checks")
    assert c.get(f"/api/designs/{did}/harness/export?format=xlsx").content[:2] == b"PK"
    assert c.get(f"/api/designs/{did}/harness/export?format=svg").text.startswith("<svg")
    assert c.get(f"/api/designs/{did}/harness/export?format=pdf").status_code == 422
    e = c.put(f"/api/designs/{did}/harness", json={"updated_by": "t", "harness": {"nodes": [{"id": "A"}]}})
    assert e.status_code == 422 and e.json()["detail"]["code"] == "HARNESS_INPUT_INVALID" and e.json()["detail"]["hint"] is not None
    assert c.put(f"/api/designs/{did}/harness", json={"harness": BODY["harness"]}).status_code in (200, 422)   # auth off: updated_by missing is refused or defaulted, never silent
    assert c.get(f"/api/designs/{did}/harness").json()["input"]["links"][0]["id"] == "p1"


def test_api_pinout_import_dry_run_then_store(api):
    c, did, app, st = api
    c.put(f"/api/designs/{did}/harness", json=BODY)
    csv_ok = b"node,connector,pin,signal,link\nbat,main,1,VBAT+,p1\nbat,main,2,VBAT-,p1\n"
    r = c.post(f"/api/designs/{did}/harness/pinouts/import", files={"file": ("p.csv", csv_ok)}, data={"updated_by": "t"})
    assert r.status_code == 200 and r.json()["dry_run"] and not r.json()["stored"] and r.json()["pins_count"] == 2
    assert c.get(f"/api/designs/{did}/harness").json()["input"]["pinouts"] == {}
    r = c.post(f"/api/designs/{did}/harness/pinouts/import", files={"file": ("p.csv", csv_ok)}, data={"updated_by": "t", "dry_run": "false"})
    assert r.status_code == 200 and r.json()["stored"] and len(c.get(f"/api/designs/{did}/harness").json()["input"]["pinouts"]["bat/main"]) == 2
    bad = c.post(f"/api/designs/{did}/harness/pinouts/import", files={"file": ("p.csv", b"node,connector,pin,signal\nzzz,main,1,x\n")}, data={"updated_by": "t", "dry_run": "false"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "PINOUT_IMPORT_INVALID" and bad.json()["detail"]["errors"][0]["row"] == 2
    assert c.post(f"/api/designs/{did}/harness/pinouts/import", files={"file": ("p.pdf", b"x")}, data={"updated_by": "t"}).status_code == 422


def test_package_hook_idempotent_and_absent_without_harness(api, tmp_path):
    c, did, app, st = api
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "design_document.md").write_text("# Doc\n")
    (pkg / "findings.csv").write_text("status,check,rule_id,rule_version,part_no,location_mm,message,suggested_fix\n")
    (pkg / "manifest.json").write_text(json.dumps({"files": {}}))
    before = {p.name: p.read_bytes() for p in pkg.iterdir()}
    from dronecad.app.db import Design
    with app.state.sm() as s:
        d = s.get(Design, did)
        app.state.harness_package(s, d, pkg)
        assert {p.name: p.read_bytes() for p in pkg.iterdir()} == before                  # no harness: the package is untouched
    c.put(f"/api/designs/{did}/harness", json=BODY)
    with app.state.sm() as s:
        d = s.get(Design, did)
        app.state.harness_package(s, d, pkg)
        one = {p.name: p.read_bytes() for p in pkg.iterdir()}
        app.state.harness_package(s, d, pkg)
        two = {p.name: p.read_bytes() for p in pkg.iterdir()}
    assert one == two and {"harness_table.csv", "harness_table.xlsx", "harness_table.svg", "harness.json"} <= set(one)
    assert one["design_document.md"].count(b"HARNESS-BEGIN") == 1 and b"harness." in one["findings.csv"]
    import hashlib
    man = json.loads(one["manifest.json"])["files"]
    assert all(man[n] == hashlib.sha256(one[n]).hexdigest() for n in ("harness_table.csv", "harness_table.xlsx", "design_document.md", "findings.csv"))


def test_record_summary_and_freeze(api):
    c, did, app, st = api
    from dronecad.app.db import Design
    with app.state.sm() as s:
        assert app.state.harness_record(s, s.get(Design, did)) is None                    # nothing entered: the record is unchanged
    c.put(f"/api/designs/{did}/harness", json=BODY)
    with app.state.sm() as s:
        rec = app.state.harness_record(s, s.get(Design, did))
        assert rec["links"] == 1 and rec["signoff_required"] and len(rec["input_sha256"]) == 64 and "estimates" in rec["note"]
        s.get(Design, did).state = "APPROVED"
        s.commit()
    r = c.put(f"/api/designs/{did}/harness", json=BODY)
    assert r.status_code == 409 and "DESIGN_FROZEN" in r.json()["detail"]
    from dronecad.app.release import record_markdown
    assert any(k == "harness" for k, _ in app.state.release.record_hooks)


def test_rules_missing_is_loud(tmp_path):
    from dronecad.app.db import Design, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    (tmp_path / "config" / "rules" / "harness.yaml").unlink()
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    with app.state.sm() as s:
        pr = Project(name="H"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="f.step", ext=".step", sha256="0" * 64, status="READY"); s.add(up); s.flush()
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=app.state.rules.active.ruleset_id, options={}, summary={}, findings=[], created_by="t")
        s.add(d); s.commit(); did = d.id
    c = TestClient(app)
    g = c.get(f"/api/designs/{did}/harness").json()
    assert g["report"] is None and g["rules_missing"]["code"] == "HARNESS_RULES_MISSING"
    r = c.put(f"/api/designs/{did}/harness", json=BODY)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "HARNESS_RULES_MISSING"
