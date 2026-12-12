export interface ApiError { status: number; message: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : j.detail && j.detail.message ? `${j.detail.code ? j.detail.code + ": " : ""}${j.detail.message}${j.detail.hint ? " Hint: " + j.detail.hint : ""}` : JSON.stringify(j.detail); } catch { /* ignore */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));   // signed out / session ended: re-check who we are
    throw { status: r.status, message: msg } as ApiError;
  }
  return r.json() as Promise<T>;
}
const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export interface Material { id: string; family: string; density_kg_m3: number; mass_allowance_pct: number; rule_id: string; processes: string[] }
export interface Printer { id: string; vendor: string; model: string; build_volume_mm: number[]; nozzle_diameter_mm: number; nozzle_material: string; enclosed: boolean; supported_materials: string[]; default: boolean }
export interface RulesInfo { ruleset_id: string; placeholder_files: string[]; materials: Material[]; printers: Printer[]; print_defaults: { infill_pct: number; layer_height_mm: number; wall_line_count: number; line_width_mm: number }; disclaimer: string; rule_count: number }
export interface Change { kind: string; detail: string; volume_delta_pct: number; requires_confirmation: boolean }
export interface Analysis {
  part_class: string; confidence: string; unit_scale: number; unit_needs_confirmation: boolean;
  rotation: number[][]; translation_mm: number[]; params: Record<string, any>; flags: string[]; notes: string[];
}
export interface Upload {
  id: number; project_id: number; filename: string; status: string; part_hint: string; sha256: string;
  error: { code: string; message: string; hint: string } | null;
  ingest: { source_kind: string; mesh_derived: boolean; volume_trusted: boolean; n_solids: number;
            changes: Change[]; warnings: string[]; analysis: Analysis } | null;
  confirm: Record<string, any> | null; ruleset_id: string | null; rules_stale: boolean; created_at: string;
  /** confirmed unit scale / proposed unit scale (1 until confirmed) and the detected parameters with every length multiplied by it (mm at the confirmed scale) */
  scale_factor?: number; params_mm?: Record<string, any> | null;
}
export interface MassNode {
  id: string; name: string; level: string; mass_kg: number | null; mass_g: number | null; cg_mm: number[] | null;
  complete: boolean; note: string; material_id: string | null; material_rule_id: string | null; children?: MassNode[];
}
export interface PartInfo {
  part_no: string; name: string; part_class: string; upload_id: number; material_id: string | null;
  bbox_mm: number[]; mesh_derived: boolean; volume_cm3: number | null; volume_trusted: boolean;
  mass: MassNode; status: "OK" | "INCOMPLETE";
}
export interface TreeNode { id: number; name: string; code: string; kind: string; description: string; parent_id: number | null; uploads: number;
  design: { id: number; number: number; method: string; state: string; stale: boolean; checks?: CheckCounts | null } | null;
  /** warn / fail = review / fail of design + balance (CG) checks; balance_not_checked = the error code when the balance check could not run */
  own: { parts: number; mass_kg: number; pass?: number; warn: number; fail: number; balance_not_checked?: string | null };
  total: { subprojects: number; designs: number; parts: number; mass_kg: number; pass?: number; warn: number; fail: number; stale: number;
           balance_not_checked?: number; checks_scope?: string };
  children: TreeNode[] }
export interface Vault { project_id: number; files: number; projects: { project_id: number; name: string; code: string; files: number;
  categories: { key: string; label: string; files: { path: string; size: number; design_id: number | null; project_id: number }[] }[] }[] }
export interface ProjectSummary { id: number; name: string; uploads: { id: number; filename: string; status: string }[] }

