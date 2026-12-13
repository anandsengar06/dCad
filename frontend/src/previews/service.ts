import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { creasedNormals, simplifyEdges, VIEWER_NORMAL_CELL_M } from "../components/viewerGeometry";
import { CLASS_COLOR } from "../components/colors";
import { Cancelled, QueueHandle, Size3, ThemeName, WorkQueue, thumbKey } from "./helpers";

/** Part previews: ONE offscreen WebGL renderer for every thumbnail of the app, one parsed model per GLB url (the same file the viewer loads),
 *  a prioritised queue that renders in small time slices, and an in-memory LRU of the resulting images (blob urls).
 *  Nothing here creates a canvas per row: the browser allows only about 16 live WebGL contexts. */

export type ThumbResult =
  | { ok: true; src: string; sizeMm: Size3; px: number }
  | { ok: false; kind: "nomesh" | "error" | "webgl"; reason: string };

export interface Item { geometry: THREE.BufferGeometry; matrix: THREE.Matrix4; line: "segments" | "strip" | null }
export interface PartData { items: Item[]; box: Box; sizeM: THREE.Vector3; center: THREE.Vector3; radius: number; ext: Map<string, [number, number, number, number]> }
type Box = THREE.Box3;

const EDGE = /__edges$/;
/** Pseudo part number that draws every mesh of the model together (used by the project cards and the one-part preview). */
export const ALL = "*";

export class ModelEntry {
  readonly root: THREE.Group;
  readonly known = new Set<string>();
  private index = new Map<string, THREE.Object3D[]>();
  private data = new Map<string, PartData | null>();
  disposed = false;
  private edgeTol: number | null = null;
  constructor(readonly url: string, scene: THREE.Group) {
    this.root = scene;
    scene.updateMatrixWorld(true);
    scene.traverse((o) => { const m = o as THREE.Mesh; if (m.isMesh && o.name && !EDGE.test(o.name)) this.known.add(o.name); });
    scene.traverse((o) => {
      const d = o as THREE.Mesh & THREE.Line;
      if (!d.isMesh && !d.isLine) return;
      for (let n: THREE.Object3D | null = o; n; n = n.parent) {
        const nm = n.name.replace(EDGE, "");
        if (this.known.has(nm)) { (this.index.get(nm) ?? this.index.set(nm, []).get(nm)!).push(o); return; }
      }
    });
  }
  partNos(): string[] { return [...this.known].sort(); }
  /** Geometry of one part, or null when the file has no mesh under that name. Creased normals (like the viewer) are built here, once, on demand. */
  part(partNo: string): PartData | null {
    if (this.data.has(partNo)) return this.data.get(partNo)!;
    let objs = this.index.get(partNo);
    if (!objs && partNo === ALL) {                     // the whole model as one picture (project cards, single-part preview)
      objs = []; this.root.traverse((o) => { const d = o as THREE.Mesh & THREE.Line; if (d.isMesh || d.isLine) objs!.push(o); });
    }
    if (!objs) {                                       // a group named like the part holding its meshes
      const g = this.root.getObjectByName(partNo);
      if (g) { objs = []; g.traverse((o) => { const d = o as THREE.Mesh & THREE.Line; if (d.isMesh || d.isLine) objs!.push(o); }); }
    }
    const items: Item[] = [];
    const box = new THREE.Box3();
    for (const o of objs ?? []) {
      const m = o as THREE.Mesh & THREE.LineSegments;
      if (m.isMesh) {
        if (EDGE.test(o.name) || EDGE.test(o.parent?.name ?? "") || !m.geometry?.attributes?.position) continue;
        if (!m.userData.creased) {
          m.userData.creased = true;
          try { const old = m.geometry; m.geometry = creasedNormals(old, THREE.MathUtils.degToRad(32), VIEWER_NORMAL_CELL_M); if (m.geometry !== old) old.dispose(); } catch { /* keep the original normals */ }
        }
        m.geometry.computeBoundingBox();
        box.union(m.geometry.boundingBox!.clone().applyMatrix4(m.matrixWorld));
        items.push({ geometry: m.geometry, matrix: m.matrixWorld.clone(), line: null });
      } else if (m.isLine && m.geometry?.attributes?.position) {
        if (m.isLineSegments && !m.userData.simplified) {          // same lighter edge overlay as the viewer (display only)
          m.userData.simplified = true;
          if (this.edgeTol === null) { const r = new THREE.Box3().setFromObject(this.root).getSize(new THREE.Vector3()).length() / 2; this.edgeTol = Math.min(Math.max(r * 1e-3, 1e-4), 1e-3); }
          const g = simplifyEdges(m.geometry, this.edgeTol);
          if (g) { m.geometry.dispose(); m.geometry = g; }
        }
        items.push({ geometry: m.geometry, matrix: m.matrixWorld.clone(), line: m.isLineSegments ? "segments" : "strip" });
      }
    }
    const pd: PartData | null = items.some((i) => !i.line) && !box.isEmpty()
      ? { items, box, sizeM: box.getSize(new THREE.Vector3()), center: box.getCenter(new THREE.Vector3()), radius: Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1e-6), ext: new Map() }
      : null;
    this.data.set(partNo, pd);
    return pd;
  }
  bounds(): THREE.Box3 { return new THREE.Box3().setFromObject(this.root); }
  dispose() {
    this.disposed = true;
    this.root.traverse((o) => { const g = (o as THREE.Mesh).geometry as THREE.BufferGeometry | undefined; g?.dispose?.(); });
    this.data.clear(); this.index.clear();
  }
}

