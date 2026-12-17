"""Routes of the remaining-scope tools (docs/REMAINING_SCOPE.md). Installed by install_remaining (app/main.py).

  GET  /api/remaining/summary                            rules present? rule ids, interpretation notes
  POST /api/remaining/linkage/check                      servo arm / pushrod / horn kinematics what-if (nothing stored)
  POST /api/remaining/living-hinge/check                 living-hinge strain / thickness check, printed or EPP (nothing stored)
  GET  /api/remaining/living-hinge/coupon?format=step|stl   printable bend-test coupon from the rule values (export permission)
  GET  /api/uploads/{uid}/mesh-guard                     sliver / thin-wall report of an uploaded mesh (cached from ingest, or computed now)
  POST /api/uploads/{uid}/mesh-guard/repair-preview      what an explicit repair WOULD do (nothing stored, nothing applied)
  POST /api/uploads/{uid}/mesh-guard/repair              the confirmed repair: a NEW upload "<name>_repaired.stl" (original untouched, audited)
  GET  /api/designs/{did}/snapshot-parity                snapshot parity of one design
  GET  /api/snapshot-parity                              snapshot parity of every distinct rule set recorded by a design
All read-only: no route here changes geometry, a design or a rule."""
from __future__ import annotations

from typing import Optional

from fastapi import Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import DISCLAIMER, RemainingError, require_remaining


def _http(e: RemainingError) -> HTTPException:
    return HTTPException(e.status, detail=e.to_dict())


class LinkageIn(BaseModel):
    # simple what-if layout in the plane normal to the hinge axis
    horn_radius_mm: Optional[float] = Field(None, gt=0, le=500, description="horn hole distance from the hinge axis")
    servo_distance_mm: Optional[float] = Field(None, gt=0, le=5000, description="shaft distance forward of the hinge axis")
    servo_height_mm: Optional[float] = Field(None, description="shaft height (default level with the horn hole)")
    # or a full 3D layout
    layout: Optional[dict] = Field(None, description="servo_pivot, shaft_axis, horn_hole, hinge_point, hinge_axis ([x, y, z] mm / unit vectors)")
    arm_length_mm: Optional[float] = Field(None, gt=0, le=500)
    deflection_deg: Optional[float] = Field(None, gt=0, le=90)
    horn_hole_to_end_mm: Optional[float] = Field(None, gt=0, le=500, description="horn hole centre to the free end of the horn (edge-distance check)")
    horn_material: Optional[str] = Field(None, max_length=64)
    arm_zone_half_mm: Optional[float] = Field(None, gt=0, le=500)
    options: bool = True


class LivingHingeIn(BaseModel):
    material: str = Field(min_length=1, max_length=64)
    process: str = Field("print", max_length=10)
    thickness_mm: Optional[float] = Field(None, gt=0, le=50)
    flex_length_mm: Optional[float] = Field(None, gt=0, le=500)
    deflection_deg: Optional[float] = Field(None, gt=0, le=90)
    span_mm: Optional[float] = Field(None, gt=0, le=10000)
    printed_flat: Optional[bool] = None


class RepairIn(BaseModel):
    confirm: bool = False
    confirmed_by: str = Field("", max_length=80)


