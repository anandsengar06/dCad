import { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, ThreeEvent, useThree } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, OrbitControls, OrthographicCamera, PerspectiveCamera, TransformControls, useGLTF } from "@react-three/drei";
import * as THREE from "three";
import { useTheme, useViewer, ViewName } from "../store";
import { buildSteps, ExplodeStep, PartBox } from "./explode";
import { viewMatrix } from "../orientation";

import { CLASS_COLOR, GOLD } from "./colors";
import { creasedNormals, simplifyEdges, VIEWER_NORMAL_CELL_M } from "./viewerGeometry";
import { partOf, pickPart } from "./viewerPick";
export { CLASS_COLOR, GOLD };
// Directions are camera positions in aircraft axes (X aft, Y starboard, Z up). "front" looks at the nose.
const DIRS: Record<ViewName, [number, number, number]> = {
  iso: [-1, -1.2, 0.9], front: [-1, 0, 0.0001], back: [1, 0, 0.0001], left: [0, -1, 0.0001], right: [0, 1, 0.0001],
  top: [0, 0.0001, 1], bottom: [0, 0.0001, -1],
};

/** Balance overlay in metres (aircraft frame): CG point, the allowed CG band (forward..aft limit x across the modelled
 *  panel span) and the MAC chord line at its span station. Display only; nothing here moves geometry. */
export interface BalanceOverlay {
  cg: [number, number, number];
  band: { x0: number; x1: number; y0: number; y1: number; z: number } | null;
  mac: { x0: number; x1: number; y: number; z: number } | null;
}

export interface SceneProps {
  url: string; classes: Record<string, string>; cgM?: number[] | null; onReady?: (partNos: string[]) => void; hero?: boolean;
  balance?: BalanceOverlay | null;
  keepout?: KeepoutOverlay | null;
  /** Colour override per part number (status tint of the Simple workspace: fail / review / pass). The selected part stays gold. */
  tint?: Record<string, string>;
  /** One measured spot in metres (aircraft frame), e.g. where a finding was measured. Display only. */
  spot?: number[] | null;
}

/** Antenna keep-out overlay in metres (aircraft frame): antenna boxes, their zones (one box per source kind) and the checked sources.
 *  Display only (geometry check, no RF pattern); nothing here moves geometry. */
export interface KeepoutBox { min: [number, number, number]; max: [number, number, number]; color: string; role: "antenna" | "zone" | "source"; hit?: boolean }
export interface KeepoutOverlay { boxes: KeepoutBox[] }

function disposeGroup(g: THREE.Object3D) {
  g.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose?.(); (m.material as THREE.Material | undefined)?.dispose?.(); });
}

function KeepoutMarks({ o }: { o: KeepoutOverlay }) {
  const group = useMemo(() => {
    const g = new THREE.Group();
    g.name = "keepout-zones";
    for (const b of o.boxes) {
      const size = new THREE.Vector3(b.max[0] - b.min[0], b.max[1] - b.min[1], b.max[2] - b.min[2]);
      const c = new THREE.Vector3((b.max[0] + b.min[0]) / 2, (b.max[1] + b.min[1]) / 2, (b.max[2] + b.min[2]) / 2);
      const geo = new THREE.BoxGeometry(Math.max(size.x, 1e-4), Math.max(size.y, 1e-4), Math.max(size.z, 1e-4));
      const fill = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: b.hit ? "#ff3b30" : b.color, transparent: true, opacity: b.role === "zone" ? 0.07 : b.role === "antenna" ? 0.7 : 0.45, depthWrite: false, depthTest: false }));
      fill.position.copy(c); fill.renderOrder = 9; g.add(fill);
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({ color: b.hit ? "#ff3b30" : b.color, transparent: true, opacity: b.role === "zone" ? 0.55 : 1, depthTest: false }));
      edges.position.copy(c); edges.renderOrder = 10; g.add(edges);
    }
    return g;
  }, [o]);
  useEffect(() => () => disposeGroup(group), [group]);
  return <primitive object={group} />;
}

