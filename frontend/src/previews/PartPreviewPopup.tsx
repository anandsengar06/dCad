import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTheme } from "../store";
import { requestThumb, retainModel, ThumbResult } from "./service";
import { Box, formatMassG, formatSizeMm, placePopover, pxBucket, sizeFromBbox } from "./helpers";
import type { PartActions, PartInfo } from "./PartThumb";
import { CLASS_COLOR } from "../components/colors";

const W = 320;

/** Floating card with a larger static render and the key facts of the part. Shown on mouse hover only; it takes no pointer events. */
export default function PartPreviewPopup(p: PartInfo & { anchor: Box; glbUrl: string; partNo: string; partClass: string; blocked?: string | null;
  actions?: PartActions; onEnter?: () => void; onLeave?: () => void; onAct?: () => void }) {
  const theme = useTheme((t) => t.theme);
  const px = pxBucket(W, window.devicePixelRatio || 1);
  const [res, setRes] = useState<ThumbResult | undefined>();
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => (p.blocked ? undefined : retainModel(p.glbUrl)), [p.glbUrl, p.blocked]);
  useEffect(() => {
    if (p.blocked) return;
    const h = requestThumb({ url: p.glbUrl, partNo: p.partNo, partClass: p.partClass, px, theme, priority: 3 });
    let live = true;
    h.promise.then((r) => live && setRes(r)).catch(() => undefined);
    return () => { live = false; h.cancel(); };
  }, [p.glbUrl, p.partNo, p.partClass, px, theme, p.blocked]);
  useLayoutEffect(() => {
    const el = card.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const a = placePopover(p.anchor, { w: r.width, h: r.height }, { w: window.innerWidth, h: window.innerHeight });
    setPos({ left: a.left, top: a.top });
  }, [p.anchor.left, p.anchor.top, res]);       // the card grows once the image arrives
  const size = sizeFromBbox(p.bboxMm) ?? (res?.ok ? res.sizeMm : null);
  const failed = p.blocked ?? (res && !res.ok ? res.reason : null);
  return createPortal(
    <div ref={card} className={"pt-pop" + (p.actions ? " pt-pop-actions" : "")} role="presentation" data-testid="part-popover" onPointerEnter={p.onEnter} onPointerLeave={p.onLeave} style={{ left: pos?.left ?? 0, top: pos?.top ?? 0, width: W + 24, visibility: pos ? "visible" : "hidden" }}>
      <div className="pt-pop-img" style={{ width: W, height: W }}>
        {res?.ok ? <img src={res.src} alt={`Preview of ${p.partNo}`} width={W} height={W} />
          : <span className="muted">{failed ? failed : "Drawing the preview..."}</span>}
      </div>
      <div className="pt-pop-head"><span className="dot" style={{ background: CLASS_COLOR[p.partClass] ?? CLASS_COLOR.unknown }} /><b className="mono">{p.partNo}</b></div>
      {p.name && <div>{p.name}</div>}
      <div className="muted">{[p.role ?? p.partClass.replace(/_/g, " "), formatSizeMm(size), p.massG !== undefined ? formatMassG(p.massG) : null].filter(Boolean).join(" · ")}</div>
      {p.actions && (
        <div className="pt-acts" data-testid="popover-actions">
          <button type="button" className="sm" onClick={() => { p.onAct?.(); p.actions!.onToggleSkip(); }}>{p.actions.skipped ? "Include this part" : "Skip this part"}</button>
          <button type="button" className="sm sk-danger" onClick={() => { p.onAct?.(); p.actions!.onDelete(); }}>Delete this part</button>
        </div>)}
      <div className="muted pt-pop-hint">Click for the interactive view</div>
    </div>, document.body);
}
