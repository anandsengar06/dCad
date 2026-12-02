import { Fragment, useEffect, useMemo, useState } from "react";
import ProgressBanner from "./ProgressBanner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { QChar, QClass, QStack, QTarget, qualityApi } from "../qualityApi";
import HelpLink from "./HelpLink";

const n = (v: number | null | undefined, d = 3) => (v == null ? "-" : Number(v.toFixed(d)).toString());
const CLS: Record<QClass, string> = { critical: "bad", major: "warn", minor: "" };
const STATUS: Record<string, string> = { PASS: "ok", WARN: "warn", FAIL: "bad", NOT_APPLICABLE: "" };
const LIMIT = 300;

/** Limits, worst-case and RSS ranges of one stack on a shared mm scale (no chart library). */
function StackBar({ s }: { s: QStack }) {
  const vals = [s.lower_limit, s.upper_limit, s.wc_min, s.wc_max].filter((v): v is number => v != null);
  if (!vals.length) return null;
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo) * 0.08 || 0.1;
  const x = (v: number) => `${((v - (lo - pad)) / (hi - lo + 2 * pad)) * 100}%`;
  const w = (a: number, b: number) => `${Math.max(((b - a) / (hi - lo + 2 * pad)) * 100, 0.6)}%`;
  return (
    <div style={{ position: "relative", height: 26, background: "var(--soft)", borderRadius: 6, minWidth: 200 }} aria-label="stack ranges">
      {s.lower_limit != null && <span title={`lower limit ${s.lower_limit}`} style={{ position: "absolute", left: x(s.lower_limit), top: 0, bottom: 0, width: 2, background: "var(--bad)" }} />}
      {s.upper_limit != null && <span title={`upper limit ${s.upper_limit}`} style={{ position: "absolute", left: x(s.upper_limit), top: 0, bottom: 0, width: 2, background: "var(--bad)" }} />}
      {s.wc_min != null && s.wc_max != null && <span title={`worst case ${s.wc_min} .. ${s.wc_max}`} style={{ position: "absolute", left: x(s.wc_min), width: w(s.wc_min, s.wc_max), top: 4, height: 7, borderRadius: 4, background: "var(--warn)", opacity: 0.7 }} />}
      {s.rss_min != null && s.rss_max != null && <span title={`RSS ${s.rss_min} .. ${s.rss_max}`} style={{ position: "absolute", left: x(s.rss_min), width: w(s.rss_min, s.rss_max), top: 14, height: 7, borderRadius: 4, background: "var(--ok)" }} />}
      {s.nominal != null && <span title={`nominal ${s.nominal}`} style={{ position: "absolute", left: x(s.nominal), top: 2, bottom: 2, width: 2, background: "var(--ink)" }} />}
    </div>
  );
}

