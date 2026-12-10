"""Release sign-off workflow for design versions (and their manufacturing package).

States:  DRAFT -> READY (generated) -> IN_REVIEW -> APPROVED -> RELEASED -> SUPERSEDED | WITHDRAWN
         IN_REVIEW/APPROVED -> READY (review rejected, or the submission recalled)

* submit (generate_design)  READY -> IN_REVIEW; opens a new review round.
* review (review)           approve or reject with a mandatory comment; reject sends the version back to READY.
* waive (approve_release)   documents why a blocking check (FAIL findings, stale rules, placeholder rules) is accepted
                            for this round; mandatory reason; listed on the release record.
* approve (approve_release) needs the reviews and no unwaived blockers; whether the author / submitter may approve is
                            policy REL-SOD-001 in roles.yaml (shipped: yes, one person may release their own design).
* release (approve_release) same checks again (rules may have changed), verifies the package against its manifest,
                            freezes a copy, writes the immutable release record (JSON + Markdown) and the RELEASED zip,
                            and marks the previously released version of the same part SUPERSEDED.
* withdraw (approve_release) RELEASED -> WITHDRAWN with a reason.
* now (approve_release)     the one-person Release button: submit + waivers (each with its reason) + approve + release in one
                            transaction, all or nothing; the same blockers, waiver rules and package checks as the steps above.
                            Recorded as the signed-in user, 'Desktop owner' (or a typed name) on the desktop, the typed name with auth off.

Every step is a ReleaseEvent plus a hash-chained audit entry. The server enforces all of it; the UI only mirrors it.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import replace
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from dronecad.rules.roles import roles_of

from . import audit
from .access import Principal, current, http_error, who
from .accounts_db import ReleaseEvent, ReleaseRecord, User
from .db import Design, Project, Upload, next_design_number

STANDING_WARNING = ("RULE-CHECKED ONLY. This design version was checked against the configured company rule set. It has NOT been "
                    "structurally analysed (no FEA/CFD) and this record is NOT an airworthiness certification or a permit to fly. "
                    "Rule values marked PLACEHOLDER are examples, not approved engineering data.")
STATES = ("DRAFT", "READY", "IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN")
RELEASED_LIKE = ("RELEASED", "SUPERSEDED", "WITHDRAWN")


def effective_state(d: Design) -> str:
    st = d.state or "DRAFT"
    if st in ("DRAFT", "CHECKED"):
        return "READY" if d.status == "READY" else "DRAFT"
    return st


def same_person(p: Principal | None, name: str | None) -> bool:
    """True when a recorded name (created_by, submitter ...) is this person: user name or display name, case-insensitive.
    Deliberately generous: a false match refuses an approval, it never allows one."""
    if p is None or not name:
        return False
    n = name.strip().lower()
    return n in (p.username.lower(), (p.display_name or "").strip().lower())


class SubmitIn(BaseModel):
    comment: str = Field("", max_length=4000)


class ReviewIn(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str = Field(max_length=4000)


class WaiverIn(BaseModel):
    blocker: Literal["fail_findings", "stale_rules", "placeholder_rules"]
    reason: str = Field(max_length=4000)


class ApproveIn(BaseModel):
    comment: str = Field("", max_length=4000)


class ReasonIn(BaseModel):
    reason: str = Field("", max_length=4000)


class ReleaseNowIn(BaseModel):
    comment: str = Field("", max_length=4000)
    name: str = Field("", max_length=100, description="optional name recorded when nobody is signed in (auth off, desktop owner)")
    waivers: list[WaiverIn] = Field(default_factory=list, max_length=3)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime | None) -> str | None:
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).isoformat()


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _fkey(f: dict) -> str:
    return f"{f.get('check')}|{f.get('rule_id')}|{f.get('part_no')}|{f.get('message')}"


class ReleaseService:
    def __init__(self, settings, sm, rules, runner=None):
        self.st, self.sm, self.rules, self.runner = settings, sm, rules, runner
        self.refresh = None        # (session, design) -> None: brings the package up to date exactly as the export does
        self.record_hooks: list = []    # [(record key, (session, design) -> dict | None)]: extra sections of the release record (harness, keep-out); None = omitted

    # ------------------------------------------------------------------ data
    @property
    def policy(self):
        return roles_of(self.rules.active)[0].release_policy

    def events(self, s, did: int) -> list[ReleaseEvent]:
        return s.query(ReleaseEvent).filter(ReleaseEvent.design_id == did).order_by(ReleaseEvent.id).all()

    def round_of(self, evs) -> int:
        return max((e.round for e in evs if e.kind == "submit"), default=0)

    def round_events(self, evs, kind: str, rnd: int):
        """Events of a kind in the current round, after the last reject/recall that reset it."""
        reset = max((e.id for e in evs if e.round == rnd and (e.kind == "recall" or (e.kind == "review" and e.decision == "reject"))),
                    default=0)
        return [e for e in evs if e.round == rnd and e.kind == kind and e.id > reset]

    def release_dir(self, did: int) -> Path:
        return self.st.state_dir / "releases" / str(did)

    def _design_rules(self, d: Design):
        act = self.rules.active
        if not d.ruleset_id or d.ruleset_id == act.ruleset_id:
            return act, None
        try:
            return self.rules.get_snapshot(d.ruleset_id), None
        except Exception as e:                                  # noqa: BLE001 - snapshot missing or no longer loadable
            return act, f"The snapshot of rule set {d.ruleset_id} could not be loaded ({e}); placeholder status taken from the active set."

    def balance_gate(self, s, d: Design) -> tuple[list[dict], str | None]:
        """ALL findings (PASS/WARN/FAIL) of the balance (CG) check exactly as the release gate evaluates it, plus an error text when it could
        not be run. The design page and the Simple result screen show these next to the design checks so the two never disagree."""
        if d.status != "READY":
            return [], None
        try:
            from .balance_service import design_balance
            rs, _ = self._design_rules(d)
            if rs.balance is None:
                rs = self.rules.active
            rep = design_balance(d, s.get(Upload, d.upload_id), d.parts, rs)
            return list(rep.get("findings", [])), None
        except Exception as e:                                  # noqa: BLE001
            return [], f"The balance (CG) check could not be run: {getattr(e, 'message', e)}"

    def _balance_fails(self, s, d: Design) -> tuple[list[dict], str | None]:
        allf, err = self.balance_gate(s, d)
        return [f for f in allf if f.get("status") == "FAIL"], err

    def blockers(self, s, d: Design, evs, rnd: int) -> tuple[list[dict], list[str]]:
        """Every condition that stops approval/release, with whether it is waivable and waived in this round."""
        pol, out, notes = self.policy, [], []
        waivers = {w.data.get("blocker"): w for w in self.round_events(evs, "waiver", rnd)} if rnd else {}

        def add(kind, msg, hint, waivable, items=None, match=None):
            w = waivers.get(kind)
            ok = bool(w and waivable and (match is None or match(w.data)))
            out.append({"kind": kind, "message": msg, "hint": hint, "waivable": waivable, "items": items or [],
                        "waived": ok, "waiver": _event_dict(w) if ok else None})

        if d.status != "READY":
            add("not_generated", f"Design v{d.number} is {d.status}; only a generated (READY) version can be released.",
                "Wait for generation to finish or fix the error and generate a new version.", False)
        fails = [f for f in (d.findings or []) if f.get("status") == "FAIL"]
        bf, note = self._balance_fails(s, d)
        if note:
            notes.append(note)
        fails += [{**f, "source": "balance"} for f in bf]
        if pol.block_on_fail_findings and fails:
            keys = sorted({_fkey(f) for f in fails})
            add("fail_findings", f"{len(fails)} FAIL finding(s) in the rule checks.",
                "Fix them in a new design version, or waive them with the engineering justification.",
                "fail_findings" in pol.waivable_blockers,
                [{"check": f.get("check"), "rule_id": f.get("rule_id"), "part_no": f.get("part_no"), "message": f.get("message")} for f in fails],
                lambda w: set(keys) <= set(w.get("fail_keys", [])))
        act = self.rules.active
        if pol.block_on_stale_rules and d.ruleset_id and d.ruleset_id != act.ruleset_id:
            add("stale_rules", f"The rules changed since this version was generated (design {d.ruleset_id}, active {act.ruleset_id}).",
                "Generate a new version with the active rules, or waive it with a reason.",
                "stale_rules" in pol.waivable_blockers, [{"design_ruleset_id": d.ruleset_id, "active_ruleset_id": act.ruleset_id}],
                lambda w: w.get("active_ruleset_id") == act.ruleset_id and w.get("design_ruleset_id") == d.ruleset_id)
        rs, note = self._design_rules(d)
        if note:
            notes.append(note)
        ph = list(rs.placeholder_files)
        if pol.block_on_placeholder_rules and ph:
            add("placeholder_rules", f"{len(ph)} rule file(s) of rule set {rs.ruleset_id} are still PLACEHOLDER examples, not approved engineering data.",
                "Engineers fill in real values with their sources on the Rule values page (/rule-values) and release each file once every value is confirmed. Or waive it with a reason.",
                "placeholder_rules" in pol.waivable_blockers, [{"file": f} for f in ph],
                lambda w: set(ph) <= set(w.get("placeholder_files", [])))
        if rnd:
            reviews = [e for e in self.round_events(evs, "review", rnd) if e.decision == "approve"]
            if len(reviews) < pol.required_reviews_count:
                add("missing_reviews", f"{len(reviews)} of {pol.required_reviews_count} review approval(s) in this round.",
                    "A reviewer (not the author) reviews the version and approves it with a comment.", False)
            appr = self.round_events(evs, "approve", rnd)
            if len(appr) < pol.required_approvals_count:
                add("missing_approvals", f"{len(appr)} of {pol.required_approvals_count} release approval(s).",
                    "An approver who is neither the author nor the submitter gives the release approval.", False)
        return out, notes

    def _waiver_data(self, s, d: Design, kind: str) -> dict:
        if kind == "fail_findings":
            fails = [f for f in (d.findings or []) if f.get("status") == "FAIL"] + self._balance_fails(s, d)[0]
            return {"blocker": kind, "fail_keys": sorted({_fkey(f) for f in fails}), "fail_count": len(fails)}
        if kind == "stale_rules":
            return {"blocker": kind, "design_ruleset_id": d.ruleset_id, "active_ruleset_id": self.rules.active.ruleset_id}
        rs, _ = self._design_rules(d)
        return {"blocker": kind, "ruleset_id": rs.ruleset_id, "placeholder_files": list(rs.placeholder_files)}

    # ------------------------------------------------------------------ status
    def status(self, s, d: Design, p: Principal | None) -> dict:
        evs = self.events(s, d.id)
        rnd = self.round_of(evs)
        state = effective_state(d)
        rec = s.query(ReleaseRecord).filter(ReleaseRecord.design_id == d.id).first()
        released = state in RELEASED_LIKE and rec is not None
        in_round = state in ("IN_REVIEW", "APPROVED") or released      # released: show the round that released it
        if released:                                                    # the checks as they were at release (from the record)
            wv = {e.data.get("blocker"): e for e in self.round_events(evs, "waiver", rnd)}
            blk = [{"kind": b["kind"], "message": b["message"], "hint": "", "waivable": True, "waived": b["waived"], "items": [],
                    "waiver": _event_dict(wv.get(b["kind"])) if b["waived"] else None} for b in rec.record.get("blocking_checks", [])]
            notes = list(rec.record.get("notes", []))
        else:
            blk, notes = self.blockers(s, d, evs, rnd if in_round else 0)
        sub = self._submitter(evs, rnd)
        pol = self.policy
        reviews = self.round_events(evs, "review", rnd) if in_round else []
        out = {
            "design_id": d.id, "number": d.number, "state": state, "status": d.status, "round": rnd, "author": d.created_by,
            "submitted_by": sub.actor if sub and in_round else None, "submitted_at": _iso(sub.created_at) if sub and in_round else None,
            "timeline": [_event_dict(e) for e in evs],
            "reviews": [_event_dict(e) for e in reviews],
            "approvals": [_event_dict(e) for e in self.round_events(evs, "approve", rnd)] if in_round else [],
            "waivers": [_event_dict(e) for e in self.round_events(evs, "waiver", rnd)] if in_round else [],
            "blockers": blk, "notes": notes,
            "policy": {**pol.model_dump(), "source": roles_of(self.rules.active)[1]},
            "release_record": ({"record_sha256": rec.record_sha256, "zip_sha256": rec.zip_sha256, "released_at": rec.record.get("released_at"),
                                "released_by": rec.record.get("released_by")} if rec else None),
            "warning": STANDING_WARNING,
            "frozen": state in ("APPROVED",) + RELEASED_LIKE,
            "you": {"recorded_as": who(p)[0], "name_field": p is None or p.anonymous or p.source == "local_owner"},
        }
        out["actions"] = self.actions(s, d, p, state, evs, rnd, blk)
        from dronecad.demo.guard import demo_reason, is_demo_design
        if is_demo_design(s, d):                                    # demo: every release action disabled with the reason
            out["demo"] = True
            for k in ("submit", "review", "waive", "approve", "release", "release_now"):
                out["actions"][k] = {"allowed": False, "reason": demo_reason()}
        return out

    def _submitter(self, evs, rnd):
        subs = [e for e in evs if e.kind == "submit" and e.round == rnd]
        return subs[-1] if subs else None

    def actions(self, s, d, p: Principal | None, state, evs, rnd, blk) -> dict:
        """For the UI: which buttons this person may use, and if not, why. The server re-checks everything on each call."""
        def chk(fn):
            try:
                fn()
                return {"allowed": True, "reason": ""}
            except HTTPException as e:
                return {"allowed": False, "reason": str(e.detail)}
        return {
            "submit": chk(lambda: self._can_submit(p, d, state)),
            "recall": chk(lambda: self._can_recall(p, d, state, evs, rnd)),
            "review": chk(lambda: self._can_review(p, d, state, evs, rnd)),
            "waive": chk(lambda: self._can_waive(p, d, state, evs, rnd, None, blk)),
            "approve": chk(lambda: self._can_approve(p, d, state, evs, rnd, blk)),
            "release": chk(lambda: self._can_release(s, p, d, state, evs, rnd, blk)),
            "release_now": chk(lambda: self._can_release_now(s, p, d, state, blk)),
            "withdraw": chk(lambda: self._can_withdraw(p, d, state)),
            "new_version": chk(lambda: self._need(p, "generate_design")),
        }

    # ------------------------------------------------------------------ checks (raise HTTPException with CODE: message Hint)
    def _need(self, p: Principal | None, perm: str):
        if p is None:
            raise http_error(401, "AUTH_REQUIRED", "sign in to take part in the release sign-off.", "Sign in.")
        if perm not in p.permissions:
            raise http_error(403, "PERMISSION_DENIED", f"'{p.username}' (role '{p.role}') lacks the '{perm}' permission.",
                             f"Ask an administrator for a role with '{perm}'.")

    def _state(self, d, state, allowed: tuple, verb: str):
        if state not in allowed:
            raise http_error(409, "RELEASE_WRONG_STATE", f"design v{d.number} is {state}; it can only be {verb} when {' or '.join(allowed)}.",
                             "Refresh the page to see the current state.")

    def _sod(self, p: Principal, d: Design, evs, rnd, what: str):
        pol = self.policy
        if not pol.author_may_approve and same_person(p, d.created_by):
            raise http_error(403, "SEPARATION_OF_DUTIES", f"'{p.username}' is the author of design v{d.number} and cannot {what} it "
                             f"(policy {pol.rule_id}: author_may_approve is false).",
                             "Another person with the approve_release permission must do it. On the desktop app, add a second user "
                             "(Users page) and sign in as them.")
        sub = self._submitter(evs, rnd)
        if sub and not pol.submitter_may_approve and same_person(p, sub.actor):
            raise http_error(403, "SEPARATION_OF_DUTIES", f"'{p.username}' submitted design v{d.number} for review and cannot {what} it "
                             f"(policy {pol.rule_id}: submitter_may_approve is false).",
                             "Another person with the approve_release permission must do it.")

    def _can_submit(self, p, d, state):
        self._need(p, "generate_design")
        self._state(d, state, ("READY",), "submitted for review")

    def _can_recall(self, p, d, state, evs, rnd):
        self._need(p, "generate_design")
        self._state(d, state, ("IN_REVIEW", "APPROVED"), "recalled")
        sub = self._submitter(evs, rnd)
        if not (same_person(p, sub.actor if sub else None) or same_person(p, d.created_by) or "approve_release" in p.permissions):
            raise http_error(403, "RECALL_NOT_ALLOWED", "only the submitter, the author or an approver can recall a submission.", "")

    def _can_review(self, p, d, state, evs, rnd):
        self._need(p, "review")
        self._state(d, state, ("IN_REVIEW",), "reviewed")
        if not self.policy.author_may_review and same_person(p, d.created_by):
            raise http_error(403, "SEPARATION_OF_DUTIES", f"'{p.username}' is the author of design v{d.number} and cannot review it "
                             f"(policy {self.policy.rule_id}: author_may_review is false).", "Another reviewer must review it.")
        if any(same_person(p, e.actor) for e in self.round_events(evs, "review", rnd)):
            raise http_error(409, "ALREADY_REVIEWED", f"'{p.username}' already reviewed this round.", "")

    def _can_waive(self, p, d, state, evs, rnd, kind, blk):
        self._need(p, "approve_release")
        self._state(d, state, ("IN_REVIEW", "APPROVED"), "given waivers")
        self._sod(p, d, evs, rnd, "waive a check on")
        if kind is not None:
            b = next((x for x in blk if x["kind"] == kind), None)
            if b is None:
                raise http_error(409, "NOTHING_TO_WAIVE", f"'{kind}' is not blocking design v{d.number}.", "")
            if not b["waivable"]:
                raise http_error(403, "NOT_WAIVABLE", f"'{kind}' cannot be waived (policy {self.policy.rule_id}: waivable_blockers).", b["hint"])

    def _unwaived(self, blk, skip=("missing_approvals",)):
        return [b for b in blk if not b["waived"] and b["kind"] not in skip]

    def _blocked(self, d, bad, verb):
        lines = "; ".join(f"{b['kind']}: {b['message']}" for b in bad)
        raise http_error(409, "RELEASE_BLOCKED", f"design v{d.number} cannot be {verb}: {lines}", " ".join(dict.fromkeys(b["hint"] for b in bad)))

    def _can_approve(self, p, d, state, evs, rnd, blk):
        self._need(p, "approve_release")
        self._state(d, state, ("IN_REVIEW",), "approved")
        self._sod(p, d, evs, rnd, "approve")
        if any(same_person(p, e.actor) for e in self.round_events(evs, "approve", rnd)):
            raise http_error(409, "ALREADY_APPROVED", f"'{p.username}' already approved this round.", "A different approver is needed.")
        bad = self._unwaived(blk)
        if bad:
            self._blocked(d, bad, "approved")

    def _can_release(self, s, p, d, state, evs, rnd, blk):
        self._need(p, "approve_release")
        self._state(d, state, ("APPROVED",), "released")
        self._sod(p, d, evs, rnd, "release")
        bad = self._unwaived(blk, skip=())
        if bad:
            self._blocked(d, bad, "released")
        newer = (s.query(Design).filter(Design.project_id == d.project_id, Design.upload_id == d.upload_id, Design.number > d.number,
                                        Design.state == "RELEASED").first())
        if newer:
            raise http_error(409, "NEWER_RELEASE_EXISTS", f"design v{newer.number} of the same part is already RELEASED; releasing the "
                             f"older v{d.number} would not supersede it.", f"Withdraw v{newer.number} first, or release a new version.")

    def _can_release_now(self, s, p, d, state, blk):
        """The one-person Release button: waivable blockers are waived in the same request (with reasons), others refuse."""
        self._need(p, "approve_release")
        self._state(d, state, ("READY", "IN_REVIEW", "APPROVED"), "released")
        pol = self.policy
        if pol.required_reviews_count > 0 or pol.required_approvals_count > 1 or not (pol.author_may_approve and pol.submitter_may_approve):
            raise http_error(409, "RELEASE_POLICY_NOT_ONE_PERSON", f"policy {pol.rule_id} asks for reviews or approvals by other people, so "
                             "the one-step Release is not available.", "Use Submit, Review and Approve, or set the policy in roles.yaml to "
                             "required_reviews_count 0, required_approvals_count 1, author_may_approve and submitter_may_approve true.")
        bad = [b for b in blk if not b["waived"] and not b["waivable"] and not b["kind"].startswith("missing")]
        if bad:
            self._blocked(d, bad, "released")
        newer = (s.query(Design).filter(Design.project_id == d.project_id, Design.upload_id == d.upload_id, Design.number > d.number,
                                        Design.state == "RELEASED").first())
        if newer:
            raise http_error(409, "NEWER_RELEASE_EXISTS", f"design v{newer.number} of the same part is already RELEASED; releasing the "
                             f"older v{d.number} would not supersede it.", f"Withdraw v{newer.number} first, or release a new version.")

    def _can_withdraw(self, p, d, state):
        self._need(p, "approve_release")
        self._state(d, state, ("RELEASED",), "withdrawn")

    # ------------------------------------------------------------------ transitions
    def _event(self, s, d, p: Principal, kind, rnd, from_state, to_state, *, decision="", comment="", data=None):
        e = ReleaseEvent(design_id=d.id, round=rnd, kind=kind, actor=p.username, decision=decision, comment=comment,
                         data=data or {}, from_state=from_state, to_state=to_state)
        s.add(e)
        s.flush()
        audit.append(s, actor=p.username, actor_role=p.role, action=f"design.{kind}" + (f".{decision}" if decision else ""),
                     entity_type="design", entity_id=d.id, from_state=from_state, to_state=to_state,
                     detail={"design_number": d.number, "round": rnd, "comment": comment, **(data or {})}, commit=False)
        return e

    def _demo_block(self, s, d) -> None:
        from dronecad.demo.guard import refuse_if_demo
        refuse_if_demo(s, d)                                        # DEMO_PROJECT_NOT_RELEASABLE (409), docs/DEMO_PROJECT.md

    def _load(self, s, did) -> Design:
        d = s.get(Design, did)
        if d is None:
            raise http_error(404, "DESIGN_NOT_FOUND", f"design {did} not found.", "")
        return d

    def _min_text(self, text, n, what):
        if len((text or "").strip()) < n:
            raise http_error(422, "COMMENT_REQUIRED", f"{what} must be at least {n} characters (policy {self.policy.rule_id}).",
                             "Write what you checked and why you decided this way.")

    def submit(self, s, did, p, body: SubmitIn):
        d = self._load(s, did)
        self._demo_block(s, d)
        state = effective_state(d)
        self._can_submit(p, d, state)
        rnd = self.round_of(self.events(s, did)) + 1
        self._event(s, d, p, "submit", rnd, state, "IN_REVIEW", comment=body.comment.strip())
        d.state = "IN_REVIEW"
        s.commit()

    def recall(self, s, did, p, body: ReasonIn):
        d = self._load(s, did)
        evs, state = self.events(s, did), effective_state(d)
        rnd = self.round_of(evs)
        self._can_recall(p, d, state, evs, rnd)
        self._event(s, d, p, "recall", rnd, state, "READY", comment=body.reason.strip())
        d.state = "READY"
        s.commit()

    def review(self, s, did, p, body: ReviewIn):
        d = self._load(s, did)
        self._demo_block(s, d)
        evs, state = self.events(s, did), effective_state(d)
        rnd = self.round_of(evs)
        self._can_review(p, d, state, evs, rnd)
        self._min_text(body.comment, self.policy.min_comment_length_count, "A review comment")
        to = "READY" if body.decision == "reject" else "IN_REVIEW"
        self._event(s, d, p, "review", rnd, state, to, decision=body.decision, comment=body.comment.strip())
        d.state = to
        s.commit()

    def waive(self, s, did, p, body: WaiverIn):
        d = self._load(s, did)
        self._demo_block(s, d)
        evs, state = self.events(s, did), effective_state(d)
        rnd = self.round_of(evs)
        blk, _ = self.blockers(s, d, evs, rnd)
        self._can_waive(p, d, state, evs, rnd, body.blocker, blk)
        self._min_text(body.reason, self.policy.min_waiver_reason_length_count, "A waiver reason")
        self._event(s, d, p, "waiver", rnd, state, state, comment=body.reason.strip(), data=self._waiver_data(s, d, body.blocker))
        s.commit()

    def approve(self, s, did, p, body: ApproveIn):
        d = self._load(s, did)
        self._demo_block(s, d)
        evs, state = self.events(s, did), effective_state(d)
        rnd = self.round_of(evs)
        blk, _ = self.blockers(s, d, evs, rnd)
        self._can_approve(p, d, state, evs, rnd, blk)
        n = len(self.round_events(evs, "approve", rnd)) + 1
        to = "APPROVED" if n >= self.policy.required_approvals_count else "IN_REVIEW"
        self._event(s, d, p, "approve", rnd, state, to, comment=body.comment.strip(),
                    data={"approval_no": n, "required_approvals_count": self.policy.required_approvals_count})
        d.state = to
        s.commit()

    def withdraw(self, s, did, p, body: ReasonIn):
        d = self._load(s, did)
        state = effective_state(d)
        self._can_withdraw(p, d, state)
        self._min_text(body.reason, self.policy.min_comment_length_count, "A withdrawal reason")
        self._event(s, d, p, "withdraw", self.round_of(self.events(s, did)), state, "WITHDRAWN", comment=body.reason.strip())
        d.state = "WITHDRAWN"
        s.commit()

    def release(self, s, did, p):
        from .storage import get_store
        d = self._load(s, did)
        self._demo_block(s, d)
        evs, state = self.events(s, did), effective_state(d)
        rnd = self.round_of(evs)
        blk, notes = self.blockers(s, d, evs, rnd)
        self._can_release(s, p, d, state, evs, rnd, blk)
        if s.query(ReleaseRecord).filter(ReleaseRecord.design_id == d.id).first():
            raise http_error(409, "ALREADY_RELEASED", f"design v{d.number} already has a release record.", "")
        pkg = self.st.state_dir / "designs" / str(d.id) / "package"
        if not (pkg / "manifest.json").exists():
            get_store().sync_down(f"designs/{d.id}", pkg.parent)
        if self.refresh is not None and (pkg / "manifest.json").exists():
            try:                                                # same balance / production sections as a normal download
                self.refresh(s, d)
            except HTTPException as e:
                raise http_error(409, "PACKAGE_REFRESH_FAILED", f"the package of design v{d.number} could not be brought up to date: {e.detail}",
                                 "Fix the reported problem, then release again.")
            except Exception as e:                              # noqa: BLE001 - fail loudly, with the cause, never release half-updated files
                raise http_error(409, "PACKAGE_REFRESH_FAILED", f"the package of design v{d.number} could not be brought up to date: "
                                 f"{type(e).__name__}: {e}", "This is a bug; please report it. Nothing was released.")
        if not (pkg / "manifest.json").exists():
            raise http_error(409, "PACKAGE_MISSING", f"design v{d.number} has no manufacturing package on disk ({pkg}).",
                             "Generate a new version; the package is written at generation.")
        manifest = json.loads((pkg / "manifest.json").read_text())
        files = {q.relative_to(pkg).as_posix(): _sha(q) for q in sorted(pkg.rglob("*")) if q.is_file()}
        bad = sorted(k for k, v in (manifest.get("files") or {}).items() if files.get(k) != v)
        if bad:
            raise http_error(409, "PACKAGE_INTEGRITY_FAILED", f"{len(bad)} package file(s) differ from manifest.json: {', '.join(bad[:10])}.",
                             "The package changed after it was generated. Generate a new version and release that.")
        when = _now()
        up, proj = s.get(Upload, d.upload_id), s.get(Project, d.project_id)
        rs_d, _ = self._design_rules(d)
        prev = (s.query(Design).filter(Design.project_id == d.project_id, Design.upload_id == d.upload_id, Design.id != d.id,
                                       Design.state == "RELEASED").order_by(Design.number).all())
        f_all = d.findings or []
        users = {u.username: u.display_name for u in s.query(User).all()}
        person = lambda n: {"username": n, "display_name": users.get(n, n)}
        sub = self._submitter(evs, rnd)
        record = {
            "record_format": "dronecad.release_record/1",
            "warning": STANDING_WARNING,
            "design": {"id": d.id, "version": d.number, "project_id": d.project_id, "project_name": proj.name if proj else None,
                       "upload_id": d.upload_id, "source_file": up.filename if up else None, "source_sha256": up.sha256 if up else None,
                       "method": d.method, "kernel": d.kernel, "author": person(d.created_by), "created_at": _iso(d.created_at)},
            "ruleset_id": d.ruleset_id, "active_ruleset_id_at_release": self.rules.active.ruleset_id,
            "placeholder_rule_files": list(rs_d.placeholder_files),
            "release_policy": self.policy.model_dump(),
            "findings_summary": {k: sum(1 for x in f_all if x.get("status") == k) for k in ("PASS", "WARN", "FAIL")},
            "fail_findings": [{k: x.get(k) for k in ("check", "rule_id", "part_no", "message")} for x in f_all if x.get("status") == "FAIL"],
            "blocking_checks": [{k: b[k] for k in ("kind", "message", "waived")} for b in blk if b["kind"] not in ("missing_reviews", "missing_approvals")],
            "waivers": [{"blocker": e.data.get("blocker"), "reason": e.comment, "by": person(e.actor), "at": _iso(e.created_at), "data": e.data}
                        for e in self.round_events(evs, "waiver", rnd)],
            "submitted": {"by": person(sub.actor), "at": _iso(sub.created_at), "comment": sub.comment} if sub else None,
            "reviews": [{"by": person(e.actor), "decision": e.decision, "comment": e.comment, "at": _iso(e.created_at)}
                        for e in self.round_events(evs, "review", rnd)],
            "approvals": [{"by": person(e.actor), "comment": e.comment, "at": _iso(e.created_at)} for e in self.round_events(evs, "approve", rnd)],
            "released_by": person(p.username), "released_at": when.isoformat(), "review_round": rnd,
            "supersedes": [{"design_id": x.id, "version": x.number} for x in prev],
            "package": {"manifest_sha256": files.get("manifest.json"), "file_count": len(files), "files": files,
                        "manifest_verified": True},
            "notes": notes,
        }
        for key, fn in self.record_hooks:                       # harness / keep-out summaries; absent when the design has none, so old records are unchanged
            extra = fn(s, d)
            if extra is not None:
                record[key] = extra
        record_json = json.dumps(record, indent=1, sort_keys=True)
        record_sha = hashlib.sha256(record_json.encode()).hexdigest()
        rdir = self.release_dir(d.id)
        tmp = rdir.with_name(f"{d.id}.tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(pkg, tmp / "package")
        (tmp / "package" / "release_record.json").write_text(record_json)
        (tmp / "package" / "release_record.md").write_text(record_markdown(record, record_sha))
        zname = f"design-{d.id}-v{d.number}-RELEASED.zip"
        with zipfile.ZipFile(tmp / zname, "w", zipfile.ZIP_DEFLATED) as z:
            for q in sorted((tmp / "package").rglob("*")):
                if q.is_file():
                    z.write(q, q.relative_to(tmp / "package").as_posix())
        zsha = _sha(tmp / zname)
        try:
            s.add(ReleaseRecord(design_id=d.id, record=record, record_sha256=record_sha, zip_sha256=zsha))
            self._event(s, d, p, "release", rnd, state, "RELEASED",
                        data={"record_sha256": record_sha, "zip_sha256": zsha, "zip": zname, "supersedes": [x.id for x in prev]})
            d.state = "RELEASED"
            for x in prev:
                self._event(s, x, p, "supersede", self.round_of(self.events(s, x.id)), "RELEASED", "SUPERSEDED",
                            data={"superseded_by_design_id": d.id, "superseded_by_version": d.number})
                x.state = "SUPERSEDED"
            s.commit()
        except Exception:
            s.rollback()
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        shutil.rmtree(rdir, ignore_errors=True)
        tmp.rename(rdir)
        get_store().sync_up(rdir, f"releases/{d.id}")

    def release_now(self, s, did, p, body: ReleaseNowIn):
        """One person: submit (if READY), record the given waivers, approve and release, in one transaction (all or nothing)."""
        d = self._load(s, did)
        self._demo_block(s, d)
        if p is not None and (p.anonymous or p.source == "local_owner"):     # recorded name: 'Desktop owner', typed name, ...
            name = who(p, body.name)[0]
            p = replace(p, username=name, display_name=name)
        evs, state = self.events(s, did), effective_state(d)
        rnd = self.round_of(evs)
        in_round = state in ("IN_REVIEW", "APPROVED")
        self._can_release_now(s, p, d, state, self.blockers(s, d, evs, rnd if in_round else 0)[0])
        pol = self.policy
        try:
            if state == "READY":
                rnd += 1
                self._event(s, d, p, "submit", rnd, state, "IN_REVIEW", comment=body.comment.strip(), data={"one_person": True})
                d.state = state = "IN_REVIEW"
            for w in {w.blocker: w for w in body.waivers}.values():
                evs = self.events(s, did)
                blk, _ = self.blockers(s, d, evs, rnd)
                self._can_waive(p, d, state, evs, rnd, w.blocker, blk)
                self._min_text(w.reason, pol.min_waiver_reason_length_count, "A waiver reason")
                self._event(s, d, p, "waiver", rnd, state, state, comment=w.reason.strip(), data=self._waiver_data(s, d, w.blocker))
            if state == "IN_REVIEW":
                evs = self.events(s, did)
                blk, _ = self.blockers(s, d, evs, rnd)
                bad = self._unwaived(blk, skip=("missing_reviews", "missing_approvals"))
                if bad:
                    self._blocked(d, bad, "released")
                self._event(s, d, p, "approve", rnd, state, "APPROVED", comment=body.comment.strip(),
                            data={"approval_no": 1, "required_approvals_count": pol.required_approvals_count, "one_person": True})
                d.state = "APPROVED"
            s.flush()
            self.release(s, did, p)
        except Exception:
            s.rollback()
            raise

    def released_zip(self, d: Design) -> Path | None:
        from .storage import get_store
        rdir = self.release_dir(d.id)
        if not rdir.exists():
            get_store().sync_down(f"releases/{d.id}", rdir)
        zs = sorted(rdir.glob("*-RELEASED.zip")) if rdir.exists() else []
        return zs[0] if zs else None


def _event_dict(e: ReleaseEvent | None) -> dict | None:
    if e is None:
        return None
    return {"id": e.id, "round": e.round, "kind": e.kind, "actor": e.actor, "decision": e.decision, "comment": e.comment,
            "data": e.data, "from_state": e.from_state, "to_state": e.to_state, "at": _iso(e.created_at)}


def record_markdown(r: dict, record_sha: str) -> str:
    d = r["design"]
    who = lambda x: f"{x['display_name']} ({x['username']})" if x else "-"
    L = [f"# Release record - {d['project_name']} design v{d['version']}", "",
         f"> **{r['warning']}**", "",
         "| | |", "|---|---|",
         f"| Design | id {d['id']}, version {d['version']}, method {d['method']} |",
         f"| Source file | {d['source_file']} (sha256 `{d['source_sha256']}`) |",
         f"| Author | {who(d['author'])}, {d['created_at']} |",
         f"| Rule set | `{r['ruleset_id']}` (active at release: `{r['active_ruleset_id_at_release']}`) |",
         f"| Placeholder rule files | {', '.join(r['placeholder_rule_files']) or 'none'} |",
         f"| Findings PASS / WARN / FAIL | {r['findings_summary']['PASS']} / {r['findings_summary']['WARN']} / {r['findings_summary']['FAIL']} |",
         f"| Released by | {who(r['released_by'])}, {r['released_at']} |",
         f"| Supersedes | {', '.join('v%s (id %s)' % (x['version'], x['design_id']) for x in r['supersedes']) or 'none'} |",
         f"| Record sha256 | `{record_sha}` (of release_record.json) |", "",
         "## Sign-off", ""]
    if r["submitted"]:
        L.append(f"- Submitted for review by {who(r['submitted']['by'])} at {r['submitted']['at']}" + (f": {r['submitted']['comment']}" if r['submitted']['comment'] else ""))
    for x in r["reviews"]:
        L.append(f"- Review **{x['decision']}** by {who(x['by'])} at {x['at']}: {x['comment']}")
    for x in r["approvals"]:
        L.append(f"- Release approval by {who(x['by'])} at {x['at']}" + (f": {x['comment']}" if x["comment"] else ""))
    L += ["", "## Waivers", ""]
    L += [f"- **{w['blocker']}** waived by {who(w['by'])} at {w['at']}: {w['reason']}" for w in r["waivers"]] or ["- none"]
    for key, title in (("harness", "Wiring harness (planning, rule checks and estimates only)"), ("keepout", "Antenna / GPS keep-out (geometry only, no RF analysis)")):
        x = r.get(key)
        if x is not None:
            L += ["", f"## {title}", ""]
            if x.get("error"):
                L.append(f"- Not computed: {x['error'].get('code')}: {x['error'].get('message')}")
            else:
                L += [f"- {k}: {v}" for k, v in sorted(x.items()) if k not in ("error", "updated", "note")]
                if x.get("updated"):
                    L.append(f"- last entered by {x['updated'].get('by')} at {x['updated'].get('at')}")
                L.append(f"- {x.get('note', '')}")
    if r["fail_findings"]:
        L += ["", "## FAIL findings (released under waiver)", ""] + [f"- {x['check']} {x['rule_id'] or ''} {x['part_no'] or ''}: {x['message']}" for x in r["fail_findings"]]
    L += ["", "## Package files (sha256)", "",
          "Documents inside the package were generated before sign-off and still carry their DRAFT label; this record is what makes "
          "this exact set of files released.", "", "| File | sha256 |", "|---|---|"]
    L += [f"| {k} | `{v}` |" for k, v in sorted(r["package"]["files"].items())]
    L += ["", r["warning"], ""]
    return "\n".join(L)


def install_release(app, settings, sm, rules, runner) -> ReleaseService:
    svc = ReleaseService(settings, sm, rules, runner)
    router = APIRouter()

    def refresh_via_export(s, d):
        """Run the package refresh of GET /api/designs/{did}/export (balance and production sections) so the released files are
        exactly what a download would contain. Looked up at call time: that route is declared after this one."""
        for r in app.routes:
            if getattr(r, "path", "") == "/api/designs/{did}/export" and "GET" in getattr(r, "methods", ()):
                r.endpoint(did=d.id, s=s)
                return
    svc.refresh = refresh_via_export

    def db():
        with sm() as s:
            yield s

    def act(fn, did, request, body=None):
        with sm() as s:
            p = current(request)
            fn(s, did, p, body) if body is not None else fn(s, did, p)
            s.expire_all()
            return svc.status(s, s.get(Design, did), p)

    @router.get("/api/designs/{did}/release")
    def release_status(did: int, request: Request, s=Depends(db)):
        s.expire_all()
        return svc.status(s, svc._load(s, did), current(request))

    @router.post("/api/designs/{did}/release/submit")
    def submit(did: int, body: SubmitIn, request: Request):
        return act(svc.submit, did, request, body)

    @router.post("/api/designs/{did}/release/recall")
    def recall(did: int, body: ReasonIn, request: Request):
        return act(svc.recall, did, request, body)

    @router.post("/api/designs/{did}/release/review")
    def review(did: int, body: ReviewIn, request: Request):
        return act(svc.review, did, request, body)

    @router.post("/api/designs/{did}/release/waivers")
    def waive(did: int, body: WaiverIn, request: Request):
        return act(svc.waive, did, request, body)

    @router.post("/api/designs/{did}/release/approve")
    def approve(did: int, body: ApproveIn, request: Request):
        return act(svc.approve, did, request, body)

    @router.post("/api/designs/{did}/release/release")
    def release(did: int, request: Request):
        return act(svc.release, did, request)

    @router.post("/api/designs/{did}/release/now")
    def release_now(did: int, body: ReleaseNowIn, request: Request):
        return act(svc.release_now, did, request, body)

    @router.post("/api/designs/{did}/release/withdraw")
    def withdraw(did: int, body: ReasonIn, request: Request):
        return act(svc.withdraw, did, request, body)

    @router.get("/api/designs/{did}/release/record")
    def record(did: int, s=Depends(db)):
        rec = s.query(ReleaseRecord).filter(ReleaseRecord.design_id == did).first()
        if not rec:
            raise http_error(404, "NO_RELEASE_RECORD", f"design {did} has not been released.", "")
        return {"record": rec.record, "record_sha256": rec.record_sha256, "zip_sha256": rec.zip_sha256}

    @router.get("/api/designs/{did}/release/record.md")
    def record_md(did: int, s=Depends(db)):
        rec = s.query(ReleaseRecord).filter(ReleaseRecord.design_id == did).first()
        if not rec:
            raise http_error(404, "NO_RELEASE_RECORD", f"design {did} has not been released.", "")
        return Response(record_markdown(rec.record, rec.record_sha256), media_type="text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="release_record_design-{did}.md"'})

    @router.post("/api/designs/{did}/new-version", status_code=201)
    def new_version(did: int, request: Request):
        """Copy a version's options (incl. point masses, components, control surfaces) into a new DRAFT version and regenerate.
        The way to change an approved or released version."""
        p = current(request)
        with sm() as s:
            old = svc._load(s, did)
            n = next_design_number(s, old.project_id)
            opts = {k: v for k, v in (old.options or {}).items() if k not in ("point_masses_log",)}
            d = Design(project_id=old.project_id, upload_id=old.upload_id, number=n, method=old.method,
                       created_by=(p.username if p and not p.anonymous else old.created_by), options={**opts, "previous_design_id": old.id})
            s.add(d)
            s.flush()
            audit.append(s, actor=p.username if p else "", actor_role=p.role if p else "", action="design.new_version", entity_type="design",
                         entity_id=d.id, to_state="DRAFT", detail={"from_design_id": old.id, "from_version": old.number,
                                                                   "from_state": effective_state(old), "version": n}, commit=False)
            s.commit()
            if svc.runner is not None:
                svc.runner.enqueue("generate", d.id)
            s.refresh(d)
            return {"id": d.id, "number": d.number, "status": d.status, "state": effective_state(d), "previous_design_id": old.id}

    @router.get("/api/release/inbox")
    def inbox(request: Request, s=Depends(db)):
        """Design versions waiting for review, approval or release, with what this person can do on each."""
        s.expire_all()
        p = current(request)
        out = []
        for d in s.query(Design).filter(Design.state.in_(("IN_REVIEW", "APPROVED"))).order_by(Design.id.desc()):
            st_ = svc.status(s, d, p)
            proj = s.get(Project, d.project_id)
            out.append({"design_id": d.id, "number": d.number, "project_id": d.project_id, "project_name": proj.name if proj else "",
                        "method": d.method, "state": st_["state"], "author": d.created_by, "submitted_by": st_["submitted_by"],
                        "submitted_at": st_["submitted_at"], "reviews": len([r for r in st_["reviews"] if r["decision"] == "approve"]),
                        "approvals": len(st_["approvals"]), "policy": {k: st_["policy"][k] for k in ("required_reviews_count", "required_approvals_count")},
                        "blocking": [b["kind"] for b in st_["blockers"] if not b["waived"]],
                        "you_can": [k for k in ("review", "approve", "release", "waive") if st_["actions"][k]["allowed"]]})
        return out

    app.include_router(router)
    app.state.release = svc
    return svc
