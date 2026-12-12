"""Who is calling, and may they? Server-side enforcement for every /api endpoint.

* `AccessMiddleware` (ASGI) resolves the caller once per request: a signed session token (Authorization: Bearer, or the
  HttpOnly cookie set at login), the desktop owner (DRONECAD_AUTH=local, loopback only, no token), or an anonymous
  caller with every permission (DRONECAD_AUTH=off: development and tests only). When the caller is a named user it
  overwrites the identity fields of JSON bodies (created_by, confirmed_by, updated_by) with the user name, so audit
  entries and the separation-of-duties checks cannot be spoofed by the client. Every state-changing request that
  succeeds (or is refused) is appended to the hash-chained audit trail.
* `guard` (a dependency on every route) maps the route to the permission it needs (ROUTE_PERMISSIONS, with prefix
  fallbacks so a new endpoint is never left open), answers 401/403 with the missing permission named, and returns 409
  for edits of a frozen (approved / released) design version.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import anyio
from fastapi import HTTPException, Request

from dronecad.rules.roles import ALL_PERMISSIONS, roles_of

PUBLIC = "public"
COOKIE = "dronecad_session"
SAFE = {"GET", "HEAD", "OPTIONS"}
IDENTITY_FIELDS = ("created_by", "confirmed_by", "updated_by")
LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "localhost", "testclient"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]", "testserver"}

# (method, route template) -> permission. GET routes default to 'view'; the export-type downloads need 'export'.
ROUTE_PERMISSIONS: dict[tuple[str, str], str] = {
    ("GET", "/api/health"): PUBLIC,
    ("GET", "/api/auth/me"): PUBLIC,
    ("POST", "/api/auth/login"): PUBLIC,
    ("POST", "/api/auth/logout"): PUBLIC,
    ("POST", "/api/auth/bootstrap"): PUBLIC,
    ("POST", "/api/auth/password"): "view",                       # any signed-in user changes their own password
    ("GET", "/api/users"): "manage_users",
    ("POST", "/api/users"): "manage_users",
    ("PATCH", "/api/users/{user_id}"): "manage_users",
    ("POST", "/api/rules/preview"): "edit_rules",
    ("PUT", "/api/rules/values/processes"): "edit_rules",          # "Processes we use" on the Rule values page: same permission as entering values (a view setting; audited)
    ("DELETE", "/api/projects/{pid}"): "trash",                   # move to trash (soft delete; docs/TRASH.md)
    ("DELETE", "/api/uploads/{uid}"): "trash",
    ("DELETE", "/api/designs/{did}"): "trash",
    ("POST", "/api/trash/{batch}/restore"): "trash",
    ("DELETE", "/api/trash/{batch}"): "purge",                    # delete forever (only items that were never released)
    ("DELETE", "/api/trash"): "purge",
    ("POST", "/api/demo-project"): "generate_design",             # build the demo project (also needs upload + edit_point_masses: checked by the handler)
    ("POST", "/api/demo-project/reset"): "generate_design",       # trash the demo + rebuild (the trash step needs 'trash': checked by the real DELETE route)
    ("POST", "/api/projects"): "upload",
    ("PATCH", "/api/projects/{pid}"): "upload",
    ("POST", "/api/projects/{pid}/uploads"): "upload",
    ("POST", "/api/uploads/{uid}/confirm"): "upload",
    ("PUT", "/api/uploads/{uid}/orientation"): "upload",          # same permission as confirming geometry
    ("DELETE", "/api/uploads/{uid}/orientation"): "upload",
    ("PUT", "/api/parts/{part_no}/material"): "upload",
    ("POST", "/api/materials/{mid}/release"): "release_materials",       # engineer: verify an imported material and release it for use
    ("POST", "/api/materials/{mid}/revoke"): "release_materials",
    ("POST", "/api/uploads/{uid}/designs"): "generate_design",
    ("POST", "/api/designs/{did}/components"): "generate_design",
    ("POST", "/api/designs/{did}/control-surfaces"): "generate_design",
    ("POST", "/api/designs/{did}/new-version"): "generate_design",
    ("POST", "/api/designs/{did}/fixes/apply"): "generate_design",          # make a corrected copy (new version) with chosen fixes
    ("POST", "/api/designs/{did}/wingtip"): "generate_design",              # choose a wingtip: a NEW design version (winglet_service.py)
    ("POST", "/api/designs/{did}/wingtip/step"): "generate_design",         # own winglet STEP: checked, then a NEW design version
    ("PUT", "/api/designs/{did}/point-masses"): "edit_point_masses",
    ("PUT", "/api/designs/{did}/harness"): "edit_point_masses",                  # harness / keep-out inputs are design inputs like point masses (no new permission)
    ("POST", "/api/designs/{did}/harness/pinouts/import"): "edit_point_masses",
    ("PUT", "/api/designs/{did}/keepout"): "edit_point_masses",
    ("GET", "/api/designs/{did}/harness/export"): "export",
    ("GET", "/api/designs/{did}/keepout/export"): "export",
    ("POST", "/api/designs/{did}/release/submit"): "generate_design",
    ("POST", "/api/designs/{did}/release/recall"): "generate_design",
    ("POST", "/api/designs/{did}/release/review"): "review",
    ("POST", "/api/designs/{did}/release/waivers"): "approve_release",
    ("POST", "/api/designs/{did}/release/approve"): "approve_release",
    ("POST", "/api/designs/{did}/release/release"): "approve_release",
    ("POST", "/api/designs/{did}/release/withdraw"): "approve_release",
    ("POST", "/api/designs/{did}/release/now"): "approve_release",        # one person: submit + waivers + approve + release
    ("POST", "/api/designs/{did}/shop-floor/ticks"): "view",       # shop-floor checklist: production staff tick steps; never changes the design (append-only ticks)
    ("GET", "/api/board"): "view",                                 # batch status board: read-only (CSV export included; it changes nothing)
    ("POST", "/api/designs/{did}/bay/check"): "view",              # read-only sizing / fit check (nothing is stored)
    ("POST", "/api/designs/{did}/bay-sets"): "generate_design",    # printable bay / canopy / fit-check set (baygen_service.py); a NEW part set, the design is not changed
    ("POST", "/api/bay-sets/{sid}/point-masses"): "edit_point_masses",   # adds the set's masses to the design on an explicit action only
    ("POST", "/api/bay-sets/{sid}/fitcheck/waivers"): "approve_release",   # waiver of a missing fit-check PASS (also needs a role in FIT-REC-001 waiver_roles)
    ("GET", "/api/bay-sets/{sid}/download"): "export",
    ("POST", "/api/uploads/{uid}/bay/check"): "view",
    ("POST", "/api/designs/{did}/mounts/check"): "view",           # read-only rule check (nothing is stored)
    ("POST", "/api/uploads/{uid}/mounts/check"): "view",
    ("PUT", "/api/designs/{did}/mounts"): "edit_point_masses",      # applies derived mass points: same permission and freeze rule as point masses
    ("DELETE", "/api/designs/{did}/mounts"): "edit_point_masses",
    ("GET", "/api/designs/{did}/mounts/export"): "export",
    ("POST", "/api/designs/{did}/recovery/check"): "view",
    ("POST", "/api/uploads/{uid}/recovery/check"): "view",
    ("PUT", "/api/designs/{did}/recovery"): "edit_point_masses",
    ("DELETE", "/api/designs/{did}/recovery"): "edit_point_masses",
    ("GET", "/api/designs/{did}/recovery/export"): "export",
    ("POST", "/api/remaining/linkage/check"): "view",             # read-only what-if calculators of the remaining-scope tools (nothing is stored)
    ("POST", "/api/remaining/living-hinge/check"): "view",
    ("POST", "/api/uploads/{uid}/mesh-guard/repair-preview"): "view",   # preview only: nothing is changed or stored
    ("GET", "/api/remaining/living-hinge/coupon"): "export",
    ("GET", "/api/designs/{did}/export"): "export",
    ("GET", "/api/sourcing/export"): "export",
    ("GET", "/api/designs/{did}/bom"): "view",
    ("GET", "/api/designs/{did}/release/record.md"): "export",
    ("GET", "/api/projects/{pid}/master-package"): "export",
    ("GET", "/api/projects/{pid}/vault/file"): "export",
    ("GET", "/api/uploads/{uid}/original"): "export",
}
# Fallbacks for routes not listed above (new endpoints): the most specific prefix wins. Unknown writes need an admin.
PREFIX_PERMISSIONS: list[tuple[str, str, str]] = [
    ("*", "/api/rules/", "edit_rules"),
    ("*", "/api/users", "manage_users"),
    ("*", "/api/change-requests", "generate_design"),       # change requests, comparison, carry-over confirmation (changereq_service.py)
    ("*", "/api/sourcing", "generate_design"),             # supplier directory writes (no separate purchasing permission yet)
    ("*", "/api/bay-sets", "generate_design"),             # fit-check record events, print record, attachments (baygen_service.py)
    ("*", "/api/designs/", "generate_design"),
    ("*", "/api/uploads/", "upload"),
    ("*", "/api/projects", "upload"),
    ("*", "/api/assembl", "upload"),
    ("*", "/api/materials", "upload"),
    ("*", "/api/parts/", "upload"),
    ("*", "/api/", "manage_users"),
]
# Routes whose handlers write their own (richer) audit entries.
SELF_AUDITED = re.compile(r"^/api/(auth/|users|rules/values|designs/\{did\}/release/|designs/\{did\}/new-version|designs/\{did\}/change-requests|change-requests|materials/import|uploads/\{uid\}/materials|uploads/\{uid\}/orientation|uploads/\{uid\}/bodies/|uploads/\{uid\}/revision-match)")
# Routes that audit their own SUCCESS with a richer entry (a refused attempt still gets the generic 'refused' entry).
SELF_AUDITED_OK = {("DELETE", "/api/projects/{pid}"), ("DELETE", "/api/uploads/{uid}"), ("DELETE", "/api/designs/{did}"),
                   ("POST", "/api/trash/{batch}/restore"), ("DELETE", "/api/trash/{batch}"), ("DELETE", "/api/trash")}
SELF_AUDITED_OK |= {("POST", "/api/designs/{did}/bay-sets"), ("POST", "/api/bay-sets/{sid}/point-masses"), ("POST", "/api/bay-sets/{sid}/fitcheck/print"),
                    ("POST", "/api/bay-sets/{sid}/fitcheck/events"), ("POST", "/api/bay-sets/{sid}/fitcheck/waivers"), ("POST", "/api/bay-sets/{sid}/fitcheck/attachments")}
SELF_AUDITED_OK |= {("POST", "/api/designs/{did}/fixes/apply")}              # corrected copy: own audit entry with the fixes (fixit_service.py)
SELF_AUDITED_OK |= {("POST", "/api/designs/{did}/wingtip"), ("POST", "/api/designs/{did}/wingtip/step")}   # wingtip version: own audit entry (winglet_service.py)
# Edits refused once a design version is frozen: route -> states in which it is refused.
FROZEN_EDITS = {
    ("PUT", "/api/designs/{did}/point-masses"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("PUT", "/api/designs/{did}/harness"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("POST", "/api/designs/{did}/harness/pinouts/import"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("PUT", "/api/designs/{did}/keepout"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("PUT", "/api/designs/{did}/mounts"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("DELETE", "/api/designs/{did}/mounts"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("PUT", "/api/designs/{did}/recovery"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("DELETE", "/api/designs/{did}/recovery"): ("IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("POST", "/api/designs/{did}/components"): ("APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
    ("POST", "/api/designs/{did}/control-surfaces"): ("APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"),
}


def permission_for(method: str, template: str) -> str:
    p = ROUTE_PERMISSIONS.get((method, template))
    if p:
        return p
    if method in SAFE:
        return "view"
    best = None
    for m, prefix, perm in PREFIX_PERMISSIONS:
        if (m == "*" or m == method) and template.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, perm)
    return best[1] if best else "manage_users"


@dataclass(frozen=True)
class Principal:
    username: str
    display_name: str
    role: str
    permissions: frozenset = field(default_factory=frozenset)
    user_id: int | None = None
    source: str = "token"                   # token | cookie | local_owner | anonymous
    session_id: str | None = None

    @property
    def anonymous(self) -> bool:
        return self.source == "anonymous"

    def to_dict(self) -> dict:
        return {"id": self.user_id, "username": self.username, "display_name": self.display_name, "role": self.role,
                "permissions": sorted(self.permissions), "source": self.source}


ANONYMOUS = Principal("anonymous", "Anonymous (auth off)", "admin", frozenset(ALL_PERMISSIONS), None, "anonymous")


def who(p, typed: str = "") -> tuple[str, str]:
    """(name recorded with the change, role). Signed-in users are recorded by their user name (a typed name cannot override it);
    the desktop owner as 'Desktop owner' (or the typed name); with authentication off the typed name, else 'not named'."""
    typed = " ".join((typed or "").split())[:100]
    if p is None:
        return typed or "not named", ""
    if p.anonymous:
        return typed or "not named (authentication off)", ""
    if p.source == "local_owner":
        return typed or "Desktop owner", p.role
    return p.username, p.role


def http_error(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, f"{code}: {message}" + (f" Hint: {hint}" if hint else ""))


class Access:
    """Identity resolution shared by the middleware, the guard and the auth endpoints."""

    def __init__(self, settings, sm, rules):
        from dronecad.security.tokens import TokenSigner, load_or_create_secret
        self.settings, self.sm, self.rules = settings, sm, rules
        self.mode = settings.auth
        self.signer = TokenSigner(load_or_create_secret(settings.state_dir))
        self.owner_username: str | None = None
        if self.mode == "local":
            self.owner_username = self._ensure_local_owner()

    # ---------------------------------------------------------------- policy
    @property
    def roles(self):
        return roles_of(self.rules.active)[0]

    def permissions_of(self, role: str) -> frozenset:
        return self.roles.permissions_of(role)

    def principal_for(self, u, source: str, session_id: str | None = None) -> Principal:
        return Principal(u.username, u.display_name, u.role, self.permissions_of(u.role), u.id, source, session_id)

    # ---------------------------------------------------------------- desktop owner
    def _ensure_local_owner(self) -> str:
        from .accounts_db import User
        from . import audit
        name = self.settings.local_user or "local user"
        with self.sm() as s:
            u = s.query(User).filter(User.is_local_owner.is_(True)).first()
            if u is None:
                base = re.sub(r"[^a-z0-9_.-]", "", name.lower().replace(" ", ".")) or "owner"
                uname, i = base[:60], 1
                while s.query(User).filter(User.username == uname).first():
                    i += 1
                    uname = f"{base[:56]}{i}"
                u = User(username=uname, display_name=name, role="admin", is_local_owner=True, created_by="desktop launcher")
                s.add(u)
                s.commit()
                audit.append(s, actor=uname, actor_role="admin", action="user.created", entity_type="user", entity_id=uname,
                             to_state="active", detail={"local_owner": True, "display_name": name,
                                                        "note": "desktop single-user mode (DRONECAD_AUTH=local)"})
            elif u.display_name != name:
                old = u.display_name
                u.display_name = name
                s.commit()
                audit.append(s, actor=u.username, actor_role=u.role, action="user.renamed", entity_type="user", entity_id=u.username,
                             detail={"from": old, "to": name, "source": "DRONECAD_LOCAL_USER"})
            return u.username

    # ---------------------------------------------------------------- resolution
    def resolve(self, headers: dict, client_host: str | None, host: str, origin: str | None, method: str, scheme: str):
        """(principal or None, error HTTPException or None). Pure DB read; runs in a worker thread."""
        if self.mode == "off":
            return ANONYMOUS, None
        token, via_cookie = None, False
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        else:
            token = _cookie(headers.get("cookie", ""), COOKIE)
            via_cookie = bool(token)
        if token:
            p, err = self._from_token(token, "cookie" if via_cookie else "token")
            if p and via_cookie and method not in SAFE and not self._origin_ok(origin, host, scheme):
                return None, http_error(403, "CSRF_ORIGIN_MISMATCH", f"a cookie-authenticated {method} came from origin {origin}, "
                                        f"not from this server ({scheme}://{host}).",
                                        "Use the DroneCAD web page itself, or set DRONECAD_TRUSTED_ORIGINS for a separate front end.")
            return p, err
        if self.mode == "local":
            hostname = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
            if client_host in LOOPBACK_CLIENTS and hostname in LOOPBACK_HOSTS and (method in SAFE or self._origin_ok(origin, host, scheme)):
                return self._owner(), None
            return None, http_error(401, "AUTH_REQUIRED", "desktop mode only trusts requests from this computer's own DroneCAD window.",
                                    "Open DroneCAD from the Start menu shortcut, or sign in.")
        return None, http_error(401, "AUTH_REQUIRED", "sign in to use DroneCAD.", "POST /api/auth/login, or open the web page and sign in.")

    def _origin_ok(self, origin: str | None, host: str, scheme: str) -> bool:
        if not origin:
            return True
        o = origin.rstrip("/")
        return o in (f"{scheme}://{host}", f"http://{host}", f"https://{host}") or o in self.settings.trusted_origins

    def _owner(self) -> Principal:
        from .accounts_db import User
        with self.sm() as s:
            u = s.query(User).filter(User.is_local_owner.is_(True)).first()
            if u is None or u.disabled:
                return None
            return self.principal_for(u, "local_owner")

    def _from_token(self, token: str, source: str):
        from dronecad.security.tokens import TokenError
        from .accounts_db import LoginSession, User
        try:
            body = self.signer.verify(token)
        except TokenError as e:
            return None, http_error(401, e.code, e.message + ".", "Sign in again.")
        with self.sm() as s:
            sess = s.get(LoginSession, str(body.get("sid", "")))
            now = datetime.now(timezone.utc)
            if sess is None or sess.revoked:
                return None, http_error(401, "SESSION_ENDED", "this session was signed out (logout, password change or account disabled).",
                                        "Sign in again.")
            exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
            if exp <= now:
                return None, http_error(401, "TOKEN_EXPIRED", "the session has expired.", "Sign in again.")
            u = s.get(User, sess.user_id)
            if u is None or u.disabled:
                return None, http_error(401, "ACCOUNT_DISABLED", "this account is disabled.", "Ask an administrator to enable it.")
            return self.principal_for(u, source, sess.id), None


def _cookie(header: str, name: str) -> str | None:
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == name and v:
            return v
    return None


class AccessMiddleware:
    def __init__(self, app, access: Access):
        self.app, self.access = app, access

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        method = scope["method"]
        client = (scope.get("client") or ("", 0))[0]
        p, err = await anyio.to_thread.run_sync(self.access.resolve, headers, client, headers.get("host", ""),
                                                headers.get("origin"), method, scope.get("scheme", "http"))
        st = scope.setdefault("state", {})
        st["principal"], st["auth_error"] = p, err
        if method not in SAFE and p is not None and not p.anonymous and "application/json" in headers.get("content-type", ""):
            receive = await _rewrite_identity(receive, p.username)
        status = {"code": 0}

        async def send_wrap(msg):
            if msg["type"] == "http.response.start":
                status["code"] = msg["status"]
            await send(msg)

        await self.app(scope, receive, send_wrap)
        route = scope.get("route")
        tmpl = getattr(route, "path", None)
        if method in SAFE or tmpl is None or SELF_AUDITED.match(tmpl) or permission_for(method, tmpl) == PUBLIC:
            return
        code = status["code"]
        if (method, tmpl) in SELF_AUDITED_OK and code < 400:
            return
        if code >= 400 and code not in (401, 403, 409):
            return                                              # validation errors etc.: nothing happened
        who = p or Principal("unauthenticated", "", "", frozenset(), None, "none")
        action = f"{'denied' if code in (401, 403) else 'refused' if code == 409 else 'api'} {method} {tmpl}"
        detail = {"status": code, "path_params": {k: str(v) for k, v in (scope.get("path_params") or {}).items()},
                  "auth_source": who.source}
        ent = _entity(tmpl, scope.get("path_params") or {})
        await anyio.to_thread.run_sync(self._audit, who, action, ent, detail)

    def _audit(self, who, action, ent, detail):
        from . import audit
        with self.access.sm() as s:
            audit.append(s, actor=who.username, actor_role=who.role, action=action, entity_type=ent[0], entity_id=ent[1], detail=detail)


def _entity(tmpl: str, params: dict) -> tuple[str, str]:
    for key, kind in (("did", "design"), ("uid", "upload"), ("pid", "project"), ("part_no", "part"), ("user_id", "user")):
        if key in params:
            return kind, str(params[key])
    return "", ""


async def _rewrite_identity(receive, username: str):
    chunks, more = [], True
    while more:
        msg = await receive()
        if msg["type"] != "http.request":
            break
        chunks.append(msg.get("body", b""))
        more = msg.get("more_body", False)
    body = b"".join(chunks)
    try:
        data = json.loads(body) if body else None
        if isinstance(data, dict) and any(k in data for k in IDENTITY_FIELDS):
            for k in IDENTITY_FIELDS:
                if k in data:
                    data[k] = username
            body = json.dumps(data).encode()
    except ValueError:
        pass                                                    # not JSON: the endpoint reports the parse error itself
    sent = {"done": False}

    async def replay():
        if not sent["done"]:
            sent["done"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()
    return replay


def current(request: Request) -> Principal | None:
    return getattr(request.state, "principal", None)


TRASH_PARAMS = (("pid", "project", "Project", "name"), ("uid", "upload", "Upload", "filename"), ("did", "design", "Design", None))


def trashed_or_raise(access: Access, tmpl: str, params: dict) -> None:
    """A project / upload / design id in the path that is in the trash answers 410 ITEM_IN_TRASH (not a vague 404)."""
    if tmpl.startswith("/api/trash") or not any(k in params for k, *_ in TRASH_PARAMS):
        return
    from . import db as dbm
    with access.sm() as s:
        for key, kind, cls, namecol in TRASH_PARAMS:
            raw = params.get(key)
            if raw is None or not str(raw).isdigit():
                continue
            row = s.get(getattr(dbm, cls), int(raw), execution_options={"include_trashed": True})
            if row is not None and row.deleted_at is not None:
                name = getattr(row, namecol) if namecol else f"v{row.number}"
                raise HTTPException(410, {"code": "ITEM_IN_TRASH", "message": f"{kind} {raw} ('{name}') is in the trash, so it is hidden everywhere.",
                                          "hint": "Restore it from the Trash page (POST /api/trash/{batch}/restore) to use it again.",
                                          "trash_batch": row.trash_batch, "kind": kind, "id": int(raw)})


def make_guard(access: Access):
    def guard(request: Request):
        if not request.url.path.startswith("/api/"):
            return
        route = request.scope.get("route")
        tmpl = getattr(route, "path", request.url.path)
        perm = permission_for(request.method, tmpl)
        if perm == PUBLIC:
            return
        p: Principal | None = getattr(request.state, "principal", None)
        if p is None:
            err = getattr(request.state, "auth_error", None)
            raise err or http_error(401, "AUTH_REQUIRED", "sign in to use DroneCAD.", "POST /api/auth/login.")
        if perm not in p.permissions:
            raise http_error(403, "PERMISSION_DENIED",
                             f"'{p.username}' (role '{p.role}') lacks the '{perm}' permission needed for {request.method} {tmpl}.",
                             f"Ask an administrator for a role that has '{perm}' (config/rules/roles.yaml lists which roles do).")
        trashed_or_raise(access, tmpl, request.path_params)
        frozen = FROZEN_EDITS.get((request.method, tmpl))
        if frozen and "did" in request.path_params:
            from .db import Design
            from .release import effective_state
            with access.sm() as s:
                d = s.get(Design, int(request.path_params["did"])) if str(request.path_params["did"]).isdigit() else None
                if d is not None:
                    stt = effective_state(d)
                    if stt in frozen:
                        hint = ("Recall the submission first (Release panel), or create a new design version." if stt == "IN_REVIEW" else
                                f"Create a new design version (POST /api/designs/{d.id}/new-version) and change that one.")
                        raise http_error(409, "DESIGN_FROZEN", f"design {d.id} (v{d.number}) is {stt}; its released/approved content "
                                         "cannot change. To change it, create a new design version.", hint)
    return guard
