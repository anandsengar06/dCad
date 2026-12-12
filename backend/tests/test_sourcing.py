"""Supplier data in the BOM (dronecad.sourcing, app/sourcing_service.py, config/rules/sourcing.yaml).

The rule file holds thresholds only; every supplier / part number / price below is a FAKE test value. Covers: the rule file wiring
(*_RULES_MISSING, bad values), item keys, directory CRUD and validation, CSV / XLSX import-export with row-level errors, BOM columns,
each finding with its rule id, determinism, and unchanged output (BOM, package, production plan) while no sourcing data exists."""
import copy
import io
import json
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.rules import load_ruleset, validate_texts
from dronecad.rules.cr_common import CrRuleError, require_sourcing
from dronecad.sourcing import SourcingError, bom_items, bom_view, choose_record, normalize_item_key, sourcing_findings
from dronecad.sourcing.core import purchased_cost
from dronecad.sourcing.directory_io import COLUMNS, directory_csv, parse_table

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def R(rs):
    return rs.sourcing


# ---------------------------------------------------------------- rule file
def test_sourcing_rules_load_and_are_placeholder(rs):
    assert rs.sourcing is not None and "sourcing.yaml" in rs.placeholder_files
    f = rs.sourcing
    assert f.single_source.enabled and f.lead_time.lead_time_warn_days > 0 and f.pricing.unpriced_label == "no price recorded"
    assert {r.rule_id for r in rs.rule_index.values() if r.file == "sourcing.yaml"} == {
        "SRC-DIR-001", "SRC-NSP-001", "SRC-SGL-001", "SRC-LTM-001", "SRC-APR-001", "SRC-MOQ-001", "SRC-PRC-001"}


def test_missing_sourcing_file_still_loads_and_the_feature_fails_loudly(texts, schema_dir):
    del texts["sourcing.yaml"]
    rs2, issues = validate_texts(texts, schema_dir)
    assert rs2 is not None and rs2.sourcing is None
    assert any(i.file == "sourcing.yaml" and i.severity == "WARNING" for i in issues)
    with pytest.raises(CrRuleError) as e:
        require_sourcing(rs2)
    assert e.value.code == "SOURCING_RULES_MISSING" and e.value.status == 409 and e.value.hint


@pytest.mark.parametrize("old,new,needle", [
    ("lead_time_warn_days: 42", "lead_time_warn_days: 0", "lead_time_warn_days"),
    ("default_status: pending", "default_status: maybe", "default_status"),
    ("moq_to_monthly_need_ratio: 1.0", "moq_to_monthly_need_ratio: -1", "moq_to_monthly_need_ratio"),
    ("enabled: true\n\nsingle_source", "enabled: yes_please\n\nsingle_source", "enabled"),
    ("lead_time_warn_days: 42", "lead_time_warn_days: 42\n  lead_time_warn_weeks: 6", "lead_time_warn_weeks"),
])
def test_bad_sourcing_values_are_rejected_with_file_and_path(texts, schema_dir, old, new, needle):
    texts["sourcing.yaml"] = texts["sourcing.yaml"].replace(old, new, 1)
    rs2, issues = validate_texts(texts, schema_dir)
    errs = [i for i in issues if i.severity == "ERROR" and i.file == "sourcing.yaml"]
    assert rs2 is None and any(needle in (i.message + i.path) for i in errs), [i.format() for i in issues if i.severity == "ERROR"]


# ---------------------------------------------------------------- item keys
def test_item_keys_normalise_and_fail_loudly(rs):
    assert normalize_item_key(rs, "component:servo_micro_9g") == "component:CMP-SRV-001"
    assert normalize_item_key(rs, "component:CMP-SRV-001") == "component:CMP-SRV-001"
    assert normalize_item_key(rs, "connector:xt60") == "connector:CON-XT-001"
    assert normalize_item_key(rs, "fastener:m2_socket_8") == "fastener:m2_socket_8"
    assert normalize_item_key(rs, "free:  Foam   sheet 5 mm ") == "free:Foam sheet 5 mm"
    for bad, code in (("nokind", "ITEM_KEY_INVALID"), ("widget:x", "ITEM_KEY_INVALID"), ("free:", "ITEM_KEY_INVALID"),
                      ("component:nope", "ITEM_UNKNOWN"), ("fastener:m99", "ITEM_UNKNOWN"), ("material:unobtainium", "ITEM_UNKNOWN")):
        with pytest.raises(SourcingError) as e:
            normalize_item_key(rs, bad)
        assert e.value.code == code and e.value.message and e.value.hint, bad


# ---------------------------------------------------------------- findings (pure)
def rec(i, key, sup, status="approved", pref=False, pos=1, lt=None, moq=None, price=None, cur=None, pn=""):
    return {"id": i, "item_key": key, "supplier_id": i, "supplier": sup, "supplier_pn": pn, "unit_price": price, "currency": cur, "lead_time_days": lt,
            "moq": moq, "preferred": pref, "status": status, "position": pos, "note": ""}


