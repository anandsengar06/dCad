"""The mounts check: the pure orchestrator behind POST /api/designs/{id}/mounts/check (docs/MOUNTS.md).

`run_check(ctx, raw)` takes a `Context` (rule set, obstacles taken from the design, the user's own point masses, a balance function) and the
request, and returns ONE JSON-able result: per item the sizing contributions (each with its rule id), features, findings, hardware, DFM and print
orientation; the propeller clearance table; keep-out volumes; mass points (the CG before / after); BOM rows; the always-WARN flags. Deterministic.
Nothing is stored or changed; the app layer stores the request and the derived mass points only when a person asks for it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from dronecad.mass.balance import BalanceError, PointMass
from dronecad.rules.cr_common import require_mounts

from . import DISCLAIMER, MountError
from . import build as build_mod
from . import clearance as clr_mod
from . import dfm as dfm_mod
from .inputs import r1, rl
from .request import parse_request

CODE_VERSION = 1
RANK = {"FAIL": 3, "WARN": 2, "PASS": 1, "INFO": 0}


@dataclass
class Context:
    rs: object
    obstacles: list[dict] = field(default_factory=list)          # from the design parts: {name, kind, box_mm, source}
    point_masses: list[PointMass] = field(default_factory=list)  # the user's own (NOT the derived mount masses)
    balance: Callable[[list[PointMass]], dict] | None = None
    notes: list[str] = field(default_factory=list)
    fingerprint: dict = field(default_factory=dict)


def canonical(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def input_hash(req: dict, ctx: Context) -> str:
    return hashlib.sha256(canonical({"v": CODE_VERSION, "request": req, "ruleset": ctx.rs.ruleset_id, "obstacles": ctx.obstacles, "context": ctx.fingerprint}).encode()).hexdigest()


def part_no(it: dict) -> str:
    return f"MNT-{it['id'].upper()}"


def _hw_mass_g(rows) -> tuple[float, bool]:
    tot, unknown = 0.0, False
    for r in rows:
        if r["mass_g_each"] is None:
            unknown = True
        else:
            tot += r["qty"] * r["mass_g_each"]
    return tot, unknown


def mass_points(builts: list, mf) -> tuple[list[dict], list[str]]:
    """Derived point masses (aircraft frame, mm / g). The printed part's centre comes from the solid; the rest from the entered dimensions."""
    pts, notes = [], []
    for b in builts:
        it = b.item
        x, y, z, o = b.frame
        o = np.asarray(o, float)
        hw, unk = _hw_mass_g(b.hardware)
        if unk:
            notes.append(f"{it['id']}: the host screws have no length yet, so their mass is not in the mount's mass point.")
        c = b.shape.Center()
        m_part = b.mass_kg * 1000.0
        tot = m_part + hw
        cg = (np.array([c.x, c.y, c.z]) * m_part + o * hw) / tot if tot > 0 else o
        pts.append({"name": f"Mount {it['id']}", "mass_g": r1(tot, 3), "pos_mm": rl(cg), "source": "generated printed part + screws", "rule_id": mf.motor_mount.rule_id if it["kind"] == "motor" else mf.gear_mount.rule_id})
        if it["kind"] == "motor":
            M, P = it["motor"], it["prop"]
            pts.append({"name": f"Motor {it['id']}", "mass_g": M["mass_g"], "pos_mm": rl(o + z * (b.t_mm + M["can_height_mm"] / 2)), "source": "user-entered motor mass", "rule_id": mf.motor_mount.rule_id})
            pts.append({"name": f"Prop {it['id']}", "mass_g": P["mass_g"], "pos_mm": rl(o + z * b.info["prop_plane_height_mm"]), "source": "user-entered propeller mass", "rule_id": mf.motor_mount.rule_id})
        else:
            L, w = it["leg"], it.get("wheel")
            leg_len = b.info["leg_length_mm"]
            pts.append({"name": f"Leg {it['id']}", "mass_g": L["mass_g"], "pos_mm": rl(o + z * (b.t_mm + leg_len / 2)), "source": "user-entered leg mass", "rule_id": mf.gear_mount.rule_id})
            if w and w["mass_g"] > 0:
                pts.append({"name": f"Wheel {it['id']}", "mass_g": w["mass_g"], "pos_mm": rl(o + z * (it["contact_below_pad_mm"] - w["radius_mm"])), "source": "user-entered wheel mass", "rule_id": mf.gear_mount.rule_id})
    for p in pts:
        if len(p["name"]) > 80:
            p["name"] = p["name"][:80]
    return pts, notes


