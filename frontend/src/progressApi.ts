// Progress of a long analysis (GET /api/progress/{kind}/{id}/{analysis}). Real step counts and elapsed seconds only; see backend progress.py.
export type ProgressKind = "upload" | "design";
export type ProgressAnalysis = "ingest" | "production" | "moulding" | "cnc" | "quality" | "workinst" | "make";
export interface Progress {
  kind: ProgressKind; id: number; analysis: ProgressAnalysis; run_id: number | null; status: "idle" | "running" | "done" | "failed";
  stage: string | null; step: number; total: number | null; elapsed_s: number; message: string | null;
}

export const progressApi = {
  get: async (kind: ProgressKind, id: number, analysis: ProgressAnalysis): Promise<Progress> => {
    const r = await fetch(`/api/progress/${kind}/${id}/${analysis}`);
    if (!r.ok) throw new Error(`progress ${r.status}`);
    return r.json();
  },
};

/** 'Computing: <stage> - step i of n - elapsed 34 s'. A stage without a known count shows no step; nothing is estimated. */
export function progressText(p: Progress | undefined, localElapsedS: number): string {
  const el = Math.max(Math.round(p && p.status === "running" ? p.elapsed_s : localElapsedS), 0);
  const parts = ["Computing"];
  if (p?.status === "running" && p.stage) {
    parts[0] = `Computing: ${p.stage}`;
    if (p.total) parts.push(`step ${Math.min(p.step, p.total)} of ${p.total}`);
    else if (p.step > 0) parts.push(`step ${p.step}`);
  }
  parts.push(`elapsed ${el} s`);
  return parts.join(" - ");
}
