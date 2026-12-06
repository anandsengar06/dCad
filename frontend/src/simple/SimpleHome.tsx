import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, DashProject } from "../api";
import ProgressBanner from "../components/ProgressBanner";
import { DemoButton, DemoProgress } from "../components/DemoBuilder";
import { nativeFormatHelp } from "../pages/Dashboard";
import PartThumb from "../previews/PartThumb";
import { ALL } from "../previews/service";
import "./workspace.css";
import { parseError, projectStatus, projectTarget, STATUS_TEXT, STATUS_TONE, fromUpload, type PlainError } from "./plain";
import { PlainErrorBox } from "./shared";
import "./simple.css";

const ACCEPT = ".step,.stp,.iges,.igs,.stl,.obj,.png,.jpg,.jpeg,.webp,.pdf,.svg,.dxf";
const HINTS = ["auto", "wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component"];
const NEXT: Record<string, string> = { needs_ok: "Next: check what we found", making: "Working on it", ready: "Open the production pack", attention: "Open to see what to fix", released: "Released design" };

const dateText = (iso: string) => { try { return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }); } catch { return ""; } };

/** One project card: a picture of the part (the shared part-preview renderer, drawn in the background; a placeholder shows until it is ready and
 *  the page never waits for it), the project name, a status chip, what to do next, and the date. */
