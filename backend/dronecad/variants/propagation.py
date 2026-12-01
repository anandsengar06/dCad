"""Shared inputs of a variant set, drift detection (VAR-SYNC-001) and the propagation plan / record. Pure functions.

Shared inputs are the design options every variant of a set takes from the same base: components, control_surfaces,
quick_release, default_retention, point_masses (the list in variants.yaml propagation.shared_inputs). The planform is shared
by construction (every variant is generated from the same confirmed upload, which is never modified).

A change to a shared input is PROPAGATED as a new design version of every variant (point masses only: stored on the current
version, as PUT /api/designs/{id}/point-masses does), unless the variant is explicitly DIVERGED for that input; diverged,
frozen (approved / released) and unchanged variants are listed with the reason. Every propagation and every diverge / rejoin
is an entry of the set's append-only propagation record.
"""
from __future__ import annotations

import hashlib
import json

from . import finding

DEFAULTS = {"components": [], "control_surfaces": [], "quick_release": False, "default_retention": "screws", "point_masses": []}
FROZEN_NEW_VERSION = ("APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN")          # /components & /control-surfaces are refused
FROZEN_POINT_MASSES = ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN")   # PUT /point-masses is refused


def canonical(v) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha(v) -> str:
    return hashlib.sha256(canonical(v).encode()).hexdigest()


def shared_inputs(options: dict | None, fields) -> dict:
    o = options or {}
    out = {}
    for f in fields:
        v = o.get(f)
        if v is None:
            v = DEFAULTS[f]
        if f == "quick_release":
            v = bool(v)
        out[f] = json.loads(canonical(v))          # deep copy, canonical key order
    return out


def diff(a: dict, b: dict, fields) -> list[str]:
    return [f for f in fields if canonical(a.get(f, DEFAULTS[f])) != canonical(b.get(f, DEFAULTS[f]))]


def blocked_fields(v: dict, fields) -> list[str]:
    """Fields a diverged variant does not take from the set (all of them when no field list was given)."""
    if not v.get("diverged"):
        return []
    df = v.get("diverged_fields") or []
    return [f for f in fields if not df or f in df]


def plan_actions(new_values: dict, fields: list[str], variants: list[dict]) -> list[dict]:
    """What a propagation of `new_values` (for `fields`) does to each variant.
    variants: [{key, design_id, state, status, inputs, diverged, diverged_fields}] (state = effective release state)."""
    out = []
    for v in variants:
        blocked = blocked_fields(v, fields)
        free = [f for f in fields if f not in blocked]
        changed = diff(v.get("inputs") or {}, new_values, free)
        row = {"variant": v["key"], "design_id": v.get("design_id"), "fields": changed, "skipped_fields": blocked}
        if v.get("design_id") is None:
            row.update(action="skip_no_design", reason="the variant has no design yet", fields=[])
        elif not changed:
            row.update(action="skip_diverged" if blocked and not free else "unchanged",
                       reason=(f"diverged for {', '.join(blocked)}" if blocked else "already uses these values"))
        elif changed == ["point_masses"]:
            if v.get("state") in FROZEN_POINT_MASSES:
                row.update(action="skip_frozen", reason=f"design is {v.get('state')}; point masses are locked",
                           hint="Create a new version (POST /api/designs/{id}/new-version) and propagate again.")
            else:
                row.update(action="point_masses", reason="point masses stored on the current version (no geometry change, no new version)")
        else:
            if v.get("state") in FROZEN_NEW_VERSION:
                row.update(action="skip_frozen", reason=f"design is {v.get('state')}; it cannot be edited",
                           hint="Create a new version (POST /api/designs/{id}/new-version) and propagate again.")
            else:
                row.update(action="new_version", reason="a new design version is generated with the propagated inputs")
        if blocked and row["action"] in ("new_version", "point_masses", "unchanged"):
            row["reason"] += f"; kept diverged: {', '.join(blocked)}"
        out.append(row)
    return out


def drift_findings(set_values: dict, fields: list[str], variants: list[dict], rule) -> list[dict]:
    """One finding per variant: in sync (PASS), drifted from the set's shared inputs (severity_on_drift), or explicitly diverged."""
    out = []
    for v in variants:
        if v.get("design_id") is None:
            continue
        blocked = blocked_fields(v, fields)
        changed = diff(v.get("inputs") or {}, set_values, fields)
        drift = [f for f in changed if f not in blocked]
        div = [f for f in changed if f in blocked]
        if drift:
            out.append(finding("variant.sync", rule.severity_on_drift,
                               f"'{v['key']}' (design {v['design_id']}) differs from the set's shared inputs in: {', '.join(drift)}. "
                               "Variants would no longer be built from the same inputs.", rule, variant=v["key"],
                               fix="Propagate the change to every variant (POST /api/variant-sets/{id}/propagate) or mark this "
                                   "variant as diverged with a reason.", details={"fields": drift}))
        elif div:
            out.append(finding("variant.sync", "PASS", f"'{v['key']}' is explicitly DIVERGED for {', '.join(div)} "
                                                       f"(by {v.get('diverged_by') or '?'}: {v.get('diverge_reason') or 'no reason'}).",
                               rule, variant=v["key"], details={"diverged_fields": div}))
        else:
            out.append(finding("variant.sync", "PASS", f"'{v['key']}' uses the set's shared inputs.", rule, variant=v["key"]))
    return out


def record_entry(seq: int, event: str, at: str, by: str, *, fields=(), source: str = "", values=None, note: str = "",
                 results=(), variant: str | None = None) -> dict:
    """One append-only propagation-record entry. values are summarised by their sha256 (the values themselves are on the designs)."""
    e = {"seq": seq, "event": event, "at": at, "by": by, "fields": list(fields), "source": source, "note": note,
         "values_sha256": None if values is None else sha(values), "results": [dict(r) for r in results]}
    if variant is not None:
        e["variant"] = variant
    return e


def record_markdown(record: list[dict]) -> str:
    lines = ["| # | When (UTC) | By | Event | Fields | Source | Result |", "|---|---|---|---|---|---|---|"]
    for e in record:
        res = "; ".join(f"{r['variant']}: {r['action']}" + (f" -> design {r['new_design_id']}" if r.get("new_design_id") else "")
                        for r in e.get("results") or [])
        if e["event"] in ("diverge", "rejoin"):
            res = f"{e.get('variant')}: {e['event']}" + (f" ({e['note']})" if e.get("note") else "")
        lines.append(f"| {e['seq']} | {e['at']} | {e['by']} | {e['event']} | {', '.join(e['fields']) or '-'} | {e.get('source') or '-'} | {res or '-'} |")
    return "\n".join(lines) + "\n"
