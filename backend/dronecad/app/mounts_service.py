"""Glue between stored designs and the pure mounts check (dronecad.mounts), plus its API routes (roadmap item 4, docs/MOUNTS.md).

    GET    /api/mounts/presets                  fastener table, printable materials, obstacle kinds, flags, a clearly labelled ILLUSTRATIVE example
    POST   /api/designs/{id}/mounts/check       run the check (nothing is stored)
    GET    /api/designs/{id}/mounts             the stored mounts request and the result it was applied with
    PUT    /api/designs/{id}/mounts             store the request and apply its derived mass points to the balance (same permission and freeze rule as point masses)
    DELETE /api/designs/{id}/mounts             remove the stored request and its mass points
    GET    /api/designs/{id}/mounts/export      zip: STEP + STL per mount, bom.csv, keepouts.json, report.json / report.md
    POST   /api/uploads/{id}/mounts/check       check-only against an imported model's part boxes (uploads are never changed)

Results are cached by the hash of (request, rule set, obstacles, mass / CG basis). A stored request is applied to the design as
Design.options['mounts'] = {request, applied:{...}, updated, log}; the derived mass points reach the balance through
balance_service.derived_point_masses (never mixed into the user's own point masses). Errors are {code, message, hint}.
install_mounts(app, st, sm, rules) is the single line main.py needs.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Body, Depends, HTTPException
from fastapi.responses import Response

from dronecad.mass.balance import BalanceError, BalanceInput, balance_report, parse_point_masses
from dronecad.mounts import DISCLAIMER, MountError
from dronecad.mounts import build as mbuild
from dronecad.mounts import check as mcheck
from dronecad.mounts.request import parse_request
from dronecad.rules.cr_common import CrRuleError, require_mounts

from .db import Design, Project, Upload

CACHE_MAX = 100
_MEM: dict[str, dict] = {}
SKIP_KINDS = ("fastener", "dowel_pin", "spar_tube")


def _err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "hint": hint})


def http_exc(e) -> HTTPException:
    return HTTPException(getattr(e, "status", 409), detail={"code": e.code, "message": getattr(e, "message", str(e)), "hint": getattr(e, "hint", "")})


def _kind_of(p, host_cls: str | None) -> str:
    k = (getattr(p, "kind", "") or "").lower()
    n = (getattr(p, "name", "") or "").lower()
    if "canopy" in k or "canopy" in n:
        return "canopy"
    if "tail" in n or "stab" in n or "fin" in n.split():
        return "tail"
    if k == "component":
        return "payload"
    return "fuselage" if host_cls == "fuselage" else "wing"


def design_obstacles(d: Design, mirrored, host_cls: str | None) -> list[dict]:
    """Bounding boxes of the generated design parts (and the mirrored port copies) as obstacles. Conservative: a box is never smaller than the part."""
    out = []
    for p in d.parts:
        bb = p.bbox_mm
        if not bb or len(bb) != 6 or p.kind in SKIP_KINDS:
            continue
        kind = _kind_of(p, host_cls)
        out.append({"name": f"{p.name or p.part_no} ({p.part_no})", "kind": kind, "box_mm": {"min": [bb[0], bb[1], bb[2]], "max": [bb[3], bb[4], bb[5]]}, "source": "design_part"})
        if mirrored(p.part_no):
            out.append({"name": f"{p.name or p.part_no} ({p.part_no}) mirror", "kind": kind, "box_mm": {"min": [bb[0], -bb[4], bb[2]], "max": [bb[3], -bb[1], bb[5]]}, "source": "design_part"})
    return out


def design_context(s, d: Design, rules, ctx_cls, extra_fp: dict | None = None, derived_from: tuple = ()):
    """(Context-kwargs) for a stored design: obstacles, the user's own point masses, the balance closure, notes, fingerprint."""
    from .balance_service import cg_check, mirrored_fn, project_design_target, wing_plan
    rs = rules.active
    if d.status != "READY":
        raise _err(409, "MOUNTS_NOT_READY", f"Design {d.id} is {d.status}; the check needs the generated parts.", "Wait for READY or regenerate the design.")
    up = s.get(Upload, d.upload_id)
    summary = d.summary or {}
    cls = ((up.confirm or {}).get("part_class") or ((up.ingest or {}).get("analysis") or {}).get("part_class")) if up is not None else None
    wing_no = up.parts[0].part_no if up is not None and up.parts else None
    mir = mirrored_fn(summary, wing_no)
    obstacles = design_obstacles(d, mir, cls)
    pms = parse_point_masses((d.options or {}).get("point_masses") or [])
    for key in derived_from:                                  # the OTHER feature's applied masses are part of the model this feature is added to
        pts = (((d.options or {}).get(key) or {}).get("applied") or {}).get("mass_points") or []
        pms += parse_point_masses([{"name": p["name"], "mass_g": p["mass_g"], "x_mm": p["pos_mm"][0], "y_mm": p["pos_mm"][1], "z_mm": p["pos_mm"][2]} for p in pts])
    notes = []
    bal = None
    if rs.balance is not None and up is not None:
        plan, why, plan_notes = wing_plan(up, summary)
        target = project_design_target(d)
        notes += list(plan_notes)

        def bal(all_pms):
            return balance_report(BalanceInput(parts=list(d.parts), mirrored=mir, point_masses=list(all_pms), plan=plan, balance_rules=rs.balance, check=cg_check(rs), no_mac_reason=why,
                                               notes=list(notes), design_target=target))
    else:
        notes.append("No balance rules or no upload: the CG before / after is not computed.")
    if d.ruleset_id and d.ruleset_id != rs.ruleset_id:
        notes.append(f"The design was generated with rule set {d.ruleset_id}; the check uses the active rule set {rs.ruleset_id}.")
    fp = {"design": d.id, "parts": [[p.part_no, p.mass_kg, p.centroid_m, p.bbox_mm] for p in d.parts], "user_pms": [p.to_dict() for p in pms], "method": d.method,
          "cg_target": project_design_target(d) if bal else None, **(extra_fp or {})}
    return dict(rs=rs, obstacles=obstacles, point_masses=pms, balance=bal, notes=notes, fingerprint=fp)


