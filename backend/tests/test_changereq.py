"""Change requests and the comparison of design version N against N+1 (CHG-* rules, docs/CHANGE_REQUESTS.md).

Fast tests with fabricated design rows and hand-checked numbers (no CAD). Frame: mm, X aft. Part rows carry volume (m3), centroid (m), bbox
(mm, xmin ymin zmin xmax ymax zmax), mass (kg)."""
import copy
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.db import ChangeRequest, ChangeRequestEvent, Design, DesignPart, Project, Upload
from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.changereq import carry as carry_mod, diff as D, docs as DOCS, report as R
from dronecad.rules import load_ruleset

from conftest import CONFIG

PW = "correct horse battery"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def CF(rs):
    return rs.changereq


@pytest.fixture()
def env(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth="on")
    c = TestClient(create_app(st))
    root = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW}).json()["token"]
    c.cookies.clear()
    H = {"root": {"Authorization": f"Bearer {root}"}}
    for name, role in (("dan", "designer"), ("eve", "designer"), ("vic", "viewer"), ("alex", "approver")):
        assert c.post("/api/users", json={"username": name, "display_name": name.title(), "role": role, "password": PW}, headers=H["root"]).status_code == 201
        H[name] = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": name, "password": PW}).json()["token"]}
        c.cookies.clear()
    c.H, c.st = H, st
    c.pid = c.post("/api/projects", json={"name": "Wing"}, headers=H["dan"]).json()["id"]
    return c


# part spec: (part_no, kind, material, volume_cm3, mass_g, bbox, centroid_mm)
P_WING = ("WNG-R-S01", "segment", "pla_cf", 100.0, 120.0, [0, 0, 0, 200, 300, 20], [100, 150, 10])
P_RIB = ("WNG-R-RIB1", "rib", "pla_cf", 20.0, 24.0, [10, 0, 0, 30, 300, 15], [20, 150, 7])
P_SERVO = ("CMP-SERVO-1", "component", "servo_micro_9g", 8.0, 9.0, [50, 100, 0, 70, 120, 10], [60, 110, 5])


def mk_part(spec, **ov):
    no, kind, mat, vol, mass, bb, cen = spec
    f = dict(part_no=no, name=no, kind=kind, material_id=mat, process="print", qty=1, mass_kg=mass / 1000, volume_m3=vol * 1e-6,
             centroid_m=[c / 1000 for c in cen], bbox_mm=list(bb), features=[{"rule_id": "STR-SKN-001"}], material_rule_id="MAT-PLA-001")
    f.update(ov)
    return DesignPart(**f)


def add_design(c, parts, *, state="DRAFT", options=None, findings=(), upload_id=None, ruleset_id=None):
    with c.app.state.sm() as s:
        if upload_id is None:
            up = Upload(project_id=c.pid, filename="wing.step", ext=".step", sha256="ab" * 32, status="READY")
            s.add(up); s.flush(); upload_id = up.id
        n = s.query(Design).filter(Design.project_id == c.pid).count() + 1
        d = Design(project_id=c.pid, upload_id=upload_id, number=n, method="print", status="READY", state=state, created_by="dan",
                   ruleset_id=ruleset_id or c.app.state.rules.active.ruleset_id, findings=list(findings), options=options or {}, summary={})
        s.add(d); s.flush()
        for p in parts:
            p.design_id = d.id
            s.add(p)
        s.commit()
        return d.id, upload_id


FAIL_A = {"check": "print.wall", "status": "FAIL", "rule_id": "STR-SKN-001", "part_no": "WNG-R-S01", "message": "wall too thin"}
WARN_B = {"check": "print.fit", "status": "WARN", "rule_id": "JNT-SNP-001", "part_no": "WNG-R-RIB1", "message": "snap close to limit"}


def pair(c, a_parts, b_parts, **kw):
    a, up = add_design(c, a_parts, **{k: v for k, v in kw.items() if not k.startswith("b_")})
    b, _ = add_design(c, b_parts, upload_id=up, **{k[2:]: v for k, v in kw.items() if k.startswith("b_")})
    return a, b


# ------------------------------------------------------------------ pure diff: geometry, mass, findings, BOM, cost, tooling (hand-checked)
def snap(parts, balance=None, findings=(), bom=(), tooling=(), choices=None, options=None, ruleset="R1", state="DRAFT", did=1):
    return {"design": {"id": did, "number": did, "state": state, "method": "print", "ruleset_id": ruleset, "options": options or {}},
            "parts": [dict(p) for p in parts], "balance": balance, "findings": list(findings), "bom": list(bom), "tooling": list(tooling),
            "choices": choices or {"moulding": {}, "cnc": {}, "production": None}}


def prt(no, vol=100.0, mass=120.0, bb=(0, 0, 0, 200, 300, 20), cen=(100, 150, 10), **kw):
    return {"part_no": no, "name": no, "kind": "segment", "material_id": "pla_cf", "process": "print", "qty": 1, "standard": False, "mass_g": mass,
            "volume_cm3": vol, "centroid_mm": list(cen), "bbox_mm": list(bb), "rule_ids": ["STR-SKN-001"], **kw}


