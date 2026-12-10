import { Component, ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Canvas, useThree } from "@react-three/fiber";
import { OrbitControls, PerspectiveCamera } from "@react-three/drei";
import * as THREE from "three";
import { useTheme } from "../store";
import { CLASS_COLOR, GOLD } from "../components/colors";
import { loadModel, ModelEntry, PartData, retainModel } from "./service";
import { formatMassG, formatSizeMm, Size3, sizeFromBbox } from "./helpers";
import type { PartActions, PartInfo } from "./PartThumb";

type ViewId = "iso" | "front" | "side" | "top";
const DIRS: Record<ViewId, [number, number, number]> = { iso: [-1, -1.2, 0.9], front: [-1, 0, 0.0001], side: [0, -1, 0.0001], top: [0, 0.0001, 1] };
const VIEWS: [ViewId, string][] = [["iso", "Isometric"], ["front", "Front"], ["side", "Side"], ["top", "Top"]];

class Boundary extends Component<{ children: ReactNode }, { err: string | null }> {
  state = { err: null as string | null };
  static getDerivedStateFromError(e: Error) { return { err: e.message }; }
  render() { return this.state.err ? <p className="pt-msg" role="alert">The interactive view could not start: {this.state.err}. WebGL may be unavailable. The details on this page are still correct.</p> : this.props.children; }
}

/** The part (class colour, or gold when shown in context) plus optional ghost of everything else. Geometry is shared with the model entry and
 *  is never disposed here; the materials created here are disposed on unmount. */
function PartModel({ entry, pd, cls, context, edgeCol, onBounds }: { entry: ModelEntry; pd: PartData; cls: string; context: boolean; edgeCol: string; onBounds: (c: THREE.Vector3, r: number) => void }) {
  const built = useMemo(() => {
    const g = new THREE.Group();
    const own = new Set<THREE.BufferGeometry>();
    const disposables: THREE.Material[] = [];
    const meshMat = new THREE.MeshStandardMaterial({ color: context ? GOLD : CLASS_COLOR[cls] ?? CLASS_COLOR.unknown, side: THREE.DoubleSide, metalness: 0.1, roughness: 0.6,
      emissive: new THREE.Color(context ? GOLD : "#000000"), emissiveIntensity: context ? 0.25 : 0, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    const lineMat = new THREE.LineBasicMaterial({ color: edgeCol, transparent: true, opacity: 0.55 });
    disposables.push(meshMat, lineMat);
    const add = (o: THREE.Object3D, m: THREE.Matrix4) => { o.matrixAutoUpdate = false; o.matrix.copy(m); o.matrixWorldNeedsUpdate = true; o.frustumCulled = false; g.add(o); };
    for (const it of pd.items) {
      own.add(it.geometry);
      add(it.line === "segments" ? new THREE.LineSegments(it.geometry, lineMat) : it.line === "strip" ? new THREE.Line(it.geometry, lineMat) : new THREE.Mesh(it.geometry, meshMat), it.matrix);
    }
    let bounds = { c: pd.center.clone(), r: pd.radius };
    if (context) {
      const ghost = new THREE.MeshStandardMaterial({ color: "#9aa4b2", side: THREE.DoubleSide, transparent: true, opacity: 0.13, depthWrite: false, metalness: 0.1, roughness: 0.7 });
      disposables.push(ghost);
      entry.root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh || own.has(m.geometry) || /__edges$/.test(o.name) || /__edges$/.test(o.parent?.name ?? "")) return;
        const c = new THREE.Mesh(m.geometry, ghost); c.renderOrder = 1; add(c, m.matrixWorld);
      });
      const b = entry.bounds();
      bounds = { c: b.getCenter(new THREE.Vector3()), r: Math.max(b.getSize(new THREE.Vector3()).length() / 2, pd.radius) };
    }
    return { g, disposables, bounds };
  }, [entry, pd, cls, context, edgeCol]);
  useEffect(() => () => built.disposables.forEach((m) => m.dispose()), [built]);
  useEffect(() => { onBounds(built.bounds.c, built.bounds.r); }, [built]); // eslint-disable-line react-hooks/exhaustive-deps
  return <primitive object={built.g} />;
}

