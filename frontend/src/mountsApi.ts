// Motor / propeller / landing-gear mounts and parachute recovery API (docs/MOUNTS.md, docs/RECOVERY.md). Errors carry the server's code + message + hint.
export interface MErr { status: number; code: string; message: string; hint: string }
export type MStatus = "PASS" | "WARN" | "FAIL" | "INFO";
export interface MFinding { check: string; status: MStatus; rule_id: string | null; rule_version?: number | null; message: string; suggested_fix: string; details: Record<string, any>; item?: string }
export interface MPoint { name: string; mass_g: number; pos_mm: number[]; source: string; rule_id: string }
export interface MBom { part_no: string; name: string; qty: number; make_buy: string; process: string; material_id: string | null; mass_g_each: number | null; rule_id: string | null; source: string; supplier: null; note: string }
export interface MKeepout { id: string; item: string; kind: string; shape: string; rule_id: string; box_mm: { min: number[]; max: number[] } }
export interface MBal { before: any; after: any; error: { code: string; message: string; hint: string } | null }
export interface MResult {
  disclaimer: string; ruleset_id: string; placeholder_rules: boolean; input_hash: string; cached: boolean; overall: MStatus; counts: Record<MStatus, number>;
  findings: MFinding[]; mass_points: MPoint[]; bom: MBom[]; keepouts: MKeepout[]; balance: MBal; notes: string[]; limitations: string[];
  items?: any[]; clearance?: any; dims?: any; contributions?: any[]; parts?: any; cone?: any; canopy_variant?: any; hardware?: any[];
}
export interface MPresets { ruleset_id: string; placeholder_rules: boolean; disclaimer: string; flags: { rule_id: string; topic: string; text: string }[]; obstacle_kinds: string[];
  fasteners?: { id: string; thread_diameter_mm: number; lengths_mm: number[] }[]; materials: { id: string; name: string }[]; default_material_id: string;
  attach_types?: string[]; clearance?: Record<string, any>; directions?: string[]; latch_types?: string[]; default_latch_type?: string; deployment?: Record<string, any>; canopy_rules_used?: boolean;
  example: { note: string; request: any } }
export interface MStored { stored: boolean; request?: any; applied?: { overall: MStatus; counts: Record<MStatus, number>; mass_points: MPoint[]; input_hash: string }; updated?: { by: string; at: string } }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: MErr = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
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
export const errText = (e: unknown) => { const x = e as Partial<MErr>; return x?.code ? `${x.code}: ${x.message}${x.hint ? " Hint: " + x.hint : ""}` : (e as Error)?.message ?? String(e); };
const J = (b: unknown, method = "POST") => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });

export const featureApi = (f: "mounts" | "recovery") => ({
  presets: () => req<MPresets>(`/api/${f}/presets`),
  check: (did: number, body: unknown) => req<MResult>(`/api/designs/${did}/${f}/check`, J(body)),
  get: (did: number) => req<MStored>(`/api/designs/${did}/${f}`),
  apply: (did: number, request: unknown, updated_by: string, accept_failures: boolean) => req<MStored & { result: MResult }>(`/api/designs/${did}/${f}`, J({ request, updated_by, accept_failures }, "PUT")),
  remove: (did: number) => req<{ stored: boolean }>(`/api/designs/${did}/${f}`, { method: "DELETE" }),
  exportUrl: (did: number) => `/api/designs/${did}/${f}/export`,
});
export const mountsApi = featureApi("mounts");
export const recoveryApi = featureApi("recovery");
