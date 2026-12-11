import { useMemo, useState } from "react";
import { Canvas } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import type { ViewerData } from "../mouldingApi";

/** Per-triangle overlays for one moulded part (mm, aircraft frame): pull side / undercut faces, a draft map against the rule's
 *  minimum draft, a wall-thickness map against the rule's wall range, plus gate, weld-line, fill-gun, ejector, thin / thick spot
 *  and parting-line markers. Display only: every value comes from the server's moulding check; nothing here changes geometry. */
export { CLASS_COLOURS, DRAFT_COLOURS, WALL_COLOURS } from "../mouldBands";
import { CLASS_COLOURS, DRAFT_COLOURS, WALL_COLOURS, draftBand, wallBand } from "../mouldBands";
const MARK = { gate: "#ff8a3d", weld: "#d65bff", gun: "#38d6e8", ejector: "#ffffff", thin: "#ff3b30", thick: "#b14dff" };
export type ViewMode = "faces" | "draft" | "wall";

function bands(v: ViewerData, mode: ViewMode): { colours: string[]; idx: number[] } | null {
  const n = v.classes?.length ?? 0;
  if (mode === "draft" && v.draft_deg && v.required_deg)
    return { colours: DRAFT_COLOURS, idx: v.draft_deg.map((d, i) => draftBand(d, v.required_deg![i])) };
  if (mode === "wall" && v.wall_mm && v.wall_rule)
    return { colours: WALL_COLOURS, idx: v.wall_mm.map((w) => wallBand(w, v.wall_rule!.min_wall_mm, v.wall_rule!.max_wall_mm)) };
  return v.classes ? { colours: CLASS_COLOURS, idx: v.classes.slice(0, n) } : null;
}

function Part({ v, mode, parting }: { v: ViewerData; mode: ViewMode; parting: boolean }) {
  const { geo, centre, r } = useMemo(() => {
    const g = new THREE.BufferGeometry();
    const pos = new Float32Array(v.positions ?? []);
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const col = new Float32Array(pos.length);
    const b_ = bands(v, mode);
    if (b_) {
      const cs = b_.colours.map((c) => new THREE.Color(c));
      b_.idx.forEach((k, i) => { const c = cs[k] ?? cs[0]; for (let j = 0; j < 3; j++) col.set([c.r, c.g, c.b], (i * 3 + j) * 3); });
    }
    g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    g.computeVertexNormals();
    const b = v.bbox_mm;
    const centre = new THREE.Vector3((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2);
    const r = Math.max(Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) / 2, 1);
    return { geo: g, centre, r };
  }, [v, mode]);
  const lines = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(v.parting_segments_mm.flat()), 3));
    return g;
  }, [v]);
  const s = r * 0.025;
  const dots = (pts: number[][], color: string, size: number, name: string) => pts.map((p, i) => (
    <mesh key={name + i} position={p.slice(0, 3) as [number, number, number]} renderOrder={10} name={name}>
      <sphereGeometry args={[size, 16, 12]} /><meshBasicMaterial color={color} depthTest={false} transparent />
    </mesh>));
  return (
    <group position={[-centre.x, -centre.y, -centre.z]}>
      {v.positions && <mesh geometry={geo}><meshStandardMaterial vertexColors side={THREE.DoubleSide} roughness={0.7} metalness={0.05} /></mesh>}
      {parting && <lineSegments geometry={lines} renderOrder={9} name="parting"><lineBasicMaterial color="#ffffff" depthTest={false} transparent opacity={0.95} /></lineSegments>}
      {mode === "faces" && <>
        {dots(v.gates, MARK.gate, s * 1.4, "gate")}
        {dots(v.weld_lines, MARK.weld, s, "weld")}
        {dots(v.fill_guns, MARK.gun, s, "gun")}
        {dots(v.ejectors, MARK.ejector, s * 0.7, "ejector")}</>}
      {mode === "wall" && <>
        {dots(v.thin_spots ?? [], MARK.thin, s * 1.2, "thin")}
        {dots(v.thick_spots ?? [], MARK.thick, s * 1.2, "thick")}</>}
    </group>
  );
}

const sw = (c: string) => <span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 2, background: c, marginRight: 4 }} />;

