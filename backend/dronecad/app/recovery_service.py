"""Glue between stored designs and the pure recovery check (dronecad.recovery), plus its API routes (roadmap item 5, docs/RECOVERY.md).

    GET    /api/recovery/presets                latches, directions, obstacle kinds, flags, an ILLUSTRATIVE example
    POST   /api/designs/{id}/recovery/check     run the check (nothing is stored)
    GET    /api/designs/{id}/recovery           the stored recovery request and result summary
    PUT    /api/designs/{id}/recovery           store the request and apply its mass points to the balance (permission / freeze rule of point masses)
    DELETE /api/designs/{id}/recovery           remove it
    GET    /api/designs/{id}/recovery/export    zip: STEP + STL (hatch, bay), bom.csv, keepouts.json, canopy_variant.json, report
    POST   /api/uploads/{id}/recovery/check     check-only against an imported model's part boxes

Propellers from the design's stored Mounts request are used automatically for the deployment-path check. install_recovery(app, st, sm, rules) is the one line main.py needs.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Body, Depends, HTTPException
from fastapi.responses import Response

from dronecad.mass.balance import BalanceError
from dronecad.mounts import MountError
from dronecad.recovery import DISCLAIMER
from dronecad.recovery import check as rcheck
from dronecad.recovery.build import build
from dronecad.rules.cr_common import CrRuleError, require_recovery

from . import mounts_service as ms
from .db import Design, Upload


def presets(rs) -> dict:
    rf = require_recovery(rs)
    printer = rs.printer()
    latches = rs.canopy.enabled_latch_types() if (rf.hatch.use_canopy_rules and rs.canopy is not None) else list(rf.hatch.allowed_latch_types)
    return {"ruleset_id": rs.ruleset_id, "placeholder_rules": "recovery.yaml" in rs.placeholder_files, "disclaimer": DISCLAIMER, "default_printer": printer.id,
            "directions": list(rf.defaults.directions_allowed), "latch_types": [l for l in rf.hatch.allowed_latch_types if l in latches], "default_latch_type": rf.hatch.default_latch_type,
            "materials": [{"id": m, "name": next((x.display_name for x in rs.materials.materials if x.id == m), m)} for m in printer.supported_materials], "default_material_id": rf.defaults.material_id,
            "obstacle_kinds": ["fuselage", "wing", "canopy", "tail", "antenna", "payload", "other"], "flags": [{"rule_id": f.rule_id, "topic": f.topic, "text": f.text} for f in rf.flags],
            "deployment": {"rule_id": rf.deployment.rule_id, "cone_half_angle_deg": rf.deployment.cone_half_angle_deg, "min_path_to_prop_mm": rf.deployment.min_path_to_prop_mm,
                           "min_path_to_antenna_mm": rf.deployment.min_path_to_antenna_mm, "min_path_to_structure_mm": rf.deployment.min_path_to_structure_mm},
            "canopy_rules_used": bool(rf.hatch.use_canopy_rules and rs.canopy is not None), "canopy_variant_id": rf.integration.canopy_variant_id,
            "example": {"note": "ILLUSTRATIVE numbers only, not a real parachute: enter the dimensions from your parachute's datasheet.",
                        "request": {"position_mm": [500, 0, 60], "direction": "up", "parachute": {"canopy_diameter_mm": 1500, "packed_diameter_mm": 90, "packed_length_mm": 160, "mass_g": 300, "line_length_mm": 1500},
                                    "obstacles": [], "use_design_parts": True}}}


def install_recovery(app, st, sm, rules) -> None:
    def db():
        with sm() as s:
            yield s

    cache_get, cache_put = ms.cache_funcs(st, "recovery")

    def get_design(s, did):
        d = s.get(Design, did)
        if not d:
            raise ms._err(404, "DESIGN_NOT_FOUND", f"design {did} not found")
        return d

    def ctx_for(s, d):
        try:
            kw = ms.design_context(s, d, rules, rcheck.Context, derived_from=("mounts",))
        except CrRuleError as e:
            raise ms.http_exc(e)
        # the design's stored mounts supply the propeller discs for the deployment path
        kw["props"] = list((((d.options or {}).get("mounts") or {}).get("applied") or {}).get("props") or [])
        kw["fingerprint"] = {**kw["fingerprint"], "props": kw["props"]}
        # the user's own point masses only: this feature's previous masses are replaced, not added twice
        return rcheck.Context(**kw)

    def run(ctx, raw):
        try:
            req = rcheck.parse_request(raw, ctx.rs)
            h = rcheck.input_hash(req, ctx)
            hit = cache_get(h)
            if hit is not None:
                return {**hit, "cached": True}
            res = rcheck.run_check(ctx, raw)
        except (MountError, CrRuleError) as e:
            raise ms.http_exc(e)
        except BalanceError as e:
            raise ms.http_exc(MountError(e.code, e.message, e.hint, 409))
        res = {**res, "input_hash": h}
        cache_put(h, res)
        return {**res, "cached": False}

    @app.get("/api/recovery/presets")
    def recovery_presets():
        try:
            return presets(rules.active)
        except CrRuleError as e:
            raise ms.http_exc(e)

    @app.post("/api/designs/{did}/recovery/check")
    def design_recovery_check(did: int, body: dict = Body(...), s=Depends(db)):
        d = get_design(s, did)
        s.expire_all()
        return {**run(ctx_for(s, d), body), "design_id": did, "scope": "design"}

    @app.get("/api/designs/{did}/recovery")
    def design_recovery_get(did: int, s=Depends(db)):
        blk = (get_design(s, did).options or {}).get("recovery")
        return {"design_id": did, "stored": blk is not None, **(blk or {})}

    @app.put("/api/designs/{did}/recovery")
    def design_recovery_put(did: int, body: dict = Body(...), s=Depends(db)):
        d = get_design(s, did)
        if d.state in ("APPROVED", "RELEASED"):
            raise ms._err(409, "RECOVERY_LOCKED", f"design {d.id} is {d.state}; its documents are approved.", "Create a new design version to change the recovery system.")
        raw, who = body.get("request"), str(body.get("updated_by") or "").strip()
        if not who or len(who) > 80:
            raise ms._err(422, "UPDATED_BY_REQUIRED", "updated_by (who applies the recovery system, 1-80 characters) is required.", "Enter your name.")
        if not isinstance(raw, dict):
            raise ms._err(422, "RECOVERY_INPUT_INVALID", "request must be the recovery request object.", "")
        s.expire_all()
        res = run(ctx_for(s, d), raw)
        if res["counts"]["FAIL"] and not body.get("accept_failures"):
            raise ms._err(409, "RECOVERY_HAS_FAILURES", f"The check has {res['counts']['FAIL']} FAIL finding(s); nothing was applied.", "Fix them, or send accept_failures: true to store the request anyway.")
        when = datetime.now(timezone.utc).isoformat()
        old = (d.options or {}).get("recovery") or {}
        log = list(old.get("log") or [])[-99:] + [{"by": who, "at": when, "input_hash": res["input_hash"], "overall": res["overall"], "count": len(res["mass_points"])}]
        blk = {"request": raw, "applied": {"input_hash": res["input_hash"], "mass_points": res["mass_points"], "bom": res["bom"], "keepouts": res["keepouts"], "overall": res["overall"], "counts": res["counts"],
                                          "ruleset_id": res["ruleset_id"], "canopy_variant": res["canopy_variant"]}, "updated": {"by": who, "at": when}, "log": log}
        d.options = {**(d.options or {}), "recovery": blk}
        s.commit()
        return {"design_id": did, "stored": True, **blk, "result": res}

    @app.delete("/api/designs/{did}/recovery")
    def design_recovery_delete(did: int, s=Depends(db)):
        d = get_design(s, did)
        if d.state in ("APPROVED", "RELEASED"):
            raise ms._err(409, "RECOVERY_LOCKED", f"design {d.id} is {d.state}.", "Create a new design version.")
        d.options = {k: v for k, v in (d.options or {}).items() if k != "recovery"}
        s.commit()
        return {"design_id": did, "stored": False}

    def files_for(s, d):
        blk = (d.options or {}).get("recovery")
        if not blk:
            raise ms._err(404, "RECOVERY_NOT_STORED", f"Design {d.id} has no stored recovery system.", "Apply it first (PUT).")
        ctx = ctx_for(s, d)
        res = run(ctx, blk["request"])
        req = rcheck.parse_request(blk["request"], ctx.rs)
        import tempfile

        import cadquery as cq
        from dronecad.generate import orientation as ori
        b = build(req, ctx.rs, ctx.rs.process("print"))
        files = {}
        for key, pn in (("hatch", "RCV-HATCH"), ("bay", "RCV-BAY")):
            shp = b["parts"][key]["shape"]
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / "p.step"
                cq.exporters.export(cq.Workplane("XY").newObject([shp]), str(f))
                files[f"{pn}.step"] = f.read_bytes()
            files[f"{pn}.stl"] = ori.tessellate(shp).export(file_type="stl")
        files["bom.csv"] = ms.bom_csv(res["bom"])
        files["keepouts.json"] = json.dumps(res["keepouts"], indent=1, sort_keys=True)
        files["canopy_variant.json"] = json.dumps(res["canopy_variant"], indent=1, sort_keys=True)
        files["report.json"] = json.dumps(res, indent=1, sort_keys=True, default=str)
        files["report.md"] = ms.report_md("Parachute recovery bay and hatch", {**res, "limitations": res["limitations"]})
        files["README.txt"] = "Recovery package (DRAFT / UNRELEASED).\n" + DISCLAIMER + "\nSTEP / STL are in the aircraft frame, mm.\n"
        return files

    @app.get("/api/designs/{did}/recovery/export")
    def design_recovery_export(did: int, s=Depends(db)):
        d = get_design(s, did)
        files = files_for(s, d)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n in sorted(files):
                z.writestr(zipfile.ZipInfo(n, (2020, 1, 1, 0, 0, 0)), files[n])
        return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="recovery-design-{did}-DRAFT.zip"'})

    @app.post("/api/uploads/{uid}/recovery/check")
    def upload_recovery_check(uid: int, body: dict = Body(...), s=Depends(db)):
        up = s.get(Upload, uid)
        if not up:
            raise ms._err(404, "UPLOAD_NOT_FOUND", f"upload {uid} not found")
        obstacles = [{"name": f"{p.name or p.part_no} ({p.part_no})", "kind": "fuselage" if p.part_class == "fuselage" else "wing", "box_mm": {"min": list(p.bbox_mm[:3]), "max": list(p.bbox_mm[3:])}, "source": "upload_part"}
                     for p in (up.parts or []) if p.bbox_mm and len(p.bbox_mm) == 6]
        ctx = rcheck.Context(rs=rules.active, obstacles=obstacles, notes=["Imported model: CHECK-ONLY. Nothing is stored or generated on the upload; the CG is not computed."], fingerprint={"upload": up.id, "sha": up.sha256})
        return {**run(ctx, body), "upload_id": uid, "scope": "upload"}

    def package_hook(s, d, pkg: Path) -> None:
        if not (d.options or {}).get("recovery"):
            ms.write_package(pkg, "recovery", {})
            return
        try:
            ms.write_package(pkg, "recovery", files_for(s, d))
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, dict) else {"code": "RECOVERY_NOT_COMPUTED", "message": str(e.detail), "hint": ""}
            ms.write_package(pkg, "recovery", {"report.md": f"# Recovery\n\n**NOT COMPUTED** - {det.get('code')}: {det.get('message')} {det.get('hint', '')}\n\n{DISCLAIMER}\n"})

    app.state.recovery_package = package_hook
