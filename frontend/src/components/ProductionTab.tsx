import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import ProgressBanner from "./ProgressBanner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ProdOption, ProdPart, ProductionPlan, productionApi, Target } from "../productionApi";
import HelpLink from "./HelpLink";

const eur = (v: number | undefined | null, d = 2) => (v == null ? "-" : v.toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
const range = (r?: [number, number] | null, d = 2) => (r ? `${eur(r[0], d)} – ${eur(r[1], d)}` : "-");
const STATUS: Record<string, string> = { feasible: "ok", feasible_with_changes: "warn", infeasible: "bad" };
const LABEL: Record<string, string> = { feasible: "feasible", feasible_with_changes: "needs changes", infeasible: "not feasible" };

/** Horizontal low-high bars on one shared scale (no chart library): one row per feasible process. */
function CostBars({ options, chosen }: { options: ProdOption[]; chosen: string | null }) {
  const rows = options.filter((o) => o.cost.computed && o.cost.unit_eur).sort((a, b) => (a.cost.unit_mid_eur ?? 0) - (b.cost.unit_mid_eur ?? 0) || a.process.localeCompare(b.process));
  if (!rows.length) return <p className="muted">No feasible process has a cost estimate for this part.</p>;
  const max = Math.max(...rows.map((o) => o.cost.unit_eur![1])) || 1;
  return (
    <div data-testid="cost-bars" style={{ display: "grid", gap: 6, margin: "8px 0" }}>
      {rows.map((o) => {
        const [lo, hi] = o.cost.unit_eur!;
        return (
          <div key={o.process} style={{ display: "grid", gridTemplateColumns: "190px 1fr 150px", gap: 10, alignItems: "center" }}>
            <span className="mono" style={{ fontSize: 12 }}>{o.process}{o.process === chosen && " ★"}</span>
            <div style={{ position: "relative", height: 12, background: "var(--soft)", borderRadius: 99 }}>
              <span title={`${eur(lo)} – ${eur(hi)} EUR`} style={{ position: "absolute", left: `${(lo / max) * 100}%`, width: `${Math.max(((hi - lo) / max) * 100, 0.8)}%`, top: 0, bottom: 0,
                borderRadius: 99, background: o.status === "feasible" ? "var(--ok)" : "var(--warn)", opacity: o.process === chosen ? 1 : 0.55 }} />
            </div>
            <span className="num mono" style={{ fontSize: 12 }}>{range(o.cost.unit_eur)} EUR</span>
          </div>
        );
      })}
      <div className="muted" style={{ fontSize: 12 }}>Unit cost estimate range per part incl. amortised tooling; 0 to {eur(max)} EUR. ★ = chosen. Amber = feasible only with design changes.</div>
    </div>
  );
}

function PartDetail({ p, t, id }: { p: ProdPart; t: Target; id: number }) {
  const g = p.geometry;
  return (
    <div style={{ padding: "6px 4px" }}>
      {g && <div className="muted" style={{ marginBottom: 6 }}>
        {g.extents_mm.map((v) => v.toFixed(0)).join(" × ")} mm · wall min {g.wall.min_mm ?? "-"} / median {g.wall.median_mm ?? "-"} / p90 {g.wall.p90_mm ?? "-"} mm
        {g.plate && ` · flat plate ${g.plate_thickness_mm} mm`}{g.tube && ` · ${g.tube.kind} Ø${g.tube.od_mm}/${g.tube.id_mm} × ${g.tube.length_mm} mm`}
        {` · pull ${g.pull_axis.toUpperCase()}, min draft ${g.min_draft_deg}°, undercut ${g.undercut_area_mm2} mm²`}</div>}
      {p.notes.map((n, i) => <div key={i} className="alert">{n}</div>)}
      <CostBars options={p.options} chosen={p.chosen_process} />
      <table><thead><tr><th>Process</th><th>Status</th><th className="num">Unit EUR</th><th className="num">Tooling EUR</th><th className="num">Tools / machines</th><th className="num">Cycle s</th><th>Findings</th></tr></thead><tbody>
        {p.options.map((o) => (
          <tr key={o.process}>
            <td className="mono">{o.process}<div className="muted"><code>{o.rule_id}</code> v{o.rule_version}</div></td>
            <td><span className={"chip " + STATUS[o.status]}>{LABEL[o.status]}</span></td>
            <td className="num">{range(o.cost.unit_eur)}</td><td className="num">{range(o.cost.tooling_eur, 0)}</td>
            <td className="num">{o.cost.computed ? `${o.cost.tool_sets} / ${o.cost.machines_needed}` : "-"}</td><td className="num">{o.cost.cycle_s ?? "-"}</td>
            <td>{o.findings.filter((f) => f.status !== "PASS").map((f, i) => (
              <div key={i} className="finding" style={{ gridTemplateColumns: "52px 1fr", padding: "4px 0" }}>
                <span className={"badge " + f.status}>{f.status}</span>
                <div><b>{f.check}</b> <code>{f.rule_id}</code> {f.message}{f.location_mm && <span className="muted mono"> @ [{f.location_mm.map((v) => v.toFixed(0)).join(", ")}] mm</span>}
                  {f.suggested_fix && <div className="fix">Fix: {f.suggested_fix}</div>}</div>
              </div>))}
              {o.findings.every((f) => f.status === "PASS") && <span className="muted">PASS</span>}</td>
          </tr>))}
      </tbody></table>
      {p.break_even.length > 0 && <div style={{ marginTop: 8 }}><b>Break-even</b>
        <ul style={{ margin: "4px 0" }}>{p.break_even.map((b, i) => <li key={i}><span className="mono">{b.a}</span> vs <span className="mono">{b.b}</span>: {b.text}</li>)}</ul></div>}
      {t === "design" && <Link className="btn sm" to={`/designs/${id}/view?part=${p.part_no}`}>Show in 3D</Link>}
    </div>
  );
}

export default function ProductionTab({ t, id }: { t: Target; id: number }) {
  const qc = useQueryClient();
  const [vol, setVol] = useState("");
  const [proc, setProc] = useState("");
  const [pull, setPull] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [who, setWho] = useState("");
  const q = { volume_per_month: vol.trim() === "" ? undefined : Number(vol), process: proc || undefined, pull: pull || undefined };
  const { data, error, isFetching } = useQuery({ queryKey: ["production", t, id, q], queryFn: () => productionApi.plan(t, id, q), placeholderData: (p) => p, retry: false });
  useEffect(() => { if (data && vol === "") setVol(String(data.volume.aircraft_per_month)); }, [data, vol]);
  const save = useMutation({
    mutationFn: (p: ProductionPlan) => productionApi.save(t, id, { volume_per_month: p.volume.aircraft_per_month, process: proc || null, pull: pull || "auto", updated_by: who.trim() || "web" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["production", t, id] }),
  });
  if (error && !data) return <div className="alert bad" role="alert">{(error as Error).message}</div>;
  if (!data) return <><p className="muted">Measuring parts and comparing processes...</p><ProgressBanner t={t} id={id} analysis="production" active={isFetching} /></>;
  const s = data.totals;
  const a = data.assembly;
  const stored = data.assumptions.stored;
  return (
    <div data-testid="production-tab">
      <HelpLink to="production-plan" label="Production plan" />
      <ProgressBanner t={t} id={id} analysis="production" active={isFetching} />
      <div className="alert warn">{data.disclaimer}</div>
      {(data.notes ?? []).map((n, i) => <div key={i} className="alert">{n}</div>)}
      <div className="card">
        <div className="row">
          <label>Aircraft per month <input aria-label="Aircraft per month" type="number" min={1} value={vol} onChange={(e) => setVol(e.target.value)} style={{ width: 110 }} /></label>
          {data.scenarios.map((sc) => <button key={sc.aircraft_per_month} className={"sm " + (data.volume.aircraft_per_month === sc.aircraft_per_month ? "primary" : "")} onClick={() => setVol(String(sc.aircraft_per_month))}>{sc.aircraft_per_month.toLocaleString()}/mo</button>)}
          <label>Preferred process <select aria-label="Preferred process" value={proc} onChange={(e) => setProc(e.target.value)}>
            <option value="">cheapest feasible</option>{data.processes.map((p) => <option key={p.id} value={p.id}>{p.id}</option>)}</select></label>
          <label>Pull axis <select aria-label="Pull axis" value={pull} onChange={(e) => setPull(e.target.value)}>
            <option value="">{stored?.pull ? `stored (${stored.pull})` : "auto"}</option><option value="auto">auto</option><option value="z">Z</option><option value="y">Y</option><option value="x">X</option></select></label>
          {isFetching && <span className="muted">updating...</span>}
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <input aria-label="Saved by" placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 150 }} />
          <button className="accent" disabled={save.isPending} onClick={() => save.mutate(data)}>Save these assumptions</button>
          <span className="muted">{stored ? `stored: ${stored.volume_per_month}/month${stored.process ? `, ${stored.process}` : ""}, by ${stored.by}, ${new Date(stored.at).toLocaleString()}` : "no stored assumptions (rule defaults)"}</span>
          <span className="spacer" />
          <a className="btn sm" href={productionApi.exportUrl(t, id, q, "md")}>production_plan.md</a>
          <a className="btn sm" href={productionApi.exportUrl(t, id, q, "csv")}>production_plan.csv</a>
        </div>
        {save.error && <div className="alert bad" role="alert">{(save.error as Error).message}</div>}
      </div>

      <div className="kpis">
        <div className="kpi"><div className="eyebrow">Parts cost / aircraft</div><div className="v" style={{ fontSize: 22 }}>{range(s.parts_cost_eur_per_aircraft)} €</div><div className="s">estimate; hardware, overhead excluded</div></div>
        <div className="kpi"><div className="eyebrow">Tooling</div><div className="v" style={{ fontSize: 22 }}>{range(s.tooling_eur, 0)} €</div><div className="s">{s.tool_sets} tool sets</div></div>
        <div className="kpi"><div className="eyebrow">Takt</div><div className="v">{a.takt_min} min</div><div className="s">{data.volume.aircraft_per_month.toLocaleString()} aircraft / month</div></div>
        <div className="kpi"><div className="eyebrow">Assembly</div><div className="v">{a.headcount_all_shifts}</div><div className="s">people, all shifts ({a.operators_on_line} on the line); {a.labour_h_per_aircraft} h / aircraft</div></div>
      </div>

      <div className="card" style={{ padding: 4 }}>
        <h2 style={{ padding: "12px 12px 0" }}>Scenarios</h2>
        <table><thead><tr><th className="num">Aircraft / month</th><th className="num">Parts cost / aircraft (EUR)</th><th className="num">Tooling (EUR)</th><th className="num">Tool sets</th><th className="num">Takt (min)</th><th className="num">Headcount</th></tr></thead><tbody>
          {data.scenarios.map((sc) => <tr key={sc.aircraft_per_month}><td className="num">{sc.aircraft_per_month.toLocaleString()}</td><td className="num">{range(sc.parts_cost_eur_per_aircraft)}</td>
            <td className="num">{range(sc.tooling_eur, 0)}</td><td className="num">{sc.tool_sets}</td><td className="num">{sc.takt_min}</td><td className="num">{sc.headcount_all_shifts}</td></tr>)}
        </tbody></table>
      </div>

      <div className="card" style={{ padding: 4 }}>
        <h2 style={{ padding: "12px 12px 0" }}>Process comparison per part</h2>
        <table><thead><tr><th>Part</th><th className="num">Qty</th><th>Make / buy</th><th>Chosen process</th><th className="num">Unit EUR</th><th className="num">Tooling EUR</th><th>Ranking</th></tr></thead><tbody>
          {data.parts.map((p) => {
            const o = p.options.find((x) => x.process === p.chosen_process);
            return (
              <Fragment key={p.part_no}>
                <tr onClick={() => setOpen(open === p.part_no ? null : p.part_no)} style={{ cursor: "pointer" }}>
                  <td><b className="mono">{p.part_no}</b><div className="muted">{p.name}</div></td><td className="num">{p.qty}</td>
                  <td><span className={"chip " + (p.make_buy === "buy" ? "" : "accent")}>{p.make_buy}</span></td>
                  <td>{p.chosen_process ? <><span className="mono">{p.chosen_process}</span> {o && <span className={"chip " + STATUS[o.status]}>{LABEL[o.status]}</span>}</> :
                    <span className={"chip " + (p.category === "no_feasible_process" ? "bad" : "")}>{p.category.replace(/_/g, " ")}</span>}</td>
                  <td className="num">{range(o?.cost.unit_eur)}</td><td className="num">{range(o?.cost.tooling_eur, 0)}</td>
                  <td className="muted mono" style={{ fontSize: 12 }}>{p.ranking.slice(0, 4).join(" › ") || "-"}</td>
                </tr>
                {open === p.part_no && <tr><td colSpan={7} style={{ background: "var(--softer)" }}><div className="muted">{p.reason}</div><PartDetail p={p} t={t} id={id} /></td></tr>}
              </Fragment>
            );
          })}
        </tbody></table>
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card">
          <h2>Assembly</h2>
          <p style={{ marginTop: 0 }}>{a.joints.bonded_or_joined} bonded / joined joints, {a.joints.fastened} fastened · <code>{a.rule_id}</code></p>
          <p className="muted">{a.joints.method}. {a.formula}.</p>
          <b>Fixtures and jigs</b>
          <ul>{a.fixtures.map((f) => <li key={f.id}><span className="mono">{f.id}</span> {f.kind} ×{f.quantity_in_loop} <span className="muted">{f.reason}</span></li>)}
            {a.fixtures.length === 0 && <li className="muted">None suggested (no joints found).</li>}</ul>
          {data.mirror_pairs.length > 0 && <><b>Mirror pairs</b> <span className="muted">(one family tool can make both)</span>
            <ul>{data.mirror_pairs.map((m) => <li key={m.join()} className="mono">{m.join(" / ")}</li>)}</ul></>}
        </div>
        <div className="card">
          <h2>Tooling and machines</h2>
          <table><thead><tr><th>Process</th><th className="num">Parts</th><th className="num">Tool sets</th><th className="num">Machines</th><th className="num">Tooling EUR</th></tr></thead><tbody>
            {s.by_process.map((b) => <tr key={b.process}><td className="mono">{b.process}</td><td className="num">{b.parts}</td><td className="num">{b.tool_sets}</td><td className="num">{b.machines_needed}</td><td className="num">{range(b.tooling_eur, 0)}</td></tr>)}
          </tbody></table>
          <p className="muted" style={{ marginBottom: 0 }}>{s.note}</p>
        </div>
      </div>

      <div className="card">
        <h2>Assumptions</h2>
        <p className="muted" style={{ marginTop: 0 }}>Plant: {Object.entries(data.assumptions.plant).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ")}</p>
        <p className="muted">{data.assumptions.cost_model}. Not included: {data.assumptions.excluded}. {data.assumptions.materials_gap}.</p>
        <p className="muted" style={{ marginBottom: 0 }}>Rule set <code>{data.ruleset_id}</code>{data.placeholder_rules && <span className="chip warn" style={{ marginLeft: 6 }}>PLACEHOLDER DFM rules</span>} · rules used: {data.rule_ids_used.map((r) => <code key={r} style={{ marginRight: 4 }}>{r}</code>)}</p>
      </div>
    </div>
  );
}
