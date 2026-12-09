import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { authApi, fmtTime, STATE_CHIP, useMe } from "../auth";
import { rvApi } from "../ruleValuesApi";

const LABEL: Record<string, string> = { fail_findings: "FAIL findings", stale_rules: "rules changed", placeholder_rules: "placeholder rules",
  missing_reviews: "needs review", missing_approvals: "needs approval", not_generated: "not generated" };

export default function Approvals() {
  const { data: me } = useMe();
  const { data, error } = useQuery({ queryKey: ["inbox"], queryFn: authApi.inbox, refetchInterval: 15000 });
  const rv = useQuery({ queryKey: ["rv-pending"], queryFn: () => rvApi.changes("PENDING"), refetchInterval: 15000 });
  const mine = (data ?? []).filter((x) => x.you_can.length > 0);
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Release sign-off</div><h1>Approvals inbox</h1>
        <p>Design versions submitted for review or approved and waiting for release. {me?.user ? <>Signed in as <b>{me.user.display_name}</b> ({me.user.role}).</> : null}</p></div>
        <span className="chip">{mine.length} need you / {data?.length ?? 0} open</span></div>
      {error && <div className="alert bad">{(error as Error).message}</div>}
      {data && data.length === 0 && <div className="card soft"><b>Nothing is waiting.</b><p className="muted" style={{ marginBottom: 0 }}>When a designer submits a design version for review it shows up here.</p></div>}
      {data && data.length > 0 && (
        <div className="card" style={{ padding: 4 }}>
          <table aria-label="Approvals inbox"><thead><tr><th>Design</th><th>State</th><th>Author / submitted</th><th className="num">Reviews</th><th className="num">Approvals</th><th>Blocking</th><th>You can</th></tr></thead>
            <tbody>{data.map((x) => (
              <tr key={x.design_id}>
                <td><Link to={`/designs/${x.design_id}#release`}><b>{x.project_name} v{x.number}</b></Link><div className="muted">{x.method.replace("_", " ")} - design {x.design_id}</div></td>
                <td><span className={"chip " + (STATE_CHIP[x.state] ?? "")}>{x.state.replace("_", " ")}</span></td>
                <td>{x.author}<div className="muted">by {x.submitted_by ?? "-"}, {fmtTime(x.submitted_at)}</div></td>
                <td className="num">{x.reviews} / {x.policy.required_reviews_count}</td>
                <td className="num">{x.approvals} / {x.policy.required_approvals_count}</td>
                <td><div className="row" style={{ gap: 4 }}>{x.blocking.length === 0 ? <span className="chip ok">clear</span> :
                  x.blocking.map((b) => <span key={b} className={"chip " + (b.startsWith("missing") ? "" : "warn")}>{LABEL[b] ?? b}</span>)}</div></td>
                <td>{x.you_can.length ? <Link className="btn sm primary" to={`/designs/${x.design_id}#release`}>{x.you_can.join(", ")}</Link> : <span className="muted">-</span>}</td>
              </tr>))}</tbody></table>
        </div>)}
      <h2 style={{ marginTop: 28 }} id="rule-values">Rule value changes</h2>
      <p className="muted" style={{ marginTop: 0 }}>New real values for the company rule files, each with its source. A second person (not the author) approves; only then is the rule file written. <Link to="/rule-values">Open the rule values</Link></p>
      {rv.error && <div className="alert bad">{(rv.error as unknown as { code?: string }).code}: {(rv.error as unknown as { message?: string }).message}</div>}
      {rv.data && rv.data.length === 0 && <div className="card soft" data-testid="rv-inbox-empty"><b>No rule value change is waiting.</b></div>}
      {rv.data && rv.data.length > 0 && (
        <div className="card" style={{ padding: 4 }}>
          <table aria-label="Rule value changes" data-testid="rv-inbox"><thead><tr><th>Change</th><th>File</th><th>Proposed by</th><th>What</th><th>You can</th></tr></thead>
            <tbody>{rv.data.map((c) => (
              <tr key={c.id}>
                <td><b>{c.change_id}</b></td><td><code>{c.file}</code></td><td>{c.author}<div className="muted">{fmtTime(c.created_at)}</div></td>
                <td>{c.kind === "release" ? "Release the file (status RELEASED)" : `${c.edits.length} value${c.edits.length === 1 ? "" : "s"} with sources`}</td>
                <td>{c.you_can.approve.allowed ? <Link className="btn sm primary" to={`/rule-values?file=${encodeURIComponent(c.file)}#rv-pending`}>review and approve</Link>
                  : <span className="muted" title={c.you_can.approve.reason}>{c.you_can.withdraw.allowed ? "yours: waiting for a second person" : "-"}</span>}</td>
              </tr>))}</tbody></table>
        </div>)}
    </>
  );
}
