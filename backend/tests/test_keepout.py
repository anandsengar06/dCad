"""Antenna / GPS keep-out (KOZ-*): geometry only. Hand-computed gaps and intrusions, classification, mirroring, separation, API, package hook."""
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.keepout import check as kc, export as kx
from dronecad.keepout.model import parse_input
from dronecad.rules import load_ruleset
from dronecad.rules.cr_common import CrRuleError

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def part(no, bbox, material="pla", comp=None, name=None):
    return {"part_no": no, "name": name or no, "kind": "component" if comp else "print_segment", "material_id": material, "bbox_mm": bbox, "component_id": comp}


def ant(i="gps1", kind="gps", c=(0, 0, 0), size=(20, 20, 20)):
    return {"id": i, "name": i, "kind": kind, "center_mm": list(c), "size_mm": list(size)}


def run(rs, antennas=(), sources=(), parts=(), pms=(), mirrored=lambda n: False, extra=None):
    inp = parse_input({"antennas": list(antennas), "sources": list(sources), **(extra or {})}, rs)
    return kc.build(inp, rs, parts=list(parts), point_masses=list(pms), mirrored=mirrored)


def test_gap_and_intrusion_by_hand_carbon_zone(rs):
    # GPS box +-10. Carbon part box x 60..100: gap = 60 - 10 = 50 > 40 (KOZ-DST-001 gps carbon) -> clear
    clear = run(rs, [ant()], parts=[part("P1", [60, -10, -10, 100, 10, 10], "cfrp_ud_prepreg")])
    assert clear["overlaps"] == [] and clear["checks_status"] == "PASS" and clear["status"] == "WARN"      # the always-WARN flags keep the overall result off PASS
    # box x 45..: gap 35 -> intrusion 5 mm, flagged under KOZ-CHK-001
    hit = run(rs, [ant()], parts=[part("P1", [45, -10, -10, 100, 10, 10], "cfrp_ud_prepreg")])
    o = hit["overlaps"][0]
    assert (o["gap_mm"], o["required_mm"], o["intrusion_mm"], o["source_kind"]) == (35.0, 40.0, 5.0, "carbon")
    f = [x for x in hit["findings"] if x["code"] == "KEEPOUT_OVERLAP"][0]
    assert f["rule_id"] == "KOZ-CHK-001" and f["status"] == "WARN"
    # exactly at the distance: no flag; 0.05 mm inside: below the 0.1 mm tolerance, no flag; 0.2 mm inside: flagged
    assert run(rs, [ant()], parts=[part("P", [50, -10, -10, 90, 10, 10], "cfrp_ud_prepreg")])["overlaps"] == []
    assert run(rs, [ant()], parts=[part("P", [49.95, -10, -10, 90, 10, 10], "cfrp_ud_prepreg")])["overlaps"] == []
    assert len(run(rs, [ant()], parts=[part("P", [49.8, -10, -10, 90, 10, 10], "cfrp_ud_prepreg")])["overlaps"]) == 1
    # a box overlapping the antenna: gap 0, intrusion = the full distance
    ov = run(rs, [ant()], parts=[part("P", [-5, -5, -5, 5, 5, 5], "cfrp_ud_prepreg")])["overlaps"][0]
    assert ov["gap_mm"] == 0.0 and ov["intrusion_mm"] == 40.0
    # the gap is the largest axis gap: diagonal box (y gap 30, z gap 45) -> 45
    d = run(rs, [ant()], parts=[part("P", [-10, 40, 55, 10, 60, 70], "cfrp_ud_prepreg")])["overlaps"]
    assert d == []                      # y gap 40-10=30, z gap 55-10=45: the largest axis gap 45 > 40, so clear


def test_distance_depends_on_antenna_and_source_kind(rs):
    # source 55 mm away (gap): battery distance for gps is 60 -> flagged (5 mm), metal 40 -> not; rf_link battery 40 -> not
    srcs = [{"id": "bat", "name": "Battery", "kind": "battery", "center_mm": [75, 0, 0], "size_mm": [40, 20, 20]},     # x 55..95: gap 55 - 10 = 45
            {"id": "mot", "name": "Motor", "kind": "motor", "center_mm": [105, 0, 0], "size_mm": [40, 20, 20]}]       # x 85..125: gap 75
    r = run(rs, [ant()], srcs)
    assert [(o["source"], o["required_mm"], o["gap_mm"], o["intrusion_mm"]) for o in r["overlaps"]] == [("bat", 60.0, 45.0, 15.0), ("mot", 80.0, 75.0, 5.0)]
    r = run(rs, [ant("rf", "rf_link")], srcs)
    assert [o["source"] for o in r["overlaps"]] == []                           # rf_link: battery 40 < 45, motor 50 < 75


