"""Auto-assign of released library materials to assembly bodies (rules MAT-AUTO-001 / MAT-AUTO-002).

Pure functions, no I/O, no database, no randomness: the same bodies, the same mapping rules and the same released library give the same
suggestion and the same input hash. Nothing is ever invented: only RELEASED library materials are candidates (rule-file and unreleased /
revoked entries never are), a body with no mapping or no candidate is left as it is with a reason and a hint, and the result is a
SUGGESTION that a person previews and confirms (app/materials_service.py).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Optional

MAPPING_RULE = "MAT-AUTO-001"
UNMATCHED_RULE = "MAT-AUTO-002"
STATUSES = ("will_assign", "keep_manual", "no_match", "ambiguous", "excluded", "unchanged")
RELEASE_HINT = "import and release one on the Materials page"


@dataclass(frozen=True)
class Candidate:
    """A released library material, reduced to what the mapping looks at."""
    id: str
    name: str
    family: str
    processes: tuple[str, ...] = ()
    fingerprint: str = ""


@dataclass
class Suggestion:
    status: str                                   # will_assign | no_match | ambiguous
    material_id: Optional[str] = None
    material_name: Optional[str] = None
    rule_id: Optional[str] = None
    reason: str = ""
    hint: str = ""
    mapping_index: Optional[int] = None
    candidates: list[str] = field(default_factory=list)


def find_mapping(mappings, role: Optional[str], process_family: Optional[str]) -> Optional[int]:
    """Index of the FIRST mapping (file order) that matches: a mapping with role and process_family needs both, one with a single
    selector needs that one. None when nothing matches."""
    for i, m in enumerate(mappings):
        if m.role is not None and m.role != role:
            continue
        if m.process_family is not None and m.process_family != process_family:
            continue
        return i
    return None


def eligible(m, c: Candidate) -> bool:
    if c.family not in m.accepts_families:
        return False
    return not m.requires_processes_any or bool(set(c.processes) & set(m.requires_processes_any))


def _what(m) -> str:
    parts = []
    if m.process_family:
        parts.append(f"process family {m.process_family}")
    if m.role:
        parts.append(f"role {m.role}")
    return " and ".join(parts)


def _needs(m) -> str:
    s = f"family {'/'.join(m.accepts_families)}"
    if m.requires_processes_any:
        s += f" with process {'/'.join(m.requires_processes_any)}"
    return s


def suggest(auto_assign, auto_unmatched, role: Optional[str], process_family: Optional[str], library: list[Candidate]) -> Suggestion:
    """The suggestion for one body. `library` = the released library materials only (the caller filters)."""
    mappings = auto_assign.mappings
    k = find_mapping(mappings, role, process_family)
    if k is None:
        what = f"process family {process_family}" if process_family else f"role {role}"
        return Suggestion("no_match", rule_id=UNMATCHED_RULE, reason=f"{UNMATCHED_RULE}: no mapping in {MAPPING_RULE} for {what}"
                          + (f" (role {role})" if process_family and role else "") + ".",
                          hint="Assign this body by hand, or ask engineering to add a mapping for it to material_import.yaml (rule change).")
    m = mappings[k]
    cands = sorted((c for c in library if eligible(m, c)), key=lambda c: c.id)
    if not cands:
        return Suggestion("no_match", rule_id=UNMATCHED_RULE, mapping_index=k,
                          reason=f"{UNMATCHED_RULE}: no released library material for {_what(m)} (needs {_needs(m)}).",
                          hint=f"No released material for {_what(m)}: {RELEASE_HINT}.")
    ids = [c.id for c in cands]
    by_id = {c.id: c for c in cands}
    for pid in m.preferred_ids:
        if pid in by_id:
            c = by_id[pid]
            why = "the only candidate" if len(cands) == 1 else f"first preferred of {len(cands)} candidates ({', '.join(ids)})"
            return Suggestion("will_assign", c.id, c.name, MAPPING_RULE, f"{MAPPING_RULE} mapping {k + 1} ({_what(m)}): {c.id} is {why}.", mapping_index=k, candidates=ids)
    if len(cands) == 1:
        c = cands[0]
        return Suggestion("will_assign", c.id, c.name, MAPPING_RULE, f"{MAPPING_RULE} mapping {k + 1} ({_what(m)}): {c.id} is the only released candidate ({_needs(m)}).",
                          mapping_index=k, candidates=ids)
    if auto_unmatched.ambiguous_policy == "lowest_id":
        c = cands[0]
        return Suggestion("will_assign", c.id, c.name, MAPPING_RULE,
                          f"{MAPPING_RULE} mapping {k + 1} ({_what(m)}): {len(cands)} released candidates ({', '.join(ids)}), none preferred: "
                          f"lowest id {c.id} chosen ({UNMATCHED_RULE} ambiguous_policy lowest_id).", mapping_index=k, candidates=ids)
    return Suggestion("ambiguous", rule_id=UNMATCHED_RULE, mapping_index=k, candidates=ids,
                      reason=f"{UNMATCHED_RULE}: {len(cands)} released candidates for {_what(m)} ({', '.join(ids)}) and none is preferred; policy leave_unassigned.",
                      hint=f"Assign one of them by hand, or put one first in preferred_ids of {MAPPING_RULE} mapping {k + 1} (rule change).")


def input_hash(payload: Any) -> str:
    """Stable hash of everything a preview was computed from; the apply step recomputes and refuses a different one."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()[:32]
