import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useTheme } from "../store";
import { CLASS_COLOR } from "../components/colors";
import { getCached, requestThumb, retainModel, ThumbResult } from "./service";
import { pxBucket, thumbKey } from "./helpers";
import "./previews.css";

const Popup = lazy(() => import("./PartPreviewPopup"));
const Modal = lazy(() => import("./PartPreviewModal"));

export interface PartInfo { name?: string; role?: string; bboxMm?: number[] | null; massG?: number | null }
/** Skip / delete buttons of an imported assembly's body, shown in the hover card and the modal (src/skip/). */
export interface PartActions { skipped: boolean; onToggleSkip: () => void; onDelete: () => void }
export interface PartThumbProps extends PartInfo {
  glbUrl: string; partNo: string; size?: number; partClass?: string; selected?: boolean;
  /** Render in the background even when the row is off screen (the first 300 rows); false = only when scrolled into view. */
  eager?: boolean;
  /** A reason string when the row has no mesh (purchased / standard component): shows the placeholder without loading anything. */
  noMesh?: string | null;
  /** Let the click also reach the row (the viewer tree selects the part); default false so a row's own click handler is not triggered. */
  propagate?: boolean;
  /** The body is skipped (not a part): the thumbnail is greyed. */
  skipped?: boolean;
  /** Adds 'Skip this part' / 'Delete this part' buttons to the hover card and the modal. */
  actions?: PartActions;
}

const hoverCapable = (e: React.PointerEvent) => e.pointerType === "mouse";

/** Small 3D preview of one part. Hover (mouse, 250 ms) shows a larger static render, click / Enter / Space opens an interactive viewer. */
export default function PartThumb(p: PartThumbProps) {
  const size = p.size ?? 40;
  const theme = useTheme((t) => t.theme);
  const cls = p.partClass ?? "unknown";
  const dpr = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1;
  const px = pxBucket(size, dpr);
  const key = thumbKey(p.glbUrl, p.partNo, px, cls, theme);
  const [res, setRes] = useState<ThumbResult | undefined>(() => (p.noMesh ? undefined : getCached(key)));
  const [visible, setVisible] = useState(false);
  const [hover, setHover] = useState(false);
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();

  useEffect(() => { setRes(p.noMesh ? undefined : getCached(key)); }, [key, p.noMesh]);
  useEffect(() => {                                                       // hold the model while mounted; disposed when nobody needs it
    if (p.noMesh) return;
    return retainModel(p.glbUrl);
  }, [p.glbUrl, p.noMesh]);
  useEffect(() => {
    const el = btn.current;
    if (!el || p.noMesh || typeof IntersectionObserver === "undefined") { setVisible(true); return; }
    const io = new IntersectionObserver((es) => setVisible(es.some((e) => e.isIntersecting)), { rootMargin: "240px" });
    io.observe(el);
    return () => io.disconnect();
  }, [p.noMesh]);
  useEffect(() => {
    if (p.noMesh || res || (!visible && !p.eager)) return;
    const h = requestThumb({ url: p.glbUrl, partNo: p.partNo, partClass: cls, px, theme, priority: visible ? 2 : 0 });
    let live = true;
    h.promise.then((r) => { if (live) setRes(r); }).catch(() => undefined);
    return () => { live = false; h.cancel(); };
  }, [key, visible, p.eager, p.noMesh, !!res]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => clearTimeout(timer.current), []);
  const [tries, setTries] = useState(0);                                  // a thumbnail that failed for a transient reason is asked for again (3 times, 4 s apart) so it fills in by itself
  useEffect(() => {
    if (!res || res.ok || res.kind === "nomesh" || tries >= 3) return;
    const h = setTimeout(() => { setTries((n) => n + 1); setRes(undefined); }, 4000);
    return () => clearTimeout(h);
  }, [res, tries]);

  const label = `Preview ${p.partNo}${p.name ? " " + p.name : ""}`;
  const state = p.noMesh ? "none" : !res ? "loading" : res.ok ? "ok" : res.kind === "nomesh" ? "none" : "fail";
  const why = p.noMesh ?? (res && !res.ok ? res.reason : null);
  const onEnter = useCallback((e: React.PointerEvent) => {
    if (!hoverCapable(e) || open) return;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setHover(true), 250);
  }, [open]);
  const hasActions = !!p.actions;
  const onLeave = useCallback(() => {
    clearTimeout(timer.current);
    if (hasActions) timer.current = setTimeout(() => setHover(false), 220);     // the pointer may move onto the card to press a button
    else setHover(false);
  }, [hasActions]);
  const closeNow = useCallback(() => { clearTimeout(timer.current); setHover(false); }, []);
  const keepHover = useCallback(() => clearTimeout(timer.current), []);
  const rect = hover ? btn.current?.getBoundingClientRect() : undefined;
  const info = { name: p.name, role: p.role, bboxMm: p.bboxMm, massG: p.massG };
  return (
    <>
      <button type="button" ref={btn} className={`pt pt-${state}${p.selected ? " pt-sel" : ""}${p.skipped ? " pt-skipped" : ""}`} style={{ width: size, height: size }} data-testid={`thumb-${p.partNo}`} data-state={state}
        aria-label={label} aria-haspopup="dialog" title={why ?? label}
        onPointerEnter={onEnter} onPointerLeave={onLeave}
        onClick={(e) => { if (!p.propagate) e.stopPropagation(); closeNow(); setOpen(true); }}
        onKeyDown={(e) => { if (!p.propagate && (e.key === "Enter" || e.key === " ")) e.stopPropagation(); }}>
        {res?.ok ? <img src={res.src} alt="" width={size} height={size} draggable={false} />
          : <span className="pt-ph" aria-hidden="true" style={{ color: CLASS_COLOR[cls] ?? CLASS_COLOR.unknown }}>
            <svg width={Math.max(14, Math.round(size * 0.5))} height={Math.max(14, Math.round(size * 0.5))} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round"><path d="M12 2l9 5v10l-9 5-9-5V7z" /><path d="M12 22V12M3 7l9 5 9-5" /></svg>
          </span>}
        {why && <span className="pt-sr">{why}</span>}
      </button>
      {hover && rect && !open && (
        <Suspense fallback={null}>
          <Popup anchor={{ left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom }} glbUrl={p.glbUrl} partNo={p.partNo} partClass={cls} {...info} blocked={why} actions={p.actions} onEnter={keepHover} onLeave={onLeave} onAct={closeNow} />
        </Suspense>
      )}
      {open && (
        <Suspense fallback={null}>
          <Modal glbUrl={p.glbUrl} partNo={p.partNo} partClass={cls} {...info} blocked={why} actions={p.actions} onClose={() => { setOpen(false); requestAnimationFrame(() => btn.current?.focus()); }} />
        </Suspense>
      )}
    </>
  );
}
