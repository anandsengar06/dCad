// Moulding checks (parting line, draft, gates / flow, clamp, shrink, ejection) and tooling list API. Same error shape as api.ts.
import type { Finding } from "./api";

export type Target = "upload" | "design";
export interface MRegion { id: string; area_mm2: number; centre_mm: number[]; bbox_mm: number[]; triangles: number }
export interface SideAction extends MRegion { action: "slide" | "lifter"; direction: string; free_pct: number }
export interface DraftDef extends MRegion { min_draft_deg: number; required_deg: number; half: string; planar: boolean; surface: string }
export interface Gate { id: string; location_mm: number[]; flow_length_mm: number; flow_ratio: number | null; within_limit: boolean | null; placement: string }
export interface Tooling {
  cavities_per_part: number; cavities_total: number; layout: string; mould_mm: number[]; mould_weight_kg: number; tools: number; cycle_s: number | null;
  clamp_force_n?: number; clamp_force_t?: number; shot_weight_g?: number; press?: string | null; spi_class: string; slides: number; lifters: number;
  tooling_eur_estimate: [number, number] | null; tooling_lead_time_weeks: number | null; status: string; notes: string[];
  cycles_per_tool_over_amortisation: number; amortisation_months: number; machine_loading_pct: number | null;
  press_rejections?: { press: string; reasons: string[] }[];
}
export interface MouldPart {
  part_no: string; name: string; family: "injection" | "foam" | "composite"; material_id: string | null; material_rule_id: string | null; qty: number;
  pull: { axis: string; chosen_by: string; rule: string; candidates: { axis: string; undercut_area_mm2: number; min_draft_deg: number }[] };
  eject: string; eject_info: { chosen_by: string }; finish: string; selection_reason: string;
  geometry: { extents_mm: number[]; volume_cm3: number | null; nominal_wall_mm: number | null; watertight: boolean; triangles: number };
  parting: { axis: string; core_half: string; cavity_half: string; length_mm: number; planar: boolean; level_mm: number | null; level_range_mm: number | null;
    loops: { id: string; role: string; length_mm: number; centre_mm: number[] }[]; rule_id: string };
  side_actions: SideAction[]; undercut_area_mm2: number;
  shut_offs: { id: string; kind: string; centre_mm: number[] | null; risk: string; wall_min_draft_deg: number | null; perimeter_mm: number }[];
  draft: { rule_id: string; required_deg: { polished: number; textured: number }; cosmetic_side: string; min_draft_deg: number | null;
    deficient_area_mm2: number; deficiencies: DraftDef[]; deficiency_count: number; histogram: { from_deg: number; to_deg: number; area_mm2: number }[] };
  projected_area_mm2: number;
  gating?: { gate_count: number; gates: Gate[]; nominal_wall_mm: number | null; max_flow_length_ratio: number | null; worst_flow_ratio: number | null;
    weld_lines: { id: string; kind: string; location_mm: number[] }[]; fill_volume_cm3: number | null; part_mass_g: number | null; flow_method: string; material_rule_id: string | null };
  foam?: { min_wall_mm: number; max_thickness_mm: number; wall_p10_mm: number | null; wall_p90_mm: number | null; wall_variation_ratio: number;
    fill_guns: { id: string; location_mm: number[]; direction: string }[]; orientation_hints: string[]; rule_id: string };
  ejection?: { pins: { id: string; location_mm: number[]; diameter_mm: number }[]; pin_diameter_mm: number | null; push_direction: string; status: string; message: string; rule_id: string };
  shrink?: { shrink_pct: number; scale_factor: number; rule_id: string; convention: string; key_dimensions: { dimension: string; part_mm: number; cavity_mm: number; change_mm: number }[] };
  warpage?: { ratio: number; limit: number; status: string; rule_id: string; shrink_over_length_mm: number | null };
  tooling: Tooling;
  wall_map?: WallMap; vents?: Vents;
  draft_correction?: { status: string; code?: string; message: string; hint?: string; change_id?: string; volume_before_mm3?: number; volume_after_mm3?: number;
    volume_delta_mm3?: number; faces_changed_count?: number; max_vertex_move_mm?: number };
  findings: Finding[]; summary: { PASS: number; WARN: number; FAIL: number }; rule_ids_used: string[];
}
export interface ToolRow {
  mould_id: string; parts: string[]; kind: string; family: string; material_id: string | null; pull_axis: string; cavities_total: number; cavities_per_part: number;
  tools: number; slides: number; lifters: number; mould_mm: number[]; mould_weight_kg: number; spi_class: string; press: string | null; clamp_force_t: number | null;
  shot_weight_g: number | null; cycle_s: number | null; tooling_eur_estimate: [number, number] | null; lead_time_weeks: number | null; status: string; notes: string[]; rule_ids: string[];
}
export interface Choice { pull?: string; eject?: string; finish?: string; process?: string | null; material?: string | null; draft_fix?: boolean; note?: string; by: string; at: string }
export interface MouldingReport {
  disclaimer: string; ruleset_id: string; placeholder_rules: boolean; volume: { aircraft_per_month: number }; parts: MouldPart[];
  not_moulded: { part_no: string; name: string; reason: string }[]; tooling_list: ToolRow[];
  totals: { moulds: number; tools: number; slides: number; lifters: number; tooling_eur_estimate: [number, number]; mould_weight_kg: number };
  rule_ids_used: string[]; choices: Record<string, Choice>; selected_part: string | null;
}
export interface ViewerData {
  part_no: string; axis: string; core_half: string; legend: Record<string, string>; positions: number[] | null; classes: number[] | null; note: string;
  gates: number[][]; weld_lines: number[][]; fill_guns: number[][]; ejectors: number[][]; parting_segments_mm: number[][]; bbox_mm: number[];
  side_actions: { id: string; centre_mm: number[]; action: string; direction: string }[];
  draft_rule?: { rule_id: string; required_deg: { polished: number; textured: number } };
  wall_rule?: { rule_id: string; min_wall_mm: number; max_wall_mm: number; status: string } | null;
  thin_spots?: number[][]; thick_spots?: number[][];
  draft_deg?: number[] | null; required_deg?: number[] | null; wall_mm?: number[] | null;
}
export interface WallSpot { location_mm: number[]; wall_mm: number }
export interface WallMap {
  rule_id: string; rule_version?: string; min_wall_mm: number; max_wall_mm: number; max_wall_variation_ratio: number; samples: number; valid: number;
  status: "measured" | "unknown"; min_mm: number | null; max_mm: number | null; p10_mm: number | null; median_mm: number | null; p90_mm: number | null;
  variation_ratio: number | null; thin_pct: number | null; thick_pct: number | null; thin_spots: WallSpot[]; thick_spots: WallSpot[]; note: string; method: string;
}
export interface Vents { rule_id: string; kind: string; count: number; size_mm: number; note: string; parting_line_vents?: number; weld_line_vents?: number; per_half?: number; locations_mm: number[][] }
export interface PackIssue { part_no: string; name: string; check: string; rule_id: string | null; status: "WARN" | "FAIL"; plain: string; message: string;
  suggested_fix: string; location_mm: number[] | null; count: number; also_rule_ids?: string[] }