function Legend({ v, mode }: { v: ViewerData; mode: ViewMode }) {
  if (mode === "draft") {
    const req = v.draft_rule?.required_deg;
    return <>
      {["undercut (negative draft)", `below rule (< ${req?.polished ?? "?"}°${req && req.textured !== req.polished ? `, ${req.textured}° textured` : ""})`, "at rule (+1°)", "above rule"].map((l, i) =>
        <span key={l}>{sw(DRAFT_COLOURS[i])}{l}</span>)}
      {v.draft_rule && <span>rule <code>{v.draft_rule.rule_id}</code></span>}
    </>;
  }
  if (mode === "wall") {
    const w = v.wall_rule;
    return <>
      {[`thin (< ${w?.min_wall_mm ?? "?"} mm)`, "near minimum", "in range", `thick (> ${w?.max_wall_mm ?? "?"} mm)`].map((l, i) => <span key={l}>{sw(WALL_COLOURS[i])}{l}</span>)}
      <span><span style={{ color: MARK.thin }}>●</span> thin spot</span><span><span style={{ color: MARK.thick }}>●</span> thick spot</span>
      {w && <span>rule <code>{w.rule_id}</code></span>}
    </>;
  }
  return <>
    {["cavity: draft OK", "core: draft OK", "draft below rule", "undercut"].map((l, i) => <span key={l}>{sw(CLASS_COLOURS[i])}{l}</span>)}
    <span><span style={{ color: MARK.gate }}>●</span> gate</span><span><span style={{ color: MARK.weld }}>●</span> weld line</span>
    <span><span style={{ color: MARK.gun }}>●</span> fill gun</span><span>○ ejector</span>
  </>;
}

export default function MouldingViewer({ v }: { v: ViewerData }) {
  const [mode, setMode] = useState<ViewMode>("faces");
  const [parting, setParting] = useState(true);
  const b = v.bbox_mm;
  const r = Math.max(Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) / 2, 1);
  const can = { faces: true, draft: !!v.draft_deg, wall: !!v.wall_mm && !!v.wall_rule };
  return (
    <div>
      <div className="row" role="group" aria-label="Overlay" style={{ gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
        {(["faces", "draft", "wall"] as ViewMode[]).map((m) => (
          <button key={m} className={"sm " + (mode === m ? "primary" : "")} aria-pressed={mode === m} disabled={!can[m]} data-testid={`mould-view-${m}`}
            title={can[m] ? undefined : "not available for this part (too many triangles or wall not measured)"} onClick={() => setMode(m)}>
            {{ faces: "Pull / undercut", draft: "Draft map", wall: "Wall map" }[m]}</button>))}
        <label style={{ fontSize: 13 }}><input type="checkbox" aria-label="Show parting line" data-testid="mould-view-parting" checked={parting}
          onChange={(e) => setParting(e.target.checked)} /> parting line</label>
      </div>
      <div data-testid="moulding-viewer" data-mode={mode} style={{ position: "relative", height: 380, borderRadius: 12, overflow: "hidden", background: "var(--softer)", border: "1px solid var(--line)" }}>
        <Canvas camera={{ position: [-r * 1.05, -r * 1.25, r * 0.95], up: [0, 0, 1], near: r / 100, far: r * 100 }} gl={{ preserveDrawingBuffer: true }}>
          <ambientLight intensity={0.7} />
          <directionalLight position={[-r, -r, r * 2]} intensity={1.2} />
          <directionalLight position={[r, r, -r]} intensity={0.4} />
          <Part v={v} mode={mode} parting={parting} />
          <OrbitControls makeDefault />
          <GizmoHelper alignment="bottom-right" margin={[56, 56]}><GizmoViewport labelColor="white" axisHeadScale={0.9} /></GizmoHelper>
        </Canvas>
        <div style={{ position: "absolute", left: 10, right: 10, top: 8, display: "flex", flexWrap: "wrap", gap: 10, fontSize: 11, pointerEvents: "none" }} className="mono">
          <Legend v={v} mode={mode} />{parting && <span>— parting line</span>}
        </div>
        <div className="mono muted" style={{ position: "absolute", left: 10, bottom: 8, right: 110, fontSize: 11 }}>pull {v.axis.toUpperCase()} · ejection side {v.core_half}{v.axis}{v.note && ` · ${v.note}`}</div>
      </div>
    </div>
  );
}
