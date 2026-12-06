import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import TechniquePicker, { isUsable, Reasons } from "../components/TechniquePicker";
import { CLASS_LABEL, techApi, VERDICT_LABEL } from "../techniquesApi";
import { parseError } from "./plain";
import { BackHome, PlainErrorBox, RuleNote, Steps } from "./shared";
import { useWho } from "./who";
import "./simple.css";

/** The person's last technique and volume on this computer. Same storage key as the full design page, so both agree. */
const LAST_KEY = "dronecad.newDesign.last";
const readLast = (): { technique_id?: string; volume?: string } => { try { return JSON.parse(localStorage.getItem(LAST_KEY) ?? "{}") ?? {}; } catch { return {}; } };
const writeLast = (v: { technique_id?: string; volume?: string }) => { try { localStorage.setItem(LAST_KEY, JSON.stringify({ ...readLast(), ...v })); } catch { /* storage blocked */ } };

/** MAKE: one button. The recommended technique (the same selection rule the full page uses: your last choice if it can be generated, else the
 *  best suitable technique that can be generated at this volume) is already chosen; 'Why this?' shows the reasons with their rule ids and
 *  'Change technique' shows the full picker. Printer, material and the other options keep the full page's defaults. */
export default function SimpleMake() {
  const uid = Number(useParams().uid);
  const nav = useNavigate();
  const who = useWho();
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid),
    refetchInterval: (q) => (["UPLOADED", "INGESTING", "PUBLISHING"].includes(q.state.data?.status ?? "") ? 800 : false) });
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const [last] = useState(readLast);
  const [vol, setVol] = useState(last.volume && Number(last.volume) > 0 ? last.volume : "1000");
  const vpm = Number(vol) > 0 ? Number(vol) : null;
  const [technique, setTechnique] = useState(""); const [method, setMethod] = useState("print"); const [picked, setPicked] = useState(false);
  const [why, setWhy] = useState<"last" | "best" | "only" | "">("");
  const [showWhy, setShowWhy] = useState(false); const [showChange, setShowChange] = useState(false);
  const { data: cat, error: catError } = useQuery({ queryKey: ["techniques", "upload", uid, vpm, up?.status], enabled: !!up,
    queryFn: () => techApi.catalogue({ volume_per_month: vpm, upload_id: up?.status === "READY" ? uid : null }) });
  useEffect(() => {
    if (!cat || picked) return;
    const usable = cat.techniques.filter(isUsable);
    const prev = last.technique_id ? usable.find((t) => t.id === last.technique_id) : undefined;
    const suitable = usable.find((t) => t.verdict !== "not_suitable");
    const t = prev ?? suitable ?? usable[0];
    if (t) { setTechnique(t.id); setMethod(t.generator_method); setWhy(prev ? "last" : suitable ? "best" : "only"); }
  }, [cat, picked, last.technique_id]);
  const sel = cat?.techniques.find((t) => t.id === technique);
  const printer = rules?.printers.find((p) => p.default) ?? rules?.printers[0];
  const material = printer?.supported_materials[0] ?? "";
  const go = useMutation({
    mutationFn: () => api.createDesign(uid, { method, technique_id: technique || null, printer_id: method === "print" ? printer?.id : null, material_id: method === "print" ? material : null,
      segments: null, infill_pct: null, quick_release: method === "print", created_by: who, fuselage_upload_id: null, wing_x_mm: null,
      ...(method === "epp_moulded" ? { volume_per_month: vpm, draft_fix: false } : {}) }),
    onSuccess: (d) => { writeLast({ technique_id: technique || undefined, volume: vol }); nav(`/designs/${d.id}`); },
  });
  if (up && ["UPLOADED", "INGESTING", "PUBLISHING"].includes(up.status)) return <div className="sm-wrap narrow"><Steps now={1} /><div className="sm-prog" role="status" aria-live="polite" data-testid="make-wait">
    <div className="line">Building the model from your confirmation...</div><div className="bar" aria-hidden="true"><i className="run" /></div><p className="muted" style={{ marginBottom: 0 }}>This takes a few seconds. This page moves on by itself.</p></div></div>;
  if (up && up.status !== "READY") return <div className="sm-wrap narrow"><BackHome />
    <div className="alert warn" role="alert">This file has not been checked yet, so nothing can be made from it. <Link to={`/uploads/${uid}/confirm`}>Check it now</Link></div></div>;
  const ready = !!sel && !!who && !go.isPending && (method !== "print" || (!!printer && !!material));
  const noGenerator = !!cat && cat.techniques.filter(isUsable).length === 0;
  return (
    <div className="sm-wrap narrow" data-testid="simple-make">
      <BackHome />
      <Steps now={2} />
      <h1 className="sm-h1">Make the production files</h1>
      <p className="sm-sub">{up?.filename}{up?.confirm ? <>, confirmed as a {String(up.confirm.part_class).replace(/_/g, " ")}</> : null}. One button makes the parts list, build instructions, checks and export files.</p>
      <div className="sm-panel" data-testid="recommended">
        <div className="sm-step">Recommended way to make it</div>
        {!cat && !catError && <p className="muted" role="status">Working out the best way to make this part...</p>}
        {catError && <PlainErrorBox err={parseError(catError, "The list of ways to make this part could not be loaded.")}><button onClick={() => location.reload()}>Try again</button></PlainErrorBox>}
        {noGenerator && <PlainErrorBox err={{ lead: "DroneCAD cannot make this kind of part automatically yet.", code: "NO_GENERATOR", message: `No technique that DroneCAD can generate fits a ${cat?.part_class ?? "part"} like this.`, hint: "Open the technique list to see what is available, or check the part type you confirmed." }}>
          <Link className="btn primary" to="/techniques">See all techniques</Link><Link className="btn" to={`/uploads/${uid}/confirm`}>Check the part type</Link></PlainErrorBox>}
        {sel && <div className="sm-tech">
          <div className="name" data-testid="tech-name">{sel.label}</div>
          <div><span className={"chip " + (sel.verdict === "recommended" ? "ok" : sel.verdict === "possible" ? "warn" : "bad")}>{VERDICT_LABEL[sel.verdict]}</span>{" "}
            <span className="muted">for {vpm ? vpm.toLocaleString() : "the default"} aircraft per month{cat?.part_class ? `, ${CLASS_LABEL[cat.part_class]?.toLowerCase() ?? cat.part_class}` : ""}</span></div>
          <div className="muted" style={{ fontSize: 13 }}>{sel.summary}</div>
          {method === "print" && printer && <div className="muted" style={{ fontSize: 13 }}>Printed on the {printer.model} in {material.toUpperCase()}, joined with quick-release pins. Change these in the full options.</div>}
          {!picked && why && <div className="muted" style={{ fontSize: 12 }} data-testid="tq-why-line">{why === "last" ? "Your last choice on this computer." : why === "best" ? "The best technique DroneCAD can generate for this part at this volume." : "No generated technique is suitable at this volume; this is the closest one."}</div>}
        </div>}
        <div className="sm-links">
          {sel && <button className="sm-link" aria-expanded={showWhy} onClick={() => setShowWhy(!showWhy)} data-testid="why-link">Why this?</button>}
          {cat && <button className="sm-link" aria-expanded={showChange} onClick={() => setShowChange(!showChange)} data-testid="change-tech-link">Change technique</button>}
          <Link className="sm-link" to={`/uploads/${uid}/design?full=1`}>All options</Link>
        </div>
        {showWhy && sel && <div style={{ marginTop: 10 }} data-testid="why-panel"><Reasons t={sel} /><p className="muted" style={{ fontSize: 12 }}>Rule <code>{sel.rule_id}</code> v{sel.rule_version}. Rule values are PLACEHOLDER until engineers release real ones.</p></div>}
        {showChange && cat && <div style={{ marginTop: 14 }} data-testid="change-panel">
          <label className="row"><b>Aircraft per month</b> <input type="number" min={1} step={100} value={vol} aria-label="Aircraft per month" style={{ width: 130 }}
            onChange={(e) => { setVol(e.target.value); writeLast({ volume: e.target.value }); setPicked(false); }} /></label>
          <p className="muted">The recommendation depends on this number.</p>
          <TechniquePicker cat={cat} value={technique} method={method} onPick={(t) => { setPicked(true); setTechnique(t.id); setMethod(t.generator_method); writeLast({ technique_id: t.id }); }} />
        </div>}
      </div>
      {go.error && <PlainErrorBox err={parseError(go.error, "The production files could not be started.")} />}
      <div className="sm-actions">
        <button className="primary sm-go huge" disabled={!ready} onClick={() => go.mutate()} data-testid="make-btn">{go.isPending ? "Starting..." : "Make production files"}</button>
        {!who && <span className="who">Nobody is signed in. Sign in first.</span>}
      </div>
      <RuleNote />
    </div>
  );
}
