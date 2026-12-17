import { Component, ReactNode, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Design, Upload, allFindings } from "../api";
import { authApi } from "../auth";
import Scene from "../components/Scene";
import ViewControls from "../components/ViewControls";
import OrientationPanel from "../components/OrientationPanel";
import NextSteps from "../components/NextSteps";
import ProgressBanner, { useProgress } from "../components/ProgressBanner";
import { percentLabel } from "../progressApi";
import ReleasePanel from "../components/ReleasePanel";
import MouldPackCard from "../components/MouldPackCard";
import DownloadPackage from "../components/DownloadPackage";
import TechniquePicker, { Reasons } from "../components/TechniquePicker";
import { CLASS_LABEL, VERDICT_LABEL } from "../techniquesApi";
import { RenderMode, useViewer, ViewName } from "../store";
import { BodySkipProvider } from "../skip/BodySkip";
import { workinstApi } from "../workinstApi";
import { productionApi } from "../productionApi";
import { ALL } from "../previews/service";
import { describePermutation, isQuarterTurnMatrix, roundMat } from "../orientation";
import { designVerdict, fromDesign, fromUpload, parseError, partWords, releaseLine, type PlainError, unitWords } from "./plain";
import { groupFindings, partLevels, type IssueGroup } from "./issues";
import { usePack } from "./pack";
import { useRecommend, writeLast } from "./useRecommend";
import { QuantityAssembly, QuantityInput, QuantitySentence, useProjectQuantity } from "./Quantity";
import { overrideWords } from "./qtyWords";
import { useWho } from "./who";
import PartsPanel, { Row } from "./PartsPanel";
import Issues from "./IssuesPanel";
import { FixBanner, FixSheet, useFixes } from "./FixIt";
import { PlainErrorBox, RULE_NOTE } from "./shared";
import { MakePlanCard, MakeStatusList } from "./AssemblyMake";
import { diffWords } from "./revWords";
import "./remember.css";
import "./simple.css";
import "./workspace.css";

const ACTIVE = new Set(["QUEUED", "GENERATING"]);
const READING = ["UPLOADED", "INGESTING", "PUBLISHING"];
const CLASSES = ["wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component", "unknown"];
const VIEWS: [ViewName, string][] = [["iso", "3D"], ["front", "Front"], ["top", "Top"], ["right", "Side"]];
const MODES: [RenderMode, string][] = [["shaded", "Shaded"], ["edges", "Edges"]];
const METHOD: Record<string, string> = { assembly: "Whole airframe (one Make)", print: "3D printed", composite: "Composite", foam_plastic: "Foam core and plywood", epp_moulded: "EPP foam, moulded", hybrid: "Hybrid", metal: "Machined metal" };
const KIND: Record<string, string> = { print_segment: "Printed", spar_tube: "Bought", dowel_pin: "Bought", fastener: "Bought", component: "Bought", spar_sleeve: "Bought", skin: "Laminate", spar_cap: "Laminate", spar_web: "Laminate", rib: "Laminate",
  foam_core: "Foam", foam_shell: "EPP moulded", control_surface: "EPP moulded", root_fitting: "Plastic", hatch_cover: "Plastic" };
const TINT = { FAIL: "#e5534b", WARN: "#f0a020", OK: "#35b37e" };
const g = (v: number | null | undefined) => (v == null ? "-" : v >= 1000 ? `${(v / 1000).toFixed(2)} kg` : `${v.toFixed(1)} g`);
const sizeText = (e?: number[], k = 1) => (e && e.length ? e.map((v) => Math.round(v * k)).join(" x ") + " mm" : "unknown");
const full = (did: number, tab?: string) => `/designs/${did}?full=1${tab ? "&tab=" + tab : ""}`;

/** The Simple workspace: ONE screen for Check, Make and Result. The 3D view stays in the middle the whole time, the parts (with thumbnails) are
 *  on the left, the one next action is on the right, and the status bar says what the checks are and are not. The address changes with the
 *  state (/uploads/N/confirm, /designs/N) so every deep link and the back button keep working. */
export default function Workspace() {
  const { uid: uidParam, did: didParam } = useParams();
  const loc = useLocation();
  const did = didParam ? Number(didParam) : null;
  const { data: design, error: designError } = useQuery({ queryKey: ["design", did], enabled: did !== null, queryFn: () => api.design(did!),
    refetchInterval: (q) => (ACTIVE.has(q.state.data?.status ?? "") ? 1500 : false) });
  const uid = did !== null ? design?.upload_id ?? null : Number(uidParam);
  const { data: up, error: upError } = useQuery({ queryKey: ["upload", uid], enabled: uid !== null, queryFn: () => api.getUpload(uid!),
    refetchInterval: (q) => (READING.includes(q.state.data?.status ?? "") ? 800 : false) });
  const isAsm = up?.ingest?.source_kind === "assembly";
  const wantConfirm = did === null && loc.pathname.endsWith("/confirm");
  if (designError || upError) {
    const e = (designError ?? upError) as Error;
    return <div className="sm-wrap narrow"><PlainErrorBox err={parseError(e, did !== null ? "This design could not be opened." : "This file could not be opened.")}><Link className="btn primary" to="/">Back to Projects</Link></PlainErrorBox></div>;
  }
  if (did === null && up && isAsm && up.status === "AWAITING_CONFIRMATION") return <Navigate to={`/uploads/${up.id}/assembly`} replace />;
  const inner = <WorkspaceInner key={did ?? `u${uid}`} uid={uid} did={did} up={up} design={design} wantConfirm={wantConfirm} />;
  return isAsm && up!.status === "READY" && did === null ? <BodySkipProvider uid={up!.id}>{inner}</BodySkipProvider> : inner;
}

