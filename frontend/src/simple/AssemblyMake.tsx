import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Design, type MakePlanPart, type MakeResultPart, type MakeStatus } from "../api";
import { parseError, type PlainError } from "./plain";
import { PlainErrorBox } from "./shared";
import "./assemblyMake.css";

/** One Make for a whole airframe (docs/ASSEMBLY_MAKE.md). The plan card lists every body with the proposed process; the person changes what
 *  is wrong and presses ONE button. The status list on the result shows what happened to each body. Lists are paged: 92 bodies stay usable. */
const PAGE = 20;
export const STATUS_WORD: Record<MakeStatus, string> = { ready: "Ready", needs_attention: "Needs attention", failed: "Failed", bought: "Bought", skipped: "Skipped" };
const STATUS_TONE: Record<MakeStatus, string> = { ready: "ok", needs_attention: "warn", failed: "bad", bought: "", skipped: "" };
const BUILD_WORD: Record<string, string> = { generate: "built by DroneCAD", as_drawn: "made as drawn", bought: "bought", failed: "not made" };

type Pick = { choice: string; build: "generate" | "as_drawn" | null };

function Pager({ n, page, setPage, label }: { n: number; page: number; setPage: (p: number) => void; label: string }) {
  const pages = Math.max(1, Math.ceil(n / PAGE));
  if (pages <= 1) return null;
  return (
    <nav className="mk-pager" aria-label={label}>
      <button className="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
      <span className="muted">{page * PAGE + 1}-{Math.min(n, (page + 1) * PAGE)} of {n}</span>
      <button className="sm" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Next</button>
    </nav>);
}

export function MakePlanCard({ uid, who, onStarted }: { uid: number; who: string; onStarted: (designId: number) => void }) {
  const { data: plan, error, refetch } = useQuery({ queryKey: ["make-plan", uid], queryFn: () => api.makePlan(uid), retry: false });
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<PlainError | null>(null);
  useEffect(() => { setPicks({}); }, [plan?.plan_hash]);
  const label = useMemo(() => Object.fromEntries((plan?.techniques ?? []).map((t) => [t.id, t.label])), [plan]);
  if (error) return <PlainErrorBox err={parseError(error, "The make plan could not be worked out.")}><button onClick={() => refetch()}>Try again</button></PlainErrorBox>;
  if (!plan) return <div className="sm-prog" role="status" data-testid="make-plan-wait"><div className="line">Working out how each part is made...</div></div>;
  const cur = (p: MakePlanPart): Pick => picks[p.part_no] ?? { choice: p.choice, build: p.build };
  const changed = plan.parts.filter((p) => picks[p.part_no] && (picks[p.part_no].choice !== p.choice || picks[p.part_no].build !== p.build));
  const all = plan.parts.map(cur);
  const n = { gen: all.filter((x) => x.build === "generate").length, drawn: all.filter((x) => x.build === "as_drawn").length, bought: all.filter((x) => x.choice === "bought").length };
  const setChoice = (p: MakePlanPart, choice: string) => {
    const build = choice === "bought" ? null : p.generator_options.includes(choice) ? (choice === p.choice && p.build ? p.build : "generate") : "as_drawn";
    setPicks({ ...picks, [p.part_no]: { choice, build } });
  };
  const go = async () => {
    setBusy(true); setErr(null);
    try {
      const d = await api.makeAssembly(uid, { confirmed_by: who, plan_hash: plan.plan_hash, parts: changed.map((p) => ({ part_no: p.part_no, choice: picks[p.part_no].choice, build: picks[p.part_no].build })) });
      onStarted(d.id);
    } catch (e) { setErr(parseError(e, "The production pack could not be started.")); setBusy(false); refetch(); }
  };
  const shown = plan.parts.slice(page * PAGE, (page + 1) * PAGE);
  return (
    <div data-testid="make-plan">
      <div className="sm-status ok ws-verdict"><span className="word">Ready to make</span>
        <span className="why" data-testid="make-plan-summary">{plan.parts.length} part{plan.parts.length === 1 ? "" : "s"}: {n.gen} built by DroneCAD, {n.drawn} made as drawn, {n.bought} bought
          {plan.skipped.length ? `, ${plan.skipped.length} skipped` : ""}. Check how each part is made, then make the pack.</span></div>
      {plan.revision && plan.revision.carried > 0 && <p className="mk-carried" data-testid="make-carried">{plan.revision.carried} of {plan.parts.length} are made the same way as revision {plan.revision.source_rev} (carried over, confirmed by {plan.revision.confirmed_by}). They are marked “same as rev {plan.revision.source_rev}”.</p>}
      <section className="ws-pack" aria-label="Production pack">
        {err && <PlainErrorBox err={err} />}
        <button className="primary sm-go huge" disabled={busy || !who || !plan.parts.length} onClick={go} data-testid="make-pack-btn">{busy ? "Starting..." : "Make production pack"}</button>
        {!who && <p className="muted" style={{ fontSize: 12, margin: 0 }}>Sign in so your name is recorded with the pack.</p>}
        <p className="muted" style={{ fontSize: 13, margin: 0 }} data-testid="make-plan-note">One pack with every part, the parts list and work instructions. Your CAD file is not changed.
          {changed.length > 0 && <> You changed <b data-testid="make-changed">{changed.length}</b>.</>}</p>
      </section>
      <h2 className="mk-h">How each part is made</h2>
      <ul className="mk-list" data-testid="make-plan-list">
        {shown.map((p) => {
          const c = cur(p); const opts = [...p.options, "bought"];
          return (
            <li key={p.part_no} className="mk-row" data-testid="mk-row" data-label={p.label}>
              <div className="mk-name"><b>{p.label} {p.name}</b><small>{p.role_label}{p.material_id ? ` · ${p.material_id.toUpperCase()}` : " · no material"}</small>
                {p.carried_from && !picks[p.part_no] && <small><span className="chip ok mk-same" data-testid="mk-same">same as rev {p.carried_from.rev}</span></small>}
                {p.carry_note && <small className="mk-carry-note">{p.carry_note}</small>}
                {p.control_surface_of && <small className="mk-carry-note" data-testid="mk-cs-of">Control surface of {p.control_surface_of.label}: made with it in the same Make.</small>}</div>
              <div className="mk-pick">
                <select aria-label={`How ${p.label} ${p.name} is made`} value={c.choice} onChange={(e) => setChoice(p, e.target.value)} data-testid={`mk-choice-${p.label}`}>
                  {opts.map((o) => <option key={o} value={o}>{o === "bought" ? "Bought (parts list only)" : label[o] ?? o}</option>)}
                </select>
                {c.choice !== "bought" && p.generator_options.includes(c.choice) ? (
                  <select aria-label={`Build ${p.label} with DroneCAD or as drawn`} value={c.build ?? "as_drawn"} onChange={(e) => setPicks({ ...picks, [p.part_no]: { choice: c.choice, build: e.target.value as Pick["build"] } })} data-testid={`mk-build-${p.label}`}>
                    <option value="generate">Built by DroneCAD</option><option value="as_drawn">As drawn</option></select>
                ) : <small className="muted mk-how">{c.choice === "bought" ? "parts list only" : "as drawn"}</small>}
              </div>
              <details className="mk-why"><summary>Why?</summary><p>{p.reason}{p.rule_id ? <> <code>{p.rule_id}</code></> : null}{p.generate_note && c.choice !== "bought" ? <><br />Not built by DroneCAD: {p.generate_note}.</> : null}</p></details>
            </li>);
        })}
      </ul>
      <Pager n={plan.parts.length} page={page} setPage={setPage} label="Pages of parts" />
      {plan.skipped.length > 0 && <p className="muted" style={{ fontSize: 13 }} data-testid="make-skipped">Skipped, not in the pack: {plan.skipped.map((s) => s.label).join(", ")}.</p>}
      <p className="muted" style={{ fontSize: 12 }}>{plan.disclaimer}</p>
    </div>);
}

