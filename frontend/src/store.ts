import { create } from "zustand";
import { VIEW_IDENTITY, ViewOrient } from "./orientation";

export type RenderMode = "shaded" | "edges" | "wireframe";
export type ViewName = "iso" | "front" | "back" | "left" | "right" | "top" | "bottom";

interface ViewerState {
  selected: string | null; hidden: Set<string>; isolated: string | null;
  mode: RenderMode; ortho: boolean; showCg: boolean; view: { name: ViewName; n: number };
  explode: number; explodeAxis: "cad" | "axial" | "mating" | "radial" | "x" | "y" | "z"; stepLabels: string[]; stepScale: number[]; stepOrder: number[]; moveStep: (i: number, dir: -1 | 1) => void; loadExplode: (c: { scale: number[]; order: number[] }) => void; showTrace: boolean; sequential: boolean; setStepLabels: (l: string[]) => void; setStepScale: (i: number, v: number) => void; setShowTrace: (b: boolean) => void; setSequential: (b: boolean) => void; zoom: { n: number; f: number }; settle: number;
  setExplode: (v: number) => void; setExplodeAxis: (a: "cad" | "axial" | "mating" | "radial" | "x" | "y" | "z") => void; zoomBy: (f: number) => void; resetCamera: () => void;
  select: (p: string | null) => void; toggleHidden: (p: string) => void; isolate: (p: string | null) => void;
  setMode: (m: RenderMode) => void; setOrtho: (b: boolean) => void; setShowCg: (b: boolean) => void;
  xray: boolean; xrayOpacity: number; partOpacity: Record<string, number>; setXray: (b: boolean) => void; setXrayOpacity: (v: number) => void; setPartOpacity: (p: string, v: number | null) => void; cyclePartOpacity: (p: string) => void;
  hideAll: (parts: string[]) => void; showAll: () => void; invertHidden: (parts: string[]) => void; hideOthers: (keep: string, parts: string[]) => void;
  moveMode: boolean; offsets: Record<string, [number, number, number]>; setMoveMode: (b: boolean) => void; setOffset: (p: string, v: [number, number, number]) => void; clearOffsets: () => void;
  orient: ViewOrient; setOrient: (o: ViewOrient) => void;
  ground: "off" | "above" | "snap"; groundGapMm: number; belowMm: number; setGround: (g: "off" | "above" | "snap") => void; setGroundGap: (v: number) => void; setBelowMm: (v: number) => void;
  setView: (v: ViewName) => void; reset: () => void;
}

