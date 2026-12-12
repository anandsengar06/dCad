"""Batch status board (roadmap item 7): every part of the made designs with its process, material, status, planned monthly quantity
and shop-floor progress, on one read-only page. docs/USER_GUIDE.md section 'Batch status board'.

Nothing is computed twice and nothing is invented; every value is read from what DroneCAD already stores:
  part, process, material, qty   design_parts of the version shown (assembly Make bodies keep their confirmed technique and its rule id)
  status                         the design version (QUEUED / GENERATING / FAILED / READY) and its release state (release.effective_state)
  rule-check FAIL / WARN          the design's own findings for that part (rule ids listed)
  mould pack                     the CACHED moulding report of exactly the rows the Moulding tab would analyse (moulding_service.target_rows
                                 + cached_report); never computed here (tens of seconds on a cold cache) -> 'not checked yet'
  planned monthly quantity       the project's monthly quantity (feature 4, projects.monthly_quantity, QTY-INP-001) x qty per aircraft
  shop-floor progress            the append-only shop-floor ticks (shopfloor_service.board_progress), read-only
A missing value is shown as 'not set' with the reason, never filled in. The board changes nothing.

Which version: per upload the newest RELEASED version (what production builds), else the newest READY one, else the newest of any status;
a newer version in another state is named in the row note. Confirmed uploads with no version yet are listed as 'not made yet'.

Route (installed by install_board; GET, so the 'view' permission):
  GET /api/board?project_id=&process=&status=&q=&sort=&format=json|csv
Errors: 'CODE: message Hint: hint' like the rest of the API."""
from __future__ import annotations

import csv
import io
from typing import Optional

from fastapi.responses import Response

PROCESS_LABEL = {"print": "3D print", "epp_mould": "EPP mould", "injection_mould": "Injection mould", "composite": "Composite",
                 "bought": "Bought", "in_house": "Made in-house", "not_set": "not set"}
STATUS_LABEL = {"not_made": "Not made yet", "being_made": "Being made", "failed": "Failed", "ready": "Made, not released",
                "in_review": "In review", "approved": "Approved", "released": "Released"}
STATUS_ORDER = list(STATUS_LABEL)
MOULD_LABEL = {"not_moulded": "Not moulded", "ready": "Mould pack ready", "needs_attention": "Mould pack needs attention",
               "not_checked": "Not checked yet", "not_analysed": "Not analysed", "not_made": "Not made yet"}
SORTS = ("part", "name", "process", "status", "monthly", "checks")
STATUS_FILTERS = (*STATUS_ORDER, "attention")
MOULDED = ("epp_mould", "injection_mould", "composite")
BOARD_NOTE = ("Batch status board: read-only. It shows what DroneCAD already stores for each part; it changes nothing. Rule-checked is not "
              "structural analysis and not airworthiness. Rule values are PLACEHOLDER until engineers release real ones. A value DroneCAD does "
              "not have is shown as 'not set', never guessed.")
NOT_SET = {
    "material": "No material is assigned to this part. Assign one on the Materials step of the upload.",
    "monthly": "The project has no monthly quantity. Set it on the project page (How many per month).",
    "qty": "The quantity per aircraft comes from the made design: make the design first.",
    "mould_not_checked": "The mould check has not been run for this version yet. Open the design's Moulding tab (or make the production "
                         "pack) once; the board never runs the slow check itself.",
    "shop_complete": "Open the shop-floor page of this design once so the board knows how many steps a complete unit has.",
    "process": "No process is chosen for this part yet.",
}
CSV_HEADER = ["project", "file", "version", "part_no", "name", "process", "process_detail", "process_rule_id", "material", "material_rule_id",
              "qty_per_aircraft", "aircraft_per_month", "parts_per_month", "quantity_rule_id", "status", "fail", "warn", "check_rule_ids", "checks_without_rule_id",
              "mould", "mould_attention", "mould_rule_ids", "units_started", "units_complete", "note"]


def err(status: int, code: str, message: str, hint: str = ""):
    from .access import http_error
    return http_error(status, code, message, hint)


