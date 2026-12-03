// Skip / delete / restore bodies of an imported assembly (docs/ASSEMBLY_SKIP.md). Errors keep CODE, message, hint and the structured lists.
export interface SkipError { status: number; code: string; message: string; hint: string; detail: Record<string, any> }

async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let d: any = r.statusText;
    try { d = (await r.json()).detail ?? d; } catch { /* ignore */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    const o = typeof d === "object" && d ? d : { message: String(d) };
    throw { status: r.status, code: o.code ?? "", message: o.message ?? String(d), hint: o.hint ?? "", detail: o } as SkipError;
  }
  return r.json() as Promise<T>;
}

export type Action = "skip" | "include" | "delete" | "restore";
export interface Counts { bodies: number; active: number; included: number; skipped: number; deleted: number }
export interface MassSum { mass_g: number | null; complete: boolean; bodies: number }
export interface Dependent { design_id: number; number: number; method: string; state: string; created_by: string; frozen: boolean }
export interface Blocker { code: string; message: string; hint: string; can_override?: boolean }
export interface Plan {
  action: Action; ids: number[]; labels: string[]; changed: number[]; unchanged: number[]; included_set_changes: boolean;
  dependents: Dependent[]; blockers: Blocker[]; counts: { before: Counts; after: Counts }; mass: { before: MassSum; after: MassSum };
  applied?: boolean; note?: string;
}
export interface DeletedBody { index: number; label: string; name: string; role: string; deleted_by: string | null; deleted_at: string | null; deleted_reason: string | null;
  restores_as: "included" | "skipped"; volume_cm3: number | null; bbox_mm: number[] | null; status: string }

const base = (uid: number) => `/api/uploads/${uid}/bodies`;
export const skipApi = {
  preview: (uid: number, action: Action, ids: number[]) => call<Plan>(`${base(uid)}/preview-change?${new URLSearchParams({ action, ids: ids.join(",") })}`),
  skip: (uid: number, ids: number[], skip: boolean, by: string, confirmDependents = false) =>
    call<Plan>(`${base(uid)}/skip`, "POST", { ids, skip, by, confirm_dependents: confirmDependents }),
  remove: (uid: number, ids: number[], reason: string, by: string, confirmDependents = false) =>
    call<Plan>(`${base(uid)}/delete`, "POST", { ids, reason, confirm: true, by, confirm_dependents: confirmDependents }),
  restore: (uid: number, ids: number[] | "all", by: string) => call<Plan>(`${base(uid)}/restore`, "POST", ids === "all" ? { all: true, by } : { ids, by }),
};
export const errText = (e: unknown): SkipError => {
  const t = e as SkipError;
  return t && typeof t === "object" && "message" in t ? t : { status: 0, code: "", message: String(e), hint: "", detail: {} };
};

export const plural = (n: number, one = "body", many = "bodies") => `${n} ${n === 1 ? one : many}`;
export const fmtG = (g: number | null | undefined) => (g == null ? "unknown" : g >= 1000 ? `${(g / 1000).toFixed(3)} kg` : `${g.toFixed(1)} g`);