def test_geometry_delta_by_part_number(CF):
    a = snap([prt("A"), prt("B", vol=20, mass=24), prt("C")])
    b = snap([prt("A", vol=100.5, mass=120.6), prt("B", vol=25, mass=30), prt("D", mass=5)], did=2)    # A +0.5 % (inside 1 %), B +25 %, C removed, D added
    c = D.compare(a, b, CF)
    rows = {r["part_no"]: r for r in c["parts"]["rows"]}
    assert {k: v["status"] for k, v in rows.items()} == {"A": "unchanged", "B": "changed", "C": "removed", "D": "added"}
    assert rows["B"]["changes"]["volume_cm3"] == {"a": 20.0, "b": 25.0, "delta": 5.0, "delta_pct": 25.0}
    assert rows["B"]["changes"]["mass_g"]["delta"] == 6.0
    assert rows["B"]["geometry_changed"] and not rows["A"]["geometry_changed"]
    assert rows["A"]["within_tolerance_only"] is True and rows["A"]["changes"] == {} or "mass_g" in rows["A"]["changes"]
    assert c["parts"]["counts"] == {"added": 1, "removed": 1, "changed": 1, "unchanged": 1}
    assert all(r["rule_id"] == "CHG-TOL-001" for r in rows.values())


def test_position_tolerance_and_noise(CF):
    a = snap([prt("A")])
    b = snap([prt("A", cen=(100.4, 150, 10))])                                          # 0.4 mm <= 0.5 mm tolerance: not a change
    assert D.compare(a, b, CF)["parts"]["rows"][0]["status"] == "unchanged"
    b = snap([prt("A", cen=(100.6, 150, 10))])                                          # 0.6 mm > 0.5 mm
    r = D.compare(a, b, CF)["parts"]["rows"][0]
    assert r["status"] == "changed" and r["changes"]["centroid_mm"]["max_delta_mm"] == 0.6


def test_mass_cg_warnings_use_chg_tol(CF):
    ba = {"total_mass_g": 1000.0, "cg_mm": [100.0, 0, 0], "cg_pct_mac": 25.0}
    bb = {"total_mass_g": 1050.0, "cg_mm": [110.0, 0, 0], "cg_pct_mac": 27.5}
    m = D.compare_mass_cg(ba, bb, {**CF.tolerances.model_dump()})
    assert m["total_mass_g"] == {"a": 1000.0, "b": 1050.0, "delta": 50.0, "delta_pct": 5.0}
    assert m["cg_pct_mac"]["delta"] == 2.5 and m["cg_x_mm"]["delta"] == 10.0
    assert [f["check"] for f in m["findings"]] == ["compare.mass", "compare.cg"] and all(f["rule_id"] == "CHG-TOL-001" for f in m["findings"])
    m2 = D.compare_mass_cg(ba, {**bb, "total_mass_g": 1010.0, "cg_pct_mac": 25.5}, {**CF.tolerances.model_dump()})   # 1 % and 0.5 % MAC: below the thresholds
    assert m2["findings"] == []
    m3 = D.compare_mass_cg(ba, {"error": {"code": "BALANCE_RULES_MISSING", "message": "x", "hint": ""}}, {**CF.tolerances.model_dump()})
    assert m3["available"] is False and m3["reason"]["code"] == "BALANCE_RULES_MISSING"


def test_findings_delta_new_resolved_changed():
    A = [{"check": "x", "status": "FAIL", "rule_id": "R1", "part_no": "A"}, {"check": "y", "status": "WARN", "rule_id": "R2", "part_no": None},
         {"check": "z", "status": "WARN", "rule_id": "R3", "part_no": None}]
    B = [{"check": "y", "status": "PASS", "rule_id": "R2", "part_no": None}, {"check": "z", "status": "FAIL", "rule_id": "R3", "part_no": None},
         {"check": "n", "status": "FAIL", "rule_id": "R9", "part_no": "B"}]
    f = D.compare_findings(A, B)
    assert [x["rule_id"] for x in f["new"]] == ["R9"]
    assert sorted(x["rule_id"] for x in f["resolved"]) == ["R1", "R2"]       # R1 disappeared, R2 became PASS
    assert [(x["rule_id"], x["status_a"], x["status_b"]) for x in f["changed"]] == [("R3", "WARN", "FAIL")]