function Card({ p }: { p: DashProject }) {
  const st = projectStatus(p);
  const files = p.uploads.map((u) => u.filename);
  const shot = p.uploads.find((u) => u.status === "READY" || u.status === "AWAITING_CONFIRMATION");
  return (
    <div className="sm-card" data-testid="recent-card">
      <div className="sm-thumb" data-testid="card-thumb" {...({ inert: "" } as object)}>
        {shot ? <PartThumb glbUrl={api.glbUrl(shot.id, shot.status === "READY" ? "card" : "preview")} partNo={ALL} size={160} partClass={shot.part_class ?? "unknown"} name={p.name} propagate />
          : <span className="ph"><svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M12 2l9 5v10l-9 5-9-5V7z" /><path d="M12 22V12M3 7l9 5 9-5" /></svg>No 3D yet</span>}
      </div>
      <h3><Link to={projectTarget(p)}>{p.name}</Link></h3>
      <div><span className={"chip " + STATUS_TONE[st]} data-testid="status-chip"><span className="dotl" />{STATUS_TEXT[st]}</span> <span className="date" data-testid="card-date">{dateText(p.created_at)}</span></div>
      <div className="next">{NEXT[st]}</div>
      <div className="meta">{files.length ? files.slice(0, 2).join(", ") + (files.length > 2 ? ` + ${files.length - 2} more` : "") : "No file yet"}</div>
    </div>
  );
}

export default function SimpleHome() {
  const nav = useNavigate(); const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const { data: dash } = useQuery({ queryKey: ["dashboard"], queryFn: api.dashboard, refetchInterval: 5000 });
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState<null | { name: string; text: string; uploadId: number | null }>(null);
  const [err, setErr] = useState<PlainError | null>(null);
  const [native, setNative] = useState("");
  const [hint, setHint] = useState("auto");
  const [target, setTarget] = useState("new");
  const [all, setAll] = useState(false);

  const start = async (file: File) => {
    setErr(null); setNative("");
    const help = nativeFormatHelp(file.name);
    if (help) { setNative(help); return; }
    const isRef = /\.(png|jpe?g|webp|pdf|svg|dxf)$/i.test(file.name);
    setBusy({ name: file.name, text: "Creating the project...", uploadId: null });
    try {
      const pid = target === "new" ? (await api.createProject(file.name.replace(/\.[^.]+$/, "") || "New project")).id : Number(target);
      const up = await api.uploadProgress(pid, file, isRef ? "auto" : hint, (p) => setBusy({ name: file.name, text: `Uploading ${file.name}... ${Math.round(p)}%`, uploadId: null }));
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      if (isRef) { nav(`/projects/${pid}`); return; }
      setBusy({ name: file.name, text: "Reading the geometry...", uploadId: up.id });
      const t0 = Date.now();
      for (let i = 0; i < 900; i++) {                    // big multi-body STEP files take a minute or more; the server works in the background
        const u = await api.getUpload(up.id);
        setBusy({ name: file.name, text: `Reading the geometry... ${Math.round((Date.now() - t0) / 1000)} s`, uploadId: up.id });
        if (u.status === "AWAITING_CONFIRMATION" || u.status === "READY") { nav(`/uploads/${up.id}/confirm`); return; }
        if (u.status === "FAILED") { setErr(fromUpload(u)!); setBusy(null); return; }
        await new Promise((r) => setTimeout(r, 1000));
      }
      setErr({ lead: "Reading this file is taking too long.", code: "READ_TIMEOUT", message: "The server has not finished reading the file after 15 minutes.", hint: "Open the project from the list below to see where it stands, or try a smaller file." });
      setBusy(null);
    } catch (e) { setErr(parseError(e, "The file could not be uploaded.")); setBusy(null); }
  };
  const pick = (f?: File | null) => { if (f && !busy) start(f); };
  const projects = dash?.projects ?? [];
  const shown = all ? projects : projects.slice(0, 6);
  return (
    <div className="sm-wrap" data-testid="simple-home">
      <h1 className="sm-h1">Make production files from your CAD</h1>
      <p className="sm-sub">Drop a part. DroneCAD checks it against the rules, makes the parts list, build instructions and export files, and gives you one pack to download.</p>
      <div className={"sm-drop" + (over ? " over" : "") + (busy ? " busy" : "")} role="button" tabIndex={0} aria-label="Drop your CAD file here, or press Enter to choose a file"
        data-testid="dropzone" aria-busy={!!busy}
        onClick={() => !busy && input.current?.click()} onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && !busy) { e.preventDefault(); input.current?.click(); } }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files?.[0]); }}>
        <input ref={input} type="file" hidden aria-label="Choose a CAD file" data-testid="file-input" accept={ACCEPT} onClick={(e) => e.stopPropagation()}
          onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
        {busy ? <>
          <div className="big" role="status" aria-live="polite" data-testid="home-progress">{busy.text}</div>
          <div className="hint">{busy.name}. The project is created for you. This page moves on by itself.</div>
        </> : <>
          <div className="big">Drop your CAD file</div>
          <div className="hint">STEP, IGES, STL or OBJ. Or choose a file from your computer.</div>
          <span className="btn primary fake-btn" aria-hidden="true">Choose a file</span>
        </>}
      </div>
      {busy?.uploadId != null && <ProgressBanner t="upload" id={busy.uploadId} analysis="ingest" active />}
      {native && <div className="alert warn" role="alert" data-testid="native-help" style={{ marginTop: 10 }}>{native}</div>}
      {err && <PlainErrorBox err={err}>
        <button className="primary" onClick={() => { setErr(null); input.current?.click(); }}>Choose another file</button>
        <Link className="btn" to="/guide/troubleshooting">Help with this file</Link>
      </PlainErrorBox>}
      <details className="sm-options"><summary>Options</summary>
        <div className="row">
          <label>Part type <select value={hint} onChange={(e) => setHint(e.target.value)} aria-label="Part type">
            {HINTS.map((h) => <option key={h} value={h}>{h === "auto" ? "detect it for me" : h.replace("_", " ")}</option>)}</select></label>
          <label>Add to <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Project">
            <option value="new">a new project (named after the file)</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        </div>
        <p className="muted" style={{ fontSize: 12, margin: "8px 0 0" }}>Set these before you drop the file. You always get to check the detected part type and units on the next screen.</p>
      </details>

      <section className="sm-section" aria-labelledby="recent-h">
        <h2 id="recent-h">Your projects</h2>
        {projects.length === 0 ? <p className="muted" data-testid="no-projects">Nothing here yet. Drop a file above to start your first project.</p> : <>
          <div className="sm-cards" data-testid="recent-cards">{shown.map((p) => <Card key={p.id} p={p} />)}</div>
          {projects.length > 6 && <p><button className="sm-link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${projects.length} projects`}</button></p>}
        </>}
      </section>
      <div className="sm-links" style={{ marginTop: 24 }} data-testid="demo-small">
        <span className="muted" style={{ fontSize: 13 }}>Just looking around?</span>
        <span style={{ transform: "scale(.9)", transformOrigin: "left center" }}><DemoButton label="Try the demo project" testid="simple-demo" /></span>
      </div>
      <DemoProgress />
    </div>
  );
}
