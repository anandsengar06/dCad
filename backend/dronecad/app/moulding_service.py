"""Glue between stored uploads / designs and the pure moulding module (dronecad.moulding), plus its API routes.

Reads the part meshes from the stored model GLB (one node per part, metres -> mm), decides which parts are moulded (the assembly
`process_family` tag, then the material family; a stored or query choice overrides), computes every moulded part's report and
the tooling list, and stores the user's accepted choices append-only with who / when (MouldingChoice). Never changes geometry:
derived files (shrink-scaled cavity shape, draft-corrected variant) are written next to the source copy and recorded as derived.
"""
from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad import progress
from .db import Base, now

CACHE_VERSION = "mould-4"   # 3: side mechanisms per direction, open/invalid bodies not moulded, importer mirror pairs; 4: wall map, vents, mould pack
_MEM: dict[str, dict] = {}
MAX_VIEW_TRIANGLES = 40000
MAX_PARTS = 400


class MouldingChoice(Base):
    """Moulding choices a person accepted for one part of an upload / design (pull axis, ejection side, finish, process, material,
    draft correction). Append-only: the newest row per (target, part) is current; older rows are the history."""
    __tablename__ = "moulding_choices"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(10), index=True)
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    part_no: Mapped[str] = mapped_column(String(60), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


Family = Literal["injection", "foam", "composite", "none"]
Pull = Optional[Literal["auto", "x", "y", "z"]]
Ej = Optional[Literal["auto", "+", "-"]]
Fin = Optional[Literal["polished", "textured"]]


class MouldingChoiceIn(BaseModel):
    part_no: str = Field(min_length=1, max_length=60)
    pull: Literal["auto", "x", "y", "z"] = "auto"
    eject: Literal["auto", "+", "-"] = "auto"
    finish: Literal["polished", "textured"] = "polished"
    process: Optional[Family] = Field(None, description="None = from the body tag / material; 'none' = not moulded")
    material: Optional[str] = None
    draft_fix: bool = Field(False, description="accept the DERIVED draft-corrected variant for tooling export (source stays unchanged)")
    note: str = Field("", max_length=1000)
    accepted_by: str = Field(min_length=1, max_length=100)


TAG_FAMILY = {"foam_moulded": "foam", "injection_moulded": "injection", "composite": "composite"}
MAT_FAMILY = {"foam": "foam", "polymer": "injection", "composite": "composite"}


# ------------------------------------------------------------------ part selection
def family_of(rs, tag: Optional[str], material_id: Optional[str], standard: bool = False, kind: str = "") -> tuple[Optional[str], str]:
    if standard or kind in ("fastener", "dowel_pin", "spar_sleeve", "component", "spar_tube"):
        return None, "purchased / standard part"
    if tag:
        if tag in TAG_FAMILY:
            return TAG_FAMILY[tag], f"body tag {tag}"
        return None, f"body tag {tag}"
    if material_id:
        try:
            fam = rs.material(material_id).family
        except StopIteration:
            return None, f"unknown material {material_id}"
        if fam in MAT_FAMILY:
            return MAT_FAMILY[fam], f"material family {fam} ({material_id})"
        return None, f"material family {fam} is not moulded"
    return None, "no process tag and no material"


def latest_choices(s, kind: str, tid: int) -> dict[str, dict]:
    rows = (s.query(MouldingChoice).filter(MouldingChoice.target_kind == kind, MouldingChoice.target_id == tid)
            .order_by(MouldingChoice.id.asc()).all())
    out: dict[str, dict] = {}
    for r in rows:
        out[r.part_no] = {**r.data, "by": r.created_by, "at": r.created_at.isoformat()}
    return out


_GLB_HASH: dict[tuple, object] = {}        # (path, inode, size, mtime) -> sha256 state after the GLB bytes: re-hash only a changed file


def _glb_hasher(glb: Path):
    st_ = glb.stat()
    k = (str(glb), st_.st_ino, st_.st_size, st_.st_mtime_ns)
    h = _GLB_HASH.get(k)
    if h is None:
        h = hashlib.sha256(glb.read_bytes())
        if len(_GLB_HASH) >= 256:
            _GLB_HASH.pop(next(iter(_GLB_HASH)))
        _GLB_HASH[k] = h
    return h.copy()


def _cache_key(glb: Path, rs, items: list, vpm: float) -> str:
    h = _glb_hasher(glb)
    h.update(json.dumps([CACHE_VERSION, rs.ruleset_id, items, vpm], sort_keys=True, default=str).encode())
    return h.hexdigest()[:24]


def cached_report(rs, glb: Path, parts: list[dict], vpm: float, cache_dir: Optional[Path], pairs: Optional[list[list[str]]] = None) -> Optional[dict]:
    """The moulding report of exactly these rows if it was already computed (memory or disk cache), else None. Never computes: the
    batch status board uses it to show a mould status without running the (slow, tens of seconds) analysis."""
    items = [{k: p.get(k) for k in ("part_no", "family", "material_id", "qty", "pull", "eject", "finish", "draft_fix", "port_twin")} for p in parts]
    key = _cache_key(glb, rs, items + [{"mirror_pairs": pairs}], vpm)
    rep = _MEM.get(key)
    if rep is None and cache_dir is not None:
        f = cache_dir / f"{key}.json"
        if f.exists():
            try:
                rep = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                return None
    return rep


def _mould_one(job: tuple) -> tuple:
    """One part's moulding report (a worker process may run it): ('ok', report, internals) or ('error', code, message)."""
    from dronecad.moulding import MouldingError
    from dronecad.moulding.tooling import part_report
    p, m, rs, vpm = job
    try:
        r, i = part_report(m, part_no=p["part_no"], name=p["name"], family=p["family"], material_id=p["material_id"], rs=rs,
                           pull=p["pull"], eject=p["eject"], finish=p["finish"], volume_per_month=vpm, qty=p["qty"], draft_fix=p["draft_fix"])
    except MouldingError as e:
        return ("error", e.code, e.message)
    return ("ok", r, i)


def compute(rs, glb: Path, parts: list[dict], vpm: float, cache_dir: Optional[Path], only: Optional[str] = None,
            pairs: Optional[list[list[str]]] = None) -> tuple[dict, dict]:
    """parts: [{part_no, name, family, material_id, qty, pull, eject, finish, draft_fix, reason}] (family None = not moulded).
    `pairs`: known mirror pairs (part numbers, e.g. the assembly importer's); None = the bbox test about Y = 0.
    Returns (report, internals by part_no; internals only for `only` or all when only is None and not cached)."""
    from dronecad.dfm.plan import PartIn, mirror_pairs
    from dronecad.moulding import MouldingError
    from dronecad.moulding.tooling import moulding_report, part_report
    from .production_service import load_glb_meshes
    items = [{k: p.get(k) for k in ("part_no", "family", "material_id", "qty", "pull", "eject", "finish", "draft_fix", "port_twin")} for p in parts]
    key = _cache_key(glb, rs, items + [{"mirror_pairs": pairs}], vpm)
    meshes = None
    report = _MEM.get(key)
    f = cache_dir / f"{key}.json" if cache_dir else None
    if report is None and f is not None and f.exists():
        report = json.loads(f.read_text(encoding="utf-8"))
    internals: dict = {}
    if report is None or only is not None:
        progress.stage("Loading the part meshes from the model")
        meshes = load_glb_meshes(glb)
    if report is None:
        if len(meshes) > MAX_PARTS:
            raise MouldingError("TOO_MANY_PARTS", f"The model has {len(meshes)} parts; the moulding report handles up to {MAX_PARTS}.",
                                "Run it per sub-assembly upload.")
        reps, notm, pins = [], [], []
        jobs = [(p, meshes.get(p["part_no"]), rs, vpm) for p in parts if p["family"] is not None and meshes.get(p["part_no"]) is not None]
        progress.stage("Moulding checks per part (parting, undercuts, draft, gates)", len(jobs))
        from dronecad.parallel import pmap
        done = dict(zip([j[0]["part_no"] for j in jobs], pmap(_mould_one, jobs, on_done=progress.step)))   # several cores, same results
        for p in parts:
            m = meshes.get(p["part_no"])
            if p["family"] is None or m is None:
                notm.append({"part_no": p["part_no"], "name": p["name"], "reason": p["reason"] if m is not None else "no mesh in the stored model"})
                continue
            res = done[p["part_no"]]
            if res[0] == "error":
                notm.append({"part_no": p["part_no"], "name": p["name"], "reason": f"{res[1]}: {res[2]}"})
                continue
            _, r, i = res
            r["selection_reason"] = p["reason"]
            reps.append(r)
            internals[p["part_no"]] = i
            pins.append(PartIn(p["part_no"], p["name"], p["qty"], p["material_id"], None, None,
                               r["geometry"]["volume_cm3"], r["geometry"]["bbox_mm"]))
        progress.stage("Assembling the moulding and tooling report")
        report = moulding_report(reps, rs, volume_per_month=vpm, mirror_pairs=pairs if pairs is not None else mirror_pairs(pins),
                                 not_moulded=notm, port_twins={p["part_no"]: p["port_twin"] for p in parts if p.get("port_twin")})
        report = json.loads(json.dumps(report, default=str))
        if f is not None:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(report, sort_keys=True), encoding="utf-8")
    if len(_MEM) > 16:
        _MEM.pop(next(iter(_MEM)))
    _MEM[key] = report
    if only is not None and only not in internals:
        p = next((x for x in parts if x["part_no"] == only), None)
        m = meshes.get(only) if meshes else None
        if p is not None and p["family"] is not None and m is not None:
            _, internals[only] = part_report(m, part_no=p["part_no"], name=p["name"], family=p["family"], material_id=p["material_id"], rs=rs,
                                             pull=p["pull"], eject=p["eject"], finish=p["finish"], volume_per_month=vpm, qty=p["qty"],
                                             draft_fix=p["draft_fix"])
    return report, internals


