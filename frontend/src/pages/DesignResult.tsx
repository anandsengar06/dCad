import { useTab } from "../useTab";
import MountsTab from "../components/MountsTab";
import RecoveryTab from "../components/RecoveryTab";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, Design, DesignPart, Finding, allFindings, findingCounts } from "../api";
import ReleasePanel from "../components/ReleasePanel";
import { RELEASE_LABEL, STATE_CHIP } from "../auth";
import DownloadPackage from "../components/DownloadPackage";
import BalanceTab from "../components/BalanceTab";
import ProductionTab from "../components/ProductionTab";
import AssemblyTab from "../components/AssemblyTab";
import MouldingTab from "../components/MouldingTab";
import QualityTab from "../components/QualityTab";
import CncTab from "../components/CncTab";
import EppTab from "../components/EppTab";
import NextSteps from "../components/NextSteps";
import PartCountTab from "../components/PartCountTab";
import HelpLink from "../components/HelpLink";
import BomTab from "../components/BomTab";
import HarnessTab from "../components/HarnessTab";
import KeepoutTab from "../components/KeepoutTab";
import DeleteDialog from "../components/DeleteDialog";
import { can, useMe } from "../auth";
import PartThumb from "../previews/PartThumb";
import { MakeStatusList } from "../simple/AssemblyMake";
import { FixBanner, FixButton, FixSheet, useFixes } from "../simple/FixIt";
import { fixesForFinding } from "../fixApi";
import HowToFix from "../components/HowToFix";
import WingtipTab from "../components/WingtipTab";

const ACTIVE = new Set(["QUEUED", "GENERATING"]);
const KIND: Record<string, string> = { print_segment: "Printed", spar_tube: "Purchased", dowel_pin: "Purchased", fastener: "Purchased", component: "Purchased", spar_sleeve: "Purchased", skin: "Laminate", spar_cap: "Laminate", spar_web: "Laminate", rib: "Laminate", foam_core: "Foam",
  foam_shell: "EPP moulded", control_surface: "EPP moulded", root_fitting: "Plastic", hatch_cover: "Plastic" };
const g = (v: number | null | undefined) => (v == null ? "-" : v >= 1000 ? `${(v / 1000).toFixed(2)} kg` : `${v.toFixed(1)} g`);

function Kpi({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return <div className="kpi"><div className="eyebrow">{label}</div><div className="v">{value}</div>{sub && <div className="s">{sub}</div>}</div>;
}

function PartsTab({ parts, did }: { parts: DesignPart[]; did: number }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="card" style={{ padding: 4 }}>
      <table><thead><tr><th aria-label="Preview">3D</th><th>Item and name</th><th>Type</th><th>Material</th><th className="num">Mass</th><th>Features</th></tr></thead><tbody>
        {[...parts].sort((a, b) => (a.item ?? "").localeCompare(b.item ?? "", undefined, { numeric: true })).map((p, i) => (
          <>
            <tr key={p.part_no} onClick={() => setOpen(open === p.part_no ? null : p.part_no)} style={{ cursor: "pointer" }}>
              <td className="pt-cell"><PartThumb glbUrl={api.designGlbUrl(did)} partNo={p.part_no} size={44} partClass={p.kind} name={p.label ?? p.name} role={KIND[p.kind] ?? p.kind} bboxMm={p.bbox_mm} massG={p.mass_g} eager={i < 300} /></td>
              <td><span className="mono muted">{p.item}</span> <b>{p.label ?? p.part_no}</b><div className="muted">{p.assembly ? `${p.assembly} · ${p.subgroup} · ` : ""}<span className="mono">{p.part_no}</span></div></td>
              <td><span className={"chip " + (p.standard ? "" : "accent")}>{KIND[p.kind] ?? p.kind}</span></td>
              <td>{p.material_id.toUpperCase()}<div className="muted">{p.material_rule_id}</div></td>
              <td className="num"><b>{g(p.mass_g)}</b>{p.qty > 1 && <div className="muted">x{p.qty}</div>}</td>
              <td>{p.features.length} <span className="muted">{open === p.part_no ? "hide" : "show"}</span></td>
            </tr>
            {open === p.part_no && (
              <tr key={p.part_no + "x"}><td colSpan={6} style={{ background: "var(--softer)" }}>
                <div className="muted" style={{ marginBottom: 8 }}>{p.mass_note}</div>
                <table><thead><tr><th>Feature</th><th>Rule</th><th>Parameters</th></tr></thead><tbody>
                  {Object.entries(p.features.reduce<Record<string, { n: number; f: DesignPart["features"][0] }>>((a, f) => { const k = f.kind + f.rule_id; a[k] = a[k] ? { n: a[k].n + 1, f: a[k].f } : { n: 1, f }; return a; }, {})).map(([k, { n, f }]) => (
                    <tr key={k}><td>{f.kind.replace("_", " ")} {n > 1 && <span className="muted">x{n}</span>}</td><td><code>{f.rule_id}</code> v{f.rule_version}</td>
                      <td className="muted">{Object.entries(f.params).map(([a, b]) => `${a}: ${b}`).join(", ")}</td></tr>
                  ))}
                </tbody></table>
              </td></tr>
            )}
          </>
        ))}
      </tbody></table>
    </div>
  );
}