// ---------------------------------------------------------------- models
const models = new Map<string, Promise<ModelEntry>>();
const loaded = new Map<string, ModelEntry>();
let loader: GLTFLoader | null = null;

export class PreviewError extends Error { constructor(readonly kind: "error" | "webgl", msg: string) { super(msg); } }

export function loadModel(url: string): Promise<ModelEntry> {
  let p = models.get(url);
  if (!p) {
    p = (async () => {
      const r = await fetch(url);
      if (!r.ok) {
        let d = r.statusText;
        try { d = (await r.json()).detail ?? d; } catch { /* not json */ }
        throw new PreviewError("error", r.status === 409 ? `No 3D model yet: ${d}` : `The 3D model could not be loaded (${r.status} ${d})`);
      }
      const buf = await r.arrayBuffer();
      if (!loader) { loader = new GLTFLoader(); loader.setMeshoptDecoder(MeshoptDecoder); }
      const gltf = await loader.parseAsync(buf, "");
      const e = new ModelEntry(url, gltf.scene as THREE.Group);
      loaded.set(url, e);
      return e;
    })().catch((e) => { models.delete(url); throw e instanceof PreviewError ? e : new PreviewError("error", `The 3D model could not be read: ${e?.message ?? e}`); });
    models.set(url, p);
  }
  return p;
}

// ---------------------------------------------------------------- consumers and teardown
const consumers = new Map<string, number>();
let teardownTimer: ReturnType<typeof setTimeout> | null = null;
const TEARDOWN_MS = 8000;

/** Mounted thumbs / popovers / the modal hold their model; when nobody holds any, the models and the renderer are disposed after a grace period. */
export function retainModel(url: string): () => void {
  consumers.set(url, (consumers.get(url) ?? 0) + 1);
  if (teardownTimer) { clearTimeout(teardownTimer); teardownTimer = null; }
  let done = false;
  return () => {
    if (done) return; done = true;
    const n = (consumers.get(url) ?? 1) - 1;
    if (n <= 0) consumers.delete(url); else consumers.set(url, n);
    if (consumers.size === 0 && !teardownTimer) teardownTimer = setTimeout(tryTeardown, TEARDOWN_MS);
  };
}
function tryTeardown() {
  teardownTimer = null;
  if (consumers.size > 0) return;
  if (queue.size > 0) { teardownTimer = setTimeout(tryTeardown, TEARDOWN_MS); return; }
  disposeAll();
}
export function disposeAll() {
  for (const e of loaded.values()) e.dispose();
  loaded.clear(); models.clear();
  for (const m of mats.values()) m.dispose();
  mats.clear();
  for (const m of stepMats.values()) m.dispose();
  stepMats.clear();
  if (gl) {
    const g = gl; gl = null;
    g.renderer.dispose(); g.renderer.forceContextLoss();
  }
}
/** For tests: number of live things this module holds. */
export function liveStats() { return { models: loaded.size, renderer: !!gl, cached: cache.size, consumers: [...consumers.values()].reduce((a, b) => a + b, 0) }; }

