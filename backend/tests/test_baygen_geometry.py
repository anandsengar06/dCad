"""Printable bay generator geometry on a typed host box (no database): hand-checked shell dimensions, single solids, all canopy options, fit-check gauges, determinism.

Host box 0..600 x +-80 x +-60 mm. Pack 100 x 40 x 30 mm pouch (swell: length +2 %, thickness +10 % -> 102 x 40.8 x 33 mm).
PLACEHOLDER rules used: shell wall 2.0, floor 2.4 (BGN-SHL-001); print process minimum wall 0.8 (PRC-PRINT-001); fit-check GO plug = pack - tolerance 0.2 (FIT-GAU-001)."""
import hashlib
import shutil

import pytest

from dronecad.baygen import BayError, canopy as canopy_mod, geo
from dronecad.baygen.bay import build_bay
from dronecad.baygen.generate import check_request_for, generate_set, parse_request
from dronecad.baygen.package import write_set
from dronecad.bay.check import run_check
from dronecad.bay.clearance import BoxHost
from dronecad.rules import load_ruleset

from conftest import CONFIG
from test_bay_check import PACK, make_ctx

HOST = BoxHost([0, -80, -60], [600, 80, 60], "user_box")


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def request(rs, **kw):
    raw = {"check": {"custom": PACK, "position_mm": [300, 0, 0], "swappable": False, "retention": "strap", "connector_check": "skip"}, "fitcheck": False,
           "bay": {"mount": "none", "ribs": False, "cable_channel": False}}
    raw.update(kw)
    return parse_request(raw, rs)


def run(rs, req, host=HOST):
    return run_check(make_ctx(rs, host=host), check_request_for(req))


def size(p):
    b = geo.bbox(p.shape)
    return [b["max"][k] - b["min"][k] for k in range(3)]


@pytest.fixture(scope="module")
def fixed_set(rs):
    req = request(rs)
    res = run(rs, req)
    return req, res, generate_set(res, HOST, rs, req, "007")


def test_fixed_strap_shell_dimensions_by_hand(rs, fixed_set):
    req, res, sr = fixed_set
    assert [p.part_no for p in sr.parts] == ["BAY-007-SHL"]
    shl = sr.parts[0]
    cav = res["envelope"]["body"]                                           # bay envelope from the (hand-checked) bay check
    cx = [cav["max"][k] - cav["min"][k] for k in range(3)]
    # the pocket holds the swollen pack 102 x 40.8 x 33 plus clearances (fore/aft 3, sides 2, print pocket 0.4): never smaller than the pack
    assert cx[0] > 102 and cx[1] > 40.8 and cx[2] > 33
    s = size(shl)
    assert s[1] == pytest.approx(cx[1] + 2 * 2.0, abs=0.05)                  # side walls 2.0 mm each
    assert s[0] == pytest.approx(cx[0] + 2 * 2.0, abs=0.05)                  # end walls
    assert geo.solid_count(shl.shape) == 1
    # mass: PLA solid-print mass of the part = volume x density; positive and below the whole-box mass
    assert 0 < shl.mass_kg < 0.2
    assert sr.summary["printed_mass_g"] == pytest.approx(shl.mass_kg * 1000, abs=0.01)
    # no connector footprint and the check skipped -> a cable hole and a WARN that names BGN-WIN-001; BOM has the strap row as a purchased item with unknown mass
    w = [f for f in sr.findings if f.check == "bay.window"]
    assert w and w[0].status == "WARN" and w[0].rule_id == "BGN-WIN-001"
    straps = [b for b in sr.bom if b["make_buy"] == "Buy"]
    assert straps and all(b["mass_each_g"] is None or b["mass_each_g"] > 0 for b in straps)
    assert [b["part_no"] for b in sr.bom if b["make_buy"] == "Make"] == ["BAY-007-SHL"]
    assert sr.summary["info"]["fitcheck"] is None and sr.fit_items == []


def test_shell_that_does_not_fit_the_host_is_refused_not_shrunk(rs):
    tight = BoxHost([0, -23, -60], [600, 23, 60], "user_box")                # pack envelope 25 wide fits; shell with 2 mm walls does not
    req = request(rs)
    res = run(rs, req, tight)
    if res["fit"]["status"] == "FIT":
        with pytest.raises(BayError) as e:
            generate_set(res, tight, rs, req, "001")
        assert e.value.code == "BAY_SHELL_DOES_NOT_FIT" and e.value.status == 409 and "Nothing was generated" in e.value.message and e.value.hint
    else:
        with pytest.raises(BayError) as e:
            generate_set(res, tight, rs, req, "001")
        assert e.value.code == "BAY_ENVELOPE_DOES_NOT_FIT"


def test_no_host_is_refused(rs):
    req = request(rs)
    res = run(rs, req)
    res = {**res, "fit": {**res["fit"], "status": "NOT_RUN", "rows": []}}
    with pytest.raises(BayError) as e:
        generate_set(res, HOST, rs, req, "001")
    assert e.value.code == "BAY_HOST_UNKNOWN"


