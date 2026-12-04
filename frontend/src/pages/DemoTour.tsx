import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { demoApi } from "../demoApi";
import { DemoButton, DemoProgress, DemoNotice, useDemo } from "../components/DemoBuilder";
import DeleteDialog from "../components/DeleteDialog";
import { can, useMe } from "../auth";

const KEY = "dronecad.demoTour.done";
const load = (): string[] => { try { return JSON.parse(localStorage.getItem(KEY) ?? "[]"); } catch { return []; } };
const save = (v: string[]) => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* private mode: the ticks just are not remembered */ } };

export default function DemoTour() {
  const { data: st } = useDemo(); const { data: me } = useMe(); const qc = useQueryClient(); const nav = useNavigate();
  const ready = st?.state === "ready";
  const { data: tour } = useQuery({ queryKey: ["demo-tour", st?.project_id], queryFn: demoApi.tour, enabled: ready });
  const [done, setDone] = useState<string[]>([]);
  const [del, setDel] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => setDone(load()), []);
  const tick = (id: string) => { const n = done.includes(id) ? done.filter((x) => x !== id) : [...done, id]; setDone(n); save(n); };
  const reset = async () => {
    setErr("");
    if (!window.confirm("Reset the demo? The current demo goes to the Trash and a fresh one is built. Your other projects are not touched.")) return;
    try { await demoApi.reset(); qc.invalidateQueries({ queryKey: ["demo"] }); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Demo project</div><h1>Demo tour</h1>
        <p className="muted">A complete mini aircraft built with sample parts, the real generators and the real rule set, so you can see what each feature makes.</p></div></div>
      <DemoNotice />
      {!ready && <div className="card" data-testid="demo-start"><p>The demo project does not exist yet.</p><DemoButton /><DemoProgress /></div>}
      {ready && st?.project_id && <div className="row" style={{ margin: "10px 0" }}>
        <Link className="btn primary" to={`/projects/${st.project_id}`} data-testid="open-demo-project">Open the demo project</Link>
        {can(me, "generate_design") && <button onClick={reset} data-testid="reset-demo">Reset the demo</button>}
        {can(me, "trash") && <button onClick={() => setDel(true)} data-testid="delete-demo">Delete the demo project</button>}
        <span className="muted">{done.length} of {tour?.steps.length ?? "..."} steps ticked</span></div>}
      {err && <div className="alert bad" role="alert">{err}</div>}
      <DemoProgress />
      {del && st?.project_id && <DeleteDialog kind="project" id={st.project_id} name={st.name} onClose={() => setDel(false)} onDone={() => { qc.invalidateQueries({ queryKey: ["demo"] }); nav("/"); }} />}
      {tour && (
        <>
          <ol className="tour" data-testid="tour-steps" style={{ listStyle: "none", padding: 0 }}>
            {tour.steps.map((s) => (
              <li key={s.id} className="card" data-testid={`tour-step-${s.id}`} style={{ marginBottom: 12 }}>
                <div className="row between"><h3 style={{ margin: 0 }}>{s.n}. {s.title}</h3>
                  <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={done.includes(s.id)} onChange={() => tick(s.id)} aria-label={`Done: ${s.title}`} />done</label></div>
                <p style={{ margin: "6px 0" }}><b>What:</b> {s.what} <b>Why:</b> {s.why}</p>
                <p className="muted" style={{ margin: "4px 0" }}>Where: {s.where}</p>
                <ul style={{ margin: "4px 0 8px" }}>{s.explain.map((e, i) => <li key={i}>{e}</li>)}</ul>
                <div className="row" style={{ flexWrap: "wrap" }}><Link className="btn" to={s.link} data-testid={`tour-link-${s.id}`}>Show me</Link>
                  {s.rule_ids.map((r) => <span key={r} className="chip mono">{r}</span>)}</div>
              </li>))}
          </ol>
          <div className="card" data-testid="not-do"><h3 style={{ marginTop: 0 }}>What this app does NOT do</h3>
            <ul>{tour.not_done.map((t, i) => <li key={i}>{t}</li>)}</ul></div>
        </>)}
    </>
  );
}