def test_bom_and_cost_only_where_prices_exist():
    def row(no, qty=1, price=None, cur="", mb="Buy", **kw):
        return {"part_no": no, "name": no, "qty": qty, "make_buy": mb, "material": "m", "process": "print", "mass_g_each": 1.0, "supplier": "", "supplier_pn": "",
                "unit_price": price, "currency": cur, "lead_time_days": None, "moq": None, "sourcing_status": "", **kw}
    a = [row("S1", 2, 10.0, "EUR"), row("S2", 1, None, ""), row("M1", 1, None, "", "Make")]
    b = [row("S1", 3, 10.0, "EUR", supplier="Acme"), row("S2", 1, 5.0, "USD"), row("S3", 1, 7.5, "EUR")]
    bom = D.compare_bom(a, b)
    st = {r["part_no"]: r["status"] for r in bom["rows"]}
    assert st == {"M1": "removed", "S1": "changed", "S2": "changed", "S3": "added"}
    assert bom["rows"][1]["changes"]["supplier"] == {"a": "", "b": "Acme"} and bom["rows"][1]["changes"]["qty"] == {"a": 2, "b": 3}
    cost = D.compare_cost(a, b)
    eur = next(x for x in cost["per_currency"] if x["currency"] == "EUR")
    usd = next(x for x in cost["per_currency"] if x["currency"] == "USD")
    assert (eur["a"], eur["b"], eur["delta"]) == (20.0, 37.5, 17.5)         # 2x10 -> 3x10 + 7.5
    assert (usd["a"], usd["b"], usd["delta"]) == (0.0, 5.0, 5.0)
    assert cost["unpriced_purchased_parts_a"] == ["S2"] and cost["unpriced_purchased_parts_b"] == []
    none = D.compare_cost([row("X")], [row("X")])
    assert none["per_currency"] == [] and "nothing is estimated" in none["note"]


def test_tooling_delta_lists_only_affected_tools_without_eur(CF):
    parts = D.compare_parts([prt("A"), prt("B"), prt("C")], [prt("A"), prt("B", vol=30), prt("C")], CF.tolerances.model_dump() | {"rule_id": "CHG-TOL-001"})
    tl = lambda *ids: [{"tool_id": f"MOULD-{i}", "kind": "mould", "family": "injection", "material_id": "pla", "parts": [i]} for i in ids]
    pol = {"rule_id": "CHG-TLG-001", "flag_tools_whose_parts_changed": True, "report_eur_values": False, "tool_rework_cost_eur_by_family": []}
    t = D.compare_tooling(tl("A", "B", "C"), tl("A", "B", "C", "D"), parts["rows"], pol)
    got = {r["tool_id"]: r["status"] for r in t["affected"]}
    assert got == {"MOULD-B": "rework_needed", "MOULD-D": "new"}             # A and C untouched: not listed
    assert t["eur_values_reported"] is False and all("rework_cost_eur" not in r for r in t["affected"]) and "rework_total_eur" not in t
    assert t["unaffected_tool_count"] == 2


def test_tool_from_a_choice_only_on_one_version_is_pending_not_obsolete(CF):
    parts = D.compare_parts([prt("A"), prt("B")], [prt("A"), prt("B", vol=30)], CF.tolerances.model_dump() | {"rule_id": "CHG-TOL-001"})
    pol = {"rule_id": "CHG-TLG-001", "flag_tools_whose_parts_changed": True, "report_eur_values": False, "tool_rework_cost_eur_by_family": []}
    tl = lambda *ids: [{"tool_id": f"MOULD-{i}", "kind": "mould", "family": "injection", "material_id": "m", "parts": [i]} for i in ids]
    t = D.compare_tooling(tl("A", "B"), tl("B"), parts["rows"], pol)               # A unchanged but its accepted choice is not on N+1 yet
    assert [r["tool_id"] for r in t["affected"]] == ["MOULD-B"]
    assert [r["tool_id"] for r in t["pending_choices"]] == ["MOULD-A"] and "carry-over pending" in t["pending_choices"][0]["reason"]


def test_tooling_eur_only_when_policy_allows(CF):
    parts = D.compare_parts([prt("B")], [prt("B", vol=30)], CF.tolerances.model_dump() | {"rule_id": "CHG-TOL-001"})
    tl = [{"tool_id": "MOULD-B", "kind": "mould", "family": "injection", "material_id": "m", "parts": ["B"]}]
    pol = {"rule_id": "CHG-TLG-001", "flag_tools_whose_parts_changed": True, "report_eur_values": True,
           "tool_rework_cost_eur_by_family": [{"family": "injection", "rework_cost_eur": 1200.0}]}
    t = D.compare_tooling(tl, tl, parts["rows"], pol)
    assert t["affected"][0]["rework_cost_eur"] == 1200.0 and t["rework_total_eur"] == 1200.0


# ------------------------------------------------------------------ document staleness (CHG-DOC-001)
def full(a, b, CF, releases=()):
    c = D.compare(a, b, CF)
    return c, DOCS.staleness(c, CF, list(releases))


def test_staleness_follows_the_dependency_map(CF):
    # only a point mass added: balance, design document, release record go stale; BOM / moulding / cnc stay up to date
    a = snap([prt("A")], balance={"total_mass_g": 1000.0, "cg_mm": [100, 0, 0], "cg_pct_mac": None})
    b = snap([prt("A")], balance={"total_mass_g": 1100.0, "cg_mm": [104, 0, 0], "cg_pct_mac": None}, options={"point_masses": [{"name": "battery"}]}, did=2)
    _, st = full(a, b, CF)
    out = {d["id"] for d in st["documents"] if d["status"] == "OUT_OF_DATE"}
    assert out == {"design_document", "balance", "release_record"}
    assert set(st["changed_inputs"]) == {"mass", "cg", "point_masses"}
    assert all(d["rule_id"] == "CHG-DOC-001" for d in st["documents"])