# ------------------------------------------------------------------ pure helpers
def process_of(process: Optional[str], kind: str = "", standard: bool = False, tag: Optional[str] = None) -> tuple[str, str]:
    """(board process key, detail in words) from what the design stores. Deterministic; no guessing beyond the stored words:
    print / printed -> print; foam_moulded or an EPP foam shell -> EPP mould; injection_moulded -> injection mould; composite;
    purchased or a standard part -> bought; any other stored process (plate cut, machined, sheet, foam cut, vacuum cast ...) -> made in-house;
    nothing stored -> not set."""
    p = (tag or process or "").strip()
    if standard or p == "purchased":
        return "bought", "purchased / standard part"
    if p in ("print", "printed"):
        return "print", "3D printed"
    if p == "foam_moulded" or (p == "foam" and kind == "foam_shell"):
        return "epp_mould", "EPP moulded"
    if p == "injection_moulded":
        return "injection_mould", "injection moulded"
    if p == "composite":
        return "composite", "composite layup"
    if not p or p == "as_drawn":
        return "not_set", "carried as drawn, no process chosen" if p == "as_drawn" else "no process stored"
    if p == "foam":
        return "in_house", "foam cut" if kind == "foam_core" else "foam"
    return "in_house", p.replace("_", " ")


def lifecycle(status: Optional[str], state: Optional[str]) -> str:
    """Board status of a design version (None = no version yet)."""
    if status is None:
        return "not_made"
    if status in ("QUEUED", "GENERATING"):
        return "being_made"
    if status != "READY":
        return "failed"
    st = state or "DRAFT"
    return {"RELEASED": "released", "IN_REVIEW": "in_review", "APPROVED": "approved"}.get(st, "ready")


def pick_version(designs: list) -> tuple[object, Optional[object]]:
    """(version shown, newer version in another state or None). designs: Design-like rows of one upload."""
    ds = sorted(designs, key=lambda d: d.number)
    rel = [d for d in ds if d.status == "READY" and d.state == "RELEASED"]
    ready = [d for d in ds if d.status == "READY"]
    shown = (rel or ready or ds)[-1]
    newer = ds[-1] if ds[-1] is not shown else None
    return shown, newer


def check_counts(findings: list | None) -> tuple[dict[str, dict], dict]:
    """Per part_no {fail, warn, rule_ids, other_checks} and the design-level counts (findings without a part). A finding that does not come
    from a rule (e.g. 'mass unknown', 'not structurally analysed') carries no rule id: its check name is listed instead, never a made-up id."""
    per: dict[str, dict] = {}
    new = lambda: {"fail": 0, "warn": 0, "rule_ids": set(), "other_checks": set()}
    top = new()
    for f in findings or []:
        stt = f.get("status")
        if stt not in ("FAIL", "WARN"):
            continue
        tgt = per.setdefault(f["part_no"], new()) if f.get("part_no") else top
        tgt["fail" if stt == "FAIL" else "warn"] += 1
        if f.get("rule_id"):
            tgt["rule_ids"].add(f["rule_id"])
        elif f.get("check"):
            tgt["other_checks"].add(f["check"])
    fix = lambda x: {**x, "rule_ids": sorted(x["rule_ids"]), "other_checks": sorted(x["other_checks"])}
    return {k: fix(v) for k, v in per.items()}, fix(top)


def apply_view(rows: list[dict], process: str = "", status: str = "", q: str = "", sort: str = "part") -> list[dict]:
    """Filter, search and sort the board rows. Pure; the same rows always give the same order."""
    out = rows
    if process:
        out = [r for r in out if r["process"] == process]
    if status == "attention":
        out = [r for r in out if r["fail"] or r["status"] == "failed" or r["mould"] == "needs_attention"]
    elif status:
        out = [r for r in out if r["status"] == status]
    words = [w for w in (q or "").lower().split() if w]
    if words:
        hay = lambda r: " ".join(str(r.get(k) or "") for k in ("part_no", "name", "material_id", "project_name", "filename", "process_label",
                                                               "status_label")).lower()
        out = [r for r in out if all(w in hay(r) for w in words)]
    base = lambda r: (r["project_name"].lower(), r["project_id"], r["filename"].lower(), r["upload_id"], r["part_no"])
    keys = {
        "part": base,
        "name": lambda r: (r["name"].lower(), base(r)),
        "process": lambda r: (list(PROCESS_LABEL).index(r["process"]), base(r)),
        "status": lambda r: (STATUS_ORDER.index(r["status"]), base(r)),
        "monthly": lambda r: (r["parts_per_month"] is None, -(r["parts_per_month"] or 0), base(r)),
        "checks": lambda r: (-r["fail"], -r["warn"], base(r)),
    }
    return sorted(out, key=keys[sort])