export interface MouldPack {
  status: "ready" | "needs_attention" | "no_moulded_parts"; attention_count: number; fail_count: number; top_issues: PackIssue[]; issues: PackIssue[]; problem_count?: number;
  parts: { part_no: string; name: string; family: string; status: string; attention_count: number; pull_axis: string; eject: string; parting_planar: boolean | null; draft_accepted: boolean }[];
  files: string[]; folder: string; placeholder_rules: boolean; placeholder_note: string; disclaimer: string; wording: string; rule_id: string;
  summary_format: string; written: boolean; notes?: Record<string, string>; rule_ids_used: string[];
}
export interface MQuery { part?: string; pull?: string; eject?: string; finish?: string; draft_fix?: boolean; volume_per_month?: number }
export interface ChoiceIn { part_no: string; pull: string; eject: string; finish: string; process?: string | null; material?: string | null; draft_fix: boolean; note?: string; accepted_by: string }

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

const base = (t: Target, id: number) => `/api/${t === "upload" ? "uploads" : "designs"}/${id}/moulding`;
function qs(q: MQuery, format?: string): string {
  const p = new URLSearchParams();
  if (q.part) p.set("part", q.part);
  if (q.pull) p.set("pull", q.pull);
  if (q.eject) p.set("eject", q.eject);
  if (q.finish) p.set("finish", q.finish);
  if (q.draft_fix != null) p.set("draft_fix", String(q.draft_fix));
  if (q.volume_per_month != null && Number.isFinite(q.volume_per_month)) p.set("volume_per_month", String(q.volume_per_month));
  if (format) p.set("format", format);
  const s = p.toString();
  return s ? "?" + s : "";
}

export const mouldingApi = {
  report: (t: Target, id: number, q: MQuery) => req<MouldingReport>(base(t, id) + qs(q)),
  viewer: (t: Target, id: number, q: MQuery) => req<ViewerData>(base(t, id) + "/viewer" + qs(q)),
  exportUrl: (t: Target, id: number, q: MQuery, format: "md" | "csv") => base(t, id) + qs(q, format),
  zipUrl: (t: Target, id: number) => base(t, id) + "/export",
  pack: (t: Target, id: number) => req<MouldPack>(base(t, id) + "/pack"),
  save: (t: Target, id: number, body: ChoiceIn) => req<{ part_no: string; current: Choice; history: Choice[] }>(base(t, id) + "/choices",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
