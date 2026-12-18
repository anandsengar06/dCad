import { useQuery } from "@tanstack/react-query";
import { mouldingApi, MouldPack, Target } from "../mouldingApi";
import { packTitle } from "../mouldBands";
import HowToFix from "./HowToFix";
export { packTitle };

/** Mould pack status: "Mould pack ready" or "Mould pack needs attention (N)", the top issues in plain words (each with its rule id
 *  under "Why?"), and in Advanced mode the files the toolmaker gets in mould_pack/. Read-only: built from the moulding check. */
export function PackBody({ p, simple }: { p: MouldPack; simple?: boolean }) {
  const ok = p.status === "ready";
  const ADV_SHOWN = 10;
  const all = simple ? p.top_issues : p.issues;
  const list = simple ? all : all.slice(0, ADV_SHOWN);
  const rest = simple ? [] : all.slice(ADV_SHOWN);
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
        <h3 style={{ margin: 0 }} data-testid="mould-pack-title">{packTitle(p, simple)}</h3>
        <span className={"chip " + (ok ? "ok" : p.fail_count ? "bad" : "warn")}>{ok ? "ready" : p.fail_count ? `${p.fail_count} must fix` : "check"}</span>
      </div>
      {p.placeholder_rules && <p className="muted" style={{ fontSize: 12, margin: "6px 0" }}><span className="chip warn">PLACEHOLDER</span> {p.placeholder_note}</p>}
      {list.length > 0 && <ul className="mould-issues" style={{ paddingLeft: 18, margin: "8px 0" }}>
        {list.map((g, i) => (
          <li key={i} style={{ marginBottom: 6, overflowWrap: "anywhere" }} data-testid="mould-issue">
            <span className={"badge " + g.status} style={{ marginRight: 6 }}>{g.status === "FAIL" ? "fix" : "check"}</span>
            <b>{g.name || g.part_no}</b>: {g.plain}{g.count > 1 && <span className="muted"> ({g.count}×)</span>}
            <div style={{ margin: "4px 0" }}><HowToFix check={g.check} message={g.message} ruleId={g.rule_id} suggested={g.suggested_fix} partNo={g.part_no} /></div>
            <details><summary className="muted" style={{ fontSize: 12 }}>Why?</summary>
              <div style={{ fontSize: 12 }}>{g.message}{g.suggested_fix && <div className="fix">Fix: {g.suggested_fix}</div>}
                <div className="muted">Rule <code>{g.rule_id ?? "none"}</code>{g.also_rule_ids?.length ? <> (also <code>{g.also_rule_ids.join(", ")}</code>)</> : null} · check <code>{g.check}</code> · part <code>{g.part_no}</code></div></div>
            </details>
          </li>))}
      </ul>}
      {rest.length > 0 && <details data-testid="mould-issues-more"><summary className="muted" style={{ fontSize: 12 }}>Show {rest.length} more</summary>
        <ul className="mould-issues" style={{ paddingLeft: 18, margin: "8px 0", fontSize: 13 }}>{rest.map((g, i) => (
          <li key={i} style={{ marginBottom: 4, overflowWrap: "anywhere" }} data-testid="mould-issue">
            <span className={"badge " + g.status} style={{ marginRight: 6 }}>{g.status === "FAIL" ? "fix" : "check"}</span>
            <b>{g.name || g.part_no}</b>: {g.plain} <span className="muted">(<code>{g.rule_id ?? "none"}</code>)</span></li>))}</ul></details>}
      {simple && (p.problem_count ?? p.issues.length) > p.top_issues.length && <p className="muted" style={{ fontSize: 12 }}>{(p.problem_count ?? p.issues.length) - p.top_issues.length} more in Advanced mode, Moulding tab.</p>}
      {!simple && p.status !== "no_moulded_parts" && <details data-testid="mould-pack-files" open>
        <summary>mould_pack/ folder ({p.files.length} files{p.written ? ", written into the production pack" : ", written when the production pack is made"})</summary>
        <ul className="mono" style={{ fontSize: 12, paddingLeft: 18, overflowWrap: "anywhere" }}>{p.files.map((f) => <li key={f}>{f}{p.notes?.[f] && <span className="muted"> — {p.notes[f]}</span>}</li>)}</ul>
        <p className="muted" style={{ fontSize: 12 }}>Per part: STEP, parting line and pull direction (JSON), wall map; a draft-corrected copy only after a person accepts it. mould_pack_summary.html lists every finding with its rule id (print it to PDF from the browser).</p>
      </details>}
      <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>{p.wording}</p>
    </>
  );
}

export default function MouldPackCard({ t, id, simple }: { t: Target; id: number; simple?: boolean }) {
  const q = useQuery({ queryKey: ["mould-pack", t, id], queryFn: () => mouldingApi.pack(t, id), retry: false, staleTime: 30_000 });
  if (q.error) return simple ? null : <div className="alert bad" role="alert">Mould pack: {(q.error as Error).message}</div>;
  if (!q.data) return simple ? null : <p className="muted">Checking the mould pack...</p>;
  if (simple && q.data.status === "no_moulded_parts") return null;
  return <div className="card" data-testid="mould-pack-card" data-status={q.data.status}><PackBody p={q.data} simple={simple} /></div>;
}
