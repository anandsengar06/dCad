import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { remainingApi, type NextStep } from "../remainingApi";

/** Seconds since the person last clicked, typed, scrolled or moved on this page. Reset by any of those events. */
function useIdleSeconds() {
  const last = useRef(Date.now());
  useEffect(() => {
    const bump = () => { last.current = Date.now(); };
    const ev = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
    ev.forEach((e) => window.addEventListener(e, bump, { passive: true }));
    return () => ev.forEach((e) => window.removeEventListener(e, bump));
  }, []);
  return () => (Date.now() - last.current) / 1000;
}

function go(a: NonNullable<NextStep["action"]>, onTab?: (k: string) => void) {
  if (a.tab && onTab) onTab(a.tab);
  if (a.anchor) {
    const el = document.querySelector(`[data-testid="sec-${a.anchor === "pack" ? "export" : "release"}"]`) ?? document.getElementById("release-panel");
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

/** 'What next?' (RMN-NXT-001): the next steps for this design, from its real state. When the page has been idle past the rule's
 * threshold, the top step is repeated as a plain hint. Advice only; every line names its rule. `simple` = fewer words, no rule ids. */
export default function NextSteps({ did, status, state, nFindings, onTab, simple }: { did: number; status: string; state: string; nFindings: number; onTab?: (k: string) => void; simple?: boolean }) {
  const idle = useIdleSeconds();
  const q = useQuery({ queryKey: ["next-steps", did, status, state, nFindings], queryFn: () => remainingApi.nextSteps(did, idle()), refetchInterval: 15000, retry: false });
  const r = q.data;
  if (q.error || !r || r.suggestions.length === 0) return null;
  return (
    <section className="card" data-testid="next-steps" aria-label="What next" style={{ padding: 12 }}>
      <b>What next?</b>
      {r.stuck && r.stuck_message && <div className="alert" role="status" data-testid="next-steps-stuck" style={{ margin: "8px 0" }}>{r.stuck_message}</div>}
      <ol style={{ margin: "8px 0 0", paddingLeft: 20 }}>
        {r.suggestions.map((s) => (
          <li key={s.id} data-testid={`next-${s.id}`} style={{ marginBottom: 6 }}>
            <b>{s.title}</b>{" "}
            {s.action && (s.action.route
              ? <Link className="btn sm" to={s.action.route}>{s.action.label}</Link>
              : <button className="sm" onClick={() => go(s.action!, onTab)}>{s.action.label}</button>)}
            <div className="muted" style={{ fontSize: 13 }}>{s.why}{!simple && <> [{s.rule_id}]</>}</div>
          </li>))}
      </ol>
      <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>{r.disclaimer}</div>
    </section>
  );
}