def facets(rows: list[dict]) -> dict:
    return {"process": {k: sum(1 for r in rows if r["process"] == k) for k in PROCESS_LABEL},
            "status": {k: sum(1 for r in rows if r["status"] == k) for k in STATUS_ORDER},
            "attention": sum(1 for r in rows if r["fail"] or r["status"] == "failed" or r["mould"] == "needs_attention")}


def board_csv(view: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_HEADER)
    shop = {d["id"]: d["shop"] for d in view["designs"]}
    ns = lambda v: "not set" if v is None or v == "" else v
    for r in view["rows"]:
        sh = shop.get(r["design_id"]) if r["design_id"] else None
        w.writerow([r["project_name"], r["filename"], f"v{r['design_number']}" if r["design_number"] else "", r["part_no"], r["name"],
                    r["process_label"], r["process_detail"], r["process_rule_id"] or "", ns(r["material_id"]), r["material_rule_id"] or "",
                    ns(r["qty_per_aircraft"]), ns(r["aircraft_per_month"]), ns(r["parts_per_month"]), r["quantity_rule_id"] or "",
                    r["status_label"], r["fail"], r["warn"], " ".join(r["check_rule_ids"]), " ".join(r["other_checks"]), r["mould_label"], r["mould_attention"] if r["mould_attention"] is not None else "",
                    " ".join(r["mould_rule_ids"]), sh["units"] if sh else "", ("not checked yet" if sh["complete"] is None else sh["complete"]) if sh else "",
                    r["note"]])
    w.writerow([])
    w.writerow(["# " + view["note"]])
    return buf.getvalue()


# ------------------------------------------------------------------ gather (DB, short session) + mould status (cache files, no session)
def _row(project, up, d, *, part_no, name, kind, process, detail, process_rule_id, material_id, material_rule_id, qty, status, checks,
         note="", error=None, mirror_of=None, hand_rule_id=None) -> dict:
    from dronecad.quantity.api import project_quantity
    q = project_quantity(project)
    apm = int(q["units_per_month"]) if q else None
    return {"project_id": project.id, "project_name": project.name, "upload_id": up.id, "filename": up.filename,
            "design_id": d.id if d is not None else None, "design_number": d.number if d is not None else None,
            "design_kind": ("assembly" if d.method == "assembly" else "single") if d is not None else None,
            "part_no": part_no, "name": name, "kind": kind,
            "process": process, "process_label": PROCESS_LABEL[process], "process_detail": detail, "process_rule_id": process_rule_id or None,
            "material_id": material_id or None, "material_rule_id": material_rule_id or None,
            "qty_per_aircraft": qty, "aircraft_per_month": apm, "parts_per_month": (qty * apm) if (qty is not None and apm is not None) else None,
            "quantity_rule_id": (q.get("rule_id") or "QTY-INP-001") if q else None,
            "status": status, "status_label": STATUS_LABEL[status],
            "fail": checks["fail"], "warn": checks["warn"], "check_rule_ids": checks["rule_ids"], "other_checks": checks["other_checks"],
            "mould": "not_made" if d is None or status in ("being_made", "failed") else "not_moulded", "mould_label": "", "mould_attention": None,
            "mould_rule_ids": [], "note": note, "error": error, "mirror_of": mirror_of, "hand_rule_id": hand_rule_id}