function Rig({ center, radius, view }: { center: THREE.Vector3; radius: number; view: { id: ViewId; n: number } }) {
  const { camera, controls, invalidate } = useThree();
  useEffect(() => {
    const d = new THREE.Vector3(...DIRS[view.id]).normalize();
    camera.up.set(0, 0, 1);
    camera.position.copy(center).addScaledVector(d, radius * 3);
    camera.near = radius * 0.01; camera.far = radius * 60; (camera as THREE.PerspectiveCamera).updateProjectionMatrix();
    camera.lookAt(center);
    const c = controls as unknown as { target: THREE.Vector3; update: () => void } | null;
    if (c) { c.target.copy(center); c.update(); }
    invalidate();
  }, [view.id, view.n, center, radius, camera, controls, invalidate]);
  return null;
}

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function PartPreviewModal(p: PartInfo & { glbUrl: string; partNo: string; partClass: string; blocked?: string | null; actions?: PartActions; onClose: () => void }) {
  const theme = useTheme((t) => t.theme);
  const titleId = useId();
  const dlg = useRef<HTMLDivElement>(null);
  const [entry, setEntry] = useState<ModelEntry | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [view, setView] = useState<{ id: ViewId; n: number }>({ id: "iso", n: 0 });
  const [context, setContext] = useState(false);
  const [bounds, setBounds] = useState<{ c: THREE.Vector3; r: number } | null>(null);

  useEffect(() => {
    if (p.blocked) return;
    const release = retainModel(p.glbUrl);
    let live = true;
    loadModel(p.glbUrl).then((e) => live && setEntry(e)).catch((e) => live && setErr(e.message));
    return () => { live = false; release(); };
  }, [p.glbUrl, p.blocked]);
  const pd = useMemo(() => (entry && !entry.disposed ? entry.part(p.partNo) : null), [entry, p.partNo]);

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    dlg.current?.querySelector<HTMLElement>("button.pt-close")?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); p.onClose(); return; }
      if (e.key !== "Tab" || !dlg.current) return;
      const f = [...dlg.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1], a = document.activeElement;
      if (!dlg.current.contains(a)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && a === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && a === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("keydown", key, true); prev?.focus?.(); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const size: Size3 | null = sizeFromBbox(p.bboxMm) ?? (pd ? [pd.sizeM.x * 1000, pd.sizeM.y * 1000, pd.sizeM.z * 1000] : null);
  const edgeCol = theme === "dark" ? "#d9dfea" : "#1b2433";
  const problem = p.blocked ?? err ?? (entry && !pd ? `No mesh named ${p.partNo} in the 3D model (purchased or standard component, excluded body, or not modelled).` : null);
  const c = bounds?.c ?? new THREE.Vector3(), r = bounds?.r ?? 0.1;
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();       // React events bubble through portals: keep the row underneath out of it

  return createPortal(
    <div className="pt-back" onMouseDown={(e) => { if (e.target === e.currentTarget) p.onClose(); }} onClick={stop} onDoubleClick={stop} onKeyDown={stop} onKeyUp={stop} data-testid="part-modal-backdrop">
      <div ref={dlg} className="pt-modal" role="dialog" aria-modal="true" aria-labelledby={titleId} data-testid="part-modal">
        <header className="pt-modal-head">
          <h2 id={titleId}><span className="mono">{p.partNo}</span>{p.name ? <span className="muted"> {p.name}</span> : null}</h2>
          <button type="button" className="pt-close" onClick={p.onClose} aria-label="Close preview">Close</button>
        </header>
        <div className="pt-modal-body">
          <div className="pt-stage" data-testid="part-modal-stage">
            {problem ? <p className="pt-msg" role="status">{problem}</p>
              : !pd ? <p className="pt-msg" role="status">Loading the 3D model...</p>
              : (
                <Boundary>
                  <Canvas flat frameloop="demand" gl={{ antialias: true, preserveDrawingBuffer: true }} data-testid="part-modal-canvas" aria-label={`Interactive 3D view of ${p.partNo}`}>
                    <PerspectiveCamera makeDefault fov={40} near={0.001} far={100} position={[-1, -1, 1]} up={[0, 0, 1]} />
                    <ambientLight intensity={1.1} />
                    <directionalLight position={[2, -3, 4]} intensity={1.5} />
                    <directionalLight position={[-3, 2, -1]} intensity={0.6} />
                    <PartModel entry={entry!} pd={pd} cls={p.partClass} context={context} edgeCol={edgeCol} onBounds={(cc, rr) => setBounds({ c: cc, r: rr })} />
                    <OrbitControls makeDefault enableDamping={false} minDistance={r * 0.15} maxDistance={r * 12} />
                    <Rig center={c} radius={r} view={{ id: view.id, n: view.n + (context ? 1000 : 0) }} />
                  </Canvas>
                </Boundary>)}
          </div>
          <div className="pt-side">
            <dl className="pt-facts">
              <dt>Part</dt><dd className="mono">{p.partNo}</dd>
              {p.name && <><dt>Name</dt><dd>{p.name}</dd></>}
              <dt>Class</dt><dd>{p.role ?? p.partClass.replace(/_/g, " ")}</dd>
              <dt>Size</dt><dd data-testid="part-modal-size">{formatSizeMm(size)}</dd>
              {p.massG !== undefined && <><dt>Mass</dt><dd>{formatMassG(p.massG)}</dd></>}
            </dl>
            <div className="pt-tools" role="group" aria-label="View controls">
              {VIEWS.map(([id, l]) => <button key={id} type="button" aria-pressed={view.id === id} className={view.id === id ? "on" : ""} disabled={!pd} onClick={() => setView((v) => ({ id, n: v.n + 1 }))}>{l}</button>)}
              <button type="button" disabled={!pd} onClick={() => setView((v) => ({ id: "iso", n: v.n + 1 }))}>Reset view</button>
              <button type="button" aria-pressed={context} className={context ? "on" : ""} disabled={!pd} onClick={() => setContext((x) => !x)}>Show in context</button>
            </div>
            {p.actions && (
              <div className="pt-acts" role="group" aria-label="Part actions" data-testid="modal-actions">
                <button type="button" onClick={() => { p.onClose(); p.actions!.onToggleSkip(); }}>{p.actions.skipped ? "Include this part" : "Skip this part"}</button>
                <button type="button" className="sk-danger" onClick={() => { p.onClose(); p.actions!.onDelete(); }}>Delete this part</button>
              </div>)}
            <p className="muted pt-help">Drag to rotate, scroll or pinch to zoom, right-drag or two fingers to pan. Esc closes. Size is along the model axes (X aft, Y starboard, Z up).</p>
          </div>
        </div>
      </div>
    </div>, document.body);
}
