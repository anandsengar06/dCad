"""'What next?' suggestions for one design (RMN-NXT-001).

Deterministic: the same design state and idle time always give the same list, in the same order. Every suggestion names the rule that
produced it and the page it points to. Nothing is guessed about the person; the only inputs are the design record and how long the page
has been idle (sent by the browser). Advice only: it never changes a design, a rule or a release."""
from __future__ import annotations

from dronecad.remaining import RemainingError

DISCLAIMER = "Suggestions only. Rule-checked is not structural analysis and not airworthiness."


def _s(sid: str, rule_id: str, title: str, why: str, action: dict | None) -> dict:
    return {"id": sid, "rule_id": rule_id, "title": title, "why": why, "action": action}


def suggest(d, rule, idle_s: float = 0.0, pack_made: bool = False) -> dict:
    if rule is None:
        raise RemainingError("NEXT_STEPS_RULE_MISSING", "The next-steps rule (RMN-NXT-001) is missing from the active rule set.",
                             "Restore the next_steps section of remaining.yaml; no suggestions are made without it.")
    rid = rule.rule_id
    fl = list(d.findings or [])
    fail = sum(1 for f in fl if f.get("status") == "FAIL")
    warn = sum(1 for f in fl if f.get("status") == "WARN")
    out: list[dict] = []
    if d.status in ("QUEUED", "GENERATING"):
        out.append(_s("wait", rid, "Wait: it is being made", "Nothing to click. This page updates by itself when the parts are ready.", None))
    elif d.status == "FAILED":
        err = d.error or {}
        out.append(_s("failed", rid, "Read why it could not be made",
                      f"{err.get('code', 'FAILED')}: {err.get('message', '')} {err.get('hint', '')}".strip(), {"label": "Open the checks", "tab": "validation"}))
    else:
        if fail:
            out.append(_s("fix_fail", rid, f"Fix {fail} failing check{'s' if fail != 1 else ''}",
                          "A design with a failing check cannot be released. Many have a fix-it button that makes a corrected copy as a new version.",
                          {"label": "Open the checks", "tab": "validation"}))
        if warn:
            out.append(_s("review_warn", rid, f"Review {warn} warning{'s' if warn != 1 else ''}",
                          "Warnings do not block release, but each one says what to look at.", {"label": "Open the warnings", "tab": "validation"}))
        if not fail and d.state != "RELEASED":
            out.append(_s("pack", rid, "Download the production pack", "Parts, BOM and work instructions in one file. It is marked DRAFT until the design is released.",
                          {"label": "Go to the pack", "anchor": "pack"}))
            out.append(_s("release", rid, "Release the design", "No failing checks. Release is one person's action and is blocked while rule values are PLACEHOLDER.",
                          {"label": "Approval and release", "anchor": "release"}))
        if len(d.parts or []) >= 2:
            out.append(_s("part_count", rid, "Check how many different parts you really need",
                          "Near-identical parts and left/right pairs may be made from one tool.", {"label": "Open the part count", "tab": "partcount"}))
        if d.state == "RELEASED":
            out.append(_s("shop_floor", rid, "Set up the shop floor", "Released: the assembly steps can be printed and ticked off per serial number.",
                          {"label": "Open the shop floor", "route": f"/designs/{d.id}/shop-floor"}))
    out = out[: rule.max_suggestions_count]
    stuck = bool(idle_s >= rule.stuck_after_s and out and d.status not in ("QUEUED", "GENERATING"))
    msg = f"You have been on this page for a while. The most useful next step is: {out[0]['title']}." if stuck else None
    return {"design_id": d.id, "rule_id": rid, "rule_version": rule.version, "stuck": stuck, "stuck_message": msg,
            "stuck_after_s": rule.stuck_after_s, "suggestions": out, "disclaimer": DISCLAIMER}