// ---- multi-body (assembly) upload: GET/PUT /api/uploads/{id}/bodies
export interface AsmFinding { check: string; status: "PASS" | "WARN" | "FAIL"; message: string; rule_id: string | null; rule_version: number | null; body: number | null; part_no: string | null; location_mm: number[] | null; suggested_fix: string }
export interface AsmRole { role: string; label: string; confidence: number; confidence_label: string; rule_id: string; rule_version: number; reason: string; features: Record<string, any> }
export interface AsmBodyConfirm { index: number; label: string; role: string; proposed_role: string; role_source: string; material_id: string | null; include: boolean; accept_volume: boolean; process_family: string | null; name: string }
export interface AsmBody {
  index: number; label: string; name: string; name_source: string; product: string | null; color: number[] | null; source_type: string;
  kind: "solid" | "surface"; status: "OK" | "REPAIRED" | "OPEN_SURFACE" | "INVALID"; n_faces: number; volume_mm3: number | null; volume_cm3: number | null;
  area_mm2: number; bbox_mm: number[]; extents_mm: number[]; box_dims_mm: number[]; centroid_mm: number[]; valid: boolean; closed: boolean; volume_trusted: boolean;
  free_edges: { count: number; bbox_mm: number[] | null; total_length_mm: number; faces: number[]; edges: { bbox_mm: number[]; mid_mm: number[]; length_mm: number | null; face_index: number; face_type: string }[]; listed: number } | null;
  changes: { code: string; rule_id: string; detail: string }[]; issues: { code: string; severity: string; message: string; hint: string; rule_id: string; location_mm: number[] | null }[];
  role: AsmRole; mirror: { partner: number; partner_label: string; axis: string; plane_mm: number } | null; duplicate_of: number | null; mesh_triangles: number;
  confirmed: AsmBodyConfirm | null; part_no: string | null; mass: MassNode | null; process_family?: string | null;
  suggested_process?: { process_family: string; technique: string; label: string; rule_id: string; reason: string } | null;   // CNC proposal (docs/CNC.md)
  state?: { include: boolean; skipped: boolean; deleted: boolean };                                                          // skip / delete state (docs/ASSEMBLY_SKIP.md)
}
export interface AsmAxes { bbox_mm: number[]; extents_mm: number[]; length_axis: string; span_axis: string; height_axis: string; length_mm: number; span_mm: number; height_mm: number;
  mirror_plane: { axis: string; at_mm: number } | null; rotation_to_aircraft: number[][]; is_identity: boolean; confidence: string; rule_id: string; notes: string[] }
export interface AssemblyView {
  upload_id: number; filename: string; status: string; disclaimer: string; units: string; rules_from_file: boolean; timing_s: Record<string, number> | null;
  summary: { bodies: number; closed: number; open_surfaces: number; repaired: number; invalid: number; valid_closed: number; mirror_pairs: number; duplicate_groups: number; faces: number; triangles: number; volume_trusted_cm3: number; roles: Record<string, number> };
  axes: AsmAxes; counts: Record<string, number>; mirror_pairs: { a: number; b: number; axis: string; plane_mm: number }[]; duplicates: number[][];
  interference: Record<string, any>; changes: { body: number; label: string; code: string; detail: string }[]; warnings: string[]; findings: AsmFinding[];
  confirm: { confirmed_by: string; confirmed_at: string; apply_orientation: boolean } | null; mass: MassNode | null; bodies: AsmBody[];
  roles: { id: string; label: string }[]; process_families: string[];
  deleted?: import("./skip/skipApi").DeletedBody[]; body_counts?: import("./skip/skipApi").Counts;
}
export interface AsmBodyIn { index: number; role?: string | null; material_id?: string | null; include?: boolean; accept_volume?: boolean; process_family?: string | null }

