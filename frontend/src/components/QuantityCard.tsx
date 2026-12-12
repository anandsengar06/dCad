import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { qtyApi } from "../quantityApi";
import { CLASS_LABEL, VERDICT_LABEL, VERDICT_TONE } from "../techniquesApi";
import { parseCount } from "../simple/qtyWords";
import { useWho } from "../simple/who";

const CLASSES = ["wing", "tail", "control_surface", "fuselage", "fittings", "rib_plate", "spar"];
const money = (v: number) => v.toLocaleString("en-GB");

/** Project monthly quantity (docs/MONTHLY_QUANTITY.md), the full view: the quantity and the composite share, the band table from
 *  monthly_quantity.yaml, the recommendation per part with the screening verdict and tooling facts read from rule values, what was chosen
 *  and every recorded override. Not set = everything as before. */
export default function QuantityCard({ pid }: { pid: number }) {
  const qc = useQueryClient();
  const who = useWho();
  const loc = useLocation();
  const ref = useRef<HTMLDivElement>(null);
  const { data: v, error } = useQuery({ queryKey: ["monthly-quantity", pid], queryFn: () => qtyApi.view(pid), retry: false });
  const [units, setUnits] = useState(""); const [comp, setComp] = useState(""); const [name, setName] = useState("");
  useEffect(() => { setUnits(v?.quantity ? String(v.quantity.units_per_month) : ""); setComp(v?.quantity?.composite_units_per_month ? String(v.quantity.composite_units_per_month) : ""); }, [v?.quantity?.units_per_month, v?.quantity?.composite_units_per_month]);
  useEffect(() => { if (v && new URLSearchParams(loc.search).get("qty") === "1") ref.current?.scrollIntoView({ block: "start" }); }, [!!v]); // eslint-disable-line
  const done = () => { qc.invalidateQueries({ queryKey: ["monthly-quantity", pid] }); qc.invalidateQueries({ queryKey: ["project", pid] }); };
  const save = useMutation({ mutationFn: () => qtyApi.set(pid, { units_per_month: parseCount(units) ?? NaN, composite_units_per_month: comp.trim() ? parseCount(comp) ?? NaN : 0, updated_by: who || name.trim() || "Anonymous" }), onSuccess: done });
  const clear = useMutation({ mutationFn: () => qtyApi.clear(pid), onSuccess: done });
  if (error) return <div className="card" data-testid="qty-card"><div className="alert bad" role="alert">{(error as any).message}</div></div>;
  if (!v) return <div className="card" data-testid="qty-card"><p className="muted">Loading the monthly quantity...</p></div>;
  const q = v.quantity;
  const r = v.rules;
  const curBand = q ? v.bands.find((b) => q.units_per_month >= b.from_per_month && q.units_per_month <= b.to_per_month) : undefined;
  return (
    <div className="card" data-testid="qty-card" ref={ref} id="monthly-quantity">
      <div className="row between"><h2 style={{ margin: 0 }}>Monthly quantity <span className="muted" style={{ fontWeight: 400 }}>(optional)</span></h2>
        {q && <button className="sm" disabled={clear.isPending} onClick={() => clear.mutate()} data-testid="qty-clear">Clear (not set)</button>}</div>
      <p className="muted" style={{ margin: "6px 0 10px" }}>{q ? <>Set to <b data-testid="qty-card-units">{q.units_per_month.toLocaleString()}</b> aircraft per month{q.composite_units_per_month ? <>, of which {q.composite_units_per_month.toLocaleString()} composite</> : null} by {q.set_by} ({new Date(q.set_at).toLocaleString()}).
        DroneCAD recommends the process per part from it.</> : <span data-testid="qty-card-not-set">Not set. {v.note}</span>}</p>
      {v.error && <div className="alert bad" role="alert"><b>{v.error.code}</b>: {v.error.message} {v.error.hint}</div>}
      {r && <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
        <label>Aircraft per month <input inputMode="numeric" value={units} onChange={(e) => setUnits(e.target.value)} aria-label="Aircraft per month" data-testid="qty-card-input" style={{ width: 120 }} /></label>
        <label>of which composite variant <input inputMode="numeric" value={comp} placeholder="0" onChange={(e) => setComp(e.target.value)} aria-label="Composite units per month" data-testid="qty-card-composite" style={{ width: 100 }} /></label>
        {!who && <label>Your name <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Your name" /></label>}
        <button className="primary" disabled={!parseCount(units) || save.isPending} onClick={() => save.mutate()} data-testid="qty-card-save">Save</button>
        <span className="muted" style={{ fontSize: 12 }}>{r.min_per_month.toLocaleString()}-{r.max_per_month.toLocaleString()} accepted (<code>{r.rule_id}</code>{r.placeholder ? ", PLACEHOLDER" : ""}); composite rule <code>{r.composite_rule_id}</code> up to {r.composite_max_per_month.toLocaleString()} a month.</span>
      </div>}
      {(save.error || clear.error) && <div className="alert bad" role="alert">{((save.error ?? clear.error) as any).message}</div>}

      {v.bands.length > 0 && <>
        <h3 style={{ margin: "14px 0 4px" }}>Process per quantity band {r?.placeholder && <span className="chip warn">PLACEHOLDER break points</span>}</h3>
        <div style={{ overflowX: "auto" }}><table data-testid="qty-bands"><thead><tr><th>Band</th><th className="num">Per month</th>{CLASSES.map((c) => <th key={c}>{CLASS_LABEL[c]}</th>)}</tr></thead><tbody>
          {v.bands.map((b) => <tr key={b.id} className={curBand?.id === b.id ? "sel" : ""} data-current={curBand?.id === b.id ? "1" : undefined}>
            <td><b>{b.label}</b><div className="muted"><code>{b.rule_id}</code></div></td><td className="num">{b.from_per_month.toLocaleString()}-{b.to_per_month.toLocaleString()}</td>
            {CLASSES.map((c) => <td key={c} title={b.processes[c].rule_id}>{b.processes[c].label}</td>)}</tr>)}
        </tbody></table></div></>}

      {q && v.parts.length > 0 && <>
        <h3 style={{ margin: "14px 0 4px" }}>Recommendation per part</h3>
        <div style={{ overflowX: "auto" }}><table data-testid="qty-parts"><thead><tr><th>Part</th><th>Type</th><th>Recommended</th><th>Verdict at this quantity</th><th>Tooling (from rule values)</th><th>Chosen</th></tr></thead><tbody>
          {v.parts.map((p, i) => { const rc = p.recommendation; return (
            <tr key={`${p.upload_id}-${p.part_no ?? i}`}>
              <td>{p.name}<div className="muted">{p.part_no ?? "not confirmed yet"} · {p.filename}</div></td>
              <td>{p.part_class ? CLASS_LABEL[p.part_class] : <span className="muted">{p.source_class ?? "?"}</span>}</td>
              <td>{rc ? <><b>{rc.technique.label}</b>{rc.make_with && rc.make_with.id !== rc.technique.id && <div className="muted">made as {rc.make_with.label} meanwhile</div>}
                <div className="muted" style={{ fontSize: 12 }}>{rc.sentence}</div>{rc.composite && <div className="muted" style={{ fontSize: 12 }}>{rc.composite.sentence}</div>}</>
                : p.error ? <span className="alert bad">{p.error.code}</span> : <span className="muted">No part type the quantity rules cover; keeps its own process.</span>}</td>
              <td>{rc && <span className={"chip " + VERDICT_TONE[rc.technique.verdict]}>{VERDICT_LABEL[rc.technique.verdict]}</span>}</td>
              <td style={{ fontSize: 12 }}>{rc && (rc.tooling.length === 0 ? <span className="muted">{rc.technique.tooling_required ? "no DFM process rule" : "no tooling"}</span>
                : rc.tooling.map((t) => <div key={t.process}>{t.process.replace(/_/g, " ")}: {money(t.tooling_cost_min_eur)}-{money(t.tooling_cost_max_eur)} EUR, {t.tooling_lead_time_weeks} wk
                  {t.tool_life_months_at_quantity !== null ? `, tool life ~${t.tool_life_months_at_quantity.toLocaleString()} months` : ""} <code>{t.rule_id}</code></div>))}</td>
              <td>{p.current ? <>{p.current.technique_id.replace(/_/g, " ")} <span className="muted">({p.current.source}, {p.current.by})</span>
                {p.follows && (p.follows.override ? <div><span className="chip warn" data-testid="qty-part-override">override</span></div> : <div><span className="chip ok">follows</span></div>)}</> : <span className="muted">not made yet</span>}</td>
            </tr>); })}
        </tbody></table></div></>}

      {v.overrides.length > 0 && <>
        <h3 style={{ margin: "14px 0 4px" }}>Recorded overrides</h3>
        <ul data-testid="qty-overrides" style={{ margin: 0, paddingLeft: 18 }}>{v.overrides.map((o, i) => <li key={i}>
          {o.by} chose <b>{o.chosen_technique_id.replace(/_/g, " ")}</b> for {o.target_kind} {o.target_id}{o.part_no !== "*" ? ` (${o.part_no})` : ""} instead of {o.recommended_technique_id.replace(/_/g, " ")} at {o.units_per_month?.toLocaleString()} a month (<code>{o.band_rule_id}</code>), {new Date(o.at).toLocaleString()}{o.note ? `: ${o.note}` : ""}.</li>)}</ul></>}
      <p className="muted" style={{ marginBottom: 0, fontSize: 12 }}>{v.disclaimer}</p>
    </div>);
}