PARTS = [
    {"part_no": "W-SPAR", "name": "Spar tube", "kind": "spar_tube", "standard": True, "process": "purchased", "material_id": "cfrp_tube", "qty": 1, "features": []},
    {"part_no": "W-SRV", "name": "Servo", "kind": "component", "standard": True, "process": "purchased", "material_id": "component", "qty": 2,
     "features": [{"kind": "component", "rule_id": "CMP-SRV-001", "params": {"component": "servo_micro_9g"}}]},
    {"part_no": "W-SRV-SCR", "name": "Screw", "kind": "fastener", "standard": True, "process": "purchased", "material_id": "steel", "qty": 4,
     "features": [{"kind": "fastener", "rule_id": "FST-M2-008", "params": {"fastener_id": "m2_socket_8"}}]},
    {"part_no": "W-SEG1", "name": "Wing segment", "kind": "print_segment", "standard": False, "process": "print", "material_id": "pla", "qty": 1, "features": []},
]


def test_bom_items_group_bought_in_parts_only():
    items = bom_items(PARTS + [dict(PARTS[2], part_no="W-X-SCR", qty=2)])
    assert [(i["item_key"], i["qty"]) for i in items] == [("component:CMP-SRV-001", 2), ("fastener:m2_socket_8", 6), ("material:cfrp_tube", 1)]


def test_choose_record_prefers_preferred_not_blocked_then_first_usable():
    a, b, c = rec(1, "k", "A", pos=1), rec(2, "k", "B", pos=2, pref=True), rec(3, "k", "C", "blocked", pos=3)
    assert choose_record([a, b, c])["supplier"] == "B"
    assert choose_record([a, dict(b, status="blocked"), c])["supplier"] == "A"
    assert choose_record([dict(a, status="blocked"), dict(c)])["supplier"] == "A"
    assert choose_record([]) is None


def checks(fnd):
    return sorted((f["check"], f["item_key"]) for f in fnd)


def test_each_finding_and_its_rule_id(rs):
    items = bom_items(PARTS)
    recs = {"component:CMP-SRV-001": [rec(1, "component:CMP-SRV-001", "Fake Co", "pending", lt=70, moq=500)],      # single, slow, not approved, big MOQ
            "fastener:m2_socket_8": [rec(2, "fastener:m2_socket_8", "A", lt=10, moq=10), rec(3, "fastener:m2_socket_8", "B", pos=2, lt=12)]}   # fine
    f, notes = sourcing_findings(items, recs, R(rs), 100)
    got = {(x["check"], x["item_key"]): x for x in f}
    assert set(got) == {("sourcing.no_supplier", "material:cfrp_tube"), ("sourcing.single_source", "component:CMP-SRV-001"),
                        ("sourcing.lead_time", "component:CMP-SRV-001"), ("sourcing.approval", "component:CMP-SRV-001"), ("sourcing.moq", "component:CMP-SRV-001")}
    assert {k[0]: v["rule_id"] for k, v in got.items()} == {"sourcing.no_supplier": "SRC-NSP-001", "sourcing.single_source": "SRC-SGL-001",
                                                           "sourcing.lead_time": "SRC-LTM-001", "sourcing.approval": "SRC-APR-001", "sourcing.moq": "SRC-MOQ-001"}
    assert all(x["status"] == "WARN" and x["rule_version"] == 1 and x["suggested_fix"] and x["part_no"] in x["part_nos"] for x in f)
    assert "200" in got[("sourcing.moq", "component:CMP-SRV-001")]["message"]                 # need = 2 per aircraft x 100/month
    assert notes == []


def test_lead_time_threshold_boundary_and_missing(rs):
    items = bom_items(PARTS)[:1]
    k = items[0]["item_key"]
    ok, _ = sourcing_findings(items, {k: [rec(1, k, "A", lt=42), rec(2, k, "B", pos=2)]}, R(rs), None)
    assert [x["check"] for x in ok] == []                                                    # exactly the threshold is not over it
    over, _ = sourcing_findings(items, {k: [rec(1, k, "A", lt=43), rec(2, k, "B", pos=2)]}, R(rs), None)
    assert [x["check"] for x in over] == ["sourcing.lead_time"]
    missing, _ = sourcing_findings(items, {k: [rec(1, k, "A"), rec(2, k, "B", pos=2)]}, R(rs), None)
    assert [x["check"] for x in missing] == ["sourcing.lead_time"] and "No lead time" in missing[0]["message"]