function WorkspaceInner({ uid, did, up, design, wantConfirm }: { uid: number | null; did: number | null; up: Upload | undefined; design: Design | undefined; wantConfirm: boolean }) {
  const nav = useNavigate(); const qc = useQueryClient();
  const who = useWho();
  const { selected, select, mode, setMode, setView, reset } = useViewer();
  const [tools, setTools] = useState(false);
  const [focus, setFocus] = useState<IssueGroup | null>(null);
  const [showProblems, setShowProblems] = useState(false);
  const failFix = useFixes(did, design?.status === "FAILED" && design?.error?.code === "SEGMENTS_DO_NOT_FIT").data;   // a failed version a parameter can fix
  const [failSheet, setFailSheet] = useState(false);      // red / amber / green part colours: only while something is selected, or when this is switched on
  useEffect(() => { reset(); }, [uid, did]); // eslint-disable-line
  useEffect(() => { if (focus && selected !== focus.part_no) setFocus(null); }, [selected]); // eslint-disable-line

  const a = up?.ingest?.analysis;
  const isAsm = up?.ingest?.source_kind === "assembly";
  const dActive = !!design && ACTIVE.has(design.status);
  const dReady = design?.status === "READY";
  const upReady = up?.status === "READY";
  // ---- confirmation fields (single part)
  const [cls, setCls] = useState(""); const [scale, setScale] = useState(1);
  const [orient, setOrient] = useState(true); const [material, setMaterial] = useState(""); const [nameTyped, setNameTyped] = useState("");
  const [change, setChange] = useState(false); const [askScale, setAskScale] = useState(false);
  useEffect(() => { if (a && up) { setCls(up.confirm?.part_class ?? a.part_class); setScale(up.confirm?.unit_scale ?? a.unit_scale); } }, [a?.part_class, a?.unit_scale]); // eslint-disable-line
  const confirmedBy = who || nameTyped.trim();
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const { data: dash } = useQuery({ queryKey: ["dashboard"], queryFn: api.dashboard });

  const confirming = !!up && !design && !!a && (up.status === "AWAITING_CONFIRMATION" || (wantConfirm && upReady));
  const making = !!up && !design && upReady && !confirming;
  const recClass = confirming ? cls || a?.part_class || null : up?.confirm?.part_class ?? a?.part_class ?? null;
  const pq = useProjectQuantity(up && !design ? up.project_id : null, recClass);      // project monthly quantity (docs/MONTHLY_QUANTITY.md)
  const rec = useRecommend(up && !design ? up.id : null, !!upReady && !confirming, recClass, { units: pq.units, rec: pq.rec, loading: pq.loading });
  const [showWhy, setShowWhy] = useState(false); const [showChange, setShowChange] = useState(false);
  // ---- remember decisions across revisions (single part): the earlier revision's answers, used only when the person confirms them
  const { data: rm } = useQuery({ queryKey: ["revision-match", uid, null], queryFn: () => api.revisionMatch(uid!), retry: false,
    enabled: !!up && !isAsm && up.status === "AWAITING_CONFIRMATION" && !design });
  const rmBody = rm?.source && rm.can_confirm ? rm.bodies[0] : undefined;
  const rmSame = !!rmBody && rmBody.status === "same" && rm!.units?.status === "same" && rm!.orientation?.status === "same";
  const ear = rmBody?.earlier;
  useEffect(() => { if (rmSame && ear) { setCls(ear.part_class ?? ""); setScale(ear.unit_scale ?? 1); setOrient(!!ear.apply_orientation); setMaterial(ear.material_id ?? ""); } }, [rm?.match_hash]); // eslint-disable-line
  const asCarried = rmSame && !!ear && cls === ear.part_class && scale === ear.unit_scale && orient === !!ear.apply_orientation && (material || null) === (ear.material_id ?? null);
  const startCarry = async () => {
    if (!up || !rm?.source || !rm.match_hash) return;
    setRunErr(null); setRun("confirm"); created.current = false;
    try {
      await api.revisionConfirm(up.id, { confirmed_by: confirmedBy, source_upload_id: rm.source.upload_id, match_hash: rm.match_hash });
      qc.invalidateQueries({ queryKey: ["upload", up.id] }); qc.invalidateQueries({ queryKey: ["dashboard"] });
      setRun("build");
    } catch (e) { setRunErr(parseError(e, "The carried-over answers could not be saved.")); setRun(null); }
  };

  // ---- "Looks right, make it": confirm, wait for the model, start the recommended technique
  const [run, setRun] = useState<null | "confirm" | "build" | "start">(null);
  const [runErr, setRunErr] = useState<PlainError | null>(null);
  const created = useRef(false);
  const startConfirm = async () => {
    if (!up || !a) return;
    setRunErr(null); setAskScale(false); setRun("confirm"); created.current = false;
    try {
      await api.confirm(up.id, { part_class: cls, unit_scale: scale, accept_unit_scale: true, apply_orientation: orient, material_id: material || null, confirmed_by: confirmedBy, confirmed_params: {} });
      qc.invalidateQueries({ queryKey: ["upload", up.id] }); qc.invalidateQueries({ queryKey: ["dashboard"] });
      setRun("build");
    } catch (e) { setRunErr(parseError(e, "Your confirmation could not be saved.")); setRun(null); }
  };
  const startDesign = (from: "button" | "auto") => {
    if (!up) return;
    created.current = true; setRunErr(null); if (from === "button") setRun("start");
    api.createDesign(up.id, rec.body(who)).then((d) => { writeLast({ technique_id: rec.technique || undefined, volume: rec.vol }); qc.invalidateQueries({ queryKey: ["dashboard"] }); nav(`/designs/${d.id}`, { replace: true }); })
      .catch((e) => { created.current = false; setRunErr(parseError(e, "The production files could not be started.")); setRun(null); });
  };
  useEffect(() => {
    if (run !== "build" || !up || created.current) return;
    if (up.status === "FAILED") { setRunErr(fromUpload(up)); setRun(null); return; }
    if (up.status === "READY" && rec.sel && rec.ok && rec.fresh) startDesign("auto");
  }, [run, up?.status, rec.sel, rec.ok, rec.fresh]); // eslint-disable-line
  useEffect(() => { if (askScale) document.querySelector('[data-testid="scale-ask"]')?.scrollIntoView({ block: "nearest" }); }, [askScale]);
  const onLooksRight = () => {
    if (a && Math.abs(scale - a.unit_scale) > 1e-9 && !askScale) { setAskScale(true); return; }   // a changed unit scale needs a second, plain confirmation
    startConfirm();
  };

  // ---- what the 3D view and the parts panel show
  const rel = useQuery({ queryKey: ["release", did], queryFn: () => authApi.release(did!), enabled: dReady }).data;
  const { data: proj } = useQuery({ queryKey: ["project", design?.project_id], queryFn: () => api.project(design!.project_id), enabled: !!design });
  const pack = usePack(did ?? 0, dReady);
  const partsQ = useQuery({ queryKey: ["parts", uid], queryFn: () => api.parts(uid!), enabled: !!upReady && !dReady });
  const dparts = design?.parts ?? [];
  const finds = design ? allFindings(design) : [];   // design checks + balance (CG): the same set the release gate blocks on
  const nameOf = (p: string) => { const d = dparts.find((x) => x.part_no === p); return d ? d.label ?? d.name : p; };
  const groups = useMemo(() => (dReady ? groupFindings(finds, nameOf) : []), [design]); // eslint-disable-line
  const levels = useMemo(() => partLevels(groups), [groups]);
  const passed = finds.filter((f) => f.status === "PASS").length;
  const modelUrl = dReady ? api.designGlbUrl(did!) + `?v=${design!.ruleset_id}`
    : up ? api.glbUrl(up.id, up.status === "READY" ? `${up.ruleset_id}-${(up.confirm as any)?.orientation_applied?.rev ?? 0}` : "preview") : "";   // while the confirmed model is built the file already on screen stays
  const classes = useMemo(() => dReady ? Object.fromEntries(dparts.map((p) => [p.part_no, p.kind])) : Object.fromEntries((partsQ.data?.parts ?? []).map((p) => [p.part_no, p.part_class])), [design, partsQ.data]); // eslint-disable-line
  const tintOn = dReady && (showProblems || !!focus || selected !== null);
  const tint = useMemo(() => tintOn ? Object.fromEntries(dparts.map((p) => [p.part_no, TINT[levels[p.part_no] ?? "OK"]])) : undefined, [design, levels, tintOn]); // eslint-disable-line
  const rows: Row[] = useMemo(() => {
    if (dReady) return [...dparts].sort((x, y) => (x.item ?? "").localeCompare(y.item ?? "", undefined, { numeric: true })).map((p) => ({ partNo: p.part_no, title: p.label ?? p.name, qty: p.qty, cls: p.kind,
      sub: `${KIND[p.kind] ?? p.kind} · ${p.material_id.toUpperCase()}`, massG: p.mass_g, level: levels[p.part_no] ?? "OK", bboxMm: p.bbox_mm }));
    if (partsQ.data && upReady) return partsQ.data.parts.map((p) => ({ partNo: p.part_no, title: p.name, cls: p.part_class, sub: `${partWords(p.part_class)}${p.material_id ? " · " + p.material_id.toUpperCase() : ""}`, massG: p.mass.mass_g, bboxMm: p.bbox_mm }));
    if (up && a) return [{ partNo: ALL, title: up.filename.replace(/\.[^.]+$/, ""), cls: cls || a.part_class, sub: `${partWords(cls || a.part_class)} · ${sizeText(a.params.extents_mm, scale > 0 && a.unit_scale > 0 ? scale / a.unit_scale : 1)}`, massG: null }];
    return [];
  }, [design, partsQ.data, up, cls, scale, levels]); // eslint-disable-line
  const totalMass = dReady ? (design!.summary?.panel_mass_kg ?? null) !== null ? design!.summary!.panel_mass_kg * 1000 : null : rows.length && rows.every((r) => r.massG !== null) ? rows.reduce((s, r) => s + (r.massG ?? 0), 0) : null;
  const partCount = dReady ? design!.summary?.parts_count ?? dparts.length : rows.length;
  const ph = (rules?.placeholder_files.length ?? 0) > 0;

  // ---- states without a model yet
  const detail = (() => {
    if (!up && !design) return <p className="muted" role="status">Loading...</p>;
    if (up?.status === "FAILED" && !design) return (
      <div data-testid="ws-failed"><h1 className="ws-h">This file could not be used</h1>
        <PlainErrorBox err={fromUpload(up) ?? { lead: "This file could not be read.", code: "", message: "", hint: "" }}>
          <Link className="btn primary" to="/">Choose another file</Link><Link className="btn" to="/guide/troubleshooting">Help with this file</Link></PlainErrorBox></div>);
    if (up && READING.includes(up.status) && !design && !run) return (
      <div data-testid="ws-reading"><h1 className="ws-h">Reading your file</h1>
        <div className="sm-prog" role="status"><div className="line">Reading the geometry of {up.filename}...</div><ProgressBanner t="upload" id={up.id} analysis="ingest" active /></div></div>);
    if (design && dActive) return <MakingCard d={design} />;
    if (design?.status === "FAILED") {
      const e = fromDesign(design) ?? { lead: "The production files could not be made.", code: "", message: "", hint: "" };
      return (
        <div data-testid="simple-failed">
          <div className="sm-status bad"><span className="word">Can't be made</span><span className="why">Nothing was released and your CAD file is unchanged.</span></div>
          <PlainErrorBox err={e}>
            {failFix && failFix.fixes.length > 0 && <button className="primary" data-testid="fix-it" data-fix={failFix.fixes[0].fix_id} onClick={() => setFailSheet(true)}>Fix it: {failFix.fixes[0].title.toLowerCase()}</button>}
            <Link className={"btn" + (failFix?.fixes.length ? "" : " primary")} to={`/uploads/${design.upload_id}/${design.method === "assembly" ? "assembly" : "design"}`} data-testid="fix-btn">Try again another way</Link>
            <Link className="btn" to={`/uploads/${design.upload_id}/confirm`}>Check the part again</Link>
            <Link className="btn" to={full(design.id)}>Technical details</Link>
          </PlainErrorBox>
          {failSheet && failFix && <FixSheet view={failFix} ids={failFix.fixes.map((f) => f.fix_id)} onClose={() => setFailSheet(false)} />}
        </div>);
    }
    if (run) return <RunCard step={run} />;
    if (dReady && design) return <ResultCard d={design} proj={proj} rel={rel} pack={pack} groups={groups} passed={passed} partName={nameOf} active={focus?.key ?? null} onPick={(gp) => { select(gp.part_no); setFocus(gp); }} />;
    if (confirming && up && a) return confirmCard();
    if (making && up) return isAsm ? assemblyCard() : makeCard();
    return <p className="muted" role="status">Loading...</p>;
  })();

  // ---- cards that need this component's state (they are plain functions so they close over it)
  function techLine() {
    const s = rec.sel;
    if (rec.catError) return <PlainErrorBox err={parseError(rec.catError, "The list of ways to make this part could not be loaded.")}><button onClick={() => rec.refetch()}>Try again</button></PlainErrorBox>;
    if (rec.noGenerator) return <PlainErrorBox err={{ lead: "DroneCAD cannot make this kind of part automatically yet.", code: "NO_GENERATOR", message: `No technique that DroneCAD can generate fits a ${rec.cat?.part_class ?? "part"} like this.`, hint: "Open the technique list to see what is available, or check the part type you confirmed." }}>
      <Link className="btn primary" to="/techniques">See all techniques</Link></PlainErrorBox>;
    if (!s) return <div className="ws-tech">{qtyInput()}<p className="muted" role="status">Working out the best way to make it...</p></div>;
    const qr = pq.units ? pq.rec : null;
    return (
      <div className="ws-tech" data-testid="tech-line">
        {qtyInput()}
        {qr && <QuantitySentence rec={qr} placeholder={pq.placeholder} chosenNote={overrideWords(qr, s.id, s.label)} />}
        {pq.units && !qr && pq.recError ? <PlainErrorBox err={parseError(pq.recError, "No process could be recommended for this quantity.")} /> : null}
        <span data-testid="tech-name">Made as: <b>{s.label}</b> for {rec.vpm ? rec.vpm.toLocaleString() : "the default"}/month</span>
        <button className="sm-link" aria-expanded={showWhy} onClick={() => setShowWhy(!showWhy)} data-testid="why-link">Why this way?</button>
        <button className="sm-link" aria-expanded={showChange} onClick={() => setShowChange(!showChange)} data-testid="change-tech-link">Make it another way</button>
        {showWhy && <div className="ws-sub" data-testid="why-panel"><span className={"chip " + (s.verdict === "recommended" ? "ok" : s.verdict === "possible" ? "warn" : "bad")}>{VERDICT_LABEL[s.verdict]}</span>{" "}
          <span className="muted">for {CLASS_LABEL[rec.cat?.part_class ?? ""]?.toLowerCase() ?? rec.cat?.part_class}</span><div className="muted" style={{ fontSize: 13 }}>{s.summary}</div>
          <Reasons t={s} />
          {qr && qr.tooling.length > 0 && <ul className="qty-tooling" data-testid="qty-tooling">{qr.tooling.map((t) => <li key={t.process}>
            {qr.technique.label} tooling ({t.process.replace(/_/g, " ")}, <code>{t.rule_id}</code>): {t.tooling_cost_min_eur.toLocaleString()}-{t.tooling_cost_max_eur.toLocaleString()} EUR, about {t.tooling_lead_time_weeks} weeks to make
            {t.tool_life_months_at_quantity !== null ? `, lasts about ${t.tool_life_months_at_quantity.toLocaleString()} months at ${qr.units_per_month.toLocaleString()} a month` : ""}.</li>)}</ul>}
          <p className="muted" style={{ fontSize: 12 }}>From rule <code>{s.rule_id}</code> v{s.rule_version}{qr ? <> and <code>{qr.band.rule_id}</code></> : null}. Rule values are PLACEHOLDER until engineers release real ones.</p></div>}
        {showChange && rec.cat && <div className="ws-sub" data-testid="change-tech-panel">
          {pq.units ? <p className="muted" style={{ fontSize: 13, margin: "0 0 6px" }}>Listed for the project's {pq.units.toLocaleString()} a month. A way other than the recommended one is kept and recorded with your name.</p>
            : <label className="row"><b>Aircraft per month</b> <input type="number" min={1} step={100} value={rec.vol} aria-label="Aircraft per month" style={{ width: 120 }} onChange={(e) => rec.setVol(e.target.value)} /></label>}
          <TechniquePicker cat={rec.cat} value={rec.technique} method={rec.method} onPick={(t) => rec.pick(t.id, t.generator_method)} /></div>}
      </div>);
  }
  function qtyInput() {
    return up ? <QuantityInput pid={up.project_id} view={pq.view} who={who} /> : null;
  }
  function confirmCard() {
    const detectedScale = a!.unit_scale;
    const k = scale > 0 && detectedScale > 0 ? scale / detectedScale : 1;
    const A = roundMat(a!.rotation);
    const needsTurn = a!.rotation.flat().some((v, i) => Math.round(v) !== (i % 4 === 0 ? 1 : 0));
    const orientText = !needsTurn ? "Already lined up with the aircraft." : "We will turn it to line up with the aircraft.";
    const unitNotes = a!.notes.filter((n) => /unit|metre|inch|scale/i.test(n));
    const heads = [...up!.ingest!.warnings, ...a!.flags, ...a!.notes.filter((n) => !/unit|metre|inch|scale/i.test(n))];
    const p = a!.params;
    const sizeBits = [p.semispan_mm && `half-span ${Math.round(p.semispan_mm * k)} mm`, p.root_chord_mm && `root chord ${Math.round(p.root_chord_mm * k)} mm`, p.length_mm && `length ${Math.round(p.length_mm * k)} mm`].filter(Boolean);
    const ready = !!cls && scale > 0 && !!confirmedBy && rec.ok;
    return (
      <div data-testid="simple-confirm">
        <h1 className="ws-h">{upReady ? "Check again" : "Does this look right?"}</h1>
        <p className="muted" style={{ margin: "0 0 10px", fontSize: 13 }}>Nothing is used until you press the button. Your file is never changed.</p>
        {rmBody && (rmSame ? <div className="sm-note rm-carried" data-testid="remember-single">
            <b>Same part as revision {rm!.source!.rev}</b> ({rm!.source!.filename}). The part type, units, orientation and material are carried over and marked
            “same as rev {rm!.source!.rev}”. Press the button once to confirm them.</div>
          : <div className="alert warn" data-testid="remember-single-changed"><b>Changed since revision {rm!.source!.rev}</b> ({rm!.source!.filename}): {rmBody.diffs.map(diffWords).join(", ") || "please check"}.
            Nothing is carried over: check the answers below.</div>)}
        {up!.ingest!.changes.some((c) => c.requires_confirmation) && <div className="alert warn">Some automatic repairs are larger than usual. They are listed below.</div>}
        <dl className="sm-facts ws-facts" data-testid="detected">
          <dt>Part</dt><dd data-testid="det-class">A <b>{partWords(cls || a!.part_class)}</b>{asCarried && <> <span className="chip ok" data-testid="same-chip-class">same as rev {rm!.source!.rev}</span></>}{cls === a!.part_class ? (a!.confidence === "high" ? null : <> <span className="chip warn">please check this</span></>) : <small> (you changed it from {partWords(a!.part_class)})</small>}</dd>
          <dt>Size</dt><dd data-testid="det-size">{sizeBits.length ? sizeBits.join(", ") : sizeText(p.extents_mm, k)}</dd>
          <dt>Units</dt><dd data-testid="det-units" title={`x ${scale} to millimetres`}>In <b>{unitWords(scale)}</b>.{asCarried && <> <span className="chip ok" data-testid="same-chip-units">same as rev {rm!.source!.rev}</span></>}{a!.unit_needs_confirmation && <> <span className="chip warn">please check this</span></>}{unitNotes.map((n, i) => <div key={i}><small>{n}</small></div>)}</dd>
          <dt>Orientation</dt><dd data-testid="det-orient" title={isQuarterTurnMatrix(A) && needsTurn ? describePermutation(A) : undefined}>{orient ? orientText : "Kept exactly as it is in your file."}{asCarried && <> <span className="chip ok" data-testid="same-chip-orient">same as rev {rm!.source!.rev}</span></>}</dd>
          {asCarried && <><dt>Material</dt><dd data-testid="det-material">{material ? material.toUpperCase() : "none yet"} <span className="chip ok">same as rev {rm!.source!.rev}</span></dd></>}
          {up!.ingest!.changes.length > 0 && <><dt>Repairs</dt><dd><ul style={{ margin: 0, paddingLeft: 18 }}>{up!.ingest!.changes.map((c, i) => <li key={i}>{c.detail}{c.requires_confirmation ? " (larger than the usual tolerance)" : ""}</li>)}</ul></dd></>}
        </dl>
        {heads.length > 0 && <details className="sm-more" data-testid="det-warnings"><summary>Notes from the file ({heads.length})</summary>{heads.map((w, i) => <div key={i} className="alert warn">{w}</div>)}</details>}
        {askScale && <div className="alert warn" role="alertdialog" aria-label="Confirm the unit scale" data-testid="scale-ask">
          <b>You changed the units to {unitWords(scale)} (x {scale} to millimetres). Is that right?</b>
          <div className="actions"><button className="primary" onClick={startConfirm} data-testid="scale-yes">Yes, that is right: make it</button>
            <button onClick={() => setAskScale(false)} data-testid="scale-no">No, go back</button></div></div>}
        {runErr && <PlainErrorBox err={runErr} />}
        <div className="ws-go">
          {asCarried ? <button className="primary sm-go huge" disabled={!ready} onClick={startCarry} data-testid="remember-confirm">Confirm all carried over, make it</button>
            : <button className="primary sm-go huge" disabled={!ready || askScale} onClick={onLooksRight} data-testid="looks-right">Looks right, make it</button>}
          <button className="sm-link" aria-expanded={change} onClick={() => setChange(!change)} data-testid="change-link">{change ? "Hide changes" : "Something wrong? Change it"}</button>
        </div>
        {techLine()}
        <p className="who">{who ? `Recorded as confirmed by ${who}.` : "Open \"Something wrong?\" and enter your name first."}</p>
        {change && <div className="ws-sub ws-change" data-testid="change-panel">
          <label>Part type <select value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Part type">{CLASSES.map((c) => <option key={c} value={c}>{partWords(c)}</option>)}</select></label>
          <label>Units: millimetres per file unit <input type="number" step="any" min="0" value={scale} onChange={(e) => { setScale(Number(e.target.value)); setAskScale(false); }} aria-label="Unit scale" style={{ width: 110 }} /></label>
          <label>Material (for the mass estimate) <select value={material} onChange={(e) => setMaterial(e.target.value)} aria-label="Material">
            <option value="">none yet (mass stays unknown)</option>{rules?.materials.map((m) => <option key={m.id} value={m.id}>{m.id} - {m.density_kg_m3} kg/m3</option>)}</select></label>
          <label className="chk"><input type="checkbox" checked={orient} onChange={(e) => setOrient(e.target.checked)} /> Turn the part to line up with the aircraft (nose forward, up is up)</label>
          {!who && <label>Your name <input value={nameTyped} onChange={(e) => setNameTyped(e.target.value)} aria-label="Your name" /></label>}
          <p className="muted" style={{ fontSize: 13, margin: 0 }}>Every detail: <Link to={`/uploads/${up!.id}/confirm?full=1`}>open the full check page</Link>.</p>
        </div>}
      </div>);
  }
  function makeCard() {
    return (
      <div data-testid="simple-make">
        <h1 className="ws-h">Ready to make</h1>
        <p className="muted" style={{ margin: "0 0 10px", fontSize: 13 }}>{up!.filename}{up!.confirm ? <>, confirmed as a {String(up!.confirm.part_class).replace(/_/g, " ")}</> : null}. One button makes everything.</p>
        {runErr && <PlainErrorBox err={runErr} />}
        <div className="ws-go"><button className="primary sm-go huge" disabled={!rec.ok || !who} onClick={() => startDesign("button")} data-testid="make-btn">Make the production pack</button>
          <Link className="sm-link" to={`/uploads/${up!.id}/confirm`}>Check the part again</Link></div>
        {techLine()}
        {!who && <p className="who">Nobody is signed in. Sign in first.</p>}
        {rec.method === "print" && rec.printer && rec.sel && <p className="muted" style={{ fontSize: 12 }}>Printed on the {rec.printer.model} in {rec.material.toUpperCase()}, joined with quick-release pins. Change these in <Link to={`/uploads/${up!.id}/design?full=1`}>all options</Link>.</p>}
      </div>);
  }

  /** An imported multi-body file: one Make for the whole airframe. Each body gets a proposed process (built by DroneCAD, made as drawn, or
   *  bought); the person changes what is wrong and presses one button for one production pack. */
  function assemblyCard() {
    const tm = totalMass;
    return (
      <div data-testid="simple-assembly-summary">
        <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>{rows.length} parts from {up!.filename}, confirmed by {(up!.confirm as any)?.confirmed_by ?? "someone"}. {tm === null ? "Some parts have no material yet, so the mass is not complete." : `Total mass about ${g(tm)}.`}</p>
        <QuantityAssembly pid={up!.project_id} who={who} />
        <MakePlanCard uid={up!.id} who={who} onStarted={(id) => { qc.invalidateQueries({ queryKey: ["dashboard"] }); nav(`/designs/${id}`, { replace: true }); }} />
        <p className="muted" style={{ fontSize: 13 }}>Click a part to see it in 3D. <b>Leave out of the build</b> removes a body from mass and plans (you can include it again). <b>Hide in view</b> only changes the screen.</p>
        <details className="sm-more" data-testid="more"><summary>More</summary><div className="sm-links">
          <DownloadPackage url={productionApi.exportUrl("upload", up!.id, {}, "md")} label="Production plan only (.md)" className="btn sm" />
          <DownloadPackage url={workinstApi.exportUrl("upload", up!.id, undefined, "md")} label="Work instructions (.md)" className="btn sm" />
          <Link className="btn sm" to={`/uploads/${up!.id}/production`}>Production plan page</Link>
          <Link className="btn sm" to={`/uploads/${up!.id}/work-instructions`}>Work instructions page</Link>
          <Link className="btn sm" to={`/uploads/${up!.id}/quality`}>Quality plan</Link>
          <Link className="btn sm" to={`/uploads/${up!.id}/view`}>Full 3D viewer</Link>
          <Link className="btn sm" to={`/uploads/${up!.id}/assembly?full=1`}>Full assembly page</Link><Link className="btn sm" to={`/uploads/${up!.id}/moulding`}>Moulding</Link>
          <Link className="btn sm" to={`/uploads/${up!.id}/cnc`}>CNC</Link><Link className="btn sm" to={`/projects/${up!.project_id}`}>Project files</Link></div></details>
      </div>);
  }

  const showBar = true;
  const spot = focus?.location_mm ? focus.location_mm.map((v) => v / 1000) : null;
  const orientKey = did !== null ? `design:${did}` : `upload:${uid}`;
  const hasModel = !!modelUrl && !(up && READING.includes(up.status) && !dReady && !run && !design);
  const asmSkip = !!up && isAsm && upReady && !design;
  return (
    <div className="ws" data-testid="workspace" data-stage={dReady ? "result" : design ? (dActive ? "making" : "failed") : run ? "starting" : confirming ? "confirm" : making ? "make" : "wait"}>
      <aside className="ws-left" aria-label="Parts">
        <div className="ws-title"><h2>Parts</h2><span className="muted">{rows.length}</span></div>
        {rows.length > 0 ? <PartsPanel rows={rows} glb={modelUrl} skip={asmSkip} /> : <p className="muted ws-empty">The parts appear here when the file has been read.</p>}
      </aside>
      <div className="stage ws-stage" data-testid="ws-stage">
        <div className="toolbar" role="toolbar" aria-label="Viewer controls">
          <div className="grp">{VIEWS.map(([v, l]) => <button key={v} onClick={() => setView(v)}>{l}</button>)}</div>
          <div className="grp">{MODES.map(([m, l]) => <button key={m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>{l}</button>)}</div>
          {dReady && groups.length > 0 && <div className="grp"><button className={showProblems ? "on" : ""} aria-pressed={showProblems} onClick={() => setShowProblems(!showProblems)} data-testid="problems-toggle" title="Colour every part red, amber or green by what the checks found">Show problems</button></div>}
          <div className="grp"><button className={tools ? "on" : ""} aria-pressed={tools} onClick={() => setTools(!tools)} data-testid="tools-toggle" title="Explode, move a part along an axis, turn the view">Tools</button></div>
          {tools && <OrientationPanel storageKey={orientKey} uploadId={did === null && up ? up.id : undefined} saveBlocked={did !== null ? "A generated design is built from its upload and is never re-oriented. To change the model's orientation, set it on the upload and create a new version." : undefined} />}
        </div>
        <div className="vc-float"><ViewControls showView={false} explodable={tools} /></div>
        {tintOn && <div className="ws-legend" aria-label="Colour key" data-testid="legend"><span><i style={{ background: TINT.FAIL }} />fix</span><span><i style={{ background: TINT.WARN }} />review</span><span><i style={{ background: TINT.OK }} />ok</span><span><i style={{ background: "#f5b82e" }} />selected</span></div>}
        {hasModel ? <ModelBoundary key={modelUrl}><Suspense fallback={<p className="ws-load muted" role="status">Loading the 3D model...</p>}><Scene url={modelUrl} classes={classes} tint={tint} spot={spot} /></Suspense></ModelBoundary>
          : <p className="ws-load muted" role="status">The 3D model appears here as soon as the file has been read.</p>}
      </div>
      <aside className="ws-right" aria-label="Next step">
        {detail}
      </aside>
      {showBar && <div className="ws-bar" data-testid="status-bar" role="contentinfo">
        <span data-testid="bar-parts"><b>{partCount}</b> part{partCount === 1 ? "" : "s"}</span>
        <span data-testid="bar-mass">{totalMass === null ? "mass not known yet" : <>about <b>{g(totalMass)}</b></>}</span>
        <Link to="/rule-values" className={"chip " + (ph ? "warn" : "ok")} data-testid="bar-rules" title="Open the rule values"><span className="dotl" />Rule set {rules?.ruleset_id ?? dash?.ruleset.id ?? "..."}{ph ? " - PLACEHOLDER values" : ""}</Link>
        <span className="ws-warn" data-testid="rule-note" role="note" title={RULE_NOTE}>Rule-checked only: not a structural analysis and not an airworthiness certification.</span>
      </div>}
    </div>
  );
}

/** The 3D view must never take the page down: a model that cannot be loaded shows its reason (the server's CODE, message and hint when it sent them). */
class ModelBoundary extends Component<{ children: ReactNode }, { err: Error | null }> {
  state = { err: null as Error | null };
  static getDerivedStateFromError(err: Error) { return { err }; }
  render() {
    if (!this.state.err) return this.props.children;
    const e = parseError(this.state.err, "The 3D model could not be loaded.");
    return <div className="ws-load" data-testid="model-error"><PlainErrorBox err={e}><button onClick={() => this.setState({ err: null })}>Try again</button></PlainErrorBox></div>;
  }
}

function RunCard({ step }: { step: "confirm" | "build" | "start" }) {
  const t = { confirm: "Saving your OK...", build: "Building the model from your confirmation...", start: "Starting the production files..." }[step];
  return (
    <div data-testid="make-wait"><h1 className="ws-h">Making your pack</h1>
      <div className="sm-prog" role="status" aria-live="polite"><div className="line">{t}</div><div className="bar" aria-hidden="true"><i className="run" /></div>
        <p className="muted" style={{ marginBottom: 0 }}>A few seconds. Nothing to click: this moves on by itself.</p></div></div>);
}

function MakingCard({ d }: { d: Design }) {
  const { progress, percent: pr } = useProgress("design", d.id, "make", d.status === "GENERATING");
  const asm = d.method === "assembly"; const n = (d.options?.assembly_make?.parts ?? []).length;
  const stage = !asm && progress?.status === "running" && progress.pct != null ? progress.stage : null;   // the step the build is on now
  return (
    <div data-testid="simple-making">
      <h1 className="ws-h">Making your pack</h1>
      <div className="sm-prog" role="status" aria-live="polite">
        <div className="line" data-testid="making-text">{d.status === "QUEUED" ? "Waiting for a free worker to start" : asm ? `Making ${n} parts of the airframe` : "Building the parts, joints and checks"}... {d.status === "QUEUED" ? "" : percentLabel(pr)}</div>
        {stage && <div className="muted" data-testid="making-stage">{stage}</div>}
        {asm ? <ProgressBanner t="design" id={d.id} analysis="make" active={d.status === "GENERATING"} /> : <div className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pr.pct}><i style={{ width: `${pr.pct}%`, display: "block", height: "100%" }} /></div>}
        <p className="muted" style={{ marginBottom: 0 }}>{asm ? "A part that cannot be made is reported; the others are still made." : "Usually 30 to 90 seconds."} Nothing to click: the download button appears when it is done.</p>
      </div>
    </div>);
}

