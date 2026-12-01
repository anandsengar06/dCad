import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CLASS_LABEL, FAMILY_LABEL, techApi } from "../techniquesApi";
import { Reasons, VerdictBadge, fmtWindow } from "../components/TechniquePicker";
import "../components/techniques.css";

/** Comparison of every manufacturing technique (techniques.yaml) for a monthly volume and a part class: suitability verdict with
 *  the reasons (rule ids), volume window, tooling, lead time, DFM tooling cost range, what DroneCAD generates, pros and cons. */
export default function Techniques() {
  const [vol, setVol] = useState("1000");
  const [cls, setCls] = useState("wing");
  const v = Number(vol);
  const { data, error, isFetching } = useQuery({ queryKey: ["techniques", v, cls], queryFn: () => techApi.catalogue({ volume_per_month: v > 0 ? v : null, part_class: cls || null }) });
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Manufacturing</div><h1>Techniques</h1>
        <p>Which way of making the part fits your volume. Verdicts follow the rules in <code>techniques.yaml</code> (volume window, part class) and the DFM process rules; each reason names its rule.</p></div></div>
      <div className="card tq-controls">
        <label>Aircraft per month<input type="number" min={1} step={100} value={vol} onChange={(e) => setVol(e.target.value)} aria-label="Aircraft per month" style={{ width: 140 }} /></label>
        <label>Part class<select value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Part class">
          <option value="">(any)</option>{(data?.part_classes ?? Object.keys(CLASS_LABEL)).map((c) => <option key={c} value={c}>{CLASS_LABEL[c] ?? c}</option>)}</select></label>
        {[100, 1000, 5000].map((x) => <button key={x} className="sm" onClick={() => setVol(String(x))} aria-pressed={v === x}>{x.toLocaleString()} / month</button>)}
        {data && <span className="muted">{data.counts.recommended} recommended, {data.counts.possible} possible, {data.counts.not_suitable} not suitable
          {data.placeholder ? " - placeholder rule values" : ""}{isFetching ? " ..." : ""}</span>}
      </div>
      {error && <div className="alert bad">{(error as any).message}</div>}
      {data && (
        <div className="card" style={{ overflowX: "auto" }}>
          <table className="tq-table" data-testid="technique-table">
            <thead><tr><th>Technique</th><th>Verdict at {data.volume_per_month.toLocaleString()} / month</th><th>Why</th><th>Volume window</th><th>Tooling</th>
              <th>Lead time</th><th>Tooling cost (DFM rule, EUR)</th><th>Process family</th><th>DroneCAD generates</th><th>Pros</th><th>Cons</th></tr></thead>
            <tbody>
              {data.techniques.map((t) => (
                <tr key={t.id}>
                  <td><b>{t.label}</b><div className="muted">{t.rule_id}</div>
                    {!t.generator_available && <div className="chip warn" style={{ marginTop: 4 }}>definition only</div>}</td>
                  <td><VerdictBadge t={t} /></td>
                  <td><Reasons t={t} /></td>
                  <td className="num">{fmtWindow(t)}</td>
                  <td>{t.tooling_required ? "yes" : "no"}</td>
                  <td>{t.lead_time_class}</td>
                  <td className="num">{t.dfm.length ? t.dfm.map((d) => <div key={d.process}>{d.tooling_cost_min_eur.toLocaleString()}-{d.tooling_cost_max_eur.toLocaleString()} <span className="muted">({d.process}, {d.tooling_lead_time_weeks} wk)</span></div>) : <span className="muted">no DFM rule</span>}</td>
                  <td>{FAMILY_LABEL[t.process_family] ?? t.process_family}</td>
                  <td><ul style={{ margin: 0, paddingLeft: 16 }}>{t.generates.map((g) => <li key={g}>{g}</li>)}</ul></td>
                  <td><ul style={{ margin: 0, paddingLeft: 16 }}>{t.pros.map((g) => <li key={g}>{g}</li>)}</ul></td>
                  <td><ul style={{ margin: 0, paddingLeft: 16 }}>{t.cons.map((g) => <li key={g}>{g}</li>)}</ul></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted" style={{ marginBottom: 0 }}>{data.disclaimer} To check a real part, open an upload and start a <Link to="/">new design</Link>: the picker there also checks its size against the process envelopes.</p>
        </div>
      )}
    </>
  );
}
