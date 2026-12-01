"""Login, logout, me, first-run bootstrap, password change, user administration, roles, and the audit trail endpoints."""
from __future__ import annotations

import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from dronecad.rules.roles import roles_of
from dronecad.security.passwords import burn_time, hash_password, verify_password

from . import audit
from .access import COOKIE, Access, current, http_error
from .accounts_db import AuditEntry, LoginSession, User

USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
_BOOT_LOCK = threading.Lock()


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class BootstrapIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024)


class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=1024)


class UserPatch(BaseModel):
    display_name: Optional[str] = Field(None, min_length=1, max_length=100)
    role: Optional[str] = Field(None, min_length=1, max_length=40)
    disabled: Optional[bool] = None
    password: Optional[str] = Field(None, min_length=1, max_length=1024)     # admin reset; the user's sessions end


class PasswordIn(BaseModel):
    old_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


def _utc(t: datetime | None) -> datetime | None:
    return None if t is None else (t if t.tzinfo else t.replace(tzinfo=timezone.utc))


def user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role, "disabled": u.disabled,
            "local_owner": u.is_local_owner, "can_sign_in": bool(u.password_hash), "created_at": _utc(u.created_at).isoformat(),
            "created_by": u.created_by, "last_login_at": _utc(u.last_login_at).isoformat() if u.last_login_at else None,
            "locked_until": _utc(u.locked_until).isoformat() if u.locked_until and _utc(u.locked_until) > datetime.now(timezone.utc) else None}


