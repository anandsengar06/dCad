import IngestStatus from "../components/IngestStatus";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Upload } from "../api";
import { Design, balanceNote } from "../api";
import { VariantsPanel } from "./Variants";
import CgTargetCard from "../components/CgTargetCard";
import QuantityCard from "../components/QuantityCard";
import DeleteDialog from "../components/DeleteDialog";
import { can, useMe } from "../auth";

const HINTS = ["auto", "wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component"];
const ACTIVE = new Set(["UPLOADED", "INGESTING", "PUBLISHING"]);

function Row({ u, canTrash }: { u: Upload; canTrash: boolean }) {
  const [del, setDel] = useState(false);
  return (
    <tr>
      <td>{u.filename}</td>
      <td>{u.status === "INGESTING" || u.status === "UPLOADED" ? <IngestStatus id={u.id} status={u.status} /> : <span className={"badge " + u.status}>{u.status.replace("_", " ")}</span>}</td>
      <td>
        {u.status === "AWAITING_CONFIRMATION" && <Link className="btn primary" to={`/uploads/${u.id}/confirm`}>Review geometry</Link>}
        {u.status === "READY" && <div className="row">{u.ingest?.source_kind === "assembly"
          ? <Link className="btn accent" to={`/uploads/${u.id}/assembly`}>Assembly bodies</Link>
          : <Link className="btn accent" to={`/uploads/${u.id}/design`} title="Choose a manufacturing technique and generate a design">New design</Link>}
          <Link className="btn" to={`/uploads/${u.id}/view`}>Open viewer</Link>
          <Link className="btn" to={`/uploads/${u.id}/production`}>Production plan</Link>
          <Link className="btn" to={`/uploads/${u.id}/work-instructions`}>Work instructions</Link>
          <Link className="btn" to={`/uploads/${u.id}/moulding`}>Moulding</Link>
          <Link className="btn" to={`/uploads/${u.id}/quality`}>Quality plan</Link>
          <Link className="btn" to={`/uploads/${u.id}/cnc`}>CNC</Link>
          <Link className="btn" to={`/uploads/${u.id}/confirm`}>Re-confirm</Link></div>}
        {u.status === "REFERENCE" && <span className="chip">sketch / reference · stored in the vault</span>}
        {u.status === "FAILED" && u.error && (
          <div className="alert bad" role="alert"><b>{u.error.code}</b>: {u.error.message}<br /><span>{u.error.hint}</span></div>
        )}
        {u.rules_stale && <div className="alert warn">Rules changed since this was published; masses use the current rule set.</div>}
        {canTrash && <button className="sm" style={{ marginTop: 6 }} onClick={() => setDel(true)} aria-label={`Delete file ${u.filename}`}>Delete</button>}
        {del && <DeleteDialog kind="upload" id={u.id} name={u.filename} onClose={() => setDel(false)} />}
      </td>
    </tr>
  );
}

