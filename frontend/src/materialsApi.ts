// Material library API (GET /api/materials, POST /api/materials/import ..., per-body assignment). Same error shape as api.ts, plus the
// row-level import errors (`detail.errors`) so the page can list every bad row.
export interface MatRowError { row: number; line: number | null; id: string | null; field: string | null; code: string; message: string; hint: string }
export interface MatApiError { status: number; message: string; code?: string; hint?: string; errors?: MatRowError[] }
export interface MatData { id: string; name: string; family: string; density_kg_m3: number; family_label?: string; grade?: string; thickness_min_mm?: number; thickness_max_mm?: number;
  allowable_tensile_mpa?: number; allowable_compressive_mpa?: number; allowable_shear_mpa?: number; mass_allowance_pct?: number; shrink_pct?: number;
  requires_hardened_nozzle?: boolean; processes?: string[]; supplier?: string; datasheet_ref?: string; notes?: string }
export interface LibMaterialRow {
  id: string; name: string; family: string; status: "proposed" | "released" | "revoked"; revision: number; verified: boolean; released: boolean; data: MatData;
  fingerprint: string; source_note: string; source_file: string; source_sha256: string; source_format: string; imported_by: string; imported_at: string;
  released_by: string | null; released_at: string | null; release_note: string | null; revoked_by: string | null; revoked_at: string | null; revoke_note: string | null;
}
export interface RuleMaterialRow { id: string; family: string; density_kg_m3: number; mass_allowance_pct: number; rule_id: string; processes: string[]; source: "rules" }
export interface MaterialsInfo {
  ruleset_id: string; placeholder_files: string[]; rules_file: boolean; disclaimer: string;
  policy: { import_limits: { rule_id: string; max_rows_count: number; min_source_note_chars_count: number }; release_policy: { rule_id: string; require_release_note: boolean; min_release_note_chars_count: number; releaser_may_be_importer: boolean };
            placeholder_material: { rule_id: string; placeholder_material_id: string } } | null;
  rules: RuleMaterialRow[]; library: LibMaterialRow[];
}
export interface ImportResult { file: string; format: string; sha256: string; rows_read: number; new: string[]; replaced: string[]; aliases_applied: { column: string; used_as: string }[]; dry_run: boolean; entries: MatData[]; note: string }
export interface Selectable { id: string; name: string; family: string; density_kg_m3: number; mass_allowance_pct: number; rule_id: string | null; source: "rules" | "library"; processes: string[] }
export interface BodyAssign {
  index: number; label: string; part_no: string | null; name: string; role: string; proposed_role: string; process_family: string | null; include: boolean; status: string;
  confirmed_material_id: string | null; assignment: { material_id: string; source: string; by: string; at: string; basis: "manual" | "auto"; rule_id: string | null } | null; material_id: string | null;
  material_source: "assignment" | "confirmation" | "none"; placeholder: boolean;
}
export interface AutoState { available: boolean; rule_id: string; released_library_count: number; can_undo: boolean;
  last_run: { id: number; by: string; at: string; count: number; rule_id: string; rule_version: number } | null }
export type AutoStatus = "will_assign" | "keep_manual" | "no_match" | "ambiguous" | "excluded" | "unchanged";
export interface AutoScope { scope: "unassigned" | "all" | "selected" | "role" | "process_family"; indexes?: number[]; roles?: string[]; process_families?: string[]; replace_manual: boolean }
export interface AutoSnap { material_id: string; source: string; basis: "manual" | "auto"; rule_id: string | null; by: string; at: string }
export interface AutoRow { index: number; label: string; part_no: string | null; name: string; role: string; process_family: string | null; include: boolean;
  current: AutoSnap | null; confirmed_material_id: string | null; suggestion: { material_id: string; name: string } | null; rule_id: string | null;
  reason: string; hint: string; status: AutoStatus; replaces: "manual" | "auto" | null; candidates: string[] }
