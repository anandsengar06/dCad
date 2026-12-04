// Built-in demo project (docs/DEMO_PROJECT.md). Errors carry the server's CODE + message + hint.
import type { Progress } from "./progressApi";
export interface DemoState { state: "none" | "building" | "ready" | "failed" | "incomplete"; exists: boolean; project_id: number | null; name: string; complete: boolean;
  steps_total: number; progress: Progress; error: { code: string; message: string; hint: string } | null; notice: string; rule_set_id: string | null }
export interface TourStep { id: string; n: number; title: string; what: string; why: string; where: string; link: string; rule_ids: string[]; explain: string[] }
export interface Tour { project_id: number; steps: TourStep[]; not_done: string[] }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); const d = j.detail; msg = typeof d === "string" ? d : d?.message ? `${d.code ? d.code + ": " : ""}${d.message}${d.hint ? " Hint: " + d.hint : ""}` : JSON.stringify(d); } catch { /* ignore */ }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}
export const demoApi = {
  state: () => req<DemoState>("/api/demo-project"),
  create: () => req<DemoState>("/api/demo-project", { method: "POST" }),
  reset: () => req<DemoState>("/api/demo-project/reset", { method: "POST" }),
  tour: () => req<Tour>("/api/demo-project/tour"),
};
export const DEMO_NAME = "DEMO - Mini UAV (sample data)";
