// Saved model orientation API (docs/ORIENTATION.md). Own module; errors carry the server's "CODE: message Hint: ..." text.
import type { Mat } from "./orientation";

export interface OrientationDependent { kind: string; id: number; label: string; state: string; project_id: number }
export interface OrientationHistory { id: number; kind: "set" | "reset"; matrix: Mat; steps: string[]; label: string; saved_by: string; saved_at: string; note: string }
export interface OrientationView {
  upload_id: number; filename: string; status: string; matrix: Mat; steps: string[]; label: string; is_default: boolean;
  saved_by: string | null; saved_at: string | null; history: OrientationHistory[]; dependents: OrientationDependent[];
  proposal: { rotation: Mat | null; applied: boolean; steps: string[] | null }; composition: string; changed?: boolean; republished?: boolean;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { credentials: "same-origin", ...init });
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw new Error(msg);
  }
  return r.json();
}
const body = (method: string, b: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });

export const orientationApi = {
  get: (uid: number) => call<OrientationView>(`/api/uploads/${uid}/orientation`),
  save: (uid: number, matrix: Mat, confirmedBy: string, note = "") => call<OrientationView>(`/api/uploads/${uid}/orientation`, body("PUT", { matrix, confirmed_by: confirmedBy, note })),
  reset: (uid: number, confirmedBy: string) => call<OrientationView>(`/api/uploads/${uid}/orientation?confirmed_by=${encodeURIComponent(confirmedBy)}`, { method: "DELETE" }),
};
