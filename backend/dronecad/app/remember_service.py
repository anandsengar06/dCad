"""Remember decisions across revisions (docs/REMEMBER_DECISIONS.md, rule CHG-REM-001 in changereq.yaml).

When a new revision of an airframe (multi-body STEP) or of a single part is uploaded into a project that already has a confirmed upload of
the same kind, the bodies the app has seen before are recognised and the earlier answers are OFFERED again:

    units / scale, orientation, part type (role), material, skip / delete, name, and the Make choice (process + build) per body.

Matching is deterministic and explainable: a body is SAME when its name matches (case and spacing ignored; bodies without a name in the
file form one group) AND every fingerprint value stored at ingest (kind, volume, surface area, bounding-box extents, centroid) is within
the CHG-REM-001 tolerances. Name equal but geometry beyond a tolerance -> CHANGED (asked again, with what changed); no partner -> NEW
(asked); an earlier body without a partner -> REMOVED (listed). Units and orientation are carried only when the new file's evidence agrees
(same proposed unit scale, overall size within the unit ratio factor, same proposed axes).

Nothing is applied by looking: GET .../revision-match writes nothing. One confirmation by a named person (POST .../revision-match/confirm)
applies the carried answers together with the person's answers for every changed / new body, stores the link new revision -> source
revision (table revision_links) and writes an audit entry. The geometry is never changed; only decisions are carried.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Design, Upload, now

RULE_ID = "CHG-REM-001"
SAME, CHANGED, NEW, REMOVED = "same", "changed", "new", "removed"


class RevisionLink(Base):
    """One confirmed carry-over: the new upload, the earlier revision its answers came from, what was carried and what the person
    answered. Append-only in use (a row is written once per confirmation; the newest row of an upload is the current link)."""
    __tablename__ = "revision_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    source_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))                        # assembly | single
    upload_rev: Mapped[int] = mapped_column(Integer)
    source_rev: Mapped[int] = mapped_column(Integer)
    picked_by: Mapped[str] = mapped_column(String(10))                   # latest | person
    match_hash: Mapped[str] = mapped_column(String(64))
    rule_id: Mapped[str] = mapped_column(String(40), default=RULE_ID)
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    carried: Mapped[dict] = mapped_column(JSON, default=dict)            # what was applied from the source (units, orientation, bodies, make)
    answered: Mapped[dict] = mapped_column(JSON, default=dict)           # the person's answers for changed / new bodies
    confirmed_by: Mapped[str] = mapped_column(String(100))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RememberError(Exception):
    def __init__(self, status: int, code: str, message: str, hint: str = "", **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.hint, self.extra = status, code, message, hint, extra

    def http(self) -> HTTPException:
        return HTTPException(self.status, {"code": self.code, "message": self.message, "hint": self.hint, **self.extra})


def rules_of(rs):
    ch = getattr(rs, "changereq", None)
    T = getattr(ch, "revision_match", None) if ch is not None else None
    if T is None:
        raise RememberError(409, "REMEMBER_RULES_MISSING", f"Rule set {rs.ruleset_id} has no revision_match section (CHG-REM-001) in changereq.yaml.",
                            "Add the revision_match section (see the shipped changereq.yaml) through the rule approval flow; until then confirm the new revision as usual.")
    return T


# ------------------------------------------------------------------ fingerprints (stored at ingest; nothing heavy here)
def single_fingerprint(mesh, unit_scale: float) -> dict:
    """Fingerprint of a single-part upload in the file's own axes, scaled to mm with the PROPOSED unit scale. Computed once at ingest."""
    import numpy as np
    k = float(unit_scale)
    b = np.asarray(mesh.bounds, float) * k
    watertight = bool(getattr(mesh, "is_watertight", False))
    vol = float(abs(mesh.volume)) * k ** 3 if watertight else None
    cen = (np.asarray(mesh.center_mass, float) if watertight else b.mean(axis=0) / k) * k
    r = lambda v, n=3: None if v is None else round(float(v), n)
    return {"kind": "solid" if watertight else "surface", "volume_mm3": r(vol, 1), "area_mm2": r(float(mesh.area) * k * k, 1),
            "extents_mm": [r(b[1][i] - b[0][i], 2) for i in range(3)], "centroid_mm": [r(x, 2) for x in cen], "unit_scale": k}


def _body_fp(bd: dict) -> dict:
    return {"kind": bd.get("kind"), "volume_mm3": bd.get("volume_mm3"), "area_mm2": bd.get("area_mm2"),
            "extents_mm": bd.get("extents_mm"), "centroid_mm": bd.get("centroid_mm")}


def kind_of(up) -> Optional[str]:
    ing = up.ingest or {}
    if not ing:
        return None
    return "assembly" if ing.get("source_kind") == "assembly" else "single"


def _name_key(name: Optional[str], from_file: bool) -> Optional[str]:
    if not from_file or not name:
        return None                       # bodies without a name in the file: one group, matched by fingerprint only
    return " ".join(str(name).split()).casefold()


def _rel(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-9)