def viewer_payload(rep: dict, internals: dict) -> dict:
    import numpy as np
    mesh = internals["mesh"]
    part = internals["part"]
    base = {"part_no": rep["part_no"], "axis": part["axis"], "core_half": part["core_half"],
            "legend": {"0": "cavity side, draft OK", "1": "core (ejection) side, draft OK", "2": "draft below the rule", "3": "undercut (slide / lifter)"},
            "gates": [g["location_mm"] for g in (rep.get("gating") or {}).get("gates", [])],
            "weld_lines": [w["location_mm"] for w in (rep.get("gating") or {}).get("weld_lines", [])],
            "fill_guns": [g["location_mm"] for g in (rep.get("foam") or {}).get("fill_guns", [])],
            "ejectors": [p["location_mm"] for p in (rep.get("ejection") or {}).get("pins", [])],
            "side_actions": [{"id": s["id"], "centre_mm": s["centre_mm"], "action": s["action"], "direction": s["direction"]} for s in rep["side_actions"]],
            "parting_segments_mm": part["_pl"]["segments_mm"], "bbox_mm": rep["geometry"]["bbox_mm"]}
    wm = rep.get("wall_map") or {}
    base.update({"draft_rule": {"rule_id": rep["draft"]["rule_id"], "required_deg": rep["draft"]["required_deg"]},
                 "wall_rule": {k: wm.get(k) for k in ("rule_id", "min_wall_mm", "max_wall_mm", "status")} if wm else None,
                 "thin_spots": [s_["location_mm"] for s_ in wm.get("thin_spots") or []],
                 "thick_spots": [s_["location_mm"] for s_ in wm.get("thick_spots") or []]})
    if len(mesh.faces) > MAX_VIEW_TRIANGLES:
        return {**base, "positions": None, "classes": None, "draft_deg": None, "required_deg": None, "wall_mm": None,
                "note": f"{len(mesh.faces)} triangles: too many for the browser overlay; see the tables."}
    tri = np.round(np.asarray(mesh.triangles, float).reshape(-1), 2)
    wt = internals.get("wall_tri")
    return {**base, "positions": tri.tolist(), "classes": part["_class"].astype(int).tolist(),
            "draft_deg": np.round(np.asarray(part["_dr"], float), 2).tolist(), "required_deg": np.round(np.asarray(part["_req"], float), 2).tolist(),
            "wall_mm": wt.tolist() if wt is not None else None, "note": ""}


