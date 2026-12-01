import { Suspense, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, DesignPart } from "../api";
import ViewControls from "../components/ViewControls";
import VisibilityBar from "../components/VisibilityBar";
import Scene, { CLASS_COLOR } from "../components/Scene";
import { RenderMode, useViewer, ViewName } from "../store";

const VIEWS: ViewName[] = ["iso", "front", "back", "left", "right", "top", "bottom"];
const MODES: [RenderMode, string][] = [["shaded", "Shaded"], ["edges", "Edges"], ["wireframe", "Wireframe"]];
const g = (v: number | null) => (v == null ? "-" : `${v.toFixed(1)} g`);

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
      {mine.length === 0 ? <p className="muted">No part-specific findings.</p> : mine.map((f, i) => <div key={i} className={"alert " + (f.status === "FAIL" ? "bad" : "warn")}><b>{f.check}</b> {f.message}</div>)}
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
        </div>
        <div className="vc-float"><ViewControls showView={false} explodable={true} /></div>
        <Suspense fallback={<p style={{ padding: 24 }}>Loading model...</p>}>
          <Scene url={api.designGlbUrl(did) + `?v=${d.ruleset_id}`} classes={classes} />
        </Suspense>
      </div>
      <aside className="right" aria-label="Part details"><Info part={parts.find((p) => p.part_no === selected)} findings={d.findings ?? []} /></aside>
    </div>
  );
}
