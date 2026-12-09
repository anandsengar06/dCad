import { Suspense, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, balanceNote, checksScope, DashProject, Dashboard as Dash } from "../api";
import { PlanWire, PrinterArt } from "../components/Art";
import Scene, { CLASS_COLOR, GOLD } from "../components/Scene";
import ViewControls from "../components/ViewControls";
import { usePipeline, useViewer } from "../store";
import StageHero from "../components/StageHero";
import HelpLink from "../components/HelpLink";
import DeleteDialog from "../components/DeleteDialog";
import { can, useMe } from "../auth";
import { DemoBadge, DemoBanner, DemoButton, DemoProgress } from "../components/DemoBuilder";

const METHOD: Record<string, string> = { print: "3D printed", composite: "Composite", foam_plastic: "Foam + plywood", hybrid: "Hybrid" };
const g = (kg: number) => (kg >= 1 ? `${kg.toFixed(2)} KG` : `${Math.round(kg * 1000)} G`);
const pad = (n: number) => String(n).padStart(2, "0");

function Hud() {
  const [t, setT] = useState(new Date());
  useEffect(() => { const i = setInterval(() => setT(new Date()), 1000); return () => clearInterval(i); }, []);
  return (
    <div className="hud" role="banner">
      <span>{pad(t.getUTCHours())}:{pad(t.getUTCMinutes())}:{pad(t.getUTCSeconds())} UTC</span>
      <span className="tag">Design · Validate · Print</span>
      <span className="right">Rule checks only · not certification</span>
    </div>
  );
}

// Pipeline drawn like a flight profile: line, stage markers, dashed leader callouts, live counts.
function Trajectory({ d }: { d: Dash }) {
  const st = d.stats;
  const nodes = [
    { x: 90, y: 214, t: "Upload", s: `${st.uploads} FILES`, up: false },
    { x: 330, y: 168, t: "Geometry confirm", s: `${st.parts} PARTS`, up: true },
    { x: 580, y: 118, t: "Design generation", s: `${st.designs} DESIGNS`, up: false },
    { x: 840, y: 82, t: "Checks · design + balance", s: `${st.open_failures} FAIL · ${st.open_warnings} REVIEW${st.balance_not_checked?.length ? ` · ${st.balance_not_checked.length} BALANCE NOT CHECKED` : ""}`, up: true },
    { x: 1090, y: 58, t: "Export package", s: "DRAFT · NEEDS APPROVAL", up: false },
  ];
  return (
    <div className="traj" aria-label="Pipeline">
      <svg viewBox="0 0 1200 270" role="img">
        <path id="trajpath" className="path" d="M0,214 L90,214 C200,208 230,176 330,168 S480,128 580,118 S740,92 840,82 S1000,64 1090,58 L1200,58" />
        {nodes.map((n, i) => {
          const dy = n.up ? -46 : 46;
          const left = n.x > 1000;                                   // last callout runs leftwards so it stays on screen
          const sgn = left ? -1 : 1;
          return (
            <g key={i}>
              <path className="dash" d={`M${n.x},${n.y + (n.up ? -10 : 10)} L${n.x + sgn * 26},${n.y + dy} L${n.x + sgn * 230},${n.y + dy}`} />
              <text textAnchor={left ? "end" : "start"} x={n.x + sgn * 30} y={n.y + dy - 18}>{n.t}</text>
              <text className="sub" textAnchor={left ? "end" : "start"} x={n.x + sgn * 30} y={n.y + dy - 5}>{n.s}</text>
              <g transform={`translate(${n.x},${n.y})`}>
                <polygon points="-9,6 9,0 -9,-6 -5,0" fill="var(--bg)" stroke="var(--ink)" strokeWidth="1.1" />
              </g>
            </g>
          );
        })}
        <circle r="3" fill="var(--ink)"><animateMotion dur="16s" repeatCount="indefinite"><mpath href="#trajpath" /></animateMotion></circle>
      </svg>
    </div>
  );
}

