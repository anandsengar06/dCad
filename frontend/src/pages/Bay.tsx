import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import BayCheck from "../components/BayCheck";
import BayGenerator from "../components/BayGenerator";
import type { BayRequest } from "../bayApi";
import HelpLink from "../components/HelpLink";

function Picker() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  return (
    <div>
      <h2>Battery and payload bay check</h2>
      <p className="muted">Pick a READY design (fuselage or wing) or an imported assembly. The check never changes it.</p>
      {(projects.data ?? []).map((p) => <ProjectRow key={p.id} pid={p.id} name={p.name} />)}
      {projects.data && projects.data.length === 0 && <p className="muted">No projects yet.</p>}
    </div>
  );
}

function ProjectRow({ pid, name }: { pid: number; name: string }) {
  const d = useQuery({ queryKey: ["designs", pid], queryFn: () => api.designs(pid) });
  const p = useQuery({ queryKey: ["project", pid], queryFn: () => api.project(pid) });
  const designs = (d.data ?? []).filter((x) => x.status === "READY");
  const asm = (p.data?.uploads ?? []).filter((u) => u.ingest?.source_kind === "assembly" && u.status === "READY");
  if (designs.length === 0 && asm.length === 0) return null;
  return (
    <div className="card" style={{ marginBottom: 10 }}><b>{name}</b>
      <div className="row" style={{ gap: 8, flexWrap: "wrap", marginTop: 6 }}>
        {designs.map((x) => <Link key={x.id} className="chip" to={`/bay/design/${x.id}`}>Design v{x.number} ({x.method})</Link>)}
        {asm.map((u) => <Link key={u.id} className="chip accent" to={`/bay/upload/${u.id}`}>Assembly {u.filename}</Link>)}
      </div></div>
  );
}

export default function Bay() {
  const { kind, id } = useParams();
  const [lastReq, setLastReq] = useState<BayRequest | null>(null);
  if (!kind || !id || !["design", "upload"].includes(kind) || !Number.isFinite(Number(id))) return <Picker />;
  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>Bay check - {kind === "design" ? `design ${id}` : `assembly upload ${id}`}</h2>
        <span className="row" style={{ gap: 10 }}><Link to="/bay">Pick another</Link><HelpLink to="bay-check" label="Bay check" /></span>
      </div>
      <BayCheck key={kind + id} kind={kind as "design" | "upload"} id={Number(id)} onRequest={setLastReq} />
      {kind === "design" && <BayGenerator key={"g" + id} did={Number(id)} request={lastReq} />}
    </div>
  );
}