function ValidationTab({ findings, did }: { findings: Finding[]; did: number }) {
  const [f, setF] = useState<string>("ALL");
  const fx = useFixes(did, true).data;
  const [sheet, setSheet] = useState<{ ids: string[]; all: boolean } | null>(null);
  const list = findings.filter((x) => f === "ALL" || x.status === f);
  const order = { FAIL: 0, WARN: 1, PASS: 2 } as const;
  return (
    <div className="card">
      <HelpLink to="generate-and-validate" label="Validation" />
      <div className="row" style={{ marginBottom: 8 }}>
        {["ALL", "FAIL", "WARN", "PASS"].map((s) => <button key={s} className={"sm " + (f === s ? "primary" : "")} onClick={() => setF(s)}>{s} {s !== "ALL" && findings.filter((x) => x.status === s).length}</button>)}
        {fx && fx.fix_all.fix_ids.length >= 2 && <button className="fx-btn" data-testid="fix-all" onClick={() => setSheet({ ids: fx.fix_all.fix_ids, all: true })}>Fix all that can be fixed ({fx.fix_all.fix_ids.length})</button>}
      </div>
      {fx && fx.fixes.length > 0 && <p className="muted" style={{ fontSize: 13 }}>Fix it makes a corrected copy as a new version (v{fx.number} and your file stay unchanged) and runs every check again.</p>}
      {sheet && fx && <FixSheet view={fx} ids={sheet.ids} all={sheet.all} onClose={() => setSheet(null)} />}
      {[...list].sort((a, b) => order[a.status] - order[b.status]).map((x, i) => (
        <div className="finding" key={i}>
          <span className={"badge " + x.status}>{x.status}</span>
          <div>
            <div><b>{x.check}</b> {x.rule_id && <code>{x.rule_id}{x.rule_version ? ` v${x.rule_version}` : ""}</code>}</div>
            <div>{x.message}</div>
            {x.suggested_fix && x.status !== "PASS" && <div className="fix">Fix: {x.suggested_fix}</div>}
          </div>
          <div className="row" style={{ gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
            <FixButton compact fixes={fixesForFinding(fx, x)} onOpen={(ids) => setSheet({ ids, all: false })} />
            {x.status !== "PASS" && fixesForFinding(fx, x).length === 0 && <HowToFix check={x.check} message={x.message} ruleId={x.rule_id} suggested={x.suggested_fix} partNo={x.part_no} />}
            {x.part_no && <Link className="btn sm" to={`/designs/${did}/view?part=${x.part_no}`}>Show in 3D</Link>}
          </div>
        </div>
      ))}
    </div>
  );
}

function ComponentsTab({ d }: { d: Design }) {
  const nav = useNavigate();
  const { data: defs } = useQuery({ queryKey: ["components"], queryFn: api.components });
  const prevId = d.options?.previous_design_id as number | undefined;
  const { data: prev } = useQuery({ queryKey: ["design", prevId], queryFn: () => api.design(prevId!), enabled: !!prevId });
  const placed = d.summary?.components ?? [];
  const current = (d.options?.components as any[] | undefined) ?? [];
  const [cid, setCid] = useState(""); const [label, setLabel] = useState("");
  const isFus0 = (d.summary as any)?.section === "fuselage";
  const [span, setSpan] = useState(isFus0 ? 50 : 22); const [chord, setChord] = useState(isFus0 ? 50 : 45); const [rot, setRot] = useState(false);
  const [ret, setRet] = useState<"screws" | "snap" | "auto">("auto");   // default: snap-fit where the JNT-SNP-001 check passes, otherwise screws
  const mut = useMutation({ mutationFn: (list: unknown[]) => api.setComponents(d.id, list, "web"), onSuccess: (nd) => nav(`/designs/${nd.id}`) });
  const isFus = (d.summary as any)?.section === "fuselage";
  const wingOnly = (defs ?? []).filter((c) => c.sections.includes(isFus ? "fuselage" : "wing"));
  const dm = prev?.summary ? (d.summary!.panel_mass_kg - prev.summary.panel_mass_kg) * 1000 : null;
  return (
    <div data-testid="components-tab">
      <HelpLink to="components" label="Components" />
      <p className="muted">Add or remove parts such as servos and strobes. Applying creates a <b>new design version</b>: pockets, hatch covers, cable channels, screws, assembly, nomenclature and documents are all regenerated together. This version is kept for comparison.</p>
      {prevId && <div className="alert">Derived from <Link to={`/designs/${prevId}`}>design v{prev?.number ?? prevId}</Link>{dm !== null && <> · mass change {dm >= 0 ? "+" : ""}{dm.toFixed(1)} g</>}</div>}
      <table><thead><tr><th>Installed</th><th>Part</th><th>Segment</th><th className="num">Span</th><th>Retention</th><th>Rule</th><th /></tr></thead><tbody>
        {placed.length === 0 && <tr><td colSpan={7} className="muted">No components installed in this version.</td></tr>}
        {placed.map((c, i) => (
          <tr key={c.part_no}><td>{c.label}</td><td className="mono">{c.part_no}</td><td>{c.segment}</td><td className="num">{c.span_mm} mm</td><td title={c.retention_reason ?? ""}>{c.retention === "snap" ? "Snap-fit" : c.retention === "screws" ? "Screws" : (c.retention ?? "-")}{c.retention_requested === "auto" ? " (auto)" : ""}</td><td className="mono">{c.rule_id}</td>
            <td><button disabled={mut.isPending} onClick={() => mut.mutate(current.filter((_, j) => j !== i))}>Remove &amp; regenerate</button></td></tr>))}
      </tbody></table>
      <div className="card" style={{ marginTop: 16 }}>
        <b>Install a component</b>
        <div className="row" style={{ marginTop: 10, flexWrap: "wrap" }}>
          <select aria-label="Component" value={cid} onChange={(e) => setCid(e.target.value)}>
            <option value="">Choose component...</option>
            {wingOnly.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.dimensions_mm.join(" x ")} mm, {c.mass_g} g)</option>)}
          </select>
          <input aria-label="Label" placeholder="Label (e.g. Aileron servo)" value={label} onChange={(e) => setLabel(e.target.value)} />
          <label>Span % <input aria-label="Span percent" type="number" min={0} max={100} value={span} onChange={(e) => setSpan(Number(e.target.value))} style={{ width: 70 }} /></label>
          <label>Chord % <input aria-label="Chord percent" type="number" min={0} max={100} value={chord} onChange={(e) => setChord(Number(e.target.value))} style={{ width: 70 }} /></label>
          <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={rot} onChange={(e) => setRot(e.target.checked)} />Rotate 90°</label>
          <label>Retention <select aria-label="Retention" value={ret} onChange={(e) => setRet(e.target.value as "screws" | "snap" | "auto")}><option value="auto">Auto: snap-fit where it passes (default)</option><option value="screws">Screws</option><option value="snap">Snap-fit</option></select></label>
          <button className="accent" disabled={!cid || mut.isPending}
            onClick={() => mut.mutate([...current, { component_id: cid, label, span_frac: span / 100, chord_frac: chord / 100, rotate_90: rot, retention: ret }])}>Install &amp; regenerate</button>
        </div>
        {mut.error && <div className="alert bad" style={{ marginTop: 10 }}>{(mut.error as Error).message}</div>}
        <p className="muted" style={{ marginBottom: 0 }}>If it does not fit, the new version fails with the exact space needed and how to fix it; this version stays unchanged.</p>
      </div>
    </div>
  );
}

