// CNC machining analysis API (docs/CNC.md). Kept in its own module; same error shape as api.ts.
export type Target = "upload" | "design";
export interface CncFinding { check: string; status: "PASS" | "WARN" | "FAIL" | "INFO"; rule_id: string | null; message: string; suggested_fix: string; location_mm: number[] | null; part_no: string }
export interface CncHole { id: string; axis: string; diameter_mm: number; depth_mm: number; kind: string; open_directions: string[]; location_mm: number[];
  operation: string; drill_mm: number | null; thread: string | null; clearance_for: string | null; depth_to_diameter: number | null }
export interface CncSetup { op: string; direction: string; reasons: string[]; more: number; strategy: string }
export interface CncCost { unit_eur: [number, number]; batch_eur: [number, number]; batch_size: number; parts_per_month: number; machine_hours_per_month: number;
  machines_needed: number; material_eur: number; machine_eur: number; setup_eur: number; labour_eur: number; finish_eur: number; material_mass_g: number;
  finishes: { id: string; label: string; rule_id: string; eur: number; build_up_mm: number }[]; formula: string }
export interface CncPart {
  part_no: string; name: string; qty: number; material_id: string | null; tag: string | null; class: "plate" | "prismatic" | "turned" | "needs_5axis";
  class_estimated_as: string; class_reason: string; selection_reason?: string;
  machine: { id: string; kind: string; label: string; rule_id: string; chosen_by: string; dfm_process: string; achievable_tolerance_mm: number; position_tolerance_mm: number };
  stock: { ok: boolean; reason?: string; stock_id: string; label: string; form?: string; blank_mm?: number[]; thickness_mm?: number; diameter_mm?: number;
    volume_mm3?: number; removal_mm3?: number; buy_to_fly?: number; stock_mass_g?: number; part_mass_g?: number; parts_per_sheet?: number; sheet_mm?: number[];
    sheet_utilisation_pct?: number; chosen_by: string; facing?: boolean };
  geometry: { extents_mm: number[]; bbox_mm: number[]; volume_mm3: number | null; area_mm2: number; triangles: number; free_form_area_pct: number };
  holes: CncHole[]; corners: { count: number; min_radius_mm: number | null; below_tool_radius: number };
  setups: { count: number; setups: CncSetup[]; feature_directions: string[]; primary: string; undercuts: unknown[] };
  cycle: null | { cycle_s: number; formula: string; [k: string]: unknown }; cost: CncCost | null;
  scenarios: { aircraft_per_month: number; unit_eur: [number, number]; machine_hours_per_month: number; machines_needed: number }[];
  finishes: string[]; finish_build_up_mm: number; critical_features: { kind: string; name: string; nominal_mm: number; tolerance_mm: number | null; classification: string; gauge: string; rule_id: string }[];
  findings: CncFinding[]; notes: string[]; counts: Record<string, number>; rule_ids: string[];
}
export interface CncSheet { index: number; parts: number; utilisation_pct: number; svg?: string; dxf_url?: string }
export interface CncNestGroup { group: string; label: string; stock_id: string; thickness_mm: number; sheet_mm: number[]; parts: string[]; parts_per_aircraft: number;
  kits_per_sheet: number; utilisation_pct: number | null; sheets_per_aircraft: number; sheets_per_month: number; basis: string; kerf_note: string;
  sheets_for: { aircraft: number; sheets: number; per_month?: boolean }[]; production_layout: { sheets: CncSheet[] }; kit_layout: { sheets: CncSheet[] }; rule_id: string }
export interface CncReport {
  disclaimer: string; ruleset_id: string; placeholder_rules: boolean; volume: { aircraft_per_month: number }; parts: CncPart[];
  not_machined: { part_no: string; name?: string; reason: string }[]; nesting: CncNestGroup[];
  machine_hours: { machine: string; label: string; kind: string; rule_id: string; parts: string[]; scenarios: { aircraft_per_month: number; machine_hours_per_month: number; machines_needed: number }[] }[];
  scenarios: { aircraft_per_month: number; machined_parts_eur_per_aircraft: [number, number]; machines: Record<string, number>; sheets_per_month: Record<string, number> }[];
  capacity: { hours_per_month: number; max_loading_pct: number; source: string; rule_id: string }; counts: Record<string, number>;
  summary: { machined_parts: number; by_class: Record<string, number>; unit_eur_per_aircraft: [number, number] | null };
  options: { machines: { id: string; label: string; kind: string }[]; stocks: { id: string; label: string; material_class: string }[]; finishes: { id: string; label: string; material_classes: string[] }[] };
  choices: Record<string, { by: string; at: string; machine?: string | null; stock?: string | null; finishes?: string[]; process?: string | null }>;
  gcode: string; rule_ids_used: string[]; notes?: string[];
}
export interface CncNesting { disclaimer: string; volume: { aircraft_per_month: number }; groups: CncNestGroup[]; placeholder_rules: boolean }
export interface CncChoiceIn { part_no: string; process?: "machined" | "none" | null; machine?: string | null; stock?: string | null; finishes?: string[]; note?: string; accepted_by: string }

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

const base = (t: Target, id: number) => `/api/${t === "upload" ? "uploads" : "designs"}/${id}/cnc`;
const qs = (o: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? "?" + s : "";
};

export const cncApi = {
  report: (t: Target, id: number, vpm?: number) => req<CncReport>(base(t, id) + qs({ volume_per_month: vpm })),
  nesting: (t: Target, id: number, vpm?: number) => req<CncNesting>(base(t, id) + "/nesting" + qs({ volume_per_month: vpm })),
  exportUrl: (t: Target, id: number, format: "md" | "csv", part?: string, vpm?: number) => base(t, id) + qs({ format, part, volume_per_month: vpm }),
  zipUrl: (t: Target, id: number) => base(t, id) + "/export",
  save: (t: Target, id: number, body: CncChoiceIn) => req<{ part_no: string; current: Record<string, unknown>; history: Record<string, unknown>[] }>(base(t, id) + "/choices",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
