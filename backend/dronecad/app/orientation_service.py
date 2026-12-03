"""Saved model orientation of an upload (docs/ORIENTATION.md): a RECORDED rotation by multiples of 90 degrees.

    GET    /api/uploads/{uid}/orientation   saved matrix + steps + label, history (who / when), dependents, proposal, composition
    PUT    /api/uploads/{uid}/orientation   save {matrix | steps, confirmed_by, note}; READY uploads are re-published (parts, GLB, STEP)
    DELETE /api/uploads/{uid}/orientation   reset to as-imported

There is ONE orientation mechanism: the ingest's proposed axis permutation (confirm.apply_orientation) is the first stage, this saved
rotation S the second; the published geometry is  S @ (A @ p + t)  (geometry/orientation.py).  The original file and the geometry
stored at ingest are never modified.  Changing the saved orientation of an upload that already has dependent designs / variant sets
is refused (ORIENTATION_HAS_DEPENDENTS): their geometry and numbers would silently change.  Rows are append-only (who / when).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import numpy as np
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.geometry import orientation as ori

from . import audit
from .access import current
from .db import Base, Design, Upload, now


class UploadOrientation(Base):
    """Append-only history; the newest row of an upload is the current orientation (kind 'reset' = as imported)."""
    __tablename__ = "upload_orientations"
    id: Mapped[int] = mapped_column(primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))                       # set | reset
    matrix: Mapped[list] = mapped_column(JSON)                          # 3x3 integers
    steps: Mapped[list] = mapped_column(JSON, default=list)
    saved_by: Mapped[str] = mapped_column(String(100))
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    note: Mapped[str] = mapped_column(String(500), default="")


class OrientationIn(BaseModel):
    matrix: Optional[list[list[float]]] = Field(None, description="3x3 rotation, entries -1/0/1, det +1")
    steps: Optional[list[str]] = Field(None, description="quarter turns about the fixed axes, applied in order: ['X+90','Z-180']")
    confirmed_by: str = Field(min_length=1, max_length=100)
    note: str = Field("", max_length=500)


class OrientationResetIn(BaseModel):
    confirmed_by: str = Field(min_length=1, max_length=100)
    note: str = Field("", max_length=500)


def err(status: int, code: str, message: str, hint: str = "", **extra) -> HTTPException:
    return HTTPException(status, f"{code}: {message}" + (f" Hint: {hint}" if hint else ""))


def _latest(s, uid: int) -> Optional[UploadOrientation]:
    return s.query(UploadOrientation).filter(UploadOrientation.upload_id == uid).order_by(UploadOrientation.id.desc()).first()


def saved_matrix(s, uid: int) -> np.ndarray:
    """The upload's saved orientation as an exact integer matrix (identity = as imported)."""
    row = _latest(s, uid)
    return ori.IDENTITY.copy() if row is None or row.kind == "reset" else ori.validate_matrix(row.matrix)


def applied_record(s, uid: int) -> dict:
    """What publish stamps into confirm.orientation_applied so downstream readers need no join."""
    row = _latest(s, uid)
    M = ori.IDENTITY if row is None or row.kind == "reset" else ori.validate_matrix(row.matrix)
    return {"matrix": M.tolist(), "steps": ori.to_steps(M), "label": ori.label(M), "identity": ori.is_identity(M),
            "saved_by": row.saved_by if row and row.kind == "set" else None,
            "saved_at": row.saved_at.isoformat() if row and row.kind == "set" else None, "rev": row.id if row else 0}


def stamp(up, s) -> None:
    """Record the orientation a publish applied on the upload's confirmation (a JSON column: reassign, never mutate)."""
    up.confirm = {**(up.confirm or {}), "orientation_applied": applied_record(s, up.id)}


def apply_to_rt(s, up, R, t=None):
    """(S @ R, S @ t): the proposal's rotation / translation followed by the saved orientation."""
    S = saved_matrix(s, up.id).astype(float)
    R2 = S @ np.asarray(R, float)
    return (R2, None) if t is None else (R2, S @ np.asarray(t, float))