def gather(s, rs, project_id: Optional[int] = None) -> tuple[list[dict], list[dict], list[dict]]:
    """(rows, designs, mould jobs). Reads only; every DB read happens here so the caller can close the session before touching files."""
    from .assembly_make import make_params
    from dronecad.generate.handed import aircraft_rows, port_name, rule_of
    from .balance_service import mirrored_fn
    from .db import Design, Project, Upload
    from .moulding_service import target_rows, target_volume
    from .shopfloor_service import board_progress
    NOCHK = {"fail": 0, "warn": 0, "rule_ids": [], "other_checks": []}
    pq = s.query(Project)
    if project_id is not None:
        pq = pq.filter(Project.id == project_id)
    projects = {p.id: p for p in pq.all()}
    if not projects:
        return [], [], []
    uploads = s.query(Upload).filter(Upload.project_id.in_(list(projects))).order_by(Upload.id).all()
    by_up: dict[int, list] = {}
    for d in s.query(Design).filter(Design.project_id.in_(list(projects))).order_by(Design.id).all():
        by_up.setdefault(d.upload_id, []).append(d)
    rows, designs, jobs = [], [], []
    for up in uploads:
        p = projects[up.project_id]
        assembly_src = (up.ingest or {}).get("source_kind") == "assembly"
        ds = by_up.get(up.id) or []
        if not ds:
            if up.status != "READY":
                continue                                    # not confirmed yet: no parts to list
            for pt in sorted(up.parts, key=lambda x: x.part_no):
                key, detail = process_of(None, pt.part_class, False, getattr(pt, "process_family", None))
                rows.append(_row(p, up, None, part_no=pt.part_no, name=pt.name, kind=pt.part_class, process=key, detail=detail, process_rule_id=None,
                                 material_id=pt.material_id, material_rule_id=None, qty=1 if assembly_src else None, status="not_made", checks=NOCHK,
                                 note="No design version made yet."))
            continue
        d, newer = pick_version(ds)
        st = lifecycle(d.status, d.state)
        note = f"Newer version v{newer.number} is {STATUS_LABEL[lifecycle(newer.status, newer.state)].lower()}." if newer is not None else ""
        per, top = check_counts(d.findings) if d.status == "READY" else ({}, NOCHK)
        designs.append({"id": d.id, "number": d.number, "method": d.method, "kind": "assembly" if d.method == "assembly" else "single",
                        "project_id": p.id, "project_name": p.name, "upload_id": up.id, "filename": up.filename, "status": st,
                        "status_label": STATUS_LABEL[st], "state": d.state, "released": st == "released", "ruleset_id": d.ruleset_id,
                        "design_findings": top, "newer": {"id": newer.id, "number": newer.number, "status": lifecycle(newer.status, newer.state)} if newer else None,
                        "error": d.error if st == "failed" else None, "mould": None, "shop": None})
        if d.status != "READY":                             # being made / failed: list the upload's parts with that status
            for pt in sorted(up.parts, key=lambda x: x.part_no):
                key, detail = process_of(None, pt.part_class, False, getattr(pt, "process_family", None))
                er = d.error or {}
                rows.append(_row(p, up, d, part_no=pt.part_no, name=pt.name, kind=pt.part_class, process=key, detail=detail, process_rule_id=None,
                                 material_id=pt.material_id, material_rule_id=None, qty=1 if assembly_src else None, status=st, checks=NOCHK,
                                 note=(f"{er.get('code')}: {er.get('message')}" if st == "failed" and er else note), error=er or None))
            continue
        mir = mirrored_fn(d.summary, up.parts[0].part_no if up.parts else None)
        hrows = {}                                              # starboard part no -> its aircraft rows (a handed part gets a port row, WI-HAND-001)
        for r in aircraft_rows(sorted(d.parts, key=lambda x: x.part_no), mir, rule_of(rs)):
            hrows.setdefault(r["model_part_no"], []).append(r)
        for dp in sorted(d.parts, key=lambda x: x.part_no):
            mk = make_params(dp) or {}
            tag = mk.get("process_family") if mk.get("build") in ("as_drawn", "bought") else None
            key, detail = process_of(dp.process, dp.kind, bool(dp.standard), tag)
            if mk.get("build") == "generate" and mk.get("technique_id"):
                detail = f"{detail} (made by the {mk['technique_id']} generator)"
            prule = None
            for f in dp.features or []:
                if isinstance(f, dict) and f.get("kind") == "assembly_make":
                    prule = f.get("rule_id") or None
            for hr in hrows[dp.part_no]:
                port = hr["side"] == "port"
                hnote = (f"Port (left) handed part, mirror image of {dp.part_no} ({hr['rule_id']}); rule checks are the starboard part's."
                         if port else f"Handed: the port copy is {hr['port_part_no']} ({hr['rule_id']})." if hr["side"] == "starboard" else "")
                rows.append(_row(p, up, d, part_no=hr["part_no"], name=port_name(dp.name) if port else dp.name, kind=dp.kind, process=key, detail=detail,
                                 process_rule_id=prule, material_id=dp.material_id, material_rule_id=dp.material_rule_id, qty=hr["qty"],
                                 status=st, checks=per.get(dp.part_no, NOCHK), note=" ".join(x for x in (note, hnote) if x),
                                 mirror_of=hr["mirror_of"], hand_rule_id=hr["rule_id"] if hr["hand"] else None))
        for b in ((d.summary or {}).get("assembly_make") or {}).get("parts") or []:   # assembly bodies that failed: no design part, still a part
            if b.get("status") != "failed":
                continue
            er = b.get("error") or {}
            key, detail = process_of(None, "", b.get("build") == "bought", b.get("process_family"))
            rows.append(_row(p, up, d, part_no=b["part_no"], name=f"{b.get('label', '')} {b.get('name', '')}".strip(), kind="", process=key, detail=detail,
                             process_rule_id=None, material_id=b.get("material_id"), material_rule_id=None, qty=1, status="failed",
                             checks=per.get(b["part_no"], NOCHK), note=f"Not made - {er.get('code')}: {er.get('message')}", error=er or None))
        if rs.moulding is not None:
            mrows, ch = target_rows(s, "design", d, rs, {})
            jobs.append({"design_id": d.id, "rows": mrows, "choices": ch, "vpm": target_volume(s, "design", d, rs, {})})
    prog = board_progress(s, [x["id"] for x in designs if x["status"] not in ("being_made", "failed")], rs.ruleset_id)
    for x in designs:
        x["shop"] = prog.get(x["id"]) or {"units": 0, "complete": 0, "steps_total": None, "last_at": None}
    return rows, designs, jobs


