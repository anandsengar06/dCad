// Inspection and quality plan API (characteristics, stacks, sampling, control plan, FAI form). Own module; same error shape as api.ts.
import type { Finding } from "./api";

export type QTarget = "upload" | "design";
export type QClass = "critical" | "major" | "minor";
export interface QGauge { gauge: string | null; gauge_type?: string; data?: string; rule_id: string | null; ratio: number | null; required_accuracy: number | null; rule: string | null; note: string }
export interface QChar {
  id: string; key: string; part_no: string; part_name: string; kind: string; name: string; classification: QClass; classification_rule_id: string | null;
  measurement: string; unit: string; nominal: number | null; tol_minus: number | null; tol_plus: number | null; lower: number | null; upper: number | null;
  band: number | null; tolerance_source: string; capability: string; process: string | null; location_mm: (number | null)[] | null; datum_refs: string;
  stage: string; station: string; checkpoint?: string; gauge: QGauge; fai_gauge: QGauge; rule_ids: string[]; notes: string[]; reclassified?: boolean;
  frequency: string; lot_size: number; sample: null | { sample_size: number; accept: number; reject: number; hundred_percent: boolean };
  spc: null | { chart: string; subgroup_size: number; every_parts: number; subgroups_per_month: number; cpk_target: number; gauge: string | null };
}
export interface QContributor { label: string; characteristic: string | null; nominal: number; tol: number; sensitivity: number; share_rss_pct: number; one_sided?: boolean }
export interface QStack {
  id: string; rule_id: string; status: "PASS" | "WARN" | "FAIL" | "NOT_APPLICABLE"; name?: string; message: string; suggested_fix?: string;
  nominal?: number; worst_case?: number; rss?: number; wc_min?: number; wc_max?: number; rss_min?: number; rss_max?: number;
  lower_limit?: number | null; upper_limit?: number | null; wc_margin_low?: number | null; wc_margin_high?: number | null;
  rss_margin_low?: number | null; rss_margin_high?: number | null; dominant?: string[]; contributors: QContributor[]; instances: { parts: string[] }[]; rule_ids: string[];
}
export interface QClassPlan { classification: QClass; rule_id: string; final_inspection: string; inspection_level: string; aql_pct: number; in_process_every: number;
  first_off: number; spc_chart: string; subgroup_size: number; subgroup_every: number; cpk_target: number; gauge_rr_max_pct: number; gauge_rr_marginal_pct: number;
  reaction_plan: string; count: number }
export interface QCheckpoint { id: string; station: string; station_name: string; stage: string; part_no: string | null; title: string; characteristic_ids: string[];
  classification: QClass; frequency: string; gauges: string[]; reaction_plan: string; rule_ids: string[] }
export interface QChoices { volume_per_month?: number | null; class_overrides: Record<string, QClass>; accepted: boolean; note: string; by?: string; at?: string }
export interface QualityPlan {
  disclaimer: string; ruleset_id: string; placeholder_rules: boolean; target: { kind: string; id: number; title: string };
  volume: { aircraft_per_month: number; aircraft_per_year: number; interval_factor: number; lots_per_month: number; deliveries_per_month: number };
  summary: { characteristics: number; critical: number; major: number; minor: number; checkpoints: number; spc_characteristics: number;
    stacks: Record<string, number>; findings: Record<string, number> };
  characteristics: QChar[]; stacks: QStack[]; class_plans: QClassPlan[];
  sampling_by_volume: { aircraft_per_month: number; production_lot_per_aircraft_item: number; classes: Record<QClass, { sample_size: number | null; accept: number | null; reject: number | null; hundred_percent: boolean; code_letter: string | null; in_process_every: number }> }[];
  spc: { characteristic: string; name: string; part_no: string; subgroup_size: number; every_parts: number; subgroups_per_month: number; cpk_target: number; gauge: string | null }[];
  gauge_rr: { gauge: string; text: string; characteristics: string[] }[];
  incoming: { category: string; rule_id: string; certificate: string; checks: string[]; parts: string[]; frequency: string }[];
  tooling: { part_no: string; process: string; tool_class: string; rule_id: string; tool_life_shots: number; shots_per_month: number; wear_check_every_shots: number; first_off: string }[];
  checkpoints: QCheckpoint[]; checkpoint_scheme: { format: string; regex: string; stability: string };
  datums: { part_no: string; category: string; datums: { label: string; feature: string; description: string }[]; notes: string[] }[];
  findings: (Finding & { check: string })[]; choices: QChoices | null; notes: string[]; rule_ids_used: string[];
  first_article: { rule_id: string; triggers: string[]; count: number };
}
export type QFormat = "md" | "csv" | "characteristics_csv" | "fai_html" | "fai_md";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw { status: r.status, message: msg };
  }
  return r.json() as Promise<T>;
}

const base = (t: QTarget, id: number) => `/api/${t === "upload" ? "uploads" : "designs"}/${id}/quality`;
function qs(vpm?: number, format?: string): string {
  const p = new URLSearchParams();
  if (vpm != null && Number.isFinite(vpm) && vpm > 0) p.set("volume_per_month", String(vpm));
  if (format) p.set("format", format);
  const s = p.toString();
  return s ? "?" + s : "";
}

export const qualityApi = {
  plan: (t: QTarget, id: number, vpm?: number) => req<QualityPlan>(base(t, id) + qs(vpm)),
  exportUrl: (t: QTarget, id: number, vpm: number | undefined, format: QFormat) => base(t, id) + qs(vpm, format),
  save: (t: QTarget, id: number, body: Omit<QChoices, "by" | "at"> & { updated_by: string }) =>
    req<{ current: QChoices; history: QChoices[] }>(base(t, id) + "/choices", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