def test_classification_carbon_metal_battery_component_and_mirror(rs):
    parts = [part("C", [50, -5, -5, 60, 5, 5], "cf_tube_pultruded"), part("M", [50, 20, -5, 60, 30, 5], "al_6061_t6"), part("PLA", [50, -40, -5, 60, -30, 5], "pla"),
             part("B", [40, -5, 20, 60, 5, 30], "component", comp="battery_4s_1500"), part("A", [-5, -5, -5, 5, 5, 5], "component", comp="antenna_whip"),
             part("S", [60, 60, 60, 70, 70, 70], "component", comp="servo_micro_9g")]
    r = run(rs, [], parts=parts)
    assert {s["id"]: s["kind"] for s in r["sources"]} == {"B": "battery", "C": "carbon", "M": "metal"}        # PLA, servo: not a source kind
    assert [a["id"] for a in r["antennas"]] == ["cmp_A"] and r["antennas"][0]["kind"] == "other" and r["antennas"][0]["origin"] == "installed component"
    assert r["zones"][0]["distances_mm"] == {"carbon": 25.0, "metal": 25.0, "battery": 30.0, "motor": 40.0, "esc": 30.0}
    # mirrored wing panel: the port copy is checked too
    r = run(rs, [ant("w", "gps", (0, -150, 0))], parts=[part("W", [0, 100, -5, 20, 200, 5], "cfrp_ud_prepreg")], mirrored=lambda n: n == "W")
    assert [s["id"] for s in r["sources"]] == ["W", "W/mirror"] and [o["source"] for o in r["overlaps"]] == ["W/mirror"]
    mirror = r["sources"][1]["box"]
    assert mirror == {"min": [0.0, -200.0, -5.0], "max": [20.0, -100.0, 5.0]}


def test_point_masses_need_a_kind_proposals_are_not_applied(rs):
    pm = [{"name": "Main LiPo pack", "center_mm": [60, 0, 0], "size_mm": [30, 20, 20]}]
    r = run(rs, [ant()], pms=pm)
    assert r["overlaps"] == [] and r["unclassified_point_masses"] == ["Main LiPo pack"] and "POINT_MASS_UNCLASSIFIED" in {f["code"] for f in r["findings"]}
    prop = kc.propose_kinds(["Main LiPo pack", "Left motor", "Foo"], rs)
    assert [(p["name"], p["proposed_kind"]) for p in prop] == [("Foo", None), ("Left motor", "motor"), ("Main LiPo pack", "battery")]
    r = run(rs, [ant()], pms=pm, extra={"point_mass_kinds": {"Main LiPo pack": "battery"}})        # box x 45..75: gap 35 < 60
    assert r["overlaps"][0]["intrusion_mm"] == 25.0 and r["overlaps"][0]["origin"] == "point mass"
    assert run(rs, [ant()], pms=pm, extra={"point_mass_kinds": {"Main LiPo pack": "ignore"}})["unclassified_point_masses"] == []


def test_antenna_separation_and_no_antenna_loud(rs):
    r = run(rs, [ant("a"), ant("b", "rf_link", (60, 0, 0))])                  # boxes +-10 and 50..70: gap 40 < 50
    s = r["separations"][0]
    assert (s["a"], s["b"], s["gap_mm"], s["required_mm"]) == ("a", "b", 40.0, 50.0)
    assert [f["rule_id"] for f in r["findings"] if f["code"] == "ANTENNA_TOO_CLOSE"] == ["KOZ-SEP-001"]
    assert run(rs, [ant("a"), ant("b", "rf_link", (70, 0, 0))])["separations"] == []        # gap 50: ok
    n = run(rs)
    assert "NO_ANTENNA" in {f["code"] for f in n["findings"]} and n["status"] == "WARN"


def test_input_refused_with_path_and_hint(rs):
    for raw in ({"antennas": [{**ant(), "kind": "wifi"}]}, {"antennas": [{**ant(), "size_mm": [0, 1, 1]}]}, {"antennas": [ant(), ant()]}, {"antennas": [{**ant(), "id": "Bad Id"}]},
                {"sources": [{**ant(), "kind": "gps"}]}, {"point_mass_kinds": {"x": "wood"}}, {"antennas": [{**ant(), "center_mm": [0, 0]}]}, {"zzz": 1}):
        with pytest.raises(CrRuleError) as e:
            parse_input(raw, rs)
        assert e.value.code == "KEEPOUT_INPUT_INVALID" and e.value.status == 422 and e.value.message