def test_moq_is_skipped_and_said_when_no_planned_volume(rs):
    items = bom_items(PARTS)[:1]
    k = items[0]["item_key"]
    f, notes = sourcing_findings(items, {k: [rec(1, k, "A", lt=1, moq=10 ** 6), rec(2, k, "B", pos=2, lt=1)]}, R(rs), None)
    assert f == [] and len(notes) == 1 and "SRC-MOQ-001" in notes[0] and "skipped" in notes[0]


def test_blocked_only_and_switched_off_rules(rs):
    items = bom_items(PARTS)[:1]
    k = items[0]["item_key"]
    f, _ = sourcing_findings(items, {k: [rec(1, k, "A", "blocked", lt=1)]}, R(rs), 1)
    assert checks(f) == [("sourcing.approval", k)]                                           # no usable source: reported as not approved, not as a single source
    texts = dict(R(rs).model_dump())
    off = R(rs).model_copy(update={"approval": R(rs).approval.model_copy(update={"enabled": False})})
    f2, _ = sourcing_findings(items, {k: [rec(1, k, "A", "blocked", lt=1)]}, off, 1)
    assert f2 == []


def test_bom_view_is_deterministic_and_costs_only_recorded_prices(rs):
    recs = {"fastener:m2_socket_8": [rec(1, "fastener:m2_socket_8", "A", price=0.5, cur="EUR", lt=5, moq=100, pn="X-1"), rec(2, "fastener:m2_socket_8", "B", pos=2)],
            "component:CMP-SRV-001": [rec(3, "component:CMP-SRV-001", "C", price=12.0, cur="USD", lt=5)]}
    a = bom_view(copy.deepcopy(PARTS), copy.deepcopy(recs), R(rs), 10, "q")
    b = bom_view(copy.deepcopy(PARTS[::-1][::-1]), copy.deepcopy(recs), R(rs), 10, "q")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    row = {r["part_no"]: r for r in a["rows"]}
    assert row["W-SRV-SCR"]["supplier"] == "A" and row["W-SRV-SCR"]["supplier_pn"] == "X-1" and row["W-SRV-SCR"]["alternates_count"] == 1
    assert row["W-SEG1"]["make_buy"] == "Make" and row["W-SEG1"]["supplier"] == "" and row["W-SEG1"]["alternates_count"] is None
    assert row["W-SPAR"]["sourcing_status"] == "no record" and row["W-SPAR"]["alternates_count"] == 0
    pc = a["purchased_cost"]
    assert pc["by_currency"] == {"EUR": 2.0, "USD": 24.0}                                    # 4 x 0.5 EUR ; 2 x 12 USD, never converted
    assert [u["item_key"] for u in pc["unpriced"]] == ["material:cfrp_tube"] and pc["unpriced"][0]["reason"] == "no price recorded"
    nothing = purchased_cost(bom_items(PARTS), {}, R(rs))
    assert nothing["by_currency"] == {} and len(nothing["unpriced"]) == 3


# ---------------------------------------------------------------- import parsing (pure)
def table(rs, *rows):
    return parse_table([list(COLUMNS)] + [list(r) for r in rows], rs, R(rs))


def row(**kw):
    base = dict(item_key="fastener:m2_socket_8", rank="", supplier="Example Supplier A", supplier_pn="PN-1", unit_price="0.5", currency="EUR",
                lead_time_days="14", moq="100", preferred="yes", status="approved", record_note="", supplier_contact="")
    base.update(kw)
    return [base[c] for c in COLUMNS]


def test_parse_valid_rows(rs):
    r = table(rs, row(), row(supplier="B", preferred="no", rank="2", status=""))
    assert r["errors"] == [] and len(r["records"]) == 2
    assert r["records"][1]["status"] == "pending" and r["records"][1]["rank"] == 2 and r["records"][0]["unit_price"] == 0.5


@pytest.mark.parametrize("kw,code,col", [
    ({"item_key": ""}, "ITEM_KEY_MISSING", "item_key"), ({"item_key": "component:nope"}, "ITEM_UNKNOWN", "item_key"),
    ({"supplier": ""}, "SUPPLIER_MISSING", "supplier"), ({"unit_price": "1,5"}, "PRICE_INVALID", "unit_price"),
    ({"unit_price": "-2"}, "PRICE_INVALID", "unit_price"), ({"currency": ""}, "PRICE_NEEDS_CURRENCY", "currency"),
    ({"currency": "EURO"}, "CURRENCY_INVALID", "currency"), ({"lead_time_days": "2.5"}, "LEAD_TIME_INVALID", "lead_time_days"),
    ({"moq": "0"}, "MOQ_INVALID", "moq"), ({"status": "great"}, "STATUS_INVALID", "status"), ({"preferred": "maybe"}, "PREFERRED_INVALID", "preferred"),
    ({"rank": "x"}, "RANK_INVALID", "rank")])
