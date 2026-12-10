"""Wiring harness planning: stored per-design input (Design.options['harness']), report, pinout import, exports, package and release-record hooks.
Pure logic is in dronecad.harness; this module is glue. Never changes geometry. Rule checks and estimates only (docs/HARNESS.md).

Routes (installed by install_harness):
  GET  /api/designs/{did}/harness                    stored input + report + presets (wire classes, connector catalogue, kinds)
  PUT  /api/designs/{did}/harness                    store the input on this design version (frozen once IN_REVIEW / APPROVED / RELEASED)
  POST /api/designs/{did}/harness/pinouts/import     multipart CSV / XLSX (node, connector, pin, signal, link, note); all-or-nothing; dry_run
  GET  /api/designs/{did}/harness/export?format=csv|xlsx|svg|md
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from dronecad.harness import DISCLAIMER, HarnessError, export as hx, report as hr
from dronecad.harness.model import NODE_KINDS, PIN_COLUMNS, SOURCE_TYPES, empty, is_empty, parse_input, parse_pin_rows
from dronecad.export.documents import FINDINGS_HEADER
from dronecad.rules.cr_common import CrRuleError, require_rules
from dronecad.rules.harness_model import LINK_KINDS
from dronecad.sourcing.directory_io import read_csv, read_xlsx

MAX_IMPORT_BYTES = 2_000_000


def http(e) -> HTTPException:
    return HTTPException(getattr(e, "status", 409), detail={"code": e.code, "message": getattr(e, "message", str(e)), "hint": getattr(e, "hint", "")})


def _err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "hint": hint})


def sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_section(pkg: Path, *, begin: str, end: str, check_prefix: str, lines: list[str] | None, rows: list[list], files: dict) -> None:
    """Idempotent package update shared by harness and keep-out. lines=None removes the section, the finding rows and the files (a design without
    this feature exports exactly as before). `files` maps a package file name to bytes (written) or None (removed). Manifest hashes are refreshed."""
    dd = pkg / "design_document.md"
    if not dd.exists():
        return
    text = dd.read_text(encoding="utf-8")
    if lines is None and begin not in text and not any((pkg / n).exists() for n in files):
        return                                         # nothing of this feature in the package: leave every byte as it was
    if begin in text:
        a, b = text.index(begin), text.index(end, text.index(begin)) + len(end)
        text = text[:a].rstrip("\n") + text[b:]
    if lines is not None:
        text = text.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n"
    dd.write_text(text, encoding="utf-8")
    import csv
    fc = pkg / "findings.csv"
    old = []
    if fc.exists():
        with fc.open(newline="", encoding="utf-8") as f:
            old = [r for r in csv.reader(f)][1:]
    old = [r for r in old if not (len(r) > 1 and r[1].startswith(check_prefix))]
    if lines is not None:
        old += rows
    with fc.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FINDINGS_HEADER)
        w.writerows(old)
    hashes = {"design_document.md": hashlib.sha256(dd.read_bytes()).hexdigest(), "findings.csv": hashlib.sha256(fc.read_bytes()).hexdigest()}
    for n, data in files.items():
        if lines is None or data is None:
            (pkg / n).unlink(missing_ok=True)
            hashes[n] = None
        else:
            (pkg / n).write_bytes(data)
            hashes[n] = hashlib.sha256(data).hexdigest()
    mf = pkg / "manifest.json"
    if mf.exists():
        man = json.loads(mf.read_text(encoding="utf-8"))
        fl = man.setdefault("files", {})
        for k, h in hashes.items():
            if h is None:
                fl.pop(k, None)
            else:
                fl[k] = h
        mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")


def finding_rows(prefix: str, rep: dict) -> list[list]:
    rows = []
    for f in rep["findings"]:
        rows.append([f["status"], f"{prefix}.{f['code']}", f["rule_id"], "", "", "", f["message"], f["hint"]])
    for f in rep["flags"]:
        rows.append([f["status"], f"{prefix}.flag_{f['topic']}", f["rule_id"], f["rule_version"], "", "", f["text"], "Engineer sign-off: " + f["required_signoff_role"]])
    return rows


class HarnessIn(BaseModel):
    harness: dict = Field(description="{settings, nodes, channels, links, pinouts}; see docs/HARNESS.md")
    updated_by: str = Field("", max_length=100)


def design_geometry_hints(d, rs) -> dict:
    """Node positions the design already knows: installed components (centre of the part box) and point masses (their position), by source ref."""
    from dronecad.mass.balance import parse_point_masses
    out: dict = {"component": {}, "point_mass": {}}
    for p in d.parts:
        for f in p.features or []:
            if f.get("kind") == "component" and p.bbox_mm and len(p.bbox_mm) == 6:
                out["component"].setdefault(p.part_no, [round((p.bbox_mm[k] + p.bbox_mm[k + 3]) / 2.0, 3) for k in range(3)])
    try:
        for pm in parse_point_masses((d.options or {}).get("point_masses") or []):
            out["point_mass"][pm.name] = [round(v * 1000.0, 3) for v in pm.pos_m]
    except Exception:  # noqa: BLE001 - stored point masses were validated when stored; a broken one just gives no position
        pass
    return out


def node_positions(inp: dict, hints: dict) -> dict:
    out = {}
    for n in inp["nodes"]:
        s = n.get("source")
        if n["position_mm"] is None and s and s["type"] in hints and s["ref"] in hints[s["type"]]:
            out[n["id"]] = hints[s["type"]][s["ref"]]
    return out


def install_harness(app, st, sm, rules, get_design) -> None:
    from .access import current

    def db():
        with sm() as s:
            yield s

    def stored(d) -> dict:
        return (d.options or {}).get("harness")

    def compute(d, raw=None) -> dict:
        rs = rules.active
        try:
            har = require_rules(rs, "harness")
            inp = parse_input(stored(d) if raw is None else raw, rs)
            return {**hr.build(inp, rs, node_positions=node_positions(inp, design_geometry_hints(d, rs))), "input_sha256": sha(inp), "ruleset_id": rs.ruleset_id,
                    "rule_file_version": har.meta.file_version}
        except CrRuleError as e:
            raise http(e)

    def presets() -> dict:
        rs = rules.active
        h = rs.harness
        return {"available": h is not None, "node_kinds": list(NODE_KINDS), "link_kinds": list(LINK_KINDS), "source_types": list(SOURCE_TYPES), "pin_columns": list(PIN_COLUMNS),
                "wire_classes": [c.model_dump() for c in h.wire.classes] if h else [],
                "connectors": [{"id": c.id, "family": c.family, "current_rating_a": c.current_rating_a, "contacts_count": c.contacts_count, "verified": c.verified} for c in (rs.connectors.connectors if rs.connectors else [])],
                "policy": ({"current_margin_factor": h.selection.current_margin_factor, "warn_drop_pct": h.voltage_drop.warn_drop_pct, "limit_drop_pct": h.voltage_drop.limit_drop_pct,
                            "slack_pct": h.routing.slack_pct, "max_pins": h.pinout.max_pins_per_connector_count} if h else None),
                "ruleset_id": rs.ruleset_id, "placeholder_rules": bool(h) and "harness.yaml" in rs.placeholder_files, "disclaimer": DISCLAIMER}

    def refresh(d) -> None:
        pkg = st.state_dir / "designs" / str(d.id) / "package"
        if pkg.exists():
            package_hook(None, d, pkg)

    def actor(request: Request, given: str) -> str:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username
        if given and given.strip():
            return given.strip()[:100]
        raise _err(422, "ACTOR_MISSING", "Say who makes this change.", "Pass updated_by (the signed-in user is used automatically when authentication is on).")

    @app.get("/api/designs/{did}/harness")
    def get_harness(did: int, s=Depends(db)):
        s.expire_all()
        d = get_design(s, did)
        inp = parse_input(stored(d), rules.active) if stored(d) else empty()
        rep = compute(d) if rules.active.harness is not None else None
        return {"design_id": d.id, "input": inp, "updated": (d.options or {}).get("harness_updated"), "report": rep, "presets": presets(),
                "rules_missing": None if rules.active.harness is not None else {"code": "HARNESS_RULES_MISSING", "message": f"Rule set {rules.active.ruleset_id} has no harness.yaml."}}

    @app.put("/api/designs/{did}/harness")
    def put_harness(did: int, body: HarnessIn, request: Request, s=Depends(db)):
        d = get_design(s, did)
        who = actor(request, body.updated_by)
        try:
            require_rules(rules.active, "harness")
            inp = parse_input(body.harness, rules.active)
        except (HarnessError, CrRuleError) as e:
            raise http(e)
        when = datetime.now(timezone.utc).isoformat()
        log = list((d.options or {}).get("harness_log") or [])[-99:]
        log.append({"by": who, "at": when, "nodes": len(inp["nodes"]), "links": len(inp["links"])})
        d.options = {**(d.options or {}), "harness": inp, "harness_updated": {"by": who, "at": when}, "harness_log": log}
        s.commit()
        refresh(d)
        return {"design_id": d.id, "input": inp, "updated": {"by": who, "at": when}, "report": compute(d), "presets": presets()}

    @app.post("/api/designs/{did}/harness/pinouts/import")
    async def import_pinouts(did: int, request: Request, file: UploadFile = File(...), dry_run: bool = Form(True), updated_by: str = Form(""), s=Depends(db)):
        """CSV / XLSX with columns node, connector, pin, signal [, link, note]. All-or-nothing: any bad row means nothing is stored (422 with every problem).
        The imported connectors' pin tables are REPLACED; other connectors keep theirs. dry_run (default) validates and counts only."""
        d = get_design(s, did)
        who = actor(request, updated_by)
        try:
            require_rules(rules.active, "harness")
        except CrRuleError as e:
            raise http(e)
        data = await file.read()
        if len(data) > MAX_IMPORT_BYTES:
            raise _err(413, "FILE_TOO_LARGE", f"The file is {len(data)} bytes; the limit is {MAX_IMPORT_BYTES}.", "Split it into several files.")
        name = (file.filename or "").lower()
        try:
            if name.endswith(".xlsx"):
                rows = read_xlsx(data)[0]
            elif name.endswith((".csv", ".txt")):
                rows = read_csv(data)
            else:
                raise HarnessError("FILE_TYPE_UNSUPPORTED", f"'{file.filename}' is not a .csv or .xlsx file.", "Save the pin table as CSV or XLSX.", 422)
        except HarnessError as e:
            raise http(e)
        except Exception as e:  # noqa: BLE001 - reader errors (sourcing) carry code / message / hint
            if hasattr(e, "code"):
                raise http(e)
            raise _err(422, "FILE_UNREADABLE", f"{type(e).__name__}: {e}", "Save the pin table as a plain CSV or XLSX.")
        inp = parse_input(stored(d), rules.active) if stored(d) else empty()
        res = parse_pin_rows(rows, inp, rules.active)
        if res["errors"]:
            raise HTTPException(422, detail={"code": "PINOUT_IMPORT_INVALID", "message": f"{len(res['errors'])} problem(s) in the file; nothing was imported.",
                                             "hint": "Fix the rows listed in errors and import again.", "errors": res["errors"]})
        out = {"dry_run": dry_run, "rows_read": res["rows_read"], "connectors": sorted(res["pinouts"]), "pins_count": sum(len(v) for v in res["pinouts"].values()), "stored": False}
        if dry_run:
            return out
        inp["pinouts"] = {**inp["pinouts"], **res["pinouts"]}
        inp = parse_input(inp, rules.active)
        when = datetime.now(timezone.utc).isoformat()
        log = list((d.options or {}).get("harness_log") or [])[-99:]
        log.append({"by": who, "at": when, "nodes": len(inp["nodes"]), "links": len(inp["links"]), "pinout_import": out["pins_count"]})
        d.options = {**(d.options or {}), "harness": inp, "harness_updated": {"by": who, "at": when}, "harness_log": log}
        s.commit()
        refresh(d)
        return {**out, "stored": True, "report": compute(d)}

    @app.get("/api/designs/{did}/harness/export")
    def export_harness(did: int, format: str = "csv", s=Depends(db)):
        d = get_design(s, did)
        rep = compute(d)
        if format == "csv":
            return Response(hx.csv_text(rep), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="harness-design-{did}.csv"'})
        if format == "xlsx":
            return Response(hx.xlsx_bytes(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="harness-design-{did}.xlsx"'})
        if format == "svg":
            return Response(hx.svg_text(rep), media_type="image/svg+xml")
        if format == "md":
            return Response("\n".join(hx.markdown(rep)) + "\n", media_type="text/markdown")
        raise _err(422, "FORMAT_UNSUPPORTED", f"format '{format}' is not supported.", "Use csv, xlsx, svg or md.")

    def package_hook(s, d, pkg: Path) -> None:
        """Design export hook. Without stored harness input the package is left exactly as before (any old section is removed)."""
        try:
            if is_empty(stored(d)):
                write_section(pkg, begin=hx.BEGIN, end=hx.END, check_prefix="harness.", lines=None, rows=[], files={"harness_table.csv": None, "harness_table.xlsx": None, "harness_table.svg": None, "harness.json": None})
                return
            rep = compute(d)
            write_section(pkg, begin=hx.BEGIN, end=hx.END, check_prefix="harness.", lines=hx.markdown(rep), rows=finding_rows("harness", rep),
                          files={"harness_table.csv": hx.csv_text(rep).encode(), "harness_table.xlsx": hx.xlsx_bytes(rep), "harness_table.svg": hx.svg_text(rep).encode(),
                                 "harness.json": json.dumps(rep, indent=1, sort_keys=True).encode()})
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, dict) else {"code": "HARNESS_NOT_RUN", "message": str(e.detail), "hint": ""}
            write_section(pkg, begin=hx.BEGIN, end=hx.END, check_prefix="harness.", lines=hx.markdown(None, det), rows=[["WARN", "harness.not_run", "", "", "", "", f"{det.get('code')}: {det.get('message')}", det.get("hint", "")]],
                          files={"harness_table.csv": None, "harness_table.xlsx": None, "harness_table.svg": None, "harness.json": json.dumps({"error": det}, indent=1, sort_keys=True).encode()})

    def record_summary(s, d) -> dict | None:
        if is_empty(stored(d)):
            return None
        try:
            rep = compute(d)
        except HTTPException as e:
            det = e.detail if isinstance(e.detail, dict) else {"code": "HARNESS_NOT_RUN", "message": str(e.detail), "hint": ""}
            return {"error": det}
        fs = rep["findings"]
        return {"status": rep["status"], "signoff_required": True, "nodes": rep["totals"]["nodes_count"], "links": rep["totals"]["links_count"], "wire_length_mm": rep["totals"]["wire_length_mm"],
                "wire_mass_g": rep["totals"]["wire_mass_g"], "pinouts_missing": rep["totals"]["pinouts_missing"], "warn": sum(1 for f in fs if f["status"] == "WARN"),
                "fail": sum(1 for f in fs if f["status"] == "FAIL"), "input_sha256": rep["input_sha256"], "ruleset_id": rep["ruleset_id"], "rule_file_version": rep["rule_file_version"],
                "updated": (d.options or {}).get("harness_updated"), "note": "Rule checks and estimates only (placeholder rules); engineer sign-off required."}

    app.state.harness_package = package_hook
    app.state.harness_record = record_summary
