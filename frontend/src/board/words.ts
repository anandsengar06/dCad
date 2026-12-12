/** Pure helpers of the batch status board (no React): the query string (same order every time, defaults left out), the filters read back
 *  from the address bar, and plain words for quantities, checks and shop-floor progress. A value the server does not have stays
 *  "not set": nothing here fills it in. Unit tests: scripts/test-board.mjs. */
export interface BoardFilters { project_id?: number | null; process?: string; status?: string; q?: string; sort?: string; format?: "csv" }

const KEYS = ["project_id", "process", "status", "q", "sort", "format"] as const;

/** "?process=print&q=wing" - empty values and the default sort are left out, so the same view always gives the same address. */
export function boardQuery(f: BoardFilters): string {
  const p = new URLSearchParams();
  for (const k of KEYS) {
    const v = f[k];
    if (v === undefined || v === null || v === "") continue;
    if (k === "sort" && v === "part") continue;
    if (k === "q") { const t = String(v).trim(); if (t) p.set(k, t); continue; }
    p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** The filters in the page address (?process=...), so a filtered board can be bookmarked or sent. */
export function filtersFrom(sp: URLSearchParams): BoardFilters {
  const pid = Number(sp.get("project_id"));
  return { project_id: Number.isInteger(pid) && pid > 0 ? pid : null, process: sp.get("process") ?? "", status: sp.get("status") ?? "",
    q: sp.get("q") ?? "", sort: sp.get("sort") || "part" };
}

const n0 = (n: number) => n.toLocaleString("en-US");

export interface QtyLike { qty_per_aircraft: number | null; aircraft_per_month: number | null; parts_per_month: number | null }

/** Planned parts per month in words: "3,000 a month (2 per aircraft x 1,500)", or why it is not set. */
export function perMonth(r: QtyLike): { text: string; set: boolean; why: "monthly" | "qty" | null } {
  if (r.aircraft_per_month == null) return { text: "not set", set: false, why: "monthly" };
  if (r.qty_per_aircraft == null || r.parts_per_month == null) return { text: "not set", set: false, why: "qty" };
  return { text: `${n0(r.parts_per_month)} a month`, set: true, why: null };
}

export function perMonthDetail(r: QtyLike): string {
  if (r.qty_per_aircraft == null || r.aircraft_per_month == null) return "";
  return `${r.qty_per_aircraft} per aircraft x ${n0(r.aircraft_per_month)} aircraft`;
}

/** Rule-check counts in words. */
export function checksText(fail: number, warn: number): string {
  if (!fail && !warn) return "No problems";
  return [fail ? `${fail} FAIL` : "", warn ? `${warn} WARN` : ""].filter(Boolean).join(", ");
}

export function checksTone(fail: number, warn: number): "bad" | "warn" | "ok" {
  return fail ? "bad" : warn ? "warn" : "ok";
}

export function statusTone(s: string): "ok" | "warn" | "bad" | "" {
  if (s === "released") return "ok";
  if (s === "failed") return "bad";
  if (s === "not_made" || s === "being_made") return "";
  return "warn";
}

export function mouldTone(m: string): "ok" | "warn" | "bad" | "" {
  return m === "ready" ? "ok" : m === "needs_attention" ? "bad" : m === "not_checked" || m === "not_analysed" ? "warn" : "";
}

export interface ShopLike { units: number; complete: number | null; steps_total: number | null }

/** Shop-floor progress of a design in words: units started and units with every step ticked (or "not checked yet"). */
export function shopText(s: ShopLike | null | undefined): string {
  if (!s) return "-";
  if (!s.units) return "None started";
  const done = s.complete == null ? "complete: not checked yet" : `${s.complete} complete`;
  return `${s.units} started, ${done}`;
}
