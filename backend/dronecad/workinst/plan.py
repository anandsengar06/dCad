"""Entry point: work_instructions(parts, rule set, volume, accepted choices, meshes) -> one JSON-able dict with the joint graph,
stations and steps, torque and cure data, line balance, fixtures, quality checkpoints, tests, findings and every rule id used."""
from __future__ import annotations

import copy
import math
from typing import Optional

from . import DISCLAIMER, WorkInstError
from .fixtures import STATION_FIXTURE, fixture_definitions
from .joints import build_joints, key_of
from .parts import WiPart, assign_zones, classify
from .sequence import SUB_ZONES, StepBuilder, fixtures_in_loop, order_nodes, station_steps, takt_seconds

CHECKPOINT_ID_REGEX = r"^QC-[A-Z]{3}-[0-9]{2,}$"      # quality-plan id format (docs/QUALITY_PLAN.md 6), referenced, not imported
STATION_ORDER = ("kitting", "wing_right", "wing_left", "fuselage", "tail", "final", "test")


def apply_handedness(parts: list[WiPart], rs) -> Optional[object]:
    """Mirrored parts: handed (own port part number) or identical (same part, qty x 2) by WI-HAND-001 (generate/handed.py)."""
    from dronecad.generate.handed import hand_of, port_part_no, rule_of
    rule = rule_of(rs)
    for p in parts:
        if not p.mirrored:
            continue
        p.hand, p.hand_basis = hand_of(p, rule)
        p.port_part_no = port_part_no(p.part_no, rule) if p.hand == "handed" else None
    return rule


def port_label(p: WiPart) -> str:
    return f"{p.label or p.name}, port (left)"


def kit_rows(p: WiPart, mirrored_kit: bool) -> list[dict]:
    """Kit-list rows of one part: a handed mirrored part is two rows (starboard + port part number), an identical one qty x 2."""
    row = {"part_no": p.part_no, "label": p.label or p.name, "item": p.item, "qty": p.qty, "category": p.category, "family": p.family, "material_id": p.material_id}
    if not (p.mirrored and mirrored_kit):
        return [row]
    if p.hand == "handed" and p.port_part_no:
        return [dict(row, side="starboard"), dict(row, part_no=p.port_part_no, label=port_label(p), item=(p.item + "P") if p.item else "",
                                                  side="port", mirror_of=p.part_no, model_part_no=p.part_no)]
    return [dict(row, qty=p.qty * 2, side="both")]


def mirror_step(s: dict, by_no: dict) -> dict:
    """A starboard wing step copied for the port station: handed parts take their port part number and label (WI-HAND-001)."""
    s = copy.deepcopy(s)
    swaps = []
    for r in s["parts"]:
        p = by_no.get(r["part_no"])
        if p is not None and p.hand == "handed" and p.port_part_no:
            swaps.append((f"{r['label']} ({p.part_no})", f"{port_label(p)} ({p.port_part_no})"))
            r.update({"part_no": p.port_part_no, "label": port_label(p), "item": (p.item + "P") if p.item else "", "side": "port",
                      "mirror_of": p.part_no, "model_part_no": p.part_no})
    for a, b in swaps:
        s["instructions"] = [i.replace(a, b) for i in s["instructions"]]
    return s


def mirrored_wing_kit(parts) -> bool:
    return any(p.mirrored and p.zone == "wing_right" for p in parts) and not any(p.zone == "wing_left" for p in parts)


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def validate_overrides(w, overrides: Optional[dict]) -> dict:
    """{'PARTA|PARTB': {'method': ..., 'adhesive': ...}} -> normalised; unknown methods / adhesives fail loudly."""
    out = {}
    for k, v in sorted((overrides or {}).items()):
        if not isinstance(v, dict) or "method" not in v:
            raise WorkInstError("BAD_CHOICE", f"Joint choice '{k}' must be an object with a 'method'.", "Example: {\"A|B\": {\"method\": \"snap_fit\"}}.")
        if w.method(v["method"]) is None:
            raise WorkInstError("UNKNOWN_METHOD", f"Joining method '{v['method']}' (joint '{k}') has no rule in workinst.yaml.",
                                f"Use one of: {', '.join(m.method for m in w.joining_methods)}.")
        if v.get("adhesive") and w.adhesive(v["adhesive"]) is None:
            raise WorkInstError("UNKNOWN_ADHESIVE", f"Adhesive '{v['adhesive']}' (joint '{k}') is not defined in workinst.yaml.",
                                f"Use one of: {', '.join(a.id for a in w.adhesives)}.")
        parts = k.split("|")
        if len(parts) != 2:
            raise WorkInstError("BAD_CHOICE", f"Joint key '{k}' must be 'PARTA|PARTB'.", "Copy the joint key from the joint list.")
        out[key_of(*parts)] = dict(v)
    return out


