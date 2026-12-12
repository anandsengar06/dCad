import { Suspense, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, allFindings, Design, DesignPart, findingCounts } from "../api";
import ViewControls from "../components/ViewControls";
import VisibilityBar from "../components/VisibilityBar";
import Scene, { BalanceOverlay, CLASS_COLOR, KeepoutOverlay } from "../components/Scene";
import { keepoutApi } from "../keepoutApi";
import { RenderMode, useViewer, ViewName } from "../store";
import OrientationPanel from "../components/OrientationPanel";

const VIEWS: ViewName[] = ["iso", "front", "back", "left", "right", "top", "bottom"];
const MODES: [RenderMode, string][] = [["shaded", "Shaded"], ["edges", "Edges"], ["wireframe", "Wireframe"]];
const g = (v: number | null) => (v == null ? "-" : `${v.toFixed(1)} g`);

/** Design-level pass / review / fail: design checks + balance (CG) checks, the same numbers as the design page and the release gate. */
function Checks({ d }: { d: Design }) {
  const c = findingCounts(d);
  const bc = d.balance_check;
  return (
    <div data-testid="viewer-checks" style={{ marginBottom: 12 }}>
      <div className="muted" style={{ fontSize: 12 }}>Checks (pass / review / fail)</div>
      <div><span className="badge PASS">{c.PASS}</span> <span className="badge WARN">{c.WARN}</span> <span className="badge FAIL">{c.FAIL}</span>{" "}
        <span className="muted" style={{ fontSize: 12 }}>{bc?.error ? `design checks only (balance not checked: ${bc.code ?? "UNKNOWN"})` : "design + balance"}</span></div>
      {(bc?.findings ?? []).filter((f) => f.status !== "PASS").map((f, i) => <div key={i} className={"alert finding " + (f.status === "FAIL" ? "bad" : "warn")} style={{ marginTop: 6 }}><b>{f.rule_id}</b> {f.message}</div>)}
      <p className="muted" style={{ fontSize: 11, margin: "6px 0 0" }}>Rule-checked, not structural analysis or airworthiness certification.</p>
    </div>
  );
}

function Info({ part, findings }: { part: DesignPart | undefined; findings: { check: string; status: string; message: string; part_no: string | null }[] }) {
  if (!part) return <p className="muted">Select a part to see its material, process, mass, features and checks.</p>;
  const mine = findings.filter((f) => f.part_no === part.part_no);
  const o = part.orientation;
  return (
    <div data-testid="info">
      <h2>{part.part_no}</h2>
      <p className="muted" style={{ marginTop: -6 }}>{part.name}</p>
      <dl className="kv">
        <dt>Type</dt><dd>{part.standard ? "Purchased part" : "3D printed"}</dd>
        <dt>Material</dt><dd>{part.material_id.toUpperCase()} <code>{part.material_rule_id}</code></dd>
        <dt>Process</dt><dd>{part.process}</dd>
        <dt>Mass</dt><dd><b>{g(part.mass_g)}</b></dd>
        <dt>Volume</dt><dd>{part.volume_cm3?.toFixed(1)} cm3</dd>
        {o && <><dt>Print</dt><dd>{o.build_direction}, {o.size_mm.map((v) => v.toFixed(0)).join(" x ")} mm<br />{o.supports_needed ? "supports needed" : "no supports"}</dd></>}
      </dl>
      <h3 style={{ marginTop: 16 }}>Checks</h3>
      {mine.length === 0 ? <p className="muted">No part-specific findings.</p> : mine.map((f, i) => <div key={i} className={"alert finding " + (f.status === "FAIL" ? "bad" : "warn")}><b>{f.check}</b> {f.message}</div>)}
      <h3 style={{ marginTop: 16 }}>Generated features</h3>
      <div className="muted">{Object.entries(part.features.reduce<Record<string, number>>((a, f) => { a[`${f.kind} (${f.rule_id})`] = (a[`${f.kind} (${f.rule_id})`] ?? 0) + 1; return a; }, {})).map(([k, n]) => <div key={k}>{k}{n > 1 ? ` x${n}` : ""}</div>)}</div>
    </div>
  );
}

