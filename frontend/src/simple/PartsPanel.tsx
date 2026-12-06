import PartThumb from "../previews/PartThumb";
import { useViewer } from "../store";
import { RowSkip } from "../skip/ViewerSkip";
import type { Level } from "./issues";

/** One line of the parts panel: what the person sees for a part. `level` is the worst finding of the part (fix / review) or "OK". */
export interface Row {
  partNo: string; title: string; sub: string; massG: number | null; cls: string; qty?: number;
  level?: Level | "OK"; bboxMm?: number[]; noMesh?: string | null;
}
const MARK: Record<string, string> = { FAIL: "Fix", WARN: "Review", OK: "OK" };
const g = (v: number | null) => (v == null ? "mass unknown" : v >= 1000 ? `${(v / 1000).toFixed(2)} kg` : `${v.toFixed(v >= 10 ? 0 : 1)} g`);

const Eye = ({ off }: { off: boolean }) => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z" /><circle cx="12" cy="12" r="3" />{off && <path d="M3 3l18 18" />}
  </svg>);

/** Left panel of the workspace: every part with a real thumbnail (the shared offscreen renderer of the part previews: no canvas per row),
 *  name, kind, material, mass and a status marker. Click a row = gold highlight in the 3D view (the same selection the Advanced viewer uses).
 *  The eye hides a part in 3D (display only). For an imported assembly that is not made yet, 'skip' leaves a body out of mass and plans
 *  (the existing, reversible skip feature; it needs the skip provider). */
export default function PartsPanel({ rows, glb, skip, onPick }: { rows: Row[]; glb: string; skip?: boolean; onPick?: (partNo: string) => void }) {
  const { selected, select, hidden, toggleHidden } = useViewer();
  return (
    <ul className="ws-parts" aria-label="Parts" data-testid="parts-panel">
      {rows.map((r) => {
        const sel = selected === r.partNo, off = hidden.has(r.partNo);
        return (
          <li key={r.partNo} className={"ws-row" + (sel ? " sel" : "") + (off ? " off" : "")} data-testid="part-row" data-part={r.partNo} data-level={r.level ?? ""} data-selected={sel ? "1" : "0"}
            onClick={() => { select(r.partNo); onPick?.(r.partNo); }}>
            <PartThumb glbUrl={glb} partNo={r.partNo} size={52} partClass={r.cls} name={r.title} bboxMm={r.bboxMm} massG={r.massG} selected={sel} eager propagate noMesh={r.noMesh ?? null} />
            <button className="ws-pick" aria-pressed={sel} aria-label={`Select ${r.title}`} onClick={(e) => { e.stopPropagation(); select(r.partNo); onPick?.(r.partNo); }}>
              <b>{r.title}{r.qty && r.qty > 1 ? ` x${r.qty}` : ""}</b>
              <small>{r.sub}</small>
              <small className="ws-mass">{g(r.massG)}</small>
            </button>
            <span className="ws-acts">
              {r.level && <span className={"ws-mark " + r.level} data-testid="part-mark" title={r.level === "FAIL" ? "A check failed for this part: fix it before building" : r.level === "WARN" ? "To review" : "Nothing found for this part"}>{MARK[r.level]}</span>}
              {skip && <RowSkip partNo={r.partNo} />}
              <button className="ws-eye" aria-pressed={off} aria-label={`${off ? "Show" : "Hide"} ${r.title} in 3D`} title={off ? "Show in 3D" : "Hide in 3D (display only)"}
                onClick={(e) => { e.stopPropagation(); toggleHidden(r.partNo); }}><Eye off={off} /></button>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