def test_swappable_bay_has_tray_rails_key_and_detents(rs):
    req = request(rs, check={"custom": PACK, "position_mm": [300, 0, 0], "swappable": True, "retention": "latch", "connector_check": "skip"})
    res = run(rs, req)
    sr = generate_set(res, HOST, rs, req, "003")
    assert [p.part_no for p in sr.parts] == ["BAY-003-SHL", "BAY-003-TRY"] and all(geo.solid_count(p.shape) == 1 for p in sr.parts)
    tray = next(p for p in sr.parts if p.part_no.endswith("TRY"))
    info = sr.summary["info"]["bay"]["tray"]
    # tray pocket = swollen pack + 2 x print pocket clearance 0.4 on every face
    assert info["inner_mm"][:2] == pytest.approx([102.8, 41.6], abs=0.05)
    # detents: pitch from PBY-TRY-001 along the travel range, the wanted position is one of them
    d = info["detent_positions_x_mm"]
    pitch = rs.payload_bays.tray.detent_pitch_mm
    assert 300.0 in d and all(abs((b - a) - pitch) < 1e-6 for a, b in zip(d, d[1:])) and len(d) >= 2
    # the latch beam must flex by the hook height minus the slide clearance: y = 1.2 - 0.4 = 0.8 mm; eps = 1.5 t y / L^2 = 1.5*1.4*0.8/16^2 = 0.656 %
    sn = [f for f in sr.findings if f.check == "bay.snap_strain"]
    assert sn and "0.66 %" in sn[0].message and "y 0.8" in sn[0].message and sn[0].rule_id == "BGN-LAT-001"
    assert any(f.rule_id and f.status == "PASS" for f in sr.findings if f.check == "bay.tray_interference")
    assert tray.mass_kg > 0


CANOPY_REQ = {"swap_direction": "top", "opening_length_mm": 150.0, "opening_width_mm": 80.0}


@pytest.mark.parametrize("latch", ["magnet_pin", "quarter_turn", "cam", "hook", "screws", "snap"])
def test_every_latch_gives_valid_single_solids(rs, latch):
    req = request(rs, canopy={**CANOPY_REQ, "latch_type": latch, "opening_style": "hinged", "sealing": "drip_lip"})
    res = run(rs, req)
    sr = generate_set(res, HOST, rs, req, "004")
    nos = {p.part_no for p in sr.parts}
    assert {"CAN-004-CVR", "CAN-004-FRM", "CAN-004-TPL"} <= nos
    assert all(geo.solid_count(p.shape) == 1 for p in sr.parts)
    cvr = next(p for p in sr.parts if p.part_no.endswith("CVR"))
    fit = rs.canopy.canopy.fit_clearance_mm                                   # the cover sits in the opening with the fit clearance on each side
    assert size(cvr)[1] == pytest.approx(80.0 - 2 * fit, abs=0.01) and size(cvr)[0] >= 150.0 - 2 * fit - 0.01
    assert sr.extras["canopy_svg"] and sr.extras["canopy_svg"].lstrip().startswith("<svg")
    feats = {f.kind for p in sr.parts for f in p.features}
    assert feats and all(f.rule_id for p in sr.parts for f in p.features)     # every feature traces to a rule id
    if latch == "snap":
        assert any(f.check == "bay.snap_strain" and "snap" in f.message.lower() for f in sr.findings if f.part_no and f.part_no.startswith("CAN"))
    if latch == "magnet_pin":
        assert any(f.status == "WARN" and "magnet" in f.message.lower() for f in sr.findings)         # the magnet thickness is not in the rules: warned, not invented


def test_opening_styles_and_sealing_options(rs):
    out = {}
    for style in ("hinged", "removable"):
        for seal in ("drip_lip", "gasket_groove"):
            req = request(rs, canopy={**CANOPY_REQ, "latch_type": "quarter_turn", "opening_style": style, "sealing": seal})
            res = run(rs, req)
            out[style, seal] = generate_set(res, HOST, rs, req, "005")
    names = lambda sr: " ".join(b["name"].lower() for b in sr.bom)
    assert "pin" in names(out["hinged", "drip_lip"]) and "pin" not in names(out["removable", "drip_lip"])
    assert "gasket" in names(out["hinged", "gasket_groove"]) and "gasket" not in names(out["hinged", "drip_lip"])
    # the gasket groove thickens the frame to keep the print minimum wall (INFO finding with the rule id)
    g = [f for f in out["removable", "gasket_groove"].findings if "groove" in f.message.lower() and f.status == "INFO"]
    assert g and g[0].rule_id
    assert all(geo.solid_count(p.shape) == 1 for sr in out.values() for p in sr.parts)
    # minimum wall report: nothing generated is thinner than the print minimum 0.8 mm
    for sr in out.values():
        mw = [f for f in sr.findings if f.check == "print.min_wall"]
        assert mw and mw[0].status == "PASS"


