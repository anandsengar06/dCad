// Progress of a long analysis (GET /api/progress/{kind}/{id}/{analysis}). Exact percent from real step counts; otherwise a labelled estimate; see backend progress.py.
export type ProgressKind = "upload" | "design";
export type ProgressAnalysis = "ingest" | "production" | "moulding" | "cnc" | "quality" | "workinst" | "make";
export interface Progress {
  kind: ProgressKind; id: number; analysis: ProgressAnalysis; run_id: number | null; status: "idle" | "running" | "done" | "failed";
  stage: string | null; step: number; total: number | null; elapsed_s: number; message: string | null;
  /** Overall percent of the whole run (design builds): measured step shares, filled by real counts. null when the run reports none. */
  pct?: number | null; pct_cap?: number | null; pct_age_s?: number | null;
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

/** Seconds over which the bar eases from the server's percent towards the end of the step now running (it never passes that end), until
 * the run's own speed is known; then the time this step should take at that speed is used, so a long step keeps moving slowly. */
const EASE_S = 8;

/** Percent complete, 0-99, and whether it is exact. Exact when the server reports it: the overall `pct` of a design build (eased towards
 * `pct_cap`, the end of the step running now, while that step works) or step and total (100*step/total). Otherwise an estimate from
 * elapsed time against the typical run time, capped at 95 so it never claims to be done before the run finishes. */
export function progressPercent(p: Progress | undefined, localElapsedS: number, analysis?: ProgressAnalysis): { pct: number; exact: boolean } {
  if (p?.status === "running" && p.pct != null) {
    const cap = Math.max(p.pct, p.pct_cap ?? p.pct);
    const age = Math.max(0, p.pct_age_s ?? 0);
    const reachedAt = Math.max(0, p.elapsed_s - age);                       // seconds into the run when the server's percent was reached
    const rate = p.pct >= 1 && reachedAt >= 1 ? p.pct / reachedAt : 0;     // percent per second so far
    const tau = rate > 0 ? Math.max(EASE_S, (cap - p.pct) / rate) : EASE_S;
    const v = p.pct + (cap - p.pct) * (1 - Math.exp(-age / tau));
    return { pct: Math.max(0, Math.min(99, Math.floor(v))), exact: true };
  }
  if (p?.status === "running" && p.total) return { pct: Math.max(0, Math.min(99, Math.floor((100 * Math.min(p.step, p.total)) / p.total))), exact: true };
  const el = Math.max(p && p.status === "running" ? p.elapsed_s : localElapsedS, 0);
  const T = TYPICAL_S[analysis ?? p?.analysis ?? "make"] ?? 40;
  return { pct: Math.min(95, Math.floor(95 * (1 - Math.exp(-el / T)))), exact: false };
}

/** '42%' when exact, 'about 42%' when estimated. */
export function percentLabel(x: { pct: number; exact: boolean }): string { return `${x.exact ? "" : "about "}${x.pct}%`; }

/** 'Computing: <stage> - step i of n - 42%'. An estimated percentage is labelled 'about'; no seconds are shown. */
export function progressText(p: Progress | undefined, localElapsedS: number, analysis?: ProgressAnalysis, percent?: { pct: number; exact: boolean }): string {
  const parts = ["Computing"];
  if (p?.status === "running" && p.stage) {
    parts[0] = `Computing: ${p.stage}`;
    if (p.total) parts.push(`step ${Math.min(p.step, p.total)} of ${p.total}`);
    else if (p.step > 0) parts.push(`step ${p.step}`);
  }
  parts.push(percentLabel(percent ?? progressPercent(p, localElapsedS, analysis)));
  return parts.join(" - ");
}

/** 'about 20 s left' / 'about 2 min left'. Exact extrapolation from real steps once 5 % is done; otherwise an estimate from the typical run
 * time, always worded 'about'. Past the typical time it says it is taking longer than usual instead of inventing a number. */
export function remainingLabel(p: Progress | undefined, localElapsedS: number, analysis?: ProgressAnalysis, percent?: { pct: number; exact: boolean }): string | null {
  const x = percent ?? progressPercent(p, localElapsedS, analysis);
  const el = Math.max(p && p.status === "running" ? p.elapsed_s : localElapsedS, 0);
  let rem: number;
  if (x.exact) { if (x.pct < 5) return null; rem = (el * (100 - x.pct)) / x.pct; }
  else { const T = TYPICAL_S[analysis ?? p?.analysis ?? "make"] ?? 40; if (el >= T) return "taking longer than usual"; rem = T - el; }
  rem = Math.max(5, Math.round(rem / 5) * 5);
  return rem < 60 ? `about ${rem} s left` : `about ${Math.round(rem / 60)} min left`;
}
