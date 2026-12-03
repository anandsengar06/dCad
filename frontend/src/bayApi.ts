// Battery / payload bay sizing and fit check API (WP-B1). Errors carry the server's code + message + hint.
export interface BayError { status: number; code: string; message: string; hint: string }
export type BayStatus = "PASS" | "WARN" | "FAIL" | "INFO";
export type Box = { min: number[]; max: number[] };

export interface BayPreset { id: string; kind: "battery" | "payload"; name: string; rule_id: string; mass_g: number; dimensions_mm: number[]; cg_offset_mm: number[];
  cell_format: string | null; connectors: string[]; sections: string[]; mass_range_g: number[] | null }
export interface BayConnector { id: string; rule_id: string; use: string; name: string; footprint_known: boolean; verified: boolean }
export interface BayPresets { ruleset_id: string; placeholder_rules: boolean; components: BayPreset[]; connectors: BayConnector[];
  defaults: { is_rule: boolean; payload_mass_range_g: number[]; batteries_swappable: boolean; note: string };
  retention: { rule_id: string; choices: string[]; default: string }; wire_classes: { id: string; label: string }[]; processes: string[]; epp_clearance_status: string;
  canopy: { rule_id: string; directions: string[] } | null; tray: { rule_id: string; max_tray_travel_mm: number }; disclaimer: string }

export interface BayFinding { check: string; status: BayStatus; rule_id: string | null; rule_version: number | null; message: string; suggested_fix: string; details: Record<string, any> }
export interface FitRow { key: string; label: string; box_mm: Box; size_mm: number[]; swept: boolean; rule_id: string; fits: boolean; margins_mm: Record<string, number | null>;
  worst_station_x_mm: number | null; outside_host_x_mm: number[]; overlap_area_mm2: number; worst_margin_mm: number | null }
export interface CgSummary { total_mass_g: number; cg_mm: number[]; cg_pct_mac: number | null; no_mac_reason: string | null;
  design_target: null | { target_x_mm: number; band_x_mm: number[]; error_mm: number; within_tolerance: boolean; verdict: string; rule_id: string } }
export interface TrayCase { key: string; status: string; reason?: string; band_mm?: number[]; band_rule_id?: string; band_basis?: string; window_mm?: number[]; reachable_mm?: number[] | null;
  feasible?: boolean; needed_x_mm?: number | null; move_mm?: number | null; cg_x_mm?: number; total_mass_g?: number; mass_g?: number }
export interface Tray { rule_id: string; status: string; reason?: string; max_tray_travel_mm: number; detent_pitch_mm: number; wanted_x_mm: number; cases: TrayCase[];
  travel_needed_mm: number | null; range_x_mm: number[] | null; common_window_mm: number[] | null; within_max_travel?: boolean; detent_positions_count?: number; swappable: boolean; basis_note: string }
export interface Harness { rule_id: string; straight_line_mm: number; routed_mm: number; travel_added_mm: number; slack_pct: number; length_mm: number; max_run_mm: number; within_max_run: boolean;
  bend_radius_mm: number; bends: number; wire_class: string; wire_mass_g: number; short_legs: { leg_axis: string; length_mm: number; needs_mm: number }[]; formula: string }
export interface CanopyRes { rule_id: string; direction: string; plan_axes: string[]; largest_item_mm: number[]; required_mm: number[]; given_mm: number[] | null; shortfall_mm: number[] | null;
  status: "PASS" | "FAIL" | "REPORT"; tray_travel_included_mm: number; candidates: { name: string; swollen_size_mm: number[] }[] }
export interface Overlap { name: string; kind: string; ref: string; before: string; after: string; overlap_mm: number[] }
export interface BayResult {
  disclaimer: string; ruleset_id: string; placeholder_rules: boolean; check_only: boolean; host_kind: string; scope: string; input_hash: string; cached: boolean;
  host: { source: string; wall_mm: number | null; note: string; interior_box_mm?: Box; outer_bounds_mm?: Box } | null;
  item: { name: string; kind: string; component_id: string | null; rule_id: string | null; user_defined: boolean; mass_g: number; dims_mm: number[] };
  inputs: { swappable: boolean; process: string; mass_cases: { key: string; mass_g: number }[]; mass_range_source: string | null; cg_position_mm: number[] };
  envelope: { pack_mm: number[]; body: Box; zone: Box | null; swept: null | { body: Box; zone: Box | null; travel_mm: number[] }; union_size_mm: number[]; retention: string; process: string;
    contributions: { face: string; rule_id: string; what: string; mm: number; kind: string }[]; margins_added_mm: Record<string, number>; notes: string[]; zone_info: Record<string, any> };
  fit: { status: string; rows: FitRow[]; no_longer_fits: Overlap[] };
  connectors: { id: string; role: string; checked: boolean; source: string | null; rule_id: string | null; footprint: { housing_mm: number[] } | null }[];
  cg: { before: CgSummary | null; after: Record<string, CgSummary>; delta_x_mm: Record<string, number | null>; delta_pct_mac: Record<string, number | null>; item_point_mass: string; note: string };
  tray: Tray; harness: Harness | null; canopy: CanopyRes | null; findings: BayFinding[]; flags: BayFinding[];
  counts: Record<BayStatus, number>; geometry_status: string; overall: string; overall_note: string; notes: string[];
}

export interface BayRequest {
  component_id?: string; custom?: Record<string, unknown>; position_mm: number[]; rotate_90?: boolean; swappable?: boolean; retention?: string | null; process?: string | null;
  mass_range_g?: number[] | null; connector_footprint_mm?: number[] | null; connector_check?: "require" | "skip"; available_mm?: Box | null; wall_mm?: number | null;
  harness?: { to_mm: number[]; wire_class?: string | null } | null; canopy?: { opening_length_mm?: number | null; opening_width_mm?: number | null; swap_direction?: string } | null;
  swap_candidates?: unknown[]; replace_point_mass?: string | null;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: BayError = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
    try {
      const d = (await r.json()).detail;
      if (d && typeof d === "object" && "code" in d) e = { status: r.status, code: d.code, message: d.message, hint: d.hint ?? "" };
      else e.message = typeof d === "string" ? d : JSON.stringify(d);
    } catch { /* keep the status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
export const errText = (e: unknown) => { const x = e as Partial<BayError>; return x?.code ? `${x.code}: ${x.message}${x.hint ? " Hint: " + x.hint : ""}` : (e as Error)?.message ?? String(e); };

export const bayApi = {
  presets: () => req<BayPresets>("/api/bay/presets"),
  check: (kind: "design" | "upload", id: number, body: BayRequest) =>
    req<BayResult>(`/api/${kind === "design" ? "designs" : "uploads"}/${id}/bay/check`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