def mould_status(rows: list[dict], designs: list[dict], jobs: list[dict], rs, state_dir) -> None:
    """Fill the mould columns from the moulding cache only (no session open, no analysis run)."""
    from dronecad.moulding import pack as mpack
    from .moulding_service import cached_report
    dmap = {d["id"]: d for d in designs}
    for j in jobs:
        did = j["design_id"]
        glb = state_dir / "designs" / str(did) / "model.glb"
        moulded = [r for r in j["rows"] if r["family"] is not None]
        rep = cached_report(rs, glb, j["rows"], j["vpm"], state_dir / "moulding_cache") if (moulded and glb.exists()) else None
        summ = mpack.summary(rep, rs.moulding, j["choices"]) if rep is not None else None
        per = {p["part_no"]: p for p in (summ or {}).get("parts", [])}
        issues: dict[str, set] = {}
        for g in (summ or {}).get("issues", []):
            if g.get("rule_id"):
                issues.setdefault(g["part_no"], set()).add(g["rule_id"])
        dmap[did]["mould"] = ({"status": summ["status"], "attention_count": summ["attention_count"], "rule_id": summ["rule_id"]} if summ
                              else {"status": "not_checked" if moulded else "no_moulded_parts", "attention_count": None, "rule_id": None})
        for r in rows:
            if r["design_id"] != did or r["status"] in ("being_made", "failed", "not_made") or r["process"] not in MOULDED:
                continue
            if summ is None:
                r["mould"] = "not_checked"
            elif (r.get("mirror_of") or r["part_no"]) in per:                # a port handed part: the check of its starboard twin (mirror image)
                k = r.get("mirror_of") or r["part_no"]
                pp = per[k]
                r["mould"], r["mould_attention"] = pp["status"], pp["attention_count"]
                r["mould_rule_ids"] = sorted(issues.get(k, set()) | {summ["rule_id"]})
            else:
                r["mould"] = "not_analysed"
                why = next((x["reason"] for x in summ.get("not_moulded") or [] if x["part_no"] == r["part_no"]), "")
                if why:
                    r["note"] = (r["note"] + " " if r["note"] else "") + f"Mould check: {why}."
    for r in rows:
        r["mould_label"] = MOULD_LABEL[r["mould"]] + (f" ({r['mould_attention']})" if r["mould"] == "needs_attention" and r["mould_attention"] else "")


