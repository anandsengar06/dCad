import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, MassNode } from "../api";

function Rows({ n, depth }: { n: MassNode; depth: number }) {
  return (
    <>
      <tr>
        <td style={{ paddingLeft: 8 + depth * 18 }}>{depth === 0 ? <b>{n.name}</b> : n.name}
          <span className="muted"> {n.level}</span>
          {n.note && <div className="muted">{n.note}</div>}</td>
        <td>{n.material_id ?? ""}{n.material_rule_id && <span className="muted"> ({n.material_rule_id})</span>}</td>
        <td className="num">{n.mass_g === null ? "-" : n.mass_g.toFixed(1)}</td>
        <td className="num">{n.cg_mm ? n.cg_mm.map((v) => v.toFixed(1)).join(", ") : "-"}</td>
        <td><span className={"badge " + (n.complete ? "OK" : "INCOMPLETE")}>{n.complete ? "complete" : "incomplete"}</span></td>
      </tr>
      {n.children?.map((c) => <Rows key={c.id} n={c} depth={depth + 1} />)}
    </>
  );
}

export default function MassPage() {
  const pid = Number(useParams().pid);
  const { data, error } = useQuery({ queryKey: ["mass", pid], queryFn: () => api.mass(pid) });
  if (error) return <div className="alert bad">{(error as any).message}</div>;
  if (!data) return <p>Loading...</p>;
  const t = data.tree;
  return (
    <>
      <p><Link to={`/projects/${pid}`}>&larr; Project</Link></p>
      <h1>Mass and CG</h1>
      {data.placeholder_rules && <div className="alert warn">Densities come from PLACEHOLDER rule values (rule set {data.ruleset_id}).</div>}
      {!t.complete && t.note && <div className="alert warn">{t.note}</div>}
      <div className="card">
        <div className="row"><b>Total:</b> {t.mass_g === null ? "unknown" : `${t.mass_g.toFixed(1)} g`}
          {t.cg_mm && <span>CG (aircraft axes): [{t.cg_mm.map((v) => v.toFixed(1)).join(", ")}] mm</span>}</div>
        <table><thead><tr><th>Item</th><th>Material</th><th className="num">Mass [g]</th><th className="num">CG x, y, z [mm]</th><th>Status</th></tr></thead>
          <tbody><Rows n={t} depth={0} /></tbody></table>
        <p className="muted">Incomplete items are excluded from sums, never estimated. Parts keep their own file's frame until assembled in later phases, so the CG here is only meaningful per part.</p>
      </div>
    </>
  );
}