function Hero({ f }: { f: NonNullable<Dash["featured"]> }) {
  const { data } = useQuery({ queryKey: ["design", f.design_id], queryFn: () => api.design(f.design_id) });
  const pipe = usePipeline();
  const replay = () => {
    const order = ["upload", "geometry", "design", "checks", "ready"] as const;
    pipe.set({ active: true, filename: "wing_rough.step", progress: null });
    order.forEach((st, i) => setTimeout(() => { usePipeline.getState().set({ stage: st }); if (i === order.length - 1) setTimeout(() => usePipeline.getState().end(), 1800); }, i * 2600));
  };
  const classes = useMemo(() => Object.fromEntries((data?.parts ?? []).map((p) => [p.part_no, p.kind])), [data]);
  return (
    <div className="hero" data-testid="hero">
      {pipe.active && pipe.stage !== "ready" && <StageHero stage={pipe.stage} plan={f.plan ?? null} progress={pipe.progress} filename={pipe.filename} />}
      {data && !(pipe.active && pipe.stage !== "ready") && (
        <Suspense fallback={null}>
          <Scene hero url={api.designGlbUrl(f.design_id) + `?v=${f.ruleset_id}`} classes={classes} />
        </Suspense>
      )}
      <div className="glow" />
      <div className="hero-ctl">{!pipe.active && <ViewControls />}<button className="replay" onClick={replay} disabled={pipe.active}>Replay build</button></div>
      <span className="tagline">Design v{f.number} · {METHOD[f.method] ?? f.method} · drag to rotate · click a part · scroll after click to zoom</span>
    </div>
  );
}

const NATIVE_CAD: Record<string, string> = {
  ".sldprt": "SolidWorks part files (.sldprt) are a closed format DroneCAD cannot read directly. In SolidWorks: File > Save As, set 'Save as type' to 'STEP AP214 (*.step)', then upload that file.",
  ".sldasm": "SolidWorks assembly files (.sldasm) cannot be read directly. In SolidWorks: File > Save As > 'STEP AP214 (*.step)'; for best results upload each part as its own STEP file.",
  ".slddrw": "SolidWorks drawings (.slddrw) hold 2D views. Export the part as STEP, or save the drawing as DXF for a sketch input.",
  ".ipt": "Inventor files cannot be read directly. File > Save As > Save Copy As > STEP, then upload that file.",
  ".iam": "Inventor files cannot be read directly. File > Save As > Save Copy As > STEP, then upload that file.",
  ".catpart": "CATIA files cannot be read directly. File > Save As > stp, then upload that file.",
  ".catproduct": "CATIA files cannot be read directly. File > Save As > stp, then upload that file.",
  ".f3d": "Fusion 360 files cannot be read directly. File > Export > STEP, then upload that file.",
  ".prt": "NX / Creo part files cannot be read directly. Export as STEP from your CAD program, then upload that file.",
  ".3dm": "Rhino files cannot be read directly. File > Save As > STEP, then upload that file.",
  ".x_t": "Parasolid files cannot be read directly. Save as STEP or STL from the CAD program that made it.",
  ".x_b": "Parasolid files cannot be read directly. Save as STEP or STL from the CAD program that made it.",
  ".sat": "ACIS files cannot be read directly. Save as STEP or STL from the CAD program that made it.",
};
export function nativeFormatHelp(filename: string): string {
  const ext = filename.toLowerCase().match(/\.[^.]+$/)?.[0] ?? "";
  return NATIVE_CAD[ext] ?? "";
}

