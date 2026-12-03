import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import ProgressBanner from "../components/ProgressBanner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, AsmBody, AsmBodyIn, AssemblyView, Material } from "../api";
import { FAMILY_LABEL, techApi, UPLOAD_CLASS, VERDICT_LABEL } from "../techniquesApi";
import MaterialAssignment from "../components/MaterialAssignment";
import PartThumb from "../previews/PartThumb";
import { BodySkipProvider, useBodySkip } from "../skip/BodySkip";
import { DeletedBodies, SkipBar, SkippedChip, SkipToggle } from "../skip/SkipUi";
import { applyFilter, skippedSignature, SkipFilter, thumbSource } from "../skip/helpers";

/** Multi-body (assembly) confirmation: every body with its PROPOSED role, confidence and reason (citing the ING-* rule), the
 *  person's role / material / process family per body (bulk-apply to a selection), then one confirmation by name. Nothing is
 *  used until confirmed; the uploaded file is never changed. */

type Draft = { role: string; material_id: string; include: boolean; accept_volume: boolean; process_family: string };
const PF_LABEL: Record<string, string> = { foam_moulded: "Foam moulded", injection_moulded: "Injection moulded", composite: "Composite", purchased: "Purchased", plate_cut: "Plate cut", ...FAMILY_LABEL,
  machined: "Machined (CNC)", cnc_milled_metal_fitting: "CNC milled fitting", cnc_turned_hardware: "CNC turned hardware", cnc_routed_plate: "CNC routed plate" };
const STATUS_TONE: Record<string, string> = { OK: "OK", REPAIRED: "PASS", OPEN_SURFACE: "WARN", INVALID: "FAIL" };

function initDraft(b: AsmBody, defMat: string): Draft {
  const c = b.confirmed;
  return { role: c?.role ?? b.role.role, material_id: c?.material_id ?? defMat, include: c ? c.include : (b.state?.include ?? b.duplicate_of === null),
           accept_volume: c?.accept_volume ?? false, process_family: c?.process_family ?? "" };
}

function estMassG(b: AsmBody, d: Draft, mats: Material[]): number | null {
  if (!d.include || b.volume_cm3 === null || (!b.volume_trusted && !(b.status === "INVALID" && d.accept_volume))) return null;
  const m = mats.find((x) => x.id === d.material_id);
  if (!m) return null;
  return b.volume_cm3 * 1e-6 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100) * 1000;
}

const fmt = (v: number | null | undefined, n = 1) => (v === null || v === undefined ? "-" : v.toFixed(n));

function Summary({ v, totalG, partial }: { v: AssemblyView; totalG: number; partial: number }) {
  const s = v.summary, ax = v.axes;
  return (
    <div className="card" data-testid="asm-summary">
      <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
        <span className="chip" data-testid="chip-bodies">{v.body_counts?.active ?? s.bodies} bodies</span>
        {(v.body_counts?.skipped ?? 0) > 0 && <span className="chip warn" data-testid="chip-skipped">{v.body_counts!.skipped} skipped</span>}
        {(v.body_counts?.deleted ?? 0) > 0 && <span className="chip warn" data-testid="chip-deleted">{v.body_counts!.deleted} deleted</span>}
        <span className="chip ok">{s.closed} closed</span>
        <span className={"chip " + (s.open_surfaces ? "warn" : "ok")}>{s.open_surfaces} open surface{s.open_surfaces === 1 ? "" : "s"}</span>
        <span className="chip">{s.repaired} orientation repaired</span>
        <span className={"chip " + (s.invalid ? "bad" : "ok")}>{s.invalid} invalid</span>
        <span className="chip accent">{s.mirror_pairs} mirrored pairs</span>
        {s.duplicate_groups > 0 && <span className="chip warn">{s.duplicate_groups} duplicate group(s)</span>}
        <span className="chip">{s.faces} faces / {s.triangles.toLocaleString()} viewer triangles</span>
      </div>
      <table style={{ marginTop: 12 }}><tbody>
        <tr><th>Total mass</th><td><b>{v.mass?.mass_g != null ? `${v.mass.mass_g.toFixed(0)} g` : `${totalG.toFixed(0)} g (estimate)`}</b>
          {partial > 0 && <span className="muted"> - lower bound: {partial} included bod{partial === 1 ? "y has" : "ies have"} no material or no trusted volume</span>}</td></tr>
        <tr><th>Bounding box</th><td>{ax.extents_mm.map((x) => x.toFixed(0)).join(" x ")} mm <span className="muted">(X, Y, Z in the file frame; [{ax.bbox_mm.map((x) => x.toFixed(0)).join(", ")}])</span></td></tr>
        <tr><th>Orientation</th><td>length {ax.length_axis} ({ax.length_mm.toFixed(0)} mm), span {ax.span_axis} ({ax.span_mm.toFixed(0)} mm), height {ax.height_axis} ({ax.height_mm.toFixed(0)} mm)
          {ax.mirror_plane && <> - mirror plane {ax.mirror_plane.axis} = {ax.mirror_plane.at_mm} mm</>} <span className="muted">({ax.confidence} confidence, {ax.rule_id})</span>
          {ax.notes.map((n, i) => <div key={i} className="muted">{n}</div>)}</td></tr>
        <tr><th>Units</th><td className="muted">{v.units}</td></tr>
        {v.timing_s && <tr><th>Import time</th><td className="muted">{Object.entries(v.timing_s).map(([k, t]) => `${k} ${t} s`).join(", ")}</td></tr>}
      </tbody></table>
      {!v.rules_from_file && <div className="alert warn">ingest_classification.yaml is missing from the rule set: built-in default thresholds were used.</div>}
    </div>
  );
}

