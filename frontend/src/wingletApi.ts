// Wingtips and winglets (backend/dronecad/app/winglet_service.py, docs/WINGLETS.md).
// Choosing a tip makes a NEW design version; the version it was picked on stays as it is. Owner winglet types go through the same
// one-person rule-value flow as the Rule values page (validated like the loader, a source per type, recorded with a change id).

export interface WgError { status: number; code: string; message: string; hint: string; issues?: { code: string; message: string; hint: string }[] }
export type WgShape = "rounded_cap" | "blended" | "raked";
export interface WingletType {
  id: string; label: string; description: string; shape: WgShape; rule_id: string; version: number;
  params: Record<string, number>; param_words: Record<string, string>; owner_type: boolean; recommended: boolean;
  source: string | null; added_by: string | null; added_at: string | null; change_id: string | null;
}
export interface WgTypes {
  available: boolean; types: WingletType[]; recommended: string | null; methods?: string[]; part_classes?: string[];
  file_version?: string; status?: string; ruleset_id?: string; disclaimer: string; code?: string; message?: string; hint?: string;
}
export type WgMakeId = "print" | "same_as_wing";
export interface WgCurrent { type_id: string; label: string; rule_id: string; rule_version: number; step_name?: string; make?: WgMakeId; make_rule_id?: string; make_rule_version?: number }
export interface WgSummary {
  type_id: string; label: string; attach: string; parts: string[]; reason: string; extents: Record<string, unknown>; disclaimer: string;
  make?: WgMakeId; printer_id?: string; material_id?: string; mass_g?: number; closeout_ribs_left_out?: string[];
}
/** "Make the tip by" on an EPP / composite wing (winglets.yaml WGL-MFG-002). */
export interface WgMake {
  choosable: boolean; options: { id: WgMakeId; words: string }[]; default: WgMakeId; current: WgMakeId | null; rule_id: string; version: number;
  printer_id: string | null; material_id: string; status: string;
}
export interface WgDesignTip extends WgTypes {
  design_id: number; number: number; method: string; current: WgCurrent | null; summary: WgSummary | null;
  eligible: boolean; code?: string; reason: string | null; make: WgMake | null;
}
export interface WgNewVersion { design: { id: number; number: number; status: string; previous_design_id: number }; disclaimer: string }
export interface WgParamDef { words: string; unit: string; min: number; max: number }
export interface WgForm { shapes: Record<WgShape, { required: string[]; optional: string[] }>; params: Record<string, WgParamDef>; ranges_rule_id: string }
export interface WgTypesPage extends WgTypes { form: WgForm; file: string }
export interface WgTypeBody { id: string; label: string; description: string; shape: WgShape; params: Record<string, number> }
export interface WgPreview { valid: boolean; issues: { code: string; message: string; hint: string }[]; type: (WgTypeBody & { rule_id: string; version: number }) | null; disclaimer?: string }
export interface WgSaved { change_id: string; type: WgTypeBody & { rule_id: string; version: number }; ruleset_id: string; file_version: string; disclaimer: string }

export interface WgAeroVs { induced_drag_pct: number; total_drag_pct: number; l_over_d_pct: number; range_endurance_pct: number; root_moment_pct: number }
export interface WgAeroRow {
  type_id: string; label: string; rule_id: string; rule_version: number; cl: number; cdi: number; e: number; alpha_deg: number;
  induced_drag_n: number; parasitic_drag_n: number; tip_parasitic_drag_n: number; total_drag_n: number; l_over_d: number; weight_n: number;
  root_moment_nm: number; added_mass_g: number; added_mass_per_tip_g: number; added_wetted_cm2: number; span_m: number; vs_no_tip: WgAeroVs;
}
export interface WgAeroInputs { mass_kg: number; mass_source: string; speed_mps: number; speed_source: string; altitude_m: number | null; density_kg_m3: number; density_source: string }
export interface WgAero {
  inputs: WgAeroInputs; reference: { area_m2: number; span_m: number; aspect_ratio: number; wing_wetted_m2: number };
  model: Record<string, number>; rows: WgAeroRow[]; note: string; rule_id: string; rule_version: number; design_id: number;
  current_type_id: string | null; bom_added_mass_per_tip_g: number | null; mass_estimate: { kg_per_m3?: number; made_mass_g?: number; from_design_id: number; words: string; make?: WgMakeId; printer_id?: string; material_id?: string };
  notes: string[]; status: string; ruleset_id: string;
}
export interface WgAeroQuery { mass_kg?: string; speed_mps?: string; altitude_m?: string; make?: WgMakeId }

