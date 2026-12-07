// Manufacturing technique catalogue + selector API (GET /api/techniques ...). Same error shape as api.ts.
export interface TechReason { code: string; effect: "ok" | "lowers" | "blocks" | "info"; text: string; rule_id: string | null }
export type Verdict = "recommended" | "possible" | "not_suitable";
export interface Technique {
  id: string; label: string; summary: string; rule_id: string; rule_version: number; applies_to: string[];
  generator_method: string; generator_part_classes: string[]; generator_available: boolean; generator_available_for_class: boolean; use_instead: string | null;
  dfm_processes: string[]; process_family: string; volume_window: { min_per_month: number; max_per_month: number };
  tooling_required: boolean; lead_time_class: "days" | "weeks" | "months"; materials: string[]; generates: string[]; limitations: string[];
  pros: string[]; cons: string[]; verdict: Verdict; reasons: TechReason[]; volume_distance: number;
  dfm: { process: string; rule_id: string; tooling_cost_min_eur: number; tooling_cost_max_eur: number; tooling_lead_time_weeks: number; envelope_mm: number[]; machine: string }[];
  dfm_feasibility: { process: string; status: string; fails: { check: string; message: string }[] }[];
}
export interface Catalogue {
  ruleset_id: string; placeholder: boolean; selection_rule_id: string; volume_per_month: number; volume_source: string; part_class: string | null;
  part: { upload_id: number; part_no: string; name: string; part_class: string | null; extents_mm: number[] | null; measured: boolean } | null;
  part_classes: string[]; counts: Record<Verdict, number>; techniques: Technique[]; disclaimer: string;
}
export interface TechChoice { part_no: string; technique_id: string; process_family: string; rule_id: string; by: string; at: string; note?: string; previous_process_family?: string | null }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw { status: r.status, message: msg };
  }
  return r.json() as Promise<T>;
}

export const VERDICT_LABEL: Record<Verdict, string> = { recommended: "Recommended", possible: "Possible", not_suitable: "Not suitable" };
export const VERDICT_TONE: Record<Verdict, string> = { recommended: "ok", possible: "warn", not_suitable: "bad" };
export const FAMILY_LABEL: Record<string, string> = { foam_moulded: "Foam moulded", injection_moulded: "Injection moulded", composite: "Composite",
  purchased: "Purchased", plate_cut: "Plate cut", printed: "3D printed", foam_cut: "Foam cut (hot wire)",
  machined: "Machined", vacuum_cast: "Vacuum cast (silicone mould)" };
export const CLASS_LABEL: Record<string, string> = { wing: "Wing", tail: "Tail surface", fuselage: "Fuselage", control_surface: "Control surface",
  fittings: "Fittings", spar: "Spar", rib_plate: "Ribs / plates" };
export const UPLOAD_CLASS: Record<string, string> = { wing: "wing", horizontal_tail: "tail", vertical_tail: "tail", control_surface: "control_surface",
  fuselage: "fuselage", component: "fittings", rib_plate: "rib_plate", spar_tube: "spar", hardware: "fittings", complex: "fittings" };

export const techApi = {
  catalogue: (q: { volume_per_month?: number | null; part_class?: string | null; upload_id?: number | null; part_no?: string | null } = {}) => {
    const p = new URLSearchParams();
    if (q.volume_per_month != null && Number.isFinite(q.volume_per_month) && q.volume_per_month > 0) p.set("volume_per_month", String(q.volume_per_month));
    if (q.part_class) p.set("part_class", q.part_class);
    if (q.upload_id != null) p.set("upload_id", String(q.upload_id));
    if (q.part_no) p.set("part_no", q.part_no);
    const qs = p.toString();
    return req<Catalogue>(`/api/techniques${qs ? "?" + qs : ""}`);
  },
  uploadChoices: (uid: number) => req<{ upload_id: number; current: Record<string, TechChoice>; history: TechChoice[] }>(`/api/uploads/${uid}/techniques/choices`),
  choose: (uid: number, body: { part_no: string; technique_id: string; accepted_by: string; note?: string }) =>
    req<{ upload_id: number; current: Record<string, TechChoice>; history: TechChoice[] }>(`/api/uploads/${uid}/techniques/choices`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  designChoices: (did: number) => req<{ design_id: number; method: string; technique_id: string | null; current: Record<string, TechChoice>; history: TechChoice[] }>(`/api/designs/${did}/techniques/choices`),
};
