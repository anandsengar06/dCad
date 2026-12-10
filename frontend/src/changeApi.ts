// Change requests and the version comparison (N vs N+1). Own module; errors carry the server's code + message + hint.
export interface ChgError { status: number; code: string; message: string; hint: string }
export interface ChgMeta { statuses: string[]; initial_status: string; terminal_statuses: string[]; min_reason_chars: number; tooling_eur_values: boolean;
  block_release_with_open_change_request: boolean; rule_ids: string[]; carry_over_stores: string[] }
export interface ChgEvent { id: number; at: string; actor: string; kind: string; from_status: string; to_status: string; detail: Record<string, unknown> }
export interface ChangeRequest { id: number; project_id: number; base_design_id: number; new_design_id: number | null; title: string; reason: string; requested_by: string;
  requested_at: string; status: string; patch: Record<string, unknown>; comparison_sha: string | null; events?: ChgEvent[] }
export interface ChangeRequestIn { title: string; reason: string; requested_by: string; patch: Record<string, unknown>; new_design_id?: number | null }

export interface Delta { a: number | null; b: number | null; delta: number | null; delta_pct?: number | null }
export interface PartRow { part_no: string; name: string | null; status: "added" | "removed" | "changed" | "unchanged"; geometry_changed: boolean; within_tolerance_only: boolean;
  changes: Record<string, any>; geometry_sha_a: string | null; geometry_sha_b: string | null; rule_id: string; mass_g_a?: number | null; mass_g_b?: number | null }
export interface FindingRow { check: string; rule_id: string | null; part_no: string | null; message: string; status?: string; status_a?: string; status_b?: string; was?: string | null; now?: string | null }
export interface SummaryFinding { status: string; rule_id: string | null; check: string; message: string }
export interface DocRow { id: string; label: string; depends_on: string[]; status: "OUT_OF_DATE" | "UP_TO_DATE"; changed_inputs: string[]; reasons: { input: string; detail: string }[]; rule_id: string }
export interface ReleasedPackage { design_id: number; number: number; state: string; record_sha256: string | null; frozen: boolean; note: string;
  files_to_reissue: { path: string; document_id: string; sha256: string | null }[]; files_still_valid: { path: string; document_id: string }[]; unmapped_files: string[] }
export interface ToolRow { tool_id: string; kind: string; family: string; status: string; reason: string; parts_a: string[]; parts_b: string[]; rule_id: string; rework_cost_eur?: number | null }
export interface CarryOffer { id: string; store: "moulding" | "production" | "cnc"; part_no: string; choice: Record<string, unknown>; state: "offered" | "already_present" | "overwrites_existing";
  existing_on_new: Record<string, unknown> | null; default_selected: boolean; within_tolerance_only: boolean; qty_changed: boolean; rule_id: string; geometry_sha: string | null }