// ---------------------------------------------------------------- renderer
interface GL { renderer: THREE.WebGLRenderer; scene: THREE.Scene; camera: THREE.OrthographicCamera; holder: THREE.Group; out: HTMLCanvasElement; ctx: CanvasRenderingContext2D }
let gl: GL | null = null;
let webglDead: string | null = null;

function ensureGL(): GL {
  if (webglDead) throw new PreviewError("webgl", webglDead);
  if (gl) return gl;
  try {
    const canvas = document.createElement("canvas");
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(1);
    renderer.setClearColor(0x000000, 0);
    renderer.toneMapping = THREE.NoToneMapping;
    const scene = new THREE.Scene();
    scene.add(new THREE.AmbientLight(0xffffff, 1.1));                           // same rig as the viewer (Scene.tsx)
    const k = new THREE.DirectionalLight(0xffffff, 1.5); k.position.set(2, -3, 4); scene.add(k);
    const f = new THREE.DirectionalLight(0xffffff, 0.6); f.position.set(-3, 2, -1); scene.add(f);
    const holder = new THREE.Group(); scene.add(holder);
    const out = document.createElement("canvas");
    const ctx = out.getContext("2d");
    if (!ctx) throw new Error("no 2d context");
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); if (gl && gl.renderer === renderer) gl = null; });
    gl = { renderer, scene, camera: new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 100), holder, out, ctx };
    return gl;
  } catch (e) {
    webglDead = "WebGL is not available in this browser, so part previews cannot be drawn. The rest of the page is unaffected.";
    throw new PreviewError("webgl", webglDead);
  }
}

