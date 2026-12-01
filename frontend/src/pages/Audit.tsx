import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { authApi, fmtTime } from "../auth";

export default function Audit() {
  const [kind, setKind] = useState("");
  const { data, error } = useQuery({ queryKey: ["audit", kind], queryFn: () => authApi.audit({ entity_type: kind || undefined, limit: 300 }) });
  const v = useQuery({ queryKey: ["audit-verify"], queryFn: authApi.verifyAudit });
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Traceability</div><h1>Audit trail</h1>
        <p>Append-only and hash-chained: every entry stores the SHA-256 of the one before, so any edit or deletion is detected.</p></div>
        <div className="row">
          {v.data && (v.data.ok ? <span className="chip ok" title={v.data.head_hash ?? ""}>chain intact - {v.data.entries} entries</span>
            : <span className="chip bad">chain BROKEN - {v.data.problems.length} problem(s)</span>)}
          <button className="sm" onClick={() => v.refetch()}>Verify now</button>
        </div></div>
      {v.data && !v.data.ok && <div className="alert bad" role="alert">{v.data.problems.map((p) => <div key={p.seq + p.code}><b>{p.code}</b> at entry {p.seq}: {p.message}</div>)}</div>}
      <div className="row" style={{ marginBottom: 12 }}>
        <label className="row">Show <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Entity type">
          <option value="">everything</option><option value="design">designs</option><option value="user">users and sign-ins</option>
          <option value="upload">uploads</option><option value="project">projects</option></select></label>
        <span className="muted">{data ? `${data.entries.length} of ${data.total}` : ""}</span>
      </div>
      {error && <div className="alert bad">{(error as Error).message}</div>}
      <div className="card" style={{ padding: 4 }}>
        <table className="log"><thead><tr><th>#</th><th>When</th><th>Who</th><th>What</th><th>State</th><th>Hash</th></tr></thead>
          <tbody>{data?.entries.map((e) => (
            <tr key={e.seq}><td>{e.seq}</td><td>{fmtTime(e.ts)}</td><td>{e.actor}<div className="muted">{e.actor_role}</div></td>
              <td>{e.action}{e.entity_type && <div className="muted">{e.entity_type} {e.entity_id}</div>}
                {e.detail?.comment ? <div className="muted" style={{ textTransform: "none" }}>"{String(e.detail.comment)}"</div> : null}</td>
              <td>{e.from_state || e.to_state ? `${e.from_state || "-"} -> ${e.to_state || "-"}` : ""}</td>
              <td title={`prev ${e.prev_hash}`}><code>{e.hash.slice(0, 12)}</code></td></tr>))}</tbody></table>
      </div>
    </>
  );
}
