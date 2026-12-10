import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, AsmBody, AsmBodyIn } from "../api";
import ProgressBanner from "../components/ProgressBanner";
import { matApi, AutoPreview } from "../materialsApi";
import { fromUpload, parseError } from "./plain";
import { BackHome, PlainErrorBox, RuleNote, Steps } from "./shared";
import { useWho } from "./who";
import Workspace from "./Workspace";
import RememberPanel from "./Remember";
import "./simple.css";

const STATE_WORDS: Record<string, string> = { OK: "", REPAIRED: "orientation repaired", OPEN_SURFACE: "open surface: left out of the mass", INVALID: "invalid shape: left out of the mass" };

/** Multi-body file: a plain list (tick the bodies you want), the material suggestion as a visible preview with one 'Use suggested materials'
 *  button, then one 'Looks right'. Same endpoints and same server checks as the full Assembly page; nothing is used until the person confirms. */
export default function SimpleAssembly() {
  const uid = Number(useParams().uid);
  const qc = useQueryClient();
  const who = useWho();
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid),
    refetchInterval: (q) => (["UPLOADED", "INGESTING", "PUBLISHING"].includes(q.state.data?.status ?? "") ? 1500 : false) });
  const ready = !!up && up.ingest?.source_kind === "assembly";
  const { data: v, error } = useQuery({ queryKey: ["bodies", uid, up?.status], queryFn: () => api.bodies(uid), enabled: ready });
  const [inc, setInc] = useState<Record<number, boolean>>({});
  const [showAll, setShowAll] = useState(false);
  const [msg, setMsg] = useState("");
  const [ownCheck, setOwnCheck] = useState(false);          // "Check every body myself instead": hide the carried-over answers
  const { data: rm } = useQuery({ queryKey: ["revision-match", uid, null], queryFn: () => api.revisionMatch(uid), enabled: ready && up?.status === "AWAITING_CONFIRMATION", retry: false });
  const remember = !ownCheck && !!rm?.source && rm.can_confirm;
  useEffect(() => {
    if (!v) return;
    setInc(Object.fromEntries(v.bodies.map((b) => [b.index, b.confirmed ? b.confirmed.include : (b.state?.include ?? b.duplicate_of === null)])));
  }, [v?.upload_id, v?.status, v?.confirm?.confirmed_at]); // eslint-disable-line
  const includeAny = v ? v.bodies.some((b) => inc[b.index]) : false;
  const awaiting = !!v && v.status === "AWAITING_CONFIRMATION";
  const { data: pv, error: pvErr, refetch: rePreview } = useQuery({ queryKey: ["simple-matpreview", uid, v?.status], enabled: awaiting,
    queryFn: () => matApi.autoPreview(uid, { scope: "unassigned", replace_manual: false }), retry: false });
  const apply = useMutation({
    mutationFn: (p: AutoPreview) => matApi.autoApply(uid, { scope: "unassigned", replace_manual: false }, p.preview_hash, [], who),
    onSuccess: (r) => { setMsg(`Materials set for ${r.changed.length} part${r.changed.length === 1 ? "" : "s"}.`); setCanUndo(true); qc.invalidateQueries({ queryKey: ["bodies", uid] }); rePreview(); },
    onError: () => { setMsg(""); rePreview(); },
  });
  const [canUndo, setCanUndo] = useState(false);
  const undo = useMutation({
    mutationFn: () => matApi.autoUndo(uid, who),
    onSuccess: (r) => { setMsg(`Undone: ${r.restored.length} part${r.restored.length === 1 ? "" : "s"} back to how they were.`); setCanUndo(false); qc.invalidateQueries({ queryKey: ["bodies", uid] }); rePreview(); },
  });
  const submit = useMutation({
    mutationFn: () => {
      const bodies: AsmBodyIn[] = (v?.bodies ?? []).map((b) => { const c = b.confirmed;
        return { index: b.index, role: c?.role ?? b.role.role, material_id: c?.material_id ?? null, include: !!inc[b.index], accept_volume: (c?.accept_volume ?? false) && b.status === "INVALID", process_family: c?.process_family ?? null }; });
      return api.confirmBodies(uid, { confirmed_by: who, apply_orientation: false, default_material_id: null, bodies });
    },
    onSuccess: () => { for (const k of ["upload", "bodies", "parts", "dashboard"]) qc.invalidateQueries({ queryKey: [k] }); },
  });
  const roleLabel = useMemo(() => Object.fromEntries((v?.roles ?? []).map((r) => [r.id, r.label])), [v]);

  if (!up) return <p className="muted" role="status">Loading...</p>;
  if (up.status === "FAILED") return <div className="sm-wrap narrow"><BackHome /><PlainErrorBox err={fromUpload(up) ?? { lead: "This file could not be read.", code: "", message: "", hint: "" }}>
    <Link className="btn primary" to="/">Choose another file</Link><Link className="btn" to="/guide/troubleshooting">Help with this file</Link></PlainErrorBox></div>;
  if (!ready) return <div className="sm-wrap narrow"><Steps now={0} /><div className="sm-prog" role="status" data-testid="asm-wait"><div className="line">Reading {up.filename} body by body ({up.status.toLowerCase().replace("_", " ")})...</div>
    <p className="muted">Large assemblies take about a minute. This page updates by itself.</p>
    <ProgressBanner t="upload" id={uid} analysis="ingest" active={["UPLOADED", "INGESTING"].includes(up.status)} /></div></div>;
  if (error) return <PlainErrorBox err={parseError(error, "The bodies of this file could not be loaded.")}><Link className="btn primary" to="/">Back to Projects</Link></PlainErrorBox>;
  if (!v) return <p className="muted" role="status">Loading the bodies...</p>;

  if (v.status === "READY" && !submit.isPending) return <Workspace />;

  const s = v.summary;
  const warn = v.findings.filter((f) => f.status !== "PASS");
  const will = pv?.rows.filter((r) => r.status === "will_assign") ?? [];
  const shown = showAll ? v.bodies : v.bodies.slice(0, 40);
  const setAll = (on: boolean) => setInc(Object.fromEntries(v.bodies.map((b) => [b.index, on && b.status !== "INVALID" && b.duplicate_of === null])));
  return (
    <div className="sm-wrap" data-testid="simple-assembly">
      <BackHome /><Steps now={1} />
      <h1 className="sm-h1">Does this look right?</h1>
      <p className="sm-sub">{up.filename} has <b>{s.bodies} bodies</b>. {remember ? "Bodies you confirmed in an earlier revision keep their answers." : "Untick any you do not want."} Nothing is used until you press the button. Your file is never changed.</p>
      <div className="sm-panel" data-testid="detected">
        <h2>What we found</h2>
        <dl className="sm-facts">
          <dt>Bodies</dt><dd>{s.closed} closed solids, {s.open_surfaces} open surfaces, {s.invalid} invalid{s.duplicate_groups ? `, ${s.duplicate_groups} duplicate group(s)` : ""}</dd>
          <dt>Units</dt><dd>{v.units}</dd>
          <dt>Orientation</dt><dd>{v.axes.is_identity ? "Already lined up with the aircraft." : "Kept as it is in your file. Turning it to line up with the aircraft is in Advanced mode."}</dd>
        </dl>
        {v.warnings.map((w, i) => <div key={i} className="alert warn">{w}</div>)}
        {warn.slice(0, 3).map((f, i) => <div key={i} className="alert warn">{f.message}{f.rule_id ? <span className="muted"> [{f.rule_id}]</span> : null}</div>)}
        {warn.length > 3 && <p className="muted" style={{ margin: 0 }}>{warn.length - 3} more notes are in the <Link to={`/uploads/${uid}/assembly?full=1`}>full assembly page</Link>.</p>}
      </div>
      {remember && <RememberPanel uid={uid} roles={v.roles} who={who} onSkip={() => setOwnCheck(true)}
        onDone={() => { for (const k of ["upload", "bodies", "parts", "dashboard", "make-plan", "revision-match"]) qc.invalidateQueries({ queryKey: [k] }); }} />}
      {!remember && <>
      <div className="sm-panel" data-testid="body-list">
        <div className="row between" style={{ flexWrap: "wrap" }}><h2 style={{ margin: 0 }}>Bodies to use ({v.bodies.filter((b) => inc[b.index]).length} of {v.bodies.length})</h2>
          <span><button className="sm-link" onClick={() => setAll(true)}>Tick all</button> <button className="sm-link" onClick={() => setAll(false)}>Untick all</button></span></div>
        <div className="sm-list" style={{ marginTop: 12 }} role="group" aria-label="Bodies">
          {shown.map((b: AsmBody) => (
            <div key={b.index} className={"sm-body" + (inc[b.index] ? "" : " off")} data-testid="body-row">
              <label><input type="checkbox" checked={!!inc[b.index]} onChange={(e) => setInc({ ...inc, [b.index]: e.target.checked })} aria-label={`Use ${b.label}`} />
                <span><b>{b.label}</b> <span className="muted">{b.name && b.name !== b.label ? b.name : ""}</span></span>
                <span className="muted">{roleLabel[b.confirmed?.role ?? b.role.role] ?? b.role.role}</span></label>
              <div className="sub">{b.extents_mm.map((x) => Math.round(x)).join(" x ")} mm{STATE_WORDS[b.status] ? `, ${STATE_WORDS[b.status]}` : ""}{b.duplicate_of !== null ? `, same shape as another body (left off)` : ""}</div>
            </div>))}
        </div>
        {v.bodies.length > 40 && <button className="sm-link" onClick={() => setShowAll(!showAll)}>{showAll ? "Show fewer" : `Show all ${v.bodies.length} bodies`}</button>}
      </div>
      <div className="sm-panel" data-testid="mat-suggest">
        <h2>Materials</h2>
        {pvErr ? <p className="muted">Material suggestions are not available right now ({(pvErr as any).message ?? "error"}). You can set materials in Advanced mode.</p>
          : !pv ? <p className="muted" role="status">Working out suggested materials...</p>
          : will.length === 0 ? <p className="muted">{pv.counts.no_match + pv.counts.ambiguous > 0 ? `No released material matches ${pv.counts.no_match + pv.counts.ambiguous} part(s), so their mass stays unknown until materials are released in the library.` : "Every body already has a material, or there is nothing to suggest."}</p>
          : <>
            <p style={{ margin: "0 0 8px" }}>Suggested for <b>{will.length}</b> of {pv.counts.in_scope} bodies, from released library materials only. This is only a suggestion until you press the button. <small className="muted">(Rule <code>{pv.rule_id}</code> v{pv.rule_version})</small></p>
            <div className="sm-list" style={{ maxHeight: 180 }} data-testid="suggest-rows">{will.slice(0, 30).map((r) => <div key={r.index} className="sm-body"><span /><span>{r.label}</span><b>{r.suggestion?.name ?? r.suggestion?.material_id}</b></div>)}</div>
            {will.length > 30 && <p className="muted" style={{ fontSize: 12 }}>and {will.length - 30} more.</p>}
            <p><button className="primary" disabled={apply.isPending || !who} onClick={() => apply.mutate(pv)} data-testid="use-materials">Use suggested materials</button></p>
          </>}
        {msg && <div className="alert ok" role="status" data-testid="mat-msg">{msg} {canUndo && <button className="sm" disabled={undo.isPending} onClick={() => undo.mutate()} data-testid="undo-materials">Undo</button>}</div>}
        {undo.error && <PlainErrorBox err={parseError(undo.error, "The materials could not be put back.")} />}
        {apply.error && <PlainErrorBox err={parseError(apply.error, "The suggested materials could not be applied.")} />}
      </div>
      {submit.error && <PlainErrorBox err={parseError(submit.error, "Your confirmation could not be saved.")} />}
      </>}
      {!remember && <div className="sm-actions">
        <button className="primary sm-go" disabled={!includeAny || !who || submit.isPending || v.status === "PUBLISHING"} onClick={() => submit.mutate()} data-testid="looks-right">{submit.isPending ? "Building the parts..." : "Looks right"}</button>
        <Link className="sm-link" to={`/uploads/${uid}/assembly?full=1`}>Something wrong? Change it</Link>
        {who && <span className="who">Recorded as confirmed by {who}</span>}
      </div>}
      <p className="muted" style={{ fontSize: 13 }}>For a whole assembly you get a production plan and work instructions, not new parts.</p>
      <RuleNote />
    </div>
  );
}
