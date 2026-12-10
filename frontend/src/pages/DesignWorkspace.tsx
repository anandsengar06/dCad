import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { PrinterIcon } from "../components/Art";
import { QuantitySentence, useProjectQuantity } from "../simple/Quantity";
import { overrideWords } from "../simple/qtyWords";
import TechniquePicker, { isUsable } from "../components/TechniquePicker";
import { CLASS_LABEL, techApi, VERDICT_LABEL } from "../techniquesApi";

/** The person's last technique and volume on this computer (browser storage; a convenience only - the design records what was used). */
const LAST_KEY = "dronecad.newDesign.last";
function readLast(): { technique_id?: string; volume?: string } {
  try { return JSON.parse(localStorage.getItem(LAST_KEY) ?? "{}") ?? {}; } catch { return {}; }
}
function writeLast(v: { technique_id?: string; volume?: string }) {
  try { localStorage.setItem(LAST_KEY, JSON.stringify({ ...readLast(), ...v })); } catch { /* storage blocked: nothing to remember */ }
}

export default function DesignWorkspace() {
  const uid = Number(useParams().uid);
  const nav = useNavigate();
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid) });
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const [method, setMethod] = useState("print");
  const [printer, setPrinter] = useState("");
  const [material, setMaterial] = useState("");
  const [auto, setAuto] = useState(true);
  const [segments, setSegments] = useState(2);
  const [qr, setQr] = useState(true);
  const [customInfill, setCustomInfill] = useState(false);
  const [infill, setInfill] = useState(15);
  const [who, setWho] = useState("");
  const [fuse, setFuse] = useState("");
  const [wingX, setWingX] = useState("");
  const [technique, setTechnique] = useState("");                 // techniques.yaml id; its generator sets `method`
  const [picked, setPicked] = useState(false);
  const [last] = useState(readLast);
  const [vol, setVol] = useState(last.volume && Number(last.volume) > 0 ? last.volume : "1000");
  const [why, setWhy] = useState<"quantity" | "last" | "best" | "only" | "">("");
  const [draftFix, setDraftFix] = useState(false);
  const pq = useProjectQuantity(up?.project_id, up?.confirm?.part_class ?? up?.ingest?.analysis?.part_class ?? null);   // docs/MONTHLY_QUANTITY.md; not set = as before
  const qtyPick = pq.units ? pq.rec?.make_with?.id ?? null : null;
  const vpm = pq.units ?? (Number(vol) > 0 ? Number(vol) : null);
  const { data: cat, error: catError } = useQuery({ queryKey: ["techniques", "upload", uid, vpm, up?.status], enabled: !!up,
    queryFn: () => techApi.catalogue({ volume_per_month: vpm, upload_id: up?.status === "READY" ? uid : null }) });
  useEffect(() => {    // until the person picks: their last choice (if DroneCAD can generate it for this part), else the best SUITABLE technique it can generate
    if (!cat || picked) return;
    const usable = cat.techniques.filter(isUsable);
    const byQty = qtyPick ? usable.find((t) => t.id === qtyPick) : undefined;
    const prev = !pq.units && last.technique_id ? usable.find((t) => t.id === last.technique_id) : undefined;
    const suitable = usable.find((t) => t.verdict !== "not_suitable");
    const t = byQty ?? prev ?? suitable ?? usable[0];
    if (t) { setTechnique(t.id); setMethod(t.generator_method); setWhy(byQty ? "quantity" : prev ? "last" : suitable ? "best" : "only"); }
  }, [cat, picked, last.technique_id, qtyPick, pq.units]); // eslint-disable-line
  const sel = cat?.techniques.find((t) => t.id === technique);
  const { data: proj } = useQuery({ queryKey: ["project", up?.project_id], queryFn: () => api.project(up!.project_id), enabled: !!up });
  const fuselages = (proj?.uploads ?? []).filter((u) => u.id !== uid && u.status === "READY" && u.confirm?.part_class === "fuselage");
  const isWing = up?.confirm?.part_class === "wing" || up?.confirm?.part_class === "horizontal_tail";
  const pr = rules?.printers.find((p) => p.id === (printer || rules.printers.find((x) => x.default)?.id));
  useEffect(() => { if (rules && !printer) setPrinter(rules.printers.find((p) => p.default)?.id ?? rules.printers[0].id); }, [rules]); // eslint-disable-line
  useEffect(() => { if (pr && !pr.supported_materials.includes(material)) setMaterial(pr.supported_materials[0]); }, [pr?.id]); // eslint-disable-line
  const go = useMutation({
    mutationFn: () => api.createDesign(uid, { method, technique_id: technique || null, printer_id: method === "print" ? printer : null, material_id: method === "print" ? material : null, segments: auto ? null : segments,
      infill_pct: customInfill ? infill : null, quick_release: method === "print" && qr, created_by: who.trim(),
      fuselage_upload_id: fuse ? Number(fuse) : null, wing_x_mm: fuse && wingX !== "" ? Number(wingX) : null,
      ...(method === "epp_moulded" ? { volume_per_month: vpm, draft_fix: draftFix } : {}) }),
    onSuccess: (d) => { writeLast({ technique_id: technique || undefined, volume: vol }); nav(`/designs/${d.id}`); },
  });
  const a = up?.ingest?.analysis;
  return (
    <>
      <p><Link to={`/projects/${up?.project_id ?? ""}`}>&larr; Project</Link></p>
      <div className="pagehead">
        <div><div className="eyebrow">Design workspace</div><h1>New design</h1>
          <p>{up?.filename}{a ? <> - {a.part_class.replace("_", " ")}{(up?.params_mm ?? a.params).semispan_mm ? `, span ${(up?.params_mm ?? a.params).semispan_mm} mm` : ""}</> : null}</p></div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>1. Manufacturing technique</h2>
        <div className="volbox">
          {pq.units ? <span data-testid="dw-project-qty"><b>Aircraft per month: {pq.units.toLocaleString()}</b> (the project's monthly quantity; change it on the <Link to={`/projects/${up?.project_id}?qty=1`}>project page</Link>)</span>
            : <><label className="row"><b>Aircraft per month</b> <input type="number" min={1} step={100} value={vol} onChange={(e) => { setVol(e.target.value); writeLast({ volume: e.target.value }); }} aria-label="Aircraft per month" style={{ width: 130 }} /></label>
              <span>The recommendation depends on this number: each technique is rated Recommended, Possible or Not suitable for this volume and part.</span></>}
        </div>
        {pq.units && pq.rec && <QuantitySentence rec={pq.rec} placeholder={pq.placeholder} chosenNote={sel ? overrideWords(pq.rec, sel.id, sel.label) : null} />}
        {sel && !picked && why && <p className="tq-pre" data-testid="tq-preselected">Pre-selected: <b>{sel.label}</b> ({VERDICT_LABEL[sel.verdict]}) - {why === "quantity" ? "the process for the project's monthly quantity (see the sentence above)" : why === "last"
          ? "your last choice on this computer"
          : why === "best" ? "the best suitable technique DroneCAD can generate for this part at this volume"
          : "no technique DroneCAD can generate is suitable at this volume; this is the closest one"}. Click another card to change it.</p>}
        <p className="muted">Sorted by how well each technique suits {vpm ? vpm.toLocaleString() : "the default"} aircraft per month
          {cat?.part_class ? <> for a {CLASS_LABEL[cat.part_class]?.toLowerCase() ?? cat.part_class}</> : null}
          {cat?.part?.extents_mm ? <> of {cat.part.extents_mm.map((x) => x.toFixed(0)).join(" x ")} mm (checked against each process envelope)</> : null}.
          {" "}<Link to="/techniques">Compare all techniques</Link></p>
        {catError && <div className="alert bad">{(catError as any).message}</div>}
        <TechniquePicker cat={cat} value={technique} method={method} onPick={(t) => { setPicked(true); setTechnique(t.id); setMethod(t.generator_method); writeLast({ technique_id: t.id }); }} />
      </div>

      {method === "epp_moulded" && (
        <div className="card soft">
          <h2>EPP moulded</h2>
          <p style={{ marginTop: 0 }}>Two steam-chest moulded EPP shells split at mid-thickness (lifting surfaces) or on the centre plane (fuselage sections), a carbon spar tube in a moulded channel,
            a plastic root fitting, push-fit pockets with plastic covers for the components you install later, and foam control surfaces with a tape hinge. Every shell runs through the moulding
            checks (draft, bead-foam wall, fill guns, shrink, tooling) at the volume above. Rule checks only: not a mould design.</p>
          <label className="row"><input type="checkbox" checked={draftFix} onChange={(e) => setDraftFix(e.target.checked)} aria-label="Draft correction" />
            Ask the moulding module for its derived draft-corrected copy (recorded only; the design geometry is never changed)</label>
        </div>
      )}

      {method === "foam_plastic" && (
        <div className="card soft">
          <h2>Foam core wing</h2>
          <p style={{ margin: 0 }}>Glass skins over a foam core, cut by hot wire in pieces between laser-cut plywood ribs, with the carbon spar through everything. You get kerf-compensated wire paths, rib DXF flat patterns, a ply schedule and a BOM. Printed fittings and hinges come with component integration.</p>
        </div>
      )}
      {method === "composite" && (
        <div className="card soft">
          <h2>Composite panel</h2>
          <p style={{ margin: 0 }}>Glass skins split at the chord line (two-part mould), carbon rear spar (web and caps), carbon ribs with lightening holes, carbon spar tube. Laminate thicknesses, ply angles, rib spacing and draft come from the rule set; the ply schedule and mould split lines are exported.</p>
        </div>
      )}
      {method === "print" && <>
      <div className="card">
        <h2>2. Printer</h2>
        <div className="tiles">
          {rules?.printers.map((p) => (
            <button key={p.id} className={"tile " + (p.id === printer ? "on" : "")} onClick={() => setPrinter(p.id)} aria-pressed={p.id === printer}>
              <div className="row" style={{ gap: 8 }}><PrinterIcon /><b>{p.model}</b></div>
              <span>{p.build_volume_mm.join(" x ")} mm</span>
              <span>{p.enclosed ? "Enclosed" : "Open frame"} - {p.nozzle_diameter_mm} mm {p.nozzle_material.replace("_", " ")}</span>
            </button>
          ))}
        </div>
        <p className="muted" style={{ marginBottom: 0 }}>The wing is split into the fewest segments that fit this printer's build volume, cut on the rib grid.</p>
      </div>

      <div className="grid2">
        <div className="card">
          <h2>3. Material</h2>
          <div className="row">
            {pr?.supported_materials.map((m) => (
              <button key={m} className={"tile " + (m === material ? "on" : "")} style={{ minWidth: 110 }} onClick={() => setMaterial(m)} aria-pressed={m === material}>
                <b>{m.toUpperCase()}</b><span>{rules?.materials.find((x) => x.id === m)?.density_kg_m3} kg/m3</span>
              </button>
            ))}
          </div>
          <p className="muted" style={{ marginBottom: 0 }}>Only filaments allowed on this printer in the rule set are offered.</p>
        </div>
        <div className="card">
          <h2>4. Options</h2>
          <label className="row"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Segments: automatic (fewest that fit)</label>
          {!auto && <div className="row" style={{ marginTop: 8 }}><input type="number" min={1} max={40} value={segments} onChange={(e) => setSegments(Number(e.target.value))} aria-label="Segments" style={{ width: 90 }} /> segments</div>}
          {method === "print" && <label className="row" style={{ marginTop: 12 }}><input type="checkbox" checked={qr} onChange={(e) => setQr(e.target.checked)} aria-label="Quick-release joints" /> <span style={{ flex: 1, minWidth: 240 }}>Plug-and-play: tool-free quick-release pin at every segment joint (JNT-QR-001){fuse ? " and at the wing root inside the fuselage (JNT-QR-002, with an access hatch JNT-ACC-001; needs 2 or more wing segments)" : ""}</span></label>}
          <label className="row" style={{ marginTop: 12 }}><input type="checkbox" checked={customInfill} onChange={(e) => setCustomInfill(e.target.checked)} /> Custom infill (rule default {rules?.print_defaults.infill_pct}%)</label>
          {customInfill && <div className="row" style={{ marginTop: 8 }}><input type="range" min={0} max={100} value={infill} onChange={(e) => setInfill(Number(e.target.value))} aria-label="Infill" /> <b>{infill}%</b></div>}
          <p className="muted" style={{ marginBottom: 0 }}>Infill only affects the estimated mass of the thick bulkheads; set the real value in your slicer.</p>
        </div>
      </div>

      </>}
      {method === "print" && isWing && fuselages.length > 0 && (
        <div className="card">
          <h2>5. Mount on a fuselage <span className="chip">optional</span></h2>
          <div className="row">
            <select value={fuse} onChange={(e) => setFuse(e.target.value)} aria-label="Fuselage">
              <option value="">Wing only (no fuselage)</option>
              {fuselages.map((f) => <option key={f.id} value={f.id}>{f.filename}</option>)}
            </select>
            {fuse && <label className="row">Wing leading edge at x <input type="number" step="1" placeholder="centred" value={wingX} onChange={(e) => setWingX(e.target.value)} aria-label="Wing x" style={{ width: 100 }} /> mm</label>}
          </div>
          <p className="muted" style={{ marginBottom: 0 }}>Builds the seat pad, spar sleeve and boss, bolts with heat-set inserts and alignment pins from the wing-to-fuselage joint rules, and checks the whole assembly for interference. With quick-release ticked, the root bolts are replaced by one tool-free cross pin reached through an access hatch.</p>
        </div>
      )}

      <div className="card row between">
        <label className="row">Your name <input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Created by" /></label>
        <div className="row">
          {go.error && <span className="alert bad" role="alert" style={{ margin: 0 }}>{(go.error as any).message}</span>}
          <button className="accent" disabled={!who.trim() || (method === "print" && (!printer || !material)) || go.isPending || up?.status !== "READY"} onClick={() => go.mutate()}>Generate design</button>
        </div>
      </div>
      {up && up.status !== "READY" && <div className="alert warn">Confirm the geometry first. <Link to={`/uploads/${uid}/confirm`}>Review geometry</Link></div>}
    </>
  );
}