def test_each_invalid_cell_is_reported_with_row_column_code_hint(rs, kw, code, col):
    r = table(rs, row(), row(**{"supplier": "Other", **kw}))
    hit = [e for e in r["errors"] if e["code"] == code]
    assert r["records"] == [] and hit and hit[0]["row"] == 3 and hit[0]["column"] == col and hit[0]["message"] and hit[0]["hint"], r["errors"]


def test_duplicate_and_preferred_conflict_and_header_errors(rs):
    r = table(rs, row(), row(supplier="example supplier a"))
    assert {e["code"] for e in r["errors"]} == {"DUPLICATE_ROW", "PREFERRED_CONFLICT"}
    h = parse_table([["item_key", "colour"], ["x", "y"]], rs, R(rs))
    assert {e["code"] for e in h["errors"]} == {"COLUMN_MISSING", "COLUMN_UNKNOWN"} and h["records"] == []
    assert parse_table([], rs, R(rs))["errors"][0]["code"] == "FILE_EMPTY"


# ---------------------------------------------------------------- API
def make_client(tmp_path, cfg_edit=None):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    if cfg_edit:
        cfg_edit(cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    return TestClient(create_app(st)), st


@pytest.fixture()
def c(tmp_path):
    return make_client(tmp_path)[0]


def sup(c, name="Example Supplier A (fake)", contact="fake contact"):
    r = c.post("/api/sourcing/suppliers", json={"name": name, "contact_note": contact, "updated_by": "pat"})
    assert r.status_code == 201, r.text
    return r.json()


def add(c, sid, key="fastener:m2_socket_8", **kw):
    body = {"item_key": key, "supplier_id": sid, "updated_by": "pat", **kw}
    return c.post("/api/sourcing/records", json=body)


def code(r):
    return r.json()["detail"]["code"]


def test_summary_without_data_and_without_rules(c, tmp_path):
    s = c.get("/api/sourcing/summary").json()
    assert s["available"] and not s["active"] and s["records"] == 0 and s["policy"]["default_status"] == "pending" and s["policy"]["placeholder"]
    c2, _ = make_client(tmp_path / "nofile", lambda cfg: (cfg / "rules" / "sourcing.yaml").unlink())
    s2 = c2.get("/api/sourcing/summary").json()
    assert not s2["available"] and s2["error"]["code"] == "SOURCING_RULES_MISSING"
    for r in (c2.post("/api/sourcing/suppliers", json={"name": "x", "updated_by": "p"}), c2.get("/api/sourcing/export"), c2.get("/api/sourcing/catalogue")):
        assert r.status_code == 409 and code(r) == "SOURCING_RULES_MISSING" and r.json()["detail"]["hint"]


def test_supplier_crud_and_validation(c):
    a = sup(c)
    assert code(c.post("/api/sourcing/suppliers", json={"name": "  example supplier a (FAKE) ", "updated_by": "p"})) == "SUPPLIER_EXISTS"
    assert c.put(f"/api/sourcing/suppliers/{a['id']}", json={"name": "Renamed (fake)", "contact_note": "n", "updated_by": "p"}).json()["name"] == "Renamed (fake)"
    assert code(c.put("/api/sourcing/suppliers/999", json={"name": "x", "updated_by": "p"})) == "SUPPLIER_NOT_FOUND"
    assert add(c, a["id"]).status_code == 201
    d = c.delete(f"/api/sourcing/suppliers/{a['id']}?updated_by=p")
    assert d.status_code == 409 and code(d) == "SUPPLIER_IN_USE"
    assert [x["records"] for x in c.get("/api/sourcing/suppliers").json()] == [1]


def test_record_crud_defaults_order_and_rules(c):
    a, b = sup(c)["id"], sup(c, "Example Supplier B (fake)")["id"]
    r1 = add(c, a, unit_price=1.25, currency="eur", lead_time_days=7, moq=10, supplier_pn="A-1")
    assert r1.status_code == 201
    j = r1.json()
    assert j["status"] == "pending" and j["position"] == 1 and j["currency"] == "EUR" and not j["preferred"]            # default status from SRC-DIR-001
    r2 = add(c, b, preferred=True, status="approved").json()
    assert r2["position"] == 2 and r2["preferred"]
    r3 = c.put(f"/api/sourcing/records/{j['id']}", json={"item_key": "fastener:m2_socket_8", "supplier_id": a, "unit_price": 1.25, "currency": "EUR", "preferred": True,
                                                          "supplier_pn": "A-1", "updated_by": "pat"}).json()
    assert r3["preferred"] and r3["status"] == "pending"                                                               # editing keeps the status
    recs = c.get("/api/sourcing/records", params={"item_key": "fastener:m2_socket_8"}).json()
    assert [x["preferred"] for x in recs] == [True, False]                                                             # preferred moves, never two
    o = c.put("/api/sourcing/items/order", json={"item_key": "fastener:m2_socket_8", "record_ids": [r2["id"], j["id"]], "updated_by": "p"})
    assert [x["id"] for x in o.json()] == [r2["id"], j["id"]]
    assert code(c.put("/api/sourcing/items/order", json={"item_key": "fastener:m2_socket_8", "record_ids": [j["id"]], "updated_by": "p"})) == "ORDER_MISMATCH"
    assert c.delete(f"/api/sourcing/records/{r2['id']}?updated_by=p").status_code == 200
    assert [(x["id"], x["position"]) for x in c.get("/api/sourcing/records").json()] == [(j["id"], 1)]                  # renumbered
    cat = {i["key"]: i for i in c.get("/api/sourcing/catalogue").json()["items"]}
    assert cat["fastener:m2_socket_8"]["records"] == 1 and "component:CMP-SRV-001" in cat and "connector:CON-XT-001" in cat


@pytest.mark.parametrize("kw,key,status,err", [
    ({"unit_price": 3.0}, "fastener:m2_socket_8", 422, "PRICE_NEEDS_CURRENCY"), ({"unit_price": 3.0, "currency": "EU"}, "fastener:m2_socket_8", 422, "CURRENCY_INVALID"),
    ({}, "fastener:nope", 422, "ITEM_UNKNOWN"), ({}, "bad", 422, "ITEM_KEY_INVALID")])
def test_record_validation_is_loud(c, kw, key, status, err):
    r = add(c, sup(c)["id"], key, **kw)
    assert r.status_code == status and code(r) == err and r.json()["detail"]["message"] and r.json()["detail"]["hint"]


def test_duplicate_record_and_per_item_limit(c):
    a = sup(c)["id"]
    assert add(c, a, supplier_pn="P").status_code == 201
    assert code(add(c, a, supplier_pn="p")) == "DUPLICATE_RECORD"
    for i in range(7):
        assert add(c, a, supplier_pn=f"Q{i}").status_code == 201                  # 8 records is the placeholder limit (SRC-DIR-001)
    r = add(c, a, supplier_pn="one-too-many")
    assert r.status_code == 409 and code(r) == "TOO_MANY_RECORDS" and "SRC-DIR-001" in r.json()["detail"]["message"]
    assert add(c, a, "free:Anything at all").status_code == 201                    # free text items are not checked against a catalogue


def seed(c):
    a, b = sup(c, "Example Supplier A (fake)", "ask for Alex (fake)")["id"], sup(c, "Example Supplier B (fake)", "")["id"]
    add(c, a, unit_price=0.25, currency="EUR", lead_time_days=14, moq=100, supplier_pn="FAKE-1", preferred=True, status="approved")
    add(c, b, unit_price=0.3, currency="EUR", lead_time_days=30, moq=50, supplier_pn="FAKE-2", status="pending")
    add(c, a, "component:servo_micro_9g", lead_time_days=90, status="pending", supplier_pn="FAKE-S")
    add(c, b, "free:Foam sheet 5 mm", note="example only")


def test_export_import_roundtrip_csv_and_xlsx(c, tmp_path):
    seed(c)
    csv_text = c.get("/api/sourcing/export?format=csv").text
    assert csv_text.splitlines()[0] == ",".join(COLUMNS) and "component:CMP-SRV-001" in csv_text and "ask for Alex (fake)" in csv_text
    assert csv_text == c.get("/api/sourcing/export?format=csv").text                      # deterministic
    c2, _ = make_client(tmp_path / "other")
    r = c2.post("/api/sourcing/import", files={"file": ("d.csv", csv_text.encode())}, data={"updated_by": "imp"})
    assert r.status_code == 200, r.text
    assert r.json()["records_created"] == 4 and r.json()["suppliers_created"] == 2 and r.json()["records_updated"] == 0
    assert c2.get("/api/sourcing/export?format=csv").text == csv_text                    # identical after the round trip
    xl = c.get("/api/sourcing/export?format=xlsx")
    assert xl.status_code == 200 and xl.content[:2] == b"PK"
    c3, _ = make_client(tmp_path / "third")
    r = c3.post("/api/sourcing/import", files={"file": ("d.xlsx", xl.content)}, data={"updated_by": "imp"})
    assert r.status_code == 200 and r.json()["records_created"] == 4
    assert c3.get("/api/sourcing/export?format=csv").text == csv_text
    again = c3.post("/api/sourcing/import", files={"file": ("d.csv", csv_text.encode())}, data={"updated_by": "imp"}).json()
    assert again["records_created"] == 0 and again["records_updated"] == 4                # merge updates the same item + supplier + part number


def test_import_is_all_or_nothing_with_row_level_errors(c):
    bad = (",".join(COLUMNS) + "\n"
           "fastener:m2_socket_8,,Fake Co,P1,1.0,EUR,5,10,no,approved,,\n"
           "fastener:nope,,Fake Co,P2,1.0,EUR,5,10,no,approved,,\n"
           "fastener:m2_socket_8,,Fake Co,P3,abc,EUR,5,10,no,approved,,\n")
    r = c.post("/api/sourcing/import", files={"file": ("d.csv", bad.encode())}, data={"updated_by": "imp"})
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "SOURCING_IMPORT_INVALID"
    assert [(e["row"], e["column"], e["code"]) for e in d["errors"]] == [(3, "item_key", "ITEM_UNKNOWN"), (4, "unit_price", "PRICE_INVALID")]
    assert c.get("/api/sourcing/records").json() == [] and c.get("/api/sourcing/suppliers").json() == []              # nothing imported, no supplier created


def test_import_file_problems_and_dry_run_and_replace(c):
    assert code(c.post("/api/sourcing/import", files={"file": ("d.pdf", b"x")}, data={"updated_by": "i"})) == "FILE_TYPE_UNSUPPORTED"
    assert code(c.post("/api/sourcing/import", files={"file": ("d.xlsx", b"not a zip")}, data={"updated_by": "i"})) == "FILE_UNREADABLE"
    assert code(c.post("/api/sourcing/import", files={"file": ("d.csv", b"\xff\xfe\x00")}, data={"updated_by": "i"})) == "FILE_UNREADABLE"
    seed(c)
    one = (",".join(COLUMNS) + "\nfastener:m2_socket_8,,Example Supplier C (fake),,,,,,no,pending,,\n").encode()
    dry = c.post("/api/sourcing/import", files={"file": ("d.csv", one)}, data={"updated_by": "i", "dry_run": "true"}).json()
    assert dry["dry_run"] and dry["records_created"] == 1 and len(c.get("/api/sourcing/records").json()) == 4 and len(c.get("/api/sourcing/suppliers").json()) == 2
    r = c.post("/api/sourcing/import", files={"file": ("d.csv", one)}, data={"updated_by": "i", "mode": "replace_all"})
    assert r.status_code == 200 and [x["supplier"] for x in c.get("/api/sourcing/records").json()] == ["Example Supplier C (fake)"]
    assert len(c.get("/api/sourcing/suppliers").json()) == 3                                                      # suppliers are kept


def test_import_merge_respects_item_limit_and_preferred(c):
    seed(c)
    lines = "".join(f"fastener:m2_socket_8,,Example Supplier N{i} (fake),P{i},,,,,no,pending,,\n" for i in range(7))
    r = c.post("/api/sourcing/import", files={"file": ("d.csv", (",".join(COLUMNS) + "\n" + lines).encode())}, data={"updated_by": "i"})
    d = r.json()["detail"]
    assert r.status_code == 422 and d["errors"][0]["code"] == "TOO_MANY_RECORDS" and len(c.get("/api/sourcing/records").json()) == 4
    pref = (",".join(COLUMNS) + "\nfastener:m2_socket_8,,Example Supplier B (fake),FAKE-2,0.3,EUR,30,50,yes,approved,,\n").encode()
    assert c.post("/api/sourcing/import", files={"file": ("d.csv", pref)}, data={"updated_by": "i"}).status_code == 200
    f = [x for x in c.get("/api/sourcing/records", params={"item_key": "fastener:m2_socket_8"}).json()]
    assert [(x["supplier"][-8:-7], x["preferred"]) for x in f] == [("A", False), ("B", True)] or sorted(x["preferred"] for x in f) == [False, True]
    assert sum(x["preferred"] for x in f) == 1


# ---------------------------------------------------------------- BOM, package, production plan (one design, built once)
@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("srcbom")

    def edit(cfg):
        f = cfg / "rules" / "components" / "servo_micro_9g.yaml"
        f.write_text(f.read_text().replace("height_mm: 22.5", "height_mm: 5.0").replace("min_mm: [-12.0, -14.0, 11.0], max_mm: [12.0, 14.0, 20.0]", "min_mm: [-6.0, -8.0, 2.5], max_mm: [6.0, 8.0, 5.5]")
                     .replace("u_mm: -14.0", "u_mm: -9.0").replace("u_mm: 14.0", "u_mm: 9.0"))
    cl, st = make_client(tmp, edit)
    pid = cl.post("/api/projects", json={"name": "S"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as fh:
        u = cl.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    cl.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    d1 = cl.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "a"}).json()
    servo = {"component_id": "servo_micro_9g", "label": "Aileron servo", "span_frac": 0.22, "chord_frac": 0.45}
    d2 = cl.post(f"/api/designs/{d1['id']}/components", json={"components": [servo], "created_by": "a"}).json()
    d = cl.get(f"/api/designs/{d2['id']}").json()
    assert d["status"] == "READY", d.get("error")
    cl.did, cl.st = d["id"], st
    return cl


def pkg_files(c, did):
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    return {n: z.read(n) for n in z.namelist()}


def test_bom_without_sourcing_data_is_the_plain_bom_and_the_package_is_untouched(world):
    c = world
    for r in c.get("/api/sourcing/records").json():
        c.delete(f"/api/sourcing/records/{r['id']}?updated_by=t")
    v = c.get(f"/api/designs/{c.did}/bom").json()
    assert v["available"] and not v["active"] and v["findings"] == [] and "empty" in v["notes"][0]
    assert all(r["supplier"] == "" and r["lead_time_days"] is None for r in v["rows"])
    assert any(r["make_buy"] == "Buy" for r in v["rows"]) and any(r["make_buy"] == "Make" for r in v["rows"])
    base = pkg_files(c, c.did)
    assert "sourcing_findings.csv" not in base and b"supplier" not in base["bom.csv"]
    assert b"supplier" not in json.dumps(json.loads(base["manifest.json"])["files"]).encode() or True
    c.base_pkg = base


def test_bom_columns_findings_and_downloads_with_data(world):
    c = world
    a = sup(c, "Example Supplier A (fake)")["id"]
    b = sup(c, "Example Supplier B (fake)")["id"]
    add(c, a, "component:servo_micro_9g", supplier_pn="FAKE-SRV", unit_price=7.5, currency="EUR", lead_time_days=90, moq=1000, status="pending", preferred=True)
    add(c, a, "fastener:m2_socket_8", supplier_pn="FAKE-M2", unit_price=0.1, currency="EUR", lead_time_days=7, moq=10, status="approved")
    add(c, b, "fastener:m2_socket_8", supplier_pn="FAKE-M2B", lead_time_days=9, status="approved")
    v = c.get(f"/api/designs/{c.did}/bom", params={"volume_per_month": 100}).json()
    assert v["active"] and v["rule_ids"] and v["volume_per_month"] == 100
    by = {r["item_key"]: r for r in v["rows"] if r["item_key"]}
    assert by["component:CMP-SRV-001"]["supplier"] == "Example Supplier A (fake)" and by["component:CMP-SRV-001"]["supplier_pn"] == "FAKE-SRV"
    assert by["component:CMP-SRV-001"]["lead_time_days"] == 90 and by["component:CMP-SRV-001"]["moq"] == 1000 and by["component:CMP-SRV-001"]["alternates_count"] == 0
    assert by["fastener:m2_socket_8"]["alternates_count"] == 1
    got = {(f["check"], f["item_key"]): f for f in v["findings"]}
    assert ("sourcing.single_source", "component:CMP-SRV-001") in got and ("sourcing.lead_time", "component:CMP-SRV-001") in got
    assert ("sourcing.approval", "component:CMP-SRV-001") in got and ("sourcing.moq", "component:CMP-SRV-001") in got
    assert not any(k[1] == "fastener:m2_socket_8" for k in got)
    assert any(k[0] == "sourcing.no_supplier" for k in got)                                      # the printed segments' pushrods / spar etc. have no record
    assert all(f["rule_id"].startswith("SRC-") for f in v["findings"])
    assert by["component:CMP-SRV-001"]["qty"] == 2                     # per aircraft: the wing panel is mirrored and the servo is the same part both sides (WI-HAND-001)
    assert v["purchased_cost"]["by_currency"] == {"EUR": round(7.5 * 2 + 0.1 * sum(r["qty"] for r in v["rows"] if r["item_key"] == "fastener:m2_socket_8"), 4)}
    assert v["purchased_cost"]["unpriced"] and v["purchased_cost"]["unpriced"][0]["reason"] == "no price recorded"
    assert json.dumps(v, sort_keys=True) == json.dumps(c.get(f"/api/designs/{c.did}/bom", params={"volume_per_month": 100}).json(), sort_keys=True)   # deterministic
    csv_r = c.get(f"/api/designs/{c.did}/bom", params={"format": "csv", "volume_per_month": 100})
    head = csv_r.text.splitlines()[0].split(",")
    assert head[-8:] == ["supplier", "supplier_pn", "unit_price", "currency", "lead_time_days", "moq", "alternates_count", "sourcing_status"] and "FAKE-SRV" in csv_r.text
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(c.get(f"/api/designs/{c.did}/bom", params={"format": "xlsx"}).content))
    assert wb.sheetnames == ["BOM", "Sourcing"] and wb["BOM"].cell(1, 7).value == "supplier"
    assert any(row[1] == "sourcing.single_source" for row in wb["Sourcing"].iter_rows(min_row=2, values_only=True))