def test_fitcheck_parts_gauges_and_checklist(rs):
    req = request(rs, fitcheck=True, check={"custom": PACK, "position_mm": [300, 0, 0], "swappable": False, "retention": "strap", "connector_check": "skip"},
                  canopy={**CANOPY_REQ, "latch_type": "magnet_pin", "opening_style": "hinged", "sealing": "drip_lip"})
    res = run(rs, req)
    sr = generate_set(res, HOST, rs, req, "006")
    fit = {p.part_no: p for p in sr.parts if p.part_no.startswith("FIT")}
    assert {"FIT-006-BAY", "FIT-006-DTM", "FIT-006-GGO", "FIT-006-GNG", "FIT-006-STP", "FIT-006-OPN", "FIT-006-CFC"} <= set(fit)
    assert "FIT-006-GCN" not in fit                                          # no connector footprint -> no connector gauge is invented
    ggo, gng = size(fit["FIT-006-GGO"]), size(fit["FIT-006-GNG"])
    # GO plug = swollen pack 102 x 40.8 minus tolerance 0.2 on each size; NO-GO = print pocket 102.8 x 41.6 + margin + tolerance (larger than the pocket)
    gauges = {g["part_no"]: g for g in sr.summary["info"]["fitcheck"]["gauges"]}
    assert gauges["FIT-006-GGO"]["outline_mm"] == pytest.approx([101.8, 40.6], abs=0.05)
    assert gauges["FIT-006-GNG"]["outline_mm"][0] > 102.8 and gauges["FIT-006-GNG"]["outline_mm"][1] > 41.6
    assert ggo[0] < gng[0] and ggo[1] < gng[1]
    # the checklist: mandatory items stay; the two connector items cannot be tested without a footprint
    items = {i["id"]: i for i in sr.fit_items}
    assert [i for i in items if items[i]["mandatory"]] == ["battery_go", "battery_nogo", "connector_footprint", "connector_mating"]
    assert {k for k, v in items.items() if not v["testable"]} == {"connector_footprint", "connector_mating"} and items["connector_footprint"]["blocked_reason"]
    assert "latch" not in items and "tray_travel" not in items and {"canopy_finger", "canopy_latch", "canopy_battery_tool", "bay_mass"} <= set(items)   # fixed bay: no tray items
    # fit-check parts are tools: not in the aircraft mass or the CG items; the time estimate is reported with its rule
    assert sr.summary["printed_mass_g"] == pytest.approx(sum(p.mass_kg for p in sr.parts if not p.part_no.startswith("FIT") and p.kind != "canopy_template") * 1000, abs=0.01)
    assert not any(m["part_no"].startswith("FIT") for m in sr.mass_items)
    te = sr.summary["info"]["fitcheck"]["time_estimate"]
    assert te["hours"] > 0 and te["rule_id"] == "FIT-TIM-001"
    assert all(len(pl["placements"]) <= rs.fitcheck.print_profile.max_parts_per_plate_count for pl in sr.fit_plates) and sr.fit_plates and sr.plates
    assert any(f.rule_id == "FIT-REC-001" or f.rule_id == "BGN-FLG-002" for f in sr.findings) or any(f["rule_id"] == "BGN-FLG-002" for f in sr.extras["flags"])


def test_connector_footprint_adds_a_gauge_and_makes_the_items_testable(rs):
    req = request(rs, fitcheck=True, check={"custom": {**PACK, "connector_id": "xt60"}, "position_mm": [300, 0, 0], "swappable": False, "retention": "strap", "connector_footprint_mm": [30, 10, 10]})
    sr = generate_set(run(rs, req), HOST, rs, req, "008")
    assert any(p.part_no == "FIT-008-GCN" for p in sr.parts)
    assert all(i["testable"] for i in sr.fit_items if i["id"] in ("connector_footprint", "connector_mating"))
    # window sized from the footprint: housing + 2 x BGN-WIN-001 margin 1.5 mm
    win = sr.summary["info"]["bay"]["window"]
    assert win["kind"] == "connector_window" and any(abs(v - 13.0) < 0.05 for v in win["size_mm"])


def test_output_is_deterministic(rs, tmp_path):
    req = request(rs, fitcheck=True, canopy={**CANOPY_REQ, "latch_type": "cam", "opening_style": "hinged", "sealing": "drip_lip"})
    res = run(rs, req)
    meta = {"label": "t", "printer_id": "bambu_h2s", "material_id": "pla", "ruleset_id": rs.ruleset_id, "placeholder_files": [], "input_hash": "x"}
    hashes = []
    for k in range(2):
        sr = generate_set(res, HOST, rs, req, "009")
        man = write_set(tmp_path / f"o{k}", sr, meta)
        hashes.append({n: h for n, h in man["files"].items() if n.endswith((".stl", ".csv", ".md", ".svg")) or n == "README.txt"})
        hashes[-1]["part_hashes"] = man["part_hashes"]
    assert hashes[0] == hashes[1] and len(hashes[0]) > 20
