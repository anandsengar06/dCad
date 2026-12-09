import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fmtTime } from "../auth";
import { rvApi, splitReason, type EditIn, type RvChange, type RvError, type RvIssue, type RvPreview, type RvValue, type RvYou } from "../ruleValuesApi";
import "./ruleValues.css";

/** Fill in real rule values (lazily loaded page). One person enters every value WITH its source; the server validates it like
 *  the rule loader and writes the rule file on Apply. Nothing is pre-filled or suggested. */

const key = (v: { rule_id: string; field: string }) => `${v.rule_id}|${v.field}`;
const shown = (v: number | string) => (v === "PLACEHOLDER" ? "not set (PLACEHOLDER)" : String(v));
const PAGE = 25;
const NAME_KEY = "dronecad.rv.name";
const loadName = () => { try { return localStorage.getItem(NAME_KEY) ?? ""; } catch { return ""; } };
const saveName = (n: string) => { try { localStorage.setItem(NAME_KEY, n); } catch { /* storage blocked: the name is just not remembered */ } };

function ErrBox({ e, testid = "rv-error" }: { e: RvError | { code: string; message: string; hint: string; issues?: RvIssue[] }; testid?: string }) {
  return (
    <div className="rv-err" role="alert" data-testid={testid}>
      {e.code && <div className="code" data-testid="rv-err-code">{e.code}</div>}
      <div>{e.message}</div>
      {e.hint && <div className="muted"><b>How to fix it:</b> {e.hint}</div>}
      {e.issues && e.issues.length > 0 && <IssueList issues={e.issues} />}
    </div>
  );
}

function IssueList({ issues }: { issues: RvIssue[] }) {
  return (
    <ul className="rv-issues" data-testid="rv-issues">
      {issues.map((i, n) => <li key={n} className={i.severity === "WARNING" ? "warn" : "bad"}>
        <span className="code">{i.code}</span> {i.message}{i.hint && <div className="muted">How to fix it: {i.hint}</div>}</li>)}
    </ul>
  );
}

function Progress({ done, total, label }: { done: number; total: number; label: string }) {
  const pct = total ? Math.round((100 * done) / total) : 100;
  return (
    <div className="rv-prog" aria-label={label}>
      <div className="rv-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}><i style={{ width: `${pct}%` }} /></div>
      <span className="muted">{label}</span>
    </div>
  );
}

export default function RuleValues() {
  const [sp, setSp] = useSearchParams();
  const ov = useQuery({ queryKey: ["rule-values"], queryFn: rvApi.overview });
  const files = ov.data?.files ?? [];
  const firstOpen = files.find((f) => f.status !== "RELEASED")?.file ?? files[0]?.file;
  const file = sp.get("file") ?? firstOpen ?? "";
  const pick = (f: string) => setSp((p) => { const n = new URLSearchParams(p); n.set("file", f); return n; }, { replace: false });
  const t = ov.data?.totals;
  const [name, setName] = useState(loadName);
  const you = ov.data?.you;
  return (
    <div className="rv" data-testid="rule-values">
      <div className="pagehead"><div><div className="eyebrow">Company rules</div><h1>Fill in real rule values</h1>
        <p>Every rule file ships with PLACEHOLDER example values. Replace each one with your real value and where it comes from, check it, and apply it. When every value of a file is confirmed, release the file.</p></div>
        {t && <div className="row" style={{ gap: 6 }}>
          <span className="chip" data-testid="rv-total">{t.confirmed} of {t.values} values confirmed</span>
          <span className={"chip " + (t.released === t.files ? "ok" : "warn")}>{t.released} of {t.files} files released</span>
        </div>}
      </div>
      <div className="alert warn" data-testid="rv-disclaimer">{ov.data?.disclaimer ?? "Rule-checked only: not a structural analysis and not an airworthiness certification."}</div>
      {ov.error && <ErrBox e={ov.error as unknown as RvError} />}
      <ol className="rv-steps" aria-label="How it works">
        <li><b>1</b> Type the real value and its source</li><li><b>2</b> Preview: checked like the rule loader</li>
        <li><b>3</b> Apply: the rule file is written</li><li><b>4</b> All confirmed: release the file</li>
      </ol>
      {you && (you.name_field
        ? <label className="field rv-name" data-testid="rv-name">Your name (optional, stored with each value you apply)
            <input value={name} maxLength={100} autoComplete="name" onChange={(e) => { setName(e.target.value); saveName(e.target.value); }} placeholder={you.recorded_as} data-testid="rv-name-input" /></label>
        : <p className="muted" data-testid="rv-name">Values you apply are recorded as <b>{you.recorded_as}</b>.</p>)}
      {ov.data && <div className="rv-layout">
        <nav className="rv-files card" aria-label="Rule files">
          <label className="field rv-filepick">Rule file
            <select value={file} onChange={(e) => pick(e.target.value)} data-testid="rv-file-select">
              {files.map((f) => <option key={f.file} value={f.file}>{f.file} ({f.confirmed}/{f.total}){f.status === "RELEASED" ? " released" : ""}</option>)}
            </select></label>
          <ul className="rv-filelist">
            {files.map((f) => <li key={f.file}><button className={"rv-fbtn" + (f.file === file ? " on" : "")} aria-current={f.file === file} onClick={() => pick(f.file)} data-testid={`rv-file-${f.file}`}>
              <span className="name">{f.file.replace(/\.yaml$/, "")}</span>
              <span className={"chip " + (f.status === "RELEASED" ? "ok" : "warn")}>{f.status === "RELEASED" ? "released" : "placeholder"}</span>
              <Progress done={f.confirmed} total={f.total} label={`${f.confirmed} of ${f.total}`} />
            </button></li>)}
          </ul>
        </nav>
        {file && you && <FilePanel key={file} file={file} you={you} name={you.name_field ? name.trim() : ""} />}
      </div>}
    </div>
  );
}

