import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { BomRow, errText, sourcingApi } from "../sourcingApi";
import PartThumb from "../previews/PartThumb";
import "./sourcing.css";

const STATUS_CHIP: Record<string, string> = { approved: "ok", pending: "warn", blocked: "bad", "no record": "warn" };
const dash = (v: unknown) => (v == null || v === "" ? <span className="muted">-</span> : String(v));

/** The design's BOM with the supplier columns from the directory, the sourcing findings (rule ids) and the recorded-price cost. */
export default function BomTab({ did }: { did: number }) {
  const [vol, setVol] = useState("");
  const v = Number(vol) > 0 ? Number(vol) : undefined;
  const q = useQuery({ queryKey: ["bom", did, v], queryFn: () => sourcingApi.bom(did, v) });
  const b = q.data;
  const rows: BomRow[] = b?.rows ?? [];
  const fmtPrice = (r: BomRow) => (r.unit_price == null ? <span className="muted">no price recorded</span> : `${r.unit_price} ${r.currency}`);
  return (
    <div style={{ display: "grid", gap: 14 }}>
      {q.error && <div className="alert bad" role="alert">{errText(q.error)}</div>}
      {b?.error && <div className="alert bad" role="alert"><b>{b.error.code}</b>: {b.error.message} {b.error.hint}</div>}
      {b && !b.active && !b.error && <div className="alert">The supplier directory is empty, so no sourcing data is shown and no sourcing finding is evaluated. <Link to="/sourcing">Open the Sourcing page</Link> to record suppliers.</div>}
      <div className="row between">
        <div className="row"><label className="field">Planned aircraft per month (for the MOQ check)<input inputMode="decimal" value={vol} onChange={(e) => setVol(e.target.value)} placeholder={b?.volume_per_month ? String(b.volume_per_month) : "from the Production tab"} style={{ width: 200 }} /></label>
          {b?.volume_source && <span className="muted">{b.volume_per_month} per month: {b.volume_source}</span>}</div>
        <div className="row"><a className="btn" href={sourcingApi.bomUrl(did, "csv", v)}>BOM CSV</a><a className="btn" href={sourcingApi.bomUrl(did, "xlsx", v)}>BOM XLSX</a></div>
      </div>
      <div className="card" style={{ padding: 4 }}><div className="sr-scroll"><table className="sr-bom">
        <thead><tr><th>Item</th><th aria-label="Preview">3D</th><th>Part</th><th className="num">Qty</th><th>Make / buy</th><th className="grp">Supplier</th><th>Supplier P/N</th><th className="num">Unit price</th><th className="num">Lead (d)</th><th className="num">MOQ</th><th className="num">Alternates</th><th>Status</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.part_no}><td className="mono muted">{r.item}</td>
            <td className="pt-cell"><PartThumb glbUrl={`/api/designs/${did}/glb`} partNo={r.mirror_of ?? r.part_no} size={36} partClass={r.kind} name={r.label ?? r.name} eager /></td><td className="name"><b>{r.label ?? r.name}</b><div className="muted mono">{r.part_no}</div>
              {r.mirror_of && <div className="muted" style={{ fontSize: 11 }} title={r.hand_rule_id ?? undefined}>mirror image of {r.mirror_of}</div>}</td><td className="num">{r.qty}</td>
            <td><span className={"chip " + (r.make_buy === "Buy" ? "" : "accent")}>{r.make_buy}</span></td>
            <td className="grp">{r.make_buy === "Buy" ? dash(r.supplier) : <span className="muted">-</span>}</td>
            <td className="mono">{r.make_buy === "Buy" ? dash(r.supplier_pn) : ""}</td>
            <td className="num">{r.make_buy === "Buy" && r.supplier ? fmtPrice(r) : ""}</td>
            <td className="num">{r.make_buy === "Buy" ? dash(r.lead_time_days) : ""}</td><td className="num">{r.make_buy === "Buy" ? dash(r.moq) : ""}</td>
            <td className="num">{r.alternates_count == null ? "" : r.alternates_count}</td>
            <td>{r.sourcing_status && <span className={"chip " + (STATUS_CHIP[r.sourcing_status] ?? "")}>{r.sourcing_status}</span>}</td></tr>))}
        </tbody></table></div></div>
      {b?.active && (
        <div className="grid2">
          <div className="card flat"><h2>Sourcing findings ({b.findings.length})</h2>
            {b.findings.length === 0 && <p className="muted">No sourcing finding for the recorded data.</p>}
            {b.findings.map((f, i) => <div className="sr-finding" key={i}><span className="chip warn">{f.status}</span><div><b>{f.message}</b><div className="muted"><code>{f.rule_id}</code> v{f.rule_version} - {f.suggested_fix}</div></div></div>)}
            {b.notes.map((n, i) => <div className="alert" key={i}>{n}</div>)}
            {b.placeholder_rules && <p className="muted" style={{ marginBottom: 0 }}>Thresholds come from sourcing.yaml and are PLACEHOLDER examples.</p>}</div>
          {b.purchased_cost && <div className="card flat"><h2>Purchased parts cost</h2>
            {Object.keys(b.purchased_cost.by_currency).length === 0 ? <p className="muted">No unit price is recorded for any bought-in item.</p>
              : Object.entries(b.purchased_cost.by_currency).map(([c, x]) => <div key={c} className="kpi" style={{ marginBottom: 8 }}><div className="eyebrow">per aircraft, {c}</div><div className="v">{x}</div></div>)}
            <p className="muted">{b.purchased_cost.note}</p>
            {b.purchased_cost.unpriced.length > 0 && <><h3>{b.purchased_cost.unpriced_label} ({b.purchased_cost.unpriced.length})</h3>
              <ul className="muted" style={{ margin: 0, paddingLeft: 18 }}>{b.purchased_cost.unpriced.map((u) => <li key={u.item_key}>{u.name} x{u.qty} <code>{u.item_key}</code></li>)}</ul></>}</div>}
        </div>)}
    </div>
  );
}
