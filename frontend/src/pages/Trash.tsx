import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Batch, errText, trashApi } from "../trashApi";
import { can, fmtTime, useMe } from "../auth";
import "../components/trash.css";

const KIND: Record<string, string> = { project: "Project", upload: "File", design: "Design version", "?": "Item" };

function PurgeDialog({ b, onClose }: { b: Batch; onClose: () => void }) {
  const qc = useQueryClient();
  const [typed, setTyped] = useState("");
  const go = useMutation({ mutationFn: () => trashApi.purge(b.batch, typed), onSuccess: () => { qc.invalidateQueries({ queryKey: ["trash"] }); onClose(); } });
  const err = go.error ? errText(go.error) : null;
  return (
    <div className="dlg-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dlg" role="dialog" aria-modal="true" aria-labelledby="purge-title" onKeyDown={(e) => e.key === "Escape" && onClose()}>
        <div className="eyebrow">Delete forever</div>
        <h2 id="purge-title">Delete "{b.name}" forever?</h2>
        <p>This removes {b.counts.projects} project(s), {b.counts.uploads} file(s) and {b.counts.designs} design version(s), and their files on disk. It cannot be undone.
          A line stays in the audit trail (who, when, what, checksum).</p>
        <label>Type the name to confirm: <b className="code">{b.name}</b>
          <input autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} style={{ width: "100%" }} aria-label="Type the name to confirm" /></label>
        {err && <div className="alert bad" role="alert"><b className="code">{err.code}</b>: {err.message}{err.hint && <><br />{err.hint}</>}</div>}
        <div className="actions"><button onClick={onClose}>Cancel</button>
          <button className="danger" disabled={typed !== b.name || go.isPending} onClick={() => go.mutate()}
            title={typed !== b.name ? "Type the exact name first" : ""}>{go.isPending ? "Deleting..." : "Delete forever"}</button></div>
      </div>
    </div>
  );
}

export default function Trash() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const { data, error, isLoading } = useQuery({ queryKey: ["trash"], queryFn: trashApi.list });
  const [purging, setPurging] = useState<Batch | null>(null);
  const [emptyOpen, setEmptyOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const canTrash = can(me, "trash"), canPurge = can(me, "purge");
  const restore = useMutation({ mutationFn: (b: string) => trashApi.restore(b), onSuccess: (r) => { setMsg(`Restored "${r.name}".`); qc.invalidateQueries(); } });
  const empty = useMutation({
    mutationFn: trashApi.empty,
    onSuccess: (r) => { setEmptyOpen(false); setMsg(`Deleted forever: ${r.purged.length}. Kept in the trash: ${r.skipped.length}${r.skipped.length ? " (" + r.skipped.map((s) => s.name).join(", ") + ")" : ""}.`); qc.invalidateQueries({ queryKey: ["trash"] }); },
  });
  const err = error ? errText(error) : restore.error ? errText(restore.error) : empty.error ? errText(empty.error) : null;
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Trash</div><h1>Trash</h1>
        <p className="muted">Deleted projects, files and design versions wait here. They are hidden everywhere else and nothing is removed on a timer. Released or reviewed versions can never be deleted.</p></div>
        {canPurge && <button className="danger" disabled={!data?.purgeable} onClick={() => setEmptyOpen(true)}
          title={data?.purgeable ? "" : "Nothing in the trash can be deleted forever"}>Empty trash</button>}</div>
      {msg && <div className="alert ok" role="status">{msg}</div>}
      {err && <div className="alert bad" role="alert"><b>{err.code}</b>: {err.message}{err.hint && <><br />{err.hint}</>}</div>}
      {isLoading && <p className="muted">Loading...</p>}
      {data && data.batches.length === 0 && <div className="card"><span className="muted">The trash is empty.</span></div>}
      {data?.batches.map((b) => (
        <div className="card trash-batch" key={b.batch} data-testid="trash-batch">
          <div className="row between"><h3>{b.name}</h3><span className="chip">{KIND[b.kind]}</span></div>
          <div className="muted">{b.context} · deleted by <b>{b.deleted_by}</b> {fmtTime(b.deleted_at)}{b.reason ? ` · "${b.reason}"` : ""}</div>
          <div className="why">{b.counts.projects ? `${b.counts.projects} project(s) · ` : ""}{b.counts.uploads} file(s) · {b.counts.designs} design version(s){b.counts.variant_sets ? ` · ${b.counts.variant_sets} variant set(s)` : ""}
            {b.items.designs.length > 0 && <>: {b.items.designs.map((d) => d.name).join(", ")}</>}</div>
          {!b.restorable && b.restore_blocked && <div className="why"><span className="code">{b.restore_blocked.code}</span>: {b.restore_blocked.message} {b.restore_blocked.hint}</div>}
          {!b.purgeable && <div className="why" data-testid="purge-why"><b>Cannot be deleted forever</b> ({b.purge_blockers.map((x) => x.code).join(", ") || "no root item"}): {b.purge_blockers.map((x) => x.message).join(" ")}</div>}
          <div className="row" style={{ marginTop: 8 }}>
            {canTrash && <button className="primary" disabled={!b.restorable || restore.isPending} title={b.restorable ? "" : b.restore_blocked?.message} onClick={() => restore.mutate(b.batch)}>Restore</button>}
            {canPurge && <button className="danger" disabled={!b.purgeable} title={b.purgeable ? "" : "Not allowed: " + b.purge_blockers.map((x) => x.code).join(", ")} onClick={() => setPurging(b)}>Delete forever</button>}
          </div>
        </div>
      ))}
      {purging && <PurgeDialog b={purging} onClose={() => setPurging(null)} />}
      {emptyOpen && (
        <div className="dlg-back" onMouseDown={(e) => { if (e.target === e.currentTarget) setEmptyOpen(false); }}>
          <div className="dlg" role="dialog" aria-modal="true" aria-labelledby="empty-title" onKeyDown={(e) => e.key === "Escape" && setEmptyOpen(false)}>
            <h2 id="empty-title">Empty the trash?</h2>
            <p>{data?.purgeable} of {data?.count} item(s) will be deleted forever. Items that were released, reviewed or referenced by a change request stay here and are listed afterwards.</p>
            <div className="actions"><button autoFocus onClick={() => setEmptyOpen(false)}>Cancel</button>
              <button className="danger" disabled={empty.isPending} onClick={() => empty.mutate()}>Delete forever</button></div>
          </div>
        </div>
      )}
      <p className="muted"><Link to="/">Back to projects</Link></p>
    </>
  );
}
