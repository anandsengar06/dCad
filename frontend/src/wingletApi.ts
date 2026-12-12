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
export interface WgCurrent { type_id: string; label: string; rule_id: string; rule_version: number; step_name?: string }
export interface WgSummary { type_id: string; label: string; attach: string; parts: string[]; reason: string; extents: Record<string, unknown>; disclaimer: string }
export interface WgDesignTip extends WgTypes {
  design_id: number; number: number; method: string; current: WgCurrent | null; summary: WgSummary | null;
  eligible: boolean; code?: string; reason: string | null;
}
export interface WgNewVersion { design: { id: number; number: number; status: string; previous_design_id: number }; disclaimer: string }
export interface WgParamDef { words: string; unit: string; min: number; max: number }
export interface WgForm { shapes: Record<WgShape, { required: string[]; optional: string[] }>; params: Record<string, WgParamDef>; ranges_rule_id: string }
export interface WgTypesPage extends WgTypes { form: WgForm; file: string }
export interface WgTypeBody { id: string; label: string; description: string; shape: WgShape; params: Record<string, number> }
export interface WgPreview { valid: boolean; issues: { code: string; message: string; hint: string }[]; type: (WgTypeBody & { rule_id: string; version: number }) | null; disclaimer?: string }
export interface WgSaved { change_id: string; type: WgTypeBody & { rule_id: string; version: number }; ruleset_id: string; file_version: string; disclaimer: string }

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
  choose: (did: number, type_id: string, created_by: string) => call<WgNewVersion>(`/api/designs/${did}/wingtip`, post({ type_id, created_by })),
  uploadStep: (did: number, file: File, created_by: string, frame: "wing_file" | "dronecad") => {
    const f = new FormData();
    f.append("file", file); f.append("created_by", created_by); f.append("frame", frame);
    return call<WgNewVersion>(`/api/designs/${did}/wingtip/step`, { method: "POST", body: f });
  },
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
    default: return a ?? "";
  }
}