function BalanceMarks({ o, r }: { o: BalanceOverlay; r: number }) {
  const group = useMemo(() => {
    const g = new THREE.Group();
    const s = Math.max(r * 0.022, 0.002);
    const top = (m: THREE.Object3D) => { m.renderOrder = 10; g.add(m); };
    const line = (pts: THREE.Vector3[], color: string, opacity = 1) => {
      top(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, depthTest: false, transparent: true, opacity })));
    };
    if (o.band) {
      const { x0, x1, y0, y1, z } = o.band;
      const plane = new THREE.Mesh(new THREE.PlaneGeometry(Math.abs(x1 - x0), Math.abs(y1 - y0)),
        new THREE.MeshBasicMaterial({ color: "#5fd6a4", transparent: true, opacity: 0.22, side: THREE.DoubleSide, depthTest: false, depthWrite: false }));
      plane.position.set((x0 + x1) / 2, (y0 + y1) / 2, z);
      plane.name = "balance-band";
      top(plane);
      line([new THREE.Vector3(x0, y0, z), new THREE.Vector3(x0, y1, z)], "#5fd6a4", 0.9);
      line([new THREE.Vector3(x1, y0, z), new THREE.Vector3(x1, y1, z)], "#5fd6a4", 0.9);
    }
    if (o.mac) line([new THREE.Vector3(o.mac.x0, o.mac.y, o.mac.z), new THREE.Vector3(o.mac.x1, o.mac.y, o.mac.z)], "#ffffff", 0.95);
    const c = new THREE.Vector3(...o.cg);
    const ball = new THREE.Mesh(new THREE.SphereGeometry(s, 24, 16), new THREE.MeshBasicMaterial({ color: "#ffffff", depthTest: false }));
    ball.position.copy(c); ball.name = "balance-cg"; top(ball);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(s * 1.45, s * 0.22, 8, 32), new THREE.MeshBasicMaterial({ color: GOLD, depthTest: false }));
    ring.position.copy(c); top(ring);
    for (const d of [new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1)])
      line([c.clone().addScaledVector(d, -s * 4), c.clone().addScaledVector(d, s * 4)], GOLD);
    return g;
  }, [o, r]);
  useEffect(() => () => disposeGroup(group), [group]);
  return <primitive object={group} />;
}

/** Bounding box of an object in the model's OWN frame (relative to `root`), so explode, drag and bounds stay in model space
 *  when the whole model is turned by the orientation panel (the turn is a transform of the parent group, never of the geometry). */
function localBox(o: THREE.Object3D, root: THREE.Object3D): THREE.Box3 {
  root.updateWorldMatrix(true, true);
  const inv = root.matrixWorld.clone().invert();
  const box = new THREE.Box3();
  o.traverse((c) => {
    const m = c as THREE.Mesh;
    if (!m.isMesh || !m.geometry) return;
    if (!m.geometry.boundingBox) m.geometry.computeBoundingBox();
    box.union(m.geometry.boundingBox!.clone().applyMatrix4(inv.clone().multiply(m.matrixWorld)));
  });
  return box;
}

// ---- performance helpers (docs/PERFORMANCE.md)
// The parsed GLB stays in drei's loader cache while any viewer shows it; when the last one closes it is dropped (after a grace period, so going
// back and forth between pages reuses it) and its GPU buffers are freed. Without this every design opened stayed in memory until the tab closed.
const gltfUsers = new Map<string, number>();
const gltfDrop = new Map<string, ReturnType<typeof setTimeout>>();
const GLTF_KEEP_MS = 30000;
function holdGltf(url: string, scene: THREE.Object3D): () => void {
  gltfUsers.set(url, (gltfUsers.get(url) ?? 0) + 1);
  const t = gltfDrop.get(url); if (t) { clearTimeout(t); gltfDrop.delete(url); }
  return () => {
    const n = (gltfUsers.get(url) ?? 1) - 1;
    if (n > 0) { gltfUsers.set(url, n); return; }
    gltfUsers.delete(url);
    gltfDrop.set(url, setTimeout(() => {
      gltfDrop.delete(url);
      if (gltfUsers.has(url)) return;
      useGLTF.clear(url);
      scene.traverse((o) => { (o as THREE.Mesh).geometry?.dispose?.(); });
    }, GLTF_KEEP_MS));
  };
}
const noRaycast = () => { /* edge lines are display only: never hit-tested */ };


