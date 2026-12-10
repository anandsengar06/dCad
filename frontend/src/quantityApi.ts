// Project monthly quantity -> process per part (docs/MONTHLY_QUANTITY.md). Same error shape as api.ts.
import type { TechReason, Verdict } from "./techniquesApi";

export interface QtyBand { id: string; label: string; rule_id: string; rule_version: number; from_per_month: number; to_per_month: number; reason: string }
export interface QtyTooling {
  process: string; rule_id: string; machine: string; tooling_cost_min_eur: number; tooling_cost_max_eur: number; tooling_lead_time_weeks: number;
  tool_life_shots_count: number; cavities_count: number; tool_life_months_at_quantity: number | null; basis: string;
}
export interface QtyRec {
  part_class: string; units_per_month: number; band: QtyBand;
  technique: { id: string; label: string; rule_id: string; rule_version: number; process_family: string; verdict: Verdict; reasons: TechReason[];
    generator_method: string; tooling_required: boolean; lead_time_class: string };
  make_with: { id: string; label: string; rule_id: string; generator_method: string } | null;
  sentence: string; note: string | null; tooling: QtyTooling[];
  composite: { rule_id: string; variant: string; units_per_month: number; technique: { id: string; label: string; rule_id: string; verdict: Verdict }; above_limit: boolean; max_units_per_month: number; sentence: string } | null;
}
export interface QtyRecommendation { ruleset_id: string; placeholder: boolean; units_per_month: number; composite_units_per_month: number; recommendations: QtyRec[]; disclaimer: string }
export interface QtyStored { units_per_month: number; composite_units_per_month: number; set_by: string; set_at: string; note: string; previous_units_per_month: number | null; rule_id: string }
export interface QtyFollows { basis: string; override: boolean; recommended_technique_id?: string; band_rule_id?: string; chosen_technique_id?: string }
export interface QtyPart {
  upload_id: number; filename: string; part_no: string | null; name: string; source_class: string | null; part_class: string | null; confirmed: boolean;
  recommendation: QtyRec | null; error: { code: string; message: string; hint: string } | null;
  current: { technique_id: string; by: string; at: string; source: string } | null; follows: QtyFollows | null; uncovered: boolean;
}
export interface QtyOverride { target_kind: string; target_id: number; part_no: string; chosen_technique_id: string; recommended_technique_id: string; band_rule_id: string; units_per_month: number; sentence: string; note: string; by: string; at: string }
export interface QtyView {
  project_id: number; set: boolean; quantity: QtyStored | null; disclaimer: string; note: string;
  rules: { rule_id: string; rule_version: number; min_per_month: number; max_per_month: number; composite_rule_id: string; composite_max_per_month: number; placeholder: boolean } | null;
  bands: (QtyBand & { processes: Record<string, { id: string; label: string; rule_id: string }> })[];
  parts: QtyPart[]; overrides: QtyOverride[]; error: { code: string; message: string; hint: string } | null;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw { status: r.status, message: msg };
  }
  return r.json() as Promise<T>;
}

export const qtyApi = {
  view: (pid: number) => req<QtyView>(`/api/projects/${pid}/monthly-quantity`),
  set: (pid: number, body: { units_per_month: number; composite_units_per_month?: number | null; updated_by: string; note?: string }) =>
    req<QtyView>(`/api/projects/${pid}/monthly-quantity`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  clear: (pid: number) => req<QtyView>(`/api/projects/${pid}/monthly-quantity`, { method: "DELETE" }),
  recommend: (units: number, partClass?: string | null, composite?: number | null) => {
    const p = new URLSearchParams({ units_per_month: String(units) });
    if (partClass) p.set("part_class", partClass);
    if (composite) p.set("composite_units_per_month", String(composite));
    return req<QtyRecommendation>(`/api/monthly-quantity/recommend?${p}`);
  },
};
