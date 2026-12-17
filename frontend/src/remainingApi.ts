// Remaining-scope tools: servo linkage, living hinge, mesh sliver guard, snapshot parity. Own module; errors carry the server's code + message + hint.
export interface RmnError { status: number; code: string; message: string; hint: string }
export interface Finding { check: string; status: "PASS" | "WARN" | "FAIL"; code: string; message: string; hint?: string; rule_id: string }
export interface RmnSummary { disclaimer: string; available: boolean; ruleset_id: string; placeholder: boolean; error: { code: string; message: string; hint: string } | null;
  interpretation: { snapshot_parity: string };
  rules: null | { linkage: string; living_hinge: string; fuselage_quick_release: string; mesh_guard: string; snapshot: string;
    linkage_defaults: { servo_arm_length_mm: number; arm_length_options_mm: number[]; servo_max_rotation_deg: number; max_pushrod_angle_deg: number };
    living_hinge_defaults: { hinge_thickness_mm: number; flex_length_mm: number; max_deflection_deg: number; materials: { material: string; process: string; allowable_strain_pct: number }[] } } }
export interface LinkRow { deflection_deg: number; servo_deg: number | null; arm_angle_deg: number | null; horn_angle_deg: number | null; bind: boolean }
export interface LinkResult { arm_length_mm: number; horn_radius_mm: number; rod_length_mm: number; lever_ratio: number; neutral_perpendicular: boolean; rows: LinkRow[];
  bind_at_deg: number[]; max_servo_deg: number | null; max_arm_angle_deg: number | null; max_horn_angle_deg: number | null; servo_limit_deg: number;
  achievable_deflection_deg: { plus: number; minus: number } }
export interface LinkCheck { disclaimer: string; rule_id: string; verdict: string; result: LinkResult; findings: Finding[];
  arm_options?: { arm_length_mm: number; status: string; max_servo_deg: number | null; max_pushrod_angle_deg: number | null; rod_length_mm?: number; codes: string[] }[] }
export interface HingeCheck { disclaimer: string; rule_id: string; verdict: string; material: string; process: string; thickness_mm: number; flex_length_mm: number; deflection_deg: number;
  strain_pct: number; allowable_strain_pct: number; utilisation_ratio: number; max_deflection_deg: number; min_flex_length_mm: number; findings: Finding[] }
export interface MeshLocation { category: string; count: number; hint: string; station_mm: number; triangle_ids: number[] }
export interface MeshGuard { disclaimer: string; cached: boolean; rule_id: string; verdict: string; triangles: number; flagged_pct: number; thin_wall_pct: number; min_angle_deg: number;
  counts: Record<string, number>; locations: MeshLocation[]; findings: Finding[]; changed_geometry: boolean; repair?: { repaired_from_upload: number; repaired_from_filename: string; removed_triangles: number; confirmed_by: string } | null;
  thresholds: Record<string, number> }
export interface RepairResult { disclaimer: string; applied: boolean; original_changed: boolean; new_upload_id: number; project_id: number; filename: string; removed_triangles: number; triangles_before: number; triangles_after: number; outline_moved_mm: number; [k: string]: unknown }
export interface RepairPreview { disclaimer: string; applied: boolean; [k: string]: unknown }
export interface Parity { rule_id: string; ruleset_id: string; active_ruleset_id: string; verdict: string; findings: Finding[]; changes_total: number; design_ids?: number[]; changes?: unknown[] }
export interface ParityAll { disclaimer: string; rule_id: string; active_ruleset_id: string; verdict: string; rulesets: Parity[] }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: RmnError = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
    try {
      const j = await r.json(); const d = j.detail;
      if (d && typeof d === "object" && "code" in d) e = { status: r.status, code: d.code, message: d.message, hint: d.hint ?? "" };
      else e.message = typeof d === "string" ? d : JSON.stringify(d);
    } catch { /* keep the status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const errText = (e: unknown) => { const x = e as Partial<RmnError>; return x?.code ? `${x.code}: ${x.message} ${x.hint ?? ""}`.trim() : (e as Error)?.message ?? String(e); };

export interface PartCountGroup { rule_id: string; message: string; part_nos?: string[]; part_no?: string; kind?: string; variants?: number; saves_part_numbers?: number }
export interface PartCount { disclaimer: string; rule_id: string; verdict: string; part_numbers: number; part_numbers_saved_if_merged: number; note: string;
  merge_candidates: PartCountGroup[]; symmetry_candidates: PartCountGroup[]; variant_families: PartCountGroup[] }

export interface NextStepAction { label: string; tab?: string; anchor?: string; route?: string }
export interface NextStep { id: string; rule_id: string; title: string; why: string; action: NextStepAction | null }
export interface NextSteps { design_id: number; rule_id: string; rule_version: number; stuck: boolean; stuck_message: string | null; stuck_after_s: number; suggestions: NextStep[]; disclaimer: string }

export const remainingApi = {
  nextSteps: (did: number, idleS: number) => req<NextSteps>(`/api/designs/${did}/next-steps?idle_s=${Math.max(0, Math.round(idleS))}`),
  partCount: (did: number) => req<PartCount>(`/api/designs/${did}/part-count`),
  summary: () => req<RmnSummary>("/api/remaining/summary"),
  linkage: (b: Record<string, unknown>) => req<LinkCheck>("/api/remaining/linkage/check", post(b)),
  hinge: (b: Record<string, unknown>) => req<HingeCheck>("/api/remaining/living-hinge/check", post(b)),
  coupon: (format: "step" | "stl") => `/api/remaining/living-hinge/coupon?format=${format}`,
  meshGuard: (uid: number, fresh = false) => req<MeshGuard>(`/api/uploads/${uid}/mesh-guard${fresh ? "?fresh=true" : ""}`),
  repairPreview: (uid: number) => req<RepairPreview>(`/api/uploads/${uid}/mesh-guard/repair-preview`, { method: "POST" }),
  repair: (uid: number, confirmedBy: string) => req<RepairResult>(`/api/uploads/${uid}/mesh-guard/repair`, post({ confirm: true, confirmed_by: confirmedBy })),
  parityAll: () => req<ParityAll>("/api/snapshot-parity"),
  parityDesign: (did: number) => req<Parity>(`/api/designs/${did}/snapshot-parity`),
};