function Findings({ v }: { v: AssemblyView }) {
  const [all, setAll] = useState(false);
  const order = { FAIL: 0, WARN: 1, PASS: 2 } as const;
  const f = [...v.findings].sort((a, b) => order[a.status] - order[b.status]);
  const shown = all ? f : f.slice(0, 8);
  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>Findings</h2>
      <ul style={{ paddingLeft: 18 }}>
        {shown.map((x, i) => <li key={i}><span className={"badge " + x.status}>{x.status}</span> {x.message}
          {x.rule_id && <span className="muted"> [{x.rule_id}]</span>}{x.suggested_fix && <div className="muted">{x.suggested_fix}</div>}</li>)}
      </ul>
      {f.length > 8 && <button className="sm" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${f.length}`}</button>}
      <p className="muted">{v.disclaimer}</p>
    </div>
  );
}

export default function Assembly() {
  const uid = Number(useParams().uid);
  return <BodySkipProvider uid={uid}><AssemblyInner uid={uid} /></BodySkipProvider>;
}

function AssemblyInner({ uid }: { uid: number }) {
  const qc = useQueryClient();
  const sk = useBodySkip();
  const [skipFilter, setSkipFilter] = useState<SkipFilter>("all");
  const lastSrv = useRef<Record<number, boolean>>({});
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid),
    refetchInterval: (q) => (["UPLOADED", "INGESTING", "PUBLISHING"].includes(q.state.data?.status ?? "") ? 1500 : false) });
  const ready = up && up.ingest?.source_kind === "assembly";
  const { data: v, error } = useQuery({ queryKey: ["bodies", uid, up?.status], queryFn: () => api.bodies(uid), enabled: !!ready });
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const mats = rules?.materials ?? [];
  const [defMat, setDefMat] = useState("");
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [q, setQ] = useState("");
  const [roleF, setRoleF] = useState("");
  const [statusF, setStatusF] = useState("");
  const [orient, setOrient] = useState(false);
  const [who, setWho] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [bulk, setBulk] = useState({ role: "", material_id: "", process_family: "" });
  // technique per body (techniques.yaml): sets the process family tag; stored as a technique choice (who / when) once the body has a part number
  const { data: cat } = useQuery({ queryKey: ["techniques", "catalogue"], queryFn: () => techApi.catalogue({}) });
  const { data: tch } = useQuery({ queryKey: ["techchoices", uid], queryFn: () => techApi.uploadChoices(uid), enabled: !!ready });
  const [techSel, setTechSel] = useState<Record<number, string>>({});
  const [techMsg, setTechMsg] = useState<string | null>(null);
  const saveTech = async (pairs: { part_no: string; technique_id: string }[]) => {
    try {
      for (const x of pairs) await techApi.choose(uid, { ...x, accepted_by: who.trim() });
      if (pairs.length) setTechMsg(`Technique saved for ${pairs.length} bod${pairs.length === 1 ? "y" : "ies"} by ${who.trim()}.`);
      qc.invalidateQueries({ queryKey: ["techchoices", uid] });
    } catch (e: any) { setTechMsg(e.message); }
  };
  const pickTech = (b: AsmBody, tid: string) => {
    const t = cat?.techniques.find((x) => x.id === tid);
    setTechSel((m) => ({ ...m, [b.index]: tid }));
    if (t) set(b.index, { process_family: t.process_family });
    if (t && b.part_no && who.trim()) saveTech([{ part_no: b.part_no, technique_id: tid }]);
    else if (t) setTechMsg(b.part_no ? "Enter your name below to save the technique choice." : "The technique is saved when you confirm the bodies.");
  };

  useEffect(() => {
    if (!v) return;
    setDrafts(Object.fromEntries(v.bodies.map((b) => [b.index, initDraft(b, "")])));
    if (v.confirm) setOrient(v.confirm.apply_orientation);
  }, [v?.upload_id, v?.status, v?.confirm?.confirmed_at]); // eslint-disable-line

  useEffect(() => {          // a Skip / Include done from a thumbnail, the Material table or the viewer arrives here as a new server state: follow it
    if (!v) return;
    setDrafts((d) => {
      let n = d;
      for (const b of v.bodies) {
        const inc = b.state?.include;
        if (inc !== undefined && lastSrv.current[b.index] !== undefined && lastSrv.current[b.index] !== inc && d[b.index]) { if (n === d) n = { ...d }; n[b.index] = { ...d[b.index], include: inc }; }
        if (inc !== undefined) lastSrv.current[b.index] = inc;
      }
      return n;
    });
  }, [v]);
  const skipRows = useMemo(() => (v?.bodies ?? []).map((b) => ({ index: b.index, skipped: !!b.state?.skipped, included: !!b.state?.include })), [v]);
  const skippedSig = useMemo(() => skippedSignature(skipRows), [skipRows]);
  const isSkipped = (i: number) => !!v?.bodies.find((b) => b.index === i)?.state?.skipped;

  const rows = useMemo(() => applyFilter((v?.bodies ?? []).map((b) => ({ ...b, skipped: !!b.state?.skipped })), skipFilter).filter((b) => {
    const d = drafts[b.index];
    if (roleF && b.role.role !== roleF && d?.role !== roleF) return false;
    if (statusF && b.status !== statusF) return false;
    if (q && !(b.label + " " + b.name).toLowerCase().includes(q.toLowerCase())) return false;
    return true;
  }), [v, drafts, roleF, statusF, q, skipFilter]);

  const set = (i: number, patch: Partial<Draft>) => setDrafts((d) => ({ ...d, [i]: { ...d[i], ...patch } }));
  const applyBulk = (targets: number[]) => setDrafts((d) => {
    const n = { ...d };
    for (const i of targets) n[i] = { ...n[i], ...(bulk.role ? { role: bulk.role } : {}), ...(bulk.material_id ? { material_id: bulk.material_id } : {}),
                                       ...(bulk.process_family ? { process_family: bulk.process_family } : {}) };
    return n;
  });
  const totals = useMemo(() => {
    let g = 0, partial = 0;
    for (const b of v?.bodies ?? []) {
      const d = drafts[b.index];
      if (!d || !d.include) continue;
      const m = estMassG(b, { ...d, material_id: d.material_id || defMat }, mats);
      if (m === null) partial++; else g += m;
    }
    return { g, partial };
  }, [v, drafts, defMat, mats]);

  const submit = useMutation({
    mutationFn: () => {
      const bodies: AsmBodyIn[] = (v?.bodies ?? []).map((b) => {
        const d = drafts[b.index];
        return { index: b.index, role: d.role, material_id: d.material_id || null, include: d.include, accept_volume: d.accept_volume && b.status === "INVALID",
                 process_family: d.process_family || null };
      });
      return api.confirmBodies(uid, { confirmed_by: who.trim(), apply_orientation: orient, default_material_id: defMat || null, bodies });
    },
    onSuccess: (nv) => {
      qc.invalidateQueries({ queryKey: ["upload", uid] }); qc.invalidateQueries({ queryKey: ["bodies", uid] }); qc.invalidateQueries({ queryKey: ["parts", uid] });
      saveTech(nv.bodies.filter((b) => b.part_no && techSel[b.index] && tch?.current[b.part_no]?.technique_id !== techSel[b.index])
        .map((b) => ({ part_no: b.part_no as string, technique_id: techSel[b.index] })));
    },
  });

  if (!up) return <p>Loading...</p>;
  if (up.status === "FAILED") return <div className="alert bad">{up.error?.code}: {up.error?.message} {up.error?.hint}</div>;
  if (!ready) return <div className="alert warn" data-testid="asm-wait">Reading {up.filename} body by body ({up.status.toLowerCase()})... Large assemblies (thousands of faces) take about a minute; this page updates by itself.
    <ProgressBanner t="upload" id={uid} analysis="ingest" active={["UPLOADED", "INGESTING"].includes(up.status)} /></div>;
  if (error) return <div className="alert bad">{(error as any).message}</div>;
  if (!v) return <p>Loading bodies...</p>;
  const allSel = rows.length > 0 && rows.every((b) => sel.has(b.index));
  const toggleAll = () => setSel((s) => { const n = new Set(s); rows.forEach((b) => (allSel ? n.delete(b.index) : n.add(b.index))); return n; });

  return (
    <>
      <p><Link to={`/projects/${up.project_id}`}>&larr; Project</Link></p>
      <h1>Assembly - {up.filename}</h1>
      <p className="muted">Each body was read on its own. Roles below are geometric proposals: nothing is used until you confirm. Your file is stored unchanged; every repair is listed.</p>
      {v.status === "AWAITING_CONFIRMATION" && <div className="alert warn" data-testid="asm-preview-link"><Link to={`/uploads/${uid}/view`}>Preview the bodies in 3D</Link> to check the orientation and nose direction before you confirm.</div>}
      {v.status === "READY" && <div className="alert ok">Confirmed by {v.confirm?.confirmed_by}. <Link to={`/uploads/${uid}/view`}>Open the assembly in the viewer</Link> (part tree, hide/show, transparency) or <Link to={`/projects/${up.project_id}/mass`}>see the mass roll-up</Link>.</div>}
      {v.status === "PUBLISHING" && <div className="alert warn">Building parts, mass and the 3D model...</div>}
      {v.warnings.map((w, i) => <div key={i} className="alert warn">{w}</div>)}
      <Summary v={v} totalG={totals.g} partial={totals.partial} />
      <Findings v={v} />
      <MaterialAssignment uid={uid} roles={v.roles} processFamilies={v.process_families} pfLabel={PF_LABEL} />

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Bodies</h2>
        <div className="row" style={{ flexWrap: "wrap", gap: 8, marginBottom: 8 }}>
          <input placeholder="Search label or name" aria-label="Search bodies" value={q} onChange={(e) => setQ(e.target.value)} />
          <select aria-label="Filter by role" value={roleF} onChange={(e) => setRoleF(e.target.value)}>
            <option value="">All roles</option>{v.roles.map((r) => <option key={r.id} value={r.id}>{r.label} ({v.summary.roles[r.id] ?? 0} proposed)</option>)}
          </select>
          <select aria-label="Filter by status" value={statusF} onChange={(e) => setStatusF(e.target.value)}>
            <option value="">All statuses</option>{["OK", "REPAIRED", "OPEN_SURFACE", "INVALID"].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <span className="muted">{rows.length} shown, {sel.size} selected</span>
        </div>
        <SkipBar rows={skipRows} sel={sel} filter={skipFilter} onFilter={setSkipFilter} onClear={() => setSel(new Set())} />
        <div className="row" style={{ flexWrap: "wrap", gap: 8, marginBottom: 8 }} aria-label="Bulk apply">
          <b>Bulk:</b>
          <select aria-label="Bulk role" value={bulk.role} onChange={(e) => setBulk({ ...bulk, role: e.target.value })}>
            <option value="">(keep role)</option>{v.roles.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select>
          <select aria-label="Bulk material" value={bulk.material_id} onChange={(e) => setBulk({ ...bulk, material_id: e.target.value })}>
            <option value="">(keep material)</option>{mats.map((m) => <option key={m.id} value={m.id}>{m.id} ({m.family}, {m.density_kg_m3} kg/m3)</option>)}</select>
          <select aria-label="Bulk process family" value={bulk.process_family} onChange={(e) => setBulk({ ...bulk, process_family: e.target.value })}>
            <option value="">(keep process)</option>{v.process_families.map((p) => <option key={p} value={p}>{PF_LABEL[p] ?? p}</option>)}</select>
          <button className="sm" disabled={!sel.size} onClick={() => applyBulk([...sel])}>Apply to selected ({sel.size})</button>
          <button className="sm" disabled={!rows.length} onClick={() => applyBulk(rows.map((b) => b.index))}>Apply to all shown ({rows.length})</button>
          <button className="sm" onClick={() => setSel(new Set())}>Clear selection</button>
        </div>
        <div className="row" style={{ gap: 8, marginBottom: 8 }}>
          <label>Default material for bodies without one{" "}
            <select aria-label="Default material" value={defMat} onChange={(e) => setDefMat(e.target.value)}>
              <option value="">(none - mass stays unknown)</option>{mats.map((m) => <option key={m.id} value={m.id}>{m.id} ({m.family})</option>)}</select></label>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table data-testid="asm-table">
            <thead><tr>
              <th><input type="checkbox" aria-label="Select all shown" checked={allSel} onChange={toggleAll} /></th>
              <th aria-label="Preview">3D</th><th>Body</th><th>Proposed role</th><th>Role</th><th>Material</th><th>Process</th><th>Technique</th><th>Skip</th>
              <th className="num">Volume [cm3]</th><th>Size [mm]</th><th>Status</th><th>Mirror</th><th className="num">Mass [g]</th><th />
            </tr></thead>
            <tbody>
              {rows.map((b) => {
                const d = drafts[b.index];
                if (!d) return null;
                const est = estMassG(b, { ...d, material_id: d.material_id || defMat }, mats);
                const srv = b.mass?.mass_g;
                return (
                  <Fragment key={b.index}>
                    <tr data-testid={`body-${b.label}`} className={(sel.has(b.index) ? "sel" : "") + (b.skipped ? " sk-row-skipped" : "")}>
                      <td><input type="checkbox" aria-label={`Select ${b.label}`} checked={sel.has(b.index)} onChange={() => setSel((s) => { const n = new Set(s); n.has(b.index) ? n.delete(b.index) : n.add(b.index); return n; })} /></td>
                      <td className="pt-cell"><PartThumb {...thumbSource(uid, v.status, b, skippedSig)} size={44} partClass={b.role.role} name={b.name}
                        role={b.role.label} bboxMm={b.bbox_mm} massG={b.mass?.mass_g} eager={b.index < 300} selected={sel.has(b.index)} skipped={b.skipped}
                        actions={v.status === "PUBLISHING" ? undefined : sk.thumbActions(b.index, b.label, b.skipped)} /></td>
                      <td title={b.name}><b>{b.label}</b>{b.skipped && <> <SkippedChip /></>}{b.part_no && <div className="muted">{b.part_no}</div>}{b.name_source === "file" && <div className="muted">{b.name}</div>}</td>
                      <td title={b.role.reason}>{b.role.label} <span className={"chip " + (b.role.confidence_label === "high" ? "ok" : b.role.confidence_label === "medium" ? "" : "warn")}>{Math.round(b.role.confidence * 100)}%</span>
                        <div className="muted" style={{ fontSize: 11, maxWidth: 280 }}>{b.role.reason}</div></td>
                      <td><select aria-label={`Role ${b.label}`} value={d.role} onChange={(e) => set(b.index, { role: e.target.value })}>
                        {v.roles.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select>{d.role !== b.role.role && <div className="muted">override</div>}</td>
                      <td><select aria-label={`Material ${b.label}`} value={d.material_id} onChange={(e) => set(b.index, { material_id: e.target.value })}>
                        <option value="">{defMat ? `(default: ${defMat})` : "(none)"}</option>{mats.map((m) => <option key={m.id} value={m.id}>{m.id}</option>)}</select></td>
                      <td><select aria-label={`Process ${b.label}`} value={d.process_family} onChange={(e) => set(b.index, { process_family: e.target.value })}>
                        <option value="">-</option>{v.process_families.map((p) => <option key={p} value={p}>{PF_LABEL[p] ?? p}</option>)}</select>
                        {b.suggested_process && d.process_family !== b.suggested_process.process_family && <div className="muted" style={{ fontSize: 11 }} title={b.suggested_process.reason}>
                          suggested: <button className="sm" data-testid={`suggest-${b.label}`} onClick={() => set(b.index, { process_family: b.suggested_process!.process_family })}>{b.suggested_process.label}</button></div>}</td>
                      <td>{(() => {
                        const cls = UPLOAD_CLASS[d.role];
                        const cur = techSel[b.index] ?? (b.part_no ? tch?.current[b.part_no]?.technique_id : undefined) ?? "";
                        const fams = [...new Set((cat?.techniques ?? []).map((t) => t.process_family))];
                        return <select aria-label={`Technique ${b.label}`} value={cur} onChange={(e) => pickTech(b, e.target.value)} title="Sets the process family; saved with your name">
                          <option value="">-</option>
                          {fams.map((f) => <optgroup key={f} label={PF_LABEL[f] ?? f}>
                            {(cat?.techniques ?? []).filter((t) => t.process_family === f && (!cls || t.applies_to.includes(cls))).map((t) =>
                              <option key={t.id} value={t.id}>{t.label} ({VERDICT_LABEL[t.verdict].toLowerCase()} at {cat!.volume_per_month.toLocaleString()}/mo)</option>)}
                          </optgroup>)}
                        </select>;
                      })()}{b.part_no && tch?.current[b.part_no] && <div className="muted">by {tch.current[b.part_no].by}</div>}</td>
                      <td className="sk-keep"><SkipToggle index={b.index} label={b.label} skipped={isSkipped(b.index)} /></td>
                      <td className="num">{b.volume_cm3 === null ? <span className="muted">none</span> : b.volume_cm3.toFixed(2)}</td>
                      <td>{b.box_dims_mm.map((x) => x.toFixed(0)).join(" x ")}</td>
                      <td><span className={"badge " + (STATUS_TONE[b.status] ?? "")}>{b.status}</span>
                        {b.duplicate_of !== null && <div className="muted">duplicate of B{String(b.duplicate_of + 1).padStart(3, "0")}</div>}
                        {b.status === "INVALID" && <label className="muted"><input type="checkbox" checked={d.accept_volume} onChange={(e) => set(b.index, { accept_volume: e.target.checked })} /> accept volume</label>}</td>
                      <td>{b.mirror ? <span title={`plane ${b.mirror.axis} = ${b.mirror.plane_mm} mm`}>{b.mirror.partner_label}</span> : "-"}</td>
                      <td className="num">{srv != null ? srv.toFixed(1) : est !== null ? <span title="estimate from the selected material">~{est.toFixed(1)}</span> : "-"}</td>
                      <td><button className="sm" onClick={() => setOpen(open === b.index ? null : b.index)} aria-label={`Details ${b.label}`}>{b.issues.length + b.changes.length ? `${b.issues.length + b.changes.length} note(s)` : "info"}</button></td>
                    </tr>
                    {open === b.index && <tr><td colSpan={14}>
                      <div className="muted">{b.source_type}, {b.n_faces} faces, area {(b.area_mm2 / 100).toFixed(1)} cm2, centroid [{b.centroid_mm.map((x) => fmt(x)).join(", ")}] mm, {b.mesh_triangles} triangles</div>
                      {b.changes.map((c, i) => <div key={i}><b>{c.code}</b>: {c.detail} <span className="muted">[{c.rule_id}]</span></div>)}
                      {b.issues.map((x, i) => <div key={i} className={"alert " + (x.severity === "FAIL" ? "bad" : "warn")}><b>{x.code}</b>: {x.message} <div className="muted">{x.hint} [{x.rule_id}]</div></div>)}
                      {b.free_edges && b.free_edges.count > 0 && <table><thead><tr><th>Free edge mid-point [mm]</th><th className="num">Length [mm]</th><th>Face</th></tr></thead><tbody>
                        {b.free_edges.edges.map((e, i) => <tr key={i}><td>[{e.mid_mm.map((x) => x.toFixed(1)).join(", ")}]</td><td className="num">{fmt(e.length_mm)}</td><td>#{e.face_index} {e.face_type}</td></tr>)}
                        {b.free_edges.count > b.free_edges.listed && <tr><td colSpan={3} className="muted">... {b.free_edges.count - b.free_edges.listed} more</td></tr>}</tbody></table>}
                      <div className="muted">Features: {JSON.stringify(b.role.features)}</div>
                    </td></tr>}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
        <DeletedBodies deleted={v.deleted ?? []} />
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Confirm</h2>
        <label><input type="checkbox" checked={orient} onChange={(e) => setOrient(e.target.checked)} /> Move to aircraft axes (X aft, Y starboard, Z up) using the proposed axes above</label>
        <p><label>Your name <input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Confirmed by" /></label></p>
        <p><button className="primary" disabled={!who.trim() || submit.isPending || v.status === "PUBLISHING"} onClick={() => submit.mutate()}>
          {v.status === "READY" ? "Re-confirm and rebuild parts" : "Confirm roles and build parts"}</button></p>
        {submit.error && <div className="alert bad" role="alert">{(submit.error as any).message}</div>}
        {techMsg && <div className="alert warn" data-testid="tech-msg">{techMsg}</div>}
        <p className="muted">Each included body becomes a part (ASM-nnn-Bxxx). Mass = volume x density (+ allowance) of the material rule. Open surfaces and unaccepted invalid bodies are listed but excluded from mass. Design generation works on single wing / tail / fuselage files, not on a whole assembly.</p>
      </div>
    </>
  );
}