export interface Finding { check: string; status: "PASS" | "WARN" | "FAIL"; message: string; rule_id: string | null; rule_version: number | null; part_no: string | null; location_mm: number[] | null; suggested_fix: string }
export interface Feature { kind: string; rule_id: string; rule_version: number; params: Record<string, any>; location_mm: number[] | null }
export interface Orientation { build_direction: string; size_mm: number[]; fits: boolean; stable: boolean; supports_needed: boolean; overhang_area_mm2: number; support_volume_mm3: number; contact_area_mm2: number; reason: string }
export interface DesignPart { part_no: string; name: string; label?: string; assembly?: string; subgroup?: string; item?: string; sub_item?: string; asm_item?: string; kind: string; material_id: string; material_rule_id: string | null; process: string; standard: boolean; qty: number; mass_g: number | null; mass_note: string; volume_cm3: number | null; bbox_mm: number[]; features: Feature[]; orientation: Orientation | null }
export interface PlacedCS { name: string; part_no: string; span_mm: number[]; hinge_line_x_mm: number[]; nose_radius_mm: number; gap_mm: number; hinges: number; pin: string; deflection_checked_deg: number; segment: number; polygon_mm: number[][] }
export interface PlacedComponent { component_id: string; label: string; part_no: string; segment: number; span_mm: number; chord_x_mm: number; mass_g: number; rule_id: string; span_frac: number; chord_frac: number; rotate_90: boolean; retention?: string; retention_requested?: string; retention_reason?: string | null }
export interface ComponentDef { id: string; type: string; name: string; rule_id: string; mass_g: number; dimensions_mm: number[]; sections: string[]; needs_hatch: boolean }
export interface Design {
  id: number; project_id: number; upload_id: number; number: number; method: string; status: string; state: string;
  options: Record<string, any>; ruleset_id: string | null; rules_stale: boolean; error: { code: string; message: string; hint: string } | null;
  created_by: string; created_at: string; kernel: Record<string, string> | null;
  summary: { printer_id: string | null; material_id: string; segments: number; cuts_y_mm: number[]; infill_pct: number | null; printed_mass_kg: number; purchased_mass_kg: number; panel_mass_kg: number; plates: number; findings: { PASS: number; WARN: number; FAIL: number };
    components?: PlacedComponent[]; control_surfaces?: PlacedCS[]; method?: string; parts_count?: number; ribs?: number; total_plies?: number; layup?: { part_no: string; name: string; material: string; plies: number; angles_deg: number[]; ply_thickness_mm: number; laminate_thickness_mm: number; target_thickness_mm: number; exact: boolean; area_mm2_per_ply: number }[];
    mould_split?: { y_mm: number; le_xz_mm: number[]; te_xz_mm: number[] }[];
    foam_pieces?: number; hotwire?: { part_no: string; plane_a_y_mm: number; plane_b_y_mm: number; wire_span_mm: number; kerf_mm: number; margin_mm: number; block_a_mm: number[]; block_b_mm: number[] }[]; flat?: { part_no: string; holes: number; kerf_mm: number }[]; assembly?: boolean; bolts?: number; wing_segments?: number; fuselage_segments?: number; assembly_make?: MakeResult; bodies_made?: number; mass_unknown_parts?: number } | null;
  balance_check?: { findings: Finding[]; error: string | null; code?: string | null; counts: { PASS: number; WARN: number; FAIL: number } } | null;
  /** server-side pass / review / fail of design + balance checks (GET /api/designs/{id} and the project design list) */
  checks?: CheckCounts | null;
  notes?: string[]; findings?: Finding[]; plates?: { index: number; bed_mm: number[]; placements: { part_no: string; x: number; y: number }[] }[]; parts?: DesignPart[]; disclaimer?: string;
}
export interface PointMass { name: string; mass_g: number; x_mm: number; y_mm: number; z_mm: number; box_mm?: number[] }
export interface Balance {
  design_id: number; ruleset_id: string; design_ruleset_id: string | null; placeholder_rules: boolean; disclaimer: string;
  frame: { axes: string; mirror_plane_y_mm: number; note: string; parts_modelled: number; mirror_copies_added: number };
  total_mass_g: number; structure_mass_g: number; point_mass_total_g: number; cg_mm: number[]; cg_pct_mac: number | null;
  mac: { length_mm: number; le_x_mm: number; te_x_mm: number; y_from_root_mm: number; station_y_mm: number; z_mm: number; semispan_mm: number;
    root_chord_mm: number; tip_chord_mm: number; le_sweep_deg: number; root_le_mm: number[]; formula: string } | null;
  no_mac_reason: string | null;
  envelope: { rule_id: string; rule_version: number; forward_limit_pct_mac: number; aft_limit_pct_mac: number; warn_margin_pct_mac: number;
    forward_x_mm: number | null; aft_x_mm: number | null; max_lateral_offset_mm: number | null; mass_rule_id: string; max_total_mass_g: number; mass_warn_margin_pct: number };
  inertia_kg_m2: { ixx: number; iyy: number; izz: number; ixy: number; ixz: number; iyz: number; about: string; convention: string };
  point_masses: PointMass[]; excluded_parts: { part_no: string; name: string; reason: string }[]; findings: Finding[];
  suggestion: { target: string; needed: boolean; text: string; note: string; target_pct_mac?: number; target_x_mm?: number;
    move: { name: string; mass_g: number; from_x_mm: number; to_x_mm: number; shift_x_mm: number; direction: string; chosen: string } | null;
    ballast: { arm_x_mm: number; arm_source: string; mass_g: number | null; new_total_mass_g?: number; exceeds_mass_limit?: boolean; reason?: string } | null };
  notes: string[]; point_masses_updated: { by: string; at: string } | null;
  design_target?: DesignTargetBlock;        // only present when the project has a design CG target
}
export interface CgTargetStored { mode: "x_mm" | "pct_mac"; value: number; tolerance: number | null; source: string }
export interface CgTargetView {
  set: boolean; target: CgTargetStored | null; mac_available: boolean; note: string;
  rule: { rule_id: string; rule_version: number; default_tolerance_mm: number; default_tolerance_pct_mac: number; fail_beyond_tolerance_factor: number; placeholder: boolean } | null;
}
export interface ZoneBudget { name: string; arm_x_mm: number; side: string; feasible: boolean; min_added_g: number | null; max_added_g: number | null; unbounded: boolean;
  max_added_within_mass_limit_g: number | null; cg_at_max_x_mm: number | null; mass_limit_headroom_g: number; note: string }
