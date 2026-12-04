// Printable bay / canopy / fit-check sets and the fit-check record (docs/BAY_GENERATOR.md). Errors carry the server's code + message + hint.
import type { BayRequest } from "./bayApi";
export { errText } from "./bayApi";

export interface GenFinding { check: string; status: "PASS" | "WARN" | "FAIL" | "INFO"; message: string; rule_id: string | null; rule_version: number | null; part_no: string | null; suggested_fix: string }
export interface GenPartRow { part_no: string; name: string; kind: string; mass_g: number; volume_cm3: number; bbox_mm: { min: number[]; max: number[] }; centroid_mm: number[]; in_aircraft: boolean;
  orientation: { build_direction: string; size_mm: number[]; fits: boolean; supports_needed: boolean; stable: boolean } }
export interface GenBomRow { part_no: string; name: string; qty: number; make_buy: string; kind: string; material: string; process: string; mass_each_g: number | null; in_aircraft?: boolean; rule_id?: string; mass_basis?: string }
export interface FitItem { id: string; label: string; how: string; mandatory: boolean; testable: boolean; blocked_reason: string | null; expected: { min?: number; max?: number; unit?: string } | null }
export interface FitItemState extends FitItem { status: "open" | "passed" | "failed" | "waived"; event_id: number | null; by: string | null; at: string | null; measured_value: number | null; unit: string | null; note: string | null; attachment_id: number | null }
export interface Gate { gate: "PASSED" | "WAIVED" | "BLOCKED_FAILED" | "BLOCKED_OPEN"; record_status: string; epp_step_allowed: boolean; epp_step_built: boolean; reasons: string[] }
export interface GateDetail extends Gate { items: FitItemState[]; failed: string[]; open_mandatory: string[]; waived: string[]; header: FitEvent | null; required_record_fields: string[]; missing_fields?: string[]; rule_ids: string[] }
export interface FitEvent { id: number; at: string; actor: string; actor_role: string; kind: "print" | "result" | "waiver"; item: string | null; status: string | null; measured_value: number | null; unit: string; note: string; attachment_id: number | null; detail: Record<string, any> }
export interface FitAttachment { id: number; at: string; actor: string; filename: string; content_type: string; size_bytes: number; sha256: string }
export interface SetBrief { id: number; design_id: number; project_id: number; label: string; created_by: string; created_at: string; input_hash: string; ruleset_id: string; printer_id: string; material_id: string;
  item: string; swappable: boolean; counts: Record<string, number>; printed_mass_g: number; has_canopy: boolean; has_fitcheck: boolean; part_numbers: string[]; gate: Gate | null; state: string }
export interface CgSide { total_mass_g: number; cg_mm: number[]; cg_pct_mac: number | null }
export interface SetFull extends SetBrief { request: any; summary: { parts: GenPartRow[]; disclaimer: string; unpositioned_hardware: any[]; info: any }; findings: GenFinding[]; flags: { rule_id: string; topic: string; status: string; text: string; required_signoff_role: string }[];
  bom: GenBomRow[]; plates: any[]; fit_plates: any[]; fit_items: FitItem[]; cg: null | { before: CgSide | null; after: CgSide | null; shift_x_mm?: number; shift_pct_mac: number | null; note: string }; files: string[]; disclaimer: string; reused?: boolean; gate_detail: GateDetail | null; notes: string[] }
export interface FitState { set_id: number; design_id: number; state: GateDetail; events: FitEvent[]; attachments: FitAttachment[]; part_hashes: Record<string, string>; gauges: { part_no: string; label: string; outline_mm: number[]; height_mm: number }[]; disclaimer: string }
export interface Opt { id: string; label: string; enabled: boolean; effect_note?: string; rule_id?: string; hardware_mass_g?: number | null }
export interface GenOptions { bay: { mount: string[]; retention_types: string[] }; printers: { id: string; supported_materials: string[]; build_volume_mm: number[] }[]; placeholder_files: string[];
  canopy: null | { opening_styles: Opt[]; sealing: Opt[]; latch_types: Opt[]; hinge_sides: { id: string; enabled: boolean }[]; generated_swap_directions: string[]; rule_ids: string[] };
  fitcheck: null | { default_gauges: string[]; mandatory_items: string[]; optional_items: string[]; waiver_roles: string[]; attachment_types: string[]; attachment_max_bytes: number; rule_ids: string[] }; disclaimer: string }
export interface GenRequest { check: BayRequest; bay?: { mount?: string; ribs?: boolean; cable_channel?: boolean }; canopy?: Record<string, unknown> | null; fitcheck?: boolean; printer_id?: string | null; material_id?: string | null; label?: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
    try { const d = (await r.json()).detail; if (d && typeof d === "object" && "code" in d) e = { status: r.status, code: d.code, message: d.message, hint: d.hint ?? "" }; else e.message = typeof d === "string" ? d : JSON.stringify(d); } catch { /* keep status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
const J = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const bayGenApi = {
  options: () => req<GenOptions>("/api/baygen/options"),
  generate: (did: number, b: GenRequest) => req<SetFull>(`/api/designs/${did}/bay-sets`, J("POST", b)),
  forDesign: (did: number) => req<{ sets: SetBrief[] }>(`/api/designs/${did}/bay-sets`),
  all: () => req<{ sets: SetBrief[] }>("/api/bay-sets"),
  get: (sid: number) => req<SetFull>(`/api/bay-sets/${sid}`),
  addMasses: (sid: number) => req<{ added: { name: string; mass_g: number }[]; note: string }>(`/api/bay-sets/${sid}/point-masses`, J("POST", {})),
  fit: (sid: number) => req<FitState>(`/api/bay-sets/${sid}/fitcheck`),
  printed: (sid: number, b: { printed_by: string; printer_id?: string; material_id?: string; note?: string; created_by?: string }) => req<{ state: GateDetail }>(`/api/bay-sets/${sid}/fitcheck/print`, J("POST", b)),
  result: (sid: number, b: Record<string, unknown>) => req<{ state: GateDetail }>(`/api/bay-sets/${sid}/fitcheck/events`, J("POST", b)),
  waive: (sid: number, b: Record<string, unknown>) => req<{ state: GateDetail }>(`/api/bay-sets/${sid}/fitcheck/waivers`, J("POST", b)),
  attach: (sid: number, f: File, by: string) => req<{ id: number; filename: string; sha256: string }>(`/api/bay-sets/${sid}/fitcheck/attachments?filename=${encodeURIComponent(f.name)}&by=${encodeURIComponent(by)}`,
    { method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: f }),
  downloadUrl: (sid: number) => `/api/bay-sets/${sid}/download`, bomUrl: (sid: number) => `/api/bay-sets/${sid}/bom.csv`,
  attachmentUrl: (sid: number, aid: number) => `/api/bay-sets/${sid}/fitcheck/attachments/${aid}`,
};
