"""Delete without regret: move to trash first, delete forever only from the trash (docs/TRASH.md).

* Soft delete ('Move to trash') of a project (with its sub-projects, uploads and designs, as ONE batch), an upload (a part / CAD file)
  and a design version. Trashed rows are hidden from every query (db.HIDE_TRASHED) and restore as one batch.
* Refused (409, with the blocking items) when the target holds a design version that is IN_REVIEW / APPROVED / RELEASED / SUPERSEDED /
  WITHDRAWN, has a release record, or is linked to a change request that is not closed; also while a job is still running.
* An upload that other (not trashed) designs / variant sets are built from is refused with the 'used by' list unless the caller sends
  also_dependents=true (the UI shows the list first).
* Delete forever (purge) only from the trash, only for a batch that was never released, signed off or referenced by a change request,
  only with the exact item name, and it leaves a tombstone entry in the hash-chained audit trail. Nothing is ever purged on a timer.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import Body, Depends, FastAPI, Query, Request
from fastapi.exceptions import HTTPException
from sqlalchemy import delete, func, or_

from . import audit
from .access import current
from .accounts_db import ReleaseEvent, ReleaseRecord
from .db import (ChangeRequest, Design, DesignPart, HIDE_TRASHED, Part, Project, ProductionAssumption, Upload)
from .release import RELEASED_LIKE, effective_state
from .storage import get_store

TRASHED = {"include_trashed": True}
BUSY_UPLOAD = ("UPLOADED", "INGESTING", "PUBLISHING")
BUSY_DESIGN = ("QUEUED", "GENERATING")
LOCKED_STATES = ("IN_REVIEW", "APPROVED") + RELEASED_LIKE
DEFAULT_TERMINAL = ()           # without changereq rules every change request counts as open (the safe side)


class TrashError(Exception):
    def __init__(self, status: int, code: str, message: str, hint: str = "", **extra):
        self.status, self.code, self.message, self.hint, self.extra = status, code, message, hint, extra

    def http(self) -> HTTPException:
        return HTTPException(self.status, {"code": self.code, "message": self.message, "hint": self.hint, **self.extra})


def design_name(d: Design) -> str:
    return f"v{d.number}"


def _utc(t: Optional[datetime]) -> Optional[str]:
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def _q(s, model):
    return s.query(model).execution_options(**TRASHED)


# ------------------------------------------------------------------------------------------------------------------ scope
class Scope:
    """Everything one 'Move to trash' would take along (live rows only; rows already in another batch stay where they are)."""

    def __init__(self):
        self.projects: list[Project] = []
        self.uploads: list[Upload] = []
        self.designs: list[Design] = []
        self.variant_sets: list = []

    def design_ids(self):
        return {d.id for d in self.designs}


def _descendants(s, pid: int) -> list[Project]:
    out, todo = [], [pid]
    while todo:
        cur = todo.pop(0)
        kids = [p for p in _q(s, Project).filter(Project.parent_id == cur, Project.deleted_at.is_(None)).order_by(Project.id)]
        out.extend(kids)
        todo.extend(k.id for k in kids)
    return out


def _variant_sets(s, upload_ids: list[int]) -> list:
    if not upload_ids:
        return []
    from dronecad.variants.db import VariantSet
    return _q(s, VariantSet).filter(VariantSet.upload_id.in_(upload_ids)).order_by(VariantSet.id).all()


def dependents_of_upload(s, up: Upload) -> tuple[list[Design], list]:
    """Live designs built from this upload (or mounting a wing on it as the fuselage) and variant sets made from it."""
    ds = [d for d in _q(s, Design).filter(Design.project_id == up.project_id, Design.deleted_at.is_(None)).order_by(Design.id)
          if d.upload_id == up.id or (d.options or {}).get("fuselage_upload_id") == up.id]
    return ds, _variant_sets(s, [up.id])


def build_scope(s, kind: str, tid: int, with_dependents: bool) -> tuple[Scope, list[Design], list]:
    """(scope, dependents_outside_scope_when_not_included). Raises TrashError 404 for a missing / already trashed target."""
    sc = Scope()
    dep_d, dep_v = [], []
    if kind == "project":
        root = _q(s, Project).filter(Project.id == tid).first()
        if root is None:
            raise TrashError(404, "PROJECT_NOT_FOUND", f"project {tid} not found.", "Use an id from the project list.")
        _require_live(root, "project", root.name)
        sc.projects = [root] + _descendants(s, tid)
        pids = [p.id for p in sc.projects]
        sc.uploads = _q(s, Upload).filter(Upload.project_id.in_(pids), Upload.deleted_at.is_(None)).order_by(Upload.id).all()
        sc.designs = _q(s, Design).filter(Design.project_id.in_(pids), Design.deleted_at.is_(None)).order_by(Design.id).all()
        sc.variant_sets = _variant_sets(s, [u.id for u in sc.uploads])
    elif kind == "upload":
        up = _q(s, Upload).filter(Upload.id == tid).first()
        if up is None:
            raise TrashError(404, "UPLOAD_NOT_FOUND", f"upload {tid} not found.", "Use an id from the project's file list.")
        _require_live(up, "upload", up.filename)
        sc.uploads = [up]
        dep_d, dep_v = dependents_of_upload(s, up)
        if with_dependents:
            sc.designs, sc.variant_sets = dep_d, dep_v
            dep_d, dep_v = [], []
    elif kind == "design":
        d = _q(s, Design).filter(Design.id == tid).first()
        if d is None:
            raise TrashError(404, "DESIGN_NOT_FOUND", f"design {tid} not found.", "Use an id from the project's design list.")
        _require_live(d, "design", design_name(d))
        sc.designs = [d]
    else:
        raise TrashError(422, "BAD_KIND", f"cannot delete a '{kind}'.", "Projects, uploads and designs can be moved to the trash.")
    return sc, dep_d, dep_v


def _require_live(row, kind: str, name: str):
    if row.deleted_at is not None:
        raise TrashError(410, "ITEM_IN_TRASH", f"{kind} {row.id} ('{name}') is already in the trash.",
                         "Restore it from the Trash page to use it again.", trash_batch=row.trash_batch)


# ------------------------------------------------------------------------------------------------------------------ blockers
def _terminal_statuses(rules) -> tuple:
    try:
        from dronecad.rules.cr_common import require_changereq
        return tuple(require_changereq(rules.active).record.terminal_statuses)
    except Exception:                                   # no change-request rules: every request counts as open
        return DEFAULT_TERMINAL


def _cr_refs(s, design_ids: list[int]) -> list[ChangeRequest]:
    if not design_ids:
        return []
    return (_q(s, ChangeRequest).filter(or_(ChangeRequest.base_design_id.in_(design_ids), ChangeRequest.new_design_id.in_(design_ids)))
            .order_by(ChangeRequest.id).all())


def blockers_for(s, rules, sc: Scope) -> list[dict]:
    """Why this scope cannot go to the trash (empty = it can). Sorted, deterministic, plain words."""
    out: list[dict] = []
    ids = [d.id for d in sc.designs]
    recs = {r[0] for r in s.query(ReleaseRecord.design_id).filter(ReleaseRecord.design_id.in_(ids or [0])).execution_options(**TRASHED)}
    for d in sc.designs:
        es = effective_state(d)
        if es in LOCKED_STATES or d.id in recs:
            what = "has a release record" if d.id in recs and es not in LOCKED_STATES else f"is {es}"
            out.append({"code": "DELETE_BLOCKED_RELEASED", "kind": "design", "id": d.id, "name": design_name(d),
                        "message": f"Design {design_name(d)} (project {d.project_id}) {what}: released and in-review versions are evidence and are never removed."})
    term = _terminal_statuses(rules)
    for r in _cr_refs(s, ids):
        if r.status not in term:
            ref = r.base_design_id if r.base_design_id in ids else r.new_design_id
            out.append({"code": "DELETE_BLOCKED_CHANGE_REQUEST", "kind": "change_request", "id": r.id, "name": r.title,
                        "message": f"Change request #{r.id} '{r.title}' ({r.status}) refers to design {ref}; close it first."})
    for d in sc.designs:
        if d.status in BUSY_DESIGN:
            out.append({"code": "DELETE_BLOCKED_BUSY", "kind": "design", "id": d.id, "name": design_name(d),
                        "message": f"Design {design_name(d)} is still being generated ({d.status})."})
    for u in sc.uploads:
        if u.status in BUSY_UPLOAD:
            out.append({"code": "DELETE_BLOCKED_BUSY", "kind": "upload", "id": u.id, "name": u.filename,
                        "message": f"Upload '{u.filename}' is still being processed ({u.status})."})
    return sorted(out, key=lambda b: (b["code"], b["kind"], b["id"]))


def _hint_for(blockers: list[dict], used_by: list[dict]) -> str:
    codes = {b["code"] for b in blockers}
    if "DELETE_BLOCKED_RELEASED" in codes:
        return ("Withdraw or supersede the released / in-review version through the release workflow first "
                "(Release panel: recall, or withdraw), then delete. A released version is never removed.")
    if "DELETE_BLOCKED_CHANGE_REQUEST" in codes:
        return "Close or reject the open change request(s) on the Changes page, then delete."
    if "DELETE_BLOCKED_BUSY" in codes:
        return "Wait until the job has finished (the status shows READY or FAILED), then delete."
    if used_by:
        return "Also move the listed items to the trash (confirm 'also move these'), or delete them first."
    return ""


def item_rows(sc: Scope) -> dict:
    return {"projects": [{"id": p.id, "name": p.name, "parent_id": p.parent_id} for p in sc.projects],
            "uploads": [{"id": u.id, "name": u.filename, "status": u.status, "project_id": u.project_id} for u in sc.uploads],
            "designs": [{"id": d.id, "name": design_name(d), "number": d.number, "method": d.method, "state": effective_state(d),
                         "project_id": d.project_id, "upload_id": d.upload_id} for d in sc.designs],
            "variant_sets": [{"id": v.id, "name": v.name, "upload_id": v.upload_id} for v in sc.variant_sets]}


def counts_of(s, sc: Scope) -> dict:
    up_ids = [u.id for u in sc.uploads]
    parts = s.query(func.count(Part.id)).filter(Part.upload_id.in_(up_ids or [0])).execution_options(**TRASHED).scalar() or 0
    return {"projects": len(sc.projects), "uploads": len(sc.uploads), "designs": len(sc.designs), "variant_sets": len(sc.variant_sets), "parts": parts}


def target_name(s, kind: str, tid: int) -> str:
    if kind == "project":
        return _q(s, Project).filter(Project.id == tid).one().name
    if kind == "upload":
        return _q(s, Upload).filter(Upload.id == tid).one().filename
    return design_name(_q(s, Design).filter(Design.id == tid).one())


def preview(s, rules, kind: str, tid: int, also_dependents: bool = False) -> dict:
    """The dry run: what would go to the trash, what blocks it, what else depends on it. Deterministic, writes nothing."""
    sc, dep_d, dep_v = build_scope(s, kind, tid, also_dependents)
    blockers = blockers_for(s, rules, sc)
    used_by = ([{"kind": "design", "id": d.id, "name": design_name(d), "message": f"Design {design_name(d)} ({effective_state(d)}) is built from this upload."}
                for d in dep_d] +
               [{"kind": "variant_set", "id": v.id, "name": v.name, "message": f"Variant set '{v.name}' is made from this upload."} for v in dep_v])
    with_dep = None
    if used_by and kind == "upload":                      # would 'also move these' work? (shows the release blockers of the dependents)
        sc2, _, _ = build_scope(s, kind, tid, True)
        with_dep = blockers_for(s, rules, sc2)
    return {"kind": kind, "id": tid, "name": target_name(s, kind, tid), "will_trash": item_rows(sc), "counts": counts_of(s, sc),
            "blockers": blockers, "used_by": used_by,
            "can_delete": not blockers and not used_by,
            "can_delete_with_dependents": (not (with_dep if with_dep is not None else blockers)),
            "also_dependents": also_dependents,
            "hint": _hint_for(blockers if blockers else (with_dep or []), used_by),
            "note": "Nothing is destroyed: the items go to the Trash page and can be restored as they were."}


# ------------------------------------------------------------------------------------------------------------------ move to trash
def _who(request: Request) -> tuple[str, str]:
    p = current(request)
    return (p.username, p.role) if p is not None else ("unknown", "")


def new_batch(kind: str, tid: int) -> str:
    return f"{kind}-{tid}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}"


def move_to_trash(s, rules, request: Request, kind: str, tid: int, reason: str, also_dependents: bool) -> dict:
    sc, dep_d, dep_v = build_scope(s, kind, tid, also_dependents)
    blockers = blockers_for(s, rules, sc)
    if blockers:
        codes = [b["code"] for b in blockers]
        code = "DELETE_BLOCKED_RELEASED" if "DELETE_BLOCKED_RELEASED" in codes else codes[0]
        raise TrashError(409, code, f"{target_name(s, kind, tid)} cannot be moved to the trash: " + "; ".join(b["message"] for b in blockers[:5]),
                         _hint_for(blockers, []), blockers=blockers)
    if dep_d or dep_v:
        used = [{"kind": "design", "id": d.id, "name": design_name(d)} for d in dep_d] + [{"kind": "variant_set", "id": v.id, "name": v.name} for v in dep_v]
        raise TrashError(409, "DELETE_BLOCKED_IN_USE", f"'{target_name(s, kind, tid)}' is used by {len(used)} other item(s): "
                         + ", ".join(f"{u['kind'].replace('_', ' ')} {u['name']}" for u in used[:8]) + ".",
                         "Confirm 'also move these to the trash' (also_dependents=true), or delete the dependent items first.", used_by=used)
    who, role = _who(request)
    now = datetime.now(timezone.utc)
    batch = new_batch(kind, tid)
    name = target_name(s, kind, tid)
    reason = (reason or "").strip()[:500] or None
    for row in [*sc.projects, *sc.uploads, *sc.designs]:
        row.deleted_at, row.deleted_by, row.deleted_reason, row.trash_batch = now, who, reason, batch
    # variant sets carry no column of their own: they hide with their upload (db.HIDE_TRASHED / trash install) and return with it
    counts = counts_of(s, sc)
    audit.append(s, actor=who, actor_role=role, action="trash.moved", entity_type=kind, entity_id=tid, from_state="active", to_state="trashed",
                 detail={"name": name, "batch": batch, "reason": reason or "", "counts": counts, "also_dependents": also_dependents,
                         **{k: [{"id": x["id"], "name": x["name"]} for x in v] for k, v in item_rows(sc).items()}}, commit=False)
    s.commit()
    return {"batch": batch, "kind": kind, "id": tid, "name": name, "counts": counts, "deleted_by": who, "deleted_at": now.isoformat(),
            "restore": f"/api/trash/{batch}/restore", "note": "Moved to the trash. Nothing was destroyed; restore it from the Trash page."}


# ------------------------------------------------------------------------------------------------------------------ batches
def _batch_rows(s, batch: str) -> Scope:
    sc = Scope()
    sc.projects = _q(s, Project).filter(Project.trash_batch == batch).order_by(Project.id).all()
    sc.uploads = _q(s, Upload).filter(Upload.trash_batch == batch).order_by(Upload.id).all()
    sc.designs = _q(s, Design).filter(Design.trash_batch == batch).order_by(Design.id).all()
    sc.variant_sets = _variant_sets(s, [u.id for u in sc.uploads])
    return sc


def _root(sc: Scope, batch: str):
    """(kind, row) of the item the user deleted: the batch id starts with its kind and id."""
    kind, _, rest = batch.partition("-")
    tid = int(rest.split("-")[0])
    rows = {"project": sc.projects, "upload": sc.uploads, "design": sc.designs}.get(kind, [])
    return kind, next((r for r in rows if r.id == tid), None)


def _name(kind: str, row) -> str:
    return row.name if kind == "project" else row.filename if kind == "upload" else design_name(row)


def purge_blockers(s, state_dir: Path, sc: Scope) -> list[dict]:
    """Why this batch can NOT be deleted forever (empty = purgeable)."""
    out: list[dict] = []
    ids = [d.id for d in sc.designs]
    recs = {r[0] for r in s.query(ReleaseRecord.design_id).filter(ReleaseRecord.design_id.in_(ids or [0])).execution_options(**TRASHED)}
    evs = {r[0] for r in s.query(ReleaseEvent.design_id).filter(ReleaseEvent.design_id.in_(ids or [0])).execution_options(**TRASHED)}
    for d in sc.designs:
        if d.id in recs or effective_state(d) in LOCKED_STATES:
            out.append({"code": "PURGE_BLOCKED_RELEASED", "message": f"Design {design_name(d)} has a release record or was released: that evidence is kept forever."})
        elif d.id in evs:
            out.append({"code": "PURGE_BLOCKED_RELEASE_HISTORY", "message": f"Design {design_name(d)} went through the release workflow (submit / review): its history is kept."})
        if (state_dir / "releases" / str(d.id)).exists():
            out.append({"code": "PURGE_BLOCKED_RELEASED", "message": f"Design {design_name(d)} has a released package on disk: it is never deleted."})
    for r in _cr_refs(s, ids):
        out.append({"code": "PURGE_BLOCKED_CHANGE_REQUEST", "message": f"Change request #{r.id} '{r.title}' refers to a design in this batch: the change history is kept."})
    pids = [p.id for p in sc.projects]
    if pids:
        for r in _q(s, ChangeRequest).filter(ChangeRequest.project_id.in_(pids)).order_by(ChangeRequest.id):
            if r.base_design_id not in ids and r.new_design_id not in ids:
                out.append({"code": "PURGE_BLOCKED_CHANGE_REQUEST", "message": f"Change request #{r.id} '{r.title}' belongs to a project in this batch: the change history is kept."})
    seen, uniq = set(), []
    for b in out:
        k = (b["code"], b["message"])
        if k not in seen:
            seen.add(k)
            uniq.append(b)
    return sorted(uniq, key=lambda b: (b["code"], b["message"]))


def list_batches(s, state_dir: Path) -> list[dict]:
    names: dict[str, None] = {}
    for model in (Project, Upload, Design):
        for (b,) in s.query(model.trash_batch).filter(model.trash_batch.isnot(None)).distinct().execution_options(**TRASHED):
            names[b] = None
    out = []
    for batch in names:
        sc = _batch_rows(s, batch)
        kind, root = _root(sc, batch)
        if root is None:                                   # a root that is gone: show the batch by id, still restorable / listed
            kind, root = "?", None
        pb = purge_blockers(s, state_dir, sc)
        rb = restore_blocker(s, kind, root) if root is not None else None
        items = item_rows(sc)
        out.append({"batch": batch, "kind": kind, "id": root.id if root is not None else None, "name": _name(kind, root) if root is not None else batch,
                    "context": _context(s, kind, root), "deleted_at": _utc(root.deleted_at) if root is not None else None,
                    "deleted_by": root.deleted_by if root is not None else None, "reason": root.deleted_reason if root is not None else None,
                    "counts": counts_of(s, sc), "items": items,
                    "restorable": rb is None, "restore_blocked": rb,
                    "purgeable": not pb, "purge_blockers": pb})
    return sorted(out, key=lambda b: (b["deleted_at"] or "", b["batch"]), reverse=True)


def _context(s, kind: str, row) -> str:
    if row is None:
        return ""
    if kind == "project":
        par = _q(s, Project).filter(Project.id == row.parent_id).first() if row.parent_id else None
        return f"inside {par.name}" if par else "top level"
    pr = _q(s, Project).filter(Project.id == row.project_id).first()
    if kind == "upload":
        return f"in project {pr.name}" if pr else ""
    up = _q(s, Upload).filter(Upload.id == row.upload_id).first()
    return f"of {up.filename} in project {pr.name}" if up and pr else ""


def restore_blocker(s, kind: str, root) -> Optional[dict]:
    """None when the batch can come back; else {code, message, hint}: the parent is still in the trash."""
    parents = []
    if kind == "project" and root.parent_id:
        parents.append(("parent project", _q(s, Project).filter(Project.id == root.parent_id).first()))
    elif kind in ("upload", "design"):
        parents.append(("project", _q(s, Project).filter(Project.id == root.project_id).first()))
        if kind == "design":
            parents.append(("upload", _q(s, Upload).filter(Upload.id == root.upload_id).first()))
    for label, par in parents:
        if par is not None and par.deleted_at is not None:
            nm = par.name if isinstance(par, Project) else par.filename
            return {"code": "ITEM_PARENT_IN_TRASH", "message": f"Its {label} '{nm}' is still in the trash.",
                    "hint": f"Restore the {label} first (batch {par.trash_batch}); this item comes back inside it."}
    return None


def restore(s, request: Request, batch: str) -> dict:
    sc = _batch_rows(s, batch)
    if not (sc.projects or sc.uploads or sc.designs):
        raise TrashError(404, "TRASH_BATCH_NOT_FOUND", f"there is no trash batch '{batch}'.", "Use a batch id from GET /api/trash (it may already be restored or deleted forever).")
    kind, root = _root(sc, batch)
    if root is not None:
        rb = restore_blocker(s, kind, root)
        if rb:
            raise TrashError(409, rb["code"], f"'{_name(kind, root)}' cannot be restored: {rb['message']}", rb["hint"])
    who, role = _who(request)
    counts = counts_of(s, sc)
    rows = item_rows(sc)
    for row in [*sc.projects, *sc.uploads, *sc.designs]:
        row.deleted_at = row.deleted_by = row.deleted_reason = row.trash_batch = None
    audit.append(s, actor=who, actor_role=role, action="trash.restored", entity_type=kind, entity_id=root.id if root is not None else "", from_state="trashed",
                 to_state="active", detail={"name": _name(kind, root) if root is not None else "", "batch": batch, "counts": counts,
                                            **{k: [{"id": x["id"], "name": x["name"]} for x in v] for k, v in rows.items()}}, commit=False)
    s.commit()
    return {"batch": batch, "kind": kind, "id": root.id if root is not None else None, "name": _name(kind, root) if root is not None else "", "counts": counts,
            "restored_by": who}


# ------------------------------------------------------------------------------------------------------------------ purge
def _safe_dir(state_dir: Path, sub: str, tid: int) -> Optional[Path]:
    """state/<sub>/<id> for an integer id, only when it really lies inside state/<sub> (no symlink escapes)."""
    base = (state_dir / sub).resolve()
    d = base / str(int(tid))
    if not d.exists() and not d.is_symlink():
        return None
    if d.is_symlink():
        d.unlink()                                          # never follow a link out of the state directory
        return None
    r = d.resolve()
    if r.parent != base:
        return None
    return r


def _tree_sha(d: Path) -> tuple[int, str]:
    """(file count, sha256 over the sorted (relative path, content sha256) pairs): proves what was removed."""
    h, n = hashlib.sha256(), 0
    for f in sorted(p for p in d.rglob("*") if p.is_file() and not p.is_symlink()):
        h.update(f.relative_to(d).as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).hexdigest().encode() + b"\n")
        n += 1
    return n, h.hexdigest()


def purge(s, state_dir: Path, request: Request, batch: str, confirm_name: Optional[str]) -> dict:
    sc = _batch_rows(s, batch)
    if not (sc.projects or sc.uploads or sc.designs):
        raise TrashError(404, "TRASH_BATCH_NOT_FOUND", f"there is no trash batch '{batch}'.", "Use a batch id from GET /api/trash.")
    kind, root = _root(sc, batch)
    if root is None:
        raise TrashError(409, "TRASH_BATCH_BROKEN", f"the batch '{batch}' has no root item.", "Restore it, then delete the item again from its page.")
    pb = purge_blockers(s, state_dir, sc)
    if pb:
        raise TrashError(409, "PURGE_BLOCKED", f"'{_name(kind, root)}' cannot be deleted forever: " + " ".join(b["message"] for b in pb[:4]),
                         "Items that were released, reviewed or referenced by a change request stay in the trash (restorable) so the evidence survives.", blockers=pb)
    name = _name(kind, root)
    if confirm_name is None or confirm_name != name:
        raise TrashError(422, "CONFIRM_NAME_MISMATCH", f"to delete '{name}' forever, send its exact name as confirm_name"
                         + ("" if confirm_name is None else f" (you sent '{confirm_name}')") + ".",
                         "Type the name exactly as shown, including capitals and spaces.")
    who, role = _who(request)
    counts = counts_of(s, sc)
    up_ids, des_ids, proj_ids = [u.id for u in sc.uploads], [d.id for d in sc.designs], [p.id for p in sc.projects]
    # what is removed from disk (sha256 over the files, taken BEFORE anything is deleted)
    plan, file_count, sums = [], 0, []
    for sub, ids in (("uploads", up_ids), ("designs", des_ids)):
        for i in ids:
            d = _safe_dir(state_dir, sub, i)
            if d is not None:
                n, sha = _tree_sha(d)
                plan.append((sub, i, d))
                file_count += n
                sums.append(f"{sub}/{i}:{sha}")
    files_sha = hashlib.sha256("\n".join(sums).encode()).hexdigest()
    tomb = {"name": name, "batch": batch, "counts": counts, "files_removed": file_count, "files_sha256": files_sha,
            "uploads": [{"id": u.id, "filename": u.filename, "sha256": u.sha256, "project_id": u.project_id} for u in sc.uploads],
            "designs": [{"id": d.id, "number": d.number, "method": d.method, "project_id": d.project_id} for d in sc.designs],
            "projects": [{"id": p.id, "name": p.name} for p in sc.projects],
            "deleted_by": root.deleted_by, "deleted_at": _utc(root.deleted_at), "reason": root.deleted_reason or "",
            "note": "tombstone: the rows and files of this item were deleted forever; this entry is the only trace"}
    _delete_rows(s, proj_ids, up_ids, des_ids)
    audit.append(s, actor=who, actor_role=role, action="trash.purged", entity_type=kind, entity_id=root.id, from_state="trashed", to_state="deleted",
                 detail=tomb, commit=False)
    s.commit()
    failed = []
    for sub, i, d in plan:
        try:
            shutil.rmtree(d)
        except OSError as e:
            failed.append(f"{sub}/{i}: {e.strerror or e}")
        try:
            get_store().delete_prefix(f"{sub}/{i}")
        except Exception as e:                                  # noqa: BLE001  (a store outage must not hide that the rows are gone)
            failed.append(f"store {sub}/{i}: {type(e).__name__}")
    if failed:
        audit.append(s, actor=who, actor_role=role, action="trash.purge_files_left", entity_type=kind, entity_id=root.id, detail={"batch": batch, "left": failed})
    return {"batch": batch, "kind": kind, "name": name, "counts": counts, "files_removed": file_count - len(failed), "files_sha256": files_sha,
            "files_left": failed, "deleted_by": who}


def _delete_rows(s, proj_ids: list[int], up_ids: list[int], des_ids: list[int]) -> None:
    from dronecad.techniques.db import TechniqueChoice
    from dronecad.variants.db import VariantSet
    from .cnc_service import CncChoice
    from .materials_service import BodyMaterialAssignment
    from .moulding_service import MouldingChoice
    from .payload_service import PayloadInterfaceUser, PayloadOption
    from .quality_service import QualityChoice
    for kind, ids in (("design", des_ids), ("upload", up_ids)):
        if ids:
            for model in (ProductionAssumption, MouldingChoice, CncChoice, QualityChoice, TechniqueChoice):
                s.execute(delete(model).where(model.target_kind == kind, model.target_id.in_(ids)))
    if des_ids:
        s.execute(delete(DesignPart).where(DesignPart.design_id.in_(des_ids)))
        s.execute(delete(Design).where(Design.id.in_(des_ids)))
    if up_ids:
        s.execute(delete(BodyMaterialAssignment).where(BodyMaterialAssignment.upload_id.in_(up_ids)))
        s.execute(delete(VariantSet).where(VariantSet.upload_id.in_(up_ids)))
        s.execute(delete(Part).where(Part.upload_id.in_(up_ids)))
        s.execute(delete(Upload).where(Upload.id.in_(up_ids)))
    if proj_ids:
        s.execute(delete(PayloadOption).where(PayloadOption.project_id.in_(proj_ids)))
        s.execute(delete(PayloadInterfaceUser).where(PayloadInterfaceUser.project_id.in_(proj_ids)))
        for pid in sorted(proj_ids, reverse=True):          # children (higher ids) before parents
            s.execute(delete(Project).where(Project.id == pid))


# ------------------------------------------------------------------------------------------------------------------ install
def install_trash(app: FastAPI, st, sm, rules, db) -> None:
    """Routes: DELETE /api/{projects,uploads,designs}/{id}, delete-preview, GET /api/trash, restore, purge, empty trash."""
    from dronecad.variants.db import VariantSet
    from sqlalchemy.orm import with_loader_criteria
    if not getattr(install_trash, "_hidden", False):          # variant sets hide with their upload (registered once per process)
        from .db import _live_upload_ids
        install_trash._hidden = True
        HIDE_TRASHED.append(with_loader_criteria(VariantSet, lambda cls: cls.upload_id.in_(_live_upload_ids()), include_aliases=True))

    def run(fn, *a):
        try:
            return fn(*a)
        except TrashError as e:
            raise e.http()

    @app.get("/api/projects/{pid}/delete-preview")
    def project_preview(pid: int, s=Depends(db)):
        return run(preview, s, rules, "project", pid)

    @app.get("/api/uploads/{uid}/delete-preview")
    def upload_preview(uid: int, also_dependents: bool = False, s=Depends(db)):
        return run(preview, s, rules, "upload", uid, also_dependents)

    @app.get("/api/designs/{did}/delete-preview")
    def design_preview(did: int, s=Depends(db)):
        return run(preview, s, rules, "design", did)

    @app.delete("/api/projects/{pid}")
    def delete_project(pid: int, request: Request, reason: str = Query("", max_length=500), s=Depends(db)):
        """Move a project with all its sub-projects, uploads and designs to the trash as one batch (restorable)."""
        return run(move_to_trash, s, rules, request, "project", pid, reason, False)

    @app.delete("/api/uploads/{uid}")
    def delete_upload(uid: int, request: Request, reason: str = Query("", max_length=500), also_dependents: bool = False, s=Depends(db)):
        return run(move_to_trash, s, rules, request, "upload", uid, reason, also_dependents)

    @app.delete("/api/designs/{did}")
    def delete_design(did: int, request: Request, reason: str = Query("", max_length=500), s=Depends(db)):
        return run(move_to_trash, s, rules, request, "design", did, reason, False)

    @app.get("/api/trash")
    def get_trash(s=Depends(db)):
        batches = list_batches(s, st.state_dir)
        return {"batches": batches, "count": len(batches), "purgeable": sum(1 for b in batches if b["purgeable"]),
                "note": "Trashed items are hidden everywhere and restorable. Nothing is deleted on a timer."}

    @app.post("/api/trash/{batch}/restore")
    def restore_batch(batch: str, request: Request, s=Depends(db)):
        return run(restore, s, request, batch)

    @app.delete("/api/trash/{batch}")
    def purge_batch(batch: str, request: Request, body: Optional[dict] = Body(None), s=Depends(db)):
        """Delete forever (needs the exact item name as confirm_name; only never-released items)."""
        return run(purge, s, st.state_dir, request, batch, (body or {}).get("confirm_name"))

    @app.delete("/api/trash")
    def empty_trash(request: Request, s=Depends(db)):
        """Delete forever every purgeable batch; the others are skipped and reported (never forced)."""
        purged, skipped = [], []
        for b in list_batches(s, st.state_dir):
            if not b["purgeable"] or b["id"] is None:
                skipped.append({"batch": b["batch"], "name": b["name"], "reasons": [x["message"] for x in b["purge_blockers"]] or ["batch has no root item"]})
                continue
            try:
                r = purge(s, st.state_dir, request, b["batch"], b["name"])
                purged.append({"batch": b["batch"], "name": b["name"], "counts": r["counts"], "files_left": r["files_left"]})
            except TrashError as e:
                skipped.append({"batch": b["batch"], "name": b["name"], "reasons": [e.message]})
        who, role = _who(request)
        audit.append(s, actor=who, actor_role=role, action="trash.emptied", entity_type="trash", entity_id="",
                     detail={"purged": [p["batch"] for p in purged], "skipped": [x["batch"] for x in skipped]})
        return {"purged": purged, "skipped": skipped}