def target_rows(s, kind, obj, rs, q: dict) -> tuple[list[dict], dict]:
    """The parts of an upload / design as moulding rows (family None = not moulded, with the reason) and the stored choices.
    Shared by the moulding routes and the batch status board (the board reads the cached report of exactly these rows)."""
    from .db import Upload
    ch = latest_choices(s, kind, obj.id)
    rows = []
    twin: dict = {}
    if kind == "upload":
        src = [(p.part_no, p.name, getattr(p, "process_family", None), p.material_id, 1, False, p.part_class) for p in obj.parts]
    else:
        from .balance_service import mirrored_fn
        up = s.get(Upload, obj.upload_id)
        mir = mirrored_fn(obj.summary, up.parts[0].part_no if up and up.parts else None)
        from .assembly_make import as_drawn_tag             # assembly Make: bodies carried as drawn keep their confirmed process family as the tag
        src = [(p.part_no, p.name, as_drawn_tag(p), p.material_id or None, int(p.qty or 1) * (2 if mir(p.part_no) else 1), bool(p.standard), p.kind) for p in obj.parts]
        from dronecad.generate import handed as handed_mod
        hrule = handed_mod.rule_of(rs)
        twin = {p.part_no: handed_mod.port_part_no(p.part_no, hrule) for p in obj.parts
                if hrule is not None and mir(p.part_no) and not p.standard and handed_mod.hand_of(p, hrule)[0] == "handed"}
    sel = q.get("part")
    excl = {}
    if kind == "upload":
        from .production_service import upload_exclusions
        excl = upload_exclusions(obj)                 # open surfaces / unaccepted invalid bodies: no volume to mould
    for no, name, tag, mat, qty, std, kind_ in src:
        c = ch.get(no, {})
        ov = q if (sel is None or sel == no) else {}
        mat2 = ov.get("material") or c.get("material") or mat
        proc = ov.get("process") or c.get("process")
        if no in excl:
            fam, why = None, excl[no].replace("not costed", "not moulded", 1)
        elif proc == "none":
            fam, why = None, "excluded by choice"
        elif proc:
            fam, why = proc, "chosen process"
        else:
            fam, why = family_of(rs, tag, mat2, std, kind_ or "")
        rows.append({"part_no": no, "name": name, "family": fam, "material_id": mat2, "qty": qty, "reason": why,
                     "pull": ov.get("pull") or c.get("pull") or "auto", "eject": ov.get("eject") or c.get("eject") or "auto",
                     "finish": ov.get("finish") or c.get("finish") or "polished",
                     "draft_fix": bool(ov["draft_fix"]) if ov.get("draft_fix") is not None else bool(c.get("draft_fix", False)),
                     "port_twin": twin.get(no)})
    if sel is not None and sel not in {r["part_no"] for r in rows}:
        raise HTTPException(404, f"PART_NOT_FOUND: part '{sel}' is not in {kind} {obj.id}.")
    return rows, ch


