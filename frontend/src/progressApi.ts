// Progress of a long analysis (GET /api/progress/{kind}/{id}/{analysis}). Exact percent from real step counts; otherwise a labelled estimate; see backend progress.py.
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

/** Typical run time per analysis (seconds), used ONLY to estimate a percentage while the server does not know the step count. */
const TYPICAL_S: Record<ProgressAnalysis, number> = { ingest: 20, production: 40, moulding: 30, cnc: 40, quality: 30, workinst: 30, make: 60 };

/** Percent complete, 0-99, and whether it is exact. Exact when the server reports step and total (100*step/total). Otherwise an estimate
 * from elapsed time against the typical run time, capped at 95 so it never claims to be done before the run finishes. */
export function progressPercent(p: Progress | undefined, localElapsedS: number, analysis?: ProgressAnalysis): { pct: number; exact: boolean } {
  if (p?.status === "running" && p.total) return { pct: Math.max(0, Math.min(99, Math.floor((100 * Math.min(p.step, p.total)) / p.total))), exact: true };
  const el = Math.max(p && p.status === "running" ? p.elapsed_s : localElapsedS, 0);
  const T = TYPICAL_S[analysis ?? p?.analysis ?? "make"] ?? 40;
  return { pct: Math.min(95, Math.floor(95 * (1 - Math.exp(-el / T)))), exact: false };
}

/** '42%' when exact, 'about 42%' when estimated. */
export function percentLabel(x: { pct: number; exact: boolean }): string { return `${x.exact ? "" : "about "}${x.pct}%`; }

/** 'Computing: <stage> - step i of n - 42%'. An estimated percentage is labelled 'about'; no seconds are shown. */
export function progressText(p: Progress | undefined, localElapsedS: number, analysis?: ProgressAnalysis): string {
  const parts = ["Computing"];
  if (p?.status === "running" && p.stage) {
    parts[0] = `Computing: ${p.stage}`;
    if (p.total) parts.push(`step ${Math.min(p.step, p.total)} of ${p.total}`);
    else if (p.step > 0) parts.push(`step ${p.step}`);
  }
  parts.push(percentLabel(progressPercent(p, localElapsedS, analysis)));
  return parts.join(" - ");
}