export function MakeStatusList({ d }: { d: Design }) {
  const r = d.summary?.assembly_make;
  const [page, setPage] = useState(0);
  const [only, setOnly] = useState<MakeStatus | "all">("all");
  if (!r) return null;
  const rows: (MakeResultPart | { label: string; name: string; status: "skipped"; part_no: string; index: number })[] =
    [...r.parts, ...r.skipped.map((s) => ({ label: s.label, name: s.name, status: "skipped" as const, part_no: "", index: s.index }))];
  const list = only === "all" ? rows : rows.filter((x) => x.status === only);
  const shown = list.slice(page * PAGE, (page + 1) * PAGE);
  const keys: MakeStatus[] = ["ready", "needs_attention", "failed", "bought", "skipped"];
  return (
    <section className="mk-result" aria-label="Parts in the pack" data-testid="make-status">
      <div className="mk-counts" role="group" aria-label="Show parts by status" data-testid="make-counts">
        <button className={"chip " + (only === "all" ? "accent" : "")} aria-pressed={only === "all"} onClick={() => { setOnly("all"); setPage(0); }}>All {rows.length}</button>
        {keys.filter((k) => r.counts[k]).map((k) => (
          <button key={k} className={"chip " + STATUS_TONE[k]} aria-pressed={only === k} onClick={() => { setOnly(k); setPage(0); }} data-testid={`make-count-${k}`}>{STATUS_WORD[k]} {r.counts[k]}</button>))}
      </div>
      {r.counts.failed > 0 && <p className="mk-failnote" role="note" data-testid="make-failed-note">{r.counts.failed} part{r.counts.failed === 1 ? " was" : "s were"} not made. The pack says so in README.md and the parts list marks {r.counts.failed === 1 ? "it" : "them"} FAILED.</p>}
      <ul className="mk-list" data-testid="make-status-list">
        {shown.map((x) => (
          <li key={x.label} className="mk-row" data-testid="mk-status-row" data-label={x.label} data-status={x.status}>
            <div className="mk-name"><b>{x.label} {x.name}</b>
              <small>{"build" in x ? `${x.choice_label ?? ""}${x.choice_label ? ", " : ""}${BUILD_WORD[x.status === "failed" ? "failed" : x.build] ?? x.build}` : "not in the pack"}
                {"warn" in x && x.warn ? ` · ${x.warn} to review` : ""}{"made_with" in x && x.made_with ? ` · made with ${x.made_with.label}` : ""}</small></div>
            <span className={"chip " + STATUS_TONE[x.status]}>{STATUS_WORD[x.status]}</span>
            {"error" in x && x.error && <p className="mk-err" data-testid="mk-error"><code>{x.error.code}</code> {x.error.message}{x.error.hint ? <><br /><b>What to do:</b> {x.error.hint}</> : null}</p>}
          </li>))}
      </ul>
      <Pager n={list.length} page={page} setPage={setPage} label="Pages of parts in the pack" />
    </section>);
}
