"""Shop-floor mode (roadmap item 6): the assembly order of a made design as big picture steps with a tick-off checklist per unit or batch.

The steps are the work-instruction plan of the design (dronecad.workinst through workinst_service.compute), flattened in station order:
no second sequencer, every step keeps the rule ids it came from. Ticks are stored append-only in shop_floor_ticks (UPDATE / DELETE refused
by database triggers): a tick or an untick is a new row with the typed name and the time; the newest row per (unit, step) is the state.
Ticking never changes the design, its parts or its files.

Routes (installed by install_shopfloor):
  GET  /api/designs/{did}/shop-floor                    the steps (station order), units seen so far with their progress
  GET  /api/designs/{did}/shop-floor/ticks?unit=        the checklist state of one unit / batch and its full history (newest first)
  POST /api/designs/{did}/shop-floor/ticks              tick or untick one step for one unit / batch (who, when; append-only)
Errors: 'CODE: message Hint: hint' like the rest of the API."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Optional

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import text

from dronecad.workinst import DISCLAIMER

UNIT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/#-]{0,59}$")
NAME_MAX = 100
NOTE_MAX = 500
SHOP_NOTE = ("Shop-floor mode shows the rule-checked work instructions of this design. Rule-checked is not structural analysis, not a process "
             "qualification and not airworthiness. Torque values, cure times and labour times are PLACEHOLDER rule values until engineers "
             "release real ones. Ticking a step records who did it and when; it never changes the design.")
_PLANS: dict[tuple, dict] = {}            # (design id, rule set, stored choices time) -> shop-floor view; small LRU


class TickIn(BaseModel):
    unit: str = ""
    step_id: str = ""
    done: bool = True
    by: str = ""
    note: str = ""


def err(status: int, code: str, message: str, hint: str = ""):
    from .access import http_error
    return http_error(status, code, message, hint)


def install_append_only(engine) -> None:
    """Refuse UPDATE / DELETE on shop_floor_ticks at the database level (same mechanism as the audit trail). Idempotent."""
    t = "shop_floor_ticks"
    with engine.begin() as c:
        if engine.dialect.name == "sqlite":
            for op in ("UPDATE", "DELETE"):
                c.execute(text(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                               f"BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY: {t} rows cannot be changed or deleted'); END;"))
        elif engine.dialect.name == "postgresql":
            c.execute(text("CREATE OR REPLACE FUNCTION dronecad_append_only() RETURNS trigger AS $$ BEGIN "
                           "RAISE EXCEPTION 'APPEND_ONLY: % rows cannot be changed or deleted', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"))
            c.execute(text(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}"))
            c.execute(text(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION dronecad_append_only()"))


# ------------------------------------------------------------------ pure: plan -> shop-floor steps
def _consumables(s: dict) -> list[str]:
    out = []
    for a in s.get("adhesives") or []:
        out.append(f"{a['name']} ({a['rule_id']}): clamp {a['fixture_clamp_s'] / 60:g} min, full cure {a['full_cure_h']:g} h")
    seen = set()
    for t in s.get("torque") or []:
        tl = t.get("threadlocker")
        if tl and tl not in seen and str(tl).lower() not in ("none", "no"):
            seen.add(tl)
            out.append(f"Threadlocker: {tl}")
    return out


def _torque(s: dict) -> list[dict]:
    rows = []
    for t in s.get("torque") or []:
        rows.append({"part_no": t["part_no"], "label": t.get("label") or t["part_no"], "qty": t.get("qty", 1), "missing": bool(t.get("missing")),
                     "torque_n_m": t.get("torque_n_m"), "tolerance_pct": t.get("tolerance_pct"), "tool": t.get("tool"), "rule_id": t.get("rule_id")})
    return rows


def shop_steps(plan: dict) -> dict:
    """The work-instruction plan as one ordered list of steps for the shop floor. Pure and deterministic (the plan already is)."""
    parts = {p["part_no"]: p for p in plan.get("parts", [])}
    steps = []
    for st in plan.get("stations", []):
        mirror = bool(st.get("mirror_of"))
        for s in st.get("steps", []):
            sp = [{"part_no": p["part_no"], "label": p.get("label") or p["part_no"], "qty": int(p.get("qty") or 1), "item": p.get("item") or "",
                   "category": p.get("category") or parts.get(p.get("model_part_no") or p["part_no"], {}).get("category", ""),
                   **({"mirror_of": p["mirror_of"]} if p.get("mirror_of") else {})} for p in s.get("parts", [])]
            checks = list(s.get("verification") or []) + [f"Quality checkpoint {q}: record it." for q in s.get("qc") or []]
            rule_ids = sorted(set(s.get("rule_ids") or []))
            steps.append({
                "id": s["id"], "seq": len(steps) + 1, "station": {"code": st["code"], "name": st["name"], "rule_id": st["rule_id"]},
                "no": s["no"], "title": s["title"], "parts": sp, "highlight": sorted({p.get("mirror_of") or p["part_no"] for p in sp}), "mirror": mirror,
                "instructions": list(s.get("instructions") or []), "tools": list(s.get("tools") or []), "consumables": _consumables(s),
                "torque": _torque(s), "checks": checks, "ppe": list(s.get("ppe") or []), "time_s": s.get("time_s"),
                "fixture_id": s.get("fixture_id"), "methods": list(s.get("methods") or []), "joints": list(s.get("joints") or []),
                "rule_ids": rule_ids, "rule_id": rule_ids[0] if rule_ids else None,
                "why": "From the work-instruction rules " + ", ".join(rule_ids) + f" (station {st['code']} {st['name']}"
                       + (", mirror image of the starboard station" if mirror else "") + ")." if rule_ids else "No rule id recorded for this step.",
            })
    sha = hashlib.sha256(json.dumps([{k: s[k] for k in ("id", "title", "parts", "instructions", "torque", "checks")} for s in steps],
                                    sort_keys=True, default=str).encode()).hexdigest()
    return {"steps": steps, "plan_sha": sha}


def unit_state(rows, step_ids: list[str], plan_sha: str) -> dict:
    """Newest row per step wins. rows: ShopFloorTick-like objects of one unit, any order. Pure."""
    rows = sorted(rows, key=lambda r: r.id)
    state: dict[str, dict] = {}
    for r in rows:
        state[r.step_id] = {"done": bool(r.done), "by": r.by, "at": r.at.isoformat(), "stale": r.plan_sha != plan_sha, "note": r.note}
    known = set(step_ids)
    done = sum(1 for k, v in state.items() if v["done"] and k in known)
    return {"state": state, "done": done, "total": len(step_ids),
            "orphans": sorted(k for k, v in state.items() if v["done"] and k not in known),
            "history": [{"id": r.id, "step_id": r.step_id, "done": bool(r.done), "by": r.by, "account": r.account, "note": r.note,
                         "at": r.at.isoformat(), "stale": r.plan_sha != plan_sha} for r in reversed(rows)]}


def board_progress(s, design_ids: list[int], ruleset_id: str) -> dict[int, dict]:
    """Shop-floor progress per design for the batch status board, read-only and cheap: one query for the ticks, one for the stored
    work-instruction choices. 'units' = serials / batches with at least one step ticked now. 'complete' (every step ticked) needs the step
    list: it is taken from the shop-floor cache when the design's shop-floor page was opened since the server started, else None
    ('not checked yet'): the step list is never computed here (it loads the model meshes)."""
    from .db import ProductionAssumption, ShopFloorTick
    out: dict[int, dict] = {i: {"units": 0, "complete": None, "steps_total": None, "last_at": None} for i in design_ids}
    if not design_ids:
        return out
    rows = s.query(ShopFloorTick).filter(ShopFloorTick.design_id.in_(design_ids)).order_by(ShopFloorTick.id).all()
    last_wi: dict[int, int] = {}
    for pid, tid in (s.query(ProductionAssumption.id, ProductionAssumption.target_id)
                     .filter(ProductionAssumption.target_kind == "wi_design", ProductionAssumption.target_id.in_(design_ids))):
        last_wi[tid] = max(pid, last_wi.get(tid, 0))
    by: dict[int, dict[str, list]] = {}
    for r in rows:
        by.setdefault(r.design_id, {}).setdefault(r.unit, []).append(r)
    for did in design_ids:
        hit = _PLANS.get((did, ruleset_id, last_wi.get(did)))
        ids = [x["id"] for x in hit["steps"]] if hit else None
        o = out[did]
        o["steps_total"] = len(ids) if ids is not None else None
        complete = 0
        for u, rr in sorted(by.get(did, {}).items()):
            newest: dict[str, bool] = {}
            for r in rr:
                newest[r.step_id] = bool(r.done)
            ticked = sum(1 for v in newest.values() if v)
            done = unit_state(rr, ids, hit["plan_sha"])["done"] if ids is not None else None
            if ticked:
                o["units"] += 1
            if ids is not None and ids and done == len(ids):
                complete += 1
            o["last_at"] = max(o["last_at"] or "", rr[-1].at.isoformat())
        o["complete"] = complete if (ids is not None or o["units"] == 0) else None
    return out


def check_unit(unit: str) -> str:
    u = (unit or "").strip()
    if not u:
        raise err(422, "SHOP_UNIT_REQUIRED", "Type the serial number or batch label of the unit you are building.",
                  "For example SN-0001 or BATCH-2026-12-A.")
    if not UNIT_RE.fullmatch(u):
        raise err(422, "SHOP_BAD_UNIT", f"'{u[:80]}' is not a usable serial or batch label.",
                  "Use 1 to 60 letters, digits, spaces or . _ / # - and start with a letter or digit.")
    return u


# ------------------------------------------------------------------ routes
def install_shopfloor(app, st, sm, rules) -> None:
    from fastapi import Depends
    from .db import Design, ProductionAssumption, ShopFloorTick
    from .release import effective_state

    eng = sm.kw.get("bind")
    if eng is not None:
        install_append_only(eng)

    def db():
        with sm() as s:
            yield s

    def design(s, did: int) -> Design:
        d = s.get(Design, did)
        if d is None:
            raise err(404, "SHOP_DESIGN_NOT_FOUND", f"Design {did} was not found.", "Open the design from its project page.")
        if d.status != "READY":
            raise err(409, "SHOP_NOT_READY", f"Design {did} is {d.status}: shop-floor steps need a made design.",
                      "Wait for the production pack to be made, or fix the design and make it again.")
        return d

    def view(s, d: Design) -> dict:
        from fastapi import HTTPException
        compute = getattr(app.state, "workinst_compute", None)
        if compute is None:
            raise err(500, "SHOP_NO_WORKINST", "The work-instruction engine is not installed.", "Restart the server.")
        rs = rules.active
        last = (s.query(ProductionAssumption.id).filter(ProductionAssumption.target_kind == "wi_design", ProductionAssumption.target_id == d.id)
                .order_by(ProductionAssumption.id.desc()).first())
        key = (d.id, rs.ruleset_id, last[0] if last else None)
        hit = _PLANS.get(key)
        if hit is None:
            try:
                plan, stored, _, _ = compute(s, "design", d, None, with_files=False)
            except HTTPException as e:
                det = str(e.detail)
                code = det.split(":", 1)[0] if re.match(r"^[A-Z][A-Z0-9_]{2,}:", det) else "SHOP_WORKINST_FAILED"
                raise err(e.status_code, code, det.split(":", 1)[1].strip() if ":" in det else det,
                          "Open the Work instructions tab of the design for the details.")
            fl = shop_steps(plan)
            hit = {**fl, "ruleset_id": plan["ruleset_id"], "placeholder_rules": plan["placeholder_rules"], "disclaimer": plan["disclaimer"],
                   "safety": plan.get("safety"), "volume": plan.get("volume"), "notes": plan.get("notes") or [],
                   "accepted": bool(stored and stored.get("accepted")), "accepted_by": stored.get("by") if stored else None}
            if len(_PLANS) >= 32:
                _PLANS.pop(next(iter(_PLANS)))
            _PLANS[key] = hit
        return hit

    def ticks_of(s, did: int, unit: str):
        return s.query(ShopFloorTick).filter(ShopFloorTick.design_id == did, ShopFloorTick.unit == unit).order_by(ShopFloorTick.id).all()

    @app.get("/api/designs/{did}/shop-floor")
    def shop_floor(did: int, s=Depends(db)):
        """Shop-floor steps of a made design (single part or assembly Make): the work-instruction steps in station order with parts,
        quantities, tools, consumables, checks and rule ids, plus every unit / batch ticked so far with its progress."""
        s.expire_all()
        d = design(s, did)
        v = view(s, d)
        ids = [x["id"] for x in v["steps"]]
        units = []
        rows = s.query(ShopFloorTick).filter(ShopFloorTick.design_id == did).order_by(ShopFloorTick.id).all()
        by_unit: dict[str, list] = {}
        for r in rows:
            by_unit.setdefault(r.unit, []).append(r)
        for u in sorted(by_unit):
            us = unit_state(by_unit[u], ids, v["plan_sha"])
            units.append({"unit": u, "done": us["done"], "total": us["total"], "last_at": by_unit[u][-1].at.isoformat(), "last_by": by_unit[u][-1].by})
        state = effective_state(d)
        return {"design": {"id": d.id, "number": d.number, "method": d.method, "state": state, "released": state == "RELEASED",
                           "project_id": d.project_id, "upload_id": d.upload_id},
                "disclaimer": v["disclaimer"], "note": SHOP_NOTE, "placeholder_rules": v["placeholder_rules"], "ruleset_id": v["ruleset_id"],
                "safety": v["safety"], "volume": v["volume"], "notes": v["notes"], "accepted": v["accepted"], "accepted_by": v["accepted_by"],
                "plan_sha": v["plan_sha"], "steps": v["steps"], "total": len(v["steps"]), "units": units}

    @app.get("/api/designs/{did}/shop-floor/ticks")
    def shop_ticks(did: int, unit: str = "", s=Depends(db)):
        s.expire_all()
        d = design(s, did)
        u = check_unit(unit)
        v = view(s, d)
        return {"unit": u, "plan_sha": v["plan_sha"], **unit_state(ticks_of(s, did, u), [x["id"] for x in v["steps"]], v["plan_sha"])}

    @app.post("/api/designs/{did}/shop-floor/ticks", status_code=201)
    def shop_tick(did: int, body: TickIn, request: Request, s=Depends(db)):
        """Tick (done=true) or untick (done=false) one step for one unit / batch. Append-only: an untick is a new row, nothing is erased."""
        s.expire_all()
        d = design(s, did)
        u = check_unit(body.unit)
        who = (body.by or "").strip()
        if not who:
            raise err(422, "SHOP_NAME_REQUIRED", "Type your name: every tick records who did the step.", "Fill in 'Your name' at the top of the checklist.")
        if len(who) > NAME_MAX:
            raise err(422, "SHOP_NAME_TOO_LONG", f"The name is {len(who)} characters; at most {NAME_MAX}.", "Use a shorter name or your initials.")
        note = (body.note or "").strip()
        if len(note) > NOTE_MAX:
            raise err(422, "SHOP_NOTE_TOO_LONG", f"The note is {len(note)} characters; at most {NOTE_MAX}.", "Shorten the note.")
        v = view(s, d)
        ids = [x["id"] for x in v["steps"]]
        if body.step_id not in ids:
            raise err(422, "SHOP_UNKNOWN_STEP", f"Step '{body.step_id[:40]}' is not a step of design {did}.",
                      "Reload the page: the steps may have changed with the rule set.")
        cur = unit_state(ticks_of(s, did, u), ids, v["plan_sha"])["state"].get(body.step_id)
        is_done = bool(cur and cur["done"])
        if body.done and is_done:
            raise err(409, "SHOP_ALREADY_TICKED", f"Step {body.step_id} of {u} was already ticked by {cur['by']} at {cur['at']}.",
                      "Reload the page to see the latest ticks.")
        if not body.done and not is_done:
            raise err(409, "SHOP_NOT_TICKED", f"Step {body.step_id} of {u} is not ticked, so it cannot be unticked.",
                      "Reload the page to see the latest ticks.")
        from .access import current
        p = current(request)
        acct = "" if p is None or p.anonymous else p.username
        s.add(ShopFloorTick(design_id=did, unit=u, step_id=body.step_id, done=body.done, by=who, account=acct, note=note, plan_sha=v["plan_sha"]))
        s.commit()
        return {"unit": u, "plan_sha": v["plan_sha"], **unit_state(ticks_of(s, did, u), ids, v["plan_sha"])}
