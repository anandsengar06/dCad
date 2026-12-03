// Swappable payload mode API (docs/PAYLOAD_SWAP.md). Own module; errors carry the server's CODE: message Hint text.
export type Status = "PASS" | "INFO" | "WARN" | "FAIL";
export interface Slot { slot_id: string; connector_id: string; role: "power" | "data" | "power_data"; blind_mate_required?: boolean; current_a?: number }
export interface Dims { length_mm: number; width_mm: number; height_mm: number }
export interface Interface {
  name: string; from_template?: string | null;
  mounting_pattern: { kind: string; face?: string; plate_length_mm?: number; plate_width_mm?: number; holes?: { u_mm: number; v_mm: number; diameter_mm: number }[] };
  mount_position_mm: [number, number, number]; cg_offset_mm: [number, number, number];
  connector_slots: Slot[]; aircraft_connector_slots: Slot[];
  mass_range_kg: [number, number]; uav_class_mass_range_kg: [number, number];
  keepout_mm: Dims | null; bay_envelope_mm: Dims | null; protocol_tag: string | null; bus_tag: string | null;
  replace_point_mass: string | null; battery_point_mass: string | null; tray_travel_limit_mm: number | null; ballast_arm_x_mm: number | null; notes: string;
  revision?: number; updated_by?: string; updated_at?: string;
}
export interface Option { name: string; mass_kg: number; cg_offset_mm: [number, number, number] | null; envelope_mm: Dims | null; current_a: number | null; notes: string }
export interface Template { id: string; rule_id: string; display_name: string; mass_range_kg: [number, number]; mounting_pattern: Interface["mounting_pattern"]; connector_slots: Slot[]; envelope_mm: Dims; protocol_tag: string | null; bus_tag: string | null }
export interface CatalogueConnector { id: string; rule_id: string; use: string; family: string; current_rating_a: number | null; footprint_known: boolean; verified: boolean; blind_mate: boolean }
export interface PayloadView {
  project_id: number; interface: Interface | null; options: Option[];
  defaults: { payload_mass_range_kg: [number, number]; uav_class_mass_range_kg: [number, number]; batteries_swappable: boolean; note: string };
  ruleset_id: string; disclaimer: string; templates: Template[]; mounting_kinds: { id: string; label: string }[]; connectors: CatalogueConnector[];
  rules_error?: { code: string; message: string; hint: string };
}
export interface Finding { check: string; status: Status; message: string; rule_id: string | null; rule_version: number | null; case: string | null; suggested_fix: string }
export interface CheckCell { status: Status; rule_id: string | null }
export interface ConnRow { slot_id: string; connector_id: string; role: string; connector_rule_id: string; current_a: number | null; rating_a: number | null; aircraft_slot_id: string | null; status: Status; notes: string[] }
export interface TableRow { case: string; kind: "min" | "max" | "option"; mass_g: number; payload_cg_mm: number[]; total_mass_g: number; cg_mm: number[]; cg_pct_mac: number | null;
  shift_from_base_mm: number; mass_headroom_g: number; in_uav_class_range: boolean; checks: Record<string, CheckCell>; verdict: Status; rule_ids: string[];
  tray: { window_mm: number[]; needed_x_mm: number; move_mm: number; compensation_needed: boolean } | null;
  ballast: { needed: boolean; mass_g: number | null; possible: boolean; within_max_ballast: boolean; new_total_mass_g: number; note?: string } | null; connectors: ConnRow[] }
export interface Band { name: string; rule_id: string | null; band_x_mm: number[]; feasible: boolean; min_g: number | null; max_g: number | null; unbounded: boolean; covers_swap_range: boolean | null; max_g_within_mass_limit?: number }
export interface SwapReport {
  input_hash: string; disclaimer: string; verdict: Status; required_checks: Record<string, string>; required_checks_not_pass: string[];
  base: { total_mass_g: number; cg_mm: number[]; cg_pct_mac: number | null; replaced_point_mass: { name: string; mass_g: number; x_mm: number } | null };
  mount: { position_mm: number[]; cg_offset_mm: number[]; payload_cg_x_mm: number };
  envelope: { rule_id: string; mass_rule_id: string; forward_limit_pct_mac: number; aft_limit_pct_mac: number; warn_margin_pct_mac: number; max_total_mass_g: number; forward_x_mm: number | null; aft_x_mm: number | null; warn_forward_x_mm: number | null; warn_aft_x_mm: number | null };
  design_target: null | { rule_id: string; target_x_mm: number; tolerance_mm: number; band_x_mm: number[] };
  mac: null | { length_mm: number; le_x_mm: number }; mass_range_kg: number[];
  range: null | { cg_x_min_mm: number; cg_x_max_mm: number; shift_mm: number; shift_pct_mac: number | null; cg_pct_mac_min: number | null; cg_pct_mac_max: number | null;
    stays_in_envelope: boolean | null; stays_inside_warn_margin: boolean | null; stays_in_target_band: boolean | null; monotone_note: string };
  allowed_payload_mass: { mount_x_mm: number; mass_limit_max_payload_g: number; per_band: Band[] };
  tray: { status: string; text?: string; battery: { name: string; mass_g: number; x_mm: number } | null; travel_needed_mm?: number; common_battery_x_mm?: number | null; travel_limit_mm?: number; travel_limit_source?: string; rule_id: string; note: string };
  ballast: { status: string; text?: string; rule_id: string; arm_x_mm?: number; max_ballast_g?: number };
  table: TableRow[]; findings: Finding[]; flags: { topic: string; rule_id: string; status: Status; text: string; required_signoff_role: string }[]; checklist_open: number;
  largest_envelope: null | { name: string; envelope_mm: Dims }; design_id: number; ruleset_id: string; placeholder_rules: string[]; applied: string;
  protocol_tag: string | null; bus_tag: string | null; tags_note: string;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* keep the status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}
const json = (method: string, body?: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });

export const payloadApi = {
  get: (pid: number) => req<PayloadView>(`/api/projects/${pid}/payload-interface`),
  putInterface: (pid: number, b: unknown) => req<PayloadView>(`/api/projects/${pid}/payload-interface`, json("PUT", b)),
  putOptions: (pid: number, options: unknown[]) => req<PayloadView>(`/api/projects/${pid}/payload-options`, json("PUT", { options })),
  del: (pid: number) => req<PayloadView>(`/api/projects/${pid}/payload-interface`, json("DELETE")),
  check: (did: number, b: unknown) => req<SwapReport>(`/api/designs/${did}/payload/swap-check`, json("POST", b)),
  reportUrl: (did: number, format: "md" | "csv" | "json") => `/api/designs/${did}/payload/swap-report?format=${format}`,
};
