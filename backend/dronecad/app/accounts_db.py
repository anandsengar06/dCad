"""Tables for identity, the release workflow and the hash-chained audit trail. Registered on the shared metadata of
db.Base, so make_sessionmaker() creates them (import this module before calling it)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)       # lower-case login name; what audit entries record
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(40))
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)   # None = cannot log in with a password (desktop owner)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    is_local_owner: Mapped[bool] = mapped_column(Boolean, default=False)            # the desktop single-user account
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginSession(Base):
    __tablename__ = "login_sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)                     # random session id carried in the signed token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditEntry(Base):
    """Append-only, hash-chained: hash = sha256(canonical entry incl. prev_hash). The API offers no update or delete;
    on SQLite and PostgreSQL database triggers also refuse UPDATE/DELETE."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    ts: Mapped[str] = mapped_column(String(40))                                      # ISO-8601 UTC, stored as text so the hash is exact
    actor: Mapped[str] = mapped_column(String(64))
    actor_role: Mapped[str] = mapped_column(String(40), default="")
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str] = mapped_column(String(30), default="")
    entity_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    from_state: Mapped[str] = mapped_column(String(30), default="")
    to_state: Mapped[str] = mapped_column(String(30), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class ReleaseEvent(Base):
    """One step of a design version's sign-off: submit, review, waiver, approval, release, recall, withdraw, supersede."""
    __tablename__ = "release_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"), index=True)
    round: Mapped[int] = mapped_column(Integer, default=0)                          # review round; bumps on every submit
    kind: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(20), default="")                   # review: approve | reject
    comment: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    from_state: Mapped[str] = mapped_column(String(30), default="")
    to_state: Mapped[str] = mapped_column(String(30), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ReleaseRecord(Base):
    """Immutable release record of a design version (the JSON is also written into the released package)."""
    __tablename__ = "release_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"), unique=True, index=True)
    record: Mapped[dict] = mapped_column(JSON)
    record_sha256: Mapped[str] = mapped_column(String(64))
    zip_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def install_append_only_triggers(engine) -> None:
    """Refuse UPDATE/DELETE on audit_log and release_records at the database level (SQLite, PostgreSQL). Idempotent."""
    from sqlalchemy import text
    name = engine.dialect.name
    with engine.begin() as c:
        for table in ("audit_log", "release_records"):
            if name == "sqlite":
                for op in ("UPDATE", "DELETE"):
                    c.execute(text(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} BEFORE {op} ON {table} "
                                   f"BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY: {table} rows cannot be changed or deleted'); END;"))
            elif name == "postgresql":
                c.execute(text("CREATE OR REPLACE FUNCTION dronecad_append_only() RETURNS trigger AS $$ BEGIN "
                               "RAISE EXCEPTION 'APPEND_ONLY: % rows cannot be changed or deleted', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"))
                c.execute(text(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}"))
                c.execute(text(f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                               "FOR EACH ROW EXECUTE FUNCTION dronecad_append_only()"))