function Model({ url, classes, tint, onBounds, onReady }: { url: string; classes: Record<string, string>; tint?: Record<string, string>;
  onBounds: (c: THREE.Vector3, r: number, b: THREE.Box3) => void; onReady?: (p: string[]) => void }) {
  const gltf = useGLTF(url);
  const invalidate = useThree((s) => s.invalidate);
  const scene = useMemo(() => {
    const sc = gltf.scene.clone(true);
    const r0 = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3()).length() / 2;
    const minEdge = Math.min(Math.max(r0 * 1e-3, 1e-4), 1e-3);       // 0.1 mm .. 1 mm, about a pixel at full-model zoom
    // Smooth shading only across gentle surfaces; keep real creases sharp so parts do not look warped.
    sc.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.isMesh && !o.name.endsWith("__edges") && m.geometry?.attributes?.position) {
        try {
          const orig = m.geometry;
          m.geometry = creasedNormals(orig, THREE.MathUtils.degToRad(32), VIEWER_NORMAL_CELL_M);  // a non-indexed copy for an indexed original (the cached file stays as is)
          if (m.geometry !== orig) m.userData.ownGeometry = true;
        } catch { /* keep original */ }
      }
      // Edge overlays are drawn but never ray-cast: a pointer press used to test every one of the (often hundreds of thousands of) edge
      // segments with a 1 m line threshold, so nearly all of them "hit" and the press froze the page for seconds. Parts are still picked by
      // their faces, which lie right under their edges.
      if ((o as THREE.Line).isLine) {
        o.raycast = noRaycast;
        const l = o as THREE.LineSegments;
        if (l.isLineSegments) { const g = simplifyEdges(l.geometry, minEdge); if (g) { l.geometry = g; o.userData.ownGeometry = true; } }
      }
    });
    return sc;
  }, [gltf]);
  useEffect(() => holdGltf(url, gltf.scene), [url, gltf]);
  // free the GPU buffers of the per-view geometry (creased normals) when the model changes or the view closes
  useEffect(() => () => { scene.traverse((o) => { if (o.userData.ownGeometry) (o as THREE.Mesh).geometry.dispose(); }); }, [scene]);
  // one material per look (colour, selection, opacity, render mode) shared by every part that has that look, disposed with the view
  const mats = useMemo(() => new Map<string, THREE.Material>(), [scene]);
  useEffect(() => () => { mats.forEach((m) => m.dispose()); mats.clear(); }, [mats]);
  const { mode, selected, hidden, isolated, select, explode, explodeAxis, moveMode, offsets, setOffset, stepScale, showTrace, sequential, setStepLabels, xray, xrayOpacity, partOpacity, stepOrder } = useViewer();
  const edgeCol = useTheme((t) => t.theme) === "dark" ? "#d9dfea" : "#1b2433";
  const known = useMemo(() => {
    const s = new Set<string>();
    scene.traverse((o) => { if ((o as THREE.Mesh).isMesh && o.name && !o.name.endsWith("__edges")) s.add(o.name); });
    return s;
  }, [scene]);

  useEffect(() => {
    const box = localBox(scene, scene);
    const c = box.getCenter(new THREE.Vector3());
    onBounds(c, Math.max(box.getSize(new THREE.Vector3()).length() / 2, 0.01), box);
    onReady?.([...known].sort());
  }, [scene, known]); // eslint-disable-line

  // exploded view: every part (and its edge lines) moves away from the assembly centre; positions are kept so 0 restores the assembly
  const explodeInfo = useMemo(() => {
    const centers = new Map<string, THREE.Vector3>();
    const boxes = new Map<string, PartBox>();
    const all = new THREE.Box3();
    scene.traverse((o) => {
      if ((o as THREE.Mesh).isMesh && known.has(o.name)) {
        const b = localBox(o, scene);
        centers.set(o.name, b.getCenter(new THREE.Vector3()));
        boxes.set(o.name, { center: b.getCenter(new THREE.Vector3()), size: b.getSize(new THREE.Vector3()) });
        all.union(b);
      }
      o.userData.base = o.position.clone();
    });
    const sz = all.getSize(new THREE.Vector3());
    const main = sz.x >= sz.y && sz.x >= sz.z ? 0 : sz.y >= sz.z ? 1 : 2;       // assembly's long axis = how it is built up
    return { centers, boxes, centre: all.getCenter(new THREE.Vector3()), size: sz.length(), main, half: sz.clone().multiplyScalar(0.5) };
  }, [scene, known]);

  const steps: ExplodeStep[] = useMemo(() => buildSteps(explodeInfo.boxes, explodeInfo.centre, explodeInfo.size, explodeInfo.main, (p) => classes[p] ?? "unknown"), [explodeInfo, classes]);
  useEffect(() => { setStepLabels(steps.map((x) => x.label)); }, [steps]); // eslint-disable-line
  const stepOf = useMemo(() => { const m = new Map<string, { i: number; d: THREE.Vector3 }>(); steps.forEach((st, i) => st.deltas.forEach((d, p) => m.set(p, { i, d }))); return m; }, [steps]);
  const progressOf = (i: number) => (sequential ? Math.min(1, Math.max(0, explode * steps.length - Math.max(stepOrder.indexOf(i), 0))) : Math.max(0, explode * (stepScale[i] ?? 1)));

  const explodeOff = useMemo(() => (part: string): THREE.Vector3 => {
    const K = 1.9, axisVec: Record<string, THREE.Vector3> = { x: new THREE.Vector3(1, 0, 0), y: new THREE.Vector3(0, 1, 0), z: new THREE.Vector3(0, 0, 1) };
    const c = explodeInfo.centers.get(part);
    const off = new THREE.Vector3();
    if (explodeAxis === "cad") {
      const st = stepOf.get(part);
      if (st && explode > 0) off.copy(st.d).multiplyScalar(progressOf(st.i));
    } else if (c && explode > 0) {
      const d = c.clone().sub(explodeInfo.centre);
      if (explodeAxis === "axial") {
        // strictly along the assembly's own axis: every part keeps its transverse position, so spar, pins and holes stay collinear
        off.setComponent(explodeInfo.main, d.getComponent(explodeInfo.main) * explode * K);
      } else if (explodeAxis === "mating") {
        // each part moves along its own mating axis: slender/in-line parts along the assembly axis, hatches / components / cross pins vertically
        // EPP moulded shells (-SHU upper / -SHL lower) open like their mould halves: upper up, lower down
        const vertical = /-HCH|-QR\d|-SCR$|-SH[UL]$/.test(part) || classes[part] === "component";
        const up = /-SHU$/.test(part) || (!/-SHL$/.test(part) && d.z >= -0.0005 && !/-HCH/.test(part));
        if (vertical) off.z = (up ? 1 : -1) * Math.max(Math.abs(d.z) * K, explodeInfo.size * (/-SH[UL]$/.test(part) ? 0.12 : 0.22)) * explode;
        else off.setComponent(explodeInfo.main, d.getComponent(explodeInfo.main) * explode * K);
      } else if (explodeAxis === "radial") off.copy(d).multiplyScalar(explode * K);
      else off.copy(axisVec[explodeAxis]).multiplyScalar(d.dot(axisVec[explodeAxis]) * explode * K * 1.3);
    }
    return off;
  }, [explode, explodeAxis, explodeInfo, classes, stepOf, stepScale, sequential, steps, stepOrder]); // eslint-disable-line

  useEffect(() => {
    scene.traverse((o) => {
      const part = partOf(o, known);
      if (!part || !o.userData.base) return;
      const u = offsets[part];
      o.position.copy(o.userData.base).add(explodeOff(part));
      if (u) o.position.add(new THREE.Vector3(u[0], u[1], u[2]));          // drag moves made by the user
    });
    invalidate();
  }, [scene, known, explodeOff, offsets, explodeInfo, invalidate]);

  // trace lines + arrowheads from each part's assembled position to where the step takes it (SolidWorks-style explode lines)
  const trace = useMemo(() => new THREE.Group(), []);
  useEffect(() => {
    trace.traverse((o) => { if (o !== trace) { const m = o as THREE.Mesh; m.geometry?.dispose?.(); (m.material as THREE.Material | undefined)?.dispose?.(); } });
    trace.clear();
    invalidate();
    if (explodeAxis !== "cad" || !showTrace || explode <= 0) return;
    const unit = explodeInfo.size;
    const mat = new THREE.LineDashedMaterial({ color: new THREE.Color(GOLD), dashSize: unit * 0.012, gapSize: unit * 0.008, depthTest: false, transparent: true, opacity: 0.95 });
    const coneMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(GOLD), depthTest: false });
    steps.forEach((st, i) => st.deltas.forEach((d, part) => {
      const f = progressOf(i); const c = explodeInfo.centers.get(part);
      if (!c || f <= 0.01 || hidden.has(part)) return;
      const a = c.clone(), b = c.clone().addScaledVector(d, f);
      if (a.distanceTo(b) < unit * 0.01) return;
      const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), mat); line.computeLineDistances(); line.renderOrder = 5; trace.add(line);
      const cone = new THREE.Mesh(new THREE.ConeGeometry(unit * 0.008, unit * 0.028, 12), coneMat);
      cone.position.copy(b); cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.clone().normalize()); cone.renderOrder = 5; trace.add(cone);
    }));
  }, [trace, steps, explode, explodeAxis, showTrace, sequential, stepScale, stepOrder, hidden, explodeInfo]); // eslint-disable-line

  // drag handle: an empty object at the selected part's current centre
  const proxy = useMemo(() => new THREE.Object3D(), []);
  const dragging = useRef(false);
  useEffect(() => {
    if (!selected || dragging.current) return;
    const c = explodeInfo.centers.get(selected);
    if (!c) return;
    const u = offsets[selected] ?? [0, 0, 0];
    proxy.position.copy(c).add(explodeOff(selected)).add(new THREE.Vector3(u[0], u[1], u[2]));
    invalidate();
  }, [selected, explodeOff, offsets, explodeInfo, proxy, invalidate]);

  useEffect(() => {
    scene.traverse((o) => {
      const part = partOf(o, known);
      if (!part) return;
      const isEdge = o.name.endsWith("__edges") || (o.parent?.name ?? "").endsWith("__edges");
      const visible = !hidden.has(part) && (isolated === null || isolated === part);
      o.visible = visible && (!isEdge || mode !== "shaded");
      if ((o as THREE.Mesh).isMesh) {
        const m = o as THREE.Mesh;
        const base = classes[part] ?? "unknown";
        const sel = part === selected;
        const op = partOpacity[part] ?? (xray ? xrayOpacity : 1);          // SolidWorks-style transparency: per part, or the whole assembly (X-ray)
        const color = sel ? GOLD : tint?.[part] ?? CLASS_COLOR[base] ?? CLASS_COLOR.unknown;
        const key = `m|${color}|${sel}|${op}|${mode === "wireframe"}`;
        let mat = mats.get(key);
        if (!mat) {
          mat = new THREE.MeshStandardMaterial({
            color, side: THREE.DoubleSide, metalness: 0.1, roughness: 0.6,
            wireframe: mode === "wireframe", emissive: sel ? new THREE.Color(GOLD) : new THREE.Color("#000000"),
            emissiveIntensity: sel ? 0.35 : 0, transparent: sel || op < 1, opacity: Math.min(op, sel ? 0.38 : 1), depthWrite: !(sel || op < 1), polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
          });
          mats.set(key, mat);
        }
        m.material = mat;
        m.visible = visible;
        // a hidden / non-isolated part is never ray-cast, so it cannot be clicked through the parts in front of it
        m.raycast = visible ? THREE.Mesh.prototype.raycast : noRaycast;
        m.renderOrder = sel ? 2 : 0;
      } else if ((o as THREE.Line).isLine) {
        const sel = part === selected;
        const key = `l|${sel ? GOLD : edgeCol}|${sel}`;
        let mat = mats.get(key);
        if (!mat) { mat = new THREE.LineBasicMaterial({ color: sel ? GOLD : edgeCol, transparent: true, opacity: sel ? 1 : 0.4 }); mats.set(key, mat); }
        (o as THREE.Line).material = mat;
      }
    });
    invalidate();
  }, [scene, mats, mode, selected, hidden, isolated, classes, tint, known, edgeCol, xray, xrayOpacity, partOpacity, invalidate]);

  const click = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    // nearest SHOWN part along the ray: hidden and non-isolated parts are skipped (also guarded by their no-op raycast above)
    select(pickPart(e.intersections, known, hidden, isolated));
  };
  return (
    <>
      <primitive object={scene} onClick={click} />
      <primitive object={proxy} />
      <primitive object={trace} />
      {moveMode && selected && (
        <TransformControls object={proxy} mode="translate" space="local" size={0.8}
          onMouseDown={() => { dragging.current = true; }} onMouseUp={() => { dragging.current = false; }}
          onObjectChange={() => {
            const c = explodeInfo.centers.get(selected);
            if (!c) return;
            const b = c.clone().add(explodeOff(selected));
            setOffset(selected, [proxy.position.x - b.x, proxy.position.y - b.y, proxy.position.z - b.z]);
          }} />
      )}
    </>
  );
}

