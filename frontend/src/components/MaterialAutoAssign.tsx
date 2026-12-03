import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AutoPreview, AutoScope, AutoState, AutoStatus, MatApiError, matApi } from "../materialsApi";
import "./materials.css";

/** "Auto-assign" for the Material per body toolbar. Two steps, never silent: PREVIEW (a deterministic suggestion per body from rules
 *  MAT-AUTO-001 / 002, released library materials only) then APPLY after the person confirms. Manual choices are kept unless the person
 *  ticks "also replace my manual choices". The last auto-assign can be undone row by row. */
type Props = { uid: number; who: string; auto: AutoState; selected: number[]; roleLabel: (id: string) => string; pfLabel: Record<string, string>; onDone: (msg: string) => void };
type ScopeKind = "unassigned" | "all" | "selected";

const STATUS: Record<AutoStatus, { label: string; cls: string }> = {
  will_assign: { label: "will assign", cls: "ok" }, keep_manual: { label: "kept", cls: "" }, no_match: { label: "no released material", cls: "warn" },
  ambiguous: { label: "ambiguous", cls: "warn" }, excluded: { label: "excluded", cls: "" }, unchanged: { label: "already auto", cls: "" },
};

export default function MaterialAutoAssign({ uid, who, auto, selected, roleLabel, pfLabel, onDone }: Props) {
  const qc = useQueryClient();
  const [open, setOpen] = useState<null | "assign" | "undo">(null);
  const [kind, setKind] = useState<ScopeKind>("unassigned");
  const [replace, setReplace] = useState(false);
  const [pv, setPv] = useState<AutoPreview | null>(null);
  const [stale, setStale] = useState(false);
  const [unticked, setUnticked] = useState<Set<number>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [showWhy, setShowWhy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const trigger = useRef<HTMLElement | null>(null), box = useRef<HTMLDivElement>(null);

  const scope: AutoScope = { scope: kind, replace_manual: replace, ...(kind === "selected" ? { indexes: selected } : {}) };
  const refresh = () => { for (const k of ["matassign", "bodies", "parts"]) qc.invalidateQueries({ queryKey: [k, uid] }); };
  const close = () => { setOpen(null); setPv(null); setStale(false); setUnticked(new Set()); setConfirming(false); setErr(null); trigger.current?.focus(); };
  const fail = (e: unknown) => { const m = (e as MatApiError).message ?? String(e); setErr(m); if (m.startsWith("AUTO_PREVIEW_STALE")) setStale(true); setConfirming(false); };

  const preview = useMutation({ mutationFn: () => matApi.autoPreview(uid, scope), onSuccess: (p) => { setPv(p); setStale(false); setUnticked(new Set()); setConfirming(false); setErr(null); }, onError: fail });
  const apply = useMutation({
    mutationFn: () => matApi.autoApply(uid, scope, pv!.preview_hash, [...unticked], who),
    onSuccess: (r) => { refresh(); onDone(`${r.changed.length} bod${r.changed.length === 1 ? "y" : "ies"} auto-assigned (${pv?.rule_id} v${pv?.rule_version}); ${r.parts_updated ? `${r.parts_updated} part(s) updated` : "applied when the bodies are confirmed"}. "Undo last auto-assign" restores them.`); close(); },
    onError: fail });
  const undo = useMutation({
    mutationFn: () => matApi.autoUndo(uid, who),
    onSuccess: (r) => { refresh(); onDone(`Undo: ${r.restored.length} row(s) restored${r.skipped.length ? `; ${r.skipped.length} left as they are because they were changed since (${r.skipped.map((x) => x.label).join(", ")})` : ""}.`); close(); },
    onError: fail });

  // keyboard: Escape closes, Tab stays inside the dialog
  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); close(); return; }
      if (e.key !== "Tab" || !box.current) return;
      const f = [...box.current.querySelectorAll<HTMLElement>("button, input, select, a[href], [tabindex]:not([tabindex='-1'])")].filter((x) => !(x as HTMLButtonElement).disabled);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const todo = useMemo(() => (pv?.rows ?? []).filter((r) => r.status === "will_assign" && !unticked.has(r.index)), [pv, unticked]);
  const noLib = auto.released_library_count === 0;
  const busy = preview.isPending || apply.isPending || undo.isPending;
  const openAs = (m: "assign" | "undo") => (e: React.MouseEvent) => { trigger.current = e.currentTarget as HTMLElement; setErr(null); setOpen(m); };
  const reasonWhyDisabled = !pv ? "Preview first." : stale ? "The preview is out of date: preview again." : pv.counts.will_assign === 0 ? "Nothing would be assigned by this preview." : todo.length === 0 ? "Every row is unticked." : !who ? "Sign in to assign." : "";
  const toggle = (i: number) => setUnticked((s) => { const n = new Set(s); n.has(i) ? n.delete(i) : n.add(i); return n; });
  const changeScope = () => { setPv(null); setStale(false); setConfirming(false); setErr(null); };

  return (
    <>
      <button onClick={openAs("assign")} disabled={!auto.available && false} data-testid="mat-auto-open" title="Suggest released library materials per body from the roles / process families (preview first, nothing changes until you confirm)">Auto-assign</button>
      {auto.can_undo && <button onClick={openAs("undo")} data-testid="mat-auto-undo-open" title={auto.last_run ? `Last auto-assign: ${auto.last_run.count} bodies by ${auto.last_run.by}` : ""}>Undo last auto-assign</button>}
      {open && (
        <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}>
          <div className="card mat-auto" role="dialog" aria-modal="true" aria-labelledby="mat-auto-title" ref={box} data-testid="mat-auto-dialog">
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <h2 id="mat-auto-title" style={{ margin: 0 }}>{open === "undo" ? "Undo last auto-assign" : "Auto-assign materials"}</h2>
              <button onClick={close} aria-label="Close" data-autofocus={open === "undo" ? undefined : ""}>Close</button>
            </div>

            {open === "undo" && auto.last_run && (
              <>
                <p>Restore the {auto.last_run.count} bod{auto.last_run.count === 1 ? "y" : "ies"} that <b>{auto.last_run.by}</b> auto-assigned ({auto.last_run.rule_id} v{auto.last_run.rule_version}, {new Date(auto.last_run.at).toLocaleString()}) to exactly what they were before.
                  A row that was changed by someone since is left as it is and listed.</p>
                {err && <div className="alert bad" role="alert">{err}</div>}
                <div className="row"><button className="primary" data-autofocus="" disabled={busy || !who} onClick={() => undo.mutate()}>Undo {auto.last_run.count} assignment(s)</button><button onClick={close}>Cancel</button></div>
              </>)}

            {open === "assign" && (!auto.available ? (
              <div className="alert warn" role="status" data-testid="mat-auto-norules">Auto-assign needs the rules MAT-AUTO-001 / MAT-AUTO-002 in <code>material_import.yaml</code>, which this rule set does not have (MATERIAL_AUTO_RULES_MISSING). Nothing is assigned without them.</div>
            ) : noLib ? (
              <div className="alert warn" role="status" data-testid="mat-auto-empty"><b>Import and release materials first.</b> Auto-assign only chooses among released library materials and none is released yet.
                {" "}<Link to="/materials">Open the Materials page</Link> to import and release them.</div>
            ) : (
              <>
                <p className="muted" style={{ margin: "6px 0" }}>Suggests a <b>released library material</b> per body from its role and process family ({auto.rule_id}, placeholder mapping). It is a suggestion: review it, then apply. Bodies excluded from the model are never touched.</p>
                <fieldset className="mat-auto-scope">
                  <legend>Which bodies</legend>
                  {([["unassigned", "Only unassigned bodies (default)"], ["all", "All bodies"], ["selected", `Selected rows (${selected.length})`]] as [ScopeKind, string][]).map(([k, label]) => (
                    <label key={k}><input type="radio" name="mat-auto-scope" checked={kind === k} disabled={k === "selected" && selected.length === 0} data-autofocus={k === "unassigned" ? "" : undefined}
                      onChange={() => { setKind(k); changeScope(); }} /> {label}</label>))}
                  <label><input type="checkbox" checked={replace} onChange={(e) => { setReplace(e.target.checked); changeScope(); }} data-testid="mat-auto-replace" /> Also replace my manual choices</label>
                  {replace && <div className="alert warn" role="status" style={{ margin: "2px 0 0" }}>Manual assignments and materials chosen at confirmation can be replaced. You still see every row before anything changes.</div>}
                </fieldset>
                <div className="row"><button className="accent" disabled={busy || (kind === "selected" && selected.length === 0)} onClick={() => preview.mutate()} data-testid="mat-auto-preview">{pv ? "Preview again" : "Preview"}</button>
                  {preview.isPending && <span className="muted">Computing...</span>}</div>
                {err && <div className="alert bad" role="alert" data-testid="mat-auto-error">{err}</div>}

                {pv && (
                  <div data-testid="mat-auto-result">
                    <div className="mat-count" style={{ marginTop: 12 }} aria-label="Preview summary">
                      <span className="chip ok" data-testid="mat-auto-n-assign">{pv.counts.will_assign} will be assigned</span>
                      {pv.counts.keep_manual > 0 && <span className="chip">{pv.counts.keep_manual} kept (your choice)</span>}
                      {pv.counts.no_match > 0 && <span className="chip warn">{pv.counts.no_match} no released material</span>}
                      {pv.counts.ambiguous > 0 && <span className="chip warn">{pv.counts.ambiguous} ambiguous</span>}
                      {pv.counts.excluded > 0 && <span className="chip">{pv.counts.excluded} excluded</span>}
                      {pv.counts.unchanged > 0 && <span className="chip">{pv.counts.unchanged} already auto</span>}
                      {pv.counts.replaces_manual > 0 && <span className="chip bad">{pv.counts.replaces_manual} manual choice(s) will be replaced</span>}
                    </div>
                    {pv.groups.length > 0 && <ul className="mat-auto-why" data-testid="mat-auto-groups">{pv.groups.map((g, i) => <li key={i}><b>{g.count}</b> {g.reason.replace(/^MAT-AUTO-\d+: /, "")} <span className="muted">{g.hint}</span></li>)}</ul>}
                    <label className="muted"><input type="checkbox" checked={showWhy} onChange={(e) => setShowWhy(e.target.checked)} /> show the reason of every row</label>
                    <div style={{ overflow: "auto", maxHeight: "38vh", marginTop: 6 }}>
                      <table className="mat-table mat-auto-table" data-testid="mat-auto-table">
                        <thead><tr><th><span className="sr-only">Apply</span></th><th>Part no</th><th>Role</th><th>Process</th><th>Suggested material</th><th>Rule</th><th>Status</th></tr></thead>
                        <tbody>{pv.rows.map((r) => (
                          <tr key={r.index} data-testid={`autorow-${r.label}`} style={{ opacity: r.status === "excluded" ? 0.55 : 1 }}>
                            <td>{r.status === "will_assign" ? <input type="checkbox" aria-label={`Assign ${r.label}`} checked={!unticked.has(r.index)} onChange={() => toggle(r.index)} /> : <span className="muted">-</span>}</td>
                            <td className="mono">{r.part_no ?? r.label}{r.part_no && <div className="muted">{r.label}</div>}</td>
                            <td>{roleLabel(r.role)}</td>
                            <td>{r.process_family ? pfLabel[r.process_family] ?? r.process_family : <span className="muted">-</span>}</td>
                            <td>{r.suggestion ? <><b className="mono">{r.suggestion.material_id}</b> <span className="muted">{r.suggestion.name}</span>{r.replaces && <div className="muted">replaces {r.replaces} {r.current?.material_id}</div>}</>
                              : <span className="muted">{r.status === "keep_manual" && r.current ? `keeps ${r.current.material_id}` : "none"}</span>}
                              {(showWhy || r.status !== "will_assign") && <div className="muted mat-auto-reason">{r.reason}{r.hint ? ` ${r.hint}` : ""}</div>}</td>
                            <td className="mono" title={r.reason}>{r.rule_id ?? <span className="muted">-</span>}</td>
                            <td><span className={"chip " + STATUS[r.status].cls} title={r.reason}>{STATUS[r.status].label}</span></td>
                          </tr>))}</tbody>
                      </table>
                    </div>
                    {confirming ? (
                      <div className="alert warn" role="alertdialog" aria-label="Confirm auto-assign" style={{ marginTop: 10 }}>
                        <b>Assign {todo.length} bod{todo.length === 1 ? "y" : "ies"} now?</b> Their materials change to the suggestions above, marked <code>auto ({pv.rule_id})</code>. You can undo this afterwards.
                        <div className="row" style={{ marginTop: 8 }}>
                          <button className="primary" data-testid="mat-auto-confirm" disabled={busy} onClick={() => apply.mutate()} autoFocus>Yes, apply {todo.length}</button>
                          <button onClick={() => setConfirming(false)}>Back</button></div>
                      </div>
                    ) : (
                      <div className="row" style={{ marginTop: 10, alignItems: "center" }}>
                        <button className="primary" disabled={!!reasonWhyDisabled || busy} onClick={() => setConfirming(true)} data-testid="mat-auto-apply">Apply {todo.length} assignment{todo.length === 1 ? "" : "s"}</button>
                        {reasonWhyDisabled && <span className="muted" data-testid="mat-auto-disabled-why">{reasonWhyDisabled}</span>}
                        <span className="muted" style={{ marginLeft: "auto" }}>{pv.rule_id} v{pv.rule_version} · rule set {pv.ruleset_id.slice(0, 12)}</span>
                      </div>)}
                  </div>)}
              </>))}
          </div>
        </div>)}
    </>
  );
}
