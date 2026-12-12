// Batch status board API (backend/dronecad/app/board_service.py): read-only. Every part of the made designs with process, material,
// status, rule-check counts, mould pack status (cached only), planned monthly quantity and shop-floor progress. Errors come back as
// { status, code, message, hint } parsed from the server's 'CODE: message Hint: hint' (same split as the shop-floor API).
import { splitDetail } from "./shopFloorApi";
import { boardQuery, type BoardFilters } from "./board/words";

export type ProcessKey = "print" | "epp_mould" | "injection_mould" | "composite" | "bought" | "in_house" | "not_set";
export type StatusKey = "not_made" | "being_made" | "failed" | "ready" | "in_review" | "approved" | "released";
export type MouldKey = "not_moulded" | "ready" | "needs_attention" | "not_checked" | "not_analysed" | "not_made";

export interface BoardRow {
  project_id: number; project_name: string; upload_id: number; filename: string;
  design_id: number | null; design_number: number | null; design_kind: "assembly" | "single" | null;
  part_no: string; name: string; kind: string;
  process: ProcessKey; process_label: string; process_detail: string; process_rule_id: string | null;
  material_id: string | null; material_rule_id: string | null;
  qty_per_aircraft: number | null; aircraft_per_month: number | null; parts_per_month: number | null; quantity_rule_id: string | null;
  status: StatusKey; status_label: string; fail: number; warn: number; check_rule_ids: string[]; other_checks: string[];
  mould: MouldKey; mould_label: string; mould_attention: number | null; mould_rule_ids: string[];
  note: string; error: { code?: string; message?: string; hint?: string } | null;
}
export interface BoardShop { units: number; complete: number | null; steps_total: number | null; last_at: string | null }
export interface BoardDesign {
  id: number; number: number; method: string; kind: "assembly" | "single"; project_id: number; project_name: string; upload_id: number; filename: string;
  status: StatusKey; status_label: string; state: string; released: boolean; ruleset_id: string | null;
  design_findings: { fail: number; warn: number; rule_ids: string[]; other_checks: string[] };
  newer: { id: number; number: number; status: StatusKey } | null;
  mould: { status: string; attention_count: number | null; rule_id: string | null } | null; shop: BoardShop;
}
export interface Board {
  note: string; ruleset_id: string; placeholder_rules: boolean; not_set: Record<string, string>;
  labels: { process: Record<ProcessKey, string>; status: Record<StatusKey, string>; mould: Record<MouldKey, string> };
  filters: BoardFilters & { project_id: number | null }; sorts: string[];
  projects: { id: number; name: string; monthly_quantity: { units_per_month: number } | null }[];
  facets: { process: Record<ProcessKey, number>; status: Record<StatusKey, number>; attention: number };
  total: number; count: number; designs: BoardDesign[]; rows: BoardRow[];
}

export const boardApi = {
  get: async (f: BoardFilters): Promise<Board> => {
    const r = await fetch(`/api/board${boardQuery(f)}`);
    if (!r.ok) {
      let msg = r.statusText;
      try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
      throw splitDetail(r.status, msg);
    }
    return r.json() as Promise<Board>;
  },
  csvUrl: (f: BoardFilters) => `/api/board${boardQuery({ ...f, format: "csv" })}`,
};