def compare(new: dict, old: dict, T) -> list[dict]:
    """Every fingerprint value beyond its CHG-REM-001 tolerance, with the earlier and the new value (SI-derived mm units)."""
    out = []

    def diff(what, unit, o, n, tol, **kw):
        out.append({"what": what, "unit": unit, "source": o, "new": n, "tolerance": tol, "rule_id": RULE_ID, **kw})

    if new.get("kind") != old.get("kind"):
        diff("kind", "", old.get("kind"), new.get("kind"), "equal")
    for key, what, unit, tp in (("volume_mm3", "volume", "mm3", T.volume_tol_pct), ("area_mm2", "surface area", "mm2", T.area_tol_pct)):
        o, n = old.get(key), new.get(key)
        if o is None and n is None:
            continue
        if o is None or n is None:
            diff(what, unit, o, n, f"{tp:g} %")
        elif _rel(n, o) * 100 > tp:
            diff(what, unit, o, n, f"{tp:g} %", change_pct=round((n - o) / max(abs(o), 1e-9) * 100, 2))
    oe, ne = old.get("extents_mm") or [], new.get("extents_mm") or []
    if len(oe) == 3 and len(ne) == 3:
        for ax, o, n in zip("xyz", oe, ne):
            tol = max(T.extent_tol_mm, T.extent_tol_pct / 100 * abs(o))
            if abs(n - o) > tol:
                diff(f"size {ax}", "mm", o, n, f"{T.extent_tol_mm:g} mm or {T.extent_tol_pct:g} %")
    elif oe != ne:
        diff("size", "mm", oe, ne, "equal")
    oc, nc = old.get("centroid_mm"), new.get("centroid_mm")
    if oc and nc and len(oc) == 3 and len(nc) == 3:
        d = math.dist(oc, nc)
        if d > T.centroid_tol_mm:
            diff("position", "mm", oc, nc, f"{T.centroid_tol_mm:g} mm", moved_mm=round(d, 3))
    elif oc != nc:
        diff("position", "mm", oc, nc, "equal")
    return out


def _score(new: dict, old: dict) -> float:
    """Closeness of two fingerprints within tolerance (pairing order only; deterministic)."""
    s = 0.0
    for key in ("volume_mm3", "area_mm2"):
        if new.get(key) is not None and old.get(key) is not None:
            s += _rel(new[key], old[key])
    if new.get("centroid_mm") and old.get("centroid_mm"):
        s += math.dist(new["centroid_mm"], old["centroid_mm"])
    return round(s, 9)


def match_bodies(new_bodies: list[dict], old_bodies: list[dict], T) -> tuple[list[tuple[int, Optional[int], str, list]], list[int]]:
    """[(new index, old index or None, status, diffs)] in new file order, and the old indices without a partner (removed).
    Within a name group: pairs within every tolerance first (closest first, ties by index), then the rest in file order (changed)."""
    def groups(bodies):
        g: dict = {}
        for b in bodies:
            g.setdefault(b["key"], []).append(b)
        return g
    gn, go = groups(new_bodies), groups(old_bodies)
    pairs: dict[int, tuple[Optional[int], str, list]] = {}
    used_old: set[int] = set()
    for key in sorted(gn, key=lambda k: (k is None, k or "")):
        news, olds = gn[key], go.get(key, [])
        cand = []
        for nb in news:
            for ob in olds:
                if not compare(nb["fp"], ob["fp"], T):
                    cand.append((_score(nb["fp"], ob["fp"]), nb["index"], ob["index"]))
        for _, ni, oi in sorted(cand):
            if ni in pairs or oi in used_old:
                continue
            pairs[ni] = (oi, SAME, [])
            used_old.add(oi)
        if key is None:
            continue                       # bodies without names are never paired as 'changed' by position alone: they are new / removed
        rest_new = [nb for nb in news if nb["index"] not in pairs]
        rest_old = [ob for ob in olds if ob["index"] not in used_old]
        for nb, ob in zip(rest_new, rest_old):
            pairs[nb["index"]] = (ob["index"], CHANGED, compare(nb["fp"], ob["fp"], T))
            used_old.add(ob["index"])
    out = []
    for nb in sorted(new_bodies, key=lambda b: b["index"]):
        oi, stt, diffs = pairs.get(nb["index"], (None, NEW, []))
        out.append((nb["index"], oi, stt, diffs))
    removed = sorted(ob["index"] for ob in old_bodies if ob["index"] not in used_old)
    return out, removed


# ------------------------------------------------------------------ revisions and sources
def rev_no(s, up) -> int:
    """Revision number of an upload in its project: its position among the project's CAD uploads (trashed ones count, so numbers never move)."""
    q = (s.query(Upload.id).filter(Upload.project_id == up.project_id, Upload.id <= up.id, Upload.status != "REFERENCE")
         .execution_options(include_trashed=True))
    return q.count()


def candidates(s, up) -> list:
    """Confirmed uploads of the same kind in the same project (newest first), never the upload itself."""
    k = kind_of(up)
    rows = (s.query(Upload).filter(Upload.project_id == up.project_id, Upload.id != up.id, Upload.status == "READY")
            .order_by(Upload.id.desc()).all())
    return [u for u in rows if u.confirm and kind_of(u) == k]


def default_source(s, up):
    c = candidates(s, up)
    older = [u for u in c if u.id < up.id]
    return (older or c or [None])[0]


def _cand_dict(s, u) -> dict:
    c = u.confirm or {}
    return {"upload_id": u.id, "rev": rev_no(s, u), "filename": u.filename, "confirmed_by": c.get("confirmed_by"), "confirmed_at": c.get("confirmed_at"),
            "created_at": u.created_at.isoformat() if u.created_at else None}


# ------------------------------------------------------------------ the decisions of the source
def _saved_orientation(s, uid: int) -> Optional[dict]:
    from .orientation_service import _latest
    from dronecad.geometry import orientation as ori
    row = _latest(s, uid)
    if row is None or row.kind == "reset" or ori.is_identity(ori.validate_matrix(row.matrix)):
        return None
    return {"matrix": row.matrix, "steps": row.steps, "label": ori.label(row.matrix), "saved_by": row.saved_by}


