// Shop-floor mode API (backend/dronecad/app/shopfloor_service.py): the work-instruction steps of a made design and the append-only tick
// checklist per unit / batch. Errors come back as { status, code, message, hint } parsed from the server's 'CODE: message Hint: hint'.
export interface ShopPart { part_no: string; label: string; qty: number; item: string; category: string }
export interface ShopTorque { part_no: string; label: string; qty: number; missing: boolean; torque_n_m: number | null; tolerance_pct: number | null; tool: string | null; rule_id: string | null }
export interface ShopStep {
  id: string; seq: number; station: { code: string; name: string; rule_id: string }; no: number; title: string; parts: ShopPart[]; highlight: string[];
  mirror: boolean; instructions: string[]; tools: string[]; consumables: string[]; torque: ShopTorque[]; checks: string[]; ppe: string[];
  time_s: number | null; fixture_id: string | null; methods: string[]; joints: string[]; rule_ids: string[]; rule_id: string | null; why: string;
}
export interface ShopUnit { unit: string; done: number; total: number; last_at: string; last_by: string }
export interface ShopFloor {
  design: { id: number; number: number; method: string; state: string; released: boolean; project_id: number; upload_id: number };
  disclaimer: string; note: string; placeholder_rules: boolean; ruleset_id: string; safety: { rule_id: string; general: string[] } | null;
  volume: { aircraft_per_month: number } | null; notes: string[]; accepted: boolean; accepted_by: string | null; plan_sha: string;
  steps: ShopStep[]; total: number; units: ShopUnit[];
}
export interface TickState { done: boolean; by: string; at: string; stale: boolean; note: string }
export interface TickEvent { id: number; step_id: string; done: boolean; by: string; account: string; note: string; at: string; stale: boolean }
export interface UnitTicks { unit: string; plan_sha: string; state: Record<string, TickState>; done: number; total: number; orphans: string[]; history: TickEvent[] }
export interface ApiError { status: number; code: string; message: string; hint: string }

export function splitDetail(status: number, detail: string): ApiError {
  const m = /^([A-Z][A-Z0-9_]{2,}):\s*([\s\S]*?)(?:\s+Hint:\s*([\s\S]*))?$/.exec(detail.trim());
  return m ? { status, code: m[1], message: m[2], hint: m[3] ?? "" } : { status, code: "", message: detail, hint: "" };
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    throw splitDetail(r.status, msg);
  }
  return r.json() as Promise<T>;
}

export const shopFloorApi = {
  get: (did: number) => req<ShopFloor>(`/api/designs/${did}/shop-floor`),
  ticks: (did: number, unit: string) => req<UnitTicks>(`/api/designs/${did}/shop-floor/ticks?unit=${encodeURIComponent(unit)}`),
  tick: (did: number, body: { unit: string; step_id: string; done: boolean; by: string; note?: string }) =>
    req<UnitTicks>(`/api/designs/${did}/shop-floor/ticks`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
