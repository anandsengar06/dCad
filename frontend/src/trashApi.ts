// Move to trash / restore / delete forever (docs/TRASH.md). Errors keep CODE, message, hint and the structured lists.
export interface TrashError { status: number; code: string; message: string; hint: string; detail: Record<string, any> }

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let d: any = r.statusText;
    try { d = (await r.json()).detail ?? d; } catch { /* ignore */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    const o = typeof d === "object" && d ? d : { message: String(d) };
    throw { status: r.status, code: o.code ?? "", message: o.message ?? String(d), hint: o.hint ?? "", detail: o } as TrashError;
  }
  return r.json() as Promise<T>;
}

export type Kind = "project" | "upload" | "design";
export interface Item { id: number; name: string }
export interface Blocker { code: string; kind: string; id: number; name: string; message: string }
export interface UsedBy { kind: string; id: number; name: string; message: string }
export interface Preview {
  kind: Kind; id: number; name: string;
  will_trash: { projects: (Item & { parent_id: number | null })[]; uploads: (Item & { status: string; project_id: number })[];
    designs: (Item & { number: number; method: string; state: string; project_id: number; upload_id: number })[]; variant_sets: Item[] };
  counts: { projects: number; uploads: number; designs: number; variant_sets: number; parts: number };
  blockers: Blocker[]; used_by: UsedBy[]; can_delete: boolean; can_delete_with_dependents: boolean; also_dependents: boolean; hint: string; note: string;
}
export interface Batch {
  batch: string; kind: Kind | "?"; id: number | null; name: string; context: string; deleted_at: string | null; deleted_by: string | null; reason: string | null;
  counts: Preview["counts"]; items: Preview["will_trash"];
  restorable: boolean; restore_blocked: { code: string; message: string; hint: string } | null;
  purgeable: boolean; purge_blockers: { code: string; message: string }[];
}
export interface TrashList { batches: Batch[]; count: number; purgeable: number; note: string }
export interface Moved { batch: string; kind: Kind; id: number; name: string; counts: Preview["counts"]; deleted_by: string; deleted_at: string; note: string }

const path = (k: Kind, id: number) => `/api/${k === "project" ? "projects" : k === "upload" ? "uploads" : "designs"}/${id}`;
export const trashApi = {
  preview: (k: Kind, id: number, also = false) => call<Preview>(`${path(k, id)}/delete-preview${also ? "?also_dependents=true" : ""}`),
  moveToTrash: (k: Kind, id: number, reason: string, also: boolean) =>
    call<Moved>(`${path(k, id)}?${new URLSearchParams({ ...(reason.trim() ? { reason: reason.trim() } : {}), ...(also ? { also_dependents: "true" } : {}) })}`, "DELETE"),
  list: () => call<TrashList>("/api/trash"),
  restore: (batch: string) => call<{ batch: string; name: string }>(`/api/trash/${encodeURIComponent(batch)}/restore`, "POST"),
  purge: (batch: string, confirm_name: string) => call<{ name: string; files_removed: number; files_left: string[] }>(`/api/trash/${encodeURIComponent(batch)}`, "DELETE", { confirm_name }),
  empty: () => call<{ purged: { batch: string; name: string }[]; skipped: { batch: string; name: string; reasons: string[] }[] }>("/api/trash", "DELETE"),
};
export const errText = (e: unknown) => {
  const t = e as TrashError;
  return t && typeof t === "object" && "message" in t ? t : { status: 0, code: "", message: String(e), hint: "", detail: {} } as TrashError;
};
