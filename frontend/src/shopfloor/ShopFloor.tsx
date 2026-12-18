import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useMe } from "../auth";
import { requestStepPicture, retainModel, type StepPicture } from "../previews/service";
import { parseError, type PlainError } from "../simple/plain";
import { PlainErrorBox, RULE_NOTE } from "../simple/shared";
import { shopFloorApi, type ShopStep, type UnitTicks } from "../shopFloorApi";
import { byStation, minutes, nextStep, progress, unitProblem, when } from "./words";
import { useViewer } from "../store";
import "./shopfloor.css";

const Scene = lazy(() => import("../components/Scene"));

/** Exploded view of the whole assembly (same 3D model and explode logic as the viewer): drag the slider to pull the parts apart along their
 *  assembly directions, drag the model to turn it. View only: it never changes the design. Not printed. */
function ExplodedView({ glb }: { glb: string }) {
  const explode = useViewer((v) => v.explode); const setExplode = useViewer((v) => v.setExplode); const setAxis = useViewer((v) => v.setExplodeAxis);
  useEffect(() => { setAxis("cad"); return () => { setExplode(0); }; }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <details className="sf-explode sf-noprint" data-testid="sf-explode">
      <summary>Exploded view of the whole assembly</summary>
      <div style={{ height: 420, position: "relative", border: "1px solid var(--line)", margin: "8px 0" }}>
        <Suspense fallback={<p className="muted" role="status" style={{ padding: 16 }}>Loading the 3D model...</p>}><Scene url={glb} classes={{}} /></Suspense>
      </div>
      <label className="sf-small" style={{ display: "flex", gap: 10, alignItems: "center" }}>Pull apart
        <input type="range" min={0} max={1} step={0.01} value={explode} onChange={(e) => setExplode(Number(e.target.value))} aria-label="Explode the assembly" data-testid="sf-explode-slider" style={{ flex: 1 }} />
        <button className="sm" onClick={() => setExplode(0)}>Put together</button>
      </label>
      <p className="sf-small muted">View only. Parts move along their assembly directions; the design is not changed.</p>
    </details>
  );
}

const PX = 480;                         // fixed render size: the same picture on every screen and on paper
const NAME_KEY = "dronecad.shopfloor.name";
const read = (k: string) => { try { return localStorage.getItem(k) ?? ""; } catch { return ""; } };
const write = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } };

/** Shop-floor mode (docs/USER_GUIDE.md, Work instructions > Shop-floor mode): the work-instruction steps of a made design as big picture
 *  steps, in assembly order, with a tick-off checklist for one serial number or batch. Ticks are stored on the server with the typed name
 *  and time (append-only); an untick is recorded too. Nothing here changes the design. Print uses the browser (one step per block). */
