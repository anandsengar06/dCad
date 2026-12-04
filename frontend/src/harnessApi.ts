// Wiring harness planning API (docs/HARNESS.md). Errors carry the server's code + message + hint (and row-level import errors).
export interface HxError { status: number; code: string; message: string; hint: string; errors?: { row: number; column: string; code: string; message: string; hint: string }[] }
export const errText = (e: unknown) => { const x = e as Partial<HxError>; return x?.code ? `${x.code}: ${x.message} ${x.hint ?? ""}`.trim() : (e as Error)?.message ?? String(e); };

export async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: HxError = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
    try {
      const j = await r.json(); const d = j.detail;
      if (d && typeof d === "object" && "code" in d) e = { status: r.status, code: d.code, message: d.message, hint: d.hint ?? "", errors: d.errors };
      else if (typeof d === "string") { const m = /^([A-Z_]+): (.*)$/s.exec(d); e = m ? { status: r.status, code: m[1], message: m[2], hint: "" } : { ...e, message: d }; }
    } catch { /* keep the status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
export const jsonInit = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export type Status = "PASS" | "INFO" | "WARN" | "FAIL";
export interface Finding { rule_id: string; status: Status; code: string; subject: string; message: string; hint: string }
export interface Flag { rule_id: string; rule_version: number; topic: string; status: Status; text: string; required_signoff_role: string }
export interface HxConnector { id: string; connector_id: string | null; label: string; offset_mm: number[] | null }
export interface HxNode { id: string; name: string; kind: string; position_mm: number[] | null; source: { type: string; ref: string } | null; connectors: HxConnector[]; note: string }
export interface HxChannel { id: string; name: string; points_mm: number[][]; source: string }
export interface HxEnd { node: string; connector: string | null }
export interface HxLink { id: string; name: string; kind: string; from: HxEnd; to: HxEnd; current_a: number | null; voltage_v: number | null; conductors_count: number | null;
  via: ({ channel: string } | { point_mm: number[] })[]; length_override_mm: number | null; wire_class: string | null; note: string }
export interface HxPin { pin: string; signal: string; link: string | null; note: string }
export interface HxInput { settings: { nominal_voltage_v: number | null }; nodes: HxNode[]; channels: HxChannel[]; links: HxLink[]; pinouts: Record<string, HxPin[]> }
export interface HxLinkReport { id: string; name: string; kind: string; current_a: number | null; voltage_v: number | null; conductors_count: number; status: Status; mass_g: number | null;
  length: { basis: string; length_mm: number | null; routed_mm?: number; path_mm?: number; bends?: number; points_mm?: number[][] };
  wire: { class_id: string; label: string; max_current_a: number; required_a: number; basis: string } | null;
  voltage_drop?: { drop_v: number; drop_pct: number; r_total_mohm: number; warn_pct: number; limit_pct: number }; findings: Finding[] }
export interface HxReport { status: Status; checks_status: Status; disclaimer: string; signoff_required: boolean; ruleset_id: string; input_sha256: string; placeholder_rules: boolean;
  totals: { links_count: number; nodes_count: number; wire_length_mm: number; wire_mass_g: number; pinouts_missing: number };
  links: HxLinkReport[]; pinouts: { key: string; connector_id: string | null; used_by_links: string[]; pins: HxPin[]; contacts_count: number | null; status: Status; findings: Finding[] }[];
  bom: { item: string; description: string; qty: number; unit: string; make_buy: string; basis: string; rule_id: string }[]; findings: Finding[]; flags: Flag[];
  channels: HxChannel[]; nodes: HxNode[] }
export interface HxPresets { available: boolean; node_kinds: string[]; link_kinds: string[]; source_types: string[]; pin_columns: string[]; wire_classes: { id: string; label: string; max_current_a: number }[];
  connectors: { id: string; family: string; current_rating_a: number | string; contacts_count: number | null; verified: boolean }[]; placeholder_rules: boolean; disclaimer: string;
  policy: null | { current_margin_factor: number; warn_drop_pct: number; limit_drop_pct: number; slack_pct: number; max_pins: number } }
export interface HxState { design_id: number; input: HxInput; updated: { by: string; at: string } | null; report: HxReport | null; presets: HxPresets; rules_missing: { code: string; message: string } | null }
export interface ImportResult { dry_run: boolean; rows_read: number; connectors: string[]; pins_count: number; stored: boolean }

export const harnessApi = {
  get: (did: number) => req<HxState>(`/api/designs/${did}/harness`),
  put: (did: number, harness: HxInput, updated_by: string) => req<HxState>(`/api/designs/${did}/harness`, jsonInit("PUT", { harness, updated_by })),
  importPins: (did: number, file: File, dry_run: boolean, updated_by: string) => { const f = new FormData(); f.append("file", file); f.append("dry_run", String(dry_run)); f.append("updated_by", updated_by);
    return req<ImportResult>(`/api/designs/${did}/harness/pinouts/import`, { method: "POST", body: f }); },
  exportUrl: (did: number, format: "csv" | "xlsx" | "svg" | "md") => `/api/designs/${did}/harness/export?format=${format}`,
};
export const emptyInput = (): HxInput => ({ settings: { nominal_voltage_v: null }, nodes: [], channels: [], links: [], pinouts: {} });