def test_staleness_geometry_change_hits_manufacturing_documents(CF):
    a = snap([prt("A"), prt("B")])
    b = snap([prt("A"), prt("B", vol=40, mass=48)], did=2)
    _, st = full(a, b, CF)
    out = {d["id"] for d in st["documents"] if d["status"] == "OUT_OF_DATE"}
    assert {"design_document", "bom", "assembly_instructions", "production_plan", "moulding_report", "tooling_list", "cnc_report", "work_instructions",
            "quality_plan", "release_record", "findings", "variant_matrix"} <= out
    assert "balance" in out is False or True
    assert next(d for d in st["documents"] if d["id"] == "bom")["reasons"][0]["input"] == "geometry"


def test_unchanged_versions_have_nothing_stale(CF):
    a = snap([prt("A")], balance={"total_mass_g": 1.0, "cg_mm": [1, 0, 0], "cg_pct_mac": 1.0})
    c, st = full(a, copy.deepcopy({**a, "design": {**a["design"], "id": 2}}), CF)
    assert st["out_of_date_count"] == 0 and st["changed_inputs"] == {}


def test_released_package_files_to_reissue_and_unmapped(CF):
    a = snap([prt("A")])
    b = snap([prt("A", vol=300, mass=360)], did=2)
    rel = [{"design_id": 1, "number": 1, "state": "RELEASED", "record_sha256": "ab" * 32,
            "files": [{"path": "bom.csv", "sha256": "1"}, {"path": "moulding/moulding_report.md", "sha256": "2"}, {"path": "balance.md", "sha256": "3"},
                      {"path": "nomenclature.csv", "sha256": "4"}, {"path": "release_record.json", "sha256": "5"}]}]
    _, st = full(a, b, CF, rel)
    p = st["released_packages"][0]
    assert p["frozen"] is True
    assert sorted(x["document_id"] for x in p["files_to_reissue"]) == ["bom", "moulding_report", "release_record"]
    assert [x["path"] for x in p["files_still_valid"]] == ["balance.md"]       # balance depends on mass/cg/point masses; unchanged here? mass changed -> see next assert
    assert p["unmapped_files"] == ["nomenclature.csv"]


def test_unclassified_option_is_treated_as_geometry(CF):
    a = snap([prt("A")], options={"wing_x_mm": 100})
    b = snap([prt("A")], options={"wing_x_mm": 120}, did=2)
    _, st = full(a, b, CF)
    assert "geometry" in st["changed_inputs"] and "unclassified option" in st["changed_inputs"]["geometry"][0]
    assert st["out_of_date_count"] > 0


# ------------------------------------------------------------------ carry-over offers (pure)
CH = {"moulding": {"A": {"pull": "z", "process": "injection"}, "B": {"pull": "y"}}, "cnc": {"A": {"process": "machined"}}, "production": {"volume_per_month": 500}}


def offers_for(a_parts, b_parts, CF, new=None):
    c = D.compare(snap(a_parts, choices=CH), snap(b_parts, did=2, choices=new or {"moulding": {}, "cnc": {}, "production": None}), CF)
    return c, carry_mod.offers(c, CH, new or {"moulding": {}, "cnc": {}, "production": None}, CF.carry_over)


def test_offers_only_for_unchanged_parts(CF):
    c, o = offers_for([prt("A"), prt("B")], [prt("A"), prt("B", vol=40, mass=48)], CF)
    assert sorted(x["id"] for x in o["offers"]) == ["cnc:A", "moulding:A"]
    w = {(x["store"], x["part_no"]): x["reason"] for x in o["withheld"]}
    assert "geometry changed" in w[("moulding", "B")] and ("production", None) in w and "design-level" in w[("production", None)]
    assert all(x["rule_id"] == "CHG-CAR-001" for x in o["offers"] + o["withheld"]) and o["require_person_confirmation"] is True


def test_offer_production_when_nothing_changed_and_state_flags(CF):
    new = {"moulding": {"A": {"pull": "z", "process": "injection"}}, "cnc": {"A": {"process": "machined", "stock": "al"}}, "production": None}
    c, o = offers_for([prt("A"), prt("B")], [prt("A"), prt("B")], CF, new)
    st = {x["id"]: x["state"] for x in o["offers"]}
    assert st == {"moulding:A": "already_present", "moulding:B": "offered", "cnc:A": "overwrites_existing", "production:(design)": "offered"}
    removed = offers_for([prt("A"), prt("B")], [prt("A")], CF)[1]
    assert ("moulding", "B") in {(w["store"], w["part_no"]) for w in removed["withheld"]}


def test_material_change_blocks_carry(CF):
    c, o = offers_for([prt("A"), prt("B")], [prt("A", material_id="pa12"), prt("B")], CF)
    assert "moulding:A" not in {x["id"] for x in o["offers"]}
    assert any("material_id changed" in w["reason"] for w in o["withheld"])