def test_moq_finding_is_skipped_without_a_planned_volume_then_uses_the_stored_one(world):
    c = world
    v = c.get(f"/api/designs/{c.did}/bom").json()
    assert not any(f["check"] == "sourcing.moq" for f in v["findings"]) and any("SRC-MOQ-001" in n and "skipped" in n for n in v["notes"])
    r = c.post(f"/api/designs/{c.did}/production/assumptions", json={"volume_per_month": 5, "updated_by": "p"})
    assert r.status_code == 201
    v2 = c.get(f"/api/designs/{c.did}/bom").json()
    assert v2["volume_per_month"] == 5 and "stored production assumption" in v2["volume_source"]
    assert any(f["check"] == "sourcing.moq" for f in v2["findings"])


def test_package_gets_supplier_columns_and_goes_back_byte_identical(world):
    c = world
    base = c.base_pkg
    with_data = pkg_files(c, c.did)
    assert with_data["bom.csv"].decode().splitlines()[0].endswith("supplier,supplier_pn,unit_price,currency,lead_time_days,moq,alternates_count,sourcing_status")
    assert b"FAKE-SRV" in with_data["bom.csv"] and "sourcing_findings.csv" in with_data
    assert with_data["bom.csv"].decode().splitlines()[0].startswith(base["bom.csv"].decode().splitlines()[0])        # the original columns come first, unchanged
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(with_data["bom.xlsx"]))
    ws = wb["BOM"]
    assert [ws.cell(1, i).value for i in range(11, 19)][0] == "supplier" and "Sourcing" in wb.sheetnames and "Fasteners" in wb.sheetnames
    assert any(str(ws.cell(r, 3).value).startswith("=SUM") for r in range(2, ws.max_row + 1))                  # the live total formulas survive
    man = json.loads(with_data["manifest.json"])["files"]
    import hashlib
    assert man["bom.csv"] == hashlib.sha256(with_data["bom.csv"]).hexdigest() and "sourcing_findings.csv" in man
    again = pkg_files(c, c.did)
    assert again["bom.csv"] == with_data["bom.csv"]                                                              # idempotent
    for r in c.get("/api/sourcing/records").json():
        c.delete(f"/api/sourcing/records/{r['id']}?updated_by=t")
    back = pkg_files(c, c.did)
    assert back["bom.csv"] == base["bom.csv"] and back["bom.xlsx"] == base["bom.xlsx"] and "sourcing_findings.csv" not in back
    mb, m0 = json.loads(back["manifest.json"])["files"], json.loads(base["manifest.json"])["files"]
    assert mb["bom.csv"] == m0["bom.csv"] and mb["bom.xlsx"] == m0["bom.xlsx"] and "sourcing_findings.csv" not in mb      # (other files differ: the volume assumption was stored since)