def test_flags_rule_ids_no_rf_and_deterministic(rs):
    kw = dict(antennas=[ant()], parts=[part("P1", [45, -10, -10, 100, 10, 10], "cfrp_ud_prepreg")])
    a, b = run(rs, **kw), run(rs, **kw)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) and kx.csv_text(a) == kx.csv_text(b)
    assert a["rf_analysis"] is False and "NO RF analysis" in a["disclaimer"] and a["signoff_required"]
    assert len(a["flags"]) == 4 and all(f["status"] in ("WARN", "INFO") and f["rule_id"].startswith("KOZ-FLG-") for f in a["flags"])
    assert all(f["rule_id"].startswith("KOZ-") for f in a["findings"])
    assert kx.markdown(a)[0] == kx.BEGIN and kx.markdown(a)[-1] == kx.END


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
        pr = Project(name="Koz"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                    confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id,
                   options={"point_masses": [{"name": "Main battery", "mass_g": 400, "x_mm": 100, "y_mm": 0, "z_mm": 0, "box_mm": [60, 30, 30]}]},
                   summary={"kind": "fuselage", "mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Spar", kind="spar_tube", material_id="cf_tube_pultruded", process="purchased", mass_kg=0.1, centroid_m=[0.3, 0, 0], bbox_mm=[40, -5, -5, 300, 5, 5]))
        s.commit()
        did = d.id
    return TestClient(app), did, app, st


def test_api_put_get_overlap_with_stored_point_mass_and_export(api):
    c, did, app, st = api
    g = c.get(f"/api/designs/{did}/keepout").json()
    assert "NO_ANTENNA" in {f["code"] for f in g["report"]["findings"]} and g["presets"]["proposals"][0]["proposed_kind"] == "battery"
    body = {"updated_by": "t", "keepout": {"antennas": [ant("gps1", "gps", (0, 0, 0), (20, 20, 20))], "point_mass_kinds": {"Main battery": "battery"}}}
    r = c.put(f"/api/designs/{did}/keepout", json=body)
    assert r.status_code == 200, r.text
    rep = r.json()["report"]
    ovs = {o["source"]: o for o in rep["overlaps"]}
    assert ovs["FUS-001-S01"]["gap_mm"] == 30.0 and ovs["FUS-001-S01"]["intrusion_mm"] == 10.0          # spar x 40..300, antenna to x 10: gap 30 < 40
    assert "pm_Main battery" not in ovs and "pm_Main battery" in {x["id"] for x in rep["sources"]}      # battery box x 70..130: gap 60 = the 60 mm distance, clear
    assert c.get(f"/api/designs/{did}/keepout/export?format=csv").text.startswith("# Geometry check only")
    assert c.get(f"/api/designs/{did}/keepout/export?format=md").text.startswith(kx.BEGIN)
    assert c.get(f"/api/designs/{did}/keepout/export?format=xlsx").status_code == 422
    bad = c.put(f"/api/designs/{did}/keepout", json={"updated_by": "t", "keepout": {"antennas": [{"id": "x"}]}})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "KEEPOUT_INPUT_INVALID"


def test_package_hook_record_and_freeze(api, tmp_path):
    c, did, app, st = api
    from dronecad.app.db import Design
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "design_document.md").write_text("# Doc\n")
    (pkg / "findings.csv").write_text("status,check,rule_id,rule_version,part_no,location_mm,message,suggested_fix\n")
    (pkg / "manifest.json").write_text(json.dumps({"files": {}}))
    before = {p.name: p.read_bytes() for p in pkg.iterdir()}
    with app.state.sm() as s:
        d = s.get(Design, did)
        app.state.keepout_package(s, d, pkg)
        assert {p.name: p.read_bytes() for p in pkg.iterdir()} == before and app.state.keepout_record(s, d) is None
    c.put(f"/api/designs/{did}/keepout", json={"updated_by": "t", "keepout": {"antennas": [ant()]}})
    with app.state.sm() as s:
        d = s.get(Design, did)
        app.state.keepout_package(s, d, pkg)
        one = {p.name: p.read_bytes() for p in pkg.iterdir()}
        app.state.keepout_package(s, d, pkg)
        assert one == {p.name: p.read_bytes() for p in pkg.iterdir()}
        assert one["design_document.md"].count(b"KEEPOUT-BEGIN") == 1 and b"keepout.KEEPOUT_OVERLAP" in one["findings.csv"] and "keepout.json" in one
        rec = app.state.keepout_record(s, d)
        assert rec["rf_analysis"] is False and rec["overlaps"] == 1 and rec["signoff_required"]
        s.get(Design, did).state = "RELEASED"
        s.commit()
    r = c.put(f"/api/designs/{did}/keepout", json={"updated_by": "t", "keepout": {}})
    assert r.status_code == 409 and "DESIGN_FROZEN" in r.json()["detail"]