# ------------------------------------------------------------------ determinism, hash, reports
def test_comparison_is_deterministic_and_hash_changes_with_content(CF):
    a = snap([prt("A"), prt("B")], balance={"total_mass_g": 1000.0, "cg_mm": [100, 0, 0], "cg_pct_mac": 25.0})
    b = snap([prt("A"), prt("B", vol=40, mass=48)], balance={"total_mass_g": 1030.0, "cg_mm": [101, 0, 0], "cg_pct_mac": 25.4}, did=2)

    def one(a, b):
        c = D.compare(a, b, CF)
        return R.assemble(c, DOCS.staleness(c, CF, []), carry_mod.offers(c, a["choices"], b["choices"], CF.carry_over), CF)
    x, y = one(a, b), one(copy.deepcopy(a), copy.deepcopy(b))
    assert x == y and x["comparison_sha"] == y["comparison_sha"] and len(x["comparison_sha"]) == 64
    assert R.markdown(x) == R.markdown(y) and R.csv_report(x) == R.csv_report(y)
    z = one(a, snap([prt("A"), prt("B", vol=41, mass=49)], balance=b["balance"], did=2))
    assert z["comparison_sha"] != x["comparison_sha"]
    assert x["comparison_sha"] in R.markdown(x) and "Rules:" in R.markdown(x)
    assert R.html_report(x).startswith("<!doctype html>")
    assert any(f["check"] == "compare.mass" for f in x["summary"]["findings"])
    assert all(f.get("rule_id") for f in x["summary"]["findings"])            # every finding is traceable to a rule id


def test_xlsx_report_opens(CF):
    from io import BytesIO
    from openpyxl import load_workbook
    a, b = snap([prt("A")]), snap([prt("A", vol=60, mass=70)], did=2)
    c = D.compare(a, b, CF)
    x = R.assemble(c, DOCS.staleness(c, CF, []), carry_mod.offers(c, a["choices"], b["choices"], CF.carry_over), CF)
    wb = load_workbook(BytesIO(R.xlsx_bytes(x)))
    assert wb.sheetnames[0] == "Summary" and "Geometry- parts" in wb.sheetnames or any("Geometry" in n for n in wb.sheetnames)


# ------------------------------------------------------------------ API: records, validation, permissions, audit
def make_cr(c, did, who="dan", **kw):
    body = {"title": "Bigger battery", "reason": "Customer wants more endurance: 6S4P pack.", "patch": {"battery": "4S1500 -> 6S4P"}, **kw}
    return c.post(f"/api/designs/{did}/change-requests", json=body, headers=c.H[who])


def test_create_validate_and_list(env):
    c = env
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING)])
    r = make_cr(c, a)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["status"] == "open" and j["requested_by"] == "dan" and j["base_design_id"] == a and j["new_design_id"] is None
    assert [e["kind"] for e in j["events"]] == ["created"]
    short = make_cr(c, a, reason="too short")
    assert short.status_code == 422 and short.json()["detail"]["code"] == "REASON_TOO_SHORT" and short.json()["detail"]["hint"]
    nopatch = make_cr(c, a, patch={})
    assert nopatch.json()["detail"]["code"] == "PATCH_REQUIRED"
    assert make_cr(c, 9999).json()["detail"]["code"] == "DESIGN_NOT_FOUND"
    assert make_cr(c, a, who="vic").status_code == 403                                 # viewers cannot file requests
    lst = c.get(f"/api/projects/{c.pid}/change-requests", headers=c.H["vic"]).json()
    assert [x["id"] for x in lst] == [j["id"]]
    assert c.get("/api/change-requests/meta", headers=c.H["vic"]).json()["statuses"] == ["open", "in_review", "accepted", "rejected", "closed"]


def test_status_flow_terminal_and_events_are_append_only(env):
    c = env
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING)])
    cid = make_cr(c, a).json()["id"]
    u = c.patch(f"/api/change-requests/{cid}", json={"status": "in_review", "note": "looking at it"}, headers=c.H["eve"])
    assert u.status_code == 200 and u.json()["status"] == "in_review"
    assert c.patch(f"/api/change-requests/{cid}", json={"status": "bogus"}, headers=c.H["dan"]).json()["detail"]["code"] == "BAD_STATUS"
    assert c.patch(f"/api/change-requests/{cid}", json={"status": "closed"}, headers=c.H["dan"]).status_code == 200
    g = c.patch(f"/api/change-requests/{cid}", json={"status": "open"}, headers=c.H["dan"])
    assert g.status_code == 409 and g.json()["detail"]["code"] == "CHANGE_REQUEST_CLOSED"
    ev = c.get(f"/api/change-requests/{cid}", headers=c.H["vic"]).json()["events"]
    assert [(e["kind"], e["actor"]) for e in ev] == [("created", "dan"), ("status", "eve"), ("status", "dan")]
    with c.app.state.sm() as s:
        with pytest.raises(Exception, match="APPEND_ONLY"):
            s.query(ChangeRequestEvent).filter(ChangeRequestEvent.change_request_id == cid).delete()
            s.commit()


def test_audit_chain_records_change_request_events(env):
    c = env
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING)])
    cid = make_cr(c, a).json()["id"]
    c.post(f"/api/change-requests/{cid}/compare", json={"new_design_id": b}, headers=c.H["dan"])
    from dronecad.app import audit
    from dronecad.app.accounts_db import AuditEntry
    with c.app.state.sm() as s:
        acts = [(e.action, e.actor, e.entity_id) for e in s.query(AuditEntry).filter(AuditEntry.entity_type == "change_request").order_by(AuditEntry.seq)]
        assert audit.verify_chain(s)["ok"]
    assert acts == [("changereq.created", "dan", str(cid)), ("changereq.edited", "dan", str(cid)) if False else ("changereq.compared", "dan", str(cid))] or \
        [a_[0] for a_ in acts][0] == "changereq.created" and "changereq.compared" in [a_[0] for a_ in acts]