// One selection store drives viewer, part tree and info panel (BOM/report join it in later phases).
export const useViewer = create<ViewerState>((set) => ({
  selected: null, hidden: new Set(), isolated: null, mode: "edges", ortho: false, showCg: false,
  view: { name: "iso", n: 0 },
  explode: 0, explodeAxis: "cad", stepLabels: [], stepScale: [], showTrace: true, sequential: false,
  stepOrder: [],
  setStepLabels: (stepLabels) => set((s) => (s.stepLabels.join("|") === stepLabels.join("|") ? s : { stepLabels, stepScale: stepLabels.map(() => 1), stepOrder: stepLabels.map((_, i) => i) })),
  moveStep: (i, dir) => set((s) => { const o = [...s.stepOrder]; const k = o.indexOf(i), j = k + dir; if (j < 0 || j >= o.length) return s; [o[k], o[j]] = [o[j], o[k]]; return { stepOrder: o }; }),
  loadExplode: (c) => set((s) => (c.scale.length === s.stepLabels.length && c.order.length === s.stepLabels.length ? { stepScale: c.scale, stepOrder: c.order } : s)),
  setStepScale: (i, v) => set((s) => ({ stepScale: s.stepScale.map((x, j) => (j === i ? v : x)) })), setShowTrace: (showTrace) => set({ showTrace }), setSequential: (sequential) => set({ sequential }),
  zoom: { n: 0, f: 1 }, settle: 0,
  setExplode: (explode) => set({ explode }), setExplodeAxis: (explodeAxis) => set({ explodeAxis }),
  zoomBy: (f) => set((s) => ({ zoom: { n: s.zoom.n + 1, f } })), resetCamera: () => set((s) => ({ settle: s.settle + 1, explode: 0, offsets: {}, view: { name: "iso", n: s.view.n + 1 } })),
  xray: false, xrayOpacity: 0.3, partOpacity: {}, setXray: (xray) => set({ xray }), setXrayOpacity: (xrayOpacity) => set({ xrayOpacity }),
  setPartOpacity: (p, v) => set((s) => { const o = { ...s.partOpacity }; if (v === null || v >= 1) delete o[p]; else o[p] = v; return { partOpacity: o }; }),
  cyclePartOpacity: (p) => set((s) => { const cur = s.partOpacity[p] ?? 1; const nxt = cur >= 1 ? 0.5 : cur > 0.3 ? 0.2 : 1; const o = { ...s.partOpacity }; if (nxt >= 1) delete o[p]; else o[p] = nxt; return { partOpacity: o }; }),
  hideAll: (parts) => set({ hidden: new Set(parts), isolated: null }), showAll: () => set({ hidden: new Set(), isolated: null }),
  invertHidden: (parts) => set((s) => ({ hidden: new Set(parts.filter((x) => !s.hidden.has(x))), isolated: null })),
  hideOthers: (keep, parts) => set({ hidden: new Set(parts.filter((x) => x !== keep)), isolated: null }),
  moveMode: false, offsets: {}, setMoveMode: (moveMode) => set({ moveMode }), setOffset: (p, v) => set((s) => ({ offsets: { ...s.offsets, [p]: v } })), clearOffsets: () => set({ offsets: {} }),
  orient: VIEW_IDENTITY, setOrient: (orient) => set({ orient }),
  ground: "off", groundGapMm: 0, belowMm: 0, setGround: (ground) => set({ ground }), setGroundGap: (groundGapMm) => set({ groundGapMm }), setBelowMm: (belowMm) => set((s) => (Math.abs(s.belowMm - belowMm) < 0.01 ? s : { belowMm })),
  select: (p) => set({ selected: p }),
  toggleHidden: (p) => set((s) => { const h = new Set(s.hidden); h.has(p) ? h.delete(p) : h.add(p); return { hidden: h }; }),
  isolate: (p) => set((s) => ({ isolated: s.isolated === p ? null : p })),
  setMode: (mode) => set({ mode }), setOrtho: (ortho) => set({ ortho }), setShowCg: (showCg) => set({ showCg }),
  setView: (name) => set((s) => ({ view: { name, n: s.view.n + 1 } })),
  reset: () => set({ selected: null, hidden: new Set(), isolated: null, explode: 0, offsets: {}, moveMode: false, xray: false, partOpacity: {} }),
}));

export type Theme = "dark" | "light";
const LEGACY: Record<string, Theme> = { mission: "dark", clean: "light" };
const initial = (): Theme => {
  try { const v = localStorage.getItem("theme") ?? ""; return v === "light" || v === "dark" ? v : LEGACY[v] ?? "dark"; } catch { return "dark"; }
};
interface ThemeState { theme: Theme; setTheme: (t: Theme) => void }
export const useTheme = create<ThemeState>((set) => ({
  theme: initial(),
  setTheme: (theme) => { try { localStorage.setItem("theme", theme); } catch { /* private mode */ } document.documentElement.dataset.theme = theme; set({ theme }); },
}));

// What the dashboard hero is explaining right now (upload -> geometry -> design -> checks -> ready).
import type { Stage } from "./components/StageHero";
interface PipelineState { active: boolean; stage: Stage; filename: string; progress: number | null; note: string;
  set: (p: Partial<Omit<PipelineState, "set" | "end">>) => void; end: () => void }
export const usePipeline = create<PipelineState>((set) => ({
  active: false, stage: "upload", filename: "", progress: null, note: "",
  set: (p) => set((s) => ({ ...s, ...p })), end: () => set({ active: false, progress: null, note: "" }),
}));
