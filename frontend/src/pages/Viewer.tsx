import { Suspense, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, PartInfo } from "../api";
import ViewControls from "../components/ViewControls";
import VisibilityBar from "../components/VisibilityBar";
import Scene, { CLASS_COLOR } from "../components/Scene";
import PartThumb from "../previews/PartThumb";
import { RenderMode, useViewer, ViewName } from "../store";
import OrientationPanel from "../components/OrientationPanel";
import { IDENTITY, roundMat, describePermutation, isQuarterTurnMatrix } from "../orientation";
import { BodySkipProvider } from "../skip/BodySkip";
import { RowSkip, SkippedTree } from "../skip/ViewerSkip";
import { skippedSignature } from "../skip/helpers";

const VIEWS: ViewName[] = ["iso", "front", "back", "left", "right", "top", "bottom"];
const MODES: [RenderMode, string][] = [["shaded", "Shaded"], ["edges", "Shaded + edges"], ["wireframe", "Wireframe"]];

function Tree({ parts, glb, skipUi }: { parts: PartInfo[]; glb: string; skipUi?: React.ReactNode }) {
  const { partOpacity, cyclePartOpacity, selected, select, hidden, toggleHidden, isolated, isolate } = useViewer();
  const [q, setQ] = useState("");
  const list = parts.filter((p) => (p.part_no + " " + p.name + " " + (p.material_id ?? "")).toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <input placeholder="Search parts" aria-label="Search parts" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%", marginBottom: 8 }} />
      <VisibilityBar parts={parts.map((x) => x.part_no)} />
      {skipUi}
      {list.map((p) => (
        <div key={p.part_no} className={"tree-item" + (selected === p.part_no ? " sel" : "")} onClick={() => select(p.part_no)} data-testid={`tree-${p.part_no}`}>
          <PartThumb glbUrl={glb} partNo={p.part_no} size={28} partClass={p.part_class} name={p.name} bboxMm={p.bbox_mm} massG={p.mass.mass_g}
            selected={selected === p.part_no} eager propagate />
          <span className="dot" style={{ background: CLASS_COLOR[p.part_class] }} />
          <span className="name" title={p.name}><b>{p.part_no}</b> {p.name}</span>
          <span className="muted">{p.mass.mass_g === null ? "-" : p.mass.mass_g.toFixed(0) + " g"}</span>
          {skipUi !== undefined && <RowSkip partNo={p.part_no} />}
          <button title="Hide / show" aria-label={`Toggle visibility ${p.part_no}`} onClick={(e) => { e.stopPropagation(); toggleHidden(p.part_no); }}>{hidden.has(p.part_no) ? "show" : "hide"}</button>
          <button title="Cycle transparency" aria-label={`Transparency ${p.part_no}`} className={p.part_no in partOpacity ? "primary" : ""} onClick={(e) => { e.stopPropagation(); cyclePartOpacity(p.part_no); }}>T</button>
          <button title="Isolate" aria-label={`Isolate ${p.part_no}`} className={isolated === p.part_no ? "primary" : ""} onClick={(e) => { e.stopPropagation(); isolate(p.part_no); }}>iso</button>
        </div>
      ))}
      {list.length === 0 && <span className="muted">No parts match.</span>}
    </>
  );
}

function Info({ part, uploadId }: { part: PartInfo | undefined; uploadId: number }) {
  const qc = useQueryClient();
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const setMat = useMutation({
    mutationFn: (m: string) => api.setMaterial(part!.part_no, m || null),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["parts", uploadId] }); qc.invalidateQueries({ queryKey: ["mass"] }); },
  });
  if (!part) return <p className="muted">Click a part in the 3D view or in the tree to see its material, process, mass and status.</p>;
  const m = part.mass;
  const b = part.bbox_mm;
  return (
    <div data-testid="info">
      <h2 style={{ marginTop: 0 }}>{part.part_no}</h2>
      <div className="muted">{part.name}</div>
      <p><span className={"badge " + part.status}>{part.status}</span> {part.mesh_derived && <span className="badge">mesh-derived</span>}</p>
      <table><tbody>
        <tr><th>Class</th><td>{part.part_class.replace("_", " ")}</td></tr>
        <tr><th>Material</th><td>
          <select value={part.material_id ?? ""} aria-label="Part material" onChange={(e) => setMat.mutate(e.target.value)}>
            <option value="">(none)</option>
            {rules?.materials.map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}
          </select></td></tr>
        <tr><th>Process</th><td className="muted">assigned by the generators (Phase 2)</td></tr>
        <tr><th>Volume</th><td>{part.volume_cm3 === null ? "not trusted" : `${part.volume_cm3.toFixed(1)} cm3`}</td></tr>
        <tr><th>Mass</th><td><b>{m.mass_g === null ? "unknown" : `${m.mass_g.toFixed(1)} g`}</b></td></tr>
        <tr><th>Rule</th><td>{m.material_rule_id ? `${m.material_rule_id} v${(m as any).rule_version}` : "-"}</td></tr>
        <tr><th>CG</th><td>{m.cg_mm ? `[${m.cg_mm.map((v) => v.toFixed(1)).join(", ")}] mm` : "-"}</td></tr>
        <tr><th>Size</th><td>{(b[3] - b[0]).toFixed(1)} x {(b[4] - b[1]).toFixed(1)} x {(b[5] - b[2]).toFixed(1)} mm</td></tr>
      </tbody></table>
      {m.note && <p className="muted">{m.note}</p>}
      <p className="muted">Rule checks per part appear here from Phase 2.</p>
    </div>
  );
}

