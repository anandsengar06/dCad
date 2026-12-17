import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { progressApi, progressPercent, progressText, type ProgressAnalysis, type ProgressKind } from "../progressApi";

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
  return { progress: q.data, localElapsedS: local, show: active && local >= 0.8 };
}

export default function ProgressBanner({ t, id, analysis, active, label }: { t: ProgressKind; id: number; analysis: ProgressAnalysis; active: boolean; label?: string }) {
  const { progress, localElapsedS, show } = useProgress(t, id, analysis, active);
  if (!show) return null;
  if (progress?.status === "failed") {
    return <div className="alert bad" role="alert" data-testid="progress-banner">{progress.message ?? "The analysis failed."}</div>;
  }
  return (
    <div className="progress-banner" role="status" aria-live="polite" data-testid="progress-banner">
      <div className="pb-line"><span className="pb-spin" aria-hidden="true" />
        <span className="pb-text">{label ? `${label} ` : ""}{progressText(progress, localElapsedS, analysis)}</span></div>
      <div className="pb-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progressPercent(progress, localElapsedS, analysis).pct}>
        <div className="pb-fill" style={{ width: `${progressPercent(progress, localElapsedS, analysis).pct}%` }} /></div>
      <div className="pb-note">{NOTE}</div>
    </div>
  );
}