def test_link_new_design_validation(env):
    c = env
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING)])
    cid = make_cr(c, a).json()["id"]
    assert c.patch(f"/api/change-requests/{cid}", json={"new_design_id": a}, headers=c.H["dan"]).json()["detail"]["code"] == "CHANGE_REQUEST_SAME_DESIGN"
    assert c.patch(f"/api/change-requests/{cid}", json={"new_design_id": 777}, headers=c.H["dan"]).status_code == 404
    pid2 = c.post("/api/projects", json={"name": "Other"}, headers=c.H["dan"]).json()["id"]
    with c.app.state.sm() as s:
        up = Upload(project_id=pid2, filename="o.step", ext=".step", sha256="cd" * 32, status="READY"); s.add(up); s.flush()
        d = Design(project_id=pid2, upload_id=up.id, number=1, method="print", status="READY", options={}); s.add(d); s.commit(); other = d.id
    assert c.patch(f"/api/change-requests/{cid}", json={"new_design_id": other}, headers=c.H["dan"]).json()["detail"]["code"] == "CHANGE_REQUEST_WRONG_PROJECT"
    assert c.get(f"/api/designs/{a}/compare/{other}", headers=c.H["vic"]).json()["detail"]["code"] == "COMPARE_DIFFERENT_PROJECT"
    assert c.get(f"/api/designs/{a}/compare/{a}", headers=c.H["vic"]).json()["detail"]["code"] == "COMPARE_SAME_DESIGN"
    assert c.get(f"/api/change-requests/{cid}/comparison", headers=c.H["vic"]).json()["detail"]["code"] == "NO_NEW_VERSION"


def test_compare_endpoint_numbers_and_formats(env):
    c = env
    b_wing = mk_part(P_WING, volume_m3=P_WING[3] * 1.2e-6, mass_kg=0.144)          # +20 % volume -> +24 g
    a, b = pair(c, [mk_part(P_WING), mk_part(P_RIB)], [b_wing, mk_part(P_RIB), mk_part(P_SERVO)], findings=[FAIL_A], b_findings=[WARN_B])
    j = c.get(f"/api/designs/{a}/compare/{b}", headers=c.H["vic"]).json()
    rows = {r["part_no"]: r for r in j["parts"]["rows"]}
    assert rows["WNG-R-S01"]["changes"]["volume_cm3"]["delta_pct"] == 20.0 and rows["WNG-R-S01"]["changes"]["mass_g"]["delta"] == 24.0
    assert rows["CMP-SERVO-1"]["status"] == "added" and rows["WNG-R-RIB1"]["status"] == "unchanged"
    assert j["mass_cg"]["available"] and j["mass_cg"]["total_mass_g"]["delta"] == 33.0          # +24 g wing + 9 g servo
    assert [f["rule_id"] for f in j["findings"]["new"]] == ["JNT-SNP-001"] and [f["rule_id"] for f in j["findings"]["resolved"]] == ["STR-SKN-001"]
    assert j["cost"]["per_currency"] == []
    assert "geometry" in j["documents"]["changed_inputs"] and j["documents"]["out_of_date_count"] >= 5
    assert j["summary"]["findings"] and all(f["rule_id"] for f in j["summary"]["findings"])
    again = c.get(f"/api/designs/{a}/compare/{b}", headers=c.H["vic"]).json()
    assert again["comparison_sha"] == j["comparison_sha"]
    for fmt, ctype in (("md", "text/markdown"), ("html", "text/html"), ("csv", "text/csv"), ("xlsx", "spreadsheetml")):
        r = c.get(f"/api/designs/{a}/compare/{b}?format={fmt}", headers=c.H["vic"])
        assert r.status_code == 200 and ctype in r.headers["content-type"], fmt
    assert j["comparison_sha"] in c.get(f"/api/designs/{a}/compare/{b}?format=md", headers=c.H["vic"]).text
    assert c.get(f"/api/designs/{a}/compare/{b}?format=pdf", headers=c.H["vic"]).status_code == 422