export interface PointMassTravel { name: string; mass_g: number; x_mm: number; min_x_mm: number; max_x_mm: number; within_modelled_extent: boolean;
  reachable_min_x_mm: number | null; reachable_max_x_mm: number | null; note: string }
export interface DesignTargetBlock {
  set: true; evaluable: boolean; rule_id: string; error?: { code: string; message: string; hint: string };
  mode?: string; source?: string; rule_version?: number; target_x_mm?: number; target_pct_mac?: number | null;
  tolerance?: { value: number; unit: string; origin: string; mm: number; pct_mac: number | null; fail_beyond_multiple_x: number };
  band_x_mm?: number[]; cg_x_mm?: number; cg_pct_mac?: number | null; error_mm?: number; error_pct_mac?: number | null; error_over_tolerance_x?: number;
  within_tolerance?: boolean; verdict?: "PASS" | "WARN" | "FAIL"; envelope_check?: string; disclaimer?: string;
  zone_mass_budget?: ZoneBudget[]; point_mass_travel?: PointMassTravel[];
}
export interface DashProject { id: number; name: string; created_at: string; designs: number; demo?: boolean;
  uploads: { id: number; filename: string; status: string; part_class: string | null; plan: { semispan_mm: number; root_chord_mm: number; tip_chord_mm: number; le_sweep_deg: number } | null }[];
  latest_design: { id: number; number: number; status: string; state: string; method: string; summary: Design["summary"]; error: Design["error"]; warn: number; fail: number;
    /** pass / review / fail of design + balance checks (warn / fail above are the same numbers); null until READY */
    checks?: CheckCounts | null } | null }
export interface Featured { project_id: number; project_name: string; design_id: number; number: number; method: string; summary: Design["summary"]; ruleset_id: string; part_class: string | null; checks?: CheckCounts;
  params: Record<string, number | null>; plan: { semispan_mm: number; root_chord_mm: number; tip_chord_mm: number; le_sweep_deg: number } | null }
export interface Dashboard {
  activity: { ts: string; text: string; kind: string }[]; featured: Featured | null;
  stats: { uploads: number; projects: number; designs: number; parts: number; panel_mass_g: number; open_warnings: number; open_failures: number;
           checks_scope?: string; balance_not_checked?: { project_id: number; design_id: number; code: string | null }[] };
  ruleset: { id: string; placeholder_files: number; rule_count: number };
  printers: { id: string; model: string; build_volume_mm: number[]; enclosed: boolean; nozzle: string; materials: string[]; default: boolean }[];
  projects: DashProject[];
}

/** One Make for a whole airframe (docs/ASSEMBLY_MAKE.md): the proposed process per body, then one production pack. */
export interface MakePlanPart {
  index: number; label: string; name: string; part_no: string; role: string; role_label: string; part_class: string; shape_class: string; class_source: string;
  material_id: string | null; material_family: string | null; body_status: string; extents_mm: number[]; volume_cm3: number | null;
  choice: string; choice_label: string; process_family: string; build: "generate" | "as_drawn" | null; can_generate: boolean; generate_note: string;
  reason: string; rule_id: string | null; options: string[]; generator_options: string[];
  carried_from?: { rev: number; upload_id: number; label: string | null } | null; carry_note?: string;
  /** a control surface modelled as its own body: made with its wing / tail in the same Make (rule ING-CLS-CSB) */
  control_surface_of?: { index: number; label: string; part_no: string; rule_id: string; rule_version: number; text: string } | null;
}
export interface MakePlan {
  upload_id: number; filename: string; ruleset_id: string; volume_per_month: number; plan_hash: string; disclaimer: string;
  techniques: { id: string; label: string; process_family: string; rule_id: string; generator_method: string }[];
  parts: MakePlanPart[]; skipped: { index: number; label: string; name: string; role: string }[]; deleted: { index: number; label: string; name: string }[];
  counts: { bodies: number; parts: number; generate: number; as_drawn: number; bought: number; skipped: number; deleted: number };
  revision?: { link_id: number; source_upload_id: number; source_rev: number; confirmed_by: string; carried: number } | null;
}

