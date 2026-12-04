import { ReactNode } from "react";
import { MFinding, MResult, MStatus } from "../mountsApi";
import "./mounts.css";

export const num = (v: string) => (v.trim() === "" ? NaN : Number(v));
export const f = (v: number | null | undefined, d = 2) => (v == null || !Number.isFinite(v) ? "-" : String(Math.round(v * 10 ** d) / 10 ** d));
export const chip = (s: string) => (s === "PASS" ? "ok" : s === "WARN" ? "warn" : s === "FAIL" ? "bad" : "");

export function Field({ label, v, set, wide, unit, placeholder }: { label: string; v: string; set: (s: string) => void; wide?: boolean; unit?: string; placeholder?: string }) {
  return <label className={"field" + (wide ? " wide" : "")}>{label}{unit ? ` (${unit})` : ""}<input inputMode="decimal" value={v} placeholder={placeholder} onChange={(e) => set(e.target.value)} /></label>;
}
export function Vec({ label, v, set, unit = "mm" }: { label: string; v: string[]; set: (a: string[]) => void; unit?: string }) {
  return <>{["X", "Y", "Z"].map((a, i) => <Field key={a} label={`${label} ${a}`} unit={unit} v={v[i]} set={(s) => set(v.map((x, k) => (k === i ? s : x)))} />)}</>;
}

export function Findings({ list }: { list: MFinding[] }) {
  const order: Record<string, number> = { FAIL: 0, WARN: 1, PASS: 2, INFO: 3 };
  const sorted = [...list].sort((a, b) => order[a.status] - order[b.status]);
  return <div className="card" style={{ padding: 0 }}>{sorted.map((x, i) => (
    <div className="mn-find" key={i}><span className={"chip " + chip(x.status)}>{x.status}</span>
      <div><div>{x.message}</div>{x.suggested_fix && <div className="muted">{x.suggested_fix}</div>}<div className="rid">{x.check} - {x.rule_id ?? "no rule (see message)"}{x.rule_version ? ` v${x.rule_version}` : ""}</div></div></div>))}</div>;
}

function CgBox({ r }: { r: MResult }) {
  const b = r.balance;
  if (b.error) return <div className="alert warn">CG not computed: {b.error.code} - {b.error.message} {b.error.hint}</div>;
  const row = (l: string, c: any) => c ? <tr><td>{l}</td><td className="num">{f(c.total_mass_g, 1)} g</td><td className="num">{c.cg_mm.map((v: number) => f(v, 1)).join(", ")}</td><td className="num">{c.cg_pct_mac == null ? "-" : f(c.cg_pct_mac, 1) + " %"}</td></tr> : null;
  return <div className="mn-scroll"><table className="mn-t"><thead><tr><th>CG</th><th className="num">Mass</th><th className="num">CG x, y, z (mm)</th><th className="num">% MAC</th></tr></thead>
    <tbody>{row("before", b.before)}{row("after adding these masses", b.after)}</tbody></table></div>;
}

/** The result shared by the Mounts and Recovery tabs: verdict, findings (each with its rule id), CG, mass points, BOM, keep-outs, notes. */
export function ResultView({ r, children }: { r: MResult; children?: ReactNode }) {
  return (
    <div style={{ display: "grid", gap: 14 }}>
      <div className="alert warn" role="note"><b>Rule-checked only.</b> {r.disclaimer}</div>
      <div className="mn-verdict"><span className={"chip big " + chip(r.overall)}>{r.overall}</span>
        <span className="muted">{r.counts.PASS} pass, {r.counts.WARN} warn, {r.counts.FAIL} fail - rule set {r.ruleset_id}{r.placeholder_rules ? " (PLACEHOLDER rule values)" : ""}{r.cached ? " - cached" : ""}</span></div>
      {children}
      <section><h3>Findings</h3><Findings list={r.findings} /></section>
      <section><h3>Centre of gravity</h3><CgBox r={r} /></section>
      <section><h3>Mass points added to the balance</h3>
        <div className="mn-scroll"><table className="mn-t"><thead><tr><th>Name</th><th className="num">Mass (g)</th><th className="num">x, y, z (mm)</th><th>Source</th><th>Rule</th></tr></thead>
          <tbody>{r.mass_points.map((p) => <tr key={p.name}><td>{p.name}</td><td className="num">{f(p.mass_g, 2)}</td><td className="num">{p.pos_mm.map((v) => f(v, 1)).join(", ")}</td><td>{p.source}</td><td className="mono">{p.rule_id}</td></tr>)}</tbody></table></div></section>
      <section><h3>Bill of materials</h3>
        <div className="mn-scroll"><table className="mn-t"><thead><tr><th>Part</th><th>Name</th><th className="num">Qty</th><th>Make / buy</th><th className="num">Mass each (g)</th><th>Rule</th><th>Note</th></tr></thead>
          <tbody>{r.bom.map((b, i) => <tr key={i}><td className="mono">{b.part_no}</td><td>{b.name}</td><td className="num">{b.qty}</td><td><span className={"chip " + (b.make_buy === "buy" ? "" : "accent")}>{b.make_buy}</span></td>
            <td className="num">{b.mass_g_each == null ? "-" : f(b.mass_g_each, 2)}</td><td className="mono">{b.rule_id ?? "-"}</td><td className="muted">{b.supplier == null ? "no supplier data held. " : ""}{b.note}</td></tr>)}</tbody></table></div></section>
      <section><h3>Keep-out volumes</h3>
        <div className="mn-scroll"><table className="mn-t"><thead><tr><th>Id</th><th>Kind</th><th>Rule</th><th className="num">Box min (mm)</th><th className="num">Box max (mm)</th></tr></thead>
          <tbody>{r.keepouts.map((k) => <tr key={k.id}><td className="mono">{k.id}</td><td>{k.kind}</td><td className="mono">{k.rule_id}</td><td className="num">{k.box_mm.min.map((v) => f(v, 0)).join(", ")}</td><td className="num">{k.box_mm.max.map((v) => f(v, 0)).join(", ")}</td></tr>)}</tbody></table></div></section>
      {r.notes.length > 0 && <section><h3>Notes</h3><ul>{r.notes.map((n, i) => <li key={i}>{n}</li>)}</ul></section>}
      <section><h3>Limits of this check</h3><ul>{r.limitations.map((n, i) => <li key={i}>{n}</li>)}</ul></section>
    </div>
  );
}

export function StatusLine({ s }: { s?: MStatus }) { return s ? <span className={"chip " + chip(s)}>{s}</span> : null; }
