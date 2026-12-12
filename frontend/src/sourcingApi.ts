// Supplier directory and BOM sourcing API. Own module; errors carry the server's code + message + hint (and row-level import errors).
export interface SrcError { status: number; code: string; message: string; hint: string; errors?: ImportProblem[] }
export interface ImportProblem { row: number; column: string; code: string; message: string; hint: string; sheet?: string }
export type SrcStatus = "approved" | "pending" | "blocked";

export interface SrcSummary { disclaimer: string; available: boolean; suppliers: number; records: number; items: number; active: boolean; ruleset_id: string;
  columns: string[]; error: { code: string; message: string; hint: string } | null;
  policy: null | { default_status: SrcStatus; max_records_per_item: number; require_currency_with_price: boolean; lead_time_warn_days: number; single_source: boolean;
    moq_ratio: number; unpriced_label: string; placeholder: boolean; rule_ids: string[] } }
export interface SrcSupplier { id: number; name: string; contact_note: string; records: number; updated_by: string; updated_at: string }
export interface SrcRecord { id: number; item_key: string; supplier_id: number; supplier: string; supplier_pn: string; unit_price: number | null; currency: string | null;
  lead_time_days: number | null; moq: number | null; preferred: boolean; status: SrcStatus; position: number; note: string; updated_by: string; updated_at: string }
export interface SrcItem { key: string; kind: string; ident: string; label: string; rule_id: string | null; records: number }
export interface RecordIn { item_key: string; supplier_id: number; supplier_pn: string; unit_price: number | null; currency: string | null; lead_time_days: number | null;
  moq: number | null; preferred: boolean; status: SrcStatus | null; note: string; updated_by: string }
export interface ImportResult { dry_run: boolean; mode: string; file: string; rows_read: number; suppliers_created: number; suppliers_updated: number; records_created: number; records_updated: number }

export interface BomFinding { status: "WARN"; check: string; rule_id: string; rule_version: number; item_key: string; part_no: string; part_nos: string[]; message: string; suggested_fix: string }
export interface BomRow { part_no: string; name: string; label?: string; item?: string; qty: number; kind: string; make_buy: "Make" | "Buy"; item_key: string; material?: string; process?: string;
  mass_g_each?: number | null; supplier: string; supplier_pn: string; unit_price: number | null; currency: string; lead_time_days: number | null; moq: number | null;
  alternates_count: number | null; sourcing_status: string;
  /** per aircraft: starboard | port | both | centre; a port (left) handed part names its modelled starboard twin in mirror_of */
  side?: string; mirror_of?: string | null; hand_rule_id?: string | null }
export interface PurchasedCost { rule_id: string; by_currency: Record<string, number>; unpriced_label: string; note: string;
  priced: { item_key: string; name: string; qty: number; unit_price: number; currency: string; line_total: number; supplier: string }[];
  unpriced: { item_key: string; name: string; qty: number; reason: string }[] }
export interface BomView { design_id: number; available: boolean; active: boolean; error: { code: string; message: string; hint: string } | null; disclaimer: string;
  rows: BomRow[]; findings: BomFinding[]; notes: string[]; volume_per_month: number | null; volume_source: string; placeholder_rules?: boolean; rule_ids?: string[];
  purchased_cost?: PurchasedCost }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let e: SrcError = { status: r.status, code: "ERROR", message: r.statusText, hint: "" };
    try {
      const j = await r.json();
      const d = j.detail;
      if (d && typeof d === "object" && "code" in d) e = { status: r.status, code: d.code, message: d.message, hint: d.hint ?? "", errors: d.errors };
      else e.message = typeof d === "string" ? d : JSON.stringify(d);
    } catch { /* keep the status text */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw e;
  }
  return r.json() as Promise<T>;
}
const json = (method: string, body?: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
export const errText = (e: unknown) => { const x = e as Partial<SrcError>; return x?.code ? `${x.code}: ${x.message} ${x.hint ?? ""}`.trim() : (e as Error)?.message ?? String(e); };

export const sourcingApi = {
  summary: () => req<SrcSummary>("/api/sourcing/summary"),
  catalogue: () => req<{ items: SrcItem[] }>("/api/sourcing/catalogue"),
  suppliers: () => req<SrcSupplier[]>("/api/sourcing/suppliers"),
  addSupplier: (b: { name: string; contact_note: string; updated_by: string }) => req<SrcSupplier>("/api/sourcing/suppliers", json("POST", b)),
  editSupplier: (id: number, b: { name: string; contact_note: string; updated_by: string }) => req<SrcSupplier>(`/api/sourcing/suppliers/${id}`, json("PUT", b)),
  delSupplier: (id: number, by: string) => req<{ deleted: number }>(`/api/sourcing/suppliers/${id}?updated_by=${encodeURIComponent(by)}`, json("DELETE")),
  records: () => req<SrcRecord[]>("/api/sourcing/records"),
  addRecord: (b: RecordIn) => req<SrcRecord>("/api/sourcing/records", json("POST", b)),
  editRecord: (id: number, b: RecordIn) => req<SrcRecord>(`/api/sourcing/records/${id}`, json("PUT", b)),
  delRecord: (id: number, by: string) => req<{ deleted: number }>(`/api/sourcing/records/${id}?updated_by=${encodeURIComponent(by)}`, json("DELETE")),
  order: (item_key: string, record_ids: number[], updated_by: string) => req<SrcRecord[]>("/api/sourcing/items/order", json("PUT", { item_key, record_ids, updated_by })),
  exportUrl: (format: "csv" | "xlsx") => `/api/sourcing/export?format=${format}`,
  import: (file: File, mode: "merge" | "replace_all", dry_run: boolean, who: string) => {
    const f = new FormData();
    f.append("file", file); f.append("mode", mode); f.append("dry_run", String(dry_run)); f.append("updated_by", who);
    return req<ImportResult>("/api/sourcing/import", { method: "POST", body: f });
  },
  bom: (did: number, vol?: number) => req<BomView>(`/api/designs/${did}/bom${vol && vol > 0 ? `?volume_per_month=${vol}` : ""}`),
  bomUrl: (did: number, format: "csv" | "xlsx", vol?: number) => `/api/designs/${did}/bom?format=${format}${vol && vol > 0 ? `&volume_per_month=${vol}` : ""}`,
};
