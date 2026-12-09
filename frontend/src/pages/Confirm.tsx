import { Suspense, useEffect, useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import Planform from "../components/Planform";
import Scene from "../components/Scene";
import OrientationPanel from "../components/OrientationPanel";
import { useViewer } from "../store";
import { describePermutation, IDENTITY, isQuarterTurnMatrix, roundMat } from "../orientation";

const CLASSES = ["wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component", "unknown"];
const LABELS: Record<string, string> = {
  semispan_mm: "Span (semi) [mm]", root_chord_mm: "Root chord [mm]", tip_chord_mm: "Tip chord [mm]", taper_ratio: "Taper ratio [-]",
  le_sweep_deg: "LE sweep [deg]", dihedral_deg: "Dihedral [deg]", tip_twist_deg: "Tip twist (nose-up +) [deg]",
  mean_aero_chord_mm: "Mean aero chord [mm]", aspect_ratio_panel: "Panel aspect ratio [-]",
  length_mm: "Length [mm]", max_width_mm: "Max width [mm]", max_height_mm: "Max height [mm]", fineness_ratio: "Fineness ratio [-]",
};

export default function Confirm() {
  const uid = Number(useParams().uid);
  const nav = useNavigate();
  const qc = useQueryClient();
  const { data: up, error } = useQuery({
    queryKey: ["upload", uid], queryFn: () => api.getUpload(uid),
    refetchInterval: (q) => (["UPLOADED", "INGESTING", "PUBLISHING"].includes(q.state.data?.status ?? "") ? 800 : false),
  });
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const [cls, setCls] = useState("");
  const [scale, setScale] = useState(1);
  const [acceptScale, setAcceptScale] = useState(false);
  const [orient, setOrient] = useState(true);
  const [material, setMaterial] = useState("");
  const [who, setWho] = useState("");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const a = up?.ingest?.analysis;
  useEffect(() => { useViewer.getState().reset(); }, [uid]);
  useEffect(() => { if (a) { setCls(up!.confirm?.part_class ?? a.part_class); setScale(up!.confirm?.unit_scale ?? a.unit_scale); } }, [a?.part_class, a?.unit_scale]); // eslint-disable-line
  const submit = useMutation({
    mutationFn: () => api.confirm(uid, {
      part_class: cls, unit_scale: scale, accept_unit_scale: acceptScale, apply_orientation: orient,
      material_id: material || null, confirmed_by: who.trim(),
      confirmed_params: Object.fromEntries(Object.entries(edits).filter(([, v]) => v !== "").map(([k, v]) => [k, Number(v)])),
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["upload", uid] }); nav(`/projects/${up!.project_id}`); },
  });
  if (error) return <div className="alert bad">{(error as any).message}</div>;
  if (!up) return <p>Loading...</p>;
  if (up.ingest?.source_kind === "assembly") return <Navigate to={`/uploads/${uid}/assembly`} replace />;   // multi-body file: per-body confirmation
  if (!a) return <div className="alert warn">This file is {up.status}. {up.error && <>{up.error.message} {up.error.hint}</>}</div>;
  const unitFlag = a.unit_needs_confirmation;
  const canSubmit = who.trim() && (!unitFlag || acceptScale) && !submit.isPending;
  const kScale = scale > 0 && a.unit_scale > 0 ? scale / a.unit_scale : 1;   // lengths detected at a.unit_scale, shown at the scale typed above
  const keys = Object.keys(LABELS).filter((k) => k in a.params);
  return (
    <>
      <p><Link to={`/projects/${up.project_id}`}>&larr; Project</Link></p>
      <h1>Confirm detected geometry - {up.filename}</h1>
      <p className="muted">Nothing below is applied until you confirm. Your original file is stored unchanged.</p>

      {up.ingest!.warnings.map((w, i) => <div key={i} className="alert warn">{w}</div>)}
      {a.flags.map((w, i) => <div key={i} className="alert warn">{w}</div>)}

      <div className="grid2">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>1. Part and units</h2>
          <label>Part class{" "}
            <select value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Part class">
              {CLASSES.map((c) => <option key={c} value={c}>{c.replace("_", " ")}</option>)}
            </select>
          </label>{" "}<span className="muted">detected: {a.part_class} ({a.confidence} confidence)</span>
          <p>
            <label>Unit scale to mm{" "}
              <input type="number" step="any" min="0" value={scale} onChange={(e) => setScale(Number(e.target.value))} aria-label="Unit scale" style={{ width: 100 }} />
            </label>
          </p>
          {unitFlag && (
            <div className="alert warn">
              {a.notes.filter((n) => /unit|metre|inch|scale/i.test(n)).map((n, i) => <div key={i}>{n}</div>)}
              <label><input type="checkbox" checked={acceptScale} onChange={(e) => setAcceptScale(e.target.checked)} /> I confirm the unit scale above is correct</label>
            </div>
          )}
          <label><input type="checkbox" checked={orient} onChange={(e) => setOrient(e.target.checked)} /> Move to aircraft axes (X aft, Y starboard, Z up)</label>
          {a.rotation.flat().some((v, i) => v !== (i % 4 === 0 ? 1 : 0)) && <div className="muted">A rotation is needed: the file is not in aircraft axes.</div>}
          <div className="muted">Origin shift: [{a.translation_mm.map((v) => v.toFixed(1)).join(", ")}] mm</div>
          {a.notes.filter((n) => !/unit|metre|inch|scale/i.test(n)).map((n, i) => <div key={i} className="muted">{n}</div>)}
        </div>

        {up.status === "AWAITING_CONFIRMATION" && (() => {
          const A = roundMat(a.rotation);
          const proposed = isQuarterTurnMatrix(A) && A.some((r, i) => r[i] !== 1);
          return (
            <div className="card" style={{ gridColumn: "1 / -1" }} data-testid="orient-card">
              <h2 style={{ marginTop: 0 }}>Orientation preview</h2>
              <p className="muted">The model is shown in the file's own axes. Turn it to check how it should sit (X aft, Y starboard, Z up) before you confirm.
                {proposed && <> DroneCAD suggests: <b>{describePermutation(A)}</b>.</>}</p>
              <div style={{ position: "relative", height: 560, border: "1px solid var(--line)", borderRadius: 8 }}>
                <div className="toolbar"><OrientationPanel storageKey={`upload:${uid}`} uploadId={uid} fileFrame={{ proposal: orient ? A : IDENTITY }}
                  suggestion={proposed ? { matrix: A, text: describePermutation(A) } : null} /></div>
                <Suspense fallback={<p style={{ padding: 16 }}>Loading preview...</p>}><Scene url={api.glbUrl(uid, "preview")} classes={{}} /></Suspense>
              </div>
            </div>
          );
        })()}

        <div className="card">
          <h2 style={{ marginTop: 0 }}>2. Detected parameters</h2>
          {keys.length === 0 ? <p className="muted">Extents: {a.params.extents_mm?.join(" x ")} mm</p> :
            <table><thead><tr><th>Parameter</th><th className="num">Detected</th>{kScale !== 1 && <th className="num" title="Lengths multiplied by the unit scale entered above, divided by the scale they were detected at">At scale {scale}</th>}<th className="num">Your value</th></tr></thead><tbody>
              {keys.map((k) => (
                <tr key={k}><td>{LABELS[k]}</td><td className="num">{a.params[k]}</td>{kScale !== 1 && <td className="num" data-testid="scaled-param">{k.endsWith("_mm") && typeof a.params[k] === "number" ? Math.round(a.params[k] * kScale * 100) / 100 : a.params[k]}</td>}
                  <td className="num"><input style={{ width: 80 }} type="number" step="any" placeholder="same" aria-label={`Override ${LABELS[k]}`}
                    value={edits[k] ?? ""} onChange={(e) => setEdits({ ...edits, [k]: e.target.value })} /></td></tr>
              ))}
              {a.params.root_airfoil && <tr><td>Root airfoil</td><td className="num" colSpan={2}>{a.params.root_airfoil.designation}
                <span className="muted"> ({a.params.root_airfoil.fit_quality}, t={a.params.root_airfoil.max_thickness_pct}%)</span></td></tr>}
              {a.params.tip_airfoil && <tr><td>Tip airfoil</td><td className="num" colSpan={2}>{a.params.tip_airfoil.designation}</td></tr>}
            </tbody></table>}
          <p className="muted">Edited values are recorded as your confirmed intent for the generators. They do not change the uploaded geometry.</p>
        </div>

        {a.params.semispan_mm && <div className="card"><h2 style={{ marginTop: 0 }}>Planform</h2><Planform p={Object.fromEntries(Object.entries(a.params).map(([k, v]) => [k, k.endsWith("_mm") && typeof v === "number" ? Math.round(v * kScale * 100) / 100 : v]))} /></div>}

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Repairs and changes</h2>
          {up.ingest!.changes.length === 0 ? <div className="alert ok">No repairs were needed.</div> :
            <ul>{up.ingest!.changes.map((c, i) => <li key={i}><b>{c.kind}</b>: {c.detail}{c.requires_confirmation && <span className="badge INCOMPLETE"> beyond tolerance</span>}</li>)}</ul>}
          <div className="muted">Source: {up.ingest!.source_kind === "brep" ? `B-rep, ${up.ingest!.n_solids} solid(s)` : "mesh (best-effort, no B-rep)"}</div>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>3. Material (for mass)</h2>
          <select value={material} onChange={(e) => setMaterial(e.target.value)} aria-label="Material">
            <option value="">(none - mass stays unknown)</option>
            {rules?.materials.map((m) => <option key={m.id} value={m.id}>{m.id} - {m.density_kg_m3} kg/m3</option>)}
          </select>
          <p className="muted">Rough upload is treated as a solid of this material. Mass = volume x density (+ allowance) from rule set {rules?.ruleset_id}. The real manufacturing design (Phase 2) replaces this estimate.</p>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>4. Confirm</h2>
          <label>Your name <input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Confirmed by" /></label>
          <p><button className="primary" disabled={!canSubmit} onClick={() => submit.mutate()}>Confirm and build model</button></p>
          {submit.error && <div className="alert bad" role="alert">{(submit.error as any).message}</div>}
        </div>
      </div>
    </>
  );
}
