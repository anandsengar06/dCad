"""Skip / delete / restore unwanted bodies of an imported assembly (docs/ASSEMBLY_SKIP.md).

SKIP    = the existing per-body `include` flag set to false (the body stays listed, is not a part, not in mass / plans / BOM).
DELETE  = a SOFT delete: the body is marked `deleted` in the upload's record (include false too, so every consumer that already
          honours `include` is unchanged); it disappears from the tables, counts, thumbnails and viewer, and can be restored.
          The original file and the stored geometry (mesh cache, preview.glb) are never touched.
RESTORE = deleted -> back to the include state it had before the delete; INCLUDE = skip -> included.

Where the state lives: after the bodies are confirmed it is `Upload.confirm["bodies"][i]` (include, deleted, deleted_by, deleted_at,
deleted_reason, prev_include; records without these keys read as not deleted). Before confirmation there is no confirm record, so the
state is `Upload.ingest["body_flags"]`; build_confirm folds it into the confirm record and the flags are ignored from then on.

Safety: a change of the INCLUDED set of an upload that has dependent designs is refused (BODY_DELETE_BLOCKED_DEPENDENTS): always when a
dependent is IN_REVIEW / APPROVED / RELEASED / SUPERSEDED / WITHDRAWN (hint: create a new version), and for DRAFT / READY designs unless
the caller sends confirm_dependents=true. Removing every included body is refused (ASSEMBLY_WOULD_BE_EMPTY). Every action is audited.
"""
from __future__ import annotations

import copy
import hashlib
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import audit
from .db import Design

FROZEN_DESIGN_STATES = ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN")
SKIPPED_GLB = "model_skipped_{key}.glb"


def err(status: int, code: str, message: str, hint: str = "", **extra) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message, "hint": hint, **extra})


# ------------------------------------------------------------------ state
def _confirmed(up) -> Optional[dict]:
    c = up.confirm
    return c if (c or {}).get("kind") == "assembly" else None


def _default_state(bd: dict) -> dict:
    return {"include": bd.get("duplicate_of") is None, "deleted": False, "deleted_by": None, "deleted_at": None, "deleted_reason": None,
            "prev_include": None}


def explicit_flags(up) -> dict[int, dict]:
    """Pre-confirmation flags {index: state} (empty once the bodies are confirmed)."""
    if _confirmed(up):
        return {}
    return {int(k): v for k, v in ((up.ingest or {}).get("body_flags") or {}).items()}


def states(up) -> dict[int, dict]:
    """index -> {include, deleted, deleted_by, deleted_at, deleted_reason, prev_include} for every body; reads old records."""
    A = up.ingest["assembly"]
    c = _confirmed(up)
    flags = explicit_flags(up)
    out = {}
    for bd in A["bodies"]:
        i = bd["index"]
        st = _default_state(bd)
        if c is not None:
            cb = c["bodies"][i]
            st.update(include=bool(cb["include"]), deleted=bool(cb.get("deleted", False)), deleted_by=cb.get("deleted_by"),
                      deleted_at=cb.get("deleted_at"), deleted_reason=cb.get("deleted_reason"), prev_include=cb.get("prev_include"))
        elif i in flags:
            st.update({k: flags[i].get(k, st[k]) for k in st})
        out[i] = st
    return out


def write_states(up, new: dict[int, dict]) -> None:
    """Store the states: into the confirm record when confirmed, else into ingest['body_flags'] (new objects, so the JSON column is saved)."""
    from sqlalchemy.orm.attributes import flag_modified
    c = _confirmed(up)
    if c is not None:
        c = copy.deepcopy(c)
        for cb in c["bodies"]:
            st = new[cb["index"]]
            cb.update(include=st["include"], deleted=st["deleted"], deleted_by=st["deleted_by"], deleted_at=st["deleted_at"],
                      deleted_reason=st["deleted_reason"], prev_include=st["prev_include"])
        up.confirm = c
        flag_modified(up, "confirm")
        return
    A = up.ingest["assembly"]
    flags = {}
    for bd in A["bodies"]:
        st, dflt = new[bd["index"]], _default_state(bd)
        if st != dflt:
            flags[str(bd["index"])] = st
    ing = dict(up.ingest)
    ing["body_flags"] = flags
    up.ingest = ing
    flag_modified(up, "ingest")


