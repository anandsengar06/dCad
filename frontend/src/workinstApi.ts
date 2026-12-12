// Assembly work instructions, torque / cure steps, jigs and fixtures API. Own module; same error shape as api.ts.
export type WiTarget = "upload" | "design";

export interface WiTorque { part_no: string; label: string; qty: number; thread_diameter_mm: number | null; receiving: string | null;
  torque_n_m: number | null; tolerance_pct: number | null; threadlocker: string | null; tool: string | null; rule_id: string | null; missing: boolean }
export interface WiAdhesive { id: string; name: string; rule_id: string; surface_prep: string; mix: string; open_time_s: number;
  fixture_clamp_s: number; full_cure_h: number; conditions: string; fixtures_in_loop: number | null; wip_units: number | null }
export interface WiStepPart { part_no: string; label: string; item: string; qty: number; category: string; family: string }
export interface WiStep { id: string; no: number; title: string; parts: WiStepPart[]; joints: string[]; methods: string[]; tools: string[];
  torque: WiTorque[]; adhesives: WiAdhesive[]; instructions: string[]; verification: string[]; ppe: string[]; time_s: number;
  fixture_id: string | null; rule_ids: string[]; qc: string[]; test_id?: string }
export interface WiStation { id: string; code: string; name: string; rule_id: string; target_time_s: number; fixture_id: string | null;
  steps: WiStep[]; mirror_of: string | null; work_s: number; max_fixture_clamp_s: number; max_full_cure_h: number; gate: string;
  balance: { takt_s: number | null; work_s: number; target_time_s: number; parallel_stations?: number; utilisation_pct?: number;
    fixtures_in_loop?: number; wip_units_curing?: number } }
export interface WiJoint { id: string; key: string; a: string; b: string; a_label: string; b_label: string; method: string; adhesive: string | null;
  hardware: string[]; basis: string; rule_ids: string[]; station: string | null; step: string | null; override?: boolean; inferred_method?: string;
  /** generator: in the explicit joint list of the generator that made the parts; inferred: from touching parts */
  source?: "generator" | "inferred"; generator_joints?: string[]; joint_type?: string | null; sized_by?: string[];
  locating_keys?: { count: number; rule_id: string; male_on: string; female_on: string } }
export interface WiHandedness { rule_id: string | null; port_suffix: string | null; pairs: { starboard: string; port: string; basis: string }[];
  identical: { part_no: string; basis: string }[]; note: string }
export interface WiFile { name: string; kind: string; what: string; sha256: string; path: string; url?: string }
export interface WiFixture { id: string; kind: string; rule_id: string; station: string; purpose: string; material: string; quantity: number;
  quantity_basis: string; generated: boolean; definition_only?: string; mirror_of?: string; files: WiFile[];
  datums: { datum: string; kind: string; what: string; at_mm?: number[]; z_mm?: number; x_mm?: number; station_mm?: number }[];
  clamp_points: { at_mm: number[]; what: string }[]; parts: string[];
  geometry: null | { saddles?: { no: number; station_pct: number; at_mm: number; profile_uz: [number, number][]; outline_uz: [number, number][] }[] } }
export interface WiCheckpoint { id: string; station: string; step: string | null; kind: string; characteristic: string; acceptance: string }
export interface WiFinding { status: "PASS" | "WARN" | "FAIL"; check: string; code: string; rule_id: string | null; part_no: string | null; message: string; hint: string }
export interface WorkInstructions {
  disclaimer: string; title: string; ruleset_id: string; placeholder_rules: boolean; volume: { aircraft_per_month: number };
  line: { takt_s: number | null; takt_min: number | null; total_work_s: number; operators_on_line?: number; workstations?: number;
    line_efficiency_pct?: number; bottleneck?: string; line_balance_pct: number; takt_rule_id: string | null; formula?: string };
  safety: { rule_id: string; general: string[] }; stations: WiStation[]; joints: WiJoint[]; fixtures: WiFixture[];
  checkpoints: WiCheckpoint[]; checkpoint_scheme: string; findings: WiFinding[]; rule_ids_used: string[]; contact_basis: string;
  joint_source?: string; handedness?: WiHandedness;
  methods: { method: string; rule_id: string; retains: boolean }[]; adhesive_ids: string[]; pdf: string; notes?: string[];
  stored_choices: null | { by: string; at: string; volume_per_month?: number | null; accepted?: boolean; note?: string;
    joint_choices?: Record<string, { method: string; adhesive?: string }> };
}
export interface WiChoices { volume_per_month?: number | null; joint_choices: Record<string, { method: string; adhesive?: string }>;
  accepted: boolean; note: string; updated_by: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw { status: r.status, message: msg };
  }
  return r.json() as Promise<T>;
}

const base = (t: WiTarget, id: number) => `/api/${t === "upload" ? "uploads" : "designs"}/${id}`;
const qs = (vol?: number, format?: string) => {
  const p = new URLSearchParams();
  if (vol != null && Number.isFinite(vol) && vol > 0) p.set("volume_per_month", String(vol));
  if (format) p.set("format", format);
  const s = p.toString();
  return s ? "?" + s : "";
};

export const workinstApi = {
  get: (t: WiTarget, id: number, vol?: number) => req<WorkInstructions>(base(t, id) + "/work-instructions" + qs(vol)),
  exportUrl: (t: WiTarget, id: number, vol: number | undefined, format: "md" | "csv" | "json") => base(t, id) + "/work-instructions" + qs(vol, format),
  stationSvgUrl: (t: WiTarget, id: number, code: string) => `${base(t, id)}/work-instructions/stations/${code}.svg`,
  saveChoices: (t: WiTarget, id: number, body: WiChoices) => req<{ current: WiChoices & { by: string; at: string } }>(
    base(t, id) + "/work-instructions/choices", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