type PackApi = ReturnType<typeof usePack>;
function ResultCard({ d, proj, rel, pack, groups, passed, partName, active, onPick }: { d: Design; proj: unknown; rel: Awaited<ReturnType<typeof authApi.release>> | undefined; pack: PackApi;
  groups: IssueGroup[]; passed: number; partName: (p: string) => string; active: string | null; onPick: (g: IssueGroup) => void }) {
  const [showRel, setShowRel] = useState(false);
  const fx = useFixes(d.id, d.status === "READY").data;
  const [sheet, setSheet] = useState<{ ids: string[]; all: boolean } | null>(null);
  const v = designVerdict(d); const pk = pack.state;
  const fails = groups.filter((x) => x.level === "FAIL").length, warns = groups.length - fails;
  const why = v.key === "ready" ? (warns ? `The pack is made. ${warns} thing${warns === 1 ? "" : "s"} to review.` : "The pack is made and every check passed.")
    : d.balance_check?.error && !fails ? `The balance was not checked (${d.balance_check.code ?? "UNKNOWN"}): ${d.balance_check.error}`
    : `The pack is made, but ${fails} problem${fails === 1 ? "" : "s"} must be fixed before you build.`;
  const placeholder = (rel?.blockers ?? []).some((b) => b.kind === "placeholder_rules");
  const blockers = (rel?.blockers ?? []).filter((b) => !b.kind.startsWith("missing")).map((b) => ({ fail_findings: "failed checks", stale_rules: "rules changed", placeholder_rules: "placeholder rule values", not_generated: "not generated" } as Record<string, string>)[b.kind] ?? b.kind);
  const rl = rel ? releaseLine(rel.state, { blockers }) : releaseLine(d.state, {});
  const isDemo = !!(proj as any)?.demo;
  const sum = d.summary;
  return (
    <div data-testid="simple-result">
      {d.options?.corrected_copy && <FixBanner did={d.id} left={groups.length} />}
      <div className={"sm-status ws-verdict " + v.tone} data-testid="verdict">
        <span className="word" data-testid="verdict-word">{v.text}</span>
        <span className="why">{why}{isDemo && <><br /><span className="muted" style={{ fontSize: 12 }}>DEMO data: it can never be released.</span></>}</span>
      </div>
      <section className="ws-pack" data-testid="sec-export" aria-label="Production pack">
        {pk.phase === "failed" && pk.error ? <PlainErrorBox err={pk.error}><button className="primary" onClick={pack.retry}>Try again</button><Link className="btn" to={full(d.id, "validation")}>Technical details</Link></PlainErrorBox> : <>
          <button className="primary sm-go huge" data-testid="download-pack" aria-describedby="pack-status" onClick={pack.download} disabled={pack.waiting}>{pack.waiting ? "Will download when ready..." : "Download production pack"}</button>
          <div id="pack-status" className="muted" role="status" aria-live="polite" data-testid="pack-status">
            {pk.phase === "preparing" && <span title={pk.text}>Getting the pack ready... {pk.pct}%. You can click now; it downloads when ready.</span>}
            {pk.phase === "ready" && <>Ready: {pk.filename}{rel && rel.state !== "RELEASED" ? ". Marked DRAFT until it is released." : ""}</>}
          </div></>}
      </section>
      <NextSteps did={d.id} status={d.status} state={d.state} nFindings={(d.findings ?? []).length} simple />
      <section className="ws-rel" data-testid="sec-release" aria-label="Release">
        <p data-testid="release-line" style={{ margin: "0 0 6px" }}><b>Release:</b> {rl}</p>
        {placeholder && <p className="muted" style={{ fontSize: 12, margin: "0 0 6px" }}>Rule values are still PLACEHOLDER, so release is blocked until engineers release real ones. <Link to="/rule-values" data-testid="release-rule-values">Fill in real rule values</Link></p>}
        <button className="sm" aria-expanded={showRel} onClick={() => setShowRel(!showRel)} data-testid="release-toggle">{showRel ? "Hide approval and release" : "Approval and release"}</button>
        {showRel && <div style={{ marginTop: 12 }}><ReleasePanel did={d.id} exportUrl={api.exportUrl(d.id)} /></div>}
      </section>
      <section className="ws-shop" aria-label="Shop floor" data-testid="sec-shop-floor">
        <Link className="btn sm-go" to={`/designs/${d.id}/shop-floor`} data-testid="shop-floor-btn">Shop floor: assembly steps</Link>
        <p className="muted">Picture steps in assembly order with a tick-off checklist per serial number or batch. Printable.{d.state !== "RELEASED" ? " Not released yet: DRAFT steps." : ""}</p>
      </section>
      {d.status === "READY" && <section className="ws-mould" aria-label="Mould pack"><MouldPackCard t="design" id={d.id} simple /></section>}
      {d.method === "assembly" && <MakeStatusList d={d} />}
      <Issues groups={groups} partName={partName} did={d.id} active={active} onPick={onPick} pass={passed} fixes={fx} onFix={(ids, all) => setSheet({ ids, all: !!all })} />
      {sheet && fx && <FixSheet view={fx} ids={sheet.ids} all={sheet.all} onClose={() => setSheet(null)} />}
      <details className="sm-more" data-testid="more">
        <summary>More</summary>
        <div className="sm-links">
          {d.method === "print" && <Link className="btn sm" to={full(d.id, "plan")} data-testid="print-plan-btn">Print plan</Link>}
          {["print", "epp_moulded", "composite"].includes(d.method) && (sum as any)?.section === "wing" && <Link className="btn sm" to={full(d.id, "wingtip")} data-testid="wingtip-btn">Wingtip shape{(d.options as any)?.wingtip ? `: ${(d.options as any).wingtip.label}` : ""}</Link>}
          <DownloadPackage url={workinstApi.exportUrl("design", d.id, undefined, "md")} label="Work instructions (.md)" className="btn sm" />
          <DownloadPackage url={productionApi.exportUrl("design", d.id, {}, "md")} label="Production plan (.md)" className="btn sm" />
          <Link className="btn sm" to={`/designs/${d.id}/view`}>Open the full 3D viewer</Link>
          <Link className="btn sm" to={full(d.id)} data-testid="more-full">Open every tab (full design page)</Link>
          <Link className="btn sm" to={d.method === "assembly" ? `/uploads/${d.upload_id}/assembly` : `/uploads/${d.upload_id}/design`}>Make it another way</Link>
          <Link className="btn sm" to={`/projects/${d.project_id}`}>Project files</Link>
          <Link className="btn sm" to={`/designs/${d.id}/payload`}>Payload swap</Link>
        </div>
        <p className="muted" style={{ fontSize: 12 }}>Design v{d.number}, made as {METHOD[d.method] ?? d.method}.</p>
        {sum && <p className="muted" style={{ fontSize: 12 }}>Total about {g(sum.panel_mass_kg * 1000)} ({g(sum.printed_mass_kg * 1000)} made, {g(sum.purchased_mass_kg * 1000)} bought). Estimates from rule values.</p>}
      </details>
    </div>);
}