function StacksCard({ stacks }: { stacks: QStack[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const live = stacks.filter((s) => s.status !== "NOT_APPLICABLE");
  const na = stacks.filter((s) => s.status === "NOT_APPLICABLE");
  return (
    <div className="card" style={{ padding: 4 }} data-testid="quality-stacks">
      <h2 style={{ padding: "12px 12px 0" }}>Tolerance stack-ups</h2>
      <p className="muted" style={{ padding: "0 12px" }}>Worst case = sum of tolerances; RSS = root of the sum of squares. Bar: red = functional limits, amber = worst case, green = RSS, tick = nominal. Click a row for the contributors.</p>
      <table><thead><tr><th>Interface</th><th>Status</th><th className="num">Nominal</th><th className="num">Worst case</th><th className="num">RSS</th><th className="num">Limits</th><th className="num">Margin WC (low / high)</th><th>Ranges</th><th>Dominant</th></tr></thead><tbody>
        {live.map((s, i) => (
          <Fragment key={s.id + i}>
            <tr onClick={() => setOpen(open === s.id + i ? null : s.id + i)} style={{ cursor: "pointer" }}>
              <td><b>{s.name}</b><div className="muted"><code>{s.rule_id}</code>{s.instances.length > 1 && ` · ${s.instances.length} identical instances`}</div></td>
              <td><span className={"chip " + STATUS[s.status]}>{s.status}</span></td>
              <td className="num">{n(s.nominal)}</td><td className="num">{n(s.wc_min)} – {n(s.wc_max)}</td><td className="num">{n(s.rss_min)} – {n(s.rss_max)}</td>
              <td className="num">{n(s.lower_limit)} – {n(s.upper_limit)}</td>
              <td className="num" style={{ color: (s.wc_margin_low ?? 0) < 0 || (s.wc_margin_high ?? 0) < 0 ? "var(--bad)" : undefined }}>{n(s.wc_margin_low)} / {n(s.wc_margin_high)}</td>
              <td style={{ width: 220 }}><StackBar s={s} /></td>
              <td className="muted">{(s.dominant ?? []).join(", ")}</td>
            </tr>
            {open === s.id + i && <tr><td colSpan={9} style={{ background: "var(--softer)" }}>
              {s.suggested_fix && <div className="alert warn">Fix: {s.suggested_fix}</div>}
              <table><thead><tr><th>Contributor</th><th>Characteristic</th><th className="num">Nominal</th><th className="num">± T</th><th className="num">Sensitivity</th><th>Share of RSS</th></tr></thead><tbody>
                {s.contributors.map((c, k) => <tr key={k}><td>{c.label}{c.one_sided && <span className="muted"> (one-sided)</span>}</td><td className="mono">{c.characteristic ?? "assumed"}</td>
                  <td className="num">{n(c.nominal)}</td><td className="num">{n(c.tol, 4)}</td><td className="num">{c.sensitivity}</td>
                  <td><div style={{ display: "flex", alignItems: "center", gap: 8 }}><div style={{ width: 120, height: 8, background: "var(--soft)", borderRadius: 99 }}>
                    <div style={{ width: `${c.share_rss_pct}%`, height: 8, borderRadius: 99, background: "var(--accent)" }} /></div><span className="mono" style={{ fontSize: 12 }}>{c.share_rss_pct}%</span></div></td></tr>)}
              </tbody></table>
              <div className="muted">Rules: {s.rule_ids.map((r) => <code key={r} style={{ marginRight: 4 }}>{r}</code>)}</div>
            </td></tr>}
          </Fragment>))}
        {live.length === 0 && <tr><td colSpan={9} className="muted">No modelled interfaces (stacks need generated features: pins, sockets, hinges, hatches).</td></tr>}
      </tbody></table>
      {na.length > 0 && <p className="muted" style={{ padding: "0 12px" }}>Not in this model: {na.map((s) => s.id.replace(/_/g, " ")).join(", ")}.</p>}
    </div>
  );
}

export default function QualityTab({ t, id }: { t: QTarget; id: number }) {
  const qc = useQueryClient();
  const [vol, setVol] = useState("");
  const [cls, setCls] = useState<"all" | QClass>("all");
  const [search, setSearch] = useState("");
  const [who, setWho] = useState("");
  const [note, setNote] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [overrides, setOverrides] = useState<Record<string, QClass>>({});
  const vpm = vol.trim() === "" ? undefined : Number(vol);
  const { data, error, isFetching } = useQuery({ queryKey: ["quality", t, id, vpm], queryFn: () => qualityApi.plan(t, id, vpm), placeholderData: (p) => p, retry: false });
  useEffect(() => {
    if (!data) return;
    if (vol === "") setVol(String(data.volume.aircraft_per_month));
    if (data.choices) { setOverrides((o) => (Object.keys(o).length ? o : { ...(data.choices!.class_overrides ?? {}) })); setAccepted(!!data.choices.accepted); }
  }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => qualityApi.save(t, id, { volume_per_month: data!.volume.aircraft_per_month, class_overrides: overrides, accepted, note, updated_by: who.trim() || "web" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["quality", t, id] }),
  });
  const rows = useMemo(() => (data?.characteristics ?? []).filter((c) => (cls === "all" || c.classification === cls) &&
    (!search || `${c.id} ${c.part_no} ${c.name} ${c.kind} ${c.checkpoint ?? ""}`.toLowerCase().includes(search.toLowerCase()))), [data, cls, search]);
  if (error && !data) return <div className="alert bad" role="alert">{(error as Error).message}</div>;
  if (!data) return <><p className="muted">Deriving characteristics and stacks from the production plan...</p><ProgressBanner t={t} id={id} analysis="quality" active={isFetching} /></>;
  const s = data.summary;
  const ex = (f: Parameters<typeof qualityApi.exportUrl>[3]) => qualityApi.exportUrl(t, id, data.volume.aircraft_per_month, f);
  const ch = data.choices;
  const pending = Object.keys(overrides).length;
  const row = (c: QChar) => {
    const g = c.gauge;
    return (
      <tr key={c.id}>
        <td className="mono">{c.id}</td>
        <td className="mono" style={{ fontSize: 12 }}>{c.part_no}</td>
        <td>{c.name}{c.notes.length > 0 && <div className="muted" style={{ fontSize: 12 }}>{c.notes[c.notes.length - 1]}</div>}</td>
        <td><select aria-label={`Class of ${c.id}`} value={overrides[c.key] ?? c.classification} onChange={(e) => setOverrides({ ...overrides, [c.key]: e.target.value as QClass })}
          className={"chip " + CLS[overrides[c.key] ?? c.classification]}>
          <option value="critical">critical</option><option value="major">major</option><option value="minor">minor</option></select></td>
        <td className="num">{n(c.nominal)}</td>
        <td className="num">{c.lower == null ? <span className="chip warn">no tol.</span> : `${n(c.lower)} – ${n(c.upper)}`} <span className="muted">{c.unit}</span></td>
        <td>{g.gauge ? <><span className="mono">{g.gauge}</span> <span className={"chip " + (g.rule === "10:1" ? "ok" : "warn")}>{g.rule}</span></> : <span className="chip bad">no gauge</span>}</td>
        <td className="mono" style={{ fontSize: 12 }}>{c.checkpoint}</td>
        <td><code style={{ fontSize: 11 }}>{c.classification_rule_id ?? "no rule"}</code>{c.capability === "needs_secondary_operation" && <div><span className="chip warn" title={c.tolerance_source}>secondary op</span></div>}</td>
      </tr>
    );
  };
  return (
    <div data-testid="quality-tab">
      <ProgressBanner t={t} id={id} analysis="quality" active={isFetching} />
      <HelpLink to="quality-plan" label="Quality plan" />
      <div className="alert warn">{data.disclaimer}</div>
      {data.notes.map((x, i) => <div key={i} className="alert">{x}</div>)}
      <div className="card">
        <div className="row">
          <label>Aircraft per month <input aria-label="Aircraft per month" type="number" min={1} value={vol} onChange={(e) => setVol(e.target.value)} style={{ width: 110 }} /></label>
          {data.sampling_by_volume.map((r) => <button key={r.aircraft_per_month} className={"sm " + (data.volume.aircraft_per_month === r.aircraft_per_month ? "primary" : "")} onClick={() => setVol(String(r.aircraft_per_month))}>{r.aircraft_per_month.toLocaleString()}/mo</button>)}
          {isFetching && <span className="muted">updating...</span>}
          <span className="spacer" />
          <a className="btn sm" href={ex("md")}>inspection_plan.md</a>
          <a className="btn sm" href={ex("csv")}>control_plan.csv</a>
          <a className="btn sm" href={ex("characteristics_csv")}>characteristics.csv</a>
          <a className="btn sm accent" href={ex("fai_html")} target="_blank" rel="noreferrer">FAI form (print)</a>
          <a className="btn sm" href={ex("fai_md")}>fai_form.md</a>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <input aria-label="Saved by" placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 150 }} />
          <input aria-label="Note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ width: 220 }} />
          <label><input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} /> plan accepted for production</label>
          <button className="accent" disabled={save.isPending} onClick={() => save.mutate()}>Save choices{pending ? ` (${pending} class change${pending > 1 ? "s" : ""})` : ""}</button>
          <span className="muted">{ch ? `stored: ${ch.volume_per_month ?? "-"}/month, ${Object.keys(ch.class_overrides ?? {}).length} reclassification(s), ${ch.accepted ? "ACCEPTED" : "not accepted"}, by ${ch.by}, ${new Date(ch.at!).toLocaleString()}` : "no stored choices (rule defaults)"}</span>
        </div>
        {save.error && <div className="alert bad" role="alert">{(save.error as Error).message}</div>}
      </div>

      <div className="kpis">
        <div className="kpi"><div className="eyebrow">Characteristics</div><div className="v">{s.characteristics}</div><div className="s">{s.critical} critical · {s.major} major · {s.minor} minor</div></div>
        <div className="kpi"><div className="eyebrow">Stack-ups</div><div className="v">{s.stacks.PASS ?? 0}/{s.stacks.WARN ?? 0}/{s.stacks.FAIL ?? 0}</div><div className="s">PASS / WARN / FAIL</div></div>
        <div className="kpi"><div className="eyebrow">QC checkpoints</div><div className="v">{s.checkpoints}</div><div className="s">{data.checkpoint_scheme.format}</div></div>
        <div className="kpi"><div className="eyebrow">SPC</div><div className="v">{s.spc_characteristics}</div><div className="s">X-bar / R charts · {data.volume.aircraft_per_month.toLocaleString()} aircraft / month</div></div>
      </div>

      {data.findings.some((f) => f.status !== "PASS") && <div className="card">
        <h2>Findings</h2>
        {data.findings.filter((f) => f.status !== "PASS").map((f, i) => (
          <div key={i} className="finding" style={{ gridTemplateColumns: "62px 1fr" }}><span className={"badge " + f.status}>{f.status}</span>
            <div><b>{f.check}</b> {f.rule_id && <code>{f.rule_id}</code>} {f.message}{f.suggested_fix && <div className="fix">Fix: {f.suggested_fix}</div>}</div></div>))}
      </div>}

      <div className="card" style={{ padding: 4 }} data-testid="quality-characteristics">
        <div className="row" style={{ padding: "12px 12px 0" }}>
          <h2 style={{ margin: 0 }}>Key characteristics</h2>
          <div className="row" style={{ gap: 0 }} role="group" aria-label="Filter by class">
            {(["all", "critical", "major", "minor"] as const).map((k) => <button key={k} className={"sm " + (cls === k ? "primary" : "")} aria-pressed={cls === k} onClick={() => setCls(k)}>
              {k}{k !== "all" ? ` (${s[k]})` : ""}</button>)}
          </div>
          <input aria-label="Search characteristics" placeholder="Search part, characteristic, QC id" value={search} onChange={(e) => setSearch(e.target.value)} style={{ width: 240 }} />
        </div>
        <table><thead><tr><th>#</th><th>Part</th><th>Characteristic</th><th>Class</th><th className="num">Nominal</th><th className="num">Limits</th><th>Gauge (production)</th><th>Checkpoint</th><th>Rule</th></tr></thead>
          <tbody>{rows.slice(0, LIMIT).map(row)}</tbody></table>
        {rows.length > LIMIT && <p className="muted" style={{ padding: "0 12px" }}>Showing {LIMIT} of {rows.length}; download characteristics.csv for all.</p>}
      </div>

      <StacksCard stacks={data.stacks} />

      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card" data-testid="quality-sampling">
          <h2>Sampling plan by volume</h2>
          <p className="muted" style={{ marginTop: 0 }}>Lot = aircraft per month / {data.volume.lots_per_month} lots per month (per aircraft-quantity item). ISO 2859-1 / Z1.4-like table stored as placeholder rule data.</p>
          <table><thead><tr><th className="num">Aircraft / month</th><th className="num">Lot</th><th>Critical</th><th>Major</th><th>Minor</th></tr></thead><tbody>
            {data.sampling_by_volume.map((r) => <tr key={r.aircraft_per_month} style={r.aircraft_per_month === data.volume.aircraft_per_month ? { background: "var(--accent-soft)" } : undefined}>
              <td className="num">{r.aircraft_per_month.toLocaleString()}</td><td className="num">{r.production_lot_per_aircraft_item}</td>
              {(["critical", "major", "minor"] as const).map((k) => { const x = r.classes[k]; return <td key={k}>{x.hundred_percent ? "100 %" : `n=${x.sample_size} (Ac ${x.accept} / Re ${x.reject})`}<div className="muted" style={{ fontSize: 12 }}>in process 1 every {x.in_process_every}</div></td>; })}
            </tr>)}
          </tbody></table>
        </div>
        <div className="card">
          <h2>Class plans</h2>
          <table><thead><tr><th>Class</th><th>Final</th><th>SPC</th><th className="num">Cpk</th><th className="num">GR&R</th></tr></thead><tbody>
            {data.class_plans.map((c) => <tr key={c.classification}><td><span className={"chip " + CLS[c.classification]}>{c.classification}</span> <code style={{ fontSize: 11 }}>{c.rule_id}</code></td>
              <td>{c.final_inspection === "hundred_percent" ? "100 %" : `level ${c.inspection_level}, AQL ${c.aql_pct} %`}</td>
              <td>{c.spc_chart === "none" ? "-" : `X-bar/R n=${c.subgroup_size} every ${c.subgroup_every}`}</td><td className="num">{c.cpk_target}</td><td className="num">≤{c.gauge_rr_max_pct}%</td></tr>)}
          </tbody></table>
          <p className="muted" style={{ marginBottom: 0 }}>Gauge R&R items are reminders, not a measurement-system qualification. {data.gauge_rr.length} gauge(s) need a study.</p>
        </div>
      </div>

      <div className="card" style={{ padding: 4 }} data-testid="quality-checkpoints">
        <h2 style={{ padding: "12px 12px 0" }}>QC checkpoints</h2>
        <p className="muted" style={{ padding: "0 12px" }}>Ids <code>{data.checkpoint_scheme.format}</code> are referenced by the work instructions. {data.checkpoint_scheme.stability}</p>
        <table><thead><tr><th>Id</th><th>Station</th><th>Checkpoint</th><th>Class</th><th>Characteristics</th><th>Frequency</th></tr></thead><tbody>
          {data.checkpoints.map((c) => <tr key={c.id}><td className="mono">{c.id}</td><td>{c.station_name}</td><td>{c.title}</td><td><span className={"chip " + CLS[c.classification]}>{c.classification}</span></td>
            <td className="mono" style={{ fontSize: 12 }}>{c.characteristic_ids.slice(0, 8).join(", ")}{c.characteristic_ids.length > 8 ? ` +${c.characteristic_ids.length - 8}` : ""}</td><td className="muted" style={{ fontSize: 12 }}>{c.frequency}</td></tr>)}
        </tbody></table>
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card">
          <h2>Incoming inspection</h2>
          <ul>{data.incoming.map((i) => <li key={i.category}><b>{i.category.replace(/_/g, " ")}</b> <code style={{ fontSize: 11 }}>{i.rule_id}</code> — {i.frequency}
            <div className="muted" style={{ fontSize: 12 }}>{i.certificate}; {i.checks.join("; ")}</div></li>)}
            {data.incoming.length === 0 && <li className="muted">No purchased parts or materials matched.</li>}</ul>
        </div>
        <div className="card">
          <h2>Tooling checks</h2>
          <ul>{data.tooling.map((x) => <li key={x.part_no}><span className="mono">{x.part_no}</span> {x.process}: {x.tool_class} <code style={{ fontSize: 11 }}>{x.rule_id}</code>, wear check every {x.wear_check_every_shots.toLocaleString()} shots (~{x.shots_per_month.toLocaleString()} shots / month)</li>)}
            {data.tooling.length === 0 && <li className="muted">No tooled processes chosen.</li>}</ul>
          <p className="muted" style={{ marginBottom: 0 }}>First-article inspection ({data.first_article.rule_id}): {data.first_article.count} characteristics on every trigger — {data.first_article.triggers.join("; ")}.</p>
        </div>
      </div>
      <p className="muted">Rule set <code>{data.ruleset_id}</code>{data.placeholder_rules && <span className="chip warn" style={{ marginLeft: 6 }}>PLACEHOLDER quality rules</span>}</p>
    </div>
  );
}