export default function DesignViewer() {
  const did = Number(useParams().did);
  const [sp] = useSearchParams();
  const { partOpacity, cyclePartOpacity, selected, select, hidden, toggleHidden, isolated, isolate, mode, setMode, ortho, setOrtho, setView, reset } = useViewer();
  const [q, setQ] = useState("");
  const { data: d } = useQuery({ queryKey: ["design", did], queryFn: () => api.design(did) });
  const [showBal, setShowBal] = useState(sp.get("balance") === "1");
  const { data: bal, error: balErr } = useQuery({ queryKey: ["balance", did, {}], queryFn: () => api.balance(did), enabled: showBal && d?.status === "READY", retry: false });
  const overlay = useMemo<BalanceOverlay | null>(() => {
    if (!bal) return null;
    const m = bal.mac, e = bal.envelope, k = 1e-3;
    return {
      cg: [bal.cg_mm[0] * k, bal.cg_mm[1] * k, bal.cg_mm[2] * k],
      band: m && e.forward_x_mm != null && e.aft_x_mm != null ? { x0: e.forward_x_mm * k, x1: e.aft_x_mm * k, y0: m.root_le_mm[1] * k, y1: (m.root_le_mm[1] + m.semispan_mm) * k, z: m.z_mm * k } : null,
      mac: m ? { x0: m.le_x_mm * k, x1: m.te_x_mm * k, y: m.station_y_mm * k, z: m.z_mm * k } : null,
    };
  }, [bal]);
  const [showKo, setShowKo] = useState(sp.get("keepout") === "1");
  const { data: ko, error: koErr } = useQuery({ queryKey: ["keepout", did], queryFn: () => keepoutApi.get(did), enabled: showKo && d?.status === "READY", retry: false });
  const koOverlay = useMemo<KeepoutOverlay | null>(() => {
    const r = ko?.report;
    if (!r) return null;
    const col: Record<string, string> = { carbon: "#8b5cf6", metal: "#94a3b8", battery: "#f59e0b", motor: "#ef4444", esc: "#ec4899" };
    const m = (v: number[]) => [v[0] / 1000, v[1] / 1000, v[2] / 1000] as [number, number, number];
    const hit = new Set(r.overlaps.map((o) => o.source));
    const seen = new Set<string>();
    const boxes: KeepoutOverlay["boxes"] = [];
    for (const z of r.zones) for (const [k, b] of Object.entries(z.boxes)) { const key = `${b.min}|${b.max}`; if (!seen.has(key)) { seen.add(key); boxes.push({ min: m(b.min), max: m(b.max), color: col[k], role: "zone" }); } }
    for (const s of r.sources) boxes.push({ min: m(s.box.min), max: m(s.box.max), color: col[s.kind], role: "source", hit: hit.has(s.id) });
    for (const a of r.antennas) boxes.push({ min: m(a.box.min), max: m(a.box.max), color: "#22d3ee", role: "antenna" });
    return { boxes };
  }, [ko]);
  useEffect(() => { reset(); const p = sp.get("part"); if (p) select(p); }, [did]); // eslint-disable-line
  const parts = d?.parts ?? [];
  const classes = useMemo(() => Object.fromEntries(parts.map((p) => [p.part_no, p.kind])), [parts]);
  if (!d) return <p style={{ padding: 24 }}>Loading...</p>;
  if (d.status !== "READY") return <div className="alert warn" style={{ margin: 24 }}>This design is {d.status}. <Link to={`/designs/${did}`}>Back</Link></div>;
  const list = [...parts].filter((p) => ((p.label ?? "") + p.part_no + p.name + (p.item ?? "") + (p.subgroup ?? "")).toLowerCase().includes(q.toLowerCase())).sort((a, b) => (a.item ?? "").localeCompare(b.item ?? "", undefined, { numeric: true }));
  return (
    <div className="viewer">
      <aside aria-label="Part tree">
        <p style={{ marginTop: 0 }}><Link to={`/designs/${did}`}>&larr; Design v{d.number}</Link></p>
        <input placeholder="Search parts" aria-label="Search parts" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%", marginBottom: 10 }} />
        <VisibilityBar parts={parts.map((x) => x.part_no)} />
        {list.map((p, i) => (
          <div key={p.part_no}>
            {p.sub_item && (i === 0 || list[i - 1].sub_item !== p.sub_item) && (
              <div className="tree-group">
                {(i === 0 || list[i - 1].asm_item !== p.asm_item) && <div className="tree-asm">{p.asm_item} {p.assembly}</div>}
                <div className="tree-sub">{p.sub_item} {p.subgroup}</div>
              </div>
            )}
            <div className={"tree-item" + (selected === p.part_no ? " sel" : "")} onClick={() => select(p.part_no)} data-testid={`tree-${p.part_no}`}>
              <span className="dot" style={{ background: CLASS_COLOR[p.kind] }} />
              <span className="name" title={`${p.label ?? p.name} · ${p.part_no}`}><span className="muted mono">{p.item}</span> <b>{p.label ?? p.part_no}</b></span>
              <span className="muted">{g(p.mass_g)}</span>
              <button aria-label={`Toggle visibility ${p.part_no}`} onClick={(e) => { e.stopPropagation(); toggleHidden(p.part_no); }}>{hidden.has(p.part_no) ? "show" : "hide"}</button>
              <button aria-label={`Transparency ${p.part_no}`} title="Cycle transparency" className={p.part_no in partOpacity ? "primary" : ""} onClick={(e) => { e.stopPropagation(); cyclePartOpacity(p.part_no); }}>T</button>
              <button aria-label={`Isolate ${p.part_no}`} className={isolated === p.part_no ? "primary" : ""} onClick={(e) => { e.stopPropagation(); isolate(p.part_no); }}>iso</button>
            </div>
          </div>
        ))}
      </aside>
      <div className="stage">
        <div className="toolbar" role="toolbar" aria-label="Viewer controls">
          <div className="grp">{VIEWS.map((v) => <button key={v} onClick={() => setView(v)}>{v}</button>)}</div>
          <div className="grp">{MODES.map(([m, l]) => <button key={m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>{l}</button>)}</div>
          <div className="grp"><button className={ortho ? "on" : ""} onClick={() => setOrtho(!ortho)}>{ortho ? "Orthographic" : "Perspective"}</button></div>
          <OrientationPanel storageKey={`design:${did}`} saveBlocked="A generated design is built from its upload and is never re-oriented. To change the model's orientation, set it on the upload and create a new version." />
          <div className="grp"><button className={showBal ? "on" : ""} aria-pressed={showBal} title="Centre of gravity marker and the allowed CG band (% MAC) on the wing" onClick={() => setShowBal(!showBal)}>CG / MAC</button></div>
          {showBal && bal && <div className="grp" data-testid="balance-readout"><span className="mono" style={{ padding: "5px 10px", fontSize: 12 }}>
            CG {bal.cg_pct_mac == null ? `x ${bal.cg_mm[0].toFixed(0)} mm (no MAC)` : `${bal.cg_pct_mac.toFixed(1)}% MAC`} · allowed {bal.envelope.forward_limit_pct_mac}–{bal.envelope.aft_limit_pct_mac}%</span></div>}
          <div className="grp"><button className={showKo ? "on" : ""} aria-pressed={showKo} data-testid="keepout-toggle" title="Antenna / GPS keep-out zones (geometry only, no RF analysis)" onClick={() => setShowKo(!showKo)}>Keep-out</button></div>
          {showKo && ko?.report && <div className="grp" data-testid="keepout-readout"><span className="mono" style={{ padding: "5px 10px", fontSize: 12 }}>{ko.report.totals.antennas_count} antennas · {ko.report.totals.overlaps_count} overlaps · zones are boxes, no RF analysis</span></div>}
          {showKo && koErr && <div className="grp"><span style={{ padding: "5px 10px", fontSize: 12, color: "var(--bad)" }}>{(koErr as Error).message}</span></div>}
          {showBal && balErr && <div className="grp"><span style={{ padding: "5px 10px", fontSize: 12, color: "var(--bad)" }}>{(balErr as Error).message}</span></div>}
        </div>
        <div className="vc-float"><ViewControls showView={false} explodable={true} /></div>
        <Suspense fallback={<p style={{ padding: 24 }}>Loading model...</p>}>
          <Scene url={api.designGlbUrl(did) + `?v=${d.ruleset_id}`} classes={classes} balance={showBal ? overlay : null} keepout={showKo ? koOverlay : null} />
        </Suspense>
      </div>
      <aside className="right" aria-label="Part details"><Checks d={d} /><Info part={parts.find((p) => p.part_no === selected)} findings={allFindings(d)} /></aside>
    </div>
  );
}