function CameraRig({ center, radius }: { center: THREE.Vector3; radius: number }) {
  const { view, ortho } = useViewer();
  const { camera, controls, size, invalidate } = useThree();
  useEffect(() => {
    const d = new THREE.Vector3(...DIRS[view.name]).normalize();
    camera.up.set(0, 0, 1);
    camera.position.copy(center).addScaledVector(d, radius * 3.2);
    if ((camera as THREE.OrthographicCamera).isOrthographicCamera) {
      const oc = camera as THREE.OrthographicCamera;
      oc.zoom = Math.min(size.width, size.height) / (radius * 2.6);
      oc.updateProjectionMatrix();
    }
    camera.lookAt(center);
    const c = controls as unknown as { target: THREE.Vector3; update: () => void } | null;
    if (c) { c.target.copy(center); c.update(); }
    invalidate();
  }, [view.n, ortho, center, radius, camera, controls, size.width, size.height, invalidate]);
  return null;
}

function ZoomRig({ radius }: { radius: number }) {
  const zoom = useViewer((s) => s.zoom);
  const { camera, controls, invalidate } = useThree();
  useEffect(() => {
    if (zoom.n === 0) return;
    const c = controls as unknown as { target: THREE.Vector3; update: () => void } | null;
    if ((camera as THREE.OrthographicCamera).isOrthographicCamera) {
      const oc = camera as THREE.OrthographicCamera;
      oc.zoom = Math.min(Math.max(oc.zoom / zoom.f, 20), 20000); oc.updateProjectionMatrix();
    } else if (c) {
      const v = camera.position.clone().sub(c.target);
      const dist = Math.min(Math.max(v.length() * zoom.f, radius * 0.25), radius * 14);
      camera.position.copy(c.target).add(v.normalize().multiplyScalar(dist));
    }
    c?.update();
    invalidate();
  }, [zoom.n]); // eslint-disable-line
  return null;
}