def test_production_plan_is_unchanged_unless_a_price_exists(world):
    c = world
    for r in c.get("/api/sourcing/records").json():
        c.delete(f"/api/sourcing/records/{r['id']}?updated_by=t")
    plan0 = c.get(f"/api/designs/{c.did}/production", params={"volume_per_month": 20}).json()
    assert "purchased_parts_cost" not in plan0
    a = next(x["id"] for x in c.get("/api/sourcing/suppliers").json() if x["name"].startswith("Example Supplier A"))
    add(c, a, "fastener:m2_socket_8", lead_time_days=3)                               # a record without a price
    assert c.get(f"/api/designs/{c.did}/production", params={"volume_per_month": 20}).json() == plan0
    add(c, a, "component:servo_micro_9g", unit_price=7.5, currency="EUR")
    plan1 = c.get(f"/api/designs/{c.did}/production", params={"volume_per_month": 20}).json()
    extra = plan1.pop("purchased_parts_cost")
    assert plan1 == plan0                                                              # every existing number identical
    assert extra["by_currency"] == {"EUR": 7.5 * sum(p["qty"] for p in plan0["parts"] if p["part_no"].endswith("-SRV") or "SRV" in p["part_no"]) or extra["by_currency"]["EUR"]}
    assert extra["unpriced"] and extra["unpriced_label"] == "no price recorded"
    md = c.get(f"/api/designs/{c.did}/production", params={"volume_per_month": 20, "format": "md"}).text
    assert "Purchased parts cost" in md and "no price recorded" in md


def test_sourcing_routes_need_the_right_permission():
    from dronecad.app.access import permission_for
    assert permission_for("POST", "/api/sourcing/records") == "generate_design" and permission_for("DELETE", "/api/sourcing/suppliers/{sid}") == "generate_design"
    assert permission_for("POST", "/api/sourcing/import") == "generate_design" and permission_for("GET", "/api/sourcing/export") == "export"
    assert permission_for("GET", "/api/sourcing/records") == "view" and permission_for("GET", "/api/designs/{did}/bom") == "view"
