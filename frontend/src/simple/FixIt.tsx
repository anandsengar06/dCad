import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { fixApi, notCleared, resultLine, type Fix, type FixView } from "../fixApi";
import { parseError, type PlainError } from "./plain";
import { PlainErrorBox, RULE_NOTE } from "./shared";
import { useWho } from "./who";
import "./fixit.css";

/** The fixes of a READY design version (null while it is being made). Shared by the Simple issue list and the full design page. */
export function useFixes(did: number | null, ready: boolean) {   // ready: READY, or FAILED with an error a parameter can fix
  return useQuery({ queryKey: ["fixes", did], queryFn: () => fixApi.fixes(did!), enabled: did !== null && ready, retry: false });
}

/** "Fix it" next to "What to do": opens the preview. Only shown where DroneCAD can apply the fix itself. */
export function FixButton({ fixes, onOpen, compact }: { fixes: Fix[]; onOpen: (ids: string[]) => void; compact?: boolean }) {
  if (!fixes.length) return null;
  return <button className={"fx-btn" + (compact ? " sm" : "")} data-testid="fix-it" data-fix={fixes.map((f) => f.fix_id).join(" ")}
    title={fixes.map((f) => f.title).join("; ")} onClick={(e) => { e.stopPropagation(); onOpen(fixes.map((f) => f.fix_id)); }}>Fix it</button>;
}

const show = (v: unknown): string => (v === null || v === undefined ? "automatic" : Array.isArray(v) ? (v.length ? v.join(", ") : "none") : typeof v === "object" ? JSON.stringify(v) : String(v));

/** The preview sheet: what will change (option old -> new, units, the rule that asked for it), then "Make corrected copy". Nothing changes until
 *  that button is pressed; then version N+1 is made by the normal generation job and every check runs again. */
export function FixSheet({ view, ids, all, onClose }: { view: FixView; ids: string[]; all?: boolean; onClose: () => void }) {
  const nav = useNavigate(); const qc = useQueryClient(); const who = useWho();
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<PlainError | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.focus(); const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [busy, onClose]);
  const chosen = view.fixes.filter((f) => ids.includes(f.fix_id));
  const left = all ? view.fix_all.left_out : [];
  const make = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await fixApi.apply(view.design_id, chosen.map((f) => f.fix_id), view.basis, who || "web");
      qc.invalidateQueries({ queryKey: ["dashboard"] }); qc.invalidateQueries({ queryKey: ["designs"] });
      onClose();
      nav(`/designs/${r.design.id}`);
    } catch (e) { setErr(parseError(e, "The corrected copy could not be made.")); setBusy(false); qc.invalidateQueries({ queryKey: ["fixes", view.design_id] }); }
  };
  const reasons = new Map<string, number>();
  for (const u of view.unavailable) reasons.set(u.reason, (reasons.get(u.reason) ?? 0) + 1);
  return (
    <div className="fx-back" onClick={() => !busy && onClose()}>
      <div className="fx-sheet" role="dialog" aria-modal="true" aria-labelledby="fx-h" tabIndex={-1} ref={ref} onClick={(e) => e.stopPropagation()} data-testid="fix-sheet">
        <h2 id="fx-h">{all ? `Fix all that can be fixed (${chosen.length})` : chosen.length === 1 ? "Fix it: what will change" : "Fix it"}</h2>
        <p className="fx-intro">DroneCAD makes a <b>corrected copy</b> as a new version and checks it again with the same rules. Your file and v{view.number} stay exactly as they are.</p>
        <ol className="fx-list">
          {chosen.map((f) => (
            <li key={f.fix_id} className="fx-item" data-testid="fix-preview" data-fix={f.fix_id}>
              <div className="fx-title">{f.title}</div>
              <div className="fx-rule">Asked for by <code>{f.rule_id ?? f.check}{f.rule_version ? ` v${f.rule_version}` : ""}</code> · {f.status === "FAIL" ? "problem" : "to review"}</div>
              {f.changes.map((c, i) => (
                <div className="fx-change" key={i} data-testid="fix-change">
                  <span className="fx-opt">{c.label}{c.unit ? <small> ({c.unit})</small> : null}</span>
                  {c.option === "point_masses" ? <span className="fx-val"><s>{show(c.old)}</s> <span aria-hidden>→</span> {c.text}</span>
                    : <span className="fx-val"><s>{show(c.old)}</s> <span aria-hidden>→</span> <b>{show(c.new)}</b></span>}
                  {c.option !== "point_masses" && <small className="fx-text">{c.text}</small>}
                </div>))}
              <p className="fx-why">{f.why}</p>
              <p className="fx-src"><b>Where the value comes from:</b> {f.value_source}</p>
              {f.note && <p className="fx-note" data-testid="fix-note">{f.note}</p>}
            </li>))}
        </ol>
        {left.length > 0 && <div className="fx-left" data-testid="fix-left-out"><b>Not in this copy:</b>{left.map((l) => <div key={l.fix_id}>{view.fixes.find((f) => f.fix_id === l.fix_id)?.title ?? l.fix_id}: {l.reason}</div>)}</div>}
        {all && view.unavailable.length > 0 && <details className="fx-left" data-testid="fix-unavailable"><summary>{view.unavailable.length} other finding{view.unavailable.length === 1 ? "" : "s"} are left for you (DroneCAD cannot change them itself)</summary>
          {[...reasons].map(([r, n]) => <div key={r}>{n} x {r}</div>)}</details>}
        <p className="fx-rulenote" role="note">{RULE_NOTE}</p>
        {err && <PlainErrorBox err={err} />}
        <div className="fx-actions">
          <button className="primary" disabled={busy || chosen.length === 0} onClick={make} data-testid="fix-make">{busy ? "Starting..." : "Make corrected copy"}</button>
          <button disabled={busy} onClick={onClose} data-testid="fix-cancel">Cancel</button>
        </div>
      </div>
    </div>);
}

/** On a corrected copy: "Corrected copy of v1: 2 problems fixed, 1 left", and plainly which fix did not clear its problem. */
export function FixBanner({ did, left }: { did: number; left: number }) {
  const { data: r } = useQuery({ queryKey: ["fix-result", did], queryFn: () => fixApi.result(did), retry: false,
    refetchInterval: (q) => (q.state.data && !q.state.data.ready && q.state.data.status !== "FAILED" ? 1500 : false) });
  if (!r) return null;
  const bad = notCleared(r);
  return (
    <div className={"fx-banner" + (bad.length ? " warn" : "")} role="status" data-testid="fix-banner">
      <b data-testid="fix-banner-line">{resultLine(r, left)}</b>
      <ul className="fx-res">{r.fixes.map((f) => <li key={f.fix_id} data-cleared={String(f.cleared)}>{f.cleared ? "Fixed: " : f.cleared === false ? "Not cleared: " : ""}{f.title} <small>({f.rule_id})</small></li>)}</ul>
      {bad.map((t, i) => <div key={i} className="fx-bad" data-testid="fix-not-cleared">{t}</div>)}
      <Link to={`/designs/${r.of_design_id}`} className="sm-link" data-testid="fix-open-original">Open v{r.of_number} (unchanged)</Link>
    </div>);
}
