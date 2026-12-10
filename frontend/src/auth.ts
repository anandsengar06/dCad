// Identity, users, roles, release sign-off and audit API. The server enforces every rule; the UI only mirrors it.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

export interface Me {
  mode: "on" | "off" | "local"; authenticated: boolean; needs_bootstrap: boolean; error: string | null; message: string;
  local_owner: string | null; roles_source: string; min_password_length: number;
  user: { id: number | null; username: string; display_name: string; role: string; permissions: string[]; source: string } | null;
  roles: { id: string; permissions: string[]; description: string }[];
}
export interface UserRow { id: number; username: string; display_name: string; role: string; disabled: boolean; local_owner: boolean;
  can_sign_in: boolean; created_at: string; created_by: string; last_login_at: string | null; locked_until: string | null }
export interface RelEvent { id: number; round: number; kind: string; actor: string; decision: string; comment: string; data: Record<string, any>; from_state: string; to_state: string; at: string }
export interface Blocker { kind: string; message: string; hint: string; waivable: boolean; waived: boolean; waiver: RelEvent | null; items: Record<string, any>[] }
export interface Action { allowed: boolean; reason: string }
export interface ReleaseStatus {
  design_id: number; number: number; state: string; status: string; round: number; author: string; submitted_by: string | null; submitted_at: string | null;
  timeline: RelEvent[]; reviews: RelEvent[]; approvals: RelEvent[]; waivers: RelEvent[]; blockers: Blocker[]; notes: string[];
  policy: { rule_id: string; required_reviews_count: number; required_approvals_count: number; author_may_approve: boolean; submitter_may_approve: boolean;
    waivable_blockers: string[]; min_comment_length_count: number; min_waiver_reason_length_count: number; source: string };
  release_record: { record_sha256: string; zip_sha256: string; released_at: string; released_by: { username: string; display_name: string } } | null;
  warning: string; frozen: boolean; demo?: boolean;
  /** recorded_as: the name stored with a release by this person; name_field: offer the optional "Your name" box (auth off / desktop). */
  you: { recorded_as: string; name_field: boolean };
  actions: Record<"submit" | "recall" | "review" | "waive" | "approve" | "release" | "release_now" | "withdraw" | "new_version", Action>;
}
export interface InboxRow { design_id: number; number: number; project_id: number; project_name: string; method: string; state: string; author: string;
  submitted_by: string | null; submitted_at: string | null; reviews: number; approvals: number; policy: { required_reviews_count: number; required_approvals_count: number };
  blocking: string[]; you_can: string[] }
export interface AuditRow { seq: number; ts: string; actor: string; actor_role: string; action: string; entity_type: string; entity_id: string; from_state: string; to_state: string; detail: Record<string, any>; prev_hash: string; hash: string }
export interface AuditVerify { ok: boolean; entries: number; head_hash: string | null; problems: { seq: number; code: string; message: string }[]; checked_at: string }

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    if (r.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export const authApi = {
  me: () => call<Me>("/api/auth/me"),
  login: (username: string, password: string) => call<{ user: Me["user"] }>("/api/auth/login", "POST", { username, password }),
  bootstrap: (username: string, display_name: string, password: string) => call<{ user: Me["user"] }>("/api/auth/bootstrap", "POST", { username, display_name, password }),
  logout: () => call<{ ok: boolean }>("/api/auth/logout", "POST", {}),
  changePassword: (old_password: string, new_password: string) => call<{ ok: boolean }>("/api/auth/password", "POST", { old_password, new_password }),
  users: () => call<UserRow[]>("/api/users"),
  createUser: (b: { username: string; display_name: string; role: string; password: string }) => call<UserRow>("/api/users", "POST", b),
  patchUser: (id: number, b: Partial<{ display_name: string; role: string; disabled: boolean; password: string }>) => call<UserRow>(`/api/users/${id}`, "PATCH", b),
  release: (did: number) => call<ReleaseStatus>(`/api/designs/${did}/release`),
  releaseStep: (did: number, step: "submit" | "recall" | "review" | "waivers" | "approve" | "release" | "now" | "withdraw", body: unknown = {}) =>
    call<ReleaseStatus>(`/api/designs/${did}/release/${step}`, "POST", body),
  newVersion: (did: number) => call<{ id: number; number: number }>(`/api/designs/${did}/new-version`, "POST", {}),
  recordMdUrl: (did: number) => `/api/designs/${did}/release/record.md`,
  inbox: () => call<InboxRow[]>("/api/release/inbox"),
  audit: (q: { entity_type?: string; entity_id?: string | number; limit?: number } = {}) => {
    const p = new URLSearchParams();
    Object.entries(q).forEach(([k, v]) => { if (v !== undefined && v !== "") p.set(k, String(v)); });
    return call<{ entries: AuditRow[]; total: number }>(`/api/audit?${p}`);
  },
  verifyAudit: () => call<AuditVerify>("/api/audit/verify"),
};

/** Who is signed in (refetched when any request answers 401). */
export function useMe() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["me"], queryFn: authApi.me, staleTime: 30_000 });
  useEffect(() => {
    const f = () => qc.invalidateQueries({ queryKey: ["me"] });
    window.addEventListener("dronecad:auth", f);
    return () => window.removeEventListener("dronecad:auth", f);
  }, [qc]);
  return q;
}

export const can = (me: Me | undefined, perm: string) => !!me?.user?.permissions.includes(perm);
export const fmtTime = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "-");
/** Release-state wording for places where it sits next to the generation status (which also says READY). */
export const RELEASE_LABEL: Record<string, string> = { DRAFT: "Draft", READY: "Draft (not submitted)", IN_REVIEW: "In review", APPROVED: "Approved",
  RELEASED: "Released", SUPERSEDED: "Superseded", WITHDRAWN: "Withdrawn" };
export const STATE_CHIP: Record<string, string> = { DRAFT: "", READY: "ok", IN_REVIEW: "warn", APPROVED: "accent", RELEASED: "ok", SUPERSEDED: "", WITHDRAWN: "bad" };
