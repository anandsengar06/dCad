import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type RevAnswer, type RevBody, type RevStatus } from "../api";
import { parseError, unitWords, type PlainError } from "./plain";
import { diffWords, summaryParts } from "./revWords";
import { PlainErrorBox } from "./shared";
import "./remember.css";

/** Remember decisions across revisions (docs/REMEMBER_DECISIONS.md). A new revision uploaded into a project that has an earlier confirmed one:
 *  bodies seen before keep their answers ("same as revision N"), the changed and new ones are highlighted for the person to answer, removed
 *  ones are listed. ONE button confirms everything; nothing is used before that. */
const PAGE = 20;
const WORD: Record<RevStatus, string> = { same: "Same", changed: "Changed", new: "New", removed: "Removed" };
const TONE: Record<RevStatus, string> = { same: "ok", changed: "warn", new: "accent", removed: "" };

type Ans = { answered: boolean; include: boolean; role: string; material: string };

export default function RememberPanel({ uid, roles, who, onDone, onSkip }: { uid: number; roles: { id: string; label: string }[]; who: string; onDone: () => void; onSkip: () => void }) {
  const [src, setSrc] = useState<number | null>(null);
  const { data: m, error, refetch } = useQuery({ queryKey: ["revision-match", uid, src], queryFn: () => api.revisionMatch(uid, src), retry: false });
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const [only, setOnly] = useState<RevStatus | "all" | "ask">("all");
  const [page, setPage] = useState(0);
  const [ans, setAns] = useState<Record<number, Ans>>({});
  const [units, setUnits] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<PlainError | null>(null);
  useEffect(() => {
    if (!m) return;
    setAns(Object.fromEntries(m.bodies.filter((b) => b.status !== "same").map((b) => [b.index, {
      answered: false, include: b.earlier ? b.earlier.include !== false && !b.earlier.deleted : true,
      role: b.earlier?.role ?? b.proposed_role, material: b.earlier?.material_id ?? "" }])));
    setUnits(false); setPage(0);
  }, [m?.match_hash]); // eslint-disable-line
  const roleLabel = useMemo(() => Object.fromEntries(roles.map((r) => [r.id, r.label])), [roles]);
  if (error) return <p className="muted" data-testid="remember-off" style={{ fontSize: 13 }}>Earlier answers could not be compared ({parseError(error).code || "error"}); check the bodies below as usual.</p>;
  if (!m) return <div className="sm-prog" role="status" data-testid="remember-wait"><div className="line">Comparing with the earlier revision...</div></div>;
  if (!m.source || !m.can_confirm) return null;
  const asked = m.bodies.filter((b) => b.status !== "same");
  const open = asked.filter((b) => !ans[b.index]?.answered).length;
  const unitsOk = m.units?.status === "same" || units;
  const ready = open === 0 && unitsOk && !!who && !busy;
  const all: (RevBody | (typeof m.removed)[number])[] = [...m.bodies, ...m.removed];
  const list = only === "all" ? all : only === "ask" ? asked : all.filter((b) => b.status === only);
  const shown = list.slice(page * PAGE, (page + 1) * PAGE);
  const rev = m.source.rev;
  const set = (i: number, p: Partial<Ans>) => setAns({ ...ans, [i]: { ...ans[i], ...p, answered: true } });
  const carriedWords = (b: RevBody) => {
    const c = b.carried!;
    if (c.deleted) return "deleted";
    const bits = [c.include === false ? "left out" : roleLabel[c.role ?? ""] ?? c.role, c.material_id ? c.material_id.toUpperCase() : "no material"];
    if (c.make) bits.push(`made: ${c.make.choice === "bought" ? "bought" : c.make.choice_label ?? c.make.choice}${c.make.build === "as_drawn" ? ", as drawn" : ""}`);
    return bits.filter(Boolean).join(" · ");
  };
  const go = async () => {
    setBusy(true); setErr(null);
    try {
      const answers: RevAnswer[] = asked.map((b) => { const a = ans[b.index]; return { index: b.index, include: a.include, role: a.role || null, material_id: a.material || null }; });
      await api.revisionConfirm(uid, { confirmed_by: who, source_upload_id: m.source!.upload_id, match_hash: m.match_hash!, answers, accept_units: m.units?.status !== "same" ? units : false });
      onDone();
    } catch (e) { setErr(parseError(e, "The carried-over answers could not be saved.")); setBusy(false); refetch(); }
  };
  const c = m.counts;
  return (
    <section className="sm-panel rm" aria-labelledby="rm-h" data-testid="remember">
      <h2 id="rm-h">You have made this before</h2>
      <p className="rm-sum" data-testid="remember-summary">
        {summaryParts(c, rev).map((s, i) => <span key={i} className={i === 0 ? "rm-s" : s.endsWith("changed") ? "rm-w" : s.endsWith("new") ? "rm-n" : ""}>{i > 0 ? " · " : ""}{i === 0 ? <b>{s}</b> : s}</span>)}
      </p>
      <p className="muted rm-src" data-testid="remember-source">Compared with revision {rev} ({m.source.filename}, confirmed by {m.source.confirmed_by ?? "someone"}) by body name and shape.
        {m.candidates.length > 1 && <> <label>Compare with <select aria-label="Earlier revision to compare with" value={m.source.upload_id} onChange={(e) => setSrc(Number(e.target.value))} data-testid="remember-pick">
          {m.candidates.map((x) => <option key={x.upload_id} value={x.upload_id}>revision {x.rev}: {x.filename}</option>)}</select></label></>}</p>
      <dl className="sm-facts rm-facts">
        <dt>Units</dt><dd data-testid="remember-units">{m.units?.status === "same" ? <>Same as rev {rev}: <b>millimetres</b> <span className="chip ok">same as rev {rev}</span></>
          : <span className="rm-ask"><span className="chip warn">please check</span> {m.units?.reason}{" "}
            <label className="chk"><input type="checkbox" checked={units} onChange={(e) => setUnits(e.target.checked)} data-testid="remember-units-ok" /> The units are right: {unitWords(1)}</label></span>}</dd>
        <dt>Orientation</dt><dd data-testid="remember-orient">{m.orientation?.status === "same" ? <>{m.orientation.carried?.saved ? `Turned ${m.orientation.carried.saved.steps.join(", ")}` : m.orientation.carried?.apply_orientation ? "Turned to the aircraft axes" : "As in the file"} <span className="chip ok">same as rev {rev}</span></>
          : <span className="rm-ask"><span className="chip warn">asked again</span> {m.orientation?.reason}</span>}</dd>
      </dl>
      <div className="mk-counts rm-filter" role="group" aria-label="Show parts by how they compare" data-testid="remember-filter">
        <button className={"chip " + (only === "all" ? "accent" : "")} aria-pressed={only === "all"} onClick={() => { setOnly("all"); setPage(0); }}>All {all.length}</button>
        {asked.length > 0 && <button className={"chip warn"} aria-pressed={only === "ask"} onClick={() => { setOnly("ask"); setPage(0); }} data-testid="remember-f-ask">To answer {asked.length}</button>}
        {(["same", "changed", "new", "removed"] as RevStatus[]).filter((k) => c[k]).map((k) => (
          <button key={k} className={"chip " + TONE[k]} aria-pressed={only === k} onClick={() => { setOnly(k); setPage(0); }} data-testid={`remember-f-${k}`}>{WORD[k]} {c[k]}</button>))}
      </div>
      <ul className="mk-list rm-list" data-testid="remember-list">
        {shown.map((b) => {
          const a = ans[b.index];
          const rb = b as RevBody;
          return (
            <li key={b.status + b.index} className={`mk-row rm-row rm-${b.status}${a && !a.answered ? " rm-open" : ""}`} data-testid="remember-row" data-label={b.label} data-status={b.status}>
              <div className="mk-name"><b>{b.label} {b.name}</b>
                <small>{b.status === "same" ? carriedWords(rb) : b.status === "removed" ? `In rev ${rev}, not in this file${b.earlier ? ` (was ${b.earlier.deleted ? "deleted" : b.earlier.include === false ? "left out" : roleLabel[b.earlier.role ?? ""] ?? b.earlier.role})` : ""}`
                  : b.status === "changed" ? <>Changed: {rb.diffs.map(diffWords).join(", ")}</> : rb.possible_rename_of ? <>New name. Same shape as <b>{rb.possible_rename_of.name}</b> in rev {rev}: was it renamed?</> : "New in this revision"}</small>
                {rb.carried?.notes?.map((n, i) => <small key={i}>{n}</small>)}</div>
              <span className={"chip " + TONE[b.status]}>{b.status === "same" ? `same as rev ${rev}` : WORD[b.status]}</span>
              {a && <div className="mk-pick rm-pick">
                <label className="chk"><input type="checkbox" checked={a.include} onChange={(e) => set(b.index, { include: e.target.checked })} aria-label={`Use ${b.label} ${b.name}`} data-testid={`rm-use-${b.label}`} /> Use it</label>
                <select aria-label={`Part type of ${b.label} ${b.name}`} value={a.role} onChange={(e) => set(b.index, { role: e.target.value })} data-testid={`rm-role-${b.label}`}>
                  {roles.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select>
                <select aria-label={`Material of ${b.label} ${b.name}`} value={a.material} onChange={(e) => set(b.index, { material: e.target.value })} data-testid={`rm-mat-${b.label}`}>
                  <option value="">no material yet</option>{(rules?.materials ?? []).map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}
                  {a.material && !(rules?.materials ?? []).some((x) => x.id === a.material) && <option value={a.material}>{a.material}</option>}</select>
                {a.answered ? <span className="chip ok" data-testid={`rm-done-${b.label}`}>answered</span>
                  : <button className="sm" onClick={() => set(b.index, {})} data-testid={`rm-ok-${b.label}`}>{rb.earlier ? `Keep as rev ${rev}` : "OK as shown"}</button>}
              </div>}
              {rb.diffs?.length > 0 && <details className="mk-why"><summary>Why?</summary><p>{rb.diffs.map((d) => `${d.what}: ${JSON.stringify(d.source)} → ${JSON.stringify(d.new)} (tolerance ${d.tolerance})`).join("; ")} <code>{rb.rule_id}</code></p></details>}
            </li>);
        })}
      </ul>
      {list.length > PAGE && <nav className="mk-pager" aria-label="Pages of compared parts">
        <button className="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
        <span className="muted">{page * PAGE + 1}-{Math.min(list.length, (page + 1) * PAGE)} of {list.length}</span>
        <button className="sm" disabled={(page + 1) * PAGE >= list.length} onClick={() => setPage(page + 1)}>Next</button></nav>}
      {err && <PlainErrorBox err={err} />}
      <div className="sm-actions">
        <button className="primary sm-go" disabled={!ready} onClick={go} data-testid="remember-confirm">{busy ? "Saving..." : asked.length ? `Confirm all carried over + ${asked.length} answer${asked.length === 1 ? "" : "s"}` : "Confirm all carried over"}</button>
        <button className="sm-link" onClick={onSkip} data-testid="remember-skip">Check every body myself instead</button>
      </div>
      <p className="muted rm-note" data-testid="remember-note">{open > 0 ? <b>Answer the {open} highlighted part{open === 1 ? "" : "s"} first. </b> : null}{!unitsOk ? <b>Check the units first. </b> : null}
        Nothing is used until you press the button. Every carried answer is marked “same as rev {rev}” and recorded with your name. Your file is never changed.
        <small> Rule <code>{m.rule_id}</code> v{m.rule_version} (PLACEHOLDER tolerances).</small></p>
    </section>);
}
