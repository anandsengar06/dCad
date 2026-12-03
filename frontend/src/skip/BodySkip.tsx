import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMe } from "../auth";
import { Action, errText, fmtG, plural, Plan, skipApi, SkipError } from "./skipApi";
import { summary, undoOf } from "./helpers";
import "./skip.css";

/** Skip / delete for the bodies of ONE imported assembly. One provider per page (Assembly, Viewer) owns the confirm dialog and the undo toast;
 *  every row, hover card and modal calls the same functions, so the behaviour is identical everywhere. */
export interface SkipCtx {
  uid: number;
  busy: boolean;
  /** Skip (true) or include (false) bodies now (reversible, undo toast). A refusal that can be acknowledged opens the dialog. */
  setSkipped: (ids: number[], skip: boolean) => void;
  /** Opens the confirm dialog (before / after mass and count); nothing is deleted before the person presses Delete. */
  requestDelete: (ids: number[]) => void;
  restore: (ids: number[] | "all") => void;
  /** Props for PartThumb's hover card and modal buttons. */
  thumbActions: (index: number, label: string, skipped: boolean) => ThumbActions;
}
export interface ThumbActions { skipped: boolean; onToggleSkip: () => void; onDelete: () => void }

const Ctx = createContext<SkipCtx | null>(null);
export const useBodySkip = (): SkipCtx => {
  const c = useContext(Ctx);
  if (!c) throw new Error("useBodySkip needs a <BodySkipProvider>");
  return c;
};
/** For rows that may render outside a provider (e.g. a table shared with another page): null = no skip UI. */
export const useBodySkipOptional = () => useContext(Ctx);

interface Toast { id: number; text: string; undo?: { label: string; run: () => void }; error?: SkipError }
interface Pending { action: "skip" | "include" | "delete"; ids: number[] }