/** Remember decisions across revisions (docs/REMEMBER_DECISIONS.md, rule CHG-REM-001). */
export type RevStatus = "same" | "changed" | "new" | "removed";
export interface RevDiff { what: string; unit: string; source: unknown; new: unknown; tolerance: string; rule_id: string; change_pct?: number; moved_mm?: number; note?: string }
export interface RevEarlier { role?: string; material_id?: string | null; include?: boolean; deleted?: boolean; process_family?: string | null; name?: string | null;
  make?: { choice: string; build: string | null; choice_label: string | null } | null; part_class?: string; unit_scale?: number; apply_orientation?: boolean }
export interface RevBody {
  index: number; label: string; name: string; status: RevStatus; diffs: RevDiff[]; rule_id: string; proposed_role: string; body_status?: string;
  extents_mm?: number[]; volume_cm3?: number | null; source_index: number | null; source_label: string | null; source_name: string | null;
  earlier: RevEarlier | null; carried: (RevEarlier & { material_source?: string | null; notes: string[] }) | null;
  possible_rename_of: { index: number; label: string; name: string } | null;
}
export interface RevCandidate { upload_id: number; rev: number; filename: string; confirmed_by: string | null; confirmed_at: string | null; created_at: string | null }
export interface RevLink { id: number; upload_id: number; source_upload_id: number; kind: string; rev: number; source_rev: number; picked_by: string; match_hash: string;
  rule_id: string; rule_version: number; counts: Record<RevStatus, number>; carried: Record<string, unknown>; answered: Record<string, unknown>; confirmed_by: string; confirmed_at: string | null }
export interface RevisionMatch {
  upload_id: number; rev: number; kind: "assembly" | "single"; status: string; rule_id: string; rule_version: number; tolerances: Record<string, number>;
  candidates: RevCandidate[]; can_confirm: boolean; source: (RevCandidate & { picked_by: "latest" | "person" }) | null; reason?: string;
  units: { status: "same" | "changed"; reason: string; carried: { unit_scale: number; units?: string } | null; evidence: Record<string, unknown> } | null;
  orientation: { status: "same" | "changed"; reason: string; carried: { apply_orientation: boolean; saved: { steps: string[]; label: string } | null } | null } | null;
  bodies: RevBody[]; removed: (RevBody | { index: number; label: string; name: string; status: "removed"; earlier: RevEarlier; rule_id: string })[];
  counts: Record<RevStatus, number>; needs_answer: number[]; match_hash: string | null; summary?: string;
  make?: { design_id: number; number: number; confirmed_by: string } | null; link: RevLink | null;
}
export interface RevAnswer { index: number; role?: string | null; material_id?: string | null; include: boolean; deleted?: boolean | null; process_family?: string | null }
export interface RevConfirmIn { confirmed_by: string; source_upload_id: number; match_hash: string; answers?: RevAnswer[]; accept_units?: boolean; apply_orientation?: boolean | null;
  single?: { part_class: string; unit_scale: number; accept_unit_scale: boolean; apply_orientation: boolean; material_id: string | null } | null }
export interface MakeIn { confirmed_by: string; volume_per_month?: number | null; parts: { part_no: string; choice: string; build?: string | null }[]; plan_hash?: string }
export type MakeStatus = "ready" | "needs_attention" | "failed" | "bought" | "skipped";
export interface MakeResultPart {
  index: number; label: string; name: string; part_no: string; choice: string; choice_label: string | null; build: string; process_family: string | null;
  material_id: string | null; status: MakeStatus; fail: number; warn: number; parts: string[]; error: { code: string; message: string; hint: string } | null;
  dfm?: { process: string; status: string } | null; files?: string[];
  made_with?: { label: string; part_no: string; rule_id: string } | null;
}
export interface MakeResult {
  counts: { ready: number; needs_attention: number; failed: number; bought: number; skipped: number; deleted: number };
  volume_per_month: number | null; parts: MakeResultPart[]; skipped: { index: number; label: string; name: string }[];
}