export interface AutoPreview { upload_id: number; ruleset_id: string; rule_id: string; rule_version: number; unmatched_rule_id: string; unmatched_rule_version: number;
  ambiguous_policy: string; scope: string; replace_manual: boolean; released_library_count: number; preview_hash: string;
  counts: Record<AutoStatus, number> & { in_scope: number; not_in_scope: number; replaces_manual: number };
  groups: { status: AutoStatus; reason: string; hint: string; count: number; labels: string[] }[]; rows: AutoRow[]; note: string }
export interface MatFinding { check: string; status: "WARN" | "FAIL"; rule_id: string; rule_version: number; material_id: string | null; part_nos: string[]; message: string; suggested_fix: string }
export interface AssignView {
  upload_id: number; status: string; rules_file: boolean; placeholder_material_id: string | null;
  counts: { bodies: number; included: number; skipped?: number; deleted?: number; assigned: number; on_placeholder: number; without_material: number; auto_assigned: number };
  auto: AutoState; bodies: BodyAssign[]; selectable: Selectable[]; findings: MatFinding[]; note: string;
}
export interface AssignIn { assigned_by: string; items?: { index: number; material_id: string | null }[]; note?: string;
  bulk?: { material_id: string | null; indexes?: number[]; roles?: string[]; process_families?: string[]; only_unassigned?: boolean; all_bodies?: boolean } }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: MatApiError = { status: r.status, message: r.statusText };
    try {
      const j = await r.json();
      if (typeof j.detail === "string") e = { status: r.status, message: j.detail };
      else if (j.detail && typeof j.detail === "object" && !Array.isArray(j.detail)) e = { status: r.status, message: `${j.detail.code}: ${j.detail.message} ${j.detail.hint ?? ""}`.trim(), code: j.detail.code, hint: j.detail.hint, errors: j.detail.errors };
      else e = { status: r.status, message: JSON.stringify(j.detail) };
    } catch { /* ignore */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const matApi = {
  list: () => req<MaterialsInfo>("/api/materials"),
  importFile: (file: File, source_note: string, imported_by: string, dry_run: boolean) => {
    const f = new FormData(); f.append("file", file); f.append("source_note", source_note); f.append("imported_by", imported_by); f.append("dry_run", String(dry_run));
    return req<ImportResult>("/api/materials/import", { method: "POST", body: f });
  },
  release: (id: string, released_by: string, note: string) => req<LibMaterialRow>(`/api/materials/${id}/release`, post({ released_by, note })),
  revoke: (id: string, revoked_by: string, note: string) => req<LibMaterialRow>(`/api/materials/${id}/revoke`, post({ revoked_by, note })),
  discard: (id: string, discarded_by: string) => req<{ discarded: string }>(`/api/materials/${id}/discard`, post({ discarded_by })),
  assignView: (uid: number) => req<AssignView>(`/api/uploads/${uid}/materials`),
  assign: (uid: number, body: AssignIn) => req<AssignView & { changed: unknown[]; skipped_excluded: string[]; parts_updated: number }>(`/api/uploads/${uid}/materials/assignments`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  autoPreview: (uid: number, scope: AutoScope) => req<AutoPreview>(`/api/uploads/${uid}/materials/auto-preview`, post(scope)),
  autoApply: (uid: number, scope: AutoScope, preview_hash: string, skip_indexes: number[], assigned_by: string) =>
    req<AssignView & { changed: unknown[]; run_id: number; parts_updated: number }>(`/api/uploads/${uid}/materials/auto-apply`, post({ ...scope, preview_hash, skip_indexes, assigned_by, confirm: true })),
  autoUndo: (uid: number, assigned_by: string) =>
    req<AssignView & { restored: { index: number; label: string }[]; skipped: { index: number; label: string; reason: string }[] }>(`/api/uploads/${uid}/materials/auto-undo`, post({ assigned_by, confirm: true })),
};
export const MAT_TEMPLATE_CSV = "id,name,family,density_kg_m3,thickness_min_mm,thickness_max_mm,allowable_tensile_mpa,mass_allowance_pct,shrink_pct,processes,datasheet_ref\n" +
  "my_material_id,My material name,polymer,<density from the datasheet>,,,,,,print,<datasheet reference>\n";
