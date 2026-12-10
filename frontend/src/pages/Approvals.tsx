import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { authApi, fmtTime, STATE_CHIP, useMe } from "../auth";

const LABEL: Record<string, string> = { fail_findings: "FAIL findings", stale_rules: "rules changed", placeholder_rules: "placeholder rules",
  missing_reviews: "needs review", missing_approvals: "needs approval", not_generated: "not generated" };

export default function Approvals() {
  const { data: me } = useMe();
  const { data, error } = useQuery({ queryKey: ["inbox"], queryFn: authApi.inbox, refetchInterval: 15000 });
  const mine = (data ?? []).filter((x) => x.you_can.length > 0);
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Release sign-off</div><h1>Approvals inbox</h1>
        <p>Design versions submitted for review or approved and waiting for release. With the shipped release policy one person releases a design from its own page, so this list is normally empty; it fills only when your company's roles.yaml asks for reviews or approvals by other people. {me?.user ? <>Signed in as <b>{me.user.display_name}</b> ({me.user.role}).</> : null}</p></div>
        <span className="chip">{mine.length} need you / {data?.length ?? 0} open</span></div>
      {error && <div className="alert bad">{(error as Error).message}</div>}
      {data && data.length === 0 && <div className="card soft"><b>Nothing is waiting.</b><p className="muted" style={{ marginBottom: 0 }}>Release a design from its page (Release). A version only shows up here when your company's policy asks someone else to review or approve it.</p></div>}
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
    </>
  );
}