export const api = {
  revisionMatch: (uid: number, sourceUploadId?: number | null) => req<RevisionMatch>(`/api/uploads/${uid}/revision-match${sourceUploadId ? `?source_upload_id=${sourceUploadId}` : ""}`),
  revisionConfirm: (uid: number, body: RevConfirmIn) => req<{ link: RevLink; summary: string; counts: Record<RevStatus, number>; upload_id: number; status: string }>(`/api/uploads/${uid}/revision-match/confirm`, json("POST", body)),
  makePlan: (uid: number, volumePerMonth?: number | null) => req<MakePlan>(`/api/uploads/${uid}/make-plan${volumePerMonth ? `?volume_per_month=${volumePerMonth}` : ""}`),
  makeAssembly: (uid: number, body: MakeIn) => req<{ id: number; number: number; status: string }>(`/api/uploads/${uid}/make`, json("POST", body)),
  dashboard: () => req<Dashboard>("/api/dashboard"),
  createDesign: (uid: number, body: unknown) => req<Design>(`/api/uploads/${uid}/designs`, json("POST", body)),
  setControlSurfaces: (did: number, control_surfaces: unknown[], created_by: string) => req<Design>(`/api/designs/${did}/control-surfaces`, json("POST", { control_surfaces, created_by })),
  sketchPolygons: (uid: number) => req<{ upload_id: number; polygons_mm: number[][][] }>(`/api/uploads/${uid}/sketch-polygons`),
  sketchTemplateUrl: (uid: number) => `/api/uploads/${uid}/sketch-template.dxf`,
  components: () => req<ComponentDef[]>("/api/components"),
  setComponents: (did: number, components: unknown[], created_by: string) => req<Design>(`/api/designs/${did}/components`, json("POST", { components, created_by })),
  design: (id: number) => req<Design>(`/api/designs/${id}`),
  balance: (id: number, q: { movable?: string; target?: "nearest" | "middle" | "design"; ballast_x_mm?: number | null } = {}) => {
    const p = new URLSearchParams();
    if (q.movable) p.set("movable", q.movable);
    if (q.target) p.set("target", q.target);
    if (q.ballast_x_mm != null && Number.isFinite(q.ballast_x_mm)) p.set("ballast_x_mm", String(q.ballast_x_mm));
    const qs = p.toString();
    return req<Balance>(`/api/designs/${id}/balance${qs ? "?" + qs : ""}`);
  },
  setPointMasses: (id: number, point_masses: PointMass[], updated_by: string) => req<Balance>(`/api/designs/${id}/point-masses`, json("PUT", { point_masses, updated_by })),
  cgTarget: (pid: number) => req<CgTargetView>(`/api/projects/${pid}/cg-target`),
  setCgTarget: (pid: number, t: { mode: string; value: number; tolerance?: number | null; source?: string }) => req<CgTargetView>(`/api/projects/${pid}/cg-target`, json("PUT", t)),
  clearCgTarget: (pid: number) => req<CgTargetView>(`/api/projects/${pid}/cg-target`, { method: "DELETE" }),
  designs: (pid: number) => req<Design[]>(`/api/projects/${pid}/designs`),
  designGlbUrl: (id: number) => `/api/designs/${id}/glb`,
  exportUrl: (id: number) => `/api/designs/${id}/export`,
  rules: () => req<RulesInfo>("/api/rules/active"),
  projects: () => req<ProjectSummary[]>("/api/projects"),
  createProject: (name: string, extra: { parent_id?: number | null; kind?: "project" | "master"; code?: string; description?: string } = {}) =>
    req<{ id: number }>("/api/projects", json("POST", { name, ...extra })),
  moveProject: (id: number, parent_id: number | null) => req<{ id: number }>(`/api/projects/${id}`, json("PATCH", { move: true, parent_id })),
  masterTree: () => req<TreeNode[]>("/api/master-tree"),
  projectTree: (id: number) => req<TreeNode>(`/api/projects/${id}/tree`),
  vault: (id: number) => req<Vault>(`/api/projects/${id}/vault`),
  vaultFileUrl: (root: number, project_id: number, path: string) => `/api/projects/${root}/vault/file?project_id=${project_id}&path=${encodeURIComponent(path)}`,
  masterPackageUrl: (id: number) => `/api/projects/${id}/master-package`,
  project: (id: number) => req<{ id: number; name: string; parent_id: number | null; kind: string; code: string; description: string; cg_target: CgTargetStored | null; uploads: Upload[] }>(`/api/projects/${id}`),
  upload: (pid: number, file: File, hint: string) => {
    const f = new FormData(); f.append("file", file); f.append("part_hint", hint);
    return req<Upload>(`/api/projects/${pid}/uploads`, { method: "POST", body: f });
  },
  uploadProgress: (pid: number, file: File, hint: string, onProgress: (pct: number) => void) => new Promise<Upload>((resolve, reject) => {
    const f = new FormData(); f.append("file", file); f.append("part_hint", hint);
    const x = new XMLHttpRequest();
    x.open("POST", `/api/projects/${pid}/uploads`);
    x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress((e.loaded / e.total) * 100); };
    x.onload = () => { try { const j = JSON.parse(x.responseText); x.status < 300 ? resolve(j) : reject(new Error(typeof j.detail === "string" ? j.detail : "Upload failed")); } catch { reject(new Error("Upload failed")); } };
    x.onerror = () => reject(new Error("Could not reach the server"));
    x.send(f);
  }),
  getUpload: (id: number) => req<Upload>(`/api/uploads/${id}`),
  confirm: (id: number, body: unknown) => req<Upload>(`/api/uploads/${id}/confirm`, json("POST", body)),
  parts: (id: number) => req<{ upload: Upload; parts: PartInfo[] }>(`/api/uploads/${id}/parts`),
  setMaterial: (partNo: string, material_id: string | null) => req<PartInfo>(`/api/parts/${partNo}/material`, json("PUT", { material_id })),
  mass: (pid: number) => req<{ ruleset_id: string; placeholder_rules: boolean; tree: MassNode }>(`/api/projects/${pid}/mass`),
  glbUrl: (id: number, v: string | null) => `/api/uploads/${id}/glb?v=${v ?? ""}`,
  bodies: (id: number) => req<AssemblyView>(`/api/uploads/${id}/bodies`),
  confirmBodies: (id: number, body: { confirmed_by: string; apply_orientation: boolean; default_material_id: string | null; bodies: AsmBodyIn[] }) =>
    req<AssemblyView>(`/api/uploads/${id}/bodies`, json("PUT", body)),
};

