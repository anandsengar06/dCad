/** Pure helpers of the skip / delete feature (no DOM, no React): thumbnail source of a skipped row, the quick filter, the bulk selection. */
export type SkipFilter = "all" | "hide" | "only";

export const bodyIndexOf = (partNo: string): number | null => {
  const m = /-B(\d+)$/.exec(partNo);
  return m ? Number(m[1]) - 1 : null;
};

/** glb + node name of a body's thumbnail. A skipped body of a confirmed assembly is not in model.glb: it comes from glb-with-skipped (node = label). */
export function thumbSource(uid: number, status: string, b: { label: string; part_no: string | null; skipped: boolean }, rev: string): { glbUrl: string; partNo: string } {
  if (status === "READY" && b.skipped) return { glbUrl: `/api/uploads/${uid}/glb-with-skipped?k=${rev}`, partNo: b.label };
  return { glbUrl: `/api/uploads/${uid}/glb?s=${status}${status === "READY" ? `&r=${rev}` : ""}`, partNo: status === "AWAITING_CONFIRMATION" ? b.label : b.part_no || b.label };
}

/** Revision of the model files: changes whenever the included / skipped set changes, so a cached model is never reused for the wrong set
 *  (a body that was skipped has no node in model.glb; including it re-publishes the model). */
export function skippedSignature(rows: { index: number; skipped: boolean; included?: boolean }[]): string {
  const s = rows.filter((r) => r.skipped).map((r) => r.index).sort((a, b) => a - b).join(",") + "|" + rows.filter((r) => r.included).map((r) => r.index).sort((a, b) => a - b).join(",");
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

export function applyFilter<T extends { skipped: boolean }>(rows: T[], f: SkipFilter): T[] {
  return f === "hide" ? rows.filter((r) => !r.skipped) : f === "only" ? rows.filter((r) => r.skipped) : rows;
}

/** What the bulk buttons act on: only selected rows that would change. */
export function bulkTargets(rows: { index: number; skipped: boolean }[], sel: Set<number>, action: "skip" | "include" | "delete"): number[] {
  return rows.filter((r) => sel.has(r.index) && (action === "skip" ? !r.skipped : action === "include" ? r.skipped : true)).map((r) => r.index);
}

export const undoOf = (action: "skip" | "include" | "delete" | "restore"): "include" | "skip" | "restore" | null =>
  action === "skip" ? "include" : action === "include" ? "skip" : action === "delete" ? "restore" : null;

export const summary = (action: string, n: number) =>
  `${action === "skip" ? "Skipped" : action === "include" ? "Included" : action === "delete" ? "Deleted" : "Restored"} ${n} ${n === 1 ? "body" : "bodies"}`;