def install_auth(app, access: Access):
    sm, rules, st = access.sm, access.rules, access.settings
    router = APIRouter()

    def db():
        with sm() as s:
            yield s

    def sec():
        return roles_of(rules.active)[0].login_security

    def check_password(pw: str, username: str):
        n = sec().min_password_length_count
        if len(pw) < n:
            raise http_error(422, "PASSWORD_TOO_SHORT", f"the password must be at least {n} characters (rule {sec().rule_id}).",
                             "Use a passphrase of several words.")
        if pw.strip().lower() == username.lower():
            raise http_error(422, "PASSWORD_WEAK", "the password must not be the user name.", "")

    def check_role(role: str):
        r = roles_of(rules.active)[0]
        if r.role(role) is None:
            raise http_error(422, "UNKNOWN_ROLE", f"role '{role}' is not defined.", f"Known roles: {', '.join(x.id for x in r.roles)} (roles.yaml).")

    def norm_username(u: str) -> str:
        u = u.strip().lower()
        if not USERNAME.match(u):
            raise http_error(422, "USERNAME_INVALID", f"'{u}' is not a valid user name.",
                             "2-64 characters: lower-case letters, digits, '.', '_' or '-', starting with a letter or digit.")
        return u

    def start_session(s, u: User, request: Request, action: str, status: int = 200) -> JSONResponse:
        ttl = sec().session_ttl_h * 3600
        sid = secrets.token_hex(16)
        s.add(LoginSession(id=sid, user_id=u.id, expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl)))
        u.failed_logins, u.locked_until, u.last_login_at = 0, None, datetime.now(timezone.utc)
        s.commit()
        audit.append(s, actor=u.username, actor_role=u.role, action=action, entity_type="user", entity_id=u.username,
                     detail={"session": sid[:8] + "...", "client": request.client.host if request.client else None})
        token = access.signer.sign({"sid": sid, "uid": u.id}, ttl)
        p = access.principal_for(u, "token", sid)
        r = JSONResponse({"token": token, "expires_in_s": int(ttl), "user": p.to_dict(), "mode": access.mode}, status_code=status)
        r.set_cookie(COOKIE, token, max_age=int(ttl), httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/")
        return r

    @router.get("/api/auth/me")
    def me(request: Request, s=Depends(db)):
        """Public: who am I, which mode is the server in, does it need its first account."""
        p = current(request)
        err = getattr(request.state, "auth_error", None)
        needs = access.mode == "on" and s.query(User).count() == 0
        r, src = roles_of(rules.active)
        return {"mode": access.mode, "authenticated": p is not None, "user": p.to_dict() if p else None,
                "needs_bootstrap": needs, "error": str(err.detail) if (err is not None and p is None) else None,
                "local_owner": access.owner_username, "roles_source": src,
                "roles": [{"id": x.id, "permissions": list(x.permissions), "description": x.description} for x in r.roles],
                "min_password_length": r.login_security.min_password_length_count,
                "message": ("No accounts exist yet. Create the first account: it becomes the administrator." if needs else
                            "Authentication is OFF (development/test mode): actions are not attributed to people and release "
                            "sign-off is unavailable." if access.mode == "off" else "")}

    @router.post("/api/auth/bootstrap", status_code=201)
    def bootstrap(body: BootstrapIn, request: Request):
        if access.mode != "on":
            raise http_error(409, "BOOTSTRAP_NOT_NEEDED", f"the server runs with DRONECAD_AUTH={access.mode}; there is no first-run account to create.",
                             "In desktop (local) mode you are the owner already; add other users on the Users page.")
        with _BOOT_LOCK, sm() as s:
            if s.query(User).count() > 0:
                raise http_error(409, "BOOTSTRAP_DONE", "the first account already exists.",
                                 "Sign in, or ask an administrator to create an account for you.")
            un = norm_username(body.username)
            check_password(body.password, un)
            u = User(username=un, display_name=body.display_name.strip(), role="admin", password_hash=hash_password(body.password),
                     created_by="first-run bootstrap", password_changed_at=datetime.now(timezone.utc))
            s.add(u)
            s.commit()
            audit.append(s, actor=un, actor_role="admin", action="user.bootstrap", entity_type="user", entity_id=un, to_state="active",
                         detail={"display_name": u.display_name, "role": "admin", "note": "first account becomes administrator"})
            return start_session(s, u, request, "login.ok", 201)

    @router.post("/api/auth/login")
    def login(body: LoginIn, request: Request):
        if access.mode == "off":
            raise http_error(409, "AUTH_OFF", "authentication is off on this server (DRONECAD_AUTH=off); there is nothing to sign in to.",
                             "Restart with DRONECAD_AUTH=on to use accounts.")
        L = sec()
        un = body.username.strip().lower()
        now = datetime.now(timezone.utc)
        with sm() as s:
            u = s.query(User).filter(User.username == un).first()
            if u is None or not u.password_hash:
                burn_time(body.password)
                audit.append(s, actor=un[:64], action="login.failed", entity_type="user", entity_id=un[:64],
                             detail={"reason": "unknown user" if u is None else "account has no password (desktop owner)"})
                raise http_error(401, "LOGIN_FAILED", "wrong user name or password.", "Check both and try again.")
            lu = _utc(u.locked_until)
            if lu and lu > now:
                wait = int((lu - now).total_seconds()) + 1
                audit.append(s, actor=un, actor_role=u.role, action="login.locked", entity_type="user", entity_id=un, detail={"retry_after_s": wait})
                raise http_error(429, "ACCOUNT_LOCKED", f"too many failed sign-ins; try again in {wait} s.",
                                 "An administrator can reset the password on the Users page.")
            if not verify_password(body.password, u.password_hash):
                u.failed_logins = (u.failed_logins or 0) + 1
                extra = {}
                if u.failed_logins >= L.max_failed_logins_count:
                    lock = min(L.lockout_s * 2 ** (u.failed_logins - L.max_failed_logins_count), L.max_lockout_s)
                    u.locked_until = now + timedelta(seconds=lock)
                    extra = {"locked_for_s": lock}
                s.commit()
                audit.append(s, actor=un, actor_role=u.role, action="login.failed", entity_type="user", entity_id=un,
                             detail={"reason": "wrong password", "failed_in_a_row": u.failed_logins, **extra})
                if extra:
                    raise http_error(429, "ACCOUNT_LOCKED", f"too many failed sign-ins; the account is locked for {int(extra['locked_for_s'])} s.",
                                     "Wait, or ask an administrator to reset the password.")
                raise http_error(401, "LOGIN_FAILED", "wrong user name or password.", "Check both and try again.")
            if u.disabled:
                audit.append(s, actor=un, actor_role=u.role, action="login.refused", entity_type="user", entity_id=un, detail={"reason": "disabled"})
                raise http_error(403, "ACCOUNT_DISABLED", "this account is disabled.", "Ask an administrator to enable it.")
            return start_session(s, u, request, "login.ok")

    @router.post("/api/auth/logout")
    def logout(request: Request):
        p = current(request)
        r = JSONResponse({"ok": True, "mode": access.mode})
        r.delete_cookie(COOKIE, path="/")
        if p is not None and p.session_id:
            with sm() as s:
                sess = s.get(LoginSession, p.session_id)
                if sess and not sess.revoked:
                    sess.revoked = True
                    s.commit()
                    audit.append(s, actor=p.username, actor_role=p.role, action="logout", entity_type="user", entity_id=p.username)
        return r

    @router.post("/api/auth/password")
    def change_password(body: PasswordIn, request: Request):
        p = current(request)
        if p is None or p.user_id is None:
            raise http_error(401, "AUTH_REQUIRED", "sign in to change your password.", "")
        with sm() as s:
            u = s.get(User, p.user_id)
            if u.is_local_owner and not u.password_hash:
                raise http_error(409, "NO_PASSWORD", "the desktop owner account has no password; it is trusted on this computer only.", "")
            if not verify_password(body.old_password, u.password_hash):
                audit.append(s, actor=u.username, actor_role=u.role, action="password.change_failed", entity_type="user", entity_id=u.username)
                raise http_error(403, "OLD_PASSWORD_WRONG", "the current password is not correct.", "")
            check_password(body.new_password, u.username)
            u.password_hash, u.password_changed_at = hash_password(body.new_password), datetime.now(timezone.utc)
            for sess in s.query(LoginSession).filter(LoginSession.user_id == u.id, LoginSession.revoked.is_(False)):
                if sess.id != p.session_id:
                    sess.revoked = True                            # other sessions end; this one stays signed in
            s.commit()
            audit.append(s, actor=u.username, actor_role=u.role, action="password.changed", entity_type="user", entity_id=u.username)
            return {"ok": True}

    @router.get("/api/users")
    def list_users(s=Depends(db)):
        return [user_dict(u) for u in s.query(User).order_by(User.id)]

    @router.post("/api/users", status_code=201)
    def create_user(body: UserIn, request: Request):
        p = current(request)
        un = norm_username(body.username)
        check_role(body.role)
        check_password(body.password, un)
        with sm() as s:
            if s.query(User).filter(User.username == un).first():
                raise http_error(409, "USERNAME_TAKEN", f"user name '{un}' is already used.", "Choose another user name.")
            u = User(username=un, display_name=body.display_name.strip(), role=body.role, password_hash=hash_password(body.password),
                     created_by=p.username if p else "", password_changed_at=datetime.now(timezone.utc))
            s.add(u)
            s.commit()
            audit.append(s, actor=p.username if p else "", actor_role=p.role if p else "", action="user.created", entity_type="user",
                         entity_id=un, to_state="active", detail={"display_name": u.display_name, "role": u.role})
            return user_dict(u)

    @router.patch("/api/users/{user_id}")
    def patch_user(user_id: int, body: UserPatch, request: Request):
        p = current(request)
        with sm() as s:
            u = s.get(User, user_id)
            if u is None:
                raise http_error(404, "USER_NOT_FOUND", f"user {user_id} not found.", "")
            changes, before = {}, "disabled" if u.disabled else "active"
            if body.role is not None and body.role != u.role:
                check_role(body.role)
                changes["role"] = {"from": u.role, "to": body.role}
            if body.disabled is not None and body.disabled != u.disabled:
                if p and p.user_id == u.id and body.disabled:
                    raise http_error(409, "CANNOT_DISABLE_SELF", "you cannot disable your own account.", "Another administrator can.")
                changes["disabled"] = {"from": u.disabled, "to": body.disabled}
            losing_admin = u.role == "admin" and not u.disabled and (("role" in changes) or body.disabled)
            if losing_admin and s.query(User).filter(User.role == "admin", User.disabled.is_(False), User.id != u.id).count() == 0:
                raise http_error(409, "LAST_ADMIN", "this is the last enabled administrator; the server would become unmanageable.",
                                 "Give another user the admin role first.")
            if body.display_name is not None and body.display_name.strip() != u.display_name:
                changes["display_name"] = {"from": u.display_name, "to": body.display_name.strip()}
                u.display_name = body.display_name.strip()
            if "role" in changes:
                u.role = body.role
            if "disabled" in changes:
                u.disabled = body.disabled
            if body.password is not None:
                check_password(body.password, u.username)
                u.password_hash, u.password_changed_at, u.failed_logins, u.locked_until = hash_password(body.password), datetime.now(timezone.utc), 0, None
                changes["password"] = "reset by administrator"
            if body.disabled or body.password is not None or "role" in changes:
                for sess in s.query(LoginSession).filter(LoginSession.user_id == u.id, LoginSession.revoked.is_(False)):
                    sess.revoked = True
            s.commit()
            if changes:
                audit.append(s, actor=p.username if p else "", actor_role=p.role if p else "", action="user.updated", entity_type="user",
                             entity_id=u.username, from_state=before, to_state="disabled" if u.disabled else "active",
                             detail={"changes": {k: v for k, v in changes.items()}})
            return user_dict(u)

    @router.get("/api/roles")
    def roles_ep():
        r, src = roles_of(rules.active)
        return {"source": src, "ruleset_id": rules.active.ruleset_id, "placeholder": r.meta.status == "PLACEHOLDER",
                "permissions": [x.model_dump() for x in r.permissions],
                "roles": [{"id": x.id, "rule_id": x.rule_id, "description": x.description, "permissions": list(x.permissions)} for x in r.roles],
                "release_policy": r.release_policy.model_dump(),
                "login_security": r.login_security.model_dump()}

    @router.get("/api/audit")
    def audit_list(limit: int = 200, before_seq: Optional[int] = None, entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                   actor: Optional[str] = None, s=Depends(db)):
        q = s.query(AuditEntry)
        if before_seq:
            q = q.filter(AuditEntry.seq < before_seq)
        if entity_type:
            q = q.filter(AuditEntry.entity_type == entity_type)
        if entity_id:
            q = q.filter(AuditEntry.entity_id == str(entity_id))
        if actor:
            q = q.filter(AuditEntry.actor == actor)
        rows = q.order_by(AuditEntry.seq.desc()).limit(max(1, min(limit, 1000))).all()
        return {"entries": [audit.entry_dict(e) for e in rows], "total": audit.count(s)}

    @router.get("/api/audit/verify")
    def audit_verify(s=Depends(db)):
        return audit.verify_chain(s)

    app.include_router(router)