def latest_make(s, src) -> Optional[dict]:
    """The newest assembly Make of the source upload: {design_id, number, confirmed_by, parts by body index}."""
    d = (s.query(Design).filter(Design.upload_id == src.id, Design.method == "assembly").order_by(Design.id.desc()).first())
    if d is None:
        return None
    am = (d.options or {}).get("assembly_make") or {}
    parts = {int(p["index"]): {"choice": p.get("choice"), "build": p.get("build"), "choice_label": p.get("choice_label"),
                               "process_family": p.get("process_family")} for p in am.get("parts") or [] if p.get("index") is not None}
    return {"design_id": d.id, "number": d.number, "confirmed_by": am.get("confirmed_by") or d.created_by, "parts": parts}


def _assembly_decisions(s, src) -> dict[int, dict]:
    from .materials_service import assignments_for
    from . import body_skip
    A = src.ingest["assembly"]
    c = src.confirm or {}
    cb = {b["index"]: b for b in c.get("bodies") or []}
    st = body_skip.states(src)
    asg = assignments_for(s, src.id)
    out = {}
    for bd in A["bodies"]:
        i = bd["index"]
        b = cb.get(i) or {}
        a = asg.get(i)
        mat, msrc = (a.material_id, a.source) if a else (b.get("material_id"), "confirmation" if b.get("material_id") else None)
        out[i] = {"role": b.get("role") or bd["role"]["role"], "name": b.get("name") if b.get("name") and b.get("name") != bd["name"] else None,
                  "include": bool(st[i]["include"]), "deleted": bool(st[i]["deleted"]), "deleted_reason": st[i].get("deleted_reason"),
                  "prev_include": st[i].get("prev_include"),
                  "process_family": b.get("process_family"), "material_id": mat, "material_source": msrc,
                  "accept_volume": bool(b.get("accept_volume"))}
    return out


# ------------------------------------------------------------------ the report (pure: writes nothing)
def _units_orient_assembly(new, src, T) -> tuple[dict, dict]:
    an, ao = new.ingest["analysis"], src.ingest["analysis"]
    en, eo = (an.get("params") or {}).get("extents_mm") or [], (ao.get("params") or {}).get("extents_mm") or []
    ratio = (max(en) / max(eo)) if en and eo and max(eo) > 0 else None
    same_scale = abs(float(an.get("unit_scale", 1.0)) - float(ao.get("unit_scale", 1.0))) <= 1e-12
    ok = same_scale and ratio is not None and 1 / T.unit_extent_ratio_factor <= ratio <= T.unit_extent_ratio_factor
    units = {"status": SAME if ok else CHANGED, "rule_id": RULE_ID,
             "evidence": {"source": {"unit_scale": ao.get("unit_scale", 1.0), "largest_extent_mm": max(eo) if eo else None},
                          "new": {"unit_scale": an.get("unit_scale", 1.0), "largest_extent_mm": max(en) if en else None},
                          "size_ratio": None if ratio is None else round(ratio, 4), "ratio_limit_factor": T.unit_extent_ratio_factor},
             "carried": {"unit_scale": 1.0, "units": "mm"} if ok else None,
             "reason": ("Same units as the earlier revision (millimetres, overall size within the ratio limit)." if ok else
                        f"The overall size changed by a factor of {ratio:.3g}: the units may differ. Please check the units." if ratio else
                        "The units could not be compared. Please check the units.")}
    rn = (new.ingest.get("assembly") or {}).get("axes", {}).get("rotation_to_aircraft")
    ro = (src.ingest.get("assembly") or {}).get("axes", {}).get("rotation_to_aircraft")
    same_axes = rn is not None and ro is not None and _mat_eq(rn, ro)
    c = src.confirm or {}
    orient = {"status": SAME if same_axes else CHANGED, "rule_id": RULE_ID,
              "carried": {"apply_orientation": bool(c.get("apply_orientation")), "saved": None} if same_axes else None,
              "reason": "The file's axes are the same as in the earlier revision." if same_axes else
                        "The proposed aircraft axes differ from the earlier revision: the orientation is asked again (kept as in the file unless you change it)."}
    return units, orient


def _mat_eq(a, b, tol: float = 1e-6) -> bool:
    try:
        return all(abs(float(x) - float(y)) <= tol for ra, rb in zip(a, b) for x, y in zip(ra, rb)) and len(a) == len(b)
    except (TypeError, ValueError):
        return False


