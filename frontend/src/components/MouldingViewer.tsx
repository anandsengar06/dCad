import { useMemo } from "react";
import { Canvas } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import type { ViewerData } from "../mouldingApi";

/** Per-triangle draft / undercut colours and gate, weld-line, fill-gun, ejector and parting-line markers for one part (mm,
 *  aircraft frame). Display only: the overlay comes from the server's moulding check; nothing here changes geometry. */
export const CLASS_COLOURS = ["#5b8cff", "#35b37e", "#f5b82e", "#e5534b"];       // cavity OK, core OK, low draft, undercut
const MARK = { gate: "#ff8a3d", weld: "#d65bff", gun: "#38d6e8", ejector: "#ffffff" };

function Part({ v }: { v: ViewerData }) {
  const { geo, centre, r } = useMemo(() => {
    const g = new THREE.BufferGeometry();
    const pos = new Float32Array(v.positions ?? []);
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const col = new Float32Array(pos.length);
    const cs = CLASS_COLOURS.map((c) => new THREE.Color(c));
    (v.classes ?? []).forEach((k, i) => { for (let j = 0; j < 3; j++) { const c = cs[k] ?? cs[0]; col.set([c.r, c.g, c.b], (i * 3 + j) * 3); } });
    g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    g.computeVertexNormals();
    const b = v.bbox_mm;
    const centre = new THREE.Vector3((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2);
    const r = Math.max(Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) / 2, 1);
    return { geo: g, centre, r };
  }, [v]);
  const lines = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(v.parting_segments_mm.flat()), 3));
    return g;
  }, [v]);
  const s = r * 0.025;
  const dots = (pts: number[][], color: string, size: number, name: string) => pts.map((p, i) => (
    <mesh key={name + i} position={p as [number, number, number]} renderOrder={10} name={name}>
      <sphereGeometry args={[size, 16, 12]} /><meshBasicMaterial color={color} depthTest={false} transparent />
    </mesh>));
  return (
    <group position={[-centre.x, -centre.y, -centre.z]}>
      {v.positions && <mesh geometry={geo}><meshStandardMaterial vertexColors side={THREE.DoubleSide} roughness={0.7} metalness={0.05} /></mesh>}
      <lineSegments geometry={lines} renderOrder={9}><lineBasicMaterial color="#ffffff" depthTest={false} transparent opacity={0.95} /></lineSegments>
      {dots(v.gates, MARK.gate, s * 1.4, "gate")}
      {dots(v.weld_lines, MARK.weld, s, "weld")}
      {dots(v.fill_guns, MARK.gun, s, "gun")}
      {dots(v.ejectors, MARK.ejector, s * 0.7, "ejector")}
    </group>
  );
}

export default function MouldingViewer({ v }: { v: ViewerData }) {
  const b = v.bbox_mm;
  const r = Math.max(Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) / 2, 1);
  return (
    <div data-testid="moulding-viewer" style={{ position: "relative", height: 380, borderRadius: 12, overflow: "hidden", background: "var(--softer)", border: "1px solid var(--line)" }}>
      <Canvas camera={{ position: [-r * 1.6, -r * 1.9, r * 1.4], up: [0, 0, 1], near: r / 100, far: r * 100 }} gl={{ preserveDrawingBuffer: true }}>
        <ambientLight intensity={0.7} />
        <directionalLight position={[-r, -r, r * 2]} intensity={1.2} />
        <directionalLight position={[r, r, -r]} intensity={0.4} />
        <Part v={v} />
        <OrbitControls makeDefault />
        <GizmoHelper alignment="bottom-right" margin={[56, 56]}><GizmoViewport labelColor="white" axisHeadScale={0.9} /></GizmoHelper>
      </Canvas>
      <div style={{ position: "absolute", left: 10, top: 8, display: "flex", flexWrap: "wrap", gap: 10, fontSize: 11 }} className="mono">
        {["cavity: draft OK", "core: draft OK", "draft below rule", "undercut"].map((l, i) => (
          <span key={l}><span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 2, background: CLASS_COLOURS[i], marginRight: 4 }} />{l}</span>))}
        <span><span style={{ color: MARK.gate }}>●</span> gate</span><span><span style={{ color: MARK.weld }}>●</span> weld line</span>
        <span><span style={{ color: MARK.gun }}>●</span> fill gun</span><span>○ ejector</span><span>— parting line</span>
      </div>
      <div className="mono muted" style={{ position: "absolute", left: 10, bottom: 8, fontSize: 11 }}>pull {v.axis.toUpperCase()} · ejection side {v.core_half}{v.axis}{v.note && ` · ${v.note}`}</div>
    </div>
  );
}