export default function Scene({ url, classes, cgM, onReady, hero, balance, keepout, tint, spot }: SceneProps) {
  const theme = useTheme((t) => t.theme);
  const ortho = useViewer((s) => s.ortho);
  const showCg = useViewer((s) => s.showCg);
  const select = useViewer((s) => s.select);
  const center = useRef(new THREE.Vector3());
  const boxRef = useRef(new THREE.Box3());
  const ground = useViewer((s) => s.ground);
  const gapMm = useViewer((s) => s.groundGapMm);
  const setBelowMm = useViewer((s) => s.setBelowMm);
  const radius = useRef(0.5);
  const [, force] = useMemoState();
  const [focus, setFocus] = useState(!hero);          // in the dashboard hero, wheel-zoom only after a click so the page still scrolls
  const [spin, setSpin] = useState(!!hero);
  const orient = useViewer((s) => s.orient);
  const turn = useMemo(() => { const m = viewMatrix(orient); return new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().set(m[0][0], m[0][1], m[0][2], 0, m[1][0], m[1][1], m[1][2], 0, m[2][0], m[2][1], m[2][2], 0, 0, 0, 0, 1)); }, [orient]);
  const pivot = center.current.clone().sub(center.current.clone().applyQuaternion(turn));      // turn about the model centre: the camera target does not move
  // Ground controls are VIEW-ONLY: they lift the displayed model, never the geometry. Lowest world point of the model's box after the orientation turn.
  const lowZ = (() => {
    const b = boxRef.current; if (b.isEmpty()) return 0;
    let m = Infinity;
    for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) m = Math.min(m, new THREE.Vector3(x, y, z).applyQuaternion(turn).add(pivot).z);
    return m;
  })();
  const gap = gapMm / 1000;
  const lift = ground === "snap" ? gap - lowZ : ground === "above" ? Math.max(0, gap - lowZ) : 0;
  useEffect(() => { setBelowMm(Math.max(0, -lowZ) * 1000); }, [lowZ]); // eslint-disable-line
  return (
    <div style={{ width: "100%", height: "100%" }} onPointerDownCapture={() => hero && setFocus(true)} onPointerLeave={() => hero && setFocus(false)}>
    {/* Render on demand: a frame is drawn only when something changed (orbit, zoom, selection, explode...), not 60 times a second while
        the model sits still. The dashboard hero keeps the continuous loop only while it spins. The pixel ratio is capped at 1.5: on
        high-DPI laptop screens (150-200 % scaling) a full-resolution canvas costs up to 4x the pixels for little visible gain. */}
    <Canvas flat frameloop={hero && spin ? "always" : "demand"} dpr={[1, 1.5]} onPointerMissed={() => !hero && select(null)} gl={{ preserveDrawingBuffer: true, antialias: true, powerPreference: "high-performance" }} data-testid="viewer-canvas">
      {ortho
        ? <OrthographicCamera makeDefault near={0.001} far={100} position={[-1, -1, 1]} up={[0, 0, 1]} />
        : <PerspectiveCamera makeDefault near={0.001} far={100} fov={40} position={[-1, -1, 1]} up={[0, 0, 1]} />}
      <ambientLight intensity={1.1} />
      <directionalLight position={[2, -3, 4]} intensity={1.5} />
      <directionalLight position={[-3, 2, -1]} intensity={0.6} />
      {/* Orientation panel: the whole model (parts, drag handle, explode lines, CG and balance marks) turns about its own centre as ONE group;
          the camera, ground grid and axis gizmo stay fixed in the world. Everything inside is computed in the model's frame. */}
      <group position={[pivot.x, pivot.y, pivot.z + lift]} quaternion={turn}>
        <Model url={url} classes={classes} tint={tint} onReady={onReady}
          onBounds={(c, r, b) => { center.current.copy(c); boxRef.current.copy(b); radius.current = r; force(); }} />
        {showCg && cgM && (
          <mesh position={cgM as [number, number, number]}>
            <sphereGeometry args={[radius.current * 0.04, 24, 16]} /><meshBasicMaterial color="#ff2d55" depthTest={false} />
          </mesh>
        )}
        {spot && spot.length >= 3 && (
          <mesh position={spot as [number, number, number]} renderOrder={12}>
            <sphereGeometry args={[Math.max(radius.current * 0.03, 0.002), 20, 14]} /><meshBasicMaterial color="#ff2d55" depthTest={false} transparent opacity={0.9} />
          </mesh>
        )}
        {balance && <BalanceMarks o={balance} r={radius.current} />}
        {keepout && <KeepoutMarks o={keepout} />}
      </group>
      {!hero && <gridHelper args={[2, 40, theme === "dark" ? "#2d3037" : "#c4c8cf", theme === "dark" ? "#16181c" : "#e3e5e9"]} rotation={[Math.PI / 2, 0, 0]} position={[0, 0, -0.0005]} />}
      <OrbitControls makeDefault enableDamping={false} autoRotate={spin} autoRotateSpeed={0.8} enableZoom={focus} enablePan={!hero}
        minDistance={radius.current * 0.25} maxDistance={radius.current * 14} onStart={() => setSpin(false)} />
      <CameraRig center={center.current} radius={radius.current} />
      {!hero && <GizmoHelper alignment="bottom-right" margin={[72, 72]}><GizmoViewport axisColors={["#ff5a4d", "#4dd27a", "#5b8cff"]} labelColor="#0b0d12" /></GizmoHelper>}
      <ZoomRig radius={radius.current} />
    </Canvas>
    </div>
  );
}

function useMemoState(): [number, () => void] {
  const [n, setN] = useState(0);
  return [n, () => setN((x) => x + 1)];
}
