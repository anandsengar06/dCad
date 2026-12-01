// Production plan (DFM + cost/capacity estimates) API. Kept in its own module; same error shape as api.ts.
import type { Finding } from "./api";

export type Target = "upload" | "design";
export interface ProdFinding extends Finding { process: string | null }
export interface ProdCost {
  computed: boolean; reason?: string; material_id?: string; mass_g?: number; unit_eur?: [number, number]; unit_mid_eur?: number;
  tooling_eur?: [number, number]; tool_sets?: number; machines_needed?: number; cycle_s?: number; machine_loading_pct?: number | null;
  material_eur?: number; machine_eur?: number; labour_eur?: number; variable_eur?: number; parts_per_month?: number;
  tooling_lead_time_weeks?: number; below_economic_batch?: boolean;
}
export interface ProdOption { process: string; family: string; intended_use: string; rule_id: string; rule_version: number;
  status: "feasible" | "feasible_with_changes" | "infeasible"; findings: ProdFinding[]; cost: ProdCost; notes: string[]; tolerance_mm: number }
export interface BreakEven { a: string; b: string; aircraft_per_month: number; below: string; above: string; text: string }
export interface Region { area_mm2: number; min_value: number; centre_mm: number[]; bbox_mm: number[] }
export interface ProdPart {
  part_no: string; name: string; qty: number; kind: string; make_buy: "make" | "buy"; category: string; chosen_process: string | null;
  reason: string; rule_id?: string; ranking: string[]; options: ProdOption[]; break_even: BreakEven[]; notes: string[];
  geometry: null | { extents_mm: number[]; volume_cm3: number | null; wall: { min_mm: number | null; p10_mm: number | null; median_mm: number | null; p90_mm: number | null };
    plate: boolean; plate_thickness_mm: number; tube: { od_mm: number; id_mm: number; length_mm: number; kind: string } | null; pull_axis: string;
    min_draft_deg: number; undercut_area_mm2: number; low_draft_regions: Region[]; undercut_regions: Region[]; notes: string[] };
}
export interface Scenario { aircraft_per_month: number; parts_cost_eur_per_aircraft: [number, number]; tooling_eur: [number, number]; tool_sets: number;
  takt_min: number; operators_on_line: number; headcount_all_shifts: number; assembly_labour_eur_per_aircraft: number; not_costed: string[] }
export interface Fixture { id: string; kind: string; parts: string[]; joints: number; quantity_in_loop: number; reason: string }
export interface ProductionPlan {
  disclaimer: string; ruleset_id: string; placeholder_rules: boolean; volume: { aircraft_per_month: number; aircraft_per_year: number };
  preferred_process: string | null; pull: string; parts: ProdPart[]; scenarios: Scenario[]; mirror_pairs: string[][];
  totals: Scenario & { note: string; by_process: { process: string; parts: number; tool_sets: number; machines_needed: number; tooling_eur: [number, number] }[] };
  assembly: { rule_id: string; joints: { bonded_or_joined: number; fastened: number; method: string }; labour_h_per_aircraft: number; takt_min: number;
    operators_on_line: number; headcount_all_shifts: number; fixtures: Fixture[]; formula: string };
  processes: { id: string; rule_id: string; family: string; intended_use: string; machine: string; tooling_eur: [number, number]; tooling_lead_time_weeks: number; tolerance_mm: number }[];
  assumptions: { plant: Record<string, number | string>; cost_model: string; excluded: string; materials_gap: string; stored: null | Record<string, any> };
  rule_ids_used: string[]; notes?: string[];
}
export interface ProdQuery { volume_per_month?: number; process?: string; pull?: string }
export interface Assumptions { volume_per_month: number; process?: string | null; material?: string | null; pull: string; note?: string; updated_by: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw { status: r.status, message: msg };
  }
  return r.json() as Promise<T>;
}

const base = (t: Target, id: number) => `/api/${t === "upload" ? "uploads" : "designs"}/${id}/production`;
function qs(q: ProdQuery, format?: string): string {
  const p = new URLSearchParams();
  if (q.volume_per_month != null && Number.isFinite(q.volume_per_month)) p.set("volume_per_month", String(q.volume_per_month));
  if (q.process) p.set("process", q.process);
  if (q.pull) p.set("pull", q.pull);
  if (format) p.set("format", format);
  const s = p.toString();
  return s ? "?" + s : "";
}

export const productionApi = {
  plan: (t: Target, id: number, q: ProdQuery) => req<ProductionPlan>(base(t, id) + qs(q)),
  exportUrl: (t: Target, id: number, q: ProdQuery, format: "md" | "csv") => base(t, id) + qs(q, format),
  save: (t: Target, id: number, body: Assumptions) => req<{ current: Assumptions & { by: string; at: string }; history: unknown[] }>(
    base(t, id) + "/assumptions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
