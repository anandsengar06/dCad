"""Identity, roles and permissions: password hashing, signed tokens, login/lockout, bootstrap, user admin, the role matrix
enforced per endpoint class, desktop (local) mode, auth-off compatibility, and the roles.yaml rule file."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.rules import load_ruleset, validate_texts
from dronecad.rules.roles import DEFAULT_ROLES_DATA, default_roles
from dronecad.security.passwords import hash_password, verify_password
from dronecad.security.tokens import TokenError, TokenSigner, load_or_create_secret

from conftest import CONFIG

PW = "correct horse battery"


def make(tmp_path, auth="on", **kw):
    import shutil
    cfg = tmp_path / "config"
    if not cfg.exists():
        shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/t.db", auth=auth, **kw)
    return TestClient(create_app(st))


def login(c, user, pw=PW):
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def on(tmp_path):
    """auth=on server with an admin (bootstrap) and one user per role. Returns (client, {role: headers})."""
    c = make(tmp_path)
    r = c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root Admin", "password": PW})
    assert r.status_code == 201, r.text
    c.cookies.clear()
    hs = {"admin": {"Authorization": f"Bearer {r.json()['token']}"}}
    for role in ("viewer", "designer", "reviewer", "approver", "rule_admin"):
        r = c.post("/api/users", json={"username": role, "display_name": role.title(), "role": role, "password": PW}, headers=hs["admin"])
        assert r.status_code == 201, r.text
        hs[role] = login(c, role)
        c.cookies.clear()
    return c, hs


# ---------------------------------------------------------------- primitives
def test_password_hashing_roundtrip_and_salt():
    h1, h2 = hash_password("s3cret pass"), hash_password("s3cret pass")
    assert h1.startswith("scrypt$") and h1 != h2 and "s3cret" not in h1
    assert verify_password("s3cret pass", h1) and verify_password("s3cret pass", h2)
    assert not verify_password("s3cret pasS", h1)
    assert not verify_password("x", "garbage") and not verify_password("x", None) and not verify_password("x", "scrypt$1$2$3$!!$!!")


def test_token_expiry_and_tamper(tmp_path):
    now = [1000.0]
    key = load_or_create_secret(tmp_path)
    assert key == load_or_create_secret(tmp_path) and len(key) == 32      # per-install secret, stable
    s = TokenSigner(key, clock=lambda: now[0])
    t = s.sign({"sid": "abc", "uid": 1}, 60)
    assert s.verify(t)["sid"] == "abc"
    body, sig = t.split(".")
    import base64
    forged = base64.urlsafe_b64encode(json.dumps({"sid": "abc", "uid": 2, "iat": 1000, "exp": 9999}).encode()).rstrip(b"=").decode()
    with pytest.raises(TokenError) as e:
        s.verify(f"{forged}.{sig}")
    assert e.value.code == "TOKEN_INVALID"
    with pytest.raises(TokenError) as e:
        TokenSigner(b"x" * 32, clock=lambda: now[0]).verify(t)           # another install's key
    assert e.value.code == "TOKEN_INVALID"
    now[0] += 61
    with pytest.raises(TokenError) as e:
        s.verify(t)
    assert e.value.code == "TOKEN_EXPIRED"
    with pytest.raises(TokenError):
        s.verify("not-a-token")


# ---------------------------------------------------------------- bootstrap, login, lockout, sessions
def test_bootstrap_first_account_becomes_admin(tmp_path):
    c = make(tmp_path)
    me = c.get("/api/auth/me").json()
    assert me["mode"] == "on" and me["needs_bootstrap"] and not me["authenticated"] and "first account" in me["message"]
    r = c.get("/api/projects")
    assert r.status_code == 401 and r.json()["detail"].startswith("AUTH_REQUIRED")
    r = c.post("/api/auth/bootstrap", json={"username": "Ann", "display_name": "Ann", "password": "short"})
    assert r.status_code == 422 and "PASSWORD_TOO_SHORT" in r.json()["detail"]
    r = c.post("/api/auth/bootstrap", json={"username": "Ann", "display_name": "Ann A.", "password": PW})
    assert r.status_code == 201 and r.json()["user"]["role"] == "admin" and r.json()["user"]["username"] == "ann"
    assert c.get("/api/projects").status_code == 200                       # the login cookie works for the browser
    r = c.post("/api/auth/bootstrap", json={"username": "eve", "display_name": "Eve", "password": PW})
    assert r.status_code == 409 and "BOOTSTRAP_DONE" in r.json()["detail"]


def test_login_logout_and_session_revocation(on):
    c, hs = on
    assert c.get("/api/auth/me", headers=hs["viewer"]).json()["user"]["role"] == "viewer"
    r = c.post("/api/auth/login", json={"username": "viewer", "password": "nope"})
    assert r.status_code == 401 and r.json()["detail"].startswith("LOGIN_FAILED")
    r = c.post("/api/auth/login", json={"username": "ghost", "password": "nope"})
    assert r.status_code == 401 and r.json()["detail"].startswith("LOGIN_FAILED")   # same answer: no user enumeration
    h = login(c, "viewer")
    assert c.post("/api/auth/logout", headers=h).status_code == 200
    r = c.get("/api/projects", headers=h)
    assert r.status_code == 401 and "SESSION_ENDED" in r.json()["detail"]
    assert c.get("/api/projects", headers={"Authorization": "Bearer abc.def"}).json()["detail"].startswith("TOKEN_INVALID")


def test_lockout_after_repeated_failures(on):
    c, hs = on
    for i in range(4):
        assert c.post("/api/auth/login", json={"username": "designer", "password": f"bad{i}"}).status_code == 401
    r = c.post("/api/auth/login", json={"username": "designer", "password": "bad5"})
    assert r.status_code == 429 and "ACCOUNT_LOCKED" in r.json()["detail"]
    r = c.post("/api/auth/login", json={"username": "designer", "password": PW})     # even the right password waits
    assert r.status_code == 429 and "try again in" in r.json()["detail"]
    users = c.get("/api/users", headers=hs["admin"]).json()
    u = next(x for x in users if x["username"] == "designer")
    assert u["locked_until"]
    # an admin password reset unlocks
    r = c.patch(f"/api/users/{u['id']}", json={"password": "a brand new passphrase"}, headers=hs["admin"])
    assert r.status_code == 200 and r.json()["locked_until"] is None
    login(c, "designer", "a brand new passphrase")


def test_password_change_and_no_secrets_in_audit(on):
    c, hs = on
    h = login(c, "reviewer")
    r = c.post("/api/auth/password", json={"old_password": "wrong", "new_password": "another long passphrase"}, headers=h)
    assert r.status_code == 403
    r = c.post("/api/auth/password", json={"old_password": PW, "new_password": "another long passphrase"}, headers=h)
    assert r.status_code == 200
    assert c.get("/api/projects", headers=hs["reviewer"]).status_code == 401           # other sessions ended
    assert c.get("/api/projects", headers=h).status_code == 200                        # this one stays
    login(c, "reviewer", "another long passphrase")
    dump = json.dumps(c.get("/api/audit?limit=1000", headers=hs["admin"]).json())
    for secret in (PW, "another long passphrase", "a brand new", hs["reviewer"]["Authorization"][7:]):
        assert secret not in dump
    assert "password.changed" in dump and "login.ok" in dump and "password.change_failed" in dump


def test_admin_user_management(on):
    c, hs = on
    a = hs["admin"]
    r = c.post("/api/users", json={"username": "xx", "display_name": "X", "role": "pilot", "password": PW}, headers=a)
    assert r.status_code == 422 and "UNKNOWN_ROLE" in r.json()["detail"]
    r = c.post("/api/users", json={"username": "viewer", "display_name": "V", "role": "viewer", "password": PW}, headers=a)
    assert r.status_code == 409
    users = {u["username"]: u for u in c.get("/api/users", headers=a).json()}
    r = c.patch(f"/api/users/{users['viewer']['id']}", json={"role": "designer"}, headers=a)
    assert r.status_code == 200 and r.json()["role"] == "designer"
    r = c.patch(f"/api/users/{users['approver']['id']}", json={"disabled": True}, headers=a)
    assert r.status_code == 200 and r.json()["disabled"]
    assert c.get("/api/projects", headers=hs["approver"]).status_code == 401
    r = c.post("/api/auth/login", json={"username": "approver", "password": PW})
    assert r.status_code == 403 and "ACCOUNT_DISABLED" in r.json()["detail"]
    r = c.patch(f"/api/users/{users['root']['id']}", json={"disabled": True}, headers=a)
    assert r.status_code == 409 and "CANNOT_DISABLE_SELF" in r.json()["detail"]
    r = c.patch(f"/api/users/{users['root']['id']}", json={"role": "viewer"}, headers=a)
    assert r.status_code == 409 and "LAST_ADMIN" in r.json()["detail"]
    assert c.get("/api/users", headers=hs["designer"]).status_code == 403


# ---------------------------------------------------------------- role matrix per endpoint class
def test_role_matrix_is_enforced_per_endpoint_class(on):
    c, hs = on
    pid = c.post("/api/projects", json={"name": "P"}, headers=hs["designer"]).json()["id"]
    cases = [  # (method, url, body, permission)
        ("get", "/api/projects", None, "view"),
        ("post", "/api/projects", {"name": "Q"}, "upload"),
        ("patch", f"/api/projects/{pid}", {"name": "P2"}, "upload"),
        ("post", "/api/rules/preview", {"file": "roles.yaml", "yaml_text": "x: 1"}, "edit_rules"),
        ("post", "/api/uploads/999/designs", {"method": "print", "created_by": "x"}, "generate_design"),
        ("put", "/api/designs/999/point-masses", {"point_masses": [], "updated_by": "x"}, "edit_point_masses"),
        ("get", "/api/designs/999/export", None, "export"),
        ("post", "/api/designs/999/release/review", {"decision": "approve", "comment": "ok"}, "review"),
        ("post", "/api/designs/999/release/approve", {}, "approve_release"),
        ("get", "/api/users", None, "manage_users"),
    ]
    matrix = default_roles()
    for role, h in hs.items():
        perms = matrix.permissions_of(role)
        for m, url, body, perm in cases:
            r = getattr(c, m)(url, headers=h, **({"json": body} if body is not None else {}))
            if perm in perms:
                assert r.status_code not in (401, 403), (role, m, url, r.text)
            else:
                assert r.status_code == 403, (role, m, url, r.status_code, r.text)
                d = r.json()["detail"]
                assert d.startswith("PERMISSION_DENIED") and f"'{perm}'" in d and f"role '{role}'" in d and "Hint:" in d


def test_every_route_has_a_permission(tmp_path):
    """New endpoints are never left open: every /api route resolves to a permission (explicit or prefix fallback)."""
    from dronecad.app.access import ROUTE_PERMISSIONS, permission_for
    c = make(tmp_path)
    seen = []

    def walk(routes):
        for r in routes:
            if hasattr(r, "original_router"):            # FastAPI keeps included routers as one entry
                yield from walk(r.original_router.routes)
            else:
                yield r
    for r in walk(c.app.routes):
        path = getattr(r, "path", "")
        if not path.startswith("/api/"):
            continue
        for m in getattr(r, "methods", ()):
            p = permission_for(m, path)
            assert p == "public" or p in next(r for r in DEFAULT_ROLES_DATA["roles"] if r["id"] == "admin")["permissions"], (m, path, p)
            seen.append((m, path))
    for key in ROUTE_PERMISSIONS:
        assert key in seen or key[1].startswith("/api/designs/{did}/release/record"), f"stale permission entry {key}"


def test_identity_fields_are_taken_from_the_signed_in_user(on):
    c, hs = on
    import io
    pid = c.post("/api/projects", json={"name": "P"}, headers=hs["designer"]).json()["id"]
    from conftest import ROOT
    f = (ROOT / "samples" / "cad" / "wing_rough.step").read_bytes()
    up = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", io.BytesIO(f))}, data={"part_hint": "auto"}, headers=hs["designer"]).json()
    a = up["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{up['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
               "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "someone else", "material_id": "epp_30"}, headers=hs["designer"])
    assert r.status_code == 200 and r.json()["confirm"]["confirmed_by"] == "designer"      # cannot be spoofed
    ent = c.get("/api/audit", params={"entity_type": "upload"}, headers=hs["viewer"]).json()["entries"]
    assert any(e["action"] == "api POST /api/uploads/{uid}/confirm" and e["actor"] == "designer" for e in ent)


def test_cookie_writes_need_same_origin(tmp_path):
    c = make(tmp_path)
    c.post("/api/auth/bootstrap", json={"username": "root", "display_name": "Root", "password": PW})
    assert c.post("/api/projects", json={"name": "ok"}).status_code == 201
    r = c.post("/api/projects", json={"name": "evil"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and "CSRF_ORIGIN_MISMATCH" in r.json()["detail"]
    assert c.post("/api/projects", json={"name": "ok2"}, headers={"Origin": "http://testserver"}).status_code == 201


# ---------------------------------------------------------------- desktop (local) mode and auth off
def test_local_mode_owner_needs_no_login_and_second_user_can_sign_in(tmp_path):
    c = make(tmp_path, auth="local", local_user="Dana Pilot")
    me = c.get("/api/auth/me").json()
    assert me["mode"] == "local" and me["user"]["display_name"] == "Dana Pilot" and me["user"]["role"] == "admin" and me["user"]["source"] == "local_owner"
    assert c.post("/api/projects", json={"name": "P"}).status_code == 201
    assert c.post("/api/users", json={"username": "sam", "display_name": "Sam Checker", "role": "approver", "password": PW}).status_code == 201
    h = login(c, "sam")
    c.cookies.clear()
    assert c.get("/api/auth/me", headers=h).json()["user"]["username"] == "sam"
    r = c.post("/api/projects", json={"name": "Q"}, headers=h)
    assert r.status_code == 403 and "'upload'" in r.json()["detail"]            # approver role: no upload
    # the owner is only trusted on this computer
    r = c.get("/api/projects", headers={"Host": "attacker.example"})
    assert r.status_code == 401
    r = c.post("/api/projects", json={"name": "x"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 401
    # renamed owner keeps the same account
    c2 = make(tmp_path, auth="local", local_user="Dana P.")
    me2 = c2.get("/api/auth/me").json()["user"]
    assert me2["username"] == me["user"]["username"] and me2["display_name"] == "Dana P."


def test_auth_off_keeps_everything_open_including_release(tmp_path):
    c = make(tmp_path, auth="off")
    me = c.get("/api/auth/me").json()
    assert me["mode"] == "off" and me["authenticated"] and "OFF" in me["message"]
    assert c.post("/api/projects", json={"name": "P"}).status_code == 201
    from dronecad.app.db import Design, Project, Upload
    with c.app.state.sm() as s:
        up = Upload(project_id=1, filename="w.step", ext=".step", sha256="0" * 64, status="READY")
        s.add(up); s.flush()
        d = Design(project_id=1, upload_id=up.id, number=1, method="print", status="READY", created_by="a")
        s.add(d); s.commit(); did = d.id
    st = c.get(f"/api/designs/{did}/release").json()                 # one person, no sign-in: release is allowed (blockers still apply)
    assert st["state"] == "READY" and st["actions"]["submit"]["allowed"] and st["actions"]["release_now"]["allowed"]
    assert c.post(f"/api/designs/{did}/release/submit", json={}).json()["state"] == "IN_REVIEW"


def test_invalid_auth_mode_fails_loudly(tmp_path):
    with pytest.raises(ValueError, match="AUTH_MODE_INVALID"):
        Settings.from_env(state_dir=tmp_path / "s", auth="maybe")


# ---------------------------------------------------------------- roles.yaml rule file
def test_roles_file_loads_and_matches_builtin_defaults(schema_dir):
    rs = load_ruleset(CONFIG / "rules", schema_dir)
    assert rs.roles is not None and "roles.yaml" in rs.placeholder_files
    assert rs.roles.model_dump() == default_roles().model_dump()
    assert rs.trace("REL-SOD-001").file == "roles.yaml" and rs.trace("ROLE-ADMIN-001").path == "roles[5]"
    assert rs.roles.release_policy.author_may_approve is True and rs.roles.release_policy.submitter_may_approve is True   # one person


def test_roles_file_crossrefs_and_schema_errors(texts, schema_dir):
    t = dict(texts)
    t["roles.yaml"] = t["roles.yaml"].replace("permissions: [view]\n", "permissions: [view, fly]\n", 1)
    rs, issues = validate_texts(t, schema_dir)
    assert rs is None and any(i.file == "roles.yaml" and i.source == "schema" and "roles[0]" in i.path for i in issues)
    t = dict(texts)
    t["roles.yaml"] = t["roles.yaml"].replace("    id: admin\n", "    id: boss\n")
    rs, issues = validate_texts(t, schema_dir)
    assert rs is None and any("'admin' is required" in i.message for i in issues)
    t = dict(texts)
    t["roles.yaml"] = t["roles.yaml"].replace("  lockout_s: 60\n", "  lockout_s: 7200\n")
    rs, issues = validate_texts(t, schema_dir)
    assert rs is None and any("max_lockout_s" in i.message for i in issues)
    t = dict(texts)
    del t["roles.yaml"]                                  # optional: older snapshots still load, with a warning
    rs, issues = validate_texts(t, schema_dir)
    assert rs is not None and rs.roles is None and any(i.file == "roles.yaml" and i.severity == "WARNING" for i in issues)


def test_roles_schema_matches_models(schema_dir):
    from dronecad.rules import roles as R
    from dronecad.rules.loader import schema_set
    s = schema_set(schema_dir).schemas["roles"]
    assert set(s["properties"]) == set(R.RolesFile.model_fields)
    assert set(s["properties"]["roles"]["items"]["properties"]) == set(R.RoleDef.model_fields)
    assert set(s["properties"]["release_policy"]["properties"]) == set(R.ReleasePolicy.model_fields)
    assert set(s["properties"]["login_security"]["properties"]) == set(R.LoginSecurity.model_fields)
    assert set(s["$defs"]["permission"]["enum"]) == set(R.ALL_PERMISSIONS)