def counts_of(st: dict[int, dict]) -> dict:
    live = [s for s in st.values() if not s["deleted"]]
    return {"bodies": len(st), "active": len(live), "included": sum(1 for s in live if s["include"]),
            "skipped": sum(1 for s in live if not s["include"]), "deleted": len(st) - len(live)}


# ------------------------------------------------------------------ mass (the same function and inputs the publish step uses)
def mass_of(s, up, rs, included: set[int]) -> dict:
    """Total mass of the given included bodies from the stored body data, the confirmed (or assigned) material and the rule set's
    part_mass / rollup. Deterministic; equals bodies_view()['mass'] once the same set is published."""
    from dronecad.mass.rollup import PartMassInput, rollup
    from .materials_service import assignments_for
    A = up.ingest["assembly"]
    c = _confirmed(up)
    assigned = {i: a.material_id for i, a in assignments_for(s, up.id).items()}
    inputs = []
    for bd in A["bodies"]:
        i = bd["index"]
        if i not in included:
            continue
        cb = c["bodies"][i] if c else None
        trusted = bd["kind"] == "solid" and (bd["volume_trusted"] or bool(cb and cb.get("accept_volume"))) and bd["volume_mm3"] is not None
        mat = assigned.get(i, cb["material_id"] if cb else None)
        inputs.append(PartMassInput(f"B{i + 1:03d}", bd["label"], bd["volume_mm3"] * 1e-9 if trusted else None,
                                    tuple(x * 1e-3 for x in bd["centroid_mm"]), mat, bool(trusted), parent=up.filename))
    if not inputs:
        return {"mass_g": 0.0, "complete": True, "bodies": 0}
    tree = rollup(inputs, rs, up.filename).to_dict()
    node = tree["children"][0] if tree.get("children") else tree
    return {"mass_g": node["mass_g"], "complete": bool(node["complete"]), "bodies": len(inputs)}


def dependents_of(s, up) -> list[dict]:
    from .release import effective_state
    out = []
    for d in s.query(Design).filter(Design.upload_id == up.id).order_by(Design.id).all():
        stt = effective_state(d)
        out.append({"design_id": d.id, "number": d.number, "method": d.method, "state": stt, "created_by": d.created_by,
                    "frozen": stt in FROZEN_DESIGN_STATES})
    return out


# ------------------------------------------------------------------ planning
def dependents_blockers(deps: list[dict]) -> list[dict]:
    hard = [d for d in deps if d["frozen"]]
    if hard:
        return [{"code": "BODY_DELETE_BLOCKED_DEPENDENTS", "can_override": False,
                 "message": f"{len(hard)} design version(s) built from this upload are {', '.join(sorted({d['state'] for d in hard}))}: "
                            + ", ".join(f"v{d['number']} (design {d['design_id']}, {d['state']})" for d in hard) + ".",
                 "hint": "A frozen or released design is never changed. Upload the file again or create a new version of the design, then skip or delete bodies there."}]
    if deps:
        return [{"code": "BODY_DELETE_BLOCKED_DEPENDENTS", "can_override": True,
                 "message": f"{len(deps)} draft design version(s) were built from this upload: "
                            + ", ".join(f"v{d['number']} (design {d['design_id']}, {d['state']})" for d in deps) + ". Their mass and plans would be out of date.",
                 "hint": "Confirm with confirm_dependents=true (the designs are not changed; regenerate them afterwards), or create a new version."}]
    return []


def check_confirm_change(s, up, new_confirm: dict, acknowledged: bool) -> None:
    """PUT /bodies guard: re-confirming must not change which bodies are included while designs depend on the upload (same rule as skip / delete)."""
    if up.status != "READY":
        return
    cur = states(up)
    before = {i for i, x in cur.items() if x["include"] and not x["deleted"]}
    after = {cb["index"] for cb in new_confirm["bodies"] if cb["include"] and not cb.get("deleted")}
    if before == after:
        return
    deps = dependents_of(s, up)
    for b in dependents_blockers(deps):
        if b["can_override"] and acknowledged:
            continue
        raise err(409, b["code"], b["message"], b["hint"], dependents=deps, can_override=b["can_override"])


ACTIONS = ("skip", "include", "delete", "restore")


def _labels(up, ids):
    bodies = up.ingest["assembly"]["bodies"]
    return [bodies[i]["label"] for i in ids]