def report(s, rs, up, source_upload_id: Optional[int] = None) -> dict:
    """The match of `up` against its source revision. Pure: nothing is written."""
    T = rules_of(rs)
    k = kind_of(up)
    if k is None or up.status in ("UPLOADED", "INGESTING") or up.status == "REFERENCE":
        raise RememberError(409, "REVISION_NOT_READY", f"upload {up.id} is {up.status}; the file has to be read first.",
                            "Wait until the file has been read (AWAITING_CONFIRMATION), then ask again.")
    if up.status == "FAILED":
        raise RememberError(409, "REVISION_NOT_READY", f"upload {up.id} could not be read.", "Upload a readable file.")
    cands = candidates(s, up)
    picked = "latest"
    if source_upload_id is not None:
        src = s.get(Upload, source_upload_id)
        if src is None or src.project_id != up.project_id:
            raise RememberError(422, "REVISION_SOURCE_INVALID", f"upload {source_upload_id} is not an upload of this project.",
                                "Pick one of the earlier revisions listed in candidates.")
        if src.id == up.id:
            raise RememberError(422, "REVISION_SOURCE_INVALID", "An upload cannot be its own earlier revision.", "Pick another revision.")
        if src.status != "READY" or not src.confirm:
            raise RememberError(422, "REVISION_SOURCE_INVALID", f"upload {src.id} ({src.filename}) is {src.status} and has no confirmed answers.",
                                "Pick a revision that was confirmed (Looks right).")
        if kind_of(src) != k:
            raise RememberError(422, "REVISION_SOURCE_INVALID", f"upload {src.id} is {'an assembly' if kind_of(src) == 'assembly' else 'a single part'}, this upload is "
                                f"{'an assembly' if k == 'assembly' else 'a single part'}.", "Pick an earlier revision of the same kind.")
        picked = "person"
    else:
        src = default_source(s, up)
    base = {"upload_id": up.id, "rev": rev_no(s, up), "kind": k, "status": up.status, "rule_id": T.rule_id, "rule_version": T.version,
            "tolerances": {"volume_tol_pct": T.volume_tol_pct, "area_tol_pct": T.area_tol_pct, "extent_tol_mm": T.extent_tol_mm,
                           "extent_tol_pct": T.extent_tol_pct, "centroid_tol_mm": T.centroid_tol_mm, "unit_extent_ratio_factor": T.unit_extent_ratio_factor},
            "candidates": [_cand_dict(s, u) for u in cands], "can_confirm": up.status == "AWAITING_CONFIRMATION"}
    if src is None:
        return {**base, "source": None, "reason": "No earlier confirmed revision of the same kind in this project: nothing to carry over.",
                "bodies": [], "removed": [], "counts": {"same": 0, "changed": 0, "new": 0, "removed": 0}, "needs_answer": [], "match_hash": None,
                "units": None, "orientation": None}
    source = {**_cand_dict(s, src), "picked_by": picked}
    rep = _assembly_report(s, up, src, T) if k == "assembly" else _single_report(s, up, src, T)
    out = {**base, "source": source, **rep}
    out["match_hash"] = _hash(out)
    return out