function ControlSurfacesTab({ d }: { d: Design }) {
  const nav = useNavigate();
  const { data: proj } = useQuery({ queryKey: ["project", d.project_id], queryFn: () => api.project(d.project_id) });
  const sketches = (proj?.uploads ?? []).filter((u) => u.status === "REFERENCE" && /\.(dxf|svg)$/i.test(u.filename));
  const placed = d.summary?.control_surfaces ?? [];
  const current = (d.options?.control_surfaces as any[] | undefined) ?? [];
  const [name, setName] = useState("Aileron"); const [a, setA] = useState(60); const [b, setB] = useState(92); const [h, setH] = useState(72);
  const [hinge, setHinge] = useState<"pin" | "living" | "plastic">("pin"); const [sk, setSk] = useState(""); const [polys, setPolys] = useState<number[][][]>([]); const [pi, setPi] = useState(0); const [rerr, setRerr] = useState("");
  const mut = useMutation({ mutationFn: (list: unknown[]) => api.setControlSurfaces(d.id, list, "web"), onSuccess: (nd) => nav(`/designs/${nd.id}`) });
  const fus = d.method === "print" && (d.summary as any)?.section === "fuselage";
  const [tail, setTail] = useState<"fin" | "stabiliser">("fin");
  const [reg, setReg] = useState<string[]>(["", "", "", "", "", ""]);
  const regNums = reg.map((v) => (v.trim() === "" ? NaN : Number(v)));
  const regOk = regNums.every((v) => Number.isFinite(v)) && regNums[0] < regNums[1] && regNums[2] < regNums[3] && regNums[4] < regNums[5];
  const hingeOpt = d.method === "print" && hinge === "living" ? { hinge: "living" } : d.method === "epp_moulded" && hinge === "plastic" ? { hinge: "plastic" } : {};
  const read = async () => { setRerr(""); try { const r = await api.sketchPolygons(Number(sk)); setPolys(r.polygons_mm); setPi(0); } catch (e) { setRerr((e as Error).message); setPolys([]); } };
  const dims = (p: number[][]) => { const ys = p.map((q) => q[0]), xs = p.map((q) => q[1]); return `${(Math.max(...ys) - Math.min(...ys)).toFixed(0)} × ${(Math.max(...xs) - Math.min(...xs)).toFixed(0)} mm, span ${Math.min(...ys).toFixed(0)}–${Math.max(...ys).toFixed(0)}`; };
  return (
    <div data-testid="cs-tab">
      <HelpLink to="control-surfaces" label="Control surfaces" />
      <p className="muted">Add a control surface from a sketch or numbers. The system cuts it from the wing, hinges it with a pin hinge from the rules, and <b>checks it against the spar, installed components, cable channels and segment joints</b> before building a new design version. If it disturbs anything, the version fails with the reason and this one is untouched.</p>
      <table><thead><tr><th>Control surface</th><th>Part</th><th className="num">Span (mm)</th><th className="num">Nose r</th><th>Hinge</th><th /></tr></thead><tbody>
        {placed.length === 0 && <tr><td colSpan={6} className="muted">None in this version.</td></tr>}
        {placed.map((c, i) => <tr key={c.part_no}><td>{c.name}</td><td className="mono">{c.part_no}</td><td className="num">{c.span_mm[0]}–{c.span_mm[1]}</td><td className="num">{c.nose_radius_mm}</td><td>{(c as any).hinge === "living" ? `Living hinge, ${(c as any).web_thickness_mm} mm web` : /plastic hinges/.test(String(c.pin)) ? String(c.pin) : `${c.hinges} × ${c.pin}`}</td>
          <td><button disabled={mut.isPending} onClick={() => mut.mutate(current.filter((_, j) => j !== i))}>Remove &amp; regenerate</button></td></tr>)}
      </tbody></table>
      {d.method === "print" && <div className="row" style={{ marginTop: 12, flexWrap: "wrap" }} data-testid="cs-hinge-choice">
        <label>Hinge type{" "}<select aria-label="Hinge type" value={hinge} onChange={(e) => setHinge(e.target.value as "pin" | "living")}>
          <option value="pin">Pin hinge (separate surface, pin and snap cap)</option>
          <option value="living">Living hinge (one printed part, thin web)</option></select></label>
        {hinge === "living" && <span className="muted">The surface stays part of the wing segment, joined by a thin web on the upper skin. The strain is checked against rule RMN-LHG-001 for the printing material; a material without an allowable strain is refused. Print that segment flat.</span>}
      </div>}
      {fus && <div className="card" style={{ marginTop: 16 }} data-testid="cs-fuselage-tail">
        <b>Rudder or elevator on a fin / stabiliser that is part of this fuselage</b>
        <p className="muted" style={{ margin: "6px 0" }}>Give the box (mm, in the fuselage frame) that encloses the fin or stabiliser. The system cuts it out of the body, builds it as its own wing-style segment with a spar and pin hinge, and bonds it back to the tube. The root bond is not analysed (WARN <code>fuselage.tail_root_joint</code>). A stabiliser box must be on the +Y side. Rule-checked, not structurally analysed.</p>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <select aria-label="Tail surface" value={tail} onChange={(e) => setTail(e.target.value as "fin" | "stabiliser")}><option value="fin">Fin (rudder)</option><option value="stabiliser">Stabiliser (elevator)</option></select>
          <input aria-label="Surface name" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 110 }} />
          {["x min", "x max", "y min", "y max", "z min", "z max"].map((l, i) => <label key={l}>{l} <input aria-label={`Region ${l}`} type="number" value={reg[i]} onChange={(e) => setReg(reg.map((v, j) => (j === i ? e.target.value : v)))} style={{ width: 72 }} /></label>)}
        </div>
        <div className="row" style={{ marginTop: 8, flexWrap: "wrap" }}>
          <label>Span from % <input aria-label="Span from percent" type="number" min={0} max={100} value={a} onChange={(e) => setA(Number(e.target.value))} style={{ width: 64 }} /></label>
          <label>to % <input aria-label="Span to percent" type="number" min={0} max={100} value={b} onChange={(e) => setB(Number(e.target.value))} style={{ width: 64 }} /></label>
          <label>Hinge at chord % <input aria-label="Hinge chord percent" type="number" min={20} max={95} value={h} onChange={(e) => setH(Number(e.target.value))} style={{ width: 64 }} /></label>
          <button className="accent" disabled={mut.isPending || !regOk} onClick={() => mut.mutate([...current, { name, tail_surface: tail, region_mm: regNums, span_from_frac: a / 100, span_to_frac: b / 100, hinge_chord_frac: h / 100 }])}>Generate &amp; check</button>
        </div>
        {!regOk && <p className="muted" style={{ marginTop: 6 }}>Enter all six numbers, each min below its max.</p>}
      </div>}
      <div className="grid2" style={{ marginTop: 16, alignItems: "start", display: fus ? "none" : undefined }}>
        <div className="card">
          <b>From a sketch (DXF or SVG, plan view, mm)</b>
          <p className="muted" style={{ margin: "6px 0" }}>Horizontal = span from root, vertical = distance aft. Front edge = hinge line. <a href={api.sketchTemplateUrl(d.upload_id)}>Download a template of this wing</a>, edit the CS outline, upload it in the project, then pick it here.</p>
          {sketches.length === 0 ? <p className="muted">No DXF/SVG sketch uploaded in this project yet. Upload one from the dashboard.</p> : (
            <div className="row" style={{ flexWrap: "wrap" }}>
              <select aria-label="Sketch file" value={sk} onChange={(e) => setSk(e.target.value)}><option value="">Choose sketch…</option>{sketches.map((u) => <option key={u.id} value={u.id}>{u.filename}</option>)}</select>
              <button disabled={!sk} onClick={read}>Read sketch</button>
            </div>)}
          {rerr && <div className="alert bad" style={{ marginTop: 8 }}>{rerr}</div>}
          {polys.length > 0 && <div style={{ marginTop: 10 }}>
            <select aria-label="Outline" value={pi} onChange={(e) => setPi(Number(e.target.value))}>{polys.map((p, i) => <option key={i} value={i}>Outline {i + 1}: {dims(p)}</option>)}</select>{" "}
            <input aria-label="Sketch surface name" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 120 }} />{" "}
            <button className="accent" disabled={mut.isPending} onClick={() => mut.mutate([...current, { name, polygon_mm: polys[pi], ...hingeOpt }])}>Generate &amp; check</button></div>}
        </div>
        <div className="card">
          <b>From numbers</b>
          <div className="row" style={{ marginTop: 8, flexWrap: "wrap" }}>
            <input aria-label="Surface name" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 120 }} />
            <label>Span from % <input aria-label="Span from percent" type="number" min={0} max={100} value={a} onChange={(e) => setA(Number(e.target.value))} style={{ width: 64 }} /></label>
            <label>to % <input aria-label="Span to percent" type="number" min={0} max={100} value={b} onChange={(e) => setB(Number(e.target.value))} style={{ width: 64 }} /></label>
            <label>Hinge at chord % <input aria-label="Hinge chord percent" type="number" min={20} max={95} value={h} onChange={(e) => setH(Number(e.target.value))} style={{ width: 64 }} /></label>
            <button className="accent" disabled={mut.isPending} onClick={() => mut.mutate([...current, { name, span_from_frac: a / 100, span_to_frac: b / 100, hinge_chord_frac: h / 100, ...hingeOpt }])}>Generate &amp; check</button>
          </div>
        </div>
      </div>
      {mut.error && <div className="alert bad" style={{ marginTop: 10 }}>{(mut.error as Error).message}</div>}
      {d.method === "epp_moulded" && <div className="row" style={{ marginTop: 12, flexWrap: "wrap" }} data-testid="cs-epp-hinge-choice">
        <label>Hinge type{" "}<select aria-label="Hinge type" value={hinge === "plastic" ? "plastic" : "pin"} onChange={(e) => setHinge(e.target.value === "plastic" ? "plastic" : "pin")}>
          <option value="pin">Tape hinge (default)</option>
          <option value="plastic">Plastic hinges (leaf hinges in pockets)</option></select></label>
        {hinge === "plastic" && <span className="muted">Purchased plastic hinges sit in pockets cut across the hinge gap and are bonded into the foam. Size, spacing and the foam left around them come from rule EPP-HNG-001. No tested hinge strength exists yet: the design says so (WARN <code>epp.hinge_strength</code>).</span>}
      </div>}
      <p className="muted" data-testid="cs-linkage-note">{d.method === "epp_moulded"
        ? <>Linkage on EPP moulded wings: the surface gets a tape hinge or plastic hinges. No control horn or pushrod is generated, and the deflection clearance is not checked (WARN <code>epp.control_surface_motion</code>); add the horn in CAD or use the 3D printed method.</>
        : d.method === "composite" || d.method === "foam_plastic"
          ? <>Linkage: a printed control horn (its own part <code>...-HRN</code>: base plate, tapered arm, clevis hole in line with the hinge line; rule JNT-HRN-001) is bonded to the lower skin of each surface. A pushrod (part <code>...-PRD</code>, cut length listed) is added only when a servo is installed in the wing near the surface; otherwise a WARN <code>control_surface.linkage</code> says none was generated. The servo-arm exit through the skin and the arm / horn throw are not modelled.</>
          : <>Linkage: each control surface gets a printed control horn as its own part (<code>...-HRN</code>: base plate on the lower skin, tapered arm, clevis hole in line with the hinge line; rule JNT-HRN-001), bonded to the surface. A pushrod (part <code>...-PRD</code>, cut length listed) is added only when a servo is installed in the wing near the surface (Components tab); otherwise a WARN <code>control_surface.linkage</code> says no pushrod was generated. Servo arm length, rotation and pushrod angles are not checked.</>}
        {" "}Rule-checked, not structurally analysed.</p>
    </div>
  );
}