export interface CarryWithheld { store: string; part_no: string | null; reason: string; rule_id: string }
export interface CarryOver { rule_id: string; require_person_confirmation: boolean; default_selected: boolean; offers: CarryOffer[]; withheld: CarryWithheld[] }
export interface Comparison {
  format: string; comparison_sha: string; disclaimer: string; rule_ids: string[];
  a: { id: number; number: number; state: string; method: string; ruleset_id: string | null }; b: { id: number; number: number; state: string; method: string; ruleset_id: string | null };
  parts: { counts: Record<string, number>; rows: PartRow[]; tolerances: Record<string, number>; rule_id: string };
  options: { option: string; a: unknown; b: unknown }[];
  mass_cg: { available: boolean; rule_id: string; reason?: { code: string; message: string; hint: string }; note?: string; total_mass_g?: Delta; cg_x_mm?: Delta; cg_y_mm?: Delta; cg_z_mm?: Delta; cg_pct_mac?: Delta; findings: SummaryFinding[] };
  /** findings are design + balance (CG) checks; balance_a / balance_b say whether the balance check ran in each version */
  findings: { new: FindingRow[]; resolved: FindingRow[]; changed: FindingRow[]; counts_a: Record<string, number>; counts_b: Record<string, number>;
              scope?: string; balance_a?: BalanceRan | null; balance_b?: BalanceRan | null };
  bom: { counts: Record<string, number>; rows: { part_no: string; name: string | null; status: string; qty_a: number | null; qty_b: number | null; changes: Record<string, { a: unknown; b: unknown }> }[] };
  cost: { basis: string; note: string; per_currency: { currency: string; a: number; b: number; delta: number }[]; unpriced_purchased_parts_a: string[]; unpriced_purchased_parts_b: string[] };
  tooling: { rule_id: string; tool_count_a: number; tool_count_b: number; affected: ToolRow[]; pending_choices: { tool_id: string; kind: string; family: string; reason: string; parts: string[]; rule_id: string }[]; eur_values_reported: boolean; basis: string; unaffected_tool_count: number; rework_total_eur?: number };
  documents: { rule_id: string; changed_inputs: Record<string, string[]>; documents: DocRow[]; out_of_date_count: number; released_packages: ReleasedPackage[] };
  carry_over: CarryOver; summary: { findings: SummaryFinding[]; release_policy: { rule_id: string; block_release_with_open_change_request: boolean } };
}
export interface CarryResult { applied: { store: string; part_no: string; overwrote: boolean }[]; skipped_already_present: number; new_design_id: number; confirmed_by: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: ChgError = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
    try {
      const j = await r.json(); const d = j.detail;
      if (d && typeof d === "object" && "code" in d) e = { status: r.status, code: d.code, message: d.message, hint: d.hint ?? "" };
      else e.message = typeof d === "string" ? d : JSON.stringify(d);
    } catch { /* keep the status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
const json = (method: string, body?: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
export const errText = (e: unknown) => { const x = e as Partial<ChgError>; return x?.code ? `${x.code}: ${x.message} ${x.hint ?? ""}`.trim() : (e as Error)?.message ?? String(e); };

export const changeApi = {
  meta: () => req<ChgMeta>("/api/change-requests/meta"),
  list: (pid: number) => req<ChangeRequest[]>(`/api/projects/${pid}/change-requests`),
  get: (id: number) => req<ChangeRequest>(`/api/change-requests/${id}`),
  create: (did: number, b: ChangeRequestIn) => req<ChangeRequest>(`/api/designs/${did}/change-requests`, json("POST", b)),
  patch: (id: number, b: { status?: string; new_design_id?: number; note?: string; updated_by?: string }) => req<ChangeRequest>(`/api/change-requests/${id}`, json("PATCH", b)),
  newVersion: (id: number, created_by: string) => req<{ change_request: ChangeRequest; design: { id: number; number: number } }>(`/api/change-requests/${id}/new-version`, json("POST", { created_by })),
  compareDesigns: (a: number, b: number) => req<Comparison>(`/api/designs/${a}/compare/${b}`),
  compareCr: (id: number, updated_by: string, new_design_id?: number) => req<{ change_request: ChangeRequest; comparison: Comparison }>(`/api/change-requests/${id}/compare`, json("POST", { updated_by, new_design_id })),
  comparison: (id: number) => req<{ change_request: ChangeRequest; comparison: Comparison; matches_stored_sha: boolean | null }>(`/api/change-requests/${id}/comparison`),
  confirmCarry: (id: number, items: { store: string; part_no: string }[], confirmed_by: string, note: string) =>
    req<CarryResult>(`/api/change-requests/${id}/carry-choices`, json("POST", { items, confirmed_by, note })),
  reportUrl: (id: number, format: "md" | "html" | "csv" | "xlsx") => `/api/change-requests/${id}/report?format=${format}`,
  compareUrl: (a: number, b: number, format: "md" | "html" | "csv" | "xlsx") => `/api/designs/${a}/compare/${b}?format=${format}`,
};
export interface BalanceRan { status: "checked" | "not_checked"; code: string | null; error: string | null }