export default function ShopFloor() {
  const did = Number(useParams().did);
  const [sp, setSp] = useSearchParams();
  const unit = (sp.get("unit") ?? "").trim();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const signedIn = me?.authenticated && me.user && me.user.source !== "anonymous" ? (me.user.display_name || me.user.username) : "";
  const [name, setName] = useState(() => read(NAME_KEY) || signedIn);
  useEffect(() => { if (!name && signedIn) setName(signedIn); }, [signedIn]); // eslint-disable-line react-hooks/exhaustive-deps
  const [unitDraft, setUnitDraft] = useState(unit);
  useEffect(() => setUnitDraft(unit), [unit]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<PlainError | null>(null);
  const [only, setOnly] = useState<"all" | "todo">("all");

  const sf = useQuery({ queryKey: ["shop-floor", did], queryFn: () => shopFloorApi.get(did), retry: false });
  const tk = useQuery({ queryKey: ["shop-ticks", did, unit], queryFn: () => shopFloorApi.ticks(did, unit), enabled: !!unit && !!sf.data, retry: false });
  const glb = api.designGlbUrl(did);
  useEffect(() => retainModel(glb), [glb]);

  const steps = sf.data?.steps ?? [];
  const state = tk.data?.state;
  const pr = progress(steps, state);
  const nxt = unit ? nextStep(steps, state) : null;
  const groups = useMemo(() => byStation(only === "todo" && state ? steps.filter((s) => !state[s.id]?.done) : steps), [steps, state, only]);

  if (sf.error) return <div className="sf-wrap"><Head did={did} /><PlainErrorBox err={parseError(sf.error, "The shop-floor steps could not be made.")}>
    <button onClick={() => sf.refetch()}>Try again</button><Link className="btn" to={`/designs/${did}`}>Back to the design</Link></PlainErrorBox></div>;
  if (!sf.data) return <div className="sf-wrap"><Head did={did} /><div className="sm-prog" role="status" data-testid="sf-wait"><div className="line">Working out the assembly steps...</div><div className="bar" aria-hidden="true"><i className="run" /></div></div></div>;
  const d = sf.data;
  const uProb = unitProblem(unitDraft);
  const openUnit = () => { if (uProb) return; const u = unitDraft.trim(); const n = new URLSearchParams(sp); n.set("unit", u); setSp(n, { replace: false }); setErr(null); };
  const toggle = async (s: ShopStep) => {
    if (!unit) { setErr({ lead: "Open a checklist first.", code: "SHOP_UNIT_REQUIRED", message: "Type the serial number or batch label of the unit you are building.", hint: "Then press Open checklist." }); return; }
    if (!name.trim()) { setErr({ lead: "Type your name first.", code: "SHOP_NAME_REQUIRED", message: "Every tick records who did the step.", hint: "Fill in 'Your name' above the steps." }); return; }
    setBusy(s.id); setErr(null);
    try {
      const r = await shopFloorApi.tick(did, { unit, step_id: s.id, done: !state?.[s.id]?.done, by: name.trim() });
      write(NAME_KEY, name.trim());
      qc.setQueryData<UnitTicks>(["shop-ticks", did, unit], r);
      qc.invalidateQueries({ queryKey: ["shop-floor", did] });
    } catch (e) { setErr(parseError(e, "The tick was not saved.")); tk.refetch(); }
    setBusy(null);
  };
  const units = d.units;
  return (
    <div className="sf-wrap" data-testid="shop-floor">
      <Head did={did} number={d.design.number} />
      <div className={"sf-state " + (d.design.released ? "ok" : "warn")} data-testid="sf-state">
        {d.design.released ? <><b>Released</b> design v{d.design.number}: build to these steps.</>
          : <><b>Not released</b>{d.design.state !== "READY" ? ` (${d.design.state.replace("_", " ").toLowerCase()})` : ""}: DRAFT steps for pilot builds only until the design is released.</>}
      </div>
      <p className="sm-note sf-note" role="note" data-testid="rule-note">{RULE_NOTE}</p>
      <p className="sf-small muted" data-testid="sf-placeholder">{d.note}{d.placeholder_rules ? " This rule set still has PLACEHOLDER work-instruction values." : ""} Rule set {d.ruleset_id}.</p>
      {d.notes.map((n, i) => <p key={i} className="sf-small muted">{n}</p>)}

      <section className="sf-check" aria-label="Checklist" data-testid="sf-check">
        <label className="sf-field">Your name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="Your name" autoComplete="name" data-testid="sf-name" /></label>
        <label className="sf-field">Serial number or batch
          <input value={unitDraft} onChange={(e) => setUnitDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") openUnit(); }} maxLength={60}
            placeholder="e.g. SN-0001 or BATCH-12A" list="sf-units" data-testid="sf-unit" aria-invalid={!!unitDraft && !!uProb} />
          <datalist id="sf-units">{units.map((u) => <option key={u.unit} value={u.unit} />)}</datalist></label>
        <button className="primary sf-big" onClick={openUnit} disabled={!!uProb || unitDraft.trim() === unit} data-testid="sf-open">Open checklist</button>
        <button className="sf-big" onClick={() => window.print()} data-testid="sf-print">Print steps</button>
        {unitDraft && uProb && <p className="sf-small sf-bad" role="alert">{uProb}</p>}
      </section>

      {unit ? (
        <section className="sf-progress" aria-label="Progress" data-testid="sf-progress">
          <div className="sf-prow"><span className="sf-unit">Unit <b data-testid="sf-unit-label">{unit}</b></span>
            <span className="sf-count" data-testid="sf-count">{tk.data ? pr.label : "Loading the ticks..."}</span></div>
          <div className="sf-bar" role="progressbar" aria-valuemin={0} aria-valuemax={pr.total} aria-valuenow={pr.done} aria-label={pr.label}><i style={{ width: `${pr.pct}%` }} /></div>
          {tk.data && (nxt ? <p className="sf-small">Next: <a href={`#step-${nxt.id}`} data-testid="sf-next">{nxt.seq}. {nxt.title}</a></p> : <p className="sf-small sf-ok" data-testid="sf-all-done">Every step is ticked for {unit}.</p>)}
          {tk.data && tk.data.orphans.length > 0 && <p className="sf-small sf-bad">Ticks of steps that are no longer in the list: {tk.data.orphans.join(", ")}.</p>}
          {tk.error && <PlainErrorBox err={parseError(tk.error, "The ticks could not be read.")}><button onClick={() => tk.refetch()}>Try again</button></PlainErrorBox>}
          <div className="sf-filter" role="group" aria-label="Show steps">
            <button className={"sm " + (only === "all" ? "primary" : "")} aria-pressed={only === "all"} onClick={() => setOnly("all")}>All steps</button>
            <button className={"sm " + (only === "todo" ? "primary" : "")} aria-pressed={only === "todo"} onClick={() => setOnly("todo")} data-testid="sf-only-todo">Still to do</button>
          </div>
        </section>
      ) : (
        <p className="sf-hint" data-testid="sf-no-unit">Type the serial number or batch label and press <b>Open checklist</b> to tick steps. The steps below can be read and printed without one.</p>
      )}
      {units.length > 0 && <details className="sf-units sf-noprint"><summary>Units and batches started ({units.length})</summary><ul>
        {units.map((u) => <li key={u.unit}><button className="sm-link" onClick={() => { const n = new URLSearchParams(sp); n.set("unit", u.unit); setSp(n); }}>{u.unit}</button>: {u.done} of {u.total} done, last by {u.last_by}, {when(u.last_at)}</li>)}
      </ul></details>}
      <ExplodedView glb={glb} />
      {err && <PlainErrorBox err={err} testid="sf-error"><button onClick={() => setErr(null)}>OK</button></PlainErrorBox>}
      {d.safety && d.safety.general.length > 0 && <details className="sf-safety"><summary>Safety for every step <code>{d.safety.rule_id}</code></summary><ul>{d.safety.general.map((g, i) => <li key={i}>{g}</li>)}</ul></details>}

      <div className="sf-print-head" aria-hidden="true">Design v{d.design.number} - {d.design.released ? "RELEASED" : `NOT RELEASED (${d.design.state}): DRAFT`} - {unit ? `Unit ${unit}` : "no unit"} - {d.total} steps - {RULE_NOTE}</div>
      {groups.map((g) => (
        <section key={g.code + g.steps[0].id} className="sf-station" aria-label={`Station ${g.code} ${g.name}`}>
          <h2 className="sf-sth"><span className="chip">{g.code}</span> {g.name}</h2>
          <ol className="sf-steps">
            {g.steps.map((s) => <Step key={s.id} s={s} glb={glb} tick={state?.[s.id]} canTick={!!unit && !!tk.data} busy={busy === s.id} onToggle={() => toggle(s)} />)}
          </ol>
        </section>))}
      {groups.length === 0 && <p className="sf-hint">Nothing left to do for {unit}.</p>}

      {unit && tk.data && tk.data.history.length > 0 && (
        <details className="sf-history" data-testid="sf-history"><summary>Tick history for {unit} ({tk.data.history.length})</summary>
          <p className="sf-small muted">Every tick and untick is kept; nothing is erased.</p>
          <ul>{tk.data.history.map((h) => <li key={h.id}><b>{h.done ? "Ticked" : "Unticked"}</b> {h.step_id} by {h.by}{h.account && h.account !== h.by ? ` (signed in as ${h.account})` : ""}, {when(h.at)}{h.note ? `: ${h.note}` : ""}{h.stale ? " (earlier version of the steps)" : ""}</li>)}</ul>
        </details>)}
      <p className="sf-small muted">{d.disclaimer}</p>
    </div>);
}

function Head({ did, number }: { did: number; number?: number }) {
  return (
    <div className="sf-head">
      <p className="sf-noprint"><Link to={`/designs/${did}`} data-testid="sf-back">&larr; Back to the design</Link></p>
      <div className="eyebrow">Shop floor</div>
      <h1>Assembly steps{number ? ` - design v${number}` : ""}</h1>
    </div>);
}

function Step({ s, glb, tick, canTick, busy, onToggle }: { s: ShopStep; glb: string; tick: UnitTicks["state"][string] | undefined; canTick: boolean; busy: boolean; onToggle: () => void }) {
  const done = !!tick?.done;
  return (
    <li id={`step-${s.id}`} className={"sf-step" + (done ? " done" : "")} data-testid="sf-step" data-step={s.id} data-done={done ? "1" : "0"}>
      <div className="sf-stephead">
        <span className="sf-no" aria-hidden="true">{s.seq}</span>
        <div className="sf-title"><h3>{s.title}</h3><span className="sf-small muted"><code>{s.id}</code>{minutes(s.time_s) ? ` · ${minutes(s.time_s)}` : ""}{s.fixture_id ? ` · fixture ${s.fixture_id}` : ""}{s.mirror ? " · mirror image (port side)" : ""}</span></div>
        <button className={"sf-tick" + (done ? " on" : "")} onClick={onToggle} disabled={!canTick || busy} aria-pressed={done} data-testid={`sf-tick-${s.id}`}
          title={canTick ? (done ? "Untick (recorded)" : "Tick this step as done") : "Open a checklist (serial or batch) to tick steps"}>
          <span className="box" aria-hidden="true">{done ? "✓" : ""}</span>{busy ? "Saving..." : done ? "Done" : "Tick done"}</button>
      </div>
      {tick && <p className={"sf-small sf-who" + (tick.done ? " sf-ok" : "")} data-testid="sf-who">{tick.done ? "Done" : "Unticked"} by <b>{tick.by}</b>, {when(tick.at)}{tick.note ? `: ${tick.note}` : ""}{tick.stale ? " - ticked against an earlier version of the steps, check again" : ""}</p>}
      <div className="sf-body">
        <Picture glb={glb} highlight={s.highlight} title={s.title} />
        <div className="sf-text">
          {s.parts.length > 0 && <div className="sf-blk"><h4>Parts</h4><ul className="sf-parts">{s.parts.map((p) => <li key={p.part_no}><b className="sf-qty">{p.qty} x</b> {p.label} <code>{p.part_no}</code></li>)}</ul></div>}
          {s.instructions.length > 0 && <div className="sf-blk"><h4>Do</h4><ol className="sf-do">{s.instructions.map((t, i) => <li key={i}>{t}</li>)}</ol></div>}
          {(s.tools.length > 0 || s.consumables.length > 0) && <div className="sf-blk"><h4>Tools and consumables</h4><ul>{[...s.tools, ...s.consumables].map((t, i) => <li key={i}>{t}</li>)}</ul></div>}
          {s.torque.length > 0 && <div className="sf-blk"><h4>Torque</h4><ul>{s.torque.map((t) => <li key={t.part_no} className={t.missing ? "sf-bad" : ""}>{t.label}: {t.missing ? "NOT DEFINED - STOP, ask engineering" : `${t.torque_n_m} N m ± ${t.tolerance_pct} %`}{t.tool ? `, ${t.tool}` : ""}{t.rule_id ? <> <code>{t.rule_id}</code></> : null}</li>)}</ul></div>}
          {s.checks.length > 0 && <div className="sf-blk sf-checks"><h4>Check</h4><ul>{s.checks.map((c, i) => <li key={i}>{c}</li>)}</ul></div>}
          {s.ppe.length > 0 && <div className="sf-blk"><h4>Protection</h4><ul>{s.ppe.map((c, i) => <li key={i}>{c}</li>)}</ul></div>}
          <details className="sf-why" data-testid="sf-why"><summary>Why?</summary><p>{s.why}</p><p>{s.rule_ids.map((r) => <code key={r}>{r}</code>)}</p></details>
          <p className="sf-print-rules">Rules: {s.rule_ids.join(", ")}</p>
        </div>
      </div>
    </li>);
}

function Picture({ glb, highlight, title }: { glb: string; highlight: string[]; title: string }) {
  const [res, setRes] = useState<StepPicture | null>(null);
  const [near, setNear] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const key = highlight.join(",");
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") { setNear(true); return; }
    const io = new IntersectionObserver((es) => setNear(es.some((e) => e.isIntersecting)), { rootMargin: "400px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  useEffect(() => {
    const h = requestStepPicture({ url: glb, highlight, px: PX, priority: near ? 2 : 0 });     // every picture is drawn (printing needs them all); visible first
    let live = true;
    h.promise.then((r) => { if (live) setRes(r); }).catch(() => undefined);
    return () => { live = false; h.cancel(); };
  }, [glb, key, near]); // eslint-disable-line react-hooks/exhaustive-deps
  const none = res?.ok && highlight.length > 0 && res.found.length === 0;
  return (
    <div ref={ref} className="sf-pic" data-testid="sf-pic" data-state={!res ? "loading" : res.ok ? "ok" : "fail"}>
      {res?.ok ? <img src={res.src} alt={`Assembly with the parts of this step highlighted: ${title}`} width={PX} height={PX} />
        : res ? <p className="sf-small">{res.reason}</p> : <p className="sf-small muted">Drawing the picture...</p>}
      {res?.ok && <p className="sf-cap">{highlight.length === 0 ? "Whole assembly." : none ? "These parts are not in the 3D model (bought or standard parts): whole assembly shown." : "Parts of this step in gold."}
        {res.missing.length > 0 && !none ? ` Not modelled: ${res.missing.length}.` : ""}</p>}
    </div>);
}