export default function DesignResult() {
  const did = Number(useParams().did);
  const nav = useNavigate();
  const { data: me } = useMe();
  const [delOpen, setDelOpen] = useState(false);
  const [tabRaw, setTab] = useTab<string>("design", "parts");   // ?tab=balance deep link, else the tab last used on any design (a tab this design does not have falls back to Parts)
  const { data: d, error } = useQuery({ queryKey: ["design", did], queryFn: () => api.design(did),
    refetchInterval: (q) => (ACTIVE.has(q.state.data?.status ?? "") ? 1500 : false) });
  const { data: proj } = useQuery({ queryKey: ["project", d?.project_id], queryFn: () => api.project(d!.project_id), enabled: !!d });
  if (error) return <div className="alert bad">{(error as any).message}</div>;
  if (!d) return <p className="muted">Loading...</p>;
  const isDemo = !!(proj as any)?.demo;
  const sum = d.summary;
  const cc = findingCounts(d);
  const composite = d.method === "composite" || d.method === "foam_plastic";
  const foamM = d.method === "foam_plastic";
  const eppM = d.method === "epp_moulded";
  const tabList = ([["parts", "Parts"], ["bom", "BOM"], ["validation", "Validation"], ["balance", "Balance"], ["harness", "Harness"], ["keepout", "Keep-out"], ["mounts", "Mounts"], ["recovery", "Recovery"], ...(foamM ? [["cut", "Cut files"]] : []), eppM ? ["epp", "EPP moulded"] : composite ? ["layup", "Layup"] : d.method === "assembly" ? ["make", "Parts status"] : ["plan", "Print plan"], ...(d.method === "print" || eppM ? [["components", "Components"], ...(d.method === "print" || (sum as any)?.section !== "fuselage" ? [["cs", "Control surfaces"]] : [])] : []), ...(["print", "epp_moulded", "composite"].includes(d.method) && (sum as any)?.section === "wing" ? [["wingtip", "Wingtip"]] : []), ["partcount", "Part count"], ["production", "Production"], ["assembly", "Work instructions"], ["moulding", "Moulding"], ["quality", "Quality"], ["cnc", "CNC"], ["export", "Export"]]) as string[][];
  const tab = tabList.some(([k]) => k === tabRaw) ? tabRaw : "parts";
  return (
    <>
      <p><Link to={`/projects/${d.project_id}`}>&larr; Project</Link></p>
      <div className="pagehead">
        <div>
          <div className="eyebrow">Design v{d.number} - {d.method === "print" ? (sum?.assembly ? "3D printed wing + fuselage" : "3D printed") : d.method === "assembly" ? "whole airframe (assembly Make)" : d.method}</div>
          <h1>{d.status === "READY" ? "Manufacturing design" : d.status === "FAILED" ? "Design could not be generated" : "Generating design..."}</h1>
          <p><span className={"badge " + d.status} title="Generation status">{d.status}</span>{" "}
            <span className={"chip relstate " + (d.state === "READY" ? "" : STATE_CHIP[d.state] ?? "")} data-testid="release-state" title="Release state (Release sign-off panel below)">Release: {RELEASE_LABEL[d.state] ?? d.state.replace("_", " ")}</span> <span className="muted">rule set</span> <code>{d.ruleset_id ?? "-"}</code>
            {isDemo && <span className="chip warn demo-badge" data-testid="demo-badge" style={{ marginLeft: 8 }}>DEMO</span>}
            {d.rules_stale && <span className="chip warn" style={{ marginLeft: 8 }}>rules changed since</span>}</p>
          {isDemo && <div className="alert warn" data-testid="demo-notice"><b>DEMO</b> - sample data from illustrative inputs. It cannot be released.</div>}
        </div>
        <div className="row">
          {d.status === "READY" && <>
            <Link className="btn" to={`/designs/${d.id}/view`}>Open in 3D</Link>
            <Link className="btn" to={`/designs/${d.id}/payload`}>Payload swap</Link>
            <Link className="btn" to={`/designs/${d.id}/shop-floor`} data-testid="adv-shop-floor">Shop floor</Link>
            <DownloadPackage url={api.exportUrl(d.id)} /></>}
          {can(me, "trash") && !ACTIVE.has(d.status) && <button onClick={() => setDelOpen(true)}>Delete this version</button>}
        </div>
      </div>
      {delOpen && <DeleteDialog kind="design" id={d.id} name={`v${d.number}`} onClose={() => setDelOpen(false)} onDone={() => nav(`/projects/${d.project_id}`)} />}

      {ACTIVE.has(d.status) && (
        <div className="card">
          <b>Building the segments, ribs, spar channel and joints...</b>
          <div style={{ height: 6, background: "var(--soft)", borderRadius: 99, overflow: "hidden", marginTop: 12 }}>
            <div style={{ width: "40%", height: "100%", background: "var(--accent)", borderRadius: 99, animation: "slide 1.4s ease-in-out infinite" }} /></div>
          <p className="muted" style={{ marginBottom: 0 }}>Booleans on lofted skins take a while: typically 30-90 seconds. You can leave this page open.</p>
          <style>{`@keyframes slide{0%{margin-left:-40%}100%{margin-left:100%}}`}</style>
        </div>
      )}
      {d.status === "FAILED" && d.error && (
        <div className="alert bad" role="alert"><b>{d.error.code}</b>: {d.error.message}<br />{d.error.hint}
          <p><Link to={`/uploads/${d.upload_id}/design`}>Change options and try again</Link></p></div>
      )}

      {d.status === "READY" && sum && d.parts && d.findings && (
        <>
          <div className="kpis">
            {eppM ? <>
              <Kpi label="Parts" value={sum.parts_count ?? d.parts.length} sub={`${(sum as any).shells?.length ?? 2} EPP shells, spar tube, fittings`} />
              <Kpi label="Moulded parts" value={Object.keys((sum as any).moulding ?? {}).length} sub="run through the moulding checks" />
            </> : composite ? <>
              <Kpi label="Parts" value={sum.parts_count ?? d.parts.length} sub={foamM ? `${sum.foam_pieces} foam pieces, ${sum.ribs} ribs, 2 skins` : `${sum.ribs} rib pieces, 2 skins, spar`} />
              <Kpi label="Plies" value={sum.total_plies ?? 0} sub="whole layup, all laminates" />
            </> : <>
              <Kpi label="Segments" value={sum.segments} sub={`${(sum.printer_id ?? "").replace("bambu_", "").toUpperCase()}, ${sum.material_id.toUpperCase()}`} />
              <Kpi label="Plates" value={sum.plates} sub="3MF files for Bambu Studio" />
            </>}
            <Kpi label="Panel mass" value={g(sum.panel_mass_kg * 1000)} sub={`${g(sum.printed_mass_kg * 1000)} ${eppM ? "moulded / plastic" : composite ? "laminate" : "printed"} + ${g(sum.purchased_mass_kg * 1000)} bought`} />
            <Kpi label="Checks" value={`${cc.PASS} / ${cc.WARN} / ${cc.FAIL}`} sub={d.balance_check?.error ? `pass / review / fail, design checks only (balance not checked: ${d.balance_check.code ?? "UNKNOWN"})` : "pass / review / fail, design + balance"} />
          </div>
          {d.balance_check?.error && <div className="alert warn" role="alert" data-testid="balance-not-run"><b>Balance not checked: {d.balance_check.code ?? "UNKNOWN"}.</b> {d.balance_check.error}</div>}
          {d.options?.corrected_copy && <FixBanner did={d.id} left={allFindings(d).filter((x) => x.status !== "PASS").length} />}
          {d.notes?.map((n, i) => <div key={i} className="alert">{n}</div>)}
          <div id="release-panel"><ReleasePanel did={d.id} exportUrl={api.exportUrl(d.id)} /></div>
          <NextSteps did={d.id} status={d.status} state={d.state} nFindings={(d.findings ?? []).length} onTab={setTab} />
          <div className="tabs" role="tablist">
            {tabList.map(([k, l]) => (
              <button key={k} role="tab" className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>))}
          </div>
          {tab === "parts" && <PartsTab parts={d.parts} did={d.id} />}
          {tab === "bom" && <BomTab did={d.id} />}
          {tab === "components" && <ComponentsTab d={d} />}
          {tab === "epp" && eppM && <EppTab d={d} />}
          {tab === "make" && d.method === "assembly" && <MakeStatusList d={d} />}
          {tab === "partcount" && <PartCountTab did={d.id} />}
          {tab === "cs" && <ControlSurfacesTab d={d} />}
          {tab === "wingtip" && <WingtipTab d={d} />}
          {tab === "validation" && <ValidationTab findings={allFindings(d)} did={d.id} />}
          {tab === "balance" && <BalanceTab d={d} />}
          {tab === "harness" && <HarnessTab did={d.id} locked={["IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"].includes(d.state)} />}
          {tab === "keepout" && <KeepoutTab did={d.id} locked={["IN_REVIEW", "APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"].includes(d.state)} />}
          {tab === "mounts" && <MountsTab did={d.id} />}
          {tab === "recovery" && <RecoveryTab did={d.id} />}
          {tab === "production" && <ProductionTab t="design" id={d.id} />}
          {tab === "assembly" && <AssemblyTab t="design" id={d.id} />}
          {tab === "moulding" && <MouldingTab t="design" id={d.id} />}
          {tab === "quality" && <QualityTab t="design" id={d.id} />}
          {tab === "cnc" && <CncTab t="design" id={d.id} />}
          {tab === "cut" && foamM && (
            <div style={{ display: "grid", gap: 14 }}>
              <div className="card" style={{ padding: 4 }}>
                <h2 style={{ padding: "12px 12px 0" }}>Hot-wire cuts <span className="chip">kerf compensated</span></h2>
                <table><thead><tr><th>Foam piece</th><th className="num">Wire span</th><th className="num">Plane A / B (y)</th><th>Block needed (A)</th><th className="num">Kerf</th></tr></thead><tbody>
                  {sum.hotwire?.map((h) => (
                    <tr key={h.part_no}><td><b>{h.part_no}</b></td><td className="num">{h.wire_span_mm.toFixed(0)} mm</td><td className="num">{h.plane_a_y_mm.toFixed(0)} / {h.plane_b_y_mm.toFixed(0)} mm</td>
                      <td>{h.block_a_mm.map((v) => v.toFixed(0)).join(" x ")} mm incl. {h.margin_mm} mm margin</td><td className="num">{h.kerf_mm} mm</td></tr>))}
                </tbody></table>
                <p className="muted" style={{ padding: "0 12px" }}>Paths in hotwire/*.csv and a generic 4-axis .gcode template; set feed and axis mapping for your machine.</p>
              </div>
              <div className="card" style={{ padding: 4 }}>
                <h2 style={{ padding: "12px 12px 0" }}>Laser-cut ribs</h2>
                <table><thead><tr><th>Rib</th><th className="num">Lightening holes</th><th className="num">Laser kerf</th></tr></thead><tbody>
                  {sum.flat?.map((f) => <tr key={f.part_no}><td><b>{f.part_no}</b> <span className="muted">laser/{f.part_no}.dxf</span></td><td className="num">{f.holes}</td><td className="num">{f.kerf_mm} mm</td></tr>)}
                </tbody></table>
                <p className="muted" style={{ padding: "0 12px" }}>Outline cut outside the nominal by half the kerf, holes inside; laser_sheet.dxf has every rib on one sheet (not nested).</p>
              </div>
            </div>
          )}
          {tab === "layup" && sum.layup && (
            <div className="card" style={{ padding: 4 }}>
              <table><thead><tr><th>Part</th><th>Material</th><th className="num">Plies</th><th>Fibre angles (deg, 0 = along span)</th><th className="num">Thickness</th></tr></thead><tbody>
                {sum.layup.map((e) => (
                  <tr key={e.part_no}><td><b>{e.part_no}</b><div className="muted">{e.name}</div></td><td>{e.material.toUpperCase()}</td><td className="num">{e.plies}</td>
                    <td><code>{e.angles_deg.join(" / ")}</code></td>
                    <td className="num">{e.laminate_thickness_mm} mm {!e.exact && <span className="chip warn">not whole plies</span>}</td></tr>
                ))}
              </tbody></table>
              <p className="muted" style={{ padding: "0 12px" }}>Mould parting line at the chord line on {sum.mould_split?.length} stations; upper skin pulls +Z, lower skin -Z. Full ply list: ply_schedule.csv in the package.</p>
            </div>
          )}
          {tab === "plan" && (
            <div style={{ display: "grid", gap: 14 }}>
              {d.plates?.map((pl) => (
                <div key={pl.index} className="card">
                  <div className="row between"><h2>Plate {pl.index}</h2><span className="chip">{pl.bed_mm.join(" x ")} mm bed</span></div>
                  {pl.placements.map((pc) => {
                    const p = d.parts!.find((x) => x.part_no === pc.part_no)!;
                    const o = p.orientation!;
                    return (
                      <div key={pc.part_no} style={{ padding: "10px 0", borderTop: "1px solid var(--line2)" }}>
                        <div className="row between"><b>{pc.part_no}</b>
                          <span className="row" style={{ gap: 6 }}>
                            <span className="chip">{o.size_mm.map((v) => v.toFixed(0)).join(" x ")} mm</span>
                            <span className={"chip " + (o.supports_needed ? "warn" : "ok")}>{o.supports_needed ? "supports" : "no supports"}</span>
                            <span className={"chip " + (o.stable ? "ok" : "warn")}>{o.stable ? "stable" : "brim advised"}</span></span></div>
                        <div className="muted" style={{ marginTop: 4 }}>{o.reason}</div>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
          {tab === "export" && (
            <div className="card">
              <h2>Manufacturing package {["RELEASED", "SUPERSEDED", "WITHDRAWN"].includes(d.state) ? <span className={"chip " + (STATE_CHIP[d.state] ?? "")}>{d.state} - frozen release</span> : <span className="chip warn">DRAFT - unreleased</span>}</h2>
              <ul style={{ lineHeight: 1.9 }}>
                {composite ? <>
                  <li><b>ply_schedule.csv</b> - every ply: part, order, material, fibre angle, area</li>
                  <li><b>mould_split.csv</b> - parting line per station; <b>parts/</b> STEP and STL; <b>assembly.step</b></li>
                  {foamM && <li><b>hotwire/</b> - kerf-compensated cut paths (.csv, .gcode, .json); <b>laser/</b> - rib DXF flat patterns and a sheet layout</li>}
                  <li><b>bom.csv / bom.xlsx</b>, <b>findings.csv</b>, <b>manifest.json</b></li>
                </> : <>
                  <li><b>plates/*.3mf</b> - oriented and laid out for {(sum.printer_id ?? "").replace("bambu_", "").toUpperCase()}; open in Bambu Studio or OrcaSlicer</li>
                  <li><b>parts/</b> - STEP and STL per part; <b>print/</b> - STL in print orientation</li>
                  <li><b>assembly.step</b>, <b>bom.csv / bom.xlsx</b>, <b>print_sheet.csv / .md</b>, <b>findings.csv</b>, <b>manifest.json</b></li>
                </>}
              </ul>
              <p className="muted">{["RELEASED", "SUPERSEDED", "WITHDRAWN"].includes(d.state) ? "This download is the frozen released package with its release record (release_record.json / .md); it is never regenerated." : "Marked unreleased until it is released in the Release panel above (one person; every blocking check fixed or waived with a reason)."} Slicing and sending to the printer are not done here.</p>
              <DownloadPackage url={api.exportUrl(d.id)} label="Download package (.zip)" />
            </div>
          )}
          <p className="muted">{d.disclaimer}</p>
        </>
      )}
    </>
  );
}