def _hash(r: dict) -> str:
    keep = {k: r[k] for k in ("upload_id", "kind", "source", "units", "orientation", "bodies", "removed", "rule_id", "rule_version", "tolerances")}
    keep["source"] = {k: keep["source"][k] for k in ("upload_id", "confirmed_at")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _assembly_report(s, up, src, T) -> dict:
    from .materials_service import assignments_for
    An, Ao = up.ingest["assembly"], src.ingest["assembly"]
    units, orient = _units_orient_assembly(up, src, T)
    if orient["carried"] is not None:
        orient["carried"]["saved"] = _saved_orientation(s, src.id)
    dec = _assembly_decisions(s, src)
    mk = latest_make(s, src)
    new_asg = assignments_for(s, up.id)
    nb = [{"index": b["index"], "key": _name_key(b["name"], b.get("name_source") == "file"), "fp": _body_fp(b)} for b in An["bodies"]]
    ob = [{"index": b["index"], "key": _name_key(b["name"], b.get("name_source") == "file"), "fp": _body_fp(b)} for b in Ao["bodies"]]
    pairs, removed = match_bodies(nb, ob, T)
    removed_set = set(removed)
    rows, counts = [], {SAME: 0, CHANGED: 0, NEW: 0, REMOVED: len(removed)}
    for ni, oi, stt, diffs in pairs:
        bd = An["bodies"][ni]
        row = {"index": ni, "label": bd["label"], "name": bd["name"], "status": stt, "diffs": diffs, "rule_id": RULE_ID,
               "proposed_role": bd["role"]["role"], "body_status": bd["status"], "extents_mm": bd.get("extents_mm"), "volume_cm3": bd.get("volume_cm3"),
               "source_index": oi, "source_label": Ao["bodies"][oi]["label"] if oi is not None else None,
               "source_name": Ao["bodies"][oi]["name"] if oi is not None else None, "carried": None, "earlier": None, "possible_rename_of": None}
        if oi is not None:
            row["earlier"] = _earlier(dec[oi], mk, oi)
        if stt == SAME and units["status"] == SAME:
            row["carried"] = _carry_body(dec[oi], mk, oi, bd, Ao["bodies"][oi], new_asg.get(ni))
        elif stt == SAME:
            row["status"] = CHANGED                                       # units in doubt: nothing is carried, the body is asked again
            row["diffs"] = [{"what": "units", "unit": "", "source": units["evidence"]["source"], "new": units["evidence"]["new"],
                             "tolerance": f"size ratio within x{T.unit_extent_ratio_factor:g}", "rule_id": RULE_ID}]
        if row["status"] == NEW:
            fpn = _body_fp(bd)
            hit = next((Ao["bodies"][j] for j in removed if not compare(fpn, _body_fp(Ao["bodies"][j]), T)), None)
            if hit is not None:
                row["possible_rename_of"] = {"index": hit["index"], "label": hit["label"], "name": hit["name"]}
        counts[row["status"]] += 1
        rows.append(row)
    gone = []
    for j in removed:
        bo = Ao["bodies"][j]
        gone.append({"index": j, "label": bo["label"], "name": bo["name"], "status": REMOVED, "earlier": _earlier(dec[j], mk, j), "rule_id": RULE_ID})
    return {"units": units, "orientation": orient, "bodies": rows, "removed": gone, "counts": counts,
            "needs_answer": [r["index"] for r in rows if r["status"] != SAME],
            "make": None if mk is None else {"design_id": mk["design_id"], "number": mk["number"], "confirmed_by": mk["confirmed_by"]},
            "summary": _summary(counts)}


def _earlier(d: dict, mk: Optional[dict], oi: int) -> dict:
    m = (mk or {}).get("parts", {}).get(oi) if mk else None
    return {"role": d["role"], "material_id": d["material_id"], "include": d["include"], "deleted": d["deleted"], "process_family": d["process_family"],
            "name": d["name"], "make": None if m is None else {"choice": m["choice"], "build": m["build"], "choice_label": m["choice_label"]}}


def _carry_body(d: dict, mk: Optional[dict], oi: int, bd_new: dict, bd_old: dict, new_asg) -> dict:
    notes = []
    mat, msrc = d["material_id"], d["material_source"]
    if new_asg is not None and new_asg.material_id != mat:
        notes.append(f"Material {new_asg.material_id} was already chosen on this revision: it is kept.")
        mat, msrc = new_asg.material_id, "this_revision"
    m = (mk or {}).get("parts", {}).get(oi) if mk else None
    inc = (d["prev_include"] is None or bool(d["prev_include"])) if d["deleted"] else d["include"]       # a deleted body restores as it was
    return {"role": d["role"], "name": d["name"], "include": inc, "deleted": d["deleted"], "deleted_reason": d["deleted_reason"],
            "process_family": d["process_family"], "material_id": mat, "material_source": msrc,
            "accept_volume": d["accept_volume"] and bd_new["status"] == "INVALID",
            "make": None if m is None or d["deleted"] or not inc else {"choice": m["choice"], "build": m["build"], "choice_label": m["choice_label"]},
            "notes": notes}


def _summary(c: dict) -> str:
    bits = [f"{c[SAME]} part{'s' if c[SAME] != 1 else ''} same as before"]
    for k_, w in ((CHANGED, "changed"), (NEW, "new"), (REMOVED, "removed")):
        if c[k_]:
            bits.append(f"{c[k_]} {w}")
    return " · ".join(bits)


def _single_report(s, up, src, T) -> dict:
    an, ao = up.ingest["analysis"], src.ingest["analysis"]
    fn, fo = up.ingest.get("fingerprint"), src.ingest.get("fingerprint")
    c = src.confirm or {}
    same_scale = abs(float(an["unit_scale"]) - float(ao["unit_scale"])) <= 1e-12 * max(1.0, abs(float(ao["unit_scale"])))
    en, eo = (fn or {}).get("extents_mm") or [], (fo or {}).get("extents_mm") or []
    ratio = (max(en) / max(eo)) if en and eo and max(eo) > 0 else None
    units_ok = same_scale and bool(an.get("unit_needs_confirmation")) == bool(ao.get("unit_needs_confirmation")) and (
        ratio is None or 1 / T.unit_extent_ratio_factor <= ratio <= T.unit_extent_ratio_factor)
    units = {"status": SAME if units_ok else CHANGED, "rule_id": RULE_ID,
             "evidence": {"source": {"unit_scale": ao["unit_scale"], "needs_confirmation": ao.get("unit_needs_confirmation")},
                          "new": {"unit_scale": an["unit_scale"], "needs_confirmation": an.get("unit_needs_confirmation")},
                          "size_ratio": None if ratio is None else round(ratio, 4)},
             "carried": {"unit_scale": c.get("unit_scale")} if units_ok else None,
             "reason": "Same unit evidence as the earlier revision." if units_ok else "The file's units look different from the earlier revision: please check the units."}
    same_axes = _mat_eq(an.get("rotation") or [], ao.get("rotation") or [])
    orient = {"status": SAME if same_axes else CHANGED, "rule_id": RULE_ID,
              "carried": {"apply_orientation": bool(c.get("apply_orientation", True)), "saved": _saved_orientation(s, src.id)} if same_axes else None,
              "reason": "The proposed orientation is the same as in the earlier revision." if same_axes else "The proposed orientation differs from the earlier revision: please check it."}
    key_n, key_o = an.get("part_class"), ao.get("part_class")
    if fn is None or fo is None:
        stt, diffs = CHANGED, [{"what": "fingerprint", "unit": "", "source": None if fo is None else "stored", "new": None if fn is None else "stored",
                                "tolerance": "a fingerprint stored at ingest", "rule_id": RULE_ID,
                                "note": "uploaded before fingerprints were stored: compare by eye" if fo is None else ""}]
    else:
        diffs = compare(fn, fo, T)
        if key_n != key_o:
            diffs.insert(0, {"what": "detected part type", "unit": "", "source": key_o, "new": key_n, "tolerance": "equal", "rule_id": RULE_ID})
        stt = SAME if not diffs else CHANGED
    if stt == SAME and not units_ok:
        stt = CHANGED
        diffs = [{"what": "units", "unit": "", "source": units["evidence"]["source"], "new": units["evidence"]["new"], "tolerance": "same unit evidence", "rule_id": RULE_ID}]
    earlier = {"part_class": c.get("part_class"), "unit_scale": c.get("unit_scale"), "apply_orientation": c.get("apply_orientation"), "material_id": c.get("material_id")}
    row = {"index": 0, "label": "Part", "name": up.filename, "status": stt, "diffs": diffs, "rule_id": RULE_ID, "proposed_role": key_n,
           "source_index": 0, "source_label": "Part", "source_name": src.filename, "earlier": earlier,
           "carried": {"part_class": c.get("part_class"), "material_id": c.get("material_id"), "notes": []} if stt == SAME else None, "possible_rename_of": None}
    counts = {SAME: int(stt == SAME), CHANGED: int(stt == CHANGED), NEW: 0, REMOVED: 0}
    return {"units": units, "orientation": orient, "bodies": [row], "removed": [], "counts": counts, "needs_answer": [] if stt == SAME else [0],
            "make": None, "summary": "The part is the same as before" if stt == SAME else "The part changed since the earlier revision"}


# ------------------------------------------------------------------ the confirmation (applies, once, as a named person)
class AnswerIn(BaseModel):
    index: int = Field(ge=0)
    role: Optional[str] = Field(None, max_length=30, description="assembly: the body's role (None keeps the proposal)")
    material_id: Optional[str] = Field(None, max_length=64)
    include: bool = True
    deleted: Optional[bool] = None
    process_family: Optional[str] = Field(None, max_length=40)


class SingleAnswerIn(BaseModel):
    part_class: Literal["wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component", "unknown"]
    unit_scale: float = Field(gt=0)
    accept_unit_scale: bool = False
    apply_orientation: bool = True
    material_id: Optional[str] = None


class RememberConfirmIn(BaseModel):
    confirmed_by: str = Field(min_length=1, max_length=100)
    source_upload_id: int
    match_hash: str = Field(min_length=1, max_length=64, description="the match_hash of the report that was shown; a different current report is refused (409)")
    answers: list[AnswerIn] = Field(default_factory=list, description="assembly: one answer per changed / new body (required); a same body listed here overrides its carried answer")
    accept_units: bool = Field(False, description="required when the units are asked again (units.status changed)")
    apply_orientation: Optional[bool] = Field(None, description="assembly, orientation asked again: turn to aircraft axes (default false, as in the file)")
    single: Optional[SingleAnswerIn] = Field(None, description="single part: the answers when the part or its units / orientation changed")


def confirm(s, st, rs, up, body: RememberConfirmIn, actor: str, actor_role: str, picked_by_person: bool) -> dict:
    from . import audit
    if up.status != "AWAITING_CONFIRMATION":
        raise RememberError(409, "REVISION_ALREADY_CONFIRMED", f"upload {up.id} is {up.status}; carried-over answers are confirmed once, before the first confirmation.",
                            "Change single answers on the full confirm page instead.")
    rep = report(s, rs, up, body.source_upload_id)
    if rep["source"] is None:
        raise RememberError(409, "NO_EARLIER_REVISION", "There is no earlier confirmed revision to carry answers from.", "Confirm the upload as usual.")
    if body.match_hash != rep["match_hash"]:
        raise RememberError(409, "REVISION_MATCH_STALE", "The upload, the earlier revision or the rules changed since the comparison was shown.",
                            "Reload the comparison and confirm again.")
    if rep["units"]["status"] != SAME and not body.accept_units and not (rep["kind"] == "single" and body.single and body.single.accept_unit_scale):
        raise RememberError(422, "REVISION_UNITS_UNCONFIRMED", "The units of this revision differ from the earlier one and were not confirmed.",
                            "Check the units and send accept_units=true (single part: single.accept_unit_scale=true with the unit_scale you choose).")
    src = s.get(Upload, body.source_upload_id)
    if rep["kind"] == "assembly":
        carried, answered, new_confirm, asg_rows, orient_row = _confirm_assembly(s, rs, up, src, rep, body, actor)
    else:
        carried, answered, new_confirm, asg_rows, orient_row = _confirm_single(s, rs, up, src, rep, body, actor)
    link = RevisionLink(project_id=up.project_id, upload_id=up.id, source_upload_id=src.id, kind=rep["kind"], upload_rev=rep["rev"], source_rev=rep["source"]["rev"],
                        picked_by="person" if picked_by_person else "latest", match_hash=rep["match_hash"], rule_id=rep["rule_id"], rule_version=rep["rule_version"],
                        counts=rep["counts"], carried=carried, answered=answered, confirmed_by=actor, confirmed_at=now())
    s.add(link)
    s.flush()
    new_confirm["carried_from"] = {"link_id": link.id, "upload_id": src.id, "rev": rep["source"]["rev"], "rule_id": RULE_ID, "match_hash": rep["match_hash"]}
    up.confirm = new_confirm
    for r in asg_rows:
        s.add(r)
    if orient_row is not None:
        s.add(orient_row)
    audit.append(s, actor=actor, actor_role=actor_role, action="upload.revision_carried_over", entity_type="upload", entity_id=str(up.id),
                 from_state=up.status, to_state="PUBLISHING",
                 detail={"upload_id": up.id, "filename": up.filename, "rev": rep["rev"], "source_upload_id": src.id, "source_rev": rep["source"]["rev"],
                         "source_filename": src.filename, "picked_by": link.picked_by, "link_id": link.id, "rule_id": RULE_ID, "rule_version": rep["rule_version"],
                         "match_hash": rep["match_hash"], "counts": rep["counts"], "units": rep["units"]["status"], "orientation": rep["orientation"]["status"],
                         "same": [r["label"] for r in rep["bodies"] if r["status"] == SAME][:200],
                         "changed": [r["label"] for r in rep["bodies"] if r["status"] == CHANGED][:200],
                         "new": [r["label"] for r in rep["bodies"] if r["status"] == NEW][:200],
                         "removed": [r["label"] for r in rep["removed"]][:200],
                         "make_choices_carried": len(carried.get("make") or {})}, commit=False)
    s.commit()
    return {"link": link_dict(link), "summary": rep["summary"], "counts": rep["counts"]}


def _confirm_assembly(s, rs, up, src, rep, body, actor):
    from types import SimpleNamespace
    from .assembly_service import build_confirm
    from .body_skip import check_confirm_change
    from .materials_service import BodyMaterialAssignment
    from .orientation_service import UploadOrientation
    rows = {r["index"]: r for r in rep["bodies"]}
    given = {}
    for a in body.answers:
        if a.index not in rows:
            raise RememberError(422, "BODY_UNKNOWN", f"Body index {a.index} is not a body of this upload.", "Use the indices from the comparison.")
        if a.index in given:
            raise RememberError(422, "BODY_LISTED_TWICE", f"Body index {a.index} is answered twice.", "Answer each body once.")
        given[a.index] = a
    missing = [rows[i]["label"] for i in rep["needs_answer"] if i not in given]
    if missing:
        raise RememberError(422, "REVISION_ANSWERS_MISSING", f"{len(missing)} changed or new bod{'y has' if len(missing) == 1 else 'ies have'} no answer: "
                            f"{', '.join(missing[:30])}{' ...' if len(missing) > 30 else ''}.",
                            "Answer every highlighted body (use it or not, its part type and material); only bodies that are the same as before are carried over.",
                            labels=missing)
    mats = {m.id for m in rs.materials.materials}
    lib_rows, bodies_in, carried_bodies, make = [], [], {}, {}
    for i in sorted(rows):
        r = rows[i]
        a = given.get(i)
        if a is not None:
            bodies_in.append(SimpleNamespace(index=i, role=a.role, material_id=a.material_id, include=bool(a.include), accept_volume=False,
                                             process_family=a.process_family, name=None, deleted=a.deleted, deleted_reason=None))
            continue
        c = r["carried"]
        mat = None
        if c["material_id"] and c["material_source"] == "confirmation":
            mat = c["material_id"] if c["material_id"] in mats else None          # a material no longer in the rules is not carried (mass stays unknown)
        elif c["material_id"] and c["material_source"] in ("rules", "library"):
            lib_rows.append(BodyMaterialAssignment(upload_id=up.id, body_index=i, material_id=c["material_id"], source=c["material_source"], assigned_by=actor,
                                                   assigned_at=now(), basis="manual", basis_rule_id=RULE_ID))
        bodies_in.append(SimpleNamespace(index=i, role=c["role"], material_id=mat, include=bool(c["include"]),
                                         accept_volume=bool(c["accept_volume"]), process_family=c["process_family"], name=c["name"],
                                         deleted=True if c["deleted"] else None,
                                         deleted_reason=(f"Carried over from revision {rep['source']['rev']}" + (f": {c['deleted_reason']}" if c["deleted_reason"] else ""))[:500]))
        carried_bodies[str(i)] = {"from_index": r["source_index"], "from_label": r["source_label"], **{k: c[k] for k in ("role", "material_id", "material_source", "include", "deleted", "process_family", "name")}}
        if c["make"] and c["make"]["choice"]:
            make[str(i)] = {**c["make"], "from_index": r["source_index"], "from_label": r["source_label"]}
    import typing
    from dronecad.geometry.assembly import ROLES
    from .main import ProcessFamily
    families = set(typing.get_args(ProcessFamily))
    for b in bodies_in:
        if b.role and b.role not in ROLES:
            raise RememberError(422, "UNKNOWN_ROLE", f"Unknown part type '{b.role}' for body {rows[b.index]['label']}.", f"Use one of: {', '.join(ROLES)}.")
        if b.process_family and b.process_family not in families:
            raise RememberError(422, "UNKNOWN_PROCESS_FAMILY", f"Unknown process family '{b.process_family}' for body {rows[b.index]['label']}.",
                                f"Use one of: {', '.join(sorted(families))}.")
        if b.material_id and b.material_id not in mats:
            raise RememberError(422, "UNKNOWN_MATERIAL", f"Unknown material '{b.material_id}' for body {rows[b.index]['label']}.",
                                f"Use a material of the rule set ({', '.join(sorted(mats))}) or assign a library material after confirming.")
    o = rep["orientation"]
    apply_o = bool(o["carried"]["apply_orientation"]) if o["status"] == SAME else bool(body.apply_orientation)
    ns = SimpleNamespace(confirmed_by=actor, apply_orientation=apply_o, default_material_id=None, bodies=bodies_in, confirm_dependents=False)
    try:
        new_confirm = build_confirm(up, ns, rs)
    except ValueError as e:
        raise RememberError(422, "REVISION_ANSWER_INVALID", str(e), "Correct the answer and confirm again.")
    check_confirm_change(s, up, new_confirm, False)
    existing = {a.body_index for a in s.query(BodyMaterialAssignment).filter(BodyMaterialAssignment.upload_id == up.id)}
    lib_rows = [r for r in lib_rows if r.body_index not in existing]
    orient_row = None
    saved = (o.get("carried") or {}).get("saved") if o["status"] == SAME else None
    if saved is not None:
        from .orientation_service import _latest
        if _latest(s, up.id) is None:
            orient_row = UploadOrientation(upload_id=up.id, kind="set", matrix=saved["matrix"], steps=saved["steps"], saved_by=actor,
                                           note=f"Carried over from revision {rep['source']['rev']} (upload {src.id}, rule {RULE_ID})")
    carried = {"units": rep["units"]["carried"], "orientation": {"apply_orientation": apply_o, "saved": saved} if o["status"] == SAME else None,
               "bodies": carried_bodies, "make": make, "make_design_id": (rep.get("make") or {}).get("design_id")}
    answered = {"bodies": {str(i): a.model_dump() for i, a in sorted(given.items())}, "accept_units": body.accept_units,
                "apply_orientation": None if o["status"] == SAME else apply_o}
    return carried, answered, new_confirm, lib_rows, orient_row


def _confirm_single(s, rs, up, src, rep, body, actor):
    from .orientation_service import UploadOrientation
    row = rep["bodies"][0]
    a = up.ingest["analysis"]
    c = src.confirm or {}
    if rep["needs_answer"] or rep["orientation"]["status"] != SAME:
        if body.single is None:
            raise RememberError(422, "REVISION_ANSWERS_MISSING", "The part changed since the earlier revision (or its units / orientation did) and has no answer.",
                                "Send single: {part_class, unit_scale, apply_orientation, material_id} after checking the part.", labels=["Part"])
    sa = body.single
    part_class = sa.part_class if sa else c["part_class"]
    unit_scale = sa.unit_scale if sa else (rep["units"]["carried"] or {}).get("unit_scale")
    apply_o = sa.apply_orientation if sa else bool(rep["orientation"]["carried"]["apply_orientation"])
    material = (sa.material_id if sa else c.get("material_id")) or None
    if unit_scale is None:
        raise RememberError(422, "REVISION_UNITS_UNCONFIRMED", "The units have to be answered for this revision.", "Send single.unit_scale with accept_unit_scale=true.")
    if material:
        try:
            rs.material(material)
        except StopIteration:
            raise RememberError(422, "UNKNOWN_MATERIAL", f"Unknown material '{material}' in rule set {rs.ruleset_id}.", "Pick a material of the rule set.")
    new_confirm = {"part_class": part_class, "unit_scale": float(unit_scale), "apply_orientation": bool(apply_o), "material_id": material,
                   "accept_unit_scale": True, "confirmed_by": actor, "confirmed_params": {}, "confirmed_at": datetime.now(timezone.utc).isoformat(),
                   "detected_params": a["params"], "proposed_unit_scale": a["unit_scale"]}
    orient_row = None
    saved = (rep["orientation"].get("carried") or {}).get("saved") if rep["orientation"]["status"] == SAME and not sa else None
    if saved is not None:
        from .orientation_service import _latest
        if _latest(s, up.id) is None:
            orient_row = UploadOrientation(upload_id=up.id, kind="set", matrix=saved["matrix"], steps=saved["steps"], saved_by=actor,
                                           note=f"Carried over from revision {rep['source']['rev']} (upload {src.id}, rule {RULE_ID})")
    carried = {} if sa else {"units": rep["units"]["carried"], "orientation": {"apply_orientation": apply_o, "saved": saved},
                             "bodies": {"0": {"part_class": part_class, "material_id": material}}, "make": {}}
    answered = {"single": sa.model_dump()} if sa else {}
    return carried, answered, new_confirm, [], orient_row


def link_dict(l: RevisionLink) -> dict:
    return {"id": l.id, "upload_id": l.upload_id, "source_upload_id": l.source_upload_id, "kind": l.kind, "rev": l.upload_rev, "source_rev": l.source_rev,
            "picked_by": l.picked_by, "match_hash": l.match_hash, "rule_id": l.rule_id, "rule_version": l.rule_version, "counts": l.counts,
            "carried": l.carried, "answered": l.answered, "confirmed_by": l.confirmed_by,
            "confirmed_at": l.confirmed_at.isoformat() if l.confirmed_at else None}


def latest_link(s, uid: int) -> Optional[RevisionLink]:
    return s.query(RevisionLink).filter(RevisionLink.upload_id == uid).order_by(RevisionLink.id.desc()).first()


def carried_make(s, up) -> tuple[dict[int, dict], Optional[dict]]:
    """Make choices the person confirmed to carry over for this upload: {body index: {choice, build, choice_label, from_label}}, link info."""
    l = latest_link(s, up.id)
    if l is None or not (l.carried or {}).get("make"):
        return {}, None
    return {int(k): v for k, v in l.carried["make"].items()}, {"link_id": l.id, "source_upload_id": l.source_upload_id, "source_rev": l.source_rev,
                                                                 "confirmed_by": l.confirmed_by}


# ------------------------------------------------------------------ routes
def install_remember(app, st, sm, rules, db, get_upload, runner) -> None:
    from .access import current

    def who(request: Request, claimed: str) -> tuple[str, str]:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username, p.role
        return (claimed.strip() or "anonymous"), (p.role if p is not None else "")

    @app.get("/api/uploads/{uid}/revision-match")
    def revision_match(uid: int, source_upload_id: Optional[int] = None, s=Depends(db)):
        """Which bodies of this upload are the same as in the earlier confirmed revision, which changed, which are new or removed, and the
        answers that would be carried over. Writes nothing."""
        s.expire_all()
        up = get_upload(s, uid)
        try:
            r = report(s, rules.active, up, source_upload_id)
        except RememberError as e:
            raise e.http()
        l = latest_link(s, uid)
        r["link"] = link_dict(l) if l else None
        return r

    @app.post("/api/uploads/{uid}/revision-match/confirm")
    def revision_confirm(uid: int, body: RememberConfirmIn, request: Request, s=Depends(db)):
        """Confirm the carried-over answers (once, as a named person) together with the answers for every changed / new body; then the
        upload is published exactly as after a normal confirmation. Records the link to the source revision and an audit entry."""
        up = get_upload(s, uid)
        actor, role = who(request, body.confirmed_by)
        default = default_source(s, up)
        try:
            out = confirm(s, st, rules.active, up, body, actor, role, picked_by_person=(default is None or default.id != body.source_upload_id))
        except RememberError as e:
            s.rollback()
            raise e.http()
        except HTTPException:
            s.rollback()
            raise
        runner.enqueue("publish", up.id)
        s.expire_all()
        up = get_upload(s, uid)
        return {**out, "upload_id": up.id, "status": up.status}

    @app.get("/api/uploads/{uid}/revision-link")
    def revision_link(uid: int, s=Depends(db)):
        """The stored link of this upload to the revision its answers were carried from (null when none)."""
        get_upload(s, uid)
        l = latest_link(s, uid)
        return {"upload_id": uid, "link": link_dict(l) if l else None}