/** Every finding the release gate sees for a design: the stored design checks plus the balance (CG) checks, which are evaluated separately.
 *  Pages that show a pass/fail summary use this so a blocking BAL-CG-001 FAIL is never missing from it. */
export function allFindings(d: Design): Finding[] { return [...(d.findings ?? []), ...(d.balance_check?.findings ?? [])]; }
export function findingCounts(d: Design): { PASS: number; WARN: number; FAIL: number } {
  const c = { PASS: 0, WARN: 0, FAIL: 0 };
  for (const f of allFindings(d)) c[f.status]++;
  return c;
}

/** pass / review / fail of the stored design checks plus the balance (CG) checks, computed once on the server
 *  (balance_service.check_counts) and returned by the dashboard, project tree, design list and variant comparison.
 *  balance: "checked", "not_checked" (balance_code says why; the numbers are then the design checks only) or "not_ready". */
export interface CheckCounts { PASS: number; WARN: number; FAIL: number; balance: "checked" | "not_checked" | "not_ready";
  balance_code: string | null; balance_error: string | null }

/** "balance not checked: CODE" when the balance part is missing from a count, else "" (never a silent zero). */
export function balanceNote(c: { balance?: string; balance_code?: string | null } | null | undefined): string {
  return c && c.balance === "not_checked" ? `balance not checked: ${c.balance_code ?? "UNKNOWN"}` : "";
}
/** The label under every pass / review / fail number. */
export function checksScope(c: { balance?: string; balance_code?: string | null } | null | undefined): string {
  const n = balanceNote(c);
  return n ? `design checks only (${n})` : "design + balance";
}