def cache_funcs(st, name: str):
    cache_dir = Path(st.state_dir) / f"{name}_cache"

    def get(h):
        if h in _MEM:
            return _MEM[h]
        f = cache_dir / f"{h}.json"
        if f.exists():
            try:
                _MEM[h] = json.loads(f.read_text(encoding="utf-8"))
                return _MEM[h]
            except (OSError, ValueError):
                return None
        return None

    def put(h, res):
        if len(_MEM) >= CACHE_MAX:
            _MEM.pop(next(iter(_MEM)))
        _MEM[h] = res
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / f"{h}.json").write_text(json.dumps(res, sort_keys=True), encoding="utf-8")
        except OSError:
            pass
    return get, put


def bom_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    cols = ["part_no", "name", "qty", "make_buy", "process", "material_id", "mass_g_each", "rule_id", "source", "supplier", "note"]
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in cols])
    return buf.getvalue()


def report_md(title: str, res: dict) -> str:
    out = [f"# {title}", "", f"> {res['disclaimer']}", "", f"Rule set {res['ruleset_id']}" + (" (PLACEHOLDER rule values)" if res.get("placeholder_rules") else ""), f"Overall: **{res['overall']}**  "
           f"(PASS {res['counts']['PASS']}, WARN {res['counts']['WARN']}, FAIL {res['counts']['FAIL']})", "", "## Findings", "", "| status | check | rule | message |", "|---|---|---|---|"]
    for f in res["findings"]:
        out.append(f"| {f['status']} | {f['check']} | {f.get('rule_id') or ''} | {f['message'].replace('|', '/')} |")
    out += ["", "## Bill of materials", "", "| part | name | qty | make/buy | mass g each | rule |", "|---|---|---|---|---|---|"]
    for r in res["bom"]:
        out.append(f"| {r['part_no']} | {r['name']} | {r['qty']} | {r['make_buy']} | {r['mass_g_each'] if r['mass_g_each'] is not None else ''} | {r.get('rule_id') or ''} |")
    out += ["", "## Mass points applied to the balance", ""] + [f"- {p['name']}: {p['mass_g']} g at {p['pos_mm']} mm ({p['source']})" for p in res["mass_points"]]
    out += ["", "## Limitations", ""] + [f"- {x}" for x in res["limitations"]]
    return "\n".join(out) + "\n"