def bom_rows(builts: list, printer, mf) -> list[dict]:
    rows = []
    for b in builts:
        it = b.item
        rows.append({"part_no": part_no(it), "item": it["id"], "name": f"{'Motor' if it['kind'] == 'motor' else 'Landing gear'} mount {it['label'] or it['id']}", "qty": 1, "make_buy": "make",
                     "process": f"print ({printer.id})", "material_id": it["material_id"], "mass_g_each": r1(b.mass_kg * 1000, 3), "rule_id": mf.motor_mount.rule_id if it["kind"] == "motor" else mf.gear_mount.rule_id,
                     "source": "generated", "supplier": None, "note": b.mass_note})
        for h in b.hardware:
            rows.append({"part_no": f"{part_no(it)}-HW", "item": it["id"], "name": h["name"], "qty": h["qty"], "make_buy": "buy", "process": "standard part", "material_id": None,
                         "mass_g_each": h["mass_g_each"], "rule_id": h["rule_id"], "source": "mounts.yaml fastener table (placeholder mass)", "supplier": None, "note": h["note"]})
        if it["kind"] == "motor":
            rows.append({"part_no": f"{part_no(it)}-MOT", "item": it["id"], "name": f"Motor ({it['motor']['can_diameter_mm']:g} mm can) as entered", "qty": 1, "make_buy": "buy", "process": "purchased",
                         "material_id": None, "mass_g_each": it["motor"]["mass_g"], "rule_id": None, "source": "user-entered", "supplier": None, "note": "No supplier or datasheet data is held; add it in the sourcing directory."})
            rows.append({"part_no": f"{part_no(it)}-PRP", "item": it["id"], "name": f"Propeller {it['prop']['diameter_mm'] / 25.4:.1f} in as entered", "qty": 1, "make_buy": "buy", "process": "purchased",
                         "material_id": None, "mass_g_each": it["prop"]["mass_g"], "rule_id": None, "source": "user-entered", "supplier": None, "note": "No supplier or datasheet data is held."})
        else:
            rows.append({"part_no": f"{part_no(it)}-LEG", "item": it["id"], "name": f"Leg tube {it['leg']['od_mm']:g} mm OD as entered", "qty": 1, "make_buy": "buy", "process": "purchased", "material_id": None,
                         "mass_g_each": it["leg"]["mass_g"], "rule_id": None, "source": "user-entered", "supplier": None, "note": "No supplier or datasheet data is held."})
            if it.get("wheel"):
                rows.append({"part_no": f"{part_no(it)}-WHL", "item": it["id"], "name": f"Wheel radius {it['wheel']['radius_mm']:g} mm as entered", "qty": 1, "make_buy": "buy", "process": "purchased",
                             "material_id": None, "mass_g_each": it["wheel"]["mass_g"], "rule_id": None, "source": "user-entered", "supplier": None, "note": "No supplier or datasheet data is held."})
    return rows


def _cg_view(rep: dict) -> dict:
    dt = rep.get("design_target")
    return {"total_mass_g": rep["total_mass_g"], "cg_mm": rep["cg_mm"], "cg_pct_mac": rep["cg_pct_mac"],
            "design_target": None if not dt or not dt.get("evaluable") else {"target_x_mm": dt["target_x_mm"], "band_x_mm": dt["band_x_mm"], "error_mm": dt["error_mm"], "within_tolerance": dt["within_tolerance"], "verdict": dt["verdict"]}}


def _cg_findings(rep: dict, which: str) -> list[dict]:
    keep = [f for f in rep["findings"] if f["check"] in ("balance.cg_envelope", "balance.design_target", "balance.design_target_envelope", "balance.cg_lateral")]
    return [{"check": f"mount.cg.{which}", "status": f["status"], "rule_id": f["rule_id"], "rule_version": f.get("rule_version"), "message": f"CG {which}: {f['message']}",
             "suggested_fix": f.get("suggested_fix", ""), "details": {"source_check": f["check"], "cg_mm": rep["cg_mm"], "total_mass_g": rep["total_mass_g"]}} for f in keep]


def double_count(ctx: Context, own_names) -> list[dict]:
    mf = ctx.rs.mounts
    words = ("motor", "prop", "wheel", "gear", "leg", "mount")
    hits = [p.name for p in ctx.point_masses if any(w in p.name.lower() for w in words) and p.name not in own_names]
    if not hits:
        return []
    return [{"check": "mount.double_count", "status": "WARN", "rule_id": mf.defaults.rule_id, "rule_version": mf.defaults.version,
             "message": f"Your own point masses {', '.join(repr(h) for h in hits)} may already stand for a motor, propeller, wheel or gear: the mount masses would be counted twice.",
             "suggested_fix": "Delete or reduce those point masses before applying the mount masses to the balance.", "details": {"names": hits}}]


