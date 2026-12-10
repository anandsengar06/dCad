// Fill in real rule values: GET/POST /api/rules/values... (backend/dronecad/app/rule_values_service.py).
// One person enters each value with its source; the server validates it like the rule loader and writes the file on Apply.

export interface RvError { status: number; code: string; message: string; hint: string; issues?: RvIssue[] }
export interface RvIssue { code: string; message: string; hint: string; severity?: string; rule_id?: string | null; field?: string; path?: string; line?: number | null }
/** recorded_as: the name stored with each value; name_field: show the optional "Your name" box (auth off / desktop owner). */
export interface RvYou { recorded_as: string; name_field: boolean; mode: string }
export interface RvFileInfo { file: string; status: "PLACEHOLDER" | "RELEASED"; file_version: string; description: string; total: number; confirmed: number;
  placeholders_left: number; release: { allowed: boolean; code: string | null; reason: string } }
export interface RvOverview { ruleset_id: string; disclaimer: string; mode: string; you: RvYou; files: RvFileInfo[];
  totals: { files: number; released: number; values: number; confirmed: number } }
export interface RvConfirmation { rule: string; field: string; value: string; unit: string; source: string; entered_by: string; entered_at: string; change_id: string }
export interface RvValue { file: string; rule_id: string; rule_version: number; rule_description: string; field: string; path: string; value: number | string;
  unit: string; unit_suffix: string; line: number; placeholder: boolean; confirmed: RvConfirmation | null; confirmation_outdated: RvConfirmation | null;
  used_by_designs: number }
export interface RvEdit { rule_id: string; field: string; old: number | string; new: string; unit: string; source: string; path?: string }
export interface RvRuleChange { rule_id: string; kind: string; file: string; fields: Record<string, { old: unknown; new: unknown }> }
export interface RvImpact { method: string; designs_checked: number; note: string;
  designs_affected: { design_id: number; project_id: number; number: number; affected_parts: { part_no: string; name: string }[]; design_level_rules: { rule_id: string }[] }[] }
export interface RvChange { id: number; change_id: string; kind: "values" | "release"; file: string; status: "APPLIED";
  edits: RvEdit[]; reason: string; author: string; created_at: string; base_ruleset_id: string; base_file_version: string;
  preview: { rule_changes?: RvRuleChange[] } | null; applied_ruleset_id: string | null; applied_file_version: string | null;
  from_ruleset_id?: string; ruleset_id?: string }
export interface RvFile extends RvFileInfo { ruleset_id: string; disclaimer: string; you: RvYou; values: RvValue[]; changes: RvChange[] }
export interface RvPreview { valid: boolean; issues: RvIssue[]; rule_changes: RvRuleChange[]; affected_parts: RvImpact | null; text_diff: string;
  base_ruleset_id: string; candidate_ruleset_id: string | null; candidate_note?: string; edits: RvEdit[] }
/** expected: the value shown on the page; the server refuses with RULE_VALUES_STALE if the file changed meanwhile. */
export interface EditIn { rule_id: string; field: string; value: string; source: string; expected?: string }

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    const e: RvError = { status: r.status, code: "", message: r.statusText, hint: "" };
    try {
      const j = await r.json();
      const d = j.detail;
      if (d && typeof d === "object" && !Array.isArray(d)) Object.assign(e, { code: d.code ?? "", message: d.message ?? "", hint: d.hint ?? "", issues: d.issues });
      else if (typeof d === "string") {
        const m = /^([A-Z][A-Z0-9_]{2,}):\s*([\s\S]*?)(?:\s+Hint:\s*([\s\S]*))?$/.exec(d.trim());
        if (m) Object.assign(e, { code: m[1], message: m[2], hint: m[3] ?? "" }); else e.message = d;
      } else if (Array.isArray(d)) e.message = d.map((x: { msg?: string; loc?: unknown[] }) => `${(x.loc ?? []).join(".")}: ${x.msg}`).join("; ");
    } catch { /* not JSON */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}

export const rvApi = {
  overview: () => call<RvOverview>("/api/rules/values"),
  file: (file: string) => call<RvFile>(`/api/rules/values/file?file=${encodeURIComponent(file)}`),
  preview: (file: string, edits: EditIn[], name: string) => call<RvPreview>("/api/rules/values/preview", "POST", { file, edits, name }),
  apply: (file: string, edits: EditIn[], reason: string, name: string) => call<RvChange>("/api/rules/values/apply", "POST", { file, edits, reason, name }),
  release: (file: string, reason: string, name: string) => call<RvChange>("/api/rules/values/release", "POST", { file, reason, name }),
  changes: (file?: string) => call<RvChange[]>(`/api/rules/values/changes${file ? `?file=${encodeURIComponent(file)}` : ""}`),
};

/** Splits a 'CODE: message Hint: hint' reason (from release checks) into its parts. */
export function splitReason(reason: string): { code: string; message: string; hint: string } {
  const m = /^([A-Z][A-Z0-9_]{2,}):\s*([\s\S]*?)(?:\s+Hint:\s*([\s\S]*))?$/.exec((reason ?? "").trim());
  return m ? { code: m[1], message: m[2], hint: m[3] ?? "" } : { code: "", message: reason ?? "", hint: "" };
}