const mats = new Map<string, THREE.Material>();
function material(cls: string, theme: ThemeName, line: boolean): THREE.Material {
  const key = line ? `line|${theme}` : `mesh|${cls}`;
  let m = mats.get(key);
  if (!m) {
    m = line
      ? new THREE.LineBasicMaterial({ color: theme === "dark" ? "#d9dfea" : "#1b2433", transparent: true, opacity: 0.45 })
      : new THREE.MeshStandardMaterial({ color: CLASS_COLOR[cls] ?? CLASS_COLOR.unknown, side: THREE.DoubleSide, metalness: 0.1, roughness: 0.6, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    mats.set(key, m);
  }
  return m;
}

export const ISO_DIR = new THREE.Vector3(-1, -1.2, 0.9).normalize();         // same 3/4 direction as the viewer's iso view (aircraft axes, Z up)
const ISO_BASIS = (() => {
  const m = new THREE.Matrix4().lookAt(ISO_DIR, new THREE.Vector3(), new THREE.Vector3(0, 0, 1));
  const e = m.elements;
  return { quat: new THREE.Quaternion().setFromRotationMatrix(m), right: new THREE.Vector3(e[0], e[1], e[2]), up: new THREE.Vector3(e[4], e[5], e[6]) };
})();

/** Tight screen-space extents of the part in the iso view (cached): exact vertices, not the box corners, so the part fills the square. */
function isoExtents(pd: PartData): [number, number, number, number] {
  const hit = pd.ext.get("iso");
  if (hit) return hit;
  const { right: R, up: U } = ISO_BASIS;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  const v = new THREE.Vector3();
  for (const it of pd.items) {
    if (it.line) continue;
    const p = it.geometry.attributes.position;
    for (let i = 0; i < p.count; i++) {
      v.fromBufferAttribute(p, i).applyMatrix4(it.matrix);
      const x = v.dot(R), y = v.dot(U);
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
  }
  const r: [number, number, number, number] = [x0, x1, y0, y1];
  pd.ext.set("iso", r);
  return r;
}

function drawPart(g: GL, pd: PartData, px: number, cls: string, theme: ThemeName) {
  const meshes: THREE.Object3D[] = [];
  for (const it of pd.items) {
    const o = it.line
      ? (it.line === "segments" ? new THREE.LineSegments(it.geometry, material(cls, theme, true) as THREE.LineBasicMaterial) : new THREE.Line(it.geometry, material(cls, theme, true) as THREE.LineBasicMaterial))
      : new THREE.Mesh(it.geometry, material(cls, theme, false));
    o.matrixAutoUpdate = false; o.matrix.copy(it.matrix); o.matrixWorldNeedsUpdate = true; o.frustumCulled = false;
    g.holder.add(o); meshes.push(o);
  }
  const [x0, x1, y0, y1] = isoExtents(pd);
  const ox = pd.center.dot(ISO_BASIS.right), oy = pd.center.dot(ISO_BASIS.up);
  const cx = (x0 + x1) / 2 - ox, cy = (y0 + y1) / 2 - oy;
  const half = Math.max(x1 - x0, y1 - y0, 1e-6) / 2 * 1.12;
  const cam = g.camera;
  cam.left = cx - half; cam.right = cx + half; cam.top = cy + half; cam.bottom = cy - half;
  cam.near = pd.radius * 0.5; cam.far = pd.radius * 6;
  cam.position.copy(pd.center).addScaledVector(ISO_DIR, pd.radius * 3);
  cam.quaternion.copy(ISO_BASIS.quat);
  cam.updateProjectionMatrix(); cam.updateMatrixWorld(true);
  g.renderer.setSize(px, px, false);
  g.renderer.render(g.scene, cam);
  g.out.width = px; g.out.height = px;
  g.ctx.clearRect(0, 0, px, px);
  g.ctx.drawImage(g.renderer.domElement, 0, 0, px, px);
  g.holder.clear();
}

// ---------------------------------------------------------------- cache + queue
const CACHE_MAX = 900;
const cache = new Map<string, ThumbResult>();
export function getCached(key: string): ThumbResult | undefined {
  const r = cache.get(key);
  if (r) { cache.delete(key); cache.set(key, r); }
  return r;
}
function remember(key: string, r: ThumbResult) {
  cache.set(key, r);
  while (cache.size > CACHE_MAX) {
    const k = cache.keys().next().value as string;
    const old = cache.get(k);
    if (old?.ok) URL.revokeObjectURL(old.src);
    cache.delete(k);
  }
}

const idle = (p: number) => new Promise<void>((res) => {
  if (p >= 2 || typeof requestIdleCallback !== "function") setTimeout(res, p >= 2 ? 0 : 24);
  else requestIdleCallback(() => res(), { timeout: 120 });
});
const queue = new WorkQueue<ThumbResult>({ now: () => performance.now(), schedule: idle, budgetMs: 12 });
export const stats = { rendered: 0, renderMs: 0, firstAt: 0 };

export interface ThumbRequest { url: string; partNo: string; partClass: string; px: number; theme: ThemeName; priority: number }
const toBlob = (c: HTMLCanvasElement) => new Promise<Blob | null>((res) => c.toBlob(res, "image/png"));

async function produce(q: ThumbRequest): Promise<ThumbResult> {
  const t0 = performance.now();
  try {
    const entry = await loadModel(q.url);
    if (entry.disposed) throw new PreviewError("error", "The model was released before the preview was drawn.");
    const pd = entry.part(q.partNo);
    if (!pd) return { ok: false, kind: "nomesh", reason: `No mesh named ${q.partNo} in the 3D model (purchased or standard component, excluded body, or not modelled).` };
    const g = ensureGL();
    drawPart(g, pd, q.px, q.partClass, q.theme);
    const blob = await toBlob(g.out);
    if (!blob) throw new PreviewError("error", "The image could not be encoded.");
    stats.rendered++; stats.renderMs += performance.now() - t0; if (!stats.firstAt) stats.firstAt = performance.now();
    return { ok: true, src: URL.createObjectURL(blob), sizeMm: [pd.sizeM.x * 1000, pd.sizeM.y * 1000, pd.sizeM.z * 1000], px: q.px };
  } catch (e) {
    if (e instanceof PreviewError) return { ok: false, kind: e.kind, reason: e.message };
    return { ok: false, kind: "error", reason: `Preview failed: ${(e as Error)?.message ?? e}` };
  }
}

/** Priority: 3 popover, 2 visible row, 0 background (rows within the progressive limit). Identical requests share one job. */
export function requestThumb(q: ThumbRequest): QueueHandle<ThumbResult> & { key: string } {
  const key = thumbKey(q.url, q.partNo, q.px, q.partClass, q.theme);
  const hit = getCached(key);
  if (hit) return { key, promise: Promise.resolve(hit), cancel: () => undefined, setPriority: () => undefined };
  const h = queue.add(key, q.priority, async () => {
    const again = getCached(key);
    if (again) return again;
    const r = await produce(q);
    if (r.ok || r.kind === "nomesh") remember(key, r);
    return r;
  });
  return { ...h, key };
}
// ---------------------------------------------------------------- step pictures (shop-floor mode)
/** One fixed, theme-independent palette (the picture is the same on screen, in dark and light, and on paper): the parts of the step in
 *  gold, every other part of the assembly as a faint grey ghost for context. */
const STEP_HI = "#f5b82e", STEP_GHOST = "#8d96a3", STEP_EDGE = "#3a2a00";
const stepMats = new Map<string, THREE.Material>();
function stepMaterial(kind: "hi" | "ghost" | "edge"): THREE.Material {
  let m = stepMats.get(kind);
  if (!m) {
    m = kind === "edge" ? new THREE.LineBasicMaterial({ color: STEP_EDGE, transparent: true, opacity: 0.55 })
      : kind === "hi" ? new THREE.MeshStandardMaterial({ color: STEP_HI, side: THREE.DoubleSide, metalness: 0.05, roughness: 0.55, emissive: new THREE.Color("#3d2a00"), polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 })
      : new THREE.MeshStandardMaterial({ color: STEP_GHOST, side: THREE.DoubleSide, transparent: true, opacity: 0.22, depthWrite: false, metalness: 0, roughness: 0.9 });
    stepMats.set(kind, m);
  }
  return m;
}

/** Iso extents of several parts together (exact vertices). */
function isoExtentsOf(pds: PartData[]): [number, number, number, number] {
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const pd of pds) { const [a, b, c, d] = isoExtents(pd); x0 = Math.min(x0, a); x1 = Math.max(x1, b); y0 = Math.min(y0, c); y1 = Math.max(y1, d); }
  return [x0, x1, y0, y1];
}

/** The whole assembly in the iso view with the step's parts highlighted. Framing is a pure function of the geometry: on the highlighted
 *  parts with room around them (at least a quarter of the assembly, at most all of it), so a small screw is still visible. */
function drawStep(g: GL, entry: ModelEntry, highlight: Set<string>, px: number): { found: string[] } {
  const all = entry.partNos().map((n) => [n, entry.part(n)] as const).filter((x): x is readonly [string, PartData] => !!x[1]);
  const hi = all.filter(([n]) => highlight.has(n));
  for (const [n, pd] of all) {
    const on = highlight.has(n);
    for (const it of pd.items) {
      if (it.line && !on) continue;
      const o = it.line
        ? (it.line === "segments" ? new THREE.LineSegments(it.geometry, stepMaterial("edge") as THREE.LineBasicMaterial) : new THREE.Line(it.geometry, stepMaterial("edge") as THREE.LineBasicMaterial))
        : new THREE.Mesh(it.geometry, stepMaterial(on ? "hi" : "ghost"));
      o.matrixAutoUpdate = false; o.matrix.copy(it.matrix); o.matrixWorldNeedsUpdate = true; o.frustumCulled = false; o.renderOrder = on ? 0 : 1;
      g.holder.add(o);
    }
  }
  const [X0, X1, Y0, Y1] = isoExtentsOf(all.map((x) => x[1]));
  const box = new THREE.Box3(); for (const [, pd] of all) box.union(pd.box);
  const center = box.getCenter(new THREE.Vector3()), radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1e-6);
  const fullHalf = Math.max(X1 - X0, Y1 - Y0, 1e-6) / 2 * 1.06;
  let cx = (X0 + X1) / 2, cy = (Y0 + Y1) / 2, half = fullHalf;
  if (hi.length) {
    const [a, b, c, d] = isoExtentsOf(hi.map((x) => x[1]));
    half = Math.min(fullHalf, Math.max(Math.max(b - a, d - c) / 2 * 1.8, fullHalf * 0.25));
    cx = (a + b) / 2; cy = (c + d) / 2;
  }
  const ox = center.dot(ISO_BASIS.right), oy = center.dot(ISO_BASIS.up);
  const cam = g.camera;
  cam.left = cx - ox - half; cam.right = cx - ox + half; cam.top = cy - oy + half; cam.bottom = cy - oy - half;
  cam.near = radius * 0.2; cam.far = radius * 8;
  cam.position.copy(center).addScaledVector(ISO_DIR, radius * 3);
  cam.quaternion.copy(ISO_BASIS.quat);
  cam.updateProjectionMatrix(); cam.updateMatrixWorld(true);
  g.renderer.setSize(px, px, false);
  g.renderer.render(g.scene, cam);
  g.out.width = px; g.out.height = px;
  g.ctx.clearRect(0, 0, px, px);
  g.ctx.drawImage(g.renderer.domElement, 0, 0, px, px);
  g.holder.clear();
  return { found: hi.map(([n]) => n) };
}

export type StepPicture = { ok: true; src: string; px: number; found: string[]; missing: string[] } | { ok: false; kind: "error" | "webgl"; reason: string };
export interface StepPictureRequest { url: string; highlight: string[]; px: number; priority: number }
const stepCache = new Map<string, StepPicture>();
export function stepPictureKey(url: string, highlight: string[], px: number): string { return ["step", url, px, [...highlight].sort().join(",")].join("|"); }
/** Picture of one assembly step (shop-floor mode); identical requests share one job and one cached image. */
export function requestStepPicture(q: StepPictureRequest): { key: string; promise: Promise<StepPicture>; cancel: () => void } {
  const key = stepPictureKey(q.url, q.highlight, q.px);
  const hit = stepCache.get(key);
  if (hit) return { key, promise: Promise.resolve(hit), cancel: () => undefined };
  const h = queue.add(key, q.priority, async () => {
    try {
      const entry = await loadModel(q.url);
      if (entry.disposed) throw new PreviewError("error", "The model was released before the picture was drawn.");
      const g = ensureGL();
      const { found } = drawStep(g, entry, new Set(q.highlight), q.px);
      const blob = await toBlob(g.out);
      if (!blob) throw new PreviewError("error", "The image could not be encoded.");
      const r: StepPicture = { ok: true, src: URL.createObjectURL(blob), px: q.px, found, missing: q.highlight.filter((n) => !found.includes(n)) };
      stepCache.set(key, r);
      return r as unknown as ThumbResult;
    } catch (e) {
      if (e instanceof PreviewError) return { ok: false, kind: e.kind, reason: e.message } as ThumbResult;
      return { ok: false, kind: "error", reason: `Picture failed: ${(e as Error)?.message ?? e}` } as ThumbResult;
    }
  });
  return { key, promise: h.promise as unknown as Promise<StepPicture>, cancel: h.cancel };
}

export { Cancelled };