def install_remaining(app, st, sm, rules, runner=None) -> None:
    from dronecad.app.pipeline import ensure_upload_files, original_path
    from dronecad.app.db import Design, Upload

    from . import linkage, living_hinge, mesh_guard, snapshot_parity, partcount, nextsteps

    def db():
        with sm() as s:
            yield s

    def need():
        try:
            return require_remaining(rules.active)
        except RemainingError as e:
            raise _http(e)

    @app.get("/api/remaining/summary")
    def summary():
        rs = rules.active
        f = rs.remaining
        out = {"disclaimer": DISCLAIMER, "available": f is not None, "ruleset_id": rs.ruleset_id, "error": None, "rules": None,
               "placeholder": "remaining.yaml" in rs.placeholder_files,
               "interpretation": {"snapshot_parity": "Interpreted as: the rule snapshot stored for a design exists, loads, hashes to the recorded ruleset_id and is compared with the active set (docs/REMAINING_SCOPE.md section 2). Tell us if you meant something else."}}
        if f is None:
            try:
                require_remaining(rs)
            except RemainingError as e:
                out["error"] = e.to_dict()
        else:
            out["rules"] = {"linkage": f.linkage.rule_id, "living_hinge": f.living_hinge.rule_id, "fuselage_quick_release": f.fuselage_quick_release.rule_id,
                            "mesh_guard": f.mesh_guard.rule_id, "snapshot": f.snapshot.rule_id,
                            "linkage_defaults": {"servo_arm_length_mm": f.linkage.servo_arm_length_mm, "arm_length_options_mm": list(f.linkage.arm_length_options_mm),
                                                 "servo_max_rotation_deg": f.linkage.servo_max_rotation_deg, "max_pushrod_angle_deg": f.linkage.max_pushrod_angle_deg},
                            "living_hinge_defaults": {"hinge_thickness_mm": f.living_hinge.hinge_thickness_mm, "flex_length_mm": f.living_hinge.flex_length_mm,
                                                      "max_deflection_deg": f.living_hinge.max_deflection_deg,
                                                      "materials": [{"material": m.material, "process": m.process, "allowable_strain_pct": m.allowable_strain_pct} for m in f.living_hinge.materials]}}
        return out

    # ------------------------------------------------------------------ linkage
    @app.post("/api/remaining/linkage/check")
    def linkage_check(body: LinkageIn):
        rs = rules.active
        R = need().linkage
        try:
            defl = body.deflection_deg if body.deflection_deg is not None else _cs_deflection(rs)
            if body.layout:
                lay = {k: body.layout.get(k) for k in ("servo_pivot", "shaft_axis", "horn_hole", "hinge_point", "hinge_axis")}
                if any(v is None for v in lay.values()):
                    raise RemainingError("LINKAGE_BAD_INPUT", "layout needs servo_pivot, shaft_axis, horn_hole, hinge_point and hinge_axis.", "Or give horn_radius_mm and servo_distance_mm for the simple layout.")
            elif body.horn_radius_mm and body.servo_distance_mm:
                lay = linkage.planar_layout(body.horn_radius_mm, body.servo_distance_mm, body.servo_height_mm)
            else:
                raise RemainingError("LINKAGE_BAD_INPUT", "Give horn_radius_mm and servo_distance_mm (simple layout) or a full layout.", "Example: horn_radius_mm 15, servo_distance_mm 60.")
            La = body.arm_length_mm if body.arm_length_mm is not None else R.servo_arm_length_mm
            res = linkage.analyse(arm_length_mm=La, deflection_deg=defl, rules=R, **lay)
            edge = None
            if body.horn_hole_to_end_mm is not None:
                mat = body.horn_material or rs.printer().supported_materials[0]
                ed = next((e for e in rs.joints.edge_distance_rules if e.material == mat), None)
                if ed is None:
                    raise RemainingError("LINKAGE_NO_EDGE_RULE", f"No edge-distance rule for horn material '{mat}' in joints.yaml.", "Name a printed material that has one (pla, petg ...).")
                hd = _horn_hole_d(rs)
                edge = {"edge_mm": body.horn_hole_to_end_mm, "need_mm": ed.min_edge_distance_diameters * hd, "rule_id": ed.rule_id}
            fs = linkage.evaluate(res, R, horn_edge=edge, arm_zone_half_mm=body.arm_zone_half_mm)
            out = {"disclaimer": DISCLAIMER, "rule_id": R.rule_id, "result": res, "findings": fs,
                   "verdict": "FAIL" if any(f["status"] == "FAIL" for f in fs) else "WARN" if any(f["status"] == "WARN" for f in fs) else "PASS"}
            if body.options:
                out["arm_options"] = linkage.arm_options({**lay, "deflection_deg": defl}, R)
            return out
        except RemainingError as e:
            raise _http(e)

    def _cs_deflection(rs) -> float:
        c = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
        return float(c.parameters.get("max_deflection_deg", 30.0)) if c else 30.0

    def _horn_hole_d(rs) -> float:
        hr = next((j for j in rs.joints.joint_types if j.joint_type == "control_horn"), None)
        return float(hr.typed_parameters().hole_diameter_mm) if hr else 2.0

    # ------------------------------------------------------------------ living hinge
    @app.post("/api/remaining/living-hinge/check")
    def lh_check(body: LivingHingeIn):
        R = need().living_hinge
        try:
            return {"disclaimer": DISCLAIMER, **living_hinge.check(R, material=body.material, process=body.process, thickness_mm=body.thickness_mm, flex_length_mm=body.flex_length_mm,
                                                                  deflection_deg=body.deflection_deg, span_mm=body.span_mm, printed_flat=body.printed_flat)}
        except RemainingError as e:
            raise _http(e)

    @app.get("/api/remaining/living-hinge/coupon")
    def lh_coupon(format: str = Query("step", pattern="^(step|stl)$"), thickness_mm: Optional[float] = Query(None, gt=0, le=5), flex_length_mm: Optional[float] = Query(None, gt=0, le=100)):
        import tempfile
        from pathlib import Path

        import cadquery as cq
        R = need().living_hinge
        try:
            solid = living_hinge.coupon_solid(R, thickness_mm=thickness_mm, flex_length_mm=flex_length_mm)
        except RemainingError as e:
            raise _http(e)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"living_hinge_coupon.{format}"
            cq.exporters.export(cq.Workplane(obj=solid), str(p))
            data = p.read_bytes()
        return Response(data, media_type="application/octet-stream" if format == "step" else "model/stl",
                        headers={"Content-Disposition": f'attachment; filename="living_hinge_coupon.{format}"', "X-Rule-Id": R.rule_id})

    # ------------------------------------------------------------------ mesh guard
    def _upload_mesh(s, uid: int):
        import trimesh
        up = s.get(Upload, uid)
        if not up:
            raise HTTPException(404, detail={"code": "UPLOAD_NOT_FOUND", "message": f"upload {uid} not found", "hint": ""})
        if (up.ext or "").lower() not in (".stl", ".obj"):
            raise _http(RemainingError("MESH_GUARD_NOT_A_MESH", f"'{up.filename}' is not a mesh file (STL / OBJ); the sliver guard checks mesh uploads only.",
                                       "B-rep files (STEP / IGES) have exact surfaces; their own checks run at ingest.", 422))
        ensure_upload_files(st.state_dir, uid)
        p = original_path(st.state_dir, up)
        try:
            m = trimesh.load(str(p), force="mesh", process=False)
        except Exception as e:  # noqa: BLE001
            raise _http(RemainingError("MESH_GUARD_UNREADABLE", f"The mesh could not be read: {e}", "Upload the file again.", 422))
        scale = 1.0
        if up.confirm and up.confirm.get("unit_scale"):
            scale = float(up.confirm["unit_scale"])
        elif up.ingest and (up.ingest.get("analysis") or {}).get("unit_scale"):
            scale = float(up.ingest["analysis"]["unit_scale"])
        return up, m, scale

    def _repair_record(uid: int):
        """Set when this upload IS a repaired copy: who confirmed it, what was removed, which upload it came from."""
        import json
        from dronecad.app.pipeline import upload_dir
        p = upload_dir(st.state_dir, uid) / "repair.json"
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            return None

    @app.get("/api/uploads/{uid}/mesh-guard")
    def mesh_guard_get(uid: int, fresh: bool = False, s=Depends(db)):
        R = need().mesh_guard
        up = s.get(Upload, uid)
        prov = _repair_record(uid)
        if up and not fresh and up.ingest and up.ingest.get("mesh_guard") and up.ingest["mesh_guard"].get("rule_id") == R.rule_id:
            return {"disclaimer": DISCLAIMER, "cached": True, **up.ingest["mesh_guard"], "repair": prov}
        up, m, scale = _upload_mesh(s, uid)
        try:
            return {"disclaimer": DISCLAIMER, "cached": False, **mesh_guard.analyse(m, R, scale), "repair": prov}
        except RemainingError as e:
            raise _http(e)

    @app.post("/api/uploads/{uid}/mesh-guard/repair-preview")
    def mesh_guard_repair_preview(uid: int, s=Depends(db)):
        R = need().mesh_guard
        up, m, scale = _upload_mesh(s, uid)
        return {"disclaimer": DISCLAIMER, **mesh_guard.repair_preview(m, R, scale)}

    @app.post("/api/uploads/{uid}/mesh-guard/repair", status_code=201)
    def mesh_guard_repair(uid: int, body: RepairIn, s=Depends(db)):
        """The explicit, confirmed repair: a NEW upload '<name>_repaired.stl' next to the original (which is never modified), built from a copy by
        dropping zero-area / tiny-edge triangles only. Needs confirm = true and a name; audited; the new upload is read like any other upload."""
        import hashlib
        import json
        from pathlib import Path

        from dronecad.app import audit
        from dronecad.app.storage import get_store
        from dronecad.app.pipeline import upload_dir
        if not body.confirm or not body.confirmed_by.strip():
            raise _http(RemainingError("MESH_REPAIR_NOT_CONFIRMED", "A repair is only made when a person confirms it, with their name.",
                                       "Press the repair button after reading the preview, and say who confirms.", 422))
        R = need().mesh_guard
        up, m, scale = _upload_mesh(s, uid)
        try:
            fixed, rep = mesh_guard.apply_repair(m, R, scale)
        except RemainingError as e:
            raise _http(e)
        data = fixed.export(file_type="stl")
        name = f"{Path(up.filename).stem}_repaired.stl"
        new = Upload(project_id=up.project_id, filename=name, ext=".stl", sha256=hashlib.sha256(data).hexdigest(), part_hint=up.part_hint, status="UPLOADED")
        s.add(new)
        s.commit()
        original_path(st.state_dir, new).write_bytes(data)
        rep = {**rep, "repaired_from_upload": up.id, "repaired_from_filename": up.filename, "repaired_from_sha256": up.sha256, "confirmed_by": body.confirmed_by.strip()}
        (upload_dir(st.state_dir, new.id) / "repair.json").write_text(json.dumps(rep, indent=1, sort_keys=True), encoding="utf-8")
        get_store().sync_up(upload_dir(st.state_dir, new.id), f"uploads/{new.id}")
        audit.append(s, actor=body.confirmed_by.strip(), action="upload.mesh_repaired", entity_type="upload", entity_id=str(new.id),
                     detail={"from_upload": up.id, "filename": name, **{k: rep[k] for k in ("rule_id", "removed_triangles", "triangles_before", "triangles_after", "outline_moved_mm")}})
        if runner is not None:
            runner.enqueue("ingest", new.id)
        return {"disclaimer": DISCLAIMER, "applied": True, "original_changed": False, "new_upload_id": new.id, "project_id": new.project_id, "filename": name, **rep}

    # ------------------------------------------------------------------ snapshot parity
    @app.get("/api/designs/{did}/snapshot-parity")
    def parity_design(did: int, s=Depends(db)):
        R = need().snapshot
        d = s.get(Design, did)
        if not d:
            raise HTTPException(404, detail={"code": "DESIGN_NOT_FOUND", "message": f"design {did} not found", "hint": ""})
        return {"disclaimer": DISCLAIMER, "design_id": did, **snapshot_parity.check(rules, d.ruleset_id, R)}

    @app.get("/api/designs/{did}/part-count")
    def part_count(did: int, s=Depends(db)):
        R = need().part_count
        d = s.get(Design, did)
        if not d:
            raise HTTPException(404, detail={"code": "DESIGN_NOT_FOUND", "message": f"design {did} not found", "hint": ""})
        try:
            from dronecad.generate import handed as handed_mod
            hrule = handed_mod.rule_of(rules.active)
            return {"design_id": did, **partcount.analyse(list(d.parts), R, hrule, handed_mod.result_mirrored(d.summary, d.method))}
        except RemainingError as e:
            raise _http(e)

    @app.get("/api/designs/{did}/next-steps")
    def next_steps(did: int, idle_s: float = Query(0.0, ge=0, le=86400), s=Depends(db)):
        R = need().next_steps
        d = s.get(Design, did)
        if not d:
            raise HTTPException(404, detail={"code": "DESIGN_NOT_FOUND", "message": f"design {did} not found", "hint": ""})
        try:
            return nextsteps.suggest(d, R, idle_s)
        except RemainingError as e:
            raise _http(e)

    @app.get("/api/snapshot-parity")
    def parity_all(s=Depends(db)):
        R = need().snapshot
        by: dict[str, list[int]] = {}
        for did, rid in s.query(Design.id, Design.ruleset_id).order_by(Design.id):
            by.setdefault(rid or "", []).append(did)
        rows = []
        for rid, dids in sorted(by.items()):
            chk = snapshot_parity.check(rules, rid, R)
            rows.append({"ruleset_id": rid, "design_ids": dids, "verdict": chk["verdict"], "findings": chk["findings"], "changes_total": chk["changes_total"]})
        worst = "FAIL" if any(r["verdict"] == "FAIL" for r in rows) else "WARN" if any(r["verdict"] == "WARN" for r in rows) else "PASS"
        return {"disclaimer": DISCLAIMER, "rule_id": R.rule_id, "active_ruleset_id": rules.active.ruleset_id, "verdict": worst, "rulesets": rows}