def board(sm, rules, state_dir, *, project_id=None, process="", status="", q="", sort="part") -> dict:
    """The whole board view. Raises the API errors for bad filters / unknown project."""
    from .db import Project
    if process and process not in PROCESS_LABEL:
        raise err(422, "BOARD_BAD_PROCESS", f"'{process[:40]}' is not a board process.", "Use one of: " + ", ".join(PROCESS_LABEL) + ".")
    if status and status not in STATUS_FILTERS:
        raise err(422, "BOARD_BAD_STATUS", f"'{status[:40]}' is not a board status.", "Use one of: " + ", ".join(STATUS_FILTERS) + ".")
    if sort not in SORTS:
        raise err(422, "BOARD_BAD_SORT", f"'{sort[:40]}' is not a sort order.", "Use one of: " + ", ".join(SORTS) + ".")
    if len(q or "") > 200:
        raise err(422, "BOARD_SEARCH_TOO_LONG", f"The search is {len(q)} characters; at most 200.", "Search for a part number or a few words.")
    rs = rules.active
    with sm() as s:                                         # short session: reads only, closed before any file is touched
        if project_id is not None and s.get(Project, project_id) is None:
            raise err(404, "BOARD_PROJECT_NOT_FOUND", f"Project {project_id} was not found.", "Pick a project from the list, or show all projects.")
        projects = [{"id": p.id, "name": p.name, "monthly_quantity": (p.monthly_quantity or None)} for p in s.query(Project).order_by(Project.name, Project.id)]
        rows, designs, jobs = gather(s, rs, project_id)
    mould_status(rows, designs, jobs, rs, state_dir)
    shown = apply_view(rows, process, status, q, sort)
    keep = {r["design_id"] for r in shown}
    return {"note": BOARD_NOTE, "ruleset_id": rs.ruleset_id, "placeholder_rules": bool(rs.placeholder_files), "not_set": NOT_SET,
            "labels": {"process": PROCESS_LABEL, "status": STATUS_LABEL, "mould": MOULD_LABEL},
            "filters": {"project_id": project_id, "process": process, "status": status, "q": q, "sort": sort},
            "sorts": list(SORTS), "projects": projects, "facets": facets(rows), "total": len(rows), "count": len(shown),
            "designs": [d for d in designs if d["id"] in keep], "rows": shown}


def install_board(app, st, sm, rules) -> None:
    @app.get("/api/board")
    def batch_board(project_id: Optional[int] = None, process: str = "", status: str = "", q: str = "", sort: str = "part",
                    format: str = "json"):
        """Batch status board: every part of the made designs (and of confirmed uploads not made yet) with process, material, status,
        rule-check counts with rule ids, mould pack status (cached only), planned monthly quantity and shop-floor progress. Read-only."""
        if format not in ("json", "csv"):
            raise err(422, "BOARD_BAD_FORMAT", f"'{format[:20]}' is not a board format.", "Use format=json or format=csv.")
        v = board(sm, rules, st.state_dir, project_id=project_id, process=process.strip(), status=status.strip(), q=q.strip(), sort=sort.strip() or "part")
        if format == "csv":
            return Response(board_csv(v), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="batch_status_board.csv"'})
        return v