export function BodySkipProvider({ uid, children }: { uid: number; children: ReactNode }) {
  const qc = useQueryClient();
  const me = useMe().data;
  const who = me?.user?.username ?? "";
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Toast | null>(null);
  const [dlg, setDlg] = useState<Pending | null>(null);
  const seq = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const refresh = useCallback(() => { qc.invalidateQueries(); }, [qc]);

  const show = useCallback((t: Omit<Toast, "id">) => {
    clearTimeout(timer.current);
    const id = ++seq.current;
    setToast({ ...t, id });
    timer.current = setTimeout(() => setToast((x) => (x && x.id === id ? null : x)), t.error ? 20000 : 12000);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);

  const finish = useCallback((action: Action, p: Plan, doUndo: (a: "include" | "skip" | "restore", ids: number[]) => void) => {
    refresh();
    const ids = p.changed;
    if (!p.applied || !ids.length) { show({ text: p.note ?? "Nothing to change." }); return; }
    const u = undoOf(action);
    show({ text: summary(action, ids.length), undo: u ? { label: "Undo", run: () => doUndo(u, ids) } : undefined });
  }, [refresh, show]);

  const run = useCallback(async (action: Action, ids: number[] | "all", opts: { reason?: string; confirmDependents?: boolean } = {}): Promise<Plan> => {
    setBusy(true);
    try {
      const list = ids as number[];
      const p = action === "skip" ? await skipApi.skip(uid, list, true, who, opts.confirmDependents)
        : action === "include" ? await skipApi.skip(uid, list, false, who, opts.confirmDependents)
        : action === "delete" ? await skipApi.remove(uid, list, opts.reason ?? "", who, opts.confirmDependents)
        : await skipApi.restore(uid, ids, who);
      return p;
    } finally { setBusy(false); }
  }, [uid, who]);

  const undo = useCallback((a: "include" | "skip" | "restore", ids: number[]) => {
    run(a, ids).then((p) => { refresh(); show({ text: summary(a, p.changed.length) }); }).catch((e) => show({ text: "Undo failed.", error: errText(e) }));
  }, [run, refresh, show]);

  const setSkipped = useCallback((ids: number[], skip: boolean) => {
    if (!ids.length) return;
    const a: Action = skip ? "skip" : "include";
    run(a, ids).then((p) => finish(a, p, undo)).catch((e) => {
      const er = errText(e);
      if (er.code === "BODY_DELETE_BLOCKED_DEPENDENTS") setDlg({ action: a, ids });          // explain (and, for drafts, offer the acknowledgement)
      else show({ text: `Could not ${skip ? "skip" : "include"} ${plural(ids.length)}.`, error: er });
    });
  }, [run, finish, undo, show]);

  const requestDelete = useCallback((ids: number[]) => { if (ids.length) setDlg({ action: "delete", ids }); }, []);
  const restore = useCallback((ids: number[] | "all") => {
    run("restore", ids).then((p) => finish("restore", p, undo)).catch((e) => show({ text: "Could not restore.", error: errText(e) }));
  }, [run, finish, undo, show]);

  const ctx = useMemo<SkipCtx>(() => ({
    uid, busy, setSkipped, requestDelete, restore,
    thumbActions: (index, _label, skipped) => ({ skipped, onToggleSkip: () => setSkipped([index], !skipped), onDelete: () => requestDelete([index]) }),
  }), [uid, busy, setSkipped, requestDelete, restore]);

  return (
    <Ctx.Provider value={ctx}>
      {children}
      {dlg && <ConfirmDialog uid={uid} pending={dlg} onClose={() => setDlg(null)}
        onDone={(a, p) => { setDlg(null); finish(a, p, undo); }} run={run} />}
      {toast && createPortal(<ToastView t={toast} onClose={() => setToast(null)} />, document.body)}
    </Ctx.Provider>
  );
}

function ToastView({ t, onClose }: { t: Toast; onClose: () => void }) {
  return (
    <div className={"sk-toast" + (t.error ? " bad" : "")} role={t.error ? "alert" : "status"} data-testid="skip-toast">
      <span>{t.text}{t.error && <> <b className="code">{t.error.code || `HTTP ${t.error.status}`}</b>: {t.error.message}{t.error.hint ? ` ${t.error.hint}` : ""}</>}</span>
      {t.undo && <button className="sm" onClick={() => { onClose(); t.undo!.run(); }} data-testid="skip-undo">- {t.undo.label}</button>}
      <button className="sm" onClick={onClose} aria-label="Dismiss">x</button>
    </div>
  );
}

const WHAT: Record<"skip" | "include" | "delete", { title: (n: number) => string; body: string; go: string; going: string }> = {
  delete: { title: (n) => `Delete ${plural(n)}?`, go: "Delete", going: "Deleting...",
    body: "This body is removed from the assembly, mass and plans. The original file is not changed. You can restore it from Deleted bodies." },
  skip: { title: (n) => `Skip ${plural(n)}?`, go: "Skip", going: "Skipping...",
    body: "A skipped body stays in the list but is not a part: it is left out of mass, plans and the BOM. You can include it again at any time." },
  include: { title: (n) => `Include ${plural(n)}?`, go: "Include", going: "Including...",
    body: "An included body becomes a part again and counts in mass, plans and the BOM." },
};

/** Confirm dialog (no window.confirm): what happens, total mass and body count before / after (server-side, same mass function as the assembly view),
 *  the dependents and blockers with their CODE. Delete is disabled with the reason while anything blocks it. */
function ConfirmDialog({ uid, pending, onClose, onDone, run }: { uid: number; pending: Pending; onClose: () => void;
  onDone: (a: Action, p: Plan) => void; run: (a: Action, ids: number[] | "all", o?: { reason?: string; confirmDependents?: boolean }) => Promise<Plan> }) {
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  const [err, setErr] = useState<SkipError | null>(null);
  const [going, setGoing] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const w = WHAT[pending.action];
  const pv = useQuery({ queryKey: ["skip-preview", uid, pending.action, pending.ids.join(",")], queryFn: () => skipApi.preview(uid, pending.action, pending.ids), gcTime: 0 });
  const p = pv.data;
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    cancel.current?.focus();
    return () => prev?.focus?.();
  }, []);
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
    if (e.key !== "Tab" || !box.current) return;
    const f = Array.from(box.current.querySelectorAll<HTMLElement>("button:not(:disabled), input, textarea, select, a[href]"));
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  const blockers = p?.blockers ?? [];
  const hard = blockers.filter((b) => !(b.code === "BODY_DELETE_BLOCKED_DEPENDENTS" && b.can_override));
  const soft = blockers.filter((b) => b.code === "BODY_DELETE_BLOCKED_DEPENDENTS" && b.can_override);
  const blocked = !p || hard.length > 0 || (soft.length > 0 && !ack);
  const why = !p ? "Checking what this would change..." : hard.length ? "Blocked, see the reason above." : soft.length && !ack ? "Tick the box to acknowledge the dependent designs." : "";
  const go = () => {
    setGoing(true); setErr(null);
    run(pending.action, pending.ids, { reason: reason.trim(), confirmDependents: ack }).then((r) => onDone(pending.action, r)).catch((e) => { setGoing(false); setErr(errText(e)); });
  };
  const e2 = pv.error ? errText(pv.error) : err;
  const n = pending.ids.length;
  const shown = p ? p.labels.slice(0, 12).join(", ") + (p.labels.length > 12 ? ` and ${p.labels.length - 12} more` : "") : "";
  return createPortal(
    <div className="sk-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="sk-dlg" role="dialog" aria-modal="true" aria-labelledby="sk-title" ref={box} onKeyDown={onKey} data-testid="skip-dialog">
        <div className="eyebrow">{pending.action === "delete" ? "Delete" : pending.action === "skip" ? "Skip" : "Include"} {n === 1 ? "body" : "bodies"}</div>
        <h2 id="sk-title">{w.title(n)}</h2>
        {shown && <p className="mono" data-testid="skip-labels">{shown}</p>}
        <p>{w.body}</p>
        {p && (
          <table className="sk-ba" data-testid="skip-before-after">
            <thead><tr><th /><th className="num">Before</th><th className="num">After</th></tr></thead>
            <tbody>
              <tr><th>Total mass</th><td className="num" data-testid="mass-before">{fmtG(p.mass.before.mass_g)}</td><td className="num" data-testid="mass-after"><b>{fmtG(p.mass.after.mass_g)}</b></td></tr>
              <tr><th>Included bodies</th><td className="num">{p.counts.before.included}</td><td className="num"><b>{p.counts.after.included}</b></td></tr>
              <tr><th>Bodies in the assembly</th><td className="num">{p.counts.before.active}</td><td className="num"><b>{p.counts.after.active}</b></td></tr>
            </tbody>
          </table>
        )}
        {p && !p.mass.before.complete && <p className="muted">Mass is a lower bound while some bodies have no material or no trusted volume.</p>}
        {hard.length > 0 && (
          <div className="alert bad" role="alert" data-testid="skip-blocked">
            <b className="code">{[...new Set(hard.map((b) => b.code))].join(", ")}</b>: this cannot be done.
            <ul>{hard.map((b) => <li key={b.code + b.message}>{b.message}</li>)}</ul>
            <div><b>What to do:</b> {hard[0].hint}</div>
          </div>
        )}
        {soft.length > 0 && (
          <div className="alert warn" data-testid="skip-dependents">
            <b className="code">BODY_DELETE_BLOCKED_DEPENDENTS</b>: {soft[0].message}
            <label className="row" style={{ gap: 8, marginTop: 6 }}><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
              I understand: these designs are not changed and must be regenerated</label>
          </div>
        )}
        {pending.action === "delete" && !hard.length && <label style={{ display: "block", margin: "8px 0" }}>Reason (optional, kept in the audit trail)
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} style={{ width: "100%" }} aria-label="Reason" /></label>}
        {e2 && <div className="alert bad" role="alert" data-testid="skip-error"><b className="code">{e2.code || `HTTP ${e2.status}`}</b>: {e2.message}{e2.hint && <><br />{e2.hint}</>}</div>}
        <div className="sk-actions">
          <button ref={cancel} onClick={onClose}>Cancel</button>
          <button className={pending.action === "delete" ? "sk-danger" : "primary"} disabled={blocked || going || !!(p && !p.changed.length)} onClick={go} title={why}
            data-testid="skip-confirm">{going ? w.going : p && !p.changed.length ? "Nothing to change" : `${w.go} ${plural(p?.changed.length ?? n)}`}</button>
        </div>
        {blocked && why && <p className="muted" style={{ textAlign: "right", margin: "6px 0 0", fontSize: 13 }}>{why}</p>}
      </div>
    </div>, document.body);
}