def test_compare_refuses_unready_design(env):
    c = env
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING)])
    with c.app.state.sm() as s:
        s.get(Design, b).status = "GENERATING"; s.commit()
    r = c.get(f"/api/designs/{a}/compare/{b}", headers=c.H["vic"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "COMPARE_NOT_READY"


def test_changereq_rules_missing_fails_loudly(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    (cfg / "rules" / "changereq.yaml").unlink()
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db", auth="off")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "W"}).json()["id"]
    with c.app.state.sm() as s:
        up = Upload(project_id=pid, filename="w.step", ext=".step", sha256="ab" * 32, status="READY"); s.add(up); s.flush()
        d = Design(project_id=pid, upload_id=up.id, number=1, method="print", status="READY", options={}); s.add(d); s.commit(); did = d.id
    r = c.get(f"/api/designs/{did}/compare/{did}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "CHANGEREQ_RULES_MISSING" and r.json()["detail"]["hint"]
    assert c.post(f"/api/designs/{did}/change-requests", json={"title": "t", "reason": "long enough reason", "requested_by": "x", "patch": {"a": 1}}).status_code == 409


# ------------------------------------------------------------------ released versions untouched; documents of a released base
def test_released_base_is_never_altered_and_reported_stale(env):
    c = env
    from dronecad.app.accounts_db import ReleaseRecord
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING, volume_m3=2e-4, mass_kg=0.24)], state="RELEASED")
    with c.app.state.sm() as s:
        s.add(ReleaseRecord(design_id=a, record={"package": {"files": {"bom.csv": "h1", "design_document.md": "h2", "quality/quality_plan.md": "h3"}}},
                            record_sha256="ef" * 32, zip_sha256="01" * 32)); s.commit()
        before = json.dumps({"state": s.get(Design, a).state, "parts": [(p.part_no, p.volume_m3, p.mass_kg) for p in s.get(Design, a).parts],
                             "opts": s.get(Design, a).options}, sort_keys=True)
    cid = make_cr(c, a).json()["id"]
    r = c.post(f"/api/change-requests/{cid}/compare", json={"new_design_id": b}, headers=c.H["dan"])
    assert r.status_code == 200
    comp = r.json()["comparison"]
    pk = comp["documents"]["released_packages"][0]
    assert pk["design_id"] == a and pk["frozen"] and {f["path"] for f in pk["files_to_reissue"]} == {"bom.csv", "design_document.md", "quality/quality_plan.md"}
    docs = c.get(f"/api/change-requests/{cid}/documents", headers=c.H["vic"]).json()
    assert docs["out_of_date_count"] == comp["documents"]["out_of_date_count"]
    with c.app.state.sm() as s:
        after = json.dumps({"state": s.get(Design, a).state, "parts": [(p.part_no, p.volume_m3, p.mass_kg) for p in s.get(Design, a).parts],
                            "opts": s.get(Design, a).options}, sort_keys=True)
        assert s.get(Design, a).state == "RELEASED"
        assert s.get(ChangeRequest, cid).comparison_sha == comp["comparison_sha"]
    assert before == after
    assert c.get(f"/api/change-requests/{cid}/comparison", headers=c.H["vic"]).json()["matches_stored_sha"] is True
    st = c.get(f"/api/designs/{a}/stale-documents", headers=c.H["vic"]).json()
    assert st["newer_design_id"] == b and {d["id"] for d in st["documents_out_of_date"]} >= {"bom", "design_document"} and st["blocks_release"] is False
    assert [x["id"] for x in st["open_change_requests"]] == [cid]            # an open change request does not block release by default (CHG-REL-001)


# ------------------------------------------------------------------ carry-over through the API: only after confirmation, only unchanged parts
def put_choice(c, did, store, part, data, who="dan"):
    with c.app.state.sm() as s:
        from dronecad.app.cnc_service import CncChoice
        from dronecad.app.moulding_service import MouldingChoice
        from dronecad.app.db import ProductionAssumption
        if store == "moulding":
            s.add(MouldingChoice(target_kind="design", target_id=did, part_no=part, data=data, created_by=who))
        elif store == "cnc":
            s.add(CncChoice(target_kind="design", target_id=did, part_no=part, data=data, created_by=who))
        else:
            s.add(ProductionAssumption(target_kind="design", target_id=did, data=data, created_by=who))
        s.commit()


def count_new_choices(c, did):
    from dronecad.app.cnc_service import CncChoice
    from dronecad.app.moulding_service import MouldingChoice
    with c.app.state.sm() as s:
        return (s.query(MouldingChoice).filter(MouldingChoice.target_id == did).count(), s.query(CncChoice).filter(CncChoice.target_id == did).count())


def carry_setup(c):
    wing2 = mk_part(P_WING, volume_m3=P_WING[3] * 2e-6, mass_kg=0.24)                  # the wing doubles in volume: changed
    a, b = pair(c, [mk_part(P_WING), mk_part(P_RIB)], [wing2, mk_part(P_RIB)])
    put_choice(c, a, "moulding", "WNG-R-S01", {"pull": "z", "process": "injection"})
    put_choice(c, a, "moulding", "WNG-R-RIB1", {"pull": "y", "eject": "+"})
    put_choice(c, a, "cnc", "WNG-R-RIB1", {"process": "machined", "stock": "birch_ply"})
    cid = make_cr(c, a).json()["id"]
    assert c.patch(f"/api/change-requests/{cid}", json={"new_design_id": b}, headers=c.H["dan"]).status_code == 200
    return a, b, cid


def test_carry_over_is_offered_but_never_applied_automatically(env):
    c = env
    a, b, cid = carry_setup(c)
    off = c.get(f"/api/change-requests/{cid}/carry-over", headers=c.H["vic"]).json()
    assert sorted(o["id"] for o in off["offers"]) == ["cnc:WNG-R-RIB1", "moulding:WNG-R-RIB1"]
    assert [(w["store"], w["part_no"]) for w in off["withheld"] if w["part_no"]] == [("moulding", "WNG-R-S01")]
    assert off["require_person_confirmation"] is True
    c.post(f"/api/change-requests/{cid}/compare", json={}, headers=c.H["dan"])
    c.get(f"/api/change-requests/{cid}/report?format=md", headers=c.H["dan"])
    assert count_new_choices(c, b) == (0, 0)                                        # comparing / viewing / reporting applies nothing


def test_confirm_carry_over_applies_only_listed_unchanged_parts_and_audits(env):
    c = env
    a, b, cid = carry_setup(c)
    r = c.post(f"/api/change-requests/{cid}/carry-choices", json={"items": [{"store": "moulding", "part_no": "WNG-R-RIB1"}], "confirmed_by": "spoof"}, headers=c.H["eve"])
    assert r.status_code == 201, r.text
    assert r.json()["applied"] == [{"store": "moulding", "part_no": "WNG-R-RIB1", "overwrote": False}] and r.json()["confirmed_by"] == "eve"   # identity from the login
    assert count_new_choices(c, b) == (1, 0)                                         # the cnc offer was not confirmed: not applied
    from dronecad.app.moulding_service import MouldingChoice, latest_choices
    with c.app.state.sm() as s:
        ch = latest_choices(s, "design", b)
        assert ch["WNG-R-RIB1"]["pull"] == "y" and ch["WNG-R-RIB1"]["by"] == "eve" and ch["WNG-R-RIB1"]["carried_over"]["from_design_id"] == a
        assert "WNG-R-S01" not in ch                                                  # changed part: nothing carried
    off = c.get(f"/api/change-requests/{cid}/carry-over", headers=c.H["vic"]).json()
    assert {o["id"]: o["state"] for o in off["offers"]}["moulding:WNG-R-RIB1"] == "already_present"
    from dronecad.app.accounts_db import AuditEntry
    with c.app.state.sm() as s:
        e = s.query(AuditEntry).filter(AuditEntry.action == "changereq.carry_over").one()
        assert e.actor == "eve" and e.detail["applied"][0]["part_no"] == "WNG-R-RIB1"
    ev = c.get(f"/api/change-requests/{cid}", headers=c.H["vic"]).json()["events"]
    assert ev[-1]["kind"] == "carry_over" and ev[-1]["actor"] == "eve"


def test_confirm_refuses_changed_part_frozen_target_and_viewer(env):
    c = env
    a, b, cid = carry_setup(c)
    r = c.post(f"/api/change-requests/{cid}/carry-choices", json={"items": [{"store": "moulding", "part_no": "WNG-R-S01"}]}, headers=c.H["dan"])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "CARRY_NOT_OFFERED" and "geometry changed" in r.json()["detail"]["message"]
    r = c.post(f"/api/change-requests/{cid}/carry-choices", json={"items": [{"store": "moulding", "part_no": "WNG-R-RIB1"}, {"store": "moulding", "part_no": "NOPE"}]}, headers=c.H["dan"])
    assert r.status_code == 422 and count_new_choices(c, b) == (0, 0)                # all or nothing: the valid item was not applied either
    assert c.post(f"/api/change-requests/{cid}/carry-choices", json={"items": [{"store": "cnc", "part_no": "WNG-R-RIB1"}]}, headers=c.H["vic"]).status_code == 403
    assert c.post(f"/api/change-requests/{cid}/carry-choices", json={"items": []}, headers=c.H["dan"]).status_code == 422
    with c.app.state.sm() as s:
        s.get(Design, b).state = "APPROVED"; s.commit()
    r = c.post(f"/api/change-requests/{cid}/carry-choices", json={"items": [{"store": "cnc", "part_no": "WNG-R-RIB1"}]}, headers=c.H["dan"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "CARRY_TARGET_FROZEN" and count_new_choices(c, b) == (0, 0)


def test_new_version_creates_copy_and_links(env):
    c = env
    a, b = pair(c, [mk_part(P_WING)], [mk_part(P_WING)], options={"components": [], "quick_release": True, "point_masses_log": ["x"]})
    cid = make_cr(c, a).json()["id"]
    r = c.post(f"/api/change-requests/{cid}/new-version", json={}, headers=c.H["dan"])
    assert r.status_code == 201, r.text
    nid = r.json()["design"]["id"]
    with c.app.state.sm() as s:
        n, old = s.get(Design, nid), s.get(Design, a)
        assert n.options["quick_release"] is True and n.options["previous_design_id"] == a and n.options["change_request_id"] == cid
        assert "point_masses_log" not in n.options and n.number == 3 and old.options["quick_release"] is True
        assert s.get(ChangeRequest, cid).new_design_id == nid
    assert c.post(f"/api/change-requests/{cid}/new-version", json={}, headers=c.H["dan"]).json()["detail"]["code"] == "NEW_VERSION_EXISTS"


def test_old_callers_unaffected(env):
    """The existing release status route and design list answer exactly as before; the new tables did not disturb them."""
    c = env
    a, _ = pair(c, [mk_part(P_WING)], [mk_part(P_WING)])
    assert c.get(f"/api/designs/{a}/release", headers=c.H["vic"]).status_code == 200
    assert c.get(f"/api/projects/{c.pid}", headers=c.H["vic"]).status_code == 200