def dependents(s, uid: int) -> list[dict]:
    out = []
    for d in s.query(Design).filter((Design.upload_id == uid)).order_by(Design.id).all():
        out.append({"kind": "design", "id": d.id, "label": f"design v{d.number} ({d.method})", "state": d.state, "project_id": d.project_id})
    for d in s.query(Design).filter(Design.upload_id != uid).order_by(Design.id).all():     # wing designs mounted on this upload as their fuselage
        if int((d.options or {}).get("fuselage_upload_id") or -1) == uid:
            out.append({"kind": "design", "id": d.id, "label": f"design v{d.number} ({d.method}, uses this upload as fuselage)", "state": d.state, "project_id": d.project_id})
    try:
        from dronecad.variants.db import VariantSet
        for v in s.query(VariantSet).filter(VariantSet.upload_id == uid).order_by(VariantSet.id).all():
            out.append({"kind": "variant_set", "id": v.id, "label": f"variant set '{v.name}'", "state": "", "project_id": v.project_id})
    except Exception:                                                  # noqa: BLE001 (table not present: no variants)
        pass
    return out


def view(s, up) -> dict:
    row = _latest(s, up.id)
    M = saved_matrix(s, up.id)
    hist = s.query(UploadOrientation).filter(UploadOrientation.upload_id == up.id).order_by(UploadOrientation.id).all()
    ing = (up.ingest or {}).get("analysis") or {}
    conf = up.confirm or {}
    prop = ing.get("rotation")
    prop_applied = bool(conf.get("apply_orientation", False)) if conf else False
    return {"upload_id": up.id, "filename": up.filename, "status": up.status, "matrix": M.tolist(), "steps": ori.to_steps(M), "label": ori.label(M),
            "is_default": ori.is_identity(M), "saved_by": row.saved_by if row and row.kind == "set" else None,
            "saved_at": row.saved_at.isoformat() if row and row.kind == "set" else None,
            "history": [{"id": h.id, "kind": h.kind, "matrix": h.matrix, "steps": h.steps, "label": ori.label(h.matrix), "saved_by": h.saved_by,
                         "saved_at": h.saved_at.isoformat(), "note": h.note} for h in hist],
            "dependents": dependents(s, up.id),
            "proposal": {"rotation": prop, "applied": prop_applied, "steps": ori.to_steps(np.rint(np.array(prop)).astype(int)) if prop and _is_int(prop) else None},
            "composition": "published = saved_orientation @ (proposed_rotation @ file_mm + proposed_translation); the proposal counts only when 'apply orientation' was confirmed",
            "applied": conf.get("orientation_applied")}


def _is_int(m) -> bool:
    try:
        A = np.array(m, float)
        return A.shape == (3, 3) and bool(np.all(np.abs(A - np.rint(A)) < 1e-9)) and round(float(np.linalg.det(A))) == 1
    except Exception:                                                  # noqa: BLE001
        return False


def _who(request: Request, claimed: str) -> tuple[str, str]:
    p = current(request)
    if p is not None and not p.anonymous:
        return p.username, p.role
    return claimed.strip(), (p.role if p is not None else "")