function StartPanel() {
  const nav = useNavigate(); const qc = useQueryClient();
  const pipe = usePipeline();
  const { data: dash } = useQuery({ queryKey: ["dashboard"], queryFn: api.dashboard });
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState("new");
  const [name, setName] = useState("");
  const [hint, setHint] = useState("auto");
  const [over, setOver] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const isRef = !!file && /\.(png|jpe?g|webp|pdf|svg|dxf)$/i.test(file.name);
  const nativeHelp = file ? nativeFormatHelp(file.name) : "";
  const run = async () => {
    if (!file) return;
    setErr(""); setBusy(true);
    try {
      pipe.set({ active: true, stage: "upload", filename: file.name, progress: 0 });
      const pid = target === "new" ? (await api.createProject((name.trim() || file.name.replace(/\.[^.]+$/, "")))).id : Number(target);
      const up = await api.uploadProgress(pid, file, hint, (p) => usePipeline.getState().set({ progress: p }));
      pipe.set({ progress: 100 });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      if (isRef) { pipe.set({ stage: "ready", note: "Stored as a reference sketch/image" }); setTimeout(() => { pipe.end(); nav(`/projects/${pid}`); }, 900); return; }
      pipe.set({ stage: "geometry" });
      const t0 = Date.now();
      for (let i = 0; i < 900; i++) {          // up to ~15 min: big multi-body STEP files take a minute or more; the server works in the background
        const u = await api.getUpload(up.id);
        if (i > 4) pipe.set({ note: `Reading geometry... ${Math.round((Date.now() - t0) / 1000)} s (large assemblies take about a minute)` });
        if (u.status === "AWAITING_CONFIRMATION" || u.status === "READY") { await new Promise((r) => setTimeout(r, 1200)); pipe.end(); nav(`/uploads/${up.id}/confirm`); return; }
        if (u.status === "FAILED") { pipe.end(); setErr(`${u.error?.code}: ${u.error?.message} ${u.error?.hint ?? ""}`); nav(`/projects/${pid}`); return; }
        await new Promise((r) => setTimeout(r, 1000));
      }
      pipe.end(); nav(`/projects/${pid}`);
    } catch (e) { pipe.end(); setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="section startpanel" data-testid="start-panel">
      <div className="eyebrow">Start here</div>
      <h2 className="big" style={{ marginBottom: 14 }}>Upload CAD, sketch or image</h2>
      <HelpLink to="upload-and-confirm" label="Uploading files" />
      <div className={"dropzone" + (over ? " over" : "") + (file ? " has" : "")}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}>
        <input id="startfile" type="file" aria-label="Choose file" hidden accept=".step,.stp,.iges,.igs,.stl,.obj,.png,.jpg,.jpeg,.webp,.pdf,.svg,.dxf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        {file ? <div><b>{file.name}</b> <span className="muted mono">{(file.size / 1024).toFixed(0)} KB · {isRef ? "sketch / reference" : "3D CAD"}</span></div>
          : <div><b>Drop a file here</b> or <label htmlFor="startfile" className="link">browse</label><br /><span className="muted">3D: STEP, IGES, STL, OBJ · Sketches/images: PNG, JPG, PDF, SVG, DXF</span></div>}
        {file && <label htmlFor="startfile" className="link" style={{ marginLeft: 12 }}>change</label>}
      </div>
      <div className="row" style={{ marginTop: 12, flexWrap: "wrap" }}>
        <label>Project <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Target project">
          <option value="new">+ New project</option>{(dash?.projects ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        {target === "new" && <input placeholder="New project name (optional)" value={name} onChange={(e) => setName(e.target.value)} aria-label="New project name" />}
        {!isRef && <label>Part type <select value={hint} onChange={(e) => setHint(e.target.value)} aria-label="Part type">
          {["auto", "wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component"].map((h) => <option key={h} value={h}>{h === "auto" ? "auto-detect" : h.replace("_", " ")}</option>)}</select></label>}
        <button className="accent" disabled={!file || busy || !!nativeHelp} onClick={run}>{busy ? "Working…" : "Upload & start"}</button>
      </div>
      {nativeHelp && <div className="alert warn" role="alert" data-testid="native-help" style={{ marginTop: 10 }}>{nativeHelp}</div>}
      {err && <div className="alert bad" role="alert" style={{ marginTop: 10 }}>{err}</div>}
      {!file && <div className="muted" style={{ marginTop: 10, fontSize: 13 }}>Using SolidWorks, Inventor, CATIA, Fusion or Creo? Export the part as <b>STEP</b> (File &gt; Save As &gt; STEP) and upload that file. Native files such as .sldprt need the original program to be read.</div>}
    </div>
  );
}

function PartPicker({ designId }: { designId: number }) {
  const { data } = useQuery({ queryKey: ["design", designId], queryFn: () => api.design(designId) });
  const { selected, select } = useViewer();
  const parts = data?.parts ?? [];
  const sel = parts.find((p) => p.part_no === selected);
  if (!parts.length) return null;
  return (
    <div data-testid="part-picker">
      <div className="eyebrow" style={{ marginTop: 18 }}>Parts · {parts.length}</div>
      <div className="pchips">
        {parts.map((p) => (
          <button key={p.part_no} className={"pchip" + (p.part_no === selected ? " sel" : "")} aria-pressed={p.part_no === selected}
            onClick={() => select(p.part_no === selected ? null : p.part_no)} title={p.name}>
            <span className="d" style={{ background: p.part_no === selected ? GOLD : CLASS_COLOR[p.kind] ?? CLASS_COLOR.unknown }} />{p.label ?? p.part_no}
          </button>
        ))}
      </div>
      {sel && (
        <dl className="spec goldrow" style={{ margin: "12px 0 0" }} data-testid="part-detail">
          <div><dt>Selected</dt><dd>{sel.part_no} · {sel.name}</dd></div>
          <div><dt>Material</dt><dd>{sel.material_id}{sel.material_rule_id ? ` (${sel.material_rule_id})` : ""}</dd></div>
          <div><dt>Mass</dt><dd>{sel.mass_g != null ? `${sel.mass_g.toFixed(1)} g` : "n/a"} × {sel.qty}</dd></div>
          <div><dt>Process</dt><dd>{sel.process}</dd></div>
          <div><dt>Rules</dt><dd>{[...new Set(sel.features.map((x) => x.rule_id))].slice(0, 6).join(", ") || "—"}</dd></div>
        </dl>
      )}
    </div>
  );
}

function Overview({ f }: { f: NonNullable<Dash["featured"]> }) {
  const s = f.summary!;
  const p = f.params;
  const rows: [string, string][] = [
    ["Method", (METHOD[f.method] ?? f.method).toUpperCase()],
    [f.method === "foam_plastic" ? "Foam pieces" : "Segments", String(s.segments)],
    ...(p.semispan_mm ? ([["Span (semi)", `${p.semispan_mm} MM`], ["Root / tip chord", `${p.root_chord_mm} / ${p.tip_chord_mm} MM`], ["LE sweep", `${p.le_sweep_deg}°`]] as [string, string][]) : []),
    ...(p.length_mm ? ([["Length", `${p.length_mm} MM`], ["Section", `${p.max_width_mm} × ${p.max_height_mm} MM`]] as [string, string][]) : []),
    ["Panel mass", g(s.panel_mass_kg)],
    ...(f.checks ? [["Checks", `${f.checks.PASS} PASS / ${f.checks.WARN} REVIEW / ${f.checks.FAIL} FAIL · ${checksScope(f.checks).toUpperCase()}`] as [string, string]]
      : [["Checks", `${s.findings.PASS} PASS / ${s.findings.WARN} REVIEW / ${s.findings.FAIL} FAIL · DESIGN CHECKS ONLY`] as [string, string]]),
  ];
  return (
    <div className="overview">
      <div>
        <div className="eyebrow">{f.project_name}</div>
        <h2 className="big" style={{ marginBottom: 18 }}>Overview</h2>
        <dl className="spec" style={{ margin: 0 }}>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <p className="muted mono" style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: ".08em", marginTop: 12 }}>All masses are estimates from placeholder rules</p>
        <div className="row" style={{ marginTop: 14 }}>
          <Link className="btn primary" to={`/designs/${f.design_id}`}>Open design</Link>
          <Link className="btn" to={`/designs/${f.design_id}/view`}>Open in 3D</Link>
        </div>
        <PartPicker designId={f.design_id} />
      </div>
      <Hero f={f} />
    </div>
  );
}