def run_check(ctx: Context, raw: dict) -> dict:
    rs = ctx.rs
    mf = require_mounts(rs)
    req = parse_request(raw, rs)
    printer = rs.printer(req["printer_id"])
    proc = rs.process("print")
    obstacles = [dict(o, source="user") for o in req["obstacles"]] + (list(ctx.obstacles) if req["use_design_parts"] else [])
    builts = [build_mod.build(it, rs, proc) for it in req["items"]]
    findings, items_out = [], []
    for b in builts:
        for f in b.findings:
            f["item"] = b.item["id"]
        findings += b.findings
        bb = [r1(v) for v in build_mod._world_box(b.shape)]
        dfm = dfm_mod.run(b, rs, printer, proc, req["volume_per_month"], part_no(b.item)) if req["dfm"] else {"computed": False, "skipped": True}
        if dfm.get("computed"):
            for f in dfm["plan"]["findings"]:
                findings.append({"check": f["check"], "status": f["status"], "rule_id": f.get("rule_id"), "rule_version": None, "message": f"{b.item['id']}: {f['message']}",
                                 "suggested_fix": f.get("suggested_fix", ""), "details": {"item": b.item["id"], "process": f.get("process")}, "item": b.item["id"]})
        elif not dfm.get("skipped"):
            findings.append({"check": "mount.dfm", "status": "WARN", "rule_id": None, "rule_version": None, "message": f"{b.item['id']}: DFM not computed: {dfm['error']['message']}",
                             "suggested_fix": dfm["error"]["hint"], "details": dfm["error"], "item": b.item["id"]})
        items_out.append({"id": b.item["id"], "kind": b.item["kind"], "label": b.item["label"], "part_no": part_no(b.item), "attach": (b.item.get("attach") or {}).get("type") or "gear pad",
                          "thickness_mm": r1(b.t_mm), "mass_g": r1(b.mass_kg * 1000, 3), "mass_note": b.mass_note, "bbox_mm": bb, "contributions": b.contributions,
                          "features": [{"kind": f.kind, "rule_id": f.rule_id, "rule_version": f.rule_version, "params": f.params, "location_mm": f.location_mm} for f in b.features],
                          "info": b.info, "hardware": b.hardware, "findings": b.findings, "dfm": dfm, "position_mm": rl(b.frame[3]), "axes": {"x": rl(b.frame[0], 4), "y": rl(b.frame[1], 4), "z": rl(b.frame[2], 4)}})
    cl = clr_mod.run(builts, obstacles, req["ground_z_mm"], rs)
    for c in cl["checks"]:
        findings.append(c)
    ko = clr_mod.keepouts(builts, rs)
    pts, pnotes = mass_points(builts, mf)
    notes = list(ctx.notes) + pnotes
    if cl.get("hosts"):
        notes.append("Design part(s) that contain a mount are treated as its host, not as a propeller obstacle: " + ", ".join(cl["hosts"]) + ".")
    findings += double_count(ctx, {p["name"] for p in pts})
    bal = {"before": None, "after": None, "error": None}
    new_pms = [PointMass(p["name"], p["mass_g"] * 1e-3, tuple(v * 1e-3 for v in p["pos_mm"])) for p in pts]
    if ctx.balance is not None:
        try:
            try:
                bal["before"] = _cg_view(ctx.balance(list(ctx.point_masses)))
            except BalanceError as e:
                if e.code != "NO_MASS":
                    raise
                notes.append("The model has no mass or centroid yet, so there is no CG before.")
            rep = ctx.balance(list(ctx.point_masses) + new_pms)
            bal["after"] = _cg_view(rep)
            findings += _cg_findings(rep, "after adding the mounts")
        except BalanceError as e:
            bal["error"] = {"code": e.code, "message": e.message, "hint": e.hint}
            findings.append({"check": "mount.cg", "status": "WARN", "rule_id": None, "rule_version": None, "message": f"CG not computed: {e.message}", "suggested_fix": e.hint, "details": {"code": e.code}})
    for fl in mf.flags:
        findings.append({"check": f"mount.flag.{fl.topic}", "status": "WARN", "rule_id": fl.rule_id, "rule_version": fl.version, "message": fl.text, "suggested_fix": f"Sign-off role: {fl.required_signoff_role}.",
                         "details": {"topic": fl.topic, "required_signoff_role": fl.required_signoff_role}})
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "INFO": 0}
    for f in findings:
        counts[f["status"]] += 1
    overall = max(findings, key=lambda f: RANK[f["status"]])["status"] if findings else "PASS"
    return {"disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "mounts.yaml" in rs.placeholder_files, "rule_ids": {"mounts": [mf.defaults.rule_id, mf.motor_mount.rule_id, mf.tube_clamp.rule_id,
            mf.flange.rule_id, mf.gear_mount.rule_id, mf.prop_clearance.rule_id, mf.keep_out.rule_id]},
            "printer_id": printer.id, "request": req, "items": items_out, "clearance": cl, "keepouts": ko, "mass_points": pts, "balance": bal, "bom": bom_rows(builts, printer, mf),
            "findings": findings, "counts": counts, "overall": overall, "notes": notes,
            "limitations": ["Propeller discs are rigid; obstacle boxes from design parts are bounding boxes (conservative).", "The tube clamp assumes the arm tube ends at the motor; the gear contact point is the entered contact_below_pad_mm.",
                            "Compression is applied vertically (Z) and the same on every gear.", "Rule-checked only: not structural, vibration, thermal or airworthiness analysis."]}