def install_orientation(app, st, sm, rules, db, get_upload, runner):
    from fastapi import Depends

    def _change(request: Request, uid: int, s, new: Optional[np.ndarray], who: str, role: str, note: str) -> dict:
        up = get_upload(s, uid)
        if up.status == "REFERENCE" or (up.ext or "").lower() in (".png", ".jpg", ".jpeg", ".webp", ".pdf", ".svg", ".dxf"):
            raise err(409, "ORIENTATION_NOT_3D", f"'{up.filename}' is a reference image or drawing, not a 3D model.", "Only 3D CAD uploads have an orientation.")
        if up.status not in ("AWAITING_CONFIRMATION", "READY"):
            raise err(409, "ORIENTATION_UPLOAD_BUSY", f"Upload is {up.status}; an orientation can be saved when it is AWAITING_CONFIRMATION or READY.",
                      "Wait for the ingest / publish to finish, or upload the file again if it FAILED.")
        before = saved_matrix(s, uid)
        target = ori.IDENTITY if new is None else new
        if np.array_equal(before, target):
            return {**view(s, up), "changed": False, "republished": False}
        deps = dependents(s, uid)
        if deps:
            audit.append(s, actor=who, actor_role=role, action="upload.orientation_refused", entity_type="upload", entity_id=str(uid),
                         detail={"code": "ORIENTATION_HAS_DEPENDENTS", "from": ori.label(before), "to": ori.label(target), "dependents": deps})
            lst = "; ".join(f"{d['label']} #{d['id']}" + (f" [{d['state']}]" if d["state"] else "") for d in deps[:12]) + (" ..." if len(deps) > 12 else "")
            raise HTTPException(409, f"ORIENTATION_HAS_DEPENDENTS: '{up.filename}' already has {len(deps)} dependent result(s): {lst}. Changing the saved orientation "
                                     f"would silently change their geometry, mass and balance. Hint: upload the file again (or create a new version) and set the "
                                     f"orientation on the new upload, then re-run the designs; released and approved designs are never changed.")
        row = UploadOrientation(upload_id=uid, kind="reset" if new is None else "set", matrix=target.tolist(), steps=ori.to_steps(target),
                                saved_by=who, saved_at=datetime.now(timezone.utc), note=note or "")
        s.add(row)
        s.flush()
        republish = up.status == "READY"
        status_before = up.status
        s.commit()
        audit.append(s, actor=who, actor_role=role, action="upload.orientation_reset" if new is None else "upload.orientation_saved", entity_type="upload",
                     entity_id=str(uid), from_state=ori.label(before), to_state=ori.label(target),
                     detail={"upload_id": uid, "filename": up.filename, "sha256": up.sha256, "from_matrix": before.tolist(), "to_matrix": target.tolist(),
                             "steps": ori.to_steps(target), "note": note or "", "republished": republish, "status": status_before,
                             "composition": "published = saved @ (proposal @ file + t)"})
        if republish:
            runner.enqueue("publish", uid)
        s.expire_all()
        return {**view(s, get_upload(s, uid)), "changed": True, "republished": republish}

    @app.get("/api/uploads/{uid}/orientation")
    def get_orientation(uid: int, s=Depends(db)):
        return view(s, get_upload(s, uid))

    @app.put("/api/uploads/{uid}/orientation")
    def put_orientation(uid: int, body: OrientationIn, request: Request, s=Depends(db)):
        if (body.matrix is None) == (body.steps is None):
            raise err(422, "ORIENTATION_BODY", "Send exactly one of 'matrix' or 'steps'.", "matrix: 3x3 of -1/0/1 with det +1, or steps: ['X+90','Z-180'].")
        try:
            M = ori.validate_matrix(body.matrix) if body.matrix is not None else ori.parse_steps(body.steps)
            M = ori.validate_matrix(M)
        except ori.OrientationError as e:
            raise err(422, e.code, e.message, e.hint)
        who, role = _who(request, body.confirmed_by)
        return _change(request, uid, s, M, who, role, body.note)

    @app.delete("/api/uploads/{uid}/orientation")
    def delete_orientation(uid: int, request: Request, confirmed_by: str = "", note: str = "", s=Depends(db)):
        who, role = _who(request, confirmed_by or "unknown")
        if not who or (who == "unknown" and not confirmed_by):
            raise err(422, "ORIENTATION_WHO", "Say who resets the orientation (confirmed_by).", "DELETE /api/uploads/{id}/orientation?confirmed_by=<name>")
        return _change(request, uid, s, None, who, role, note)