function ProjectCard({ p }: { p: DashProject }) {
  const { data: me } = useMe();
  const [del, setDel] = useState(false);
  const up = p.uploads.find((u) => u.plan) ?? p.uploads[0];
  const d = p.latest_design;
  const tone = d ? (d.status === "READY" ? (d.fail ? "bad" : d.warn ? "warn" : "ok") : d.status === "FAILED" ? "bad" : "warn") : "";
  const label = d ? (d.status === "READY" ? (d.fail ? `${d.fail} failing` : d.warn ? `${d.warn} to review` : "All checks pass") : d.status.toLowerCase()) : p.uploads.length ? "Ready to design" : "No files yet";
  const cc = d?.status === "READY" ? d.checks : null;          // design + balance (CG) checks, counted once on the server
  const bnote = balanceNote(cc);
  return (
    <div className="card pcard">
      <div className="art"><PlanWire plan={up?.plan ?? null} labels kind={up?.part_class} /></div>
      <div className="body">
        <div className="row between"><h3><Link to={`/projects/${p.id}`} className="stretch">{p.name}</Link> {p.demo && <DemoBadge />}</h3><span className={`chip ${tone}`}><span className="dotl" />{label}</span></div>
        <div className="meta">{d && <span className="chip accent">{METHOD[d.method] ?? d.method}</span>}{p.uploads.slice(0, 2).map((u) => <span key={u.id} className="chip">{u.filename}</span>)}</div>
        <dl className="spec tight" style={{ margin: 0 }}>
          <div><dt>Files</dt><dd>{p.uploads.length}</dd></div>
          <div><dt>{d?.method === "foam_plastic" ? "Foam pieces" : "Segments"}</dt><dd>{d?.summary ? d.summary.segments : "—"}</dd></div>
          <div><dt>Panel mass</dt><dd>{d?.summary ? g(d.summary.panel_mass_kg) : "—"}</dd></div>
          {cc && <div data-testid="card-checks"><dt title="pass / review / fail">Checks</dt><dd>{cc.PASS} / {cc.WARN} / {cc.FAIL}<span className="muted" style={{ fontSize: 11, display: "block" }}>{checksScope(cc)}</span></dd></div>}
        </dl>
        {bnote && <div className="chip warn" data-testid="balance-not-checked" title={cc?.balance_error ?? ""} style={{ marginTop: 8 }}>{bnote}</div>}
        {can(me, "trash") && <div style={{ marginTop: 10 }}><button className="sm delbtn" onClick={() => setDel(true)} aria-label={`Delete project ${p.name}`}>Delete</button></div>}
      </div>
      {del && <DeleteDialog kind="project" id={p.id} name={p.name} onClose={() => setDel(false)} />}
    </div>
  );
}