def write_package(pkg: Path, sub: str, files: dict[str, bytes | str]) -> None:
    """Write pkg/<sub>/<files> and put their hashes into manifest.json (idempotent; the same pattern as the other package hooks)."""
    import shutil
    out = pkg / sub
    shutil.rmtree(out, ignore_errors=True)
    if not files:
        _manifest(pkg, sub)
        return
    out.mkdir(parents=True)
    for n, c in files.items():
        (out / n).write_bytes(c if isinstance(c, bytes) else c.encode())
    _manifest(pkg, sub)


def _manifest(pkg: Path, sub: str) -> None:
    mf = pkg / "manifest.json"
    if not mf.exists():
        return
    man = json.loads(mf.read_text(encoding="utf-8"))
    files = {k: v for k, v in man.setdefault("files", {}).items() if not k.startswith(sub + "/")}
    for p in sorted((pkg / sub).rglob("*")) if (pkg / sub).exists() else []:
        if p.is_file():
            files[p.relative_to(pkg).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    man["files"] = files
    mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")


def mounts_files(rs, req: dict, res: dict) -> dict:
    """STEP + STL (aircraft frame, mm) per mount plus the data files."""
    import cadquery as cq
    from dronecad.generate import orientation as ori
    proc = rs.process("print")
    files: dict = {}
    for it in req["items"]:
        b = mbuild.build(it, rs, proc)
        pn = mcheck.part_no(it)
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "p.step"
            cq.exporters.export(cq.Workplane("XY").newObject([b.shape]), str(f))
            files[f"{pn}.step"] = f.read_bytes()
        files[f"{pn}.stl"] = ori.tessellate(b.shape).export(file_type="stl")
    files["bom.csv"] = bom_csv(res["bom"])
    files["keepouts.json"] = json.dumps(res["keepouts"], indent=1, sort_keys=True)
    files["report.json"] = json.dumps(res, indent=1, sort_keys=True, default=str)
    files["report.md"] = report_md("Motor / propeller / landing-gear mounts", res)
    files["README.txt"] = "Mounts package (DRAFT / UNRELEASED).\n" + DISCLAIMER + "\nSTEP / STL are in the aircraft frame, mm.\n"
    return files


def presets(rs) -> dict:
    mf = require_mounts(rs)
    printer = rs.printer()
    return {"ruleset_id": rs.ruleset_id, "placeholder_rules": "mounts.yaml" in rs.placeholder_files, "disclaimer": DISCLAIMER, "default_printer": printer.id,
            "fasteners": [{"id": f.id, "rule_id": f.rule_id, "thread_diameter_mm": f.thread_diameter_mm, "head_diameter_mm": f.head_diameter_mm, "lengths_mm": list(f.lengths_mm)} for f in mf.fasteners],
            "materials": [{"id": m, "name": next((x.id for x in rs.materials.materials if x.id == m), m)} for m in printer.supported_materials],
            "default_material_id": mf.defaults.material_id, "max_items_count": mf.defaults.max_items_count,
            "obstacle_kinds": ["fuselage", "wing", "canopy", "tail", "antenna", "payload", "other"],
            "attach_types": ["tube_clamp", "flange"], "flags": [{"rule_id": f.rule_id, "topic": f.topic, "text": f.text} for f in mf.flags],
            "clearance": {"rule_id": mf.prop_clearance.rule_id, "tip_to_structure_mm": mf.prop_clearance.min_tip_to_structure_mm, "tip_to_antenna_mm": mf.prop_clearance.min_tip_to_antenna_mm,
                          "tip_to_prop_mm": mf.prop_clearance.min_tip_to_prop_mm, "tip_to_ground_mm": mf.prop_clearance.min_tip_to_ground_mm},
            "example": {"note": "ILLUSTRATIVE numbers only, not a real motor, propeller or gear: replace every value with your own datasheet dimensions.",
                        "request": {"items": [
                            {"id": "M1", "label": "Front left motor", "kind": "motor", "position_mm": [200, -400, 0], "arm_dir": [1, 0.0, 0], "mirror_y": True,
                             "motor": {"can_diameter_mm": 41, "can_height_mm": 20, "shaft_diameter_mm": 6, "bolt_pattern": {"type": "circle", "pcd_mm": 25, "count": 4}, "screw": "m3", "thread_depth_mm": 6, "mass_g": 150},
                             "prop": {"diameter_in": 15, "mass_g": 20}, "attach": {"type": "tube_clamp", "tube_od_mm": 25}},
                            {"id": "G1", "label": "Main gear", "kind": "gear", "position_mm": [300, 120, -60], "mirror_y": True, "leg": {"od_mm": 12, "mass_g": 40}, "wheel": {"radius_mm": 50, "mass_g": 60},
                             "contact_below_pad_mm": 250, "compression_mm": 30, "host_pattern": {"type": "rect", "a_mm": 30, "b_mm": 20}, "host_screw": "m3", "host_thickness_mm": 3}],
                            "obstacles": [], "use_design_parts": True}}}


def install_mounts(app, st, sm, rules) -> None:
    from .balance_service import derived_point_masses  # noqa: F401  (import check: the balance side of this feature)

    def db():
        with sm() as s:
            yield s

    cache_get, cache_put = cache_funcs(st, "mounts")

    def get_design(s, did):
        d = s.get(Design, did)
        if not d:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {did} not found")
        return d

    def run(ctx, raw):
        try:
            req = parse_request(raw, ctx.rs)
            h = mcheck.input_hash(req, ctx)
            hit = cache_get(h)
            if hit is not None:
                return {**hit, "cached": True}
            res = mcheck.run_check(ctx, raw)
        except (MountError, CrRuleError) as e:
            raise http_exc(e)
        except BalanceError as e:
            raise http_exc(MountError(e.code, e.message, e.hint, 409))
        res = {**res, "input_hash": h}
        cache_put(h, res)
        return {**res, "cached": False}

    def ctx_for(s, d):
        try:
            return mcheck.Context(**design_context(s, d, rules, mcheck.Context, derived_from=("recovery",)))
        except CrRuleError as e:
            raise http_exc(e)

    @app.get("/api/mounts/presets")
    def mounts_presets():
        try:
            return presets(rules.active)
        except CrRuleError as e:
            raise http_exc(e)

    @app.post("/api/designs/{did}/mounts/check")
    def design_mounts_check(did: int, body: dict = Body(...), s=Depends(db)):
        d = get_design(s, did)
        s.expire_all()
        return {**run(ctx_for(s, d), body), "design_id": did, "scope": "design"}

    @app.get("/api/designs/{did}/mounts")
    def design_mounts_get(did: int, s=Depends(db)):
        d = get_design(s, did)
        blk = (d.options or {}).get("mounts")
        return {"design_id": did, "stored": blk is not None, **(blk or {})}

    @app.put("/api/designs/{did}/mounts")
    def design_mounts_put(did: int, body: dict = Body(...), s=Depends(db)):
        d = get_design(s, did)
        if d.state in ("APPROVED", "RELEASED"):
            raise _err(409, "MOUNTS_LOCKED", f"design {d.id} is {d.state}; its documents are approved.", "Create a new design version to change the mounts.")
        raw = body.get("request")
        who = str(body.get("updated_by") or "").strip()
        if not who or len(who) > 80:
            raise _err(422, "UPDATED_BY_REQUIRED", "updated_by (who applies the mounts, 1-80 characters) is required.", "Enter your name.")
        if not isinstance(raw, dict):
            raise _err(422, "MOUNT_INPUT_INVALID", "request must be the mounts request object.", "")
        s.expire_all()
        res = run(ctx_for(s, d), raw)
        if res["counts"]["FAIL"] and not body.get("accept_failures"):
            raise _err(409, "MOUNTS_HAS_FAILURES", f"The check has {res['counts']['FAIL']} FAIL finding(s); nothing was applied.", "Fix them, or send accept_failures: true to store the request anyway (the FAILs stay in the record).")
        when = datetime.now(timezone.utc).isoformat()
        old = (d.options or {}).get("mounts") or {}
        log = list(old.get("log") or [])[-99:]
        log.append({"by": who, "at": when, "input_hash": res["input_hash"], "overall": res["overall"], "count": len(res["mass_points"])})
        blk = {"request": raw, "applied": {"input_hash": res["input_hash"], "mass_points": res["mass_points"], "bom": res["bom"], "keepouts": res["keepouts"], "overall": res["overall"], "counts": res["counts"],
                                          "props": res["clearance"]["props"], "ruleset_id": res["ruleset_id"]}, "updated": {"by": who, "at": when}, "log": log}
        d.options = {**(d.options or {}), "mounts": blk}
        s.commit()
        return {"design_id": did, "stored": True, **blk, "result": res}

    @app.delete("/api/designs/{did}/mounts")
    def design_mounts_delete(did: int, s=Depends(db)):
        d = get_design(s, did)
        if d.state in ("APPROVED", "RELEASED"):
            raise _err(409, "MOUNTS_LOCKED", f"design {d.id} is {d.state}.", "Create a new design version.")
        d.options = {k: v for k, v in (d.options or {}).items() if k != "mounts"}
        s.commit()
        return {"design_id": did, "stored": False}

    def export_files_for(s, d):
        blk = (d.options or {}).get("mounts")
        if not blk:
            raise _err(404, "MOUNTS_NOT_STORED", f"Design {d.id} has no stored mounts.", "Apply the mounts first (PUT).")
        ctx = ctx_for(s, d)
        res = run(ctx, blk["request"])
        req = parse_request(blk["request"], ctx.rs)
        return mounts_files(ctx.rs, req, res)

    @app.get("/api/designs/{did}/mounts/export")
    def design_mounts_export(did: int, s=Depends(db)):
        d = get_design(s, did)
        files = export_files_for(s, d)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n in sorted(files):
                z.writestr(zipfile.ZipInfo(n, (2020, 1, 1, 0, 0, 0)), files[n])
        return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="mounts-design-{did}-DRAFT.zip"'})

    @app.post("/api/uploads/{uid}/mounts/check")
    def upload_mounts_check(uid: int, body: dict = Body(...), s=Depends(db)):
        up = s.get(Upload, uid)
        if not up:
            raise _err(404, "UPLOAD_NOT_FOUND", f"upload {uid} not found")
        obstacles = []
        for p in up.parts or []:
            bb = p.bbox_mm
            if bb and len(bb) == 6:
                obstacles.append({"name": f"{p.name or p.part_no} ({p.part_no})", "kind": "fuselage" if p.part_class == "fuselage" else "wing", "box_mm": {"min": list(bb[:3]), "max": list(bb[3:])}, "source": "upload_part"})
        ctx = mcheck.Context(rs=rules.active, obstacles=obstacles, notes=["Imported model: CHECK-ONLY. Nothing is stored or generated on the upload; the CG is not computed (no point masses on an upload)."],
                             fingerprint={"upload": up.id, "sha": up.sha256})
        return {**run(ctx, body), "upload_id": uid, "scope": "upload"}

    def package_hook(s, d, pkg: Path) -> None:
        if not (d.options or {}).get("mounts"):
            write_package(pkg, "mounts", {})
            return
        try:
            write_package(pkg, "mounts", export_files_for(s, d))
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, dict) else {"code": "MOUNTS_NOT_COMPUTED", "message": str(e.detail), "hint": ""}
            write_package(pkg, "mounts", {"report.md": f"# Mounts\n\n**NOT COMPUTED** - {det.get('code')}: {det.get('message')} {det.get('hint', '')}\n\n{DISCLAIMER}\n"})

    app.state.mounts_package = package_hook