def work_instructions(parts: list[WiPart], rs, *, volume_per_month: float, overrides: Optional[dict] = None, meshes: Optional[dict] = None,
                      balance: Optional[dict] = None, title: str = "", contact_cache: Optional[dict] = None,
                      gen_joints: Optional[list] = None) -> dict:
    w = rs.workinst
    if w is None:
        raise WorkInstError("WORKINST_RULES_MISSING", f"Rule set {rs.ruleset_id} has no workinst.yaml, so joining methods, torque values, "
                            "cure times, stations and fixtures are not defined.",
                            "Add config/rules/workinst.yaml (shipped with DroneCAD) through the rule approval flow.")
    if not parts:
        raise WorkInstError("NO_PARTS", "There are no parts to assemble.", "Confirm the upload (or wait for the design to be READY) first.")
    if not (volume_per_month > 0) or volume_per_month > 10_000_000:
        raise WorkInstError("BAD_VOLUME", f"Volume {volume_per_month!r} aircraft/month is not usable.", "Give a positive number up to 10,000,000.")
    ov = validate_overrides(w, overrides)
    known = {p.part_no for p in parts}
    for k in ov:
        miss = [x for x in k.split("|") if x not in known]
        if miss:
            raise WorkInstError("UNKNOWN_PART", f"Joint choice '{k}' names part(s) {', '.join(miss)} that are not in this assembly.",
                                "Copy the joint key from the joint list of this design / upload.")
    parts = sorted(parts, key=lambda p: p.part_no)
    classify(parts, w.classification)
    assign_zones(parts, w.zoning)
    hand_rule = apply_handedness(parts, rs)
    by_no = {p.part_no: p for p in parts}
    findings: list[dict] = []
    joints, jf, hosts = build_joints(parts, w, ov, meshes, contact_cache, getattr(rs, "cnc", None), gen_joints)
    findings += jf
    # hardware joining two zones moves to final assembly; joints between zones are made there
    for p in parts:
        if p.hardware:
            zs = {by_no[h].zone for h in hosts.get(p.part_no, [])}
            if len(zs) > 1:
                p.zone = "final"
    for j in joints:
        zs = {by_no[j["a"]].zone, by_no[j["b"]].zone} | {by_no[h].zone for h in j["hardware"]}
        j["zone"] = zs.pop() if len(zs) == 1 else "final"
    joints.sort(key=lambda j: (STATION_ORDER.index(j["zone"]), j["a"], j["b"]))
    for i, j in enumerate(joints, 1):
        j["id"] = f"J{i:03d}"
        j["key"] = key_of(j["a"], j["b"])
    takt = takt_seconds(rs, volume_per_month)
    if takt is None:
        findings.append({"status": "WARN", "check": "workinst.takt", "code": "WI_NO_TAKT", "rule_id": None, "part_no": None,
                         "message": "No dfm_processes.yaml in the rule set: the takt (DFM-PLANT-001) is unknown, so the line balance and the "
                                    "cure-driven fixture counts are not computed.", "hint": "Add config/rules/dfm_processes.yaml."})
    sb = StepBuilder(w, rs, by_no, findings, takt)
    mirrored_wing = any(p.mirrored and p.zone == "wing_right" for p in parts) and not any(p.zone == "wing_left" for p in parts)
    zones_present = {p.zone for p in parts}
    stations: dict[str, dict] = {}
    seq: list[dict] = []

    def new_station(sid):
        s = w.station(sid)
        if s is None:
            raise WorkInstError("STATION_MISSING", f"Station '{sid}' is needed but not defined in workinst.yaml.", "Add it to stations.")
        st = {"id": sid, "code": s.code, "name": s.name, "rule_id": s.rule_id, "rule_version": s.version, "target_time_s": s.target_time_s,
              "fixture_id": STATION_FIXTURE.get(sid), "steps": [], "mirror_of": None}
        stations[sid] = st
        return st
    # kitting
    kit = new_station("kitting")
    for z in STATION_ORDER:
        zp = [p for p in parts if p.zone == z]
        if not zp:
            continue
        q = sum(p.qty for p in zp) * (2 if z == "wing_right" and mirrored_wing else 1)
        mk = z == "wing_right" and mirrored_wing
        kit["steps"].append({"title": f"Pick the {z.replace('_', ' ')} kit" + (" (starboard + port mirror parts)" if mk else ""),
                             "parts": [r for p in sorted(zp, key=lambda p: p.part_no) for r in kit_rows(p, mk)],
                             "joints": [], "methods": [], "tools": ["Kit tray with labelled pockets"], "torque": [], "adhesives": [],
                             "instructions": [f"Pick {q} item(s) into the {z.replace('_', ' ')} pockets of the kit tray; check part numbers against the list."],
                             "verification": ["Kit complete: every pocket filled, part numbers match."], "ppe": [], "time_s": _r(q * w.labour.kitting_per_part_s, 1),
                             "fixture_id": None, "rule_ids": sorted({w.labour.rule_id, kit["rule_id"], w.classification.rule_id}
                                                                    | ({hand_rule.rule_id} if mk and hand_rule is not None else set())), "qc": [], "after": []})
    # machined parts: receive, deburr, inspect, finish check, prepare for joining (cnc.yaml CNC-WI-001)
    mach = [p for p in parts if p.family == "machined"]
    cnc = getattr(rs, "cnc", None)
    if mach and cnc is not None:
        ms = cnc.machined_part_steps
        q = sum(p.qty * (2 if p.mirrored and mirrored_wing_kit(parts) else 1) for p in mach)
        kit["steps"].append({"title": f"Prepare {len(mach)} machined part type(s) for assembly",
                             "parts": [{"part_no": p.part_no, "label": p.label or p.name, "item": p.item, "qty": p.qty, "category": p.category,
                                        "family": p.family, "material_id": p.material_id} for p in mach],
                             "joints": [], "methods": [], "tools": ["Deburring tool", "Thread plug gauges (go / no-go)", "Bore / pin gauges", "IPA and lint-free wipes"],
                             "torque": [], "adhesives": [], "instructions": [f"{s.title}: {s.instruction}" for s in ms.steps],
                             "verification": [s.verification for s in ms.steps], "ppe": ["Cut-resistant gloves for deburring"],
                             "time_s": _r(q * sum(s.time_s for s in ms.steps), 1), "fixture_id": None,
                             "rule_ids": sorted({ms.rule_id, kit["rule_id"], *[r.rule_id for r in cnc.inspection]}), "qc": [], "after": []})
    # printed shop aids made from the generated geometry (shop_aids.py): one kitting step each
    from .shop_aids import cut_gauge_steps, router_template_steps, sleeve_jig_steps
    kit["steps"] += cut_gauge_steps(parts, w) + sleeve_jig_steps(parts, w) + router_template_steps(parts, w)
    installed_before_final: set = set()
    for z in SUB_ZONES + ("final",):
        if z == "wing_left" and mirrored_wing and "wing_right" in stations:
            st = new_station("wing_left")
            st["mirror_of"] = "wing_right"
            st["steps"] = [dict(mirror_step(s, by_no), title=s["title"] + " (port side, mirror image)") for s in stations["wing_right"]["steps"]]
            for s in st["steps"]:
                s["fixture_id"] = st["fixture_id"]
                s["instructions"] = [i.replace(str(stations["wing_right"]["fixture_id"]), str(st["fixture_id"])) for i in s["instructions"]]
                s["instructions"].insert(0, "Mirror image of the starboard wing steps: use the port (mirror) parts and the port cradle."
                                         + (f" Handed parts have their own port part numbers ({hand_rule.rule_id})." if hand_rule is not None else ""))
                if hand_rule is not None:
                    s["rule_ids"] = sorted(set(s["rule_ids"]) | {hand_rule.rule_id})
            continue
        nodes = [p for p in parts if p.zone == z]
        zj = [j for j in joints if j["zone"] == z]
        if not nodes and not zj:
            continue
        st = new_station(z)
        order, preds = order_nodes(nodes, w, hosts, by_no)
        for i, n in enumerate(order, 1):
            seq.append({"part_no": n, "station": z, "position": i, "category": by_no[n].category,
                        "after": [{"part_no": u, "rule_id": r} for u, r in preds.get(n, [])[:6]], "after_count": len(preds.get(n, []))})
        installed0 = installed_before_final if z == "final" else set()
        st["steps"] = station_steps(sb, st, order, preds, zj, installed0, w.labour.max_parts_per_step_count)
        if z != "final":
            installed_before_final |= {p.part_no for p in nodes}
        if z == "final" and mirrored_wing:
            for s in st["steps"]:
                if any(by_no[j_["a"]].mirrored or by_no[j_["b"]].mirrored for j_ in joints if j_["id"] in s["joints"]):
                    hp = [by_no[r["part_no"]] for r in s["parts"] if r["part_no"] in by_no and by_no[r["part_no"]].hand == "handed"]
                    s["instructions"].append("Repeat this step for the port (mirror) wing."
                                             + (" Use the port parts: " + ", ".join(f"{port_label(p)} ({p.port_part_no})" for p in hp) + "." if hp else ""))
                    s["time_s"] = _r(s["time_s"] * 2, 1)
    # tests
    tst = new_station("test")
    has_servo = any(p.category == "component" and "servo" in (p.part_no + " " + p.name + " " + p.label).lower() for p in parts)
    has_cs = any(p.category in ("control_surface", "hinge_pin") for p in parts)
    for t in w.tests:
        if (t.applies_to == "servos" and not has_servo) or (t.applies_to == "control_surfaces" and not has_cs):
            continue
        instr = [t.instruction]
        if t.id == "cg_balance" and balance:
            e = balance.get("envelope") or {}
            if balance.get("cg_pct_mac") is not None:
                instr.append(f"Design CG (balance module, modelled parts + point masses): {balance['cg_pct_mac']:.1f} % MAC; allowed "
                             f"{e.get('forward_limit_pct_mac')}-{e.get('aft_limit_pct_mac')} % MAC ({e.get('rule_id')}). The measured value is the plant's.")
            elif balance.get("cg_mm"):
                instr.append(f"Design CG (modelled parts): [{', '.join(f'{v:.1f}' for v in balance['cg_mm'])}] mm; no % MAC: {balance.get('no_mac_reason')}.")
            if balance.get("total_mass_g") is not None:
                instr.append(f"Design mass (estimate): {balance['total_mass_g']:.1f} g.")
        elif t.id == "cg_balance":
            instr.append("Balance limits: see BAL-CG-001 (the balance report is available for designs).")
        tst["steps"].append({"title": t.name, "parts": [], "joints": [], "methods": [], "tools": [], "torque": [], "adhesives": [],
                             "instructions": instr, "verification": [f"Record the result on the traveller ({t.rule_id})."], "ppe": [],
                             "time_s": t.time_s, "fixture_id": tst["fixture_id"], "rule_ids": sorted({t.rule_id, *t.references, tst["rule_id"]}),
                             "qc": [], "after": [], "test_id": t.id})
    # number steps, station work content, cure data
    ordered = [stations[s] for s in STATION_ORDER if s in stations]
    for st in ordered:
        for i, s in enumerate(st["steps"], 1):
            s["no"] = i
            s["id"] = f"{st['code']}-{i:02d}"
        st["work_s"] = _r(sum(s["time_s"] for s in st["steps"]), 1)
        clamps = [a["fixture_clamp_s"] for s in st["steps"] for a in s["adhesives"]]
        cures = [a["full_cure_h"] for s in st["steps"] for a in s["adhesives"]]
        st["max_fixture_clamp_s"] = max(clamps) if clamps else 0.0
        st["max_full_cure_h"] = max(cures) if cures else 0.0
    # line balance
    bal = w.labour.line_balance_pct / 100.0
    total = sum(st["work_s"] for st in ordered)
    for st in ordered:
        b = {"takt_s": _r(takt, 1), "work_s": st["work_s"], "target_time_s": st["target_time_s"]}
        if takt:
            par = max(1, math.ceil(st["work_s"] / (takt * bal) - 1e-9)) if st["work_s"] > 0 else 1
            b.update({"parallel_stations": par, "utilisation_pct": _r(st["work_s"] / (par * takt) * 100, 1),
                      "fixtures_in_loop": fixtures_in_loop(st["max_fixture_clamp_s"], takt),
                      "wip_units_curing": fixtures_in_loop(st["max_full_cure_h"] * 3600, takt)})
        st["balance"] = b
        if st["work_s"] > st["target_time_s"] + 1e-9:
            findings.append({"status": "WARN", "check": "workinst.station_time", "code": "WI_STATION_OVER_TARGET", "rule_id": st["rule_id"], "part_no": None,
                             "message": f"{st['name']}: work content {st['work_s'] / 60:.1f} min exceeds its target time {st['target_time_s'] / 60:g} min.",
                             "hint": "Split the station, move steps to sub-assembly stations, or update the placeholder target time after a timed pilot build."})
        if takt and b.get("fixtures_in_loop", 0) > w.labour.max_fixtures_warn_count:
            findings.append({"status": "WARN", "check": "workinst.fixtures", "code": "WI_CURE_FIXTURES_HIGH", "rule_id": w.labour.rule_id, "part_no": None,
                             "message": f"{st['name']}: {b['fixtures_in_loop']} fixtures in the loop (fixture-clamp {st['max_fixture_clamp_s'] / 60:g} min / takt {takt / 60:.2f} min).",
                             "hint": "Use a faster-cure or heat-assisted adhesive, snap / weld / mechanical joints or moulded-in inserts (docs/MASS_PRODUCTION.md 15.4)."})
    line = {"takt_s": _r(takt, 1), "takt_min": _r(takt / 60, 2) if takt else None, "volume_per_month": volume_per_month,
            "total_work_s": _r(total, 1), "line_balance_pct": w.labour.line_balance_pct,
            "takt_rule_id": rs.dfm.plant.rule_id if rs.dfm else None, "labour_rule_id": w.labour.rule_id}
    if takt:
        n = sum(st["balance"]["parallel_stations"] for st in ordered)
        line.update({"operators_on_line": _r(total / takt / bal, 1), "workstations": n,
                     "line_efficiency_pct": _r(total / (n * takt) * 100, 1), "bottleneck": max(ordered, key=lambda s: (s["work_s"], s["id"]))["id"],
                     "formula": "takt = shifts x hours x days / aircraft per month (DFM-PLANT-001); parallel stations = ceil(work / (takt x line balance)); "
                                "fixtures in the loop = fixture-clamp time / takt; curing WIP = full cure / takt"})
    # fixtures
    fixtures = fixture_definitions(parts, stations, hosts, rs, w, takt, meshes, mirrored_wing, balance)
    # quality checkpoints (handed to the inspection plan)
    q = w.quality
    qc_methods = set(q.checkpoint_methods)
    checkpoints = []
    for st in ordered:
        n = 0
        for s in st["steps"]:
            kinds = [m for m in s["methods"] if m in qc_methods] + (["test"] if s.get("test_id") else [])
            for m in kinds:
                n += 1
                cid = f"{q.prefix}-{st['code']}-{n:02d}"
                mr = w.method(m)
                chars = mr.verification if mr else f"Test result within limits ({', '.join(s['rule_ids'])})."
                if m == "screw":
                    tv = [f"{t['part_no']}: {t['torque_n_m']:g} N m +/- {t['tolerance_pct']:g} %" if not t["missing"] else f"{t['part_no']}: torque NOT DEFINED" for t in s["torque"]]
                    chars += " Torque: " + "; ".join(tv) + "." if tv else ""
                if m == "bond":
                    chars += " " + "; ".join(f"{a['name']}: clamp {a['fixture_clamp_s'] / 60:g} min, full cure {a['full_cure_h']:g} h" for a in s["adhesives"]) + "."
                checkpoints.append({"id": cid, "station": st["code"], "step": s["id"], "kind": m, "characteristic": chars.strip(),
                                    "parts": [p["part_no"] for p in s["parts"]], "joints": s["joints"], "rule_ids": sorted({q.rule_id, *s["rule_ids"]}),
                                    "acceptance": "TO BE DEFINED BY THE INSPECTION PLAN", "owner": "quality (inspection plan)",
                                    "quality_station": "FIN" if st["id"] == "test" else "ASM"})
                s["qc"].append(cid)
        gid = f"{q.prefix}-{st['code']}-00"
        checkpoints.append({"id": gid, "station": st["code"], "step": None, "kind": "gate", "characteristic": f"{st['name']} gate: every step signed off, "
                            f"every checkpoint of the station recorded, no open nonconformance.", "parts": [], "joints": [], "rule_ids": [q.rule_id, st["rule_id"]],
                            "acceptance": "TO BE DEFINED BY THE INSPECTION PLAN", "owner": "quality (inspection plan)",
                            "quality_station": "FIN" if st["id"] == "test" else "ASM"})
        st["gate"] = gid
    # parts and joints out
    for j in joints:
        a, b = by_no[j["a"]], by_no[j["b"]]
        j["a_label"], j["b_label"] = a.label or a.name, b.label or b.name
        j["station"] = stations[j["zone"]]["code"] if j["zone"] in stations else None
        j["step"] = next((s["id"] for st in ordered for s in st["steps"] if j["id"] in s["joints"]), None)
    rule_ids = sorted({r for st in ordered for s in st["steps"] for r in s["rule_ids"]} | {r for j in joints for r in j["rule_ids"]}
                      | {f["rule_id"] for f in fixtures} | {q.rule_id, w.safety.rule_id, w.joint_inference.rule_id, w.sequencing.rule_id}
                      | ({rs.dfm.plant.rule_id} if rs.dfm else set()))
    findings.sort(key=lambda f: ({"FAIL": 0, "WARN": 1, "PASS": 2}[f["status"]], f["check"], f.get("part_no") or "", f["message"]))
    return {"disclaimer": DISCLAIMER, "title": title, "ruleset_id": rs.ruleset_id, "placeholder_rules": "workinst.yaml" in rs.placeholder_files,
            "volume": {"aircraft_per_month": volume_per_month}, "line": line,
            "safety": {"rule_id": w.safety.rule_id, "general": list(w.safety.general)},
            "parts": [{"part_no": p.part_no, "label": p.label or p.name, "item": p.item, "qty": p.qty, "category": p.category, "family": p.family,
                       "hardware": p.hardware, "zone": p.zone, "mirrored": p.mirrored, "material_id": p.material_id, "rule_id": p.class_rule,
                       "hand": p.hand, "port_part_no": p.port_part_no} for p in parts],
            "handedness": {"rule_id": hand_rule.rule_id if hand_rule is not None else None,
                           "port_suffix": hand_rule.port_suffix if hand_rule is not None else None,
                           "pairs": [{"starboard": p.part_no, "port": p.port_part_no, "basis": p.hand_basis} for p in parts if p.hand == "handed"],
                           "identical": [{"part_no": p.part_no, "basis": p.hand_basis} for p in parts if p.hand == "identical"],
                           "note": ("Only the starboard wing panel is modelled; a handed port part is its mirror image with its own part number."
                                    if hand_rule is not None else "No handedness rule (WI-HAND-001): port copies keep the starboard part number.")},
            "joints": joints,
            "generator_joints": [dict(g, wi_joint=next((j["id"] for j in joints if g["id"] in j.get("generator_joints", [])), None)) for g in (gen_joints or [])],
            "joint_source": ("joints marked 'generator' are the explicit joint list of the generator that made the parts (type, parts, sizing rule, hardware); "
                             "the rest are inferred from touching parts" if gen_joints else
                             "no generator joint list (an upload, or a design made before joint lists): every joint is inferred from touching parts")
                            + f" ({w.joint_inference.rule_id}).",
            "sequence": seq, "stations": ordered, "fixtures": fixtures, "checkpoints": checkpoints,
            "checkpoint_scheme": f"{q.prefix}-<station code>-<nn> per bond / torque / snap / insert / pin / test step, {q.prefix}-<station code>-00 station gate "
                                 f"({q.rule_id}); same format as the quality plan (regex {CHECKPOINT_ID_REGEX}, docs/QUALITY_PLAN.md 6). The assembly station "
                                 "codes (KIT WGR WGL FUS TAL FAS TST) do not collide with the quality-plan stations; quality_station names the quality-plan "
                                 "station (ASM / FIN) whose checkpoints carry the acceptance criteria.",
            "checkpoint_id_regex": CHECKPOINT_ID_REGEX,
            "contact_basis": (f"part surfaces within {w.joint_inference.contact_gap_mm:g} mm (meshes of the stored model), pre-filtered by bounding boxes"
                              if meshes else f"bounding boxes within {w.joint_inference.contact_gap_mm:g} mm (no meshes available: coarser)") + f" ({w.joint_inference.rule_id})",
            "choices": {k: v for k, v in ov.items()}, "findings": findings, "rule_ids_used": rule_ids,
            "methods": [{"method": m.method, "rule_id": m.rule_id, "retains": m.retains} for m in w.joining_methods],
            "adhesive_ids": [a.id for a in w.adhesives],
            "pdf": "not produced: no PDF library (reportlab / weasyprint) is installed; print assembly_work_instructions.md instead"}
