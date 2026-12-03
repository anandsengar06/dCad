import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Kind, errText, trashApi } from "../trashApi";
import "./trash.css";

const KIND_LABEL: Record<Kind, string> = { project: "project", upload: "file", design: "design version" };

/** Confirm dialog (no window.confirm): shows the dry run, the blockers with their CODE, and a 'Move to trash' button that is disabled with the reason when blocked. */
export default function DeleteDialog({ kind, id, name, onClose, onDone }: { kind: Kind; id: number; name: string; onClose: () => void; onDone?: () => void }) {
  const qc = useQueryClient();
  const [also, setAlso] = useState(false);
  const [reason, setReason] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const prev = useRef<Element | null>(null);
  const pv = useQuery({ queryKey: ["delete-preview", kind, id, also], queryFn: () => trashApi.preview(kind, id, also) });
  const go = useMutation({
    mutationFn: () => trashApi.moveToTrash(kind, id, reason, also),
    onSuccess: () => { qc.invalidateQueries(); onDone?.(); onClose(); },
  });
  useEffect(() => {
    prev.current = document.activeElement;
    cancel.current?.focus();
    return () => { (prev.current as HTMLElement | null)?.focus?.(); };
  }, []);
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
    if (e.key !== "Tab" || !box.current) return;                       // keep the focus inside the dialog
    const f = Array.from(box.current.querySelectorAll<HTMLElement>("button:not(:disabled), input, textarea, select, a[href]"));
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  const p = pv.data;
  const err = pv.error ? errText(pv.error) : go.error ? errText(go.error) : null;
  const dependents = !!p && p.used_by.length > 0;
  const blocked = !!p && (p.blockers.length > 0 || (dependents && !also));
  const reasonOff = !p ? "Loading what would be deleted..." : p.blockers.length ? "Blocked, see the reason above." : dependents && !also ? "Tick 'also move these to the trash' to continue." : "";
  const c = p?.counts;
  return (
    <div className="dlg-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dlg" role="dialog" aria-modal="true" aria-labelledby="dlg-title" ref={box} onKeyDown={onKey} data-testid="delete-dialog">
        <div className="eyebrow">Delete {KIND_LABEL[kind]}</div>
        <h2 id="dlg-title">Move "{name}" to the trash?</h2>
        {!p && !err && <p className="muted">Checking what this would take along...</p>}
        {p && !p.blockers.length && (
          <>
            <p>Nothing is destroyed. It disappears from every list and total, and you can restore it from the Trash page.</p>
            <ul data-testid="delete-counts">
              {c!.projects > 0 && <li>{c!.projects} project{c!.projects === 1 ? "" : "s"} (this one{c!.projects > 1 ? " and its sub-projects" : ""})</li>}
              {c!.uploads > 0 && <li>{c!.uploads} uploaded file{c!.uploads === 1 ? "" : "s"} ({c!.parts} part{c!.parts === 1 ? "" : "s"})</li>}
              {c!.designs > 0 && <li>{c!.designs} design version{c!.designs === 1 ? "" : "s"}: {p.will_trash.designs.map((d) => `${d.name} (${d.state.toLowerCase().replace("_", " ")})`).join(", ")}</li>}
              {c!.variant_sets > 0 && <li>{c!.variant_sets} variant set{c!.variant_sets === 1 ? "" : "s"}</li>}
            </ul>
          </>
        )}
        {p && p.blockers.length > 0 && (
          <div className="alert bad" role="alert" data-testid="delete-blocked">
            <b className="code">{[...new Set(p.blockers.map((b) => b.code))].join(", ")}</b>: this cannot be deleted.
            <ul>{p.blockers.map((b) => <li key={b.code + b.kind + b.id}>{b.message}</li>)}</ul>
            {p.hint && <div><b>What to do:</b> {p.hint}</div>}
          </div>
        )}
        {dependents && (
          <div className="alert warn" data-testid="delete-used-by">
            <b className="code">DELETE_BLOCKED_IN_USE</b>: other items are built from this one:
            <ul>{p!.used_by.map((u) => <li key={u.kind + u.id}>{u.message}</li>)}</ul>
            <label className="row" style={{ gap: 8 }}>
              <input type="checkbox" checked={also} onChange={(e) => setAlso(e.target.checked)} disabled={!p!.can_delete_with_dependents && !also} />
              Also move these to the trash
            </label>
            {!p!.can_delete_with_dependents && !also && <div>They cannot all be moved: see the blockers above after ticking the box.</div>}
          </div>
        )}
        {p && !p.blockers.length && <label style={{ display: "block", margin: "8px 0" }}>Reason (optional, kept in the audit trail)
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} style={{ width: "100%" }} aria-label="Reason" /></label>}
        {err && <div className="alert bad" role="alert" data-testid="delete-error"><b className="code">{err.code || `HTTP ${err.status}`}</b>: {err.message}{err.hint && <><br />{err.hint}</>}</div>}
        <div className="actions">
          <button ref={cancel} onClick={onClose}>Cancel</button>
          <button className="danger" disabled={blocked || go.isPending} onClick={() => go.mutate()} title={reasonOff} aria-describedby={reasonOff ? "dlg-why" : undefined}>
            {go.isPending ? "Moving..." : "Move to trash"}</button>
        </div>
        {blocked && <p id="dlg-why" className="muted" style={{ textAlign: "right", margin: "6px 0 0", fontSize: 13 }}>{reasonOff}</p>}
      </div>
    </div>
  );
}