def target_volume(s, kind, obj, rs, q) -> float:
    """Aircraft per month of the moulding report: the query value, else the stored production assumption, else the rule default."""
    from .db import ProductionAssumption
    if q.get("volume_per_month") is not None:
        v = float(q["volume_per_month"])
        if not (0 < v <= 10_000_000):
            raise HTTPException(422, "BAD_VOLUME: volume_per_month must be > 0 and <= 10,000,000 aircraft per month.")
        return v
    a = (s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == kind, ProductionAssumption.target_id == obj.id)
         .order_by(ProductionAssumption.id.desc()).first())
    if a is not None and a.data.get("volume_per_month"):
        return float(a.data["volume_per_month"])
    return float(rs.dfm.plant.default_volumes_per_month_count[0]) if rs.dfm else 1000.0


# ------------------------------------------------------------------ routes
_LOCKS: dict = {}
_LOCKS_GUARD = threading.Lock()


def _compute_lock(kind, tid, only) -> threading.Lock:
    """One lock per (target, part filter): a second identical request waits for the first and then hits the moulding cache."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault((kind, tid, only), threading.Lock())


def install(app, st, sm, rules, get_upload, get_design, design_dir):
    from dronecad.moulding import MouldingError
    from dronecad.moulding.export import report_markdown, tooling_csv, write_package, write_part_files
    from .pipeline import ensure_upload_files, upload_dir

    def db():
        with sm() as s:
            yield s

    def target(s, kind, tid):
        obj = get_upload(s, tid) if kind == "upload" else get_design(s, tid)
        if obj.status != "READY":
            raise HTTPException(409, f"MOULDING_NOT_READY: {kind} {tid} is {obj.status}; the moulding checks need its parts and model. "
                                     "Confirm the upload / wait for the design to be READY.")
        rs = rules.active
        if rs.moulding is None:
            raise HTTPException(409, f"MOULDING_RULES_MISSING: rule set {rs.ruleset_id} has no moulding.yaml. Add config/rules/moulding.yaml "
                                     "(shipped with DroneCAD) through the rule approval flow.")
        if kind == "upload":
            ensure_upload_files(st.state_dir, obj.id)
            glb = upload_dir(st.state_dir, obj.id) / "model.glb"
        else:
            glb = design_dir(obj.id) / "model.glb"
        if not glb.exists():
            raise HTTPException(409, f"MOULDING_NO_MODEL: {kind} {tid} has no stored model GLB. Re-publish the upload / regenerate the design.")
        return obj, rs, glb

    def part_rows(s, kind, obj, rs, q: dict) -> tuple[list[dict], dict]:
        return target_rows(s, kind, obj, rs, q)

    def volume(s, kind, obj, rs, q) -> float:
        return target_volume(s, kind, obj, rs, q)

    @progress.tracked("moulding", kind_arg="kind", id_arg="tid")
    def run(s, kind, tid, q, only=None):
        obj, rs, glb = target(s, kind, tid)
        rows, ch = part_rows(s, kind, obj, rs, q)
        vpm = volume(s, kind, obj, rs, q)
        from .production_service import upload_mirror_pairs
        pairs = upload_mirror_pairs(obj) if kind == "upload" else None
        _ = obj.id
        # The analysis below can take tens of seconds on a cold cache: end the read transaction first so this request does not hold
        # a pooled DB connection meanwhile (expire_on_commit=False keeps obj usable), and let identical concurrent requests share
        # one computation instead of each running it.
        s.commit()
        try:
            with _compute_lock(kind, obj.id, only):
                rep, internals = compute(rs, glb, rows, vpm, st.state_dir / "moulding_cache", only=only, pairs=pairs)
        except MouldingError as e:
            raise HTTPException(409 if e.code == "MOULDING_RULES_MISSING" else 422, f"{e.code}: {e.message} {e.hint}".strip())
        rep = {**rep, "target": {"kind": kind, "id": obj.id}, "choices": ch,
               "selected_part": q.get("part") or (rep["parts"][0]["part_no"] if rep["parts"] else None)}
        return obj, rs, rep, internals, ch

    def get_ep(kind, tid, q, fmt, s):
        s.expire_all()
        obj, rs, rep, _, ch = run(s, kind, tid, q)
        if fmt == "json":
            return rep
        title = f"{kind} {obj.id}" + (f" ({obj.filename})" if kind == "upload" else f" (v{obj.number})")
        if fmt == "md":
            return Response(report_markdown(rep, title, ch), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="moulding_report-{kind}-{obj.id}.md"'})
        return Response(tooling_csv(rep), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="tooling_list-{kind}-{obj.id}.csv"'})

    def viewer_ep(kind, tid, q, s):
        s.expire_all()
        if not q.get("part"):
            raise HTTPException(422, "PART_REQUIRED: give ?part=<part_no> for the viewer overlay.")
        _, _, rep, internals, _ = run(s, kind, tid, q, only=q["part"])
        pr = next((p for p in rep["parts"] if p["part_no"] == q["part"]), None)
        if pr is None or q["part"] not in internals:
            raise HTTPException(409, f"NOT_MOULDED: part '{q['part']}' is not analysed as a moulded part (see not_moulded).")
        return viewer_payload(pr, internals[q["part"]])

    def export_files(s, kind, obj, rs, glb, rep, ch) -> tuple[Path, dict, dict]:
        """Writes moulding/ (tooling analysis, inserts, briefs) and mould_pack/ (the toolmaker hand-off: part STEP, parting / pull
        data, wall map, accepted draft-corrected copy, summary sheet) side by side. Returns (moulding dir, its files, pack files)."""
        from dronecad.moulding import pack as mpack
        from dronecad.moulding.tooling import part_report
        from .production_service import load_glb_meshes
        root = upload_dir(st.state_dir, obj.id) if kind == "upload" else (design_dir(obj.id) / "package")
        out = root / "moulding"
        if out.exists():
            import shutil
            shutil.rmtree(out)
        out.mkdir(parents=True)
        meshes = load_glb_meshes(glb)
        files: dict = {}
        ints: dict = {}
        vpm = rep["volume"]["aircraft_per_month"]
        for pr in progress.each(rep["parts"], "Writing the tooling files and the mould pack"):
            m = meshes[pr["part_no"]]
            _, internals = part_report(m, part_no=pr["part_no"], name=pr["name"], family=pr["family"], material_id=pr["material_id"], rs=rs,
                                       pull=pr["pull"]["axis"] if pr["pull"]["chosen_by"] == "user" else "auto", eject=pr["eject"]
                                       if pr["eject_info"].get("chosen_by") == "user" else "auto", finish=pr["finish"], volume_per_month=vpm,
                                       qty=pr["qty"], draft_fix=bool((ch.get(pr["part_no"]) or {}).get("draft_fix")))
            files.update(write_part_files(out, pr, internals, rs.moulding))
            ints[pr["part_no"]] = internals
        title = f"{kind} {obj.id}" + (f" ({obj.filename})" if kind == "upload" else f" (v{obj.number})")
        files = write_package(out, rep, files, title, ch)
        steps = {} if kind == "upload" else {pr["part_no"]: root / "parts" / f"{pr['part_no']}.step" for pr in rep["parts"]}
        pfiles = mpack.write(root / "mould_pack", rep, ints, rs.moulding, ch, steps, title)
        return out, files, pfiles

    def export_ep(kind, tid, s):
        s.expire_all()
        obj, rs, rep, _, ch = run(s, kind, tid, {})
        _, _, glb = target(s, kind, tid)
        # an upload's export is a pure function of the model, the report and the accepted choices: the zip is cached by that
        # content (re-exporting the 92-body customer file re-ran every part's mould analysis: ~2 minutes per click)
        zkey = hashlib.sha256(glb.read_bytes() + json.dumps([CACHE_VERSION, rep, ch], sort_keys=True, default=str).encode()).hexdigest()[:24]
        zf = st.state_dir / "moulding_cache" / f"export-{kind}-{obj.id}-{zkey}.zip"
        if kind == "upload" and zf.exists():
            data = zf.read_bytes()
        else:
            out, files, pfiles = export_files(s, kind, obj, rs, glb, rep, ch)
            if kind == "design":
                update_manifest(out.parent, files)
                update_manifest(out.parent, pfiles, "mould_pack/")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for d in (out, out.parent / "mould_pack"):
                    for p in sorted(d.rglob("*")):
                        if p.is_file():
                            zi = zipfile.ZipInfo(f"{d.name}/{p.relative_to(d).as_posix()}", date_time=(2020, 1, 1, 0, 0, 0))
                            z.writestr(zi, p.read_bytes(), zipfile.ZIP_DEFLATED)
            data = buf.getvalue()
            if kind == "upload":
                zf.parent.mkdir(parents=True, exist_ok=True)
                for old_zip in zf.parent.glob(f"export-{kind}-{obj.id}-*.zip"):
                    old_zip.unlink(missing_ok=True)
                zf.write_bytes(data)
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="moulding-{kind}-{obj.id}-DRAFT.zip"'})

    def save_ep(kind, tid, body: MouldingChoiceIn, s):
        obj = get_upload(s, tid) if kind == "upload" else get_design(s, tid)
        rs = rules.active
        nos = {p.part_no for p in obj.parts}
        if body.part_no not in nos:
            raise HTTPException(404, f"PART_NOT_FOUND: part '{body.part_no}' is not in {kind} {tid}.")
        if body.material:
            try:
                rs.material(body.material)
            except StopIteration:
                raise HTTPException(422, f"UNKNOWN_MATERIAL: '{body.material}' is not in materials.yaml.")
        data = body.model_dump(exclude={"accepted_by", "part_no"})
        s.add(MouldingChoice(target_kind=kind, target_id=tid, part_no=body.part_no, data=data, created_by=body.accepted_by.strip()))
        s.commit()
        hist = [{"by": r.created_by, "at": r.created_at.isoformat(), **r.data} for r in
                s.query(MouldingChoice).filter(MouldingChoice.target_kind == kind, MouldingChoice.target_id == tid,
                                               MouldingChoice.part_no == body.part_no).order_by(MouldingChoice.id.desc()).limit(20)]
        return {"part_no": body.part_no, "current": hist[0], "history": hist}

    def pack_ep(kind, tid, s):
        """Mould pack status for the Simple card and the Moulding tab: ready / needs attention (N), the top issues in plain words with
        their rule ids, and the files the pack holds (the written mould_pack.json when the production pack was made, else planned)."""
        from dronecad.moulding import pack as mpack
        s.expire_all()
        obj, rs, rep, _, ch = run(s, kind, tid, {})
        out = mpack.summary(rep, rs.moulding, ch)
        root = upload_dir(st.state_dir, obj.id) if kind == "upload" else (design_dir(obj.id) / "package")
        written = root / "mould_pack" / "mould_pack.json"
        out["written"] = False
        if written.exists():
            try:
                w = json.loads(written.read_text(encoding="utf-8"))
                if w.get("issues") == out["issues"]:                 # the written pack matches the current analysis and choices
                    out.update({"files": w["files"], "notes": w.get("notes") or {}, "written": True})
            except (ValueError, KeyError):
                pass
        return {**out, "target": {"kind": kind, "id": obj.id}, "volume": rep["volume"]}

    @app.get("/api/uploads/{uid}/moulding/pack")
    def upload_mould_pack(uid: int, s=Depends(db)):
        """Mould pack status (MLD-PACK-001): ready / needs_attention / no_moulded_parts, attention_count, top issues in plain words
        with rule ids, per-part status and the file list of mould_pack/."""
        return pack_ep("upload", uid, s)

    @app.get("/api/designs/{did}/moulding/pack")
    def design_mould_pack(did: int, s=Depends(db)):
        return pack_ep("design", did, s)

    def q_of(part, pull, eject, finish, process, material, draft_fix, volume_per_month):
        return {"part": part, "pull": pull, "eject": eject, "finish": finish, "process": process, "material": material,
                "draft_fix": draft_fix, "volume_per_month": volume_per_month}


    @app.get("/api/uploads/{uid}/moulding")
    def upload_moulding(uid: int, part: Optional[str] = None, pull: Pull = None, eject: Ej = None, finish: Fin = None,
                        process: Optional[Family] = None, material: Optional[str] = None, draft_fix: Optional[bool] = None,
                        volume_per_month: Optional[float] = None, format: Literal["json", "md", "csv"] = "json", s=Depends(db)):
        """Moulding checks per moulded part (parting line, undercuts / side actions, draft, gates and flow or foam checks, clamp and
        press, shrink, ejection) and the tooling list. Query values override the stored choices for `part` (all parts when no
        part is given). Rule checks and estimates only."""
        return get_ep("upload", uid, q_of(part, pull, eject, finish, process, material, draft_fix, volume_per_month), format, s)

    @app.get("/api/designs/{did}/moulding")
    def design_moulding(did: int, part: Optional[str] = None, pull: Pull = None, eject: Ej = None, finish: Fin = None,
                        process: Optional[Family] = None, material: Optional[str] = None, draft_fix: Optional[bool] = None,
                        volume_per_month: Optional[float] = None, format: Literal["json", "md", "csv"] = "json", s=Depends(db)):
        return get_ep("design", did, q_of(part, pull, eject, finish, process, material, draft_fix, volume_per_month), format, s)

    @app.get("/api/uploads/{uid}/moulding/viewer")
    def upload_moulding_viewer(uid: int, part: Optional[str] = None, pull: Pull = None, eject: Ej = None, finish: Fin = None,
                               process: Optional[Family] = None, material: Optional[str] = None, draft_fix: Optional[bool] = None,
                               volume_per_month: Optional[float] = None, s=Depends(db)):
        """Triangles of one part (mm) with a class per triangle (draft OK cavity / core, low draft, undercut) and the gate,
        weld-line, fill-gun, ejector and parting-line markers, for the browser overlay."""
        return viewer_ep("upload", uid, q_of(part, pull, eject, finish, process, material, draft_fix, volume_per_month), s)

    @app.get("/api/designs/{did}/moulding/viewer")
    def design_moulding_viewer(did: int, part: Optional[str] = None, pull: Pull = None, eject: Ej = None, finish: Fin = None,
                               process: Optional[Family] = None, material: Optional[str] = None, draft_fix: Optional[bool] = None,
                               volume_per_month: Optional[float] = None, s=Depends(db)):
        return viewer_ep("design", did, q_of(part, pull, eject, finish, process, material, draft_fix, volume_per_month), s)

    @app.get("/api/uploads/{uid}/moulding/export")
    def upload_moulding_export(uid: int, s=Depends(db)):
        """ZIP of the tooling export with the stored choices: per part the source copy, shrink-scaled cavity shape, core / cavity
        inserts (STL, STEP when small), the derived draft-corrected variant when accepted, tooling_brief.md; plus the report,
        tooling_list.csv and moulding_manifest.json (sha256 of every file). Written to the upload folder as well."""
        return export_ep("upload", uid, s)

    @app.get("/api/designs/{did}/moulding/export")
    def design_moulding_export(did: int, s=Depends(db)):
        """As the upload export; also written into the design package (package/moulding/) with the manifest hashes updated."""
        return export_ep("design", did, s)

    @app.post("/api/uploads/{uid}/moulding/choices", status_code=201)
    def upload_moulding_choices(uid: int, body: MouldingChoiceIn, s=Depends(db)):
        """Store the accepted pull axis / ejection side / finish / process / material / draft correction of one part with who and
        when (append-only history)."""
        return save_ep("upload", uid, body, s)

    @app.post("/api/designs/{did}/moulding/choices", status_code=201)
    def design_moulding_choices(did: int, body: MouldingChoiceIn, s=Depends(db)):
        return save_ep("design", did, body, s)

    def package_hook(s, d, pkg: Path) -> None:
        """Called by the design export: writes package/moulding/ with the stored choices (errors are written, never hidden)."""
        try:
            obj, rs, rep, _, ch = run(s, "design", d.id, {})
            _, _, glb = target(s, "design", d.id)
            out, files, pfiles = export_files(s, "design", obj, rs, glb, rep, ch)
            update_manifest(pkg, files)
            update_manifest(pkg, pfiles, "mould_pack/")
        except Exception as e:  # noqa: BLE001 - the package is still built; the reason is written into it, never hidden
            msg = e.detail if isinstance(e, HTTPException) else (f"{e.code}: {e.message} {e.hint}" if isinstance(e, MouldingError)
                                                                 else f"MOULDING_EXPORT_FAILED: {type(e).__name__}: {e}")
            (pkg / "moulding").mkdir(exist_ok=True)
            (pkg / "moulding" / "moulding_report.md").write_text(f"# Moulding report\n\n**NOT COMPUTED** - {msg}\n", encoding="utf-8")
            update_manifest(pkg, {"moulding_report.md": hashlib.sha256((pkg / "moulding" / "moulding_report.md").read_bytes()).hexdigest()})
            import shutil
            shutil.rmtree(pkg / "mould_pack", ignore_errors=True)     # never leave a stale pack next to a failed analysis
            (pkg / "mould_pack").mkdir()
            (pkg / "mould_pack" / "NOT_COMPUTED.txt").write_text(f"Mould pack NOT COMPUTED - {msg}\n", encoding="utf-8")
            update_manifest(pkg, {"NOT_COMPUTED.txt": hashlib.sha256((pkg / "mould_pack" / "NOT_COMPUTED.txt").read_bytes()).hexdigest()}, "mould_pack/")
    app.state.moulding_package = package_hook


def update_manifest(pkg: Path, files: dict, prefix: str = "moulding/") -> None:
    mf = pkg / "manifest.json"
    if not mf.exists():
        return
    man = json.loads(mf.read_text(encoding="utf-8"))
    fl = man.setdefault("files", {})
    for k in [k for k in fl if k.startswith(prefix)]:
        fl.pop(k)
    for k, v in files.items():
        fl[f"{prefix}{k}"] = v
    mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")


