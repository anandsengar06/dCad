"""roles.yaml: roles, the permission matrix, the release sign-off policy and login security limits.

Pydantic models (typed access + cross-field checks), the cross-file checks run by the loader, and the built-in defaults
used when a rule set has no roles.yaml (older snapshots). A test keeps the built-in defaults equal to the shipped file.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, Rule, Strict

Permission = Literal["view", "upload", "generate_design", "edit_point_masses", "review", "approve_release",
                     "edit_rules", "manage_users", "export", "release_materials", "trash", "purge"]
Blocker = Literal["fail_findings", "stale_rules", "placeholder_rules"]
ALL_PERMISSIONS: tuple[str, ...] = ("view", "upload", "generate_design", "edit_point_masses", "review", "approve_release",
                                    "edit_rules", "manage_users", "export", "release_materials", "trash", "purge")


class PermissionDef(Strict):
    id: Permission
    description: Annotated[str, Field(min_length=10, max_length=500)]


class RoleDef(Rule):
    id: Ident
    permissions: list[Permission]


class ReleasePolicy(Rule):
    """REL-SOD-001: separation of duties and blocking checks for a release."""
    required_reviews_count: Annotated[int, Field(ge=0, le=10)]
    required_approvals_count: Annotated[int, Field(ge=1, le=10)]
    author_may_review: bool
    author_may_approve: bool
    submitter_may_approve: bool
    block_on_fail_findings: bool
    block_on_stale_rules: bool
    block_on_placeholder_rules: bool
    waivable_blockers: list[Blocker]
    min_comment_length_count: Annotated[int, Field(ge=1, le=2000)]
    min_waiver_reason_length_count: Annotated[int, Field(ge=1, le=2000)]


class LoginSecurity(Rule):
    """SEC-AUTH-001: password length, session lifetime, lockout."""
    min_password_length_count: Annotated[int, Field(ge=8, le=256)]
    session_ttl_h: Annotated[float, Field(gt=0, le=720)]
    max_failed_logins_count: Annotated[int, Field(ge=1, le=100)]
    lockout_s: Annotated[float, Field(ge=1, le=86400)]
    max_lockout_s: Annotated[float, Field(ge=1, le=604800)]

    @model_validator(mode="after")
    def _lockout_order(self):
        if self.max_lockout_s < self.lockout_s:
            raise ValueError(f"max_lockout_s ({self.max_lockout_s:g}) must be >= lockout_s ({self.lockout_s:g})")
        return self


class RolesFile(Strict):
    meta: Meta
    permissions: list[PermissionDef]
    roles: list[RoleDef]
    release_policy: ReleasePolicy
    login_security: LoginSecurity

    @model_validator(mode="after")
    def _unique(self):
        ids = [r.id for r in self.roles]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"duplicate role id(s): {', '.join(dup)}")
        return self

    def role(self, rid: str) -> RoleDef | None:
        return next((r for r in self.roles if r.id == rid), None)

    def permissions_of(self, rid: str) -> frozenset[str]:
        r = self.role(rid)
        return frozenset(r.permissions) if r else frozenset()


def run_roles_crossrefs(roles: RolesFile | None) -> list[ValidationIssue]:
    """Every granted permission must be declared; the server must stay administrable and releasable."""
    out: list[ValidationIssue] = []
    if roles is None:
        return out
    f = "roles.yaml"
    declared = {p.id for p in roles.permissions}
    for i, r in enumerate(roles.roles):
        for p in r.permissions:
            if p not in declared:
                out.append(ValidationIssue(f, f"roles[{i}].permissions", f"role '{r.id}' grants '{p}', which is not listed under "
                                           "'permissions'", "crossref", rule_id=r.rule_id))
    for p in ALL_PERMISSIONS:
        if p not in declared:
            out.append(ValidationIssue(f, "permissions", f"permission '{p}' is enforced by the server but not declared; add it "
                                       "with a description", "crossref"))
    if not any("manage_users" in r.permissions for r in roles.roles):
        out.append(ValidationIssue(f, "roles", "no role has 'manage_users': nobody could create or disable accounts", "crossref"))
    if not any("approve_release" in r.permissions for r in roles.roles):
        out.append(ValidationIssue(f, "roles", "no role has 'approve_release': no design could ever be released", "crossref",
                                   severity="WARNING", rule_id=roles.release_policy.rule_id))
    if roles.role("admin") is None:
        out.append(ValidationIssue(f, "roles", "a role with id 'admin' is required: the first account (bootstrap) and the desktop "
                                   "owner get it", "crossref"))
    rp = roles.release_policy
    if rp.author_may_approve and rp.submitter_may_approve:
        out.append(ValidationIssue(f, "release_policy", "author_may_approve and submitter_may_approve are both true: one person "
                                   "could design, submit and release alone (no separation of duties)", "crossref",
                                   severity="WARNING", rule_id=rp.rule_id))
    return out


# Built-in defaults (identical to the shipped config/rules/roles.yaml; tests/test_auth.py guards this).
DEFAULT_ROLES_DATA: dict = {
    "meta": {"schema_version": 1, "file": "roles", "file_version": "0.1.0", "status": "PLACEHOLDER",
             "description": "Roles, permission matrix, release sign-off policy and login limits (placeholder).",
             "owner": "engineering@example.com"},
    "permissions": [
        {"id": "view", "description": "See projects, designs, findings, balance and the audit trail."},
        {"id": "upload", "description": "Create projects, upload CAD files and confirm detected geometry."},
        {"id": "generate_design", "description": "Generate design versions (incl. components and control surfaces) and submit them for review."},
        {"id": "edit_point_masses", "description": "Set the point masses (battery, payload ...) of a design version that is not frozen."},
        {"id": "review", "description": "Review a submitted design version and approve or reject it with a comment."},
        {"id": "approve_release", "description": "Record waivers, give the release approval and release or withdraw a design version."},
        {"id": "edit_rules", "description": "Preview and propose edits to the company rule files."},
        {"id": "manage_users", "description": "Create and disable user accounts and set their roles."},
        {"id": "export", "description": "Download manufacturing packages, release records, originals and vault files."},
        {"id": "release_materials", "description": "Release imported library materials for use (and revoke a release); only released materials can be assigned to bodies."},
        {"id": "trash", "description": "Move projects, sub-projects, uploaded parts and design versions to the trash, and restore them from it."},
        {"id": "purge", "description": "Delete trashed items forever (Delete forever / Empty trash); allowed only for items that were never released."},
    ],
    "roles": [
        {"rule_id": "ROLE-VIEWER-001", "version": 1, "id": "viewer",
         "description": "Read-only access to projects, designs and the audit trail (placeholder).", "permissions": ["view"]},
        {"rule_id": "ROLE-DESIGNER-001", "version": 1, "id": "designer",
         "description": "Uploads geometry, generates design versions and submits them for review (placeholder).",
         "permissions": ["view", "upload", "generate_design", "edit_point_masses", "export", "trash"]},
        {"rule_id": "ROLE-REVIEWER-001", "version": 1, "id": "reviewer",
         "description": "Reviews submitted design versions; cannot release (placeholder).", "permissions": ["view", "review", "export"]},
        {"rule_id": "ROLE-APPROVER-001", "version": 1, "id": "approver",
         "description": "Reviews, records waivers and gives the release sign-off (placeholder).",
         "permissions": ["view", "review", "approve_release", "export"]},
        {"rule_id": "ROLE-RULEADM-001", "version": 1, "id": "rule_admin",
         "description": "Maintains the company rule files through the propose/approve flow (placeholder).",
         "permissions": ["view", "edit_rules", "export"]},
        {"rule_id": "ROLE-ADMIN-001", "version": 1, "id": "admin",
         "description": "Every permission including user management; separation of duties still applies (placeholder).",
         "permissions": list(ALL_PERMISSIONS)},
        {"rule_id": "ROLE-ENGINEER-001", "version": 1, "id": "engineer",
         "description": "Releases imported library materials for use and assigns materials to bodies (placeholder).",
         "permissions": ["view", "upload", "export", "release_materials", "trash"]},
    ],
    "release_policy": {"rule_id": "REL-SOD-001", "version": 1,
                       "description": "Separation of duties for releasing a design version; the server refuses any release that breaks it (placeholder).",
                       "required_reviews_count": 1, "required_approvals_count": 1, "author_may_review": False,
                       "author_may_approve": False, "submitter_may_approve": False, "block_on_fail_findings": True,
                       "block_on_stale_rules": True, "block_on_placeholder_rules": True,
                       "waivable_blockers": ["fail_findings", "stale_rules", "placeholder_rules"],
                       "min_comment_length_count": 3, "min_waiver_reason_length_count": 20},
    "login_security": {"rule_id": "SEC-AUTH-001", "version": 1,
                       "description": "Password length, session lifetime and lockout after repeated failed logins (placeholder).",
                       "min_password_length_count": 10, "session_ttl_h": 12, "max_failed_logins_count": 5,
                       "lockout_s": 60, "max_lockout_s": 3600},
}


def default_roles() -> RolesFile:
    return RolesFile.model_validate(DEFAULT_ROLES_DATA)


def roles_of(rs) -> tuple[RolesFile, str]:
    """(roles, source) for a rule set: its roles.yaml, or the built-in defaults when the set has none."""
    r = getattr(rs, "roles", None)
    return (r, "roles.yaml") if r is not None else (default_roles(), "built-in defaults (rule set has no roles.yaml)")