export default function Viewer() {
  const uid = Number(useParams().uid);
  return <BodySkipProvider uid={uid}><ViewerInner uid={uid} /></BodySkipProvider>;
}

function ViewerInner({ uid }: { uid: number }) {
  const { selected, mode, setMode, ortho, setOrtho, setView, showCg, setShowCg, reset } = useViewer();
  useEffect(() => { reset(); }, [uid]); // eslint-disable-line
  const { data } = useQuery({ queryKey: ["parts", uid], queryFn: () => api.parts(uid) });
  const isAsm = (data?.upload as any)?.ingest?.source_kind === "assembly" && data?.upload.status === "READY";
  const { data: bodies } = useQuery({ queryKey: ["bodies", uid, data?.upload.status], queryFn: () => api.bodies(uid), enabled: !!isAsm });
  const [showSkipped, setShowSkipped] = useState(false);
  const skipped = useMemo(() => (bodies?.bodies ?? []).filter((b) => b.state?.skipped), [bodies]);
  const sig = useMemo(() => skippedSignature((bodies?.bodies ?? []).map((b) => ({ index: b.index, skipped: !!b.state?.skipped, included: !!b.state?.include }))), [bodies]);
  const pid = data?.upload.project_id;
  const { data: mass } = useQuery({ queryKey: ["mass", pid], queryFn: () => api.mass(pid!), enabled: !!pid });
  const parts = data?.parts ?? [];
  const withSkipped = showSkipped && skipped.length > 0;
  const classes = useMemo(() => ({ ...Object.fromEntries(parts.map((p) => [p.part_no, p.part_class])), ...(withSkipped ? Object.fromEntries(skipped.map((b) => [b.label, "unknown"])) : {}) }), [parts, withSkipped, skipped]);
  const sub = mass?.tree.children?.find((c) => c.id === data?.upload.filename);
  const cg = sub?.cg_mm ? sub.cg_mm.map((v) => v / 1000) : null;
  if (!data) return <p style={{ padding: 16 }}>Loading...</p>;
  const prop0 = (data.upload as any).ingest?.analysis?.rotation as number[][] | undefined;
  const proposal = prop0 ? roundMat(prop0) : null;
  const modelUrl = api.glbUrl(uid, `${data.upload.ruleset_id}-${(data.upload as any).confirm?.orientation_applied?.rev ?? 0}`) + (isAsm ? `&r=${sig}` : "");        // the model file changes when bodies are skipped / included / deleted: never reuse a cached one
  const asmPreview = data.upload.status === "AWAITING_CONFIRMATION" && (data.upload as any).ingest?.source_kind === "assembly";      // body preview before the roles are confirmed
  if (data.upload.status !== "READY" && !asmPreview) return <div className="alert warn" style={{ margin: 16 }}>This upload is {data.upload.status}; no model to show. <Link to={`/projects/${data.upload.project_id}`}>Back</Link></div>;
  return (
    <div className="viewer" style={asmPreview ? { gridTemplateRows: "auto 1fr" } : undefined}>
      {asmPreview && <div className="alert warn" style={{ gridColumn: "1 / -1", margin: 0, borderRadius: 0 }} data-testid="asm-preview-banner">Preview before confirmation: bodies are shown as read (B001, B002, ...). Check the orientation and nose direction here, then go back and confirm the roles. <Link to={`/uploads/${uid}/assembly`}>Back to the assembly page</Link></div>}
      <aside aria-label="Part tree">
        <p><Link to={`/projects/${data.upload.project_id}`}>&larr; {data.upload.filename}</Link></p>
        <Tree parts={parts} glb={modelUrl} skipUi={isAsm ? <SkippedTree uid={uid} sig={sig} show={showSkipped} onShow={setShowSkipped}
          rows={skipped.map((b) => ({ index: b.index, label: b.label, name: b.name, role: b.role.role, bbox_mm: b.bbox_mm }))} /> : undefined} />
      </aside>
      <div className="stage">
        <div className="toolbar" role="toolbar" aria-label="Viewer controls">
          <div className="grp">{VIEWS.map((v) => <button key={v} onClick={() => setView(v)}>{v}</button>)}</div>
          <div className="grp">{MODES.map(([m, l]) => <button key={m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>{l}</button>)}</div>
          <div className="grp"><button className={ortho ? "on" : ""} onClick={() => setOrtho(!ortho)}>{ortho ? "Orthographic" : "Perspective"}</button>
            <button className={showCg ? "on" : ""} onClick={() => setShowCg(!showCg)} disabled={!cg}>CG</button></div>
          <OrientationPanel storageKey={`upload:${uid}`} uploadId={uid} fileFrame={asmPreview ? { proposal: proposal ?? IDENTITY } : undefined}
            suggestion={asmPreview && proposal && isQuarterTurnMatrix(proposal) && proposal.some((r, i) => r[i] !== 1) ? { matrix: proposal, text: describePermutation(proposal) } : null} />
        </div>
        <div className="vc-float"><ViewControls showView={false} explodable={false} /></div>
        <Suspense fallback={<p style={{ padding: 16 }}>Loading model...</p>}>
          <Scene url={withSkipped ? `/api/uploads/${uid}/glb-with-skipped?k=${sig}` : modelUrl} classes={classes} cgM={cg} />
        </Suspense>
      </div>
      <aside className="right" aria-label="Part details">
        <Info part={parts.find((p) => p.part_no === selected)} uploadId={uid} />
      </aside>
    </div>
  );
}
