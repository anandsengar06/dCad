"""Hash-chained, append-only audit trail (who, when, what, from which state).

Each entry stores prev_hash (the hash of the entry before it; 64 zeros for the first) and
hash = sha256(canonical JSON of the entry's content fields + prev_hash). Changing, inserting or deleting any entry
breaks the chain at that point, which `verify_chain` reports with the sequence number.

CLI:  python -m dronecad.app.audit verify [--db DATABASE_URL]    (exit code 0 = intact, 1 = tampered)
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .accounts_db import AuditEntry

GENESIS = "0" * 64
_LOCK = threading.Lock()
SECRET_KEYS = ("password", "new_password", "old_password", "token", "secret", "password_hash")


def _scrub(detail: dict) -> dict:
    """Never write secrets into the audit trail, whatever a caller passes."""
    out = {}
    for k, v in (detail or {}).items():
        if any(s in k.lower() for s in SECRET_KEYS):
            continue
        out[k] = _scrub(v) if isinstance(v, dict) else v
    return out


def entry_hash(fields: dict) -> str:
    keys = ("seq", "ts", "actor", "actor_role", "action", "entity_type", "entity_id", "from_state", "to_state", "detail", "prev_hash")
    canon = json.dumps({k: fields[k] for k in keys}, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(canon.encode()).hexdigest()


def append(s, *, actor: str, action: str, actor_role: str = "", entity_type: str = "", entity_id="", from_state: str = "",
           to_state: str = "", detail: dict | None = None, commit: bool = True) -> AuditEntry:
    """Append one entry in session s. Serialised in-process; a concurrent writer in another process loses on the unique
    seq and the append is retried, so the chain never forks."""
    with _LOCK:
        for attempt in range(5):
            last = s.execute(select(AuditEntry).order_by(AuditEntry.seq.desc()).limit(1)).scalar_one_or_none()
            f = {"seq": (last.seq + 1) if last else 1, "ts": datetime.now(timezone.utc).isoformat(), "actor": actor or "",
                 "actor_role": actor_role or "", "action": action, "entity_type": entity_type or "", "entity_id": str(entity_id or ""),
                 "from_state": from_state or "", "to_state": to_state or "",
                 "detail": json.loads(json.dumps(_scrub(detail or {}), default=str)), "prev_hash": last.hash if last else GENESIS}
            e = AuditEntry(**f, hash=entry_hash(f))
            s.add(e)
            if not commit:
                s.flush()
                return e
            try:
                s.commit()
                return e
            except IntegrityError:
                s.rollback()
                if attempt == 4:
                    raise
    raise RuntimeError("unreachable")


def entry_dict(e: AuditEntry) -> dict:
    return {"seq": e.seq, "ts": e.ts, "actor": e.actor, "actor_role": e.actor_role, "action": e.action, "entity_type": e.entity_type,
            "entity_id": e.entity_id, "from_state": e.from_state, "to_state": e.to_state, "detail": e.detail,
            "prev_hash": e.prev_hash, "hash": e.hash}


def verify_chain(s) -> dict:
    """Recompute every hash and link. Returns {ok, entries, head_hash, problems: [{seq, code, message}]}."""
    problems, prev, expect_seq, n = [], GENESIS, 1, 0
    for e in s.execute(select(AuditEntry).order_by(AuditEntry.seq)).scalars():
        n += 1
        d = entry_dict(e)
        if e.seq != expect_seq:
            problems.append({"seq": e.seq, "code": "AUDIT_SEQ_GAP", "message": f"expected entry {expect_seq}, found {e.seq}: entries were deleted or inserted"})
        if e.prev_hash != prev:
            problems.append({"seq": e.seq, "code": "AUDIT_CHAIN_BROKEN", "message": f"entry {e.seq} does not link to the entry before it"})
        if entry_hash(d) != e.hash:
            problems.append({"seq": e.seq, "code": "AUDIT_HASH_MISMATCH", "message": f"entry {e.seq} was altered after it was written"})
        prev, expect_seq = e.hash, e.seq + 1
    return {"ok": not problems, "entries": n, "head_hash": prev if n else None, "problems": problems,
            "checked_at": datetime.now(timezone.utc).isoformat()}


def count(s) -> int:
    return s.execute(select(func.count(AuditEntry.id))).scalar_one()


def main(argv: list[str] | None = None) -> int:
    import argparse
    from .db import make_engine
    from .settings import Settings
    ap = argparse.ArgumentParser(prog="python -m dronecad.app.audit", description="Verify the DroneCAD audit hash chain.")
    ap.add_argument("command", choices=["verify"])
    ap.add_argument("--db", help="DATABASE_URL (default: from the environment / state dir)")
    a = ap.parse_args(argv)
    from sqlalchemy.orm import sessionmaker
    url = a.db or Settings.from_env().database_url
    with sessionmaker(make_engine(url))() as s:
        r = verify_chain(s)
    if r["ok"]:
        print(f"audit chain OK: {r['entries']} entries, head {r['head_hash']}")
        return 0
    print(f"AUDIT CHAIN BROKEN: {len(r['problems'])} problem(s) in {r['entries']} entries")
    for p in r["problems"]:
        print(f"  seq {p['seq']}: {p['code']}: {p['message']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