export default function Project() {
  const pid = Number(useParams().pid);
  const qc = useQueryClient();
  const nav = useNavigate();
  const { data: me } = useMe();
  const [delProject, setDelProject] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const [hint, setHint] = useState("auto");
  const { data, error } = useQuery({
    queryKey: ["project", pid], queryFn: () => api.project(pid),
    refetchInterval: (q) => (q.state.data?.uploads.some((u) => ACTIVE.has(u.status)) ? 1000 : false),
  });
  const { data: designs } = useQuery({ queryKey: ["designs", pid], queryFn: () => api.designs(pid),
    refetchInterval: (q) => (q.state.data?.some((d) => d.status === "QUEUED" || d.status === "GENERATING") ? 2000 : false) });
  const up = useMutation({
    mutationFn: (f: File) => api.upload(pid, f, hint),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["project", pid] }); if (file.current) file.current.value = ""; },
  });
  if (error) return <div className="alert bad">{(error as any).message}</div>;
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">{data?.kind === "master" ? "Master project" : "Project"}{data?.parent_id ? <> · <Link to={`/projects/${data.parent_id}`}>parent</Link></> : null} · <Link to={`/projects/${pid}/organise`}>Organise / sub-projects / vault</Link></div><h1>{data?.name ?? "Project"} {(data as any)?.demo && <span className="chip warn demo-badge" data-testid="demo-badge">DEMO</span>}</h1>{(data as any)?.demo && <p className="muted">Sample data from illustrative inputs. It can never be released. <Link to="/demo">Demo tour</Link></p>}</div>
        <div className="row"><Link className="btn" to={`/projects/${pid}/mass`}>Mass and CG</Link>
          {can(me, "trash") && data && <button onClick={() => setDelProject(true)}>Delete project</button>}</div></div>
      {delProject && data && <DeleteDialog kind="project" id={pid} name={data.name} onClose={() => setDelProject(false)} onDone={() => nav("/")} />}
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Upload rough CAD</h2>
        <div className="row">
          <input ref={file} type="file" accept=".step,.stp,.iges,.igs,.stl,.obj,.png,.jpg,.jpeg,.webp,.pdf,.svg,.dxf" aria-label="CAD file" />
          <label>Part type{" "}
            <select value={hint} onChange={(e) => setHint(e.target.value)} aria-label="Part type hint">
              {HINTS.map((h) => <option key={h} value={h}>{h === "auto" ? "auto-detect" : h.replace("_", " ")}</option>)}
            </select>
          </label>
          <button className="primary" disabled={up.isPending}
            onClick={() => { const f = file.current?.files?.[0]; if (f) up.mutate(f); }}>Upload</button>
        </div>
        {up.error && <div className="alert bad" role="alert">{(up.error as any).message}</div>}
        <p className="muted">STEP/STP, IGES/IGS, STL, OBJ. Mesh files are best-effort. Nothing is changed in your file; every healing step, unit and axis change is shown for your confirmation first.</p>
      </div>
      <h2>Files</h2>
      <div className="card">
        {data?.uploads.length === 0 ? <span className="muted">Nothing uploaded yet.</span> :
          <table><thead><tr><th>File</th><th>Status</th><th></th></tr></thead>
            <tbody>{data?.uploads.map((u) => <Row key={u.id} u={u} canTrash={can(me, "trash")} />)}</tbody></table>}
      </div>
      <QuantityCard pid={pid} />
      <CgTargetCard pid={pid} />
      {data && <VariantsPanel pid={pid} uploads={data.uploads} designs={designs ?? []} />}
      <h2>Designs</h2>
      <div className="card">
        {!designs?.length ? <span className="muted">No designs yet. Confirm a file, then choose "New design".</span> :
          <table><thead><tr><th>Version</th><th>Method</th><th>Status</th><th title="pass / review / fail of the design checks plus the balance (CG) checks the release gate blocks on">Checks (design + balance)</th><th>Rule set</th><th></th></tr></thead><tbody>
            {designs.map((d: Design) => (
              <tr key={d.id}><td><b>v{d.number}</b></td><td>{d.method === "print" ? "3D printed" : d.method} <span className="muted">{d.options.printer_id} / {d.options.material_id}</span></td>
                <td><span className={"badge " + d.status}>{d.status}</span></td>
                <td data-testid={`design-checks-${d.id}`}>{d.checks ? <><span className="badge PASS">{d.checks.PASS}</span> <span className="badge WARN">{d.checks.WARN}</span> <span className="badge FAIL">{d.checks.FAIL}</span>
                  {balanceNote(d.checks) && <div className="chip warn" title={d.checks.balance_error ?? ""} style={{ marginTop: 4 }}>{balanceNote(d.checks)}</div>}</> : <span className="muted">-</span>}</td>
                <td><code>{d.ruleset_id}</code></td>
                <td><Link className="btn sm" to={`/designs/${d.id}`}>Open</Link></td></tr>))}
          </tbody></table>}
      </div>
    </>
  );
}
