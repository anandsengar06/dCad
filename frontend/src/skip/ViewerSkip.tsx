import PartThumb from "../previews/PartThumb";
import { CLASS_COLOR } from "../components/colors";
import { useBodySkip } from "./BodySkip";
import { bodyIndexOf } from "./helpers";
import { SkippedChip } from "./SkipUi";

/** 'skip' button of a part row in the viewer tree (the same action as the Skip toggle of the tables). */
export function RowSkip({ partNo, label = "skip" }: { partNo: string; label?: string }) {
  const sk = useBodySkip();
  const i = bodyIndexOf(partNo);
  if (i === null) return null;
  return <button title="Skip this part: leave it out of mass, plans and BOM (reversible)" aria-label={`Skip ${partNo}`} data-testid={`tree-skip-${partNo}`} disabled={sk.busy}
    onClick={(e) => { e.stopPropagation(); sk.setSkipped([i], true); }}>{label}</button>;
}

export interface SkippedRow { index: number; label: string; name: string; role: string; bbox_mm: number[]; mass_g?: number | null }

/** Skipped bodies in the viewer: hidden (not in the 3D model, not in the tree) until 'Show skipped' is on; then they are drawn grey and listed dimmed. */
export function SkippedTree({ uid, rows, show, onShow, sig }: { uid: number; rows: SkippedRow[]; show: boolean; onShow: (b: boolean) => void; sig: string }) {
  const sk = useBodySkip();
  if (!rows.length) return null;
  return (
    <div className="sk-viewer" data-testid="skipped-tree">
      <label className="row" style={{ gap: 6, margin: "6px 0" }}><input type="checkbox" checked={show} onChange={(e) => onShow(e.target.checked)} aria-label="Show skipped parts" />
        Show skipped ({rows.length})</label>
      {show && rows.map((r) => (
        <div key={r.index} className="tree-item sk-skipped" data-testid={`tree-skipped-${r.label}`}>
          <PartThumb glbUrl={`/api/uploads/${uid}/glb-with-skipped?k=${sig}`} partNo={r.label} size={28} partClass={r.role} name={r.name} bboxMm={r.bbox_mm} eager skipped propagate
            actions={sk.thumbActions(r.index, r.label, true)} />
          <span className="dot" style={{ background: CLASS_COLOR.unknown }} />
          <span className="name" title={r.name}><b>{r.label}</b> {r.name}</span>
          <span className="sk-keep"><SkippedChip /></span>
          <button className="sk-keep" aria-label={`Include ${r.label}`} title="Include this part again" disabled={sk.busy} onClick={() => sk.setSkipped([r.index], false)}>include</button>
        </div>))}
    </div>
  );
}