def plan(s, up, rs, action: str, ids: list[int] | None, now: str = "", by: str = "", reason: str = "") -> dict:
    """What `action` on `ids` would do. Pure (nothing is written). `ids` None = every deleted body (restore all)."""
    if action not in ACTIONS:
        raise err(422, "BODY_ACTION_UNKNOWN", f"unknown action '{action}'.", f"Use one of: {', '.join(ACTIONS)}.")
    A = up.ingest["assembly"]
    n = len(A["bodies"])
    cur = states(up)
    if ids is None:
        ids = sorted(i for i, st in cur.items() if st["deleted"])
    ids = sorted(set(ids))
    for i in ids:
        if not 0 <= i < n:
            raise err(422, "BODY_UNKNOWN", f"Body index {i} does not exist (this upload has bodies 0..{n - 1}).", "Use the index from GET /api/uploads/{id}/bodies.")
    new = copy.deepcopy(cur)
    changed, unchanged, problems = [], [], []
    for i in ids:
        st = new[i]
        if action in ("skip", "include", "delete") and st["deleted"] and action != "delete":
            problems.append({"index": i, "code": "BODY_DELETED", "message": f"{A['bodies'][i]['label']} is deleted; restore it first."})
            continue
        if action == "skip":
            ok = st["include"] and not st["deleted"]
            if ok:
                st["include"] = False
        elif action == "include":
            ok = not st["include"] and not st["deleted"]
            if ok:
                st["include"] = True
        elif action == "delete":
            ok = not st["deleted"]
            if ok:
                st.update(deleted=True, deleted_by=by or None, deleted_at=now or None, deleted_reason=reason or None, prev_include=st["include"], include=False)
        else:   # restore
            ok = st["deleted"]
            if ok:
                st.update(deleted=False, include=True if st["prev_include"] is None else bool(st["prev_include"]), deleted_by=None, deleted_at=None,
                          deleted_reason=None, prev_include=None)
        (changed if ok else unchanged).append(i)
    before_inc = {i for i, st in cur.items() if st["include"] and not st["deleted"]}
    after_inc = {i for i, st in new.items() if st["include"] and not st["deleted"]}
    set_changed = before_inc != after_inc
    deps = dependents_of(s, up) if set_changed else []
    blockers = [{"code": p["code"], "message": p["message"], "hint": "Restore the body first."} for p in problems]
    if action in ("skip", "delete") and changed and before_inc and not after_inc:
        blockers.append({"code": "ASSEMBLY_WOULD_BE_EMPTY", "message": "No included body would be left: the assembly would be empty.",
                         "hint": "Keep at least one body included, or delete the whole upload from the project page instead."})
    blockers += dependents_blockers(deps)
    return {"action": action, "ids": ids, "labels": _labels(up, ids), "changed": changed, "unchanged": unchanged, "problems": problems,
            "included_set_changes": set_changed, "dependents": deps, "blockers": blockers, "new_states": new,
            "counts": {"before": counts_of(cur), "after": counts_of(new)},
            "mass": {"before": mass_of(s, up, rs, before_inc), "after": mass_of(s, up, rs, after_inc) if set_changed else mass_of(s, up, rs, before_inc)}}


def public_plan(p: dict) -> dict:
    return {k: v for k, v in p.items() if k != "new_states"}


# ------------------------------------------------------------------ API
class SkipIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000, description="body indexes (as listed by GET /api/uploads/{id}/bodies)")
    skip: bool = Field(True, description="true = skip (include false), false = include again")
    confirm_dependents: bool = Field(False, description="DRAFT / READY designs built from this upload: acknowledge they become out of date")
    by: str = Field("", max_length=100, description="name recorded in the audit trail when auth is off (a signed-in user always wins)")


class DeleteIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    reason: str = Field("", max_length=500)
    confirm: bool = Field(False, description="must be true: nothing is ever deleted automatically")
    confirm_dependents: bool = False
    by: str = Field("", max_length=100)


class RestoreIn(BaseModel):
    ids: Optional[list[int]] = Field(None, max_length=5000)
    all: bool = False
    confirm_dependents: bool = False
    by: str = Field("", max_length=100)


