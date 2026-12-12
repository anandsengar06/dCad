// Product variants from one source design (docs/VARIANTS.md). Kept in its own module; same error shape as api.ts.
export interface VFinding {
  check: string; status: "PASS" | "WARN" | "FAIL"; rule_id: string | null; rule_version: number | null; variant: string | null; reference: string | null;
  part_no: string | null; message: string; suggested_fix: string; details: Record<string, any>;
}
export interface VariantOption { id: string; display_name: string; method: string; part_suffix: string; rule_id: string; description: string; available: boolean; reason: string; default: boolean }
export interface VariantOptions { upload_id: number; source_kind: "design" | "assembly"; status: string; variants: VariantOption[]; reference_variant: string;
  shared_inputs: string[]; placeholder_rules: boolean; disclaimer: string }
export interface VariantSetSummary { id: number; name: string; upload_id: number; project_id: number; source_kind: string; reference: string;
  variants: { id: string; display_name: string; method: string; part_suffix: string; diverged: boolean }[]; created_by: string; created_at: string;
  version: number; ruleset_id: string; record_entries: number }
export interface VariantRow {
  key: string; display_name: string; method: string; part_suffix: string; rule_id: string; design_id: number | null; number: number | null;
  status: string; state: string | null; error: { code: string; message: string; hint: string } | null; diverged: boolean; diverged_fields: string[];
  diverge_reason: string | null; mass_g: number | null; cg_mm: number[] | null; cg_pct_mac: number | null; part_count: number | null;
  parts_per_aircraft: number | null; process_families: Record<string, number>;
  /** design rows: design + balance (CG) checks (balance = checked | not_checked + balance_code); mapped assembly rows: the variant's own findings */
  findings: { PASS: number; WARN: number; FAIL: number; balance?: string; balance_code?: string | null; balance_error?: string | null } | null;
  cost: { volume_per_month: number; unit_eur: [number | null, number | null]; tooling_eur: [number | null, number | null]; tool_sets: number; not_costed: string[] } | null;
  cost_error: string | null; balance: { suggestion?: { text: string; needed: boolean }; battery?: string | null; no_mac_reason?: string | null } | null;
  balance_error: { code: string; message: string; hint: string } | null; components: any[]; bom_rows: number;
}
export interface DeltaRow { key: string; reference: string; mass_g: number | null; cg_x_mm: number | null; cg_pct_mac: number | null; cost_mid_eur: number | null;
  part_count: number | null; d_mass_g?: number | null; d_mass_pct?: number | null; d_cg_x_mm?: number | null; d_cg_pct_mac?: number | null;
  d_cost_eur?: number | null; d_cost_pct?: number | null; d_part_count?: number | null; levels: Record<string, string> }
export interface BomRow { variant_part_no: string; part_no: string; name: string; kind: string; material_id: string | null; process: string;
  process_family: Record<string, string | null>; qty: Record<string, number>; mass_g: Record<string, number | null>; standard: boolean; used_in: string[]; common: boolean }
export interface RecordEntry { seq: number; event: string; at: string; by: string; fields: string[]; source: string; note: string; values_sha256: string | null;
  variant?: string; results: { variant: string; action: string; reason?: string; fields?: string[]; new_design_id?: number; hint?: string }[] }
export interface BatteryPlan { status: string; rule_id: string; battery: string | null; reference_x_mm: number | null; common_x_mm: number | null;
  window_mm: [number, number] | null; gap_mm: number | null; tray_range_mm: [number, number] | null; text: string; note?: string;
  per_variant: { key: string; battery_x_now_mm: number; window_mm: [number, number]; battery_x_needed_mm: number; move_mm: number; cg_pct_mac_now: number; cg_pct_mac_after: number }[] }
export interface VariantSet {
  id: number; name: string; project_id: number; upload_id: number; source_kind: string; source: { label: string; sha256: string; upload_id: number; base_design_id?: number | null };
  reference: string; version: number; created_by: string; created_at: string; ruleset_id: string; placeholder_rules: boolean; disclaimer: string;
  volume_per_month: number; dfm: boolean; variants: VariantRow[]; deltas: DeltaRow[]; findings: VFinding[]; findings_summary: { PASS: number; WARN: number; FAIL: number };
  battery_plan: BatteryPlan; bom: { rows: BomRow[]; common: string[]; specific: Record<string, string[]>; scheme: string };
  shared_inputs: Record<string, any>; shared_fields: string[]; propagation_record: RecordEntry[];
  history: Record<string, { design_id: number; number: number; status: string; previous_design_id: number | null }[]>;
  rules: { comparison: Record<string, any>; balance: Record<string, any>; propagation: Record<string, any> };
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
const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const variantsApi = {
  options: (uid: number) => req<VariantOptions>(`/api/uploads/${uid}/variant-options`),
  setsOfProject: (pid: number) => req<VariantSetSummary[]>(`/api/projects/${pid}/variant-sets`),
  create: (uid: number, body: { variants: string[]; created_by: string; name?: string; base_design_id?: number | null; reference_variant?: string | null }) =>
    req<VariantSetSummary & { designs: { variant: string; design_id: number; number: number; method: string }[] }>(`/api/uploads/${uid}/variants`, post(body)),
  get: (sid: number, volume: number | null, dfm: boolean) =>
    req<VariantSet>(`/api/variant-sets/${sid}?dfm=${dfm}` + (volume ? `&volume_per_month=${volume}` : "")),
  propagate: (sid: number, body: { source_variant?: string; changes?: Record<string, any>; fields?: string[]; note?: string; created_by: string }) =>
    req<{ entry: RecordEntry }>(`/api/variant-sets/${sid}/propagate`, post(body)),
  diverge: (sid: number, vid: string, body: { diverged: boolean; fields: string[]; reason: string; updated_by: string }) =>
    req<{ entry: RecordEntry }>(`/api/variant-sets/${sid}/variants/${encodeURIComponent(vid)}/diverge`, post(body)),
  links: (sid: number, volume: number | null) => {
    const v = volume ? `&volume_per_month=${volume}` : "";
    return { md: `/api/variant-sets/${sid}?format=md${v}`, csv: `/api/variant-sets/${sid}?format=csv${v}`, bom: `/api/variant-sets/${sid}/bom.csv`,
             zip: `/api/variant-sets/${sid}/package?dfm=true${v}` };
  },
};
