/** Pure helpers of the part previews (no three.js, no DOM): cache keys, pixel buckets, popover placement, number formatting and the
 *  prioritised work queue that keeps the table responsive while thumbnails are rendered. Unit tests: scripts/test-previews.mjs. */

export type ThemeName = "dark" | "light";

/** Rendered sizes are quantised so a 28 px, a 40 px and a 56 px thumb share the cache entries of the nearest larger bucket. */
export const PX_BUCKETS = [64, 96, 192, 384, 640] as const;
export function pxBucket(cssSize: number, dpr: number): number {
  const want = Math.max(1, Math.ceil(cssSize * Math.max(1, Math.min(dpr || 1, 2))));
  for (const b of PX_BUCKETS) if (want <= b) return b;
  return PX_BUCKETS[PX_BUCKETS.length - 1];
}

export function thumbKey(url: string, partNo: string, px: number, partClass: string, theme: ThemeName): string {
  return [url, partNo, px, partClass || "unknown", theme].join("|");
}

/** glb node name of a body: before confirmation the preview file names nodes by label (B001), afterwards by part number. */
export function nodeNameOf(status: string | undefined, label: string, partNo: string | null | undefined): string {
  return status === "AWAITING_CONFIRMATION" ? label : partNo || label;
}

export type Size3 = [number, number, number];
/** bbox_mm is [x0, y0, z0, x1, y1, z1]. */
export function sizeFromBbox(b: number[] | null | undefined): Size3 | null {
  if (!b || b.length < 6 || b.some((v) => typeof v !== "number" || !Number.isFinite(v))) return null;
  return [Math.abs(b[3] - b[0]), Math.abs(b[4] - b[1]), Math.abs(b[5] - b[2])];
}
const dim = (v: number) => (v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2));
export function formatSizeMm(s: Size3 | null | undefined): string {
  return s ? `${dim(s[0])} x ${dim(s[1])} x ${dim(s[2])} mm` : "size unknown";
}
export function formatMassG(g: number | null | undefined): string {
  if (g == null || !Number.isFinite(g)) return "mass unknown";
  return g >= 1000 ? `${(g / 1000).toFixed(2)} kg` : g >= 10 ? `${g.toFixed(0)} g` : `${g.toFixed(1)} g`;
}

export interface Box { left: number; top: number; right: number; bottom: number }
export type Side = "right" | "left" | "bottom" | "top";
/** Where a floating card goes next to its anchor: right of it if there is room, else left, below, above; always clamped inside the viewport. */
export function placePopover(anchor: Box, card: { w: number; h: number }, vp: { w: number; h: number }, gap = 10, margin = 8): { left: number; top: number; side: Side } {
  const clampX = (x: number) => Math.max(margin, Math.min(x, vp.w - card.w - margin));
  const clampY = (y: number) => Math.max(margin, Math.min(y, vp.h - card.h - margin));
  const midY = (anchor.top + anchor.bottom) / 2 - card.h / 2;
  const midX = (anchor.left + anchor.right) / 2 - card.w / 2;
  if (anchor.right + gap + card.w + margin <= vp.w) return { left: anchor.right + gap, top: clampY(midY), side: "right" };
  if (anchor.left - gap - card.w - margin >= 0) return { left: anchor.left - gap - card.w, top: clampY(midY), side: "left" };
  if (anchor.bottom + gap + card.h + margin <= vp.h) return { left: clampX(midX), top: anchor.bottom + gap, side: "bottom" };
  if (anchor.top - gap - card.h - margin >= 0) return { left: clampX(midX), top: anchor.top - gap - card.h, side: "top" };
  return { left: clampX(midX), top: clampY(anchor.bottom + gap), side: "bottom" };           // nothing fits: stay inside, overlap the anchor
}

export class Cancelled extends Error { constructor() { super("cancelled"); this.name = "Cancelled"; } }

export interface QueueHandle<R> { promise: Promise<R>; cancel: () => void; setPriority: (p: number) => void }
interface Job<R> { key: string; priority: number; seq: number; work: () => R | Promise<R>; refs: number; started: boolean;
  resolve: (r: R) => void; reject: (e: unknown) => void; promise: Promise<R> }

/** Work queue: highest priority first (ties first in, first out), identical keys share one job, a job nobody waits for any more is dropped
 *  before it starts, and after `budgetMs` of continuous work the loop yields through `schedule` so input and scrolling stay responsive. */
export class WorkQueue<R> {
  private jobs = new Map<string, Job<R>>();
  private seq = 0;
  private running = false;
  constructor(private o: { now: () => number; schedule: (nextPriority: number) => Promise<void>; budgetMs: number }) {}
  get size() { return this.jobs.size; }
  add(key: string, priority: number, work: () => R | Promise<R>): QueueHandle<R> {
    let j = this.jobs.get(key);
    if (!j) {
      let resolve!: (r: R) => void, reject!: (e: unknown) => void;
      const promise = new Promise<R>((a, b) => { resolve = a; reject = b; });
      promise.catch(() => undefined);                      // a cancelled job is not an unhandled rejection
      j = { key, priority, seq: this.seq++, work, refs: 0, started: false, resolve, reject, promise };
      this.jobs.set(key, j);
    } else if (priority > j.priority) j.priority = priority;
    j.refs++;
    const job = j;
    let live = true;
    this.kick();
    return {
      promise: job.promise,
      cancel: () => {
        if (!live) return; live = false;
        job.refs--;
        if (job.refs <= 0 && !job.started) { this.jobs.delete(job.key); job.reject(new Cancelled()); }
      },
      setPriority: (p) => { if (live && p > job.priority) job.priority = p; },
    };
  }
  private next(): Job<R> | null {
    let best: Job<R> | null = null;
    for (const j of this.jobs.values()) if (!j.started && (!best || j.priority > best.priority || (j.priority === best.priority && j.seq < best.seq))) best = j;
    return best;
  }
  private kick() {
    if (this.running) return;
    this.running = true;
    void this.loop();
  }
  private async loop() {
    try {
      let t0 = this.o.now();
      for (;;) {
        const j = this.next();
        if (!j) break;
        j.started = true;
        try { j.resolve(await j.work()); } catch (e) { j.reject(e); }
        this.jobs.delete(j.key);
        const n = this.next();
        if (n && this.o.now() - t0 >= this.o.budgetMs) { await this.o.schedule(n.priority); t0 = this.o.now(); }
      }
    } finally { this.running = false; if (this.next()) this.kick(); }
  }
}