def install_body_skip(app, st, sm, rules, db, get_upload):
    from .access import current
    from .assembly_service import bodies_view, is_assembly_upload
    from .materials_service import view_context
    from .pipeline import publish_job, upload_dir

    def who(request: Request, claimed: str) -> tuple[str, str]:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username, p.role
        return (claimed.strip() or "anonymous"), (p.role if p is not None else "")

    def load(s, uid: int):
        s.expire_all()
        up = get_upload(s, uid)
        if not is_assembly_upload(up):
            raise err(409, "NOT_AN_ASSEMBLY", f"upload {uid} has no multi-body record; skip and delete apply to imported assemblies.", "Single-body uploads have nothing to skip.")
        if up.status not in ("AWAITING_CONFIRMATION", "READY"):
            raise err(409, "ASSEMBLY_NOT_READY", f"upload is {up.status}; bodies can be skipped or deleted once they are read (AWAITING_CONFIRMATION) or confirmed (READY).",
                      "Wait for the import to finish.")
        return up

    def refuse(s, up, request, claimed, action, ids, code, message, hint, **extra):
        actor, role = who(request, claimed)
        audit.append(s, actor=actor, actor_role=role, action="bodies.refused", entity_type="upload", entity_id=str(up.id), from_state=up.status, to_state=up.status,
                     detail={"upload_id": up.id, "filename": up.filename, "attempted": action, "body_ids": ids, "code": code, "message": message})
        raise err(409, code, message, hint, **extra)

    def run(uid: int, action: str, ids, request: Request, s, claimed: str, confirm_dependents: bool, reason: str = ""):
        up = load(s, uid)
        rs, _ = view_context(s, rules.active, up)
        actor, role = who(request, claimed)
        now = datetime.now(timezone.utc).isoformat()
        p = plan(s, up, rs, action, ids, now=now, by=actor, reason=reason.strip())
        for b in p["blockers"]:
            if b["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS" and b.get("can_override") and confirm_dependents:
                continue
            extra = {"dependents": p["dependents"], "body_ids": p["ids"], "can_override": b.get("can_override", False)} if b["code"] == "BODY_DELETE_BLOCKED_DEPENDENTS" else {"body_ids": p["ids"]}
            refuse(s, up, request, claimed, action, p["ids"], b["code"], b["message"], b["hint"], **extra)
        if not p["changed"]:
            return {**public_plan(p), "applied": False, "note": "Nothing to change: every selected body is already in that state."}
        old_confirm, old_ingest = copy.deepcopy(up.confirm), copy.deepcopy(up.ingest)
        was_ready = up.status == "READY"
        write_states(up, p["new_states"])
        s.commit()
        if was_ready and p["included_set_changes"]:
            publish_job(sm, st.state_dir, lambda: rules.active, uid)           # same job the confirmation runs; synchronous so the answer is consistent
            s.expire_all()
            up = get_upload(s, uid)
            if up.status != "READY":
                e = up.error or {}
                up.confirm, up.ingest = old_confirm, old_ingest                 # put the previous record back and rebuild, then fail loudly
                s.commit()
                publish_job(sm, st.state_dir, lambda: rules.active, uid)
                s.expire_all()
                raise err(500, "BODY_REPUBLISH_FAILED", f"the parts could not be rebuilt: {e.get('message', 'unknown error')}", "The change was undone. " + str(e.get("hint", "")))
        s.expire_all()
        up = get_upload(s, uid)
        verb = {"skip": "skipped", "include": "included", "delete": "deleted", "restore": "restored"}[action]
        audit.append(s, actor=actor, actor_role=role, action=f"bodies.{verb}", entity_type="upload", entity_id=str(uid), from_state=up.status, to_state=up.status,
                     detail={"upload_id": uid, "filename": up.filename, "body_ids": p["changed"], "labels": _labels(up, p["changed"]), "count": len(p["changed"]),
                             "counts": p["counts"], "mass_g": {"before": p["mass"]["before"]["mass_g"], "after": p["mass"]["after"]["mass_g"]},
                             "reason": reason.strip() or None, "dependents_acknowledged": [d["design_id"] for d in p["dependents"]] if confirm_dependents else []})
        return {**public_plan(p), "applied": True, "status": up.status}

    @app.get("/api/uploads/{uid}/bodies/preview-change")
    def preview_change(uid: int, action: str = "skip", ids: str = "", s=Depends(db)):
        """What skip / include / delete / restore of the given body indexes would do: counts, total mass before and after (the same mass
        function as the assembly view), dependent designs and the blockers. Nothing is written."""
        up = load(s, uid)
        rs, _ = view_context(s, rules.active, up)
        try:
            idx = [int(x) for x in ids.split(",") if x.strip()] if ids.strip() else None
        except ValueError:
            raise err(422, "BODY_IDS_INVALID", f"ids must be comma-separated integers, got '{ids}'.", "Example: ids=3,4,5")
        if idx is None and action != "restore":
            raise err(422, "BODY_IDS_MISSING", "ids is required.", "Example: ?action=skip&ids=3,4,5")
        return public_plan(plan(s, up, rs, action, idx))

    @app.post("/api/uploads/{uid}/bodies/skip")
    def skip_bodies(uid: int, body: SkipIn, request: Request, s=Depends(db)):
        """Skip (skip=true) or include again (skip=false): the body keeps its row but is not a part and not in mass, plans or BOM."""
        return run(uid, "skip" if body.skip else "include", body.ids, request, s, body.by, body.confirm_dependents)

    @app.post("/api/uploads/{uid}/bodies/delete")
    def delete_bodies(uid: int, body: DeleteIn, request: Request, s=Depends(db)):
        """Soft delete: remove bodies from the assembly record (tables, counts, thumbnails, viewer, mass). Restorable; files untouched."""
        if not body.confirm:
            raise err(422, "CONFIRM_REQUIRED", "Deleting bodies needs confirm=true: nothing is deleted automatically.", "Show the person the preview (GET .../bodies/preview-change) and send confirm=true after they agree.")
        return run(uid, "delete", body.ids, request, s, body.by, body.confirm_dependents, body.reason)

    @app.post("/api/uploads/{uid}/bodies/restore")
    def restore_bodies(uid: int, body: RestoreIn, request: Request, s=Depends(db)):
        """Restore deleted bodies (ids, or all=true) to the include state they had before the delete."""
        if not body.all and not body.ids:
            raise err(422, "BODY_IDS_MISSING", "Send ids or all=true.", "")
        return run(uid, "restore", None if body.all else body.ids, request, s, body.by, body.confirm_dependents)

    @app.get("/api/uploads/{uid}/glb-with-skipped")
    def glb_with_skipped(uid: int, k: str = "", s=Depends(db)):
        """The confirmed model plus the SKIPPED bodies (nodes named by label B012, drawn grey), for the 'show skipped' toggle and the
        thumbnails of skipped rows. Deleted bodies are never in it. Cached per skipped set; the uploaded file is not touched."""
        import numpy as np
        from dronecad.geometry.gltf import PartGeo, export_glb
        from .assembly_service import ASM_CODE, MESH_CACHE, _meshes
        s.expire_all()
        up = get_upload(s, uid)
        if not is_assembly_upload(up) or up.status != "READY" or _confirmed(up) is None:
            raise err(409, "NO_CONFIRMED_MODEL", f"upload {uid} has no confirmed assembly model yet (status {up.status}).", "Confirm the bodies first.")
        A, c = up.ingest["assembly"], _confirmed(up)
        stt = states(up)
        d = upload_dir(st.state_dir, uid)
        key = hashlib.sha256(repr([sorted(i for i, x in stt.items() if x["include"] and not x["deleted"]), sorted(i for i, x in stt.items() if not x["include"] and not x["deleted"]),
                                   bool(c.get("apply_orientation")), up.sha256]).encode()).hexdigest()[:16]
        f = d / SKIPPED_GLB.format(key=key)
        if not f.exists():
            rs, _ = view_context(s, rules.active, up)
            meshes = _meshes(st.state_dir, up, d, rs)
            R = np.array(A["axes"]["rotation_to_aircraft"], float) if c.get("apply_orientation") else np.eye(3)
            part_no = {p.part_no.rsplit("-B", 1)[1]: p.part_no for p in up.parts}
            geos = []
            for bd in A["bodies"]:
                i = bd["index"]
                x = stt[i]
                if x["deleted"]:
                    continue
                m = meshes[i].copy()
                if not len(m.faces):
                    continue
                if len(m.vertices):
                    m.vertices = m.vertices @ R.T
                if x["include"]:
                    no = part_no.get(f"{i + 1:03d}")
                    if no is None:
                        continue
                    geos.append(PartGeo(no, m, None, {"part_class": c["bodies"][i]["role"], "label": bd["label"], "status": bd["status"], "body_index": i}))
                else:
                    geos.append(PartGeo(bd["label"], m, None, {"part_class": "unknown", "label": bd["label"], "status": bd["status"], "body_index": i, "skipped": True}))
            export_glb(geos, f)
        return FileResponse(f, media_type="model/gltf-binary", filename=f"{up.filename}.with-skipped.glb")