/** Query string of the cruise estimate: empty values are left out (the server then uses the design's or the rule's defaults). */
export function aeroQuery(q: WgAeroQuery): string {
  const p = new URLSearchParams();
  for (const k of ["mass_kg", "speed_mps", "altitude_m", "make"] as const) { const v = (q[k] ?? "").trim(); if (v) p.set(k, v); }
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** Signed percent in plain words, e.g. -6.2 -> "6.2% less", 3 -> "3.0% more". */
export function pctWords(p: number, less = "less", more = "more"): string {
  if (!Number.isFinite(p)) return "not known";
  if (Math.abs(p) < 0.05) return "no change";
  return `${Math.abs(p).toFixed(1)}% ${p < 0 ? less : more}`;
}

/** Signed percent for the table, e.g. -6.2 -> "-6.2%", 3 -> "+3.0%". */
export function signedPct(p: number): string {
  if (!Number.isFinite(p)) return "-";
  return `${p > 0 ? "+" : p < 0 ? "-" : ""}${Math.abs(p).toFixed(1)}%`;
}

/** Simple-mode line for one tip: "about 6% less drag at cruise (estimate)". */
export function aeroLine(r: WgAeroRow): string {
  const p = r.vs_no_tip.total_drag_pct;
  if (!Number.isFinite(p)) return "drag change not known (estimate)";
  if (Math.abs(p) < 0.5) return "about the same drag at cruise (estimate)";
  return `about ${Math.round(Math.abs(p))}% ${p < 0 ? "less" : "more"} drag at cruise (estimate)`;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    const e: WgError = { status: r.status, code: "", message: r.statusText, hint: "" };
    try {
      const d = (await r.json()).detail;
      if (d && typeof d === "object" && !Array.isArray(d)) Object.assign(e, { code: d.code ?? "", message: d.message ?? "", hint: d.hint ?? "", issues: d.issues });
      else if (typeof d === "string") e.message = d;
      else if (Array.isArray(d)) e.message = d.map((x: { msg?: string; loc?: unknown[] }) => `${(x.loc ?? []).join(".")}: ${x.msg}`).join("; ");
    } catch { /* not JSON */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
const post = (body: unknown, method = "POST"): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const wingletApi = {
  types: () => call<WgTypes>("/api/winglets/types"),
  designTip: (did: number) => call<WgDesignTip>(`/api/designs/${did}/wingtip`),
  previewUrl: (did: number, typeId: string, rulesetId?: string) => `/api/designs/${did}/wingtip/preview/${encodeURIComponent(typeId)}?r=${rulesetId ?? ""}`,
  choose: (did: number, type_id: string, created_by: string, make?: WgMakeId) =>
    call<WgNewVersion>(`/api/designs/${did}/wingtip`, post(make ? { type_id, created_by, make } : { type_id, created_by })),
  uploadStep: (did: number, file: File, created_by: string, frame: "wing_file" | "dronecad", make?: WgMakeId) => {
    const f = new FormData();
    f.append("file", file); f.append("created_by", created_by); f.append("frame", frame);
    if (make) f.append("make", make);
    return call<WgNewVersion>(`/api/designs/${did}/wingtip/step`, { method: "POST", body: f });
  },
  aero: (did: number, q: WgAeroQuery = {}) => call<WgAero>(`/api/designs/${did}/wingtip/aero${aeroQuery(q)}`),
  page: () => call<WgTypesPage>("/api/rules/values/winglet-types"),
  previewType: (type: WgTypeBody, source: string, name: string, edit?: string) =>
    call<WgPreview>(`/api/rules/values/winglet-types/preview${edit ? `?edit=${encodeURIComponent(edit)}` : ""}`, post({ type, source, name })),
  addType: (type: WgTypeBody, source: string, reason: string, name: string) => call<WgSaved>("/api/rules/values/winglet-types", post({ type, source, reason, name })),
  editType: (id: string, type: WgTypeBody, source: string, reason: string, name: string) =>
    call<WgSaved>(`/api/rules/values/winglet-types/${encodeURIComponent(id)}`, post({ type, source, reason, name }, "PUT")),
};

/** Plain words for a tip's shape (Simple mode wording). */
export const SHAPE_WORDS: Record<WgShape, string> = { rounded_cap: "Rounded cap", blended: "Bends up into a winglet", raked: "Swept-back extension" };

/** Words for how the tip is made, from the generator summary's attach value. */
export function attachWords(a: string | undefined): string {
  switch (a) {
    case "merged": return "printed in one piece with the outer wing segment";
    case "own_part": return "printed as its own part and glued on a locating key";
    case "moulded_with_shells": return "moulded in one piece with the outer EPP shells";
    case "laid_up_with_skins": return "laid up with the outer panel skins in the same mould";
    case "printed_plug_bond": return "3D printed as its own part and glued on a plug into the wing tip";
    default: return a ?? "";
  }
}
