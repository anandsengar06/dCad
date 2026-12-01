import { useEffect, useState } from "react";

export type Stage = "upload" | "geometry" | "design" | "checks" | "ready";
export const STAGES: { key: Stage; label: string }[] = [
  { key: "upload", label: "Upload" }, { key: "geometry", label: "Geometry" }, { key: "design", label: "Design" }, { key: "checks", label: "Checks" }, { key: "ready", label: "Ready" },
];
type Plan = { semispan_mm: number; root_chord_mm: number; tip_chord_mm: number; le_sweep_deg: number } | null;

// Wing planform in a 400x220 box (span to the right, aft is down), shared by all stages.
function planPoints(plan: Plan) {
  const s = plan?.semispan_mm ?? 600, rc = plan?.root_chord_mm ?? 220, tc = plan?.tip_chord_mm ?? 140, sw = plan?.le_sweep_deg ?? 8;
  const sweep = s * Math.tan((sw * Math.PI) / 180);
  const k = Math.min(340 / s, 150 / Math.max(rc, sweep + tc));
  const P = (x: number, y: number): [number, number] => [30 + x * k, 30 + y * k];
  return { P, s, rc, tc, sweep };
}

// Animated explanation of the stage the pipeline is in. All motion is CSS (stroke-dash, transforms); reduced-motion users get the end state.
export default function StageHero({ stage, plan, progress = null, filename = "wing_rough.step" }: { stage: Stage; plan: Plan; progress?: number | null; filename?: string }) {
  const { P, s, rc, tc, sweep } = planPoints(plan);
  const outline = [P(0, 0), P(s, sweep), P(s, sweep + tc), P(0, rc)];
  const poly = outline.map((p) => p.join(",")).join(" ");
  const [fake, setFake] = useState(0);
  useEffect(() => { setFake(0); const t = setInterval(() => setFake((v) => (v >= 96 ? 96 : v + 4)), 120); return () => clearInterval(t); }, [stage]);
  const pct = progress ?? fake;
  const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
  const ribs = Array.from({ length: 11 }, (_, i) => (i + 1) / 12);
  const cut = 0.52;
  return (
    <div className={"stagehero st-" + stage} role="img" aria-label={`Pipeline stage: ${stage}`}>
      <svg viewBox="0 0 400 220" width="100%" height="100%" preserveAspectRatio="xMidYMid meet">
        {stage === "upload" && (
          <g>
            <rect x="120" y="120" width="160" height="60" rx="4" className="tray" />
            <text x="200" y="196" textAnchor="middle" className="cap">INBOX</text>
            <g className="filefly">
              <rect x="164" y="30" width="72" height="88" rx="3" className="file" />
              <path d="M222 30 L236 44 L222 44 Z" className="fold" />
              <text x="200" y="76" textAnchor="middle" className="ft">{(filename.split(".").pop() ?? "cad").toUpperCase()}</text>
              <text x="200" y="92" textAnchor="middle" className="fs">{filename.length > 16 ? filename.slice(0, 14) + "…" : filename}</text>
            </g>
            <rect x="120" y="206" width="160" height="4" className="bar" />
            <rect x="120" y="206" width={1.6 * pct} height="4" className="barfill" />
            <text x="284" y="211" className="cap">{Math.round(pct)}%</text>
          </g>
        )}
        {stage === "geometry" && (
          <g>
            <polygon points={poly} className="draw" pathLength={1} />
            {outline.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r="3.2" className="node" style={{ animationDelay: `${0.25 * i}s` }} />)}
            <text x="30" y="14" className="cap">READING GEOMETRY · SPAN {s.toFixed(0)} · ROOT {rc.toFixed(0)} · TIP {tc.toFixed(0)} MM</text>
            <line x1="0" y1="0" x2="0" y2="220" className="scan" />
          </g>
        )}
        {stage === "design" && (
          <g>
            <polygon points={poly} className="solid" />
            {ribs.map((t, i) => { const a = P(s * t, lerp(0, sweep, t)), b = P(s * t, lerp(rc, sweep + tc, t)); return <line key={i} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="rib" style={{ animationDelay: `${0.15 * i}s` }} />; })}
            {(() => { const a = P(s * cut, lerp(0, sweep, cut)), b = P(s * cut, lerp(rc, sweep + tc, cut)); return <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="cutline" />; })()}
            {(() => { const a = P(0, rc * 0.25), b = P(s, sweep + tc * 0.25); return <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="spar" />; })()}
            <text x="30" y="14" className="cap">BUILDING SEGMENTS · RIBS · SPAR CHANNEL · JOINTS</text>
          </g>
        )}
        {stage === "checks" && (
          <g>
            <polygon points={poly} className="solid dim" />
            {ribs.map((t, i) => { const a = P(s * t, lerp(0, sweep, t)), b = P(s * t, lerp(rc, sweep + tc, t)); return <line key={i} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="rib on" />; })}
            {ribs.map((t, i) => { const c = P(s * t, lerp(rc / 2, sweep + tc / 2, t)); return <circle key={"c" + i} cx={c[0]} cy={c[1]} r="3.4" className="tick" style={{ animationDelay: `${0.18 * i}s` }} />; })}
            <text x="30" y="14" className="cap">RUNNING RULE CHECKS · STRUCTURAL ANALYSIS IS NOT PERFORMED</text>
          </g>
        )}
      </svg>
      <ol className="stagebar">{STAGES.map((x, i) => <li key={x.key} className={x.key === stage ? "on" : STAGES.findIndex((y) => y.key === stage) > i ? "done" : ""}>{x.label}</li>)}</ol>
    </div>
  );
}
