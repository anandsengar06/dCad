import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { progressApi, progressPercent, progressText, remainingLabel, type ProgressAnalysis, type ProgressKind } from "../progressApi";

const NOTE = "First calculation of a large assembly can take up to a few minutes; later opens are instant.";

/** Polls the progress endpoint while `active` (the analysis request is in flight) and shows the stage, the real step count and the
 * elapsed time. Appears after a short delay so cached (instant) results never flash it. If the progress endpoint cannot be read it
 * falls back to elapsed time only. A failed run is shown with the server's CODE / message / hint (also shown by the page itself). */
export function useProgress(kind: ProgressKind, id: number, analysis: ProgressAnalysis, active: boolean) {
  const [t0, setT0] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) { setT0(null); return; }
    setT0(Date.now());
    const h = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(h);
  }, [active]);
  const q = useQuery({ queryKey: ["progress", kind, id, analysis], queryFn: () => progressApi.get(kind, id, analysis), enabled: active,
    refetchInterval: active ? 1000 : false, gcTime: 0, staleTime: 0, retry: false });
  const local = t0 == null ? 0 : (now - t0) / 1000;
  // the shown percent never goes down during one run (the server's step limits can tighten when a new step starts)
  const best = useRef<{ run: number | null; pct: number }>({ run: null, pct: 0 });
  const raw = progressPercent(q.data, local, analysis);
  const run = active ? (q.data?.run_id ?? null) : null;
  if (!active || best.current.run !== run) best.current = { run, pct: 0 };
  const percent = { ...raw, pct: Math.max(raw.pct, best.current.pct) };
  best.current.pct = percent.pct;
  return { progress: q.data, localElapsedS: local, show: active && local >= 0.8, percent };
}

export default function ProgressBanner({ t, id, analysis, active, label }: { t: ProgressKind; id: number; analysis: ProgressAnalysis; active: boolean; label?: string }) {
  const { progress, localElapsedS, show, percent } = useProgress(t, id, analysis, active);
  if (!show) return null;
  if (progress?.status === "failed") {
    return <div className="alert bad" role="alert" data-testid="progress-banner">{progress.message ?? "The analysis failed."}</div>;
  }
  return (
    <div className="progress-banner" role="status" aria-live="polite" data-testid="progress-banner">
      <div className="pb-line"><span className="pb-spin" aria-hidden="true" />
        <span className="pb-text">{label ? `${label} ` : ""}{progressText(progress, localElapsedS, analysis, percent)}{remainingLabel(progress, localElapsedS, analysis, percent) ? ` - ${remainingLabel(progress, localElapsedS, analysis, percent)}` : ""}</span></div>
      <div className="pb-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent.pct}>
        <div className="pb-fill" style={{ width: `${percent.pct}%` }} /></div>
      <div className="pb-note">{NOTE}</div>
    </div>
  );
}
