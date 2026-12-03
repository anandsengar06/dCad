import { useState } from "react";
import { useBodySkip } from "./BodySkip";
import { bulkTargets, SkipFilter } from "./helpers";
import { DeletedBody, plural } from "./skipApi";

/** 'Skip this part' toggle of one row (a labelled checkbox: ticked = skipped). Same behaviour in every table and the viewer tree. */
export function SkipToggle({ index, label, skipped }: { index: number; label: string; skipped: boolean }) {
  const sk = useBodySkip();
  return (
    <label className={"sk-toggle" + (skipped ? " on" : "")} title={skipped ? "Skipped: not a part, not in mass or plans. Untick to include it again." : "Skip this part: keep it in the file but leave it out of mass, plans and the BOM."}>
      <input type="checkbox" checked={skipped} disabled={sk.busy} aria-label={`Skip ${label}`} data-testid={`skip-${label}`} onChange={(e) => sk.setSkipped([index], e.target.checked)} />
      <span>{skipped ? "Skipped" : "Skip"}</span>
    </label>
  );
}

export const SkippedChip = () => <span className="chip sk-chip" data-testid="skipped-chip" title="Skipped: not a part, not in mass, plans or BOM">skipped</span>;

/** Selection bar of a table: Skip selected / Include selected / Delete selected (n) and the quick filter (show / hide / only skipped). */
export function SkipBar({ rows, sel, filter, onFilter, onClear }: { rows: { index: number; skipped: boolean }[]; sel: Set<number>; filter: SkipFilter;
  onFilter: (f: SkipFilter) => void; onClear?: () => void }) {
  const sk = useBodySkip();
  const toSkip = bulkTargets(rows, sel, "skip"), toInc = bulkTargets(rows, sel, "include"), toDel = bulkTargets(rows, sel, "delete");
  const nSkipped = rows.filter((r) => r.skipped).length;
  return (
    <div className="sk-bar" role="group" aria-label="Skip and delete" data-testid="skip-bar">
      <b>Unwanted parts:</b>
      <button className="sm" disabled={!toSkip.length || sk.busy} onClick={() => { sk.setSkipped(toSkip, true); onClear?.(); }} data-testid="bulk-skip">Skip selected ({toSkip.length})</button>
      <button className="sm" disabled={!toInc.length || sk.busy} onClick={() => { sk.setSkipped(toInc, false); onClear?.(); }} data-testid="bulk-include">Include selected ({toInc.length})</button>
      <button className="sm sk-danger" disabled={!toDel.length || sk.busy} onClick={() => sk.requestDelete(toDel)} data-testid="bulk-delete">Delete selected ({toDel.length})</button>
      <span className="sk-seg" role="group" aria-label="Skipped filter">
        <button className={"sm" + (filter === "all" ? " on" : "")} aria-pressed={filter === "all"} onClick={() => onFilter("all")}>Show skipped</button>
        <button className={"sm" + (filter === "hide" ? " on" : "")} aria-pressed={filter === "hide"} onClick={() => onFilter("hide")} data-testid="filter-hide-skipped">Hide skipped</button>
        <button className={"sm" + (filter === "only" ? " on" : "")} aria-pressed={filter === "only"} onClick={() => onFilter("only")} disabled={!nSkipped && filter !== "only"}>Only skipped ({nSkipped})</button>
      </span>
    </div>
  );
}

/** 'Deleted bodies (n)' under a table: collapsible list with Restore per body and Restore all. Nothing here touches the file. */
export function DeletedBodies({ deleted }: { deleted: DeletedBody[] }) {
  const sk = useBodySkip();
  const [open, setOpen] = useState(false);
  if (!deleted.length) return null;
  return (
    <details className="sk-deleted" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)} data-testid="deleted-bodies">
      <summary>Deleted bodies ({deleted.length})</summary>
      <p className="muted" style={{ margin: "6px 0" }}>These bodies are removed from the assembly, mass and plans. The original file is not changed. Restore puts a body back as it was before it was deleted.</p>
      <div className="row" style={{ marginBottom: 6 }}><button className="sm" disabled={sk.busy} onClick={() => sk.restore("all")} data-testid="restore-all">Restore all ({deleted.length})</button></div>
      <table>
        <thead><tr><th>Body</th><th>Name</th><th>Deleted by</th><th>When</th><th>Reason</th><th>Comes back as</th><th /></tr></thead>
        <tbody>{deleted.map((d) => (
          <tr key={d.index} data-testid={`deleted-${d.label}`}>
            <td><b>{d.label}</b></td><td>{d.name}</td><td>{d.deleted_by ?? "-"}</td>
            <td>{d.deleted_at ? new Date(d.deleted_at).toLocaleString() : "-"}</td><td>{d.deleted_reason ?? <span className="muted">-</span>}</td>
            <td>{d.restores_as}</td>
            <td><button className="sm" disabled={sk.busy} onClick={() => sk.restore([d.index])} aria-label={`Restore ${d.label}`}>Restore</button></td>
          </tr>))}</tbody>
      </table>
    </details>
  );
}

export const countText = (n: number) => plural(n);