function MissionLog({ d }: { d: Dash }) {
  return (
    <div className="section">
      <h2 className="big">Mission log</h2>
      <p className="sub">All times UTC</p>
      <table className="log"><thead><tr><th>Time</th><th>Event</th></tr></thead><tbody>
        {d.activity.length === 0 && <tr><td colSpan={2}>No events yet</td></tr>}
        {d.activity.map((a, i) => {
          const t = new Date(a.ts);
          return <tr key={i}><td>{t.toISOString().slice(0, 10)} {pad(t.getUTCHours())}:{pad(t.getUTCMinutes())}:{pad(t.getUTCSeconds())}</td><td>{a.text}</td></tr>;
        })}
      </tbody></table>
    </div>
  );
}

function Masters() {
  const { data } = useQuery({ queryKey: ["master-tree"], queryFn: api.masterTree, refetchInterval: 8000 });
  const ms = (data ?? []).filter((n) => n.kind === "master" || n.children.length);
  if (!ms.length) return null;
  return (
    <div className="section" data-testid="masters">
      <h2 className="big">Master projects</h2><p className="sub">Complete aircraft with their sub-projects, rolled up</p>
      <div className="grid3">{ms.map((m) => (
        <Link key={m.id} to={`/projects/${m.id}/organise`} className="card pcard" style={{ textDecoration: "none", color: "inherit", padding: 18 }}>
          <div className="eyebrow">{m.code || "MASTER"}</div><h3 style={{ margin: "4px 0 10px" }}>{m.name}</h3>
          <dl className="spec" style={{ margin: 0 }}>
            <div><dt>Sub-projects</dt><dd>{m.total.subprojects}</dd></div><div><dt>Parts</dt><dd>{m.total.parts}</dd></div>
            <div><dt>Mass (est.)</dt><dd>{(m.total.mass_kg * 1000).toFixed(0)} g</dd></div>
            <div><dt title="Latest design of every sub-project: design + balance (CG) checks">Checks</dt><dd>{m.total.fail} FAIL / {m.total.warn} REVIEW{m.total.balance_not_checked ? ` · ${m.total.balance_not_checked} balance not checked` : ""}</dd></div>
          </dl>
        </Link>))}</div>
    </div>
  );
}