function FilePanel({ file, you, name }: { file: string; you: RvYou; name: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["rule-values", file], queryFn: () => rvApi.file(file) });
  const [draft, setDraft] = useState<Record<string, { value: string; source: string }>>({});
  const [onlyOpen, setOnlyOpen] = useState(true);
  const [find, setFind] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [preview, setPreview] = useState<{ sig: string; r: RvPreview } | null>(null);
  const [reason, setReason] = useState("");
  const [relReason, setRelReason] = useState("");
  const [done, setDone] = useState<RvChange | null>(null);
  const refresh = () => { qc.invalidateQueries({ queryKey: ["rule-values"] }); qc.invalidateQueries({ queryKey: ["rules"] }); };
  const current = useMemo(() => new Map((q.data?.values ?? []).map((v) => [key(v), String(v.value)])), [q.data]);

  const edits: EditIn[] = useMemo(() => Object.entries(draft).filter(([, d]) => d.value.trim() !== "" || d.source.trim() !== "")
    .map(([k, d]) => { const [rule_id, field] = k.split("|"); return { rule_id, field, value: d.value.trim(), source: d.source.trim(), expected: current.get(k) }; }), [draft, current]);
  const sig = JSON.stringify(edits);
  const pv = useMutation({ mutationFn: () => rvApi.preview(file, edits, name), onSuccess: (r) => setPreview({ sig, r }) });
  const ap = useMutation({ mutationFn: () => rvApi.apply(file, edits, reason, name), onSuccess: (c) => { setDone(c); setDraft({}); setPreview(null); setReason(""); refresh(); } });
  const rel = useMutation({ mutationFn: () => rvApi.release(file, relReason, name), onSuccess: (c) => { setDone(c); setRelReason(""); refresh(); } });

  const d = q.data;
  const groups = useMemo(() => {
    if (!d) return [] as { rule_id: string; version: number; description: string; used: number; values: RvValue[] }[];
    const f = find.trim().toLowerCase();
    const out: { rule_id: string; version: number; description: string; used: number; values: RvValue[] }[] = [];
    for (const v of d.values) {
      if (onlyOpen && v.confirmed && !draft[key(v)]) continue;
      if (f && !`${v.rule_id} ${v.field} ${v.rule_description}`.toLowerCase().includes(f)) continue;
      let g = out[out.length - 1];
      if (!g || g.rule_id !== v.rule_id) { g = { rule_id: v.rule_id, version: v.rule_version, description: v.rule_description, used: v.used_by_designs, values: [] }; out.push(g); }
      g.values.push(v);
    }
    return out;
  }, [d, onlyOpen, find, draft]);
  if (q.error) return <ErrBox e={q.error as unknown as RvError} />;
  if (!d) return <p className="muted">Loading {file}...</p>;
  const history = d.changes;
  const set = (v: RvValue, part: "value" | "source", x: string) => setDraft((o) => ({ ...o, [key(v)]: { ...(o[key(v)] ?? { value: "", source: "" }), [part]: x } }));
  const fresh = preview && preview.sig === sig ? preview.r : null;
  const shownRules = groups.slice(0, limit);
  const ra = d.release;
  return (
    <section className="rv-panel" aria-label={`Values of ${file}`} data-testid="rv-panel">
      <div className="card">
        <div className="row between">
          <div><h2 style={{ marginBottom: 2 }}>{file}</h2><div className="muted">{d.description}</div></div>
          <div className="row" style={{ gap: 6 }}><span className={"chip " + (d.status === "RELEASED" ? "ok" : "warn")} data-testid="rv-file-status">{d.status}</span><span className="chip">version {d.file_version}</span></div>
        </div>
        <div className="rv-headline" data-testid="rv-progress"><b>{file.replace(/\.yaml$/, "")}: {d.confirmed} of {d.total} values confirmed</b>
          {d.placeholders_left > 0 && <span className="muted"> - {d.placeholders_left} have no value at all yet (PLACEHOLDER)</span>}</div>
        <Progress done={d.confirmed} total={d.total} label={`${Math.round((100 * d.confirmed) / Math.max(1, d.total))}% confirmed`} />
        <div className="rv-release" data-testid="rv-release">
          {d.status === "RELEASED" ? <span className="muted">This file is RELEASED. Value changes are still checked, need a source and are recorded.</span> : ra.allowed ? <>
            <label className="field" style={{ flex: "1 1 240px" }}>Note (optional, kept in the history)<input value={relReason} onChange={(e) => setRelReason(e.target.value)} data-testid="rv-release-note" /></label>
            <button className="primary" onClick={() => rel.mutate()} disabled={rel.isPending} data-testid="rv-release-btn">Release this file</button></>
            : <span className="muted" data-testid="rv-release-why"><b>Release this file:</b> not yet. {splitReason(ra.reason).message}</span>}
        </div>
        {rel.error && <ErrBox e={rel.error as unknown as RvError} />}
      </div>

      {done && <div className="alert ok" role="status" data-testid="rv-applied"><b>{done.change_id} applied.</b> {done.kind === "release" ? `${done.file} is now RELEASED` : `${done.edits.length} value${done.edits.length === 1 ? "" : "s"} written to ${done.file}`}: file version {done.applied_file_version}, rule set {done.applied_ruleset_id}. Recorded as {done.author}.</div>}

      <div className="card">
        <div className="row between rv-filter">
          <h2 style={{ margin: 0 }}>Values</h2>
          <div className="row" style={{ gap: 12 }}>
            <input type="search" placeholder="Find rule or field" value={find} onChange={(e) => { setFind(e.target.value); setLimit(PAGE); }} aria-label="Find rule or field" />
            <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} data-testid="rv-only-open" /> Only values not confirmed</label>
          </div>
        </div>
        <p className="muted" style={{ fontSize: 12 }}>Type only values you can back with a source: the datasheet, test report, drawing or calculation, with its revision or date. DroneCAD never fills these in for you. Leave a row empty to keep its value as it is.</p>
        {groups.length === 0 && <p className="muted">{onlyOpen ? "Every value of this file is confirmed." : "No value matches."}</p>}
        {shownRules.map((g) => (
          <div className="rv-rule" key={g.rule_id} data-testid={`rv-rule-${g.rule_id}`}>
            <div className="rv-rulehead"><code>{g.rule_id}</code> <span className="muted">v{g.version}</span>
              {g.used > 0 ? <span className="chip">used by {g.used} stored design{g.used === 1 ? "" : "s"}</span> : <span className="muted rv-used">not cited by a stored design yet</span>}
              <div className="rv-desc">{g.description}</div></div>
            {g.values.map((v) => {
              const k = key(v); const dr = draft[k];
              return (
                <div className={"rv-row" + (v.confirmed ? " ok" : "") + (dr ? " edited" : "")} key={k} data-testid={`rv-row-${v.rule_id}-${v.field}`}>
                  <div className="rv-cur">
                    <div className="mono rv-field">{v.field}</div>
                    <div><span className="muted">Now:</span> <b className={v.placeholder ? "rv-ph" : ""}>{shown(v.value)}</b> <span className="rv-unit">{v.unit}</span></div>
                    {v.confirmed ? <div className="rv-conf ok" data-testid="rv-confirmed">Confirmed by {v.confirmed.entered_by}, {fmtTime(v.confirmed.entered_at)} ({v.confirmed.change_id}). Source: {v.confirmed.source}</div>
                      : v.confirmation_outdated ? <div className="rv-conf warn">Confirmed value {v.confirmation_outdated.value} no longer matches the file (edited by hand): confirm it again.</div>
                      : <div className="rv-conf">Not confirmed</div>}
                  </div>
                  <div className="rv-inputs">
                    <label className="field">Real value
                      <span className="rv-val"><input inputMode="decimal" autoComplete="off" value={dr?.value ?? ""} onChange={(e) => set(v, "value", e.target.value)} aria-label={`Real value for ${v.rule_id} ${v.field} in ${v.unit}`} data-testid="rv-input-value" />
                        <span className="rv-unit">{v.unit}</span></span></label>
                    <label className="field">Source / justification
                      <input autoComplete="off" value={dr?.source ?? ""} onChange={(e) => set(v, "source", e.target.value)} placeholder="Datasheet, report or calculation, with revision" aria-label={`Source for ${v.rule_id} ${v.field}`} data-testid="rv-input-source" /></label>
                  </div>
                </div>);
            })}
          </div>))}
        {groups.length > limit && <button onClick={() => setLimit(limit + PAGE)} data-testid="rv-more">Show {Math.min(PAGE, groups.length - limit)} more rules ({groups.length - limit} left)</button>}
      </div>

      <div className="card rv-submit" data-testid="rv-submit-card">
        <h2>Check and apply</h2>
        {edits.length === 0 ? <p className="muted" style={{ marginBottom: 0 }}>Enter at least one value and its source above.</p> : <>
          <p className="muted">{edits.length} value{edits.length === 1 ? "" : "s"} entered. Preview checks them exactly like the rule loader (schema, rule model, cross-file checks) and shows which stored designs they touch.</p>
          <div className="row"><button onClick={() => pv.mutate()} disabled={pv.isPending} data-testid="rv-preview">{pv.isPending ? "Checking..." : "Preview impact"}</button>
            {preview && preview.sig !== sig && <span className="muted">The values changed since the last preview: preview again.</span>}</div>
          {pv.error && <ErrBox e={pv.error as unknown as RvError} />}
          {fresh && <PreviewView r={fresh} />}
          {fresh?.valid && <>
            <label className="field" style={{ marginTop: 12 }}>Reason for this change (optional, kept in the history)
              <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="rv-reason" /></label>
            <div className="row" style={{ marginTop: 10 }}>
              <button className="primary" onClick={() => ap.mutate()} disabled={ap.isPending} data-testid="rv-apply">{ap.isPending ? "Writing..." : `Apply ${edits.length} value${edits.length === 1 ? "" : "s"}`}</button>
              <span className="muted">Writes {file} now, recorded as {name || you.recorded_as}.</span>
            </div></>}
          {ap.error && <ErrBox e={ap.error as unknown as RvError} testid="rv-apply-error" />}
        </>}
      </div>

      {history.length > 0 && <details className="card rv-history"><summary>History of {file} ({history.length})</summary>
        {history.map((c) => <ChangeCard key={c.id} c={c} />)}</details>}
    </section>
  );
}

