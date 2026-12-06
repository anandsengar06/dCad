import { Suspense, useEffect, useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import Scene from "../components/Scene";
import ProgressBanner from "../components/ProgressBanner";
import { useViewer } from "../store";
import { describePermutation, isQuarterTurnMatrix, roundMat } from "../orientation";
import { fromUpload, parseError, partWords, unitWords } from "./plain";
import { BackHome, PlainErrorBox, RuleNote, Steps } from "./shared";
import { useWho } from "./who";
import "./simple.css";

const CLASSES = ["wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component", "unknown"];
const sizeText = (e?: number[], k = 1) => (e && e.length ? e.map((v) => Math.round(v * k)).join(" x ") + " mm" : "unknown");

/** One-screen confirmation of a single part: the preview, what was detected in plain words, ONE 'Looks right' button. 'Change...' shows the
 *  fields the full page has (type, unit scale, axes, material). The same API and the same gate as the full page: the unit scale is only
 *  accepted because the person presses the button under a plain statement of it; nothing is applied before that. */
export default function SimpleConfirm() {
  const uid = Number(useParams().uid);
  const nav = useNavigate(); const qc = useQueryClient();
  const who = useWho();
  const { data: up, error } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid),
    refetchInterval: (q) => (["UPLOADED", "INGESTING", "PUBLISHING"].includes(q.state.data?.status ?? "") ? 800 : false) });
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const [change, setChange] = useState(false);
  const [cls, setCls] = useState(""); const [scale, setScale] = useState(1);
  const [orient, setOrient] = useState(true); const [material, setMaterial] = useState("");
  const [nameTyped, setNameTyped] = useState("");
  const a = up?.ingest?.analysis;
  useEffect(() => { useViewer.getState().reset(); }, [uid]);
  useEffect(() => { if (a) { setCls(up!.confirm?.part_class ?? a.part_class); setScale(up!.confirm?.unit_scale ?? a.unit_scale); } }, [a?.part_class, a?.unit_scale]); // eslint-disable-line
  const confirmedBy = who || nameTyped.trim();
  const submit = useMutation({
    mutationFn: () => api.confirm(uid, { part_class: cls, unit_scale: scale, accept_unit_scale: true, apply_orientation: orient, material_id: material || null, confirmed_by: confirmedBy, confirmed_params: {} }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["upload", uid] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); nav(`/uploads/${uid}/design`); },
  });
  if (error) return <PlainErrorBox err={parseError(error, "This file could not be opened.")}><Link className="btn primary" to="/">Back to Projects</Link></PlainErrorBox>;
  if (!up) return <p className="muted" role="status">Loading...</p>;
  if (up.ingest?.source_kind === "assembly") return <Navigate to={`/uploads/${uid}/assembly`} replace />;
  if (["UPLOADED", "INGESTING", "PUBLISHING"].includes(up.status)) return <div className="sm-wrap narrow"><Steps now={0} /><div className="sm-prog" role="status"><div className="line">Reading the geometry of {up.filename}...</div>
    <ProgressBanner t="upload" id={uid} analysis="ingest" active /></div></div>;
  if (up.status === "FAILED") return <div className="sm-wrap narrow"><BackHome /><h1 className="sm-h1">This file could not be used</h1>
    <PlainErrorBox err={fromUpload(up) ?? { lead: "This file could not be read.", code: "", message: "", hint: "" }}>
      <Link className="btn primary" to="/">Choose another file</Link><Link className="btn" to="/guide/troubleshooting">Help with this file</Link></PlainErrorBox></div>;
  if (!a) return <div className="sm-wrap narrow"><BackHome /><div className="alert warn">This file is {up.status.toLowerCase().replace("_", " ")}. It has no geometry to check. <Link to={`/projects/${up.project_id}`}>Open the project</Link></div></div>;

  const detectedScale = a.unit_scale;
  const k = scale > 0 && detectedScale > 0 ? scale / detectedScale : 1;
  const A = roundMat(a.rotation);
  const needsTurn = a.rotation.flat().some((v, i) => Math.round(v) !== (i % 4 === 0 ? 1 : 0));
  const orientText = !needsTurn ? "Already lined up with the aircraft: nose along X, right wing along Y, up along Z."
    : isQuarterTurnMatrix(A) ? `Will be turned to aircraft axes (nose along X, up along Z): ${describePermutation(A)}.` : "Will be turned to aircraft axes (nose along X, up along Z).";
  const unitNotes = a.notes.filter((n) => /unit|metre|inch|scale/i.test(n));
  const heads = [...up.ingest!.warnings, ...a.flags, ...a.notes.filter((n) => !/unit|metre|inch|scale/i.test(n))];
  const p = a.params;
  const sizeBits = [p.semispan_mm && `half-span ${Math.round(p.semispan_mm * k)} mm`, p.root_chord_mm && `root chord ${Math.round(p.root_chord_mm * k)} mm`, p.length_mm && `length ${Math.round(p.length_mm * k)} mm`].filter(Boolean);
  const ready = !!cls && scale > 0 && !!confirmedBy && !submit.isPending;
  const reconfirm = up.status === "READY";
  return (
    <div className="sm-wrap" data-testid="simple-confirm">
      <BackHome />
      <Steps now={1} />
      <h1 className="sm-h1">{reconfirm ? "Check again" : "Does this look right?"}</h1>
      <p className="sm-sub">{up.filename}. Nothing is used until you press the button. Your original file is kept exactly as it is.</p>
      {up.ingest!.changes.some((c) => c.requires_confirmation) && <div className="alert warn">Some automatic repairs are larger than the usual tolerance. They are listed below; use Change... if you want to look at them in detail.</div>}
      <div className="sm-preview" data-testid="confirm-preview" aria-label="3D preview of the uploaded part">
        <Suspense fallback={<p style={{ padding: 16 }} className="muted">Loading preview...</p>}><Scene url={api.glbUrl(uid, "preview")} classes={{}} /></Suspense>
      </div>
      <div className="sm-panel" data-testid="detected">
        <h2>What we found</h2>
        <dl className="sm-facts">
          <dt>Part</dt><dd data-testid="det-class">A <b>{partWords(cls || a.part_class)}</b>{cls === a.part_class && <small> ({a.confidence} confidence)</small>}{cls !== a.part_class && <small> (you changed it from {partWords(a.part_class)})</small>}</dd>
          <dt>Size</dt><dd data-testid="det-size">{sizeBits.length ? sizeBits.join(", ") : sizeText(p.extents_mm, k)} <small>(overall {sizeText(p.extents_mm, k)})</small></dd>
          <dt>Units</dt><dd data-testid="det-units">The file is in <b>{unitWords(scale)}</b>, so every number is multiplied by <b>{scale}</b> to get millimetres.
            {a.unit_needs_confirmation && <> <span className="chip warn">please check</span></>}
            {unitNotes.map((n, i) => <div key={i}><small>{n}</small></div>)}</dd>
          <dt>Orientation</dt><dd data-testid="det-orient">{orient ? orientText : "Kept exactly as it is in your file."}</dd>
          <dt>Repairs</dt><dd>{up.ingest!.changes.length === 0 ? "None needed." : <ul style={{ margin: 0, paddingLeft: 18 }}>{up.ingest!.changes.map((c, i) => <li key={i}>{c.detail}{c.requires_confirmation ? " (larger than the usual tolerance)" : ""}</li>)}</ul>}</dd>
        </dl>
        {heads.length > 0 && <div style={{ marginTop: 14 }} data-testid="det-warnings">{heads.map((w, i) => <div key={i} className="alert warn">{w}</div>)}</div>}
      </div>
      {change && <div className="sm-panel" data-testid="change-panel">
        <h2>Change...</h2>
        <div className="row" style={{ flexWrap: "wrap", gap: 16 }}>
          <label>Part type <select value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Part type">{CLASSES.map((c) => <option key={c} value={c}>{partWords(c)}</option>)}</select></label>
          <label>Unit scale to millimetres <input type="number" step="any" min="0" value={scale} onChange={(e) => setScale(Number(e.target.value))} aria-label="Unit scale" style={{ width: 110 }} /></label>
          <label>Material for the mass estimate <select value={material} onChange={(e) => setMaterial(e.target.value)} aria-label="Material">
            <option value="">none (mass stays unknown)</option>{rules?.materials.map((m) => <option key={m.id} value={m.id}>{m.id} - {m.density_kg_m3} kg/m3</option>)}</select></label>
        </div>
        <p><label><input type="checkbox" checked={orient} onChange={(e) => setOrient(e.target.checked)} /> Turn the part to aircraft axes (nose along X, right wing along Y, up along Z)</label></p>
        {!who && <p><label>Your name <input value={nameTyped} onChange={(e) => setNameTyped(e.target.value)} aria-label="Your name" /></label></p>}
        <p className="muted" style={{ fontSize: 13, margin: 0 }}>The full checking page also lets you correct each detected number and turn the part in 3D: <Link to={`/uploads/${uid}/confirm?full=1`}>open all confirm options</Link>.</p>
      </div>}
      {submit.error && <PlainErrorBox err={parseError(submit.error, "Your confirmation could not be saved.")} />}
      <div className="sm-actions">
        <button className="primary sm-go" disabled={!ready} onClick={() => submit.mutate()} data-testid="looks-right">{submit.isPending ? "Saving..." : "Looks right"}</button>
        <button className="sm-link" aria-expanded={change} onClick={() => setChange(!change)} data-testid="change-link">{change ? "Hide changes" : "Change..."}</button>
        {who ? <span className="who">Recorded as confirmed by {who}</span> : !change && <span className="who">Open Change... and enter your name first.</span>}
      </div>
      <RuleNote />
    </div>
  );
}