export default function Dashboard() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const { data, error, isLoading } = useQuery({ queryKey: ["dashboard"], queryFn: api.dashboard, refetchInterval: 5000 });
  const [name, setName] = useState("");
  const [adding, setAdding] = useState(false);
  const [asMaster, setAsMaster] = useState(false);
  const create = useMutation({
    mutationFn: () => api.createProject(name.trim(), asMaster ? { kind: "master" } : {}),
    onSuccess: (p) => { qc.invalidateQueries({ queryKey: ["dashboard"] }); nav(asMaster ? `/projects/${p.id}/organise` : `/projects/${p.id}`); },
  });
  return (
    <>
      <Hud />
      <StartPanel />
      {data && <DemoBanner hasRealProjects={data.projects.some((p) => !p.demo)} />}
      {isLoading && <p className="muted section">Loading...</p>}
      {error && <div className="alert bad section">Could not load the dashboard: {(error as any).message}</div>}
      {data && (
        <>
          <Trajectory d={data} />
          {data.featured?.summary && <Overview f={data.featured} />}

          <div className="section">
            <div className="row between" style={{ alignItems: "flex-end", marginBottom: 20 }}>
              <div><h2 className="big">Projects</h2><p className="sub">{data.stats.projects} active · {data.stats.designs} designs ready</p></div>
              {adding ? (
                <div className="row">
                  <input autoFocus placeholder="Project name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" onKeyDown={(e) => e.key === "Enter" && name.trim() && create.mutate()} />
                  <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={asMaster} onChange={(e) => setAsMaster(e.target.checked)} />Master project (holds sub-projects)</label>
                  <button className="accent" disabled={!name.trim() || create.isPending} onClick={() => create.mutate()}>Create project</button>
                  <button onClick={() => setAdding(false)}>Cancel</button>
                </div>
              ) : <button className="accent" onClick={() => setAdding(true)}>+ New project</button>}
            </div>
            {create.error && <div className="alert bad">{(create.error as any).message}</div>}
            {data.projects.length === 0 ? (
              <div className="empty">
                <h2 style={{ fontSize: 22 }}>Start your first project</h2>
                <p className="muted">Upload a wing, tail or fuselage section and get a manufacturing-ready, rule-checked design.</p>
                <div className="steps">
                  <div><i>1</i><b>Upload</b><span className="muted">STEP, IGES, STL or OBJ</span></div>
                  <div><i>2</i><b>Confirm</b><span className="muted">Units, axes and detected parameters</span></div>
                  <div><i>3</i><b>Design</b><span className="muted">Print, composite or foam</span></div>
                  <div><i>4</i><b>Export</b><span className="muted">3MF, DXF, hot-wire, BOM</span></div>
                </div>
                <p><button className="accent" onClick={() => setAdding(true)}>+ New project</button></p>
                <p className="muted">Or look around first:</p>
                <p><span data-testid="empty-demo"><DemoButton label="Create the demo project" testid="empty-create-demo" /></span></p>
                <DemoProgress />
              </div>
            ) : <div className="grid3">{data.projects.map((p) => <ProjectCard key={p.id} p={p} />)}</div>}
          </div>

          <Masters />
          <MissionLog d={data} />

          <div className="section">
            <div className="grid2" style={{ alignItems: "start" }}>
              <div>
                <h2 className="big" style={{ fontSize: 40 }}>Printers</h2>
                {data.printers.map((p) => (
                  <div key={p.id} className="printer-row" data-testid="printer-art">
                  <div className="printer-art"><PrinterArt enclosed={p.enclosed} label={p.model} /></div>
                  <dl className="spec" style={{ margin: "0 0 18px", flex: 1 }}>
                    <div><dt>{p.model} {p.default && <span className="chip accent" style={{ marginLeft: 6 }}>default</span>}</dt><dd>{p.materials.map((m) => m.toUpperCase()).join(" · ")}</dd></div>
                    <div><dt>Build volume</dt><dd>{p.build_volume_mm.join(" × ")} MM</dd></div>
                    <div><dt>Frame / nozzle</dt><dd>{p.enclosed ? "ENCLOSED" : "OPEN"} · {p.nozzle.toUpperCase()}</dd></div>
                  </dl></div>
                ))}
              </div>
              <div>
                <h2 className="big" style={{ fontSize: 40 }}>Rule set</h2>
                <dl className="spec" style={{ margin: 0 }}>
                  <div><dt>Active</dt><dd>{data.ruleset.id}</dd></div>
                  <div><dt>Rules</dt><dd>{data.ruleset.rule_count}</dd></div>
                  <div><dt>Status</dt><dd style={{ color: data.ruleset.placeholder_files ? "var(--warn)" : "var(--ok)" }}>{data.ruleset.placeholder_files ? `${data.ruleset.placeholder_files} FILES PLACEHOLDER` : "RELEASED"}</dd></div>
                </dl>
                <p className="muted" style={{ marginTop: 14 }}>
                  {data.ruleset.placeholder_files ? "Rule files hold example values until your engineers replace them. Every design records the exact rule set it used." : "All rule files are released."}
                </p>
              </div>
            </div>
          </div>
        </>
      )}
    </>
  );
}
