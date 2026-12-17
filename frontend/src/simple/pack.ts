import { useCallback, useEffect, useRef, useState } from "react";
import { progressApi, progressPercent, type Progress, type ProgressAnalysis } from "../progressApi";
import { api } from "../api";
import { parseError, type PlainError } from "./plain";

/** Prepares the production pack (the same GET /api/designs/{id}/export the Download button of the full page uses) as soon as the design
 *  is READY, so the person's last click saves a finished file instead of waiting. The first export computes every plan (production,
 *  moulding, work instructions, quality, CNC); GET /api/progress reports the real stage and item counts while it runs. */
export interface PackFile { blob: Blob; filename: string }
const cache = new Map<number, PackFile>();                 // finished packs, kept for this browser tab only
const inflight = new Map<number, Promise<PackFile>>();

const ANALYSES: ProgressAnalysis[] = ["production", "moulding", "workinst", "quality", "cnc"];
const NAMES: Record<string, string> = { production: "production plan", moulding: "moulding checks", workinst: "work instructions", quality: "quality plan", cnc: "CNC briefs" };

function filenameOf(cd: string | null, fallback: string) {
  const m = cd && /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  return m ? decodeURIComponent(m[1]) : fallback;
}
function fetchPack(did: number): Promise<PackFile> {
  const have = cache.get(did); if (have) return Promise.resolve(have);
  const run = inflight.get(did); if (run) return run;
  const p = (async () => {
    const r = await fetch(api.exportUrl(did));
    if (!r.ok) {
      let msg = r.statusText || `HTTP ${r.status}`;
      try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
      throw new Error(msg);
    }
    const f = { blob: await r.blob(), filename: filenameOf(r.headers.get("Content-Disposition"), `production-pack-design-${did}.zip`) };
    cache.set(did, f);
    return f;
  })().finally(() => inflight.delete(did));
  inflight.set(did, p);
  return p;
}
export function saveFile(f: PackFile) {
  const a = document.createElement("a"); const href = URL.createObjectURL(f.blob);
  a.href = href; a.download = f.filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 60_000);
}

export type PackState = { phase: "idle" | "preparing" | "ready" | "failed"; text: string; pct: number; error: PlainError | null; filename: string };

export function usePack(did: number, enabled: boolean) {
  const [state, setState] = useState<PackState>(() => (cache.has(did) ? { phase: "ready", text: "", pct: 0, error: null, filename: cache.get(did)!.filename } : { phase: "idle", text: "", pct: 0, error: null, filename: "" }));
  const [attempt, setAttempt] = useState(0);
  const wantSave = useRef(false);
  const [wanted, setWanted] = useState(false);
  const t0 = useRef(0);
  useEffect(() => {
    if (!enabled) return;
    if (cache.has(did)) { setState({ phase: "ready", text: "", pct: 0, error: null, filename: cache.get(did)!.filename }); return; }
    let alive = true;
    t0.current = Date.now();
    setState({ phase: "preparing", text: "Starting...", pct: 0, error: null, filename: "" });
    const poll = async () => {
      if (typeof document !== "undefined" && document.hidden) return;      // nobody is looking: no progress requests while the tab is hidden
      let best: Progress | null = null;
      for (const a of ANALYSES) {
        try { const p = await progressApi.get("design", did, a); if (p.status === "running" && (!best || p.elapsed_s < best.elapsed_s)) best = p; } catch { /* progress is optional */ }
      }
      if (!alive) return;
      const secs = (Date.now() - t0.current) / 1000;
      let text = "Preparing the production files";
      if (best) {
        text = `Preparing the ${NAMES[best.analysis] ?? best.analysis}`;
        if (best.stage) text += `: ${best.stage}`;
        if (best.total) text += ` (step ${Math.min(best.step, best.total)} of ${best.total})`;
      }
      const pctNow = progressPercent(best ?? undefined, secs, best?.analysis ?? "production").pct;
      setState((s) => (s.phase === "preparing" ? { ...s, text, pct: pctNow } : s));
    };
    const h = setInterval(poll, 1000);
    fetchPack(did).then((f) => {
      if (!alive) return;
      setState({ phase: "ready", text: "", pct: 0, error: null, filename: f.filename });
      if (wantSave.current) { wantSave.current = false; setWanted(false); saveFile(f); }
    }).catch((e) => { if (alive) setState({ phase: "failed", text: "", pct: 0, filename: "", error: parseError(e, "The production pack could not be prepared.") }); });
    return () => { alive = false; clearInterval(h); };
  }, [did, enabled, attempt]);
  /** Click handler: saves now when the pack is ready, otherwise saves the moment it is. */
  const download = useCallback(() => {
    const f = cache.get(did);
    if (f) { saveFile(f); return; }
    wantSave.current = true; setWanted(true);
  }, [did]);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const waiting = wanted && state.phase === "preparing";
  return { state, download, retry, waiting };
}
