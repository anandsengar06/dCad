"""Antenna / GPS keep-out zones: stored per-design input (Design.options['keepout']), report, exports, package and release-record hooks. Glue around
dronecad.keepout. GEOMETRY ONLY, no RF analysis (docs/KEEPOUT.md). Never changes geometry.

Routes (installed by install_keepout):
  GET  /api/designs/{did}/keepout                 stored input + report + presets + keyword proposals for point masses
  PUT  /api/designs/{did}/keepout                 store the input on this design version (frozen once IN_REVIEW / APPROVED / RELEASED)
  GET  /api/designs/{did}/keepout/export?format=csv|md
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from dronecad.keepout import DISCLAIMER, KeepoutError, check as kc, export as kx
from dronecad.keepout.model import empty, is_empty, parse_input
from dronecad.rules.cr_common import CrRuleError, require_rules
from dronecad.rules.keepout_model import SOURCE_KINDS

from .harness_service import _err, finding_rows, http, sha, write_section


class KeepoutIn(BaseModel):
    keepout: dict = Field(description="{antennas, sources, point_mass_kinds, antenna_kinds}; see docs/KEEPOUT.md")
    updated_by: str = Field("", max_length=100)


def install_keepout(app, st, sm, rules, get_design, get_upload) -> None:
    from dronecad.mass.balance import parse_point_masses

    from .access import current
    from .balance_service import mirrored_fn

    def db():
        with sm() as s:
            yield s

    def stored(d):
        return (d.options or {}).get("keepout")

    def inputs(s, d):
        parts = []
        for p in d.parts:
            comp = next(((f.get("params") or {}).get("component") for f in (p.features or []) if f.get("kind") == "component"), None)
            parts.append({"part_no": p.part_no, "name": p.name, "kind": p.kind, "material_id": p.material_id, "bbox_mm": p.bbox_mm, "component_id": comp})
        pms = []
        try:
            for pm in parse_point_masses((d.options or {}).get("point_masses") or []):
                pms.append({"name": pm.name, "center_mm": [round(v * 1000.0, 3) for v in pm.pos_m], "size_mm": [round(v * 1000.0, 3) for v in pm.box_m] if pm.box_m else None})
        except Exception:  # noqa: BLE001 - stored point masses were validated when stored
            pms = []
        wing_no = None
        try:
            u = get_upload(s, d.upload_id)
            wing_no = u.parts[0].part_no if u.parts else None
        except Exception:  # noqa: BLE001 - mirroring then follows summary.mirror_factor only
            wing_no = None
        return parts, pms, mirrored_fn(d.summary, wing_no)

    def compute(s, d, raw=None) -> dict:
        rs = rules.active
        try:
            kf = require_rules(rs, "keepout")
            inp = parse_input(stored(d) if raw is None else raw, rs)
            parts, pms, mir = inputs(s, d)
            return {**kc.build(inp, rs, parts=parts, point_masses=pms, mirrored=mir), "input_sha256": sha(inp), "ruleset_id": rs.ruleset_id, "rule_file_version": kf.meta.file_version}
        except (CrRuleError, KeepoutError) as e:
            raise http(e)

    def presets(s, d) -> dict:
        rs = rules.active
        k = rs.keepout
        names = [pm["name"] for pm in inputs(s, d)[1]]
        return {"available": k is not None, "source_kinds": list(SOURCE_KINDS), "antenna_kinds": [{"id": x.id, "label": x.label} for x in k.antennas.kinds] if k else [],
                "distances": [r.model_dump() for r in k.distances.per_antenna_kind] if k else [], "proposals": kc.propose_kinds(names, rs) if k else [],
                "ruleset_id": rs.ruleset_id, "placeholder_rules": bool(k) and "keepout.yaml" in rs.placeholder_files, "disclaimer": DISCLAIMER}

    def actor(request: Request, given: str) -> str:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username
        if given and given.strip():
            return given.strip()[:100]
        raise _err(422, "ACTOR_MISSING", "Say who makes this change.", "Pass updated_by (the signed-in user is used automatically when authentication is on).")

    @app.get("/api/designs/{did}/keepout")
    def get_keepout(did: int, s=Depends(db)):
        s.expire_all()
        d = get_design(s, did)
        have = rules.active.keepout is not None
        inp = parse_input(stored(d), rules.active) if stored(d) else empty()
        return {"design_id": d.id, "input": inp, "updated": (d.options or {}).get("keepout_updated"), "report": compute(s, d) if have else None, "presets": presets(s, d),
                "rules_missing": None if have else {"code": "KEEPOUT_RULES_MISSING", "message": f"Rule set {rules.active.ruleset_id} has no keepout.yaml."}}

    @app.put("/api/designs/{did}/keepout")
    def put_keepout(did: int, body: KeepoutIn, request: Request, s=Depends(db)):
        d = get_design(s, did)
        who = actor(request, body.updated_by)
        try:
            require_rules(rules.active, "keepout")
            inp = parse_input(body.keepout, rules.active)
        except (KeepoutError, CrRuleError) as e:
            raise http(e)
        when = datetime.now(timezone.utc).isoformat()
        log = list((d.options or {}).get("keepout_log") or [])[-99:]
        log.append({"by": who, "at": when, "antennas": len(inp["antennas"]), "sources": len(inp["sources"])})
        d.options = {**(d.options or {}), "keepout": inp, "keepout_updated": {"by": who, "at": when}, "keepout_log": log}
        s.commit()
        pkg = st.state_dir / "designs" / str(d.id) / "package"
        if pkg.exists():
            package_hook(s, d, pkg)
        return {"design_id": d.id, "input": inp, "updated": {"by": who, "at": when}, "report": compute(s, d), "presets": presets(s, d)}

    @app.get("/api/designs/{did}/keepout/export")
    def export_keepout(did: int, format: str = "csv", s=Depends(db)):
        d = get_design(s, did)
        rep = compute(s, d)
        if format == "csv":
            return Response(kx.csv_text(rep), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="keepout-design-{did}.csv"'})
        if format == "md":
            return Response("\n".join(kx.markdown(rep)) + "\n", media_type="text/markdown")
        raise _err(422, "FORMAT_UNSUPPORTED", f"format '{format}' is not supported.", "Use csv or md.")

    FILES = ("keepout_report.csv", "keepout.json")

    def package_hook(s, d, pkg: Path) -> None:
        try:
            if is_empty(stored(d)) and not _auto_antennas(s, d):
                write_section(pkg, begin=kx.BEGIN, end=kx.END, check_prefix="keepout.", lines=None, rows=[], files={n: None for n in FILES})
                return
            rep = compute(s, d)
            write_section(pkg, begin=kx.BEGIN, end=kx.END, check_prefix="keepout.", lines=kx.markdown(rep), rows=finding_rows("keepout", rep),
                          files={"keepout_report.csv": kx.csv_text(rep).encode(), "keepout.json": json.dumps(rep, indent=1, sort_keys=True).encode()})
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, dict) else {"code": "KEEPOUT_NOT_RUN", "message": str(e.detail), "hint": ""}
            write_section(pkg, begin=kx.BEGIN, end=kx.END, check_prefix="keepout.", lines=kx.markdown(None, det),
                          rows=[["WARN", "keepout.not_run", "", "", "", "", f"{det.get('code')}: {det.get('message')}", det.get("hint", "")]],
                          files={"keepout_report.csv": None, "keepout.json": json.dumps({"error": det}, indent=1, sort_keys=True).encode()})

    def _auto_antennas(s, d) -> bool:
        """An installed antenna component makes the check meaningful even before anything is entered."""
        rs = rules.active
        if rs.keepout is None:
            return False
        for p in d.parts:
            for f in p.features or []:
                cid = (f.get("params") or {}).get("component") if f.get("kind") == "component" else None
                cf = rs.components.get(cid) if cid else None
                if cf is not None and cf.component.component_type == "antenna":
                    return True
        return False

    def record_summary(s, d) -> dict | None:
        if is_empty(stored(d)) and not _auto_antennas(s, d):
            return None
        try:
            rep = compute(s, d)
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, dict) else {"code": "KEEPOUT_NOT_RUN", "message": str(e.detail), "hint": ""}
            return {"error": det}
        fs = rep["findings"]
        return {"status": rep["status"], "signoff_required": True, "rf_analysis": False, "antennas": rep["totals"]["antennas_count"], "sources": rep["totals"]["sources_count"],
                "overlaps": rep["totals"]["overlaps_count"], "warn": sum(1 for f in fs if f["status"] == "WARN"), "fail": sum(1 for f in fs if f["status"] == "FAIL"),
                "input_sha256": rep["input_sha256"], "ruleset_id": rep["ruleset_id"], "rule_file_version": rep["rule_file_version"], "updated": (d.options or {}).get("keepout_updated"),
                "note": "Geometry check only, no RF analysis (placeholder rules); engineer sign-off required."}

    app.state.keepout_package = package_hook
    app.state.keepout_record = record_summary