function PreviewView({ r }: { r: RvPreview }) {
  const imp = r.affected_parts;
  return (
    <div className={"rv-preview " + (r.valid ? "ok" : "bad")} data-testid="rv-preview-result">
      {r.valid ? <div className="alert ok"><b>Valid.</b> The rule files would load with these values.</div>
        : <ErrBox e={{ code: "RULE_VALUES_INVALID", message: "These values cannot be used: the rule set would not load. Nothing is stored.", hint: "Correct the values listed below and preview again.", issues: r.issues }} testid="rv-preview-error" />}
      {r.valid && r.issues.length > 0 && <IssueList issues={r.issues} />}
      {r.edits.length > 0 && <ul className="rv-changes">{r.edits.map((e) => <li key={key(e)}><code>{e.rule_id}</code> <span className="mono">{e.field}</span>: {shown(e.old)} {"->"} <b>{e.new}</b> {e.unit} <span className="muted">(source: {e.source})</span></li>)}</ul>}
      {imp && <p className="muted" data-testid="rv-impact">Stored designs checked: {imp.designs_checked}. Affected: {imp.designs_affected.length === 0 ? "none" :
        imp.designs_affected.map((x) => <Link key={x.design_id} to={`/designs/${x.design_id}`} style={{ marginRight: 6 }}>design {x.design_id} v{x.number}</Link>)}. {imp.note}</p>}
      {r.valid && <p className="muted" style={{ fontSize: 12 }}>Rule set now {r.base_ruleset_id}; after Apply it gets a new id (about {r.candidate_ruleset_id}). New designs record the new id; existing designs keep the set they were built with.</p>}
    </div>
  );
}

function ChangeCard({ c }: { c: RvChange }) {
  return (
    <div className="rv-change" data-testid={`rv-change-${c.change_id}`}>
      <div className="row between"><div><b>{c.change_id}</b> {c.kind === "release" ? <>released <code>{c.file}</code></> : <>{c.edits.length} value{c.edits.length === 1 ? "" : "s"} in <code>{c.file}</code></>}
        <div className="muted">by {c.author}, {fmtTime(c.created_at)}</div></div>
        <span className="chip ok">{c.status}</span></div>
      {c.reason && <p className="muted" style={{ margin: "4px 0" }}>Reason: {c.reason}</p>}
      {c.kind === "values" && <ul className="rv-changes">{c.edits.map((e) => <li key={key(e)}><code>{e.rule_id}</code> <span className="mono">{e.field}</span>: {shown(e.old)} {"->"} <b>{e.new}</b> {e.unit}<div className="muted">Source: {e.source}</div></li>)}</ul>}
      {c.applied_ruleset_id && <p className="muted" style={{ fontSize: 12 }}>Written as file version {c.applied_file_version}, rule set {c.applied_ruleset_id}.</p>}
    </div>
  );
}
