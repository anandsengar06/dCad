import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, TreeNode } from "../api";
import DeleteDialog from "../components/DeleteDialog";
import { can, useMe } from "../auth";

const kg = (x: number) => `${(x * 1000).toFixed(0)} g`;
const kb = (n: number) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

function Row({ n, depth, root, sel, onSel, onDelete }: { n: TreeNode; depth: number; root: number; sel: number; onSel: (id: number) => void; onDelete?: (n: TreeNode) => void }) {
  return (
    <>
      <tr className={n.id === sel ? "selrow" : ""} onClick={() => onSel(n.id)} style={{ cursor: "pointer" }}>
        <td style={{ paddingLeft: 8 + depth * 22 }}>{n.children.length ? "▾ " : "· "}<b>{n.code && <span className="mono muted">{n.code} </span>}{n.name}</b></td>
        <td>{n.design ? <span className="chip">v{n.design.number} · {n.design.method.replace("_", " ")}</span> : <span className="muted">no design</span>}</td>
        <td className="num">{n.total.parts}</td><td className="num">{kg(n.total.mass_kg)}</td>
        <td>{n.total.fail ? <span className="chip bad">{n.total.fail} FAIL</span> : n.total.warn ? <span className="chip warn">{n.total.warn} review</span> : n.design ? <span className="chip ok">pass</span> : null}
          {n.own.balance_not_checked && <span className="chip warn" data-testid={`balance-not-checked-${n.id}`} title="The balance (CG) check could not be run for this design; its counts are design checks only">balance not checked: {n.own.balance_not_checked}</span>}
          {n.total.stale > 0 && <span className="chip warn" title="Designs generated with an older rule set">{n.total.stale} out of date</span>}</td>
        <td><div className="row" style={{ gap: 6 }}><Link className="btn" to={`/projects/${n.id}`} onClick={(e) => e.stopPropagation()}>Open</Link>
          {onDelete && <button onClick={(e) => { e.stopPropagation(); onDelete(n); }} aria-label={`Delete ${n.name}`}>Delete</button>}</div></td>
      </tr>
      {n.children.map((c) => <Row key={c.id} n={c} depth={depth + 1} root={root} sel={sel} onSel={onSel} onDelete={onDelete} />)}
    </>
  );
}

export default function Organise() {
  const pid = Number(useParams().pid);
  const qc = useQueryClient();
  const nav = useNavigate();
  const { data: me } = useMe();
  const [delNode, setDelNode] = useState<TreeNode | null>(null);
  const [sel, setSel] = useState(pid);
  const [name, setName] = useState(""); const [code, setCode] = useState("");
  const tree = useQuery({ queryKey: ["tree", pid], queryFn: () => api.projectTree(pid), refetchInterval: 5000 });
  const vault = useQuery({ queryKey: ["vault", pid], queryFn: () => api.vault(pid), refetchInterval: 8000 });
  const add = useMutation({
    mutationFn: () => api.createProject(name.trim(), { parent_id: sel, code: code.trim() }),
    onSuccess: () => { setName(""); setCode(""); qc.invalidateQueries({ queryKey: ["tree", pid] }); qc.invalidateQueries({ queryKey: ["vault", pid] }); qc.invalidateQueries({ queryKey: ["master-tree"] }); },
  });
  if (tree.error) return <div className="alert bad section">{(tree.error as Error).message}</div>;
  if (!tree.data) return <p className="muted section">Loading...</p>;
  const t = tree.data;
  const selVault = vault.data?.projects.find((p) => p.project_id === sel);
  return (
    <div className="section" data-testid="organise">
      <div className="eyebrow">{t.kind === "master" ? "Master project" : "Project"} · organisation</div>
      <div className="row between" style={{ alignItems: "flex-end", margin: "6px 0 18px" }}>
        <h2 className="big">{t.code && <span className="muted">{t.code} · </span>}{t.name}</h2>
        <a className="btn accent" href={api.masterPackageUrl(pid)}>Download master package (DRAFT)</a>
      </div>
      <dl className="spec" style={{ margin: "0 0 22px" }}>
        <div><dt>Sub-projects</dt><dd>{t.total.subprojects}</dd></div><div><dt>Designs</dt><dd>{t.total.designs}</dd></div>
        <div><dt>Parts</dt><dd>{t.total.parts}</dd></div><div><dt>Estimated mass</dt><dd>{kg(t.total.mass_kg)}</dd></div>
        <div data-testid="tree-checks"><dt title="Latest design of every sub-project: design checks plus the balance (CG) checks the release gate blocks on">Checks · design + balance</dt><dd>{t.total.fail} FAIL / {t.total.warn} REVIEW{t.total.balance_not_checked ? ` · balance not checked on ${t.total.balance_not_checked} design(s)` : ""}</dd></div><div><dt>Vault files</dt><dd>{vault.data?.files ?? "…"}</dd></div>
      </dl>
      <table className="tbl" aria-label="Project tree"><thead><tr><th>Project</th><th>Design</th><th className="num">Parts</th><th className="num">Mass</th><th title="Checks of the latest design: design + balance (CG)">Checks (design + balance)</th><th /></tr></thead>
        <tbody><Row n={t} depth={0} root={pid} sel={sel} onSel={setSel} onDelete={can(me, "trash") ? setDelNode : undefined} /></tbody></table>
      {delNode && <DeleteDialog kind="project" id={delNode.id} name={delNode.name} onClose={() => setDelNode(null)} onDone={() => { if (delNode.id === pid) nav("/"); else { if (sel === delNode.id) setSel(pid); qc.invalidateQueries({ queryKey: ["tree", pid] }); } }} />}
      <div className="row" style={{ margin: "16px 0 30px" }}>
        <input placeholder={`New sub-project under selected`} value={name} onChange={(e) => setName(e.target.value)} aria-label="Sub-project name" />
        <input placeholder="Code (e.g. WNG)" value={code} onChange={(e) => setCode(e.target.value)} aria-label="Sub-project code" style={{ width: 150 }} />
        <button className="accent" disabled={!name.trim() || add.isPending} onClick={() => add.mutate()}>+ Add sub-project</button>
        {add.error && <span className="alert bad">{(add.error as Error).message}</span>}
      </div>
      <h2 className="big" style={{ fontSize: 34 }}>Vault · {selVault?.name ?? "…"}</h2>
      <p className="sub">Every file for the selected sub-project, grouped by type. {selVault?.files === 0 ? "Nothing yet: upload CAD and generate a design." : ""}</p>
      <div className="grid2" style={{ alignItems: "start" }}>
        {selVault?.categories.map((c) => (
          <div key={c.key} className="card" style={{ padding: 16 }}>
            <div className="eyebrow">{c.label} · {c.files.length}</div>
            <ul className="vlist">{c.files.map((f) => (
              <li key={f.path}><a href={api.vaultFileUrl(pid, f.project_id, f.path)}>{f.path}</a><span className="muted mono"> {kb(f.size)}</span></li>
            ))}</ul>
          </div>
        ))}
      </div>
    </div>
  );
}
