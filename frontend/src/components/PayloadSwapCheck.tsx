import { useState } from "react";
import { Finding, Status, SwapReport, payloadApi } from "../payloadApi";
import "./payload.css";

const chip = (s: string) => (s === "PASS" ? "ok" : s === "WARN" || s === "INFO" ? "warn" : s === "FAIL" ? "bad" : "");
const f1 = (v: number | null | undefined) => (v == null ? "-" : v.toFixed(1));
const f2 = (v: number | null | undefined) => (v == null ? "-" : v.toFixed(2));
const CHECK_LABEL: Record<string, string> = { cg_envelope: "CG envelope", cg_lateral: "CG lateral", design_target: "CG target", mass: "All-up mass", mass_limit: "Interface mass range", bay_fit: "Bay fit", connector_compat: "Connectors" };

/** The CG across the swap range: envelope, warn margin, target band, base CG, the min..max range and each named option on one X axis (mm, nose on the left). */
export function SwapBar({ r }: { r: SwapReport }) {
  const rg = r.range;
  const e = r.envelope;
  const pts: number[] = [r.base.cg_mm[0], ...r.table.map((t) => t.cg_mm[0])];
  if (e.forward_x_mm != null && e.aft_x_mm != null) pts.push(e.forward_x_mm, e.aft_x_mm);
  if (r.design_target) pts.push(...r.design_target.band_x_mm);
  const lo0 = Math.min(...pts), hi0 = Math.max(...pts), pad = Math.max((hi0 - lo0) * 0.1, 5);
  const a = lo0 - pad, z = hi0 + pad;
  const pos = (v: number) => `${((v - a) / (z - a)) * 100}%`;
  const w = (p: number, q: number) => `${((q - p) / (z - a)) * 100}%`;
  const state = (s: string) => (s === "PASS" ? "ok" : s === "FAIL" ? "bad" : "warn2");
  const ends = r.table.filter((t) => t.kind !== "option");
  const rangeState = rg?.stays_in_envelope === false ? "bad" : rg?.stays_inside_warn_margin === false || rg?.stays_in_target_band === false ? "warn2" : "ok";
  const pct = (x: number) => (r.mac ? ((x - r.mac.le_x_mm) / r.mac.length_mm * 100).toFixed(1) + "%" : "");
  return (
    <div className="psbar" data-testid="swap-bar" role="img"
      aria-label={rg ? `CG moves from x ${f1(rg.cg_x_max_mm)} to ${f1(rg.cg_x_min_mm)} mm across the swap range; envelope ${f1(e.forward_x_mm)} to ${f1(e.aft_x_mm)} mm` : "CG across the swap range"}>
      <div className="track">
        {e.forward_x_mm != null && e.aft_x_mm != null && <span className="env" style={{ left: pos(e.forward_x_mm), width: w(e.forward_x_mm, e.aft_x_mm) }} title={`CG envelope ${e.rule_id}: ${e.forward_limit_pct_mac}-${e.aft_limit_pct_mac}% MAC`} />}
        {r.design_target && <span className="tol" style={{ left: pos(r.design_target.band_x_mm[0]), width: w(r.design_target.band_x_mm[0], r.design_target.band_x_mm[1]) }} title={`Design CG target tolerance band (${r.design_target.rule_id})`} />}
        {rg && <span className={"range " + rangeState} style={{ left: pos(rg.cg_x_min_mm), width: w(rg.cg_x_min_mm, Math.max(rg.cg_x_max_mm, rg.cg_x_min_mm + 0.0001)) }} title="CG range from the lightest to the heaviest payload" />}
        <span className="pt base" style={{ left: pos(r.base.cg_mm[0]) }} title={`Aircraft without the swap payload: x ${f1(r.base.cg_mm[0])} mm`} />
        {r.table.filter((t) => t.kind === "option").map((t) => <span key={t.case} className={"pt opt " + state(t.checks.cg_envelope?.status ?? "WARN")} style={{ left: pos(t.cg_mm[0]) }} title={`${t.case}: x ${f1(t.cg_mm[0])} mm`} />)}
        {ends.map((t) => <span key={t.case} className={"pt " + state(t.checks.cg_envelope?.status ?? "WARN")} style={{ left: pos(t.cg_mm[0]) }} title={`${t.case}: x ${f1(t.cg_mm[0])} mm`} />)}
      </div>
      <div className="scale">
        {e.forward_x_mm != null && <span style={{ left: pos(e.forward_x_mm) }}>fwd limit {f1(e.forward_x_mm)}</span>}
        {e.aft_x_mm != null && <span style={{ left: pos(e.aft_x_mm) }}>aft limit {f1(e.aft_x_mm)}</span>}
        {ends.map((t) => <span key={t.case} className="lo" style={{ left: pos(t.cg_mm[0]) }}>{t.kind === "min" ? "min" : "max"} {f1(t.cg_mm[0])}{r.mac ? ` (${pct(t.cg_mm[0])})` : ""}</span>)}
      </div>
      <div className="legend muted">
        <span><i className="sw env" /> CG envelope ({e.rule_id})</span>
        {r.design_target && <span><i className="sw tol" /> target tolerance band</span>}
        <span><i className="sw rng" /> CG range, lightest to heaviest payload</span>
        <span><i className="sw base" /> without the swap payload</span>
        {r.table.some((t) => t.kind === "option") && <span><i className="sw opt" /> named options</span>}
        <span>x in mm, nose on the left</span>
      </div>
    </div>
  );
}

function Kpi({ label, v, sub, st }: { label: string; v: string; sub?: string; st?: Status | null }) {
  return <div className="kpi"><div className="eyebrow">{label}</div><div className="v">{v}</div>{sub && <div className={"s " + (st ? chip(st) : "")}>{sub}</div>}</div>;
}

const FindRow = ({ f }: { f: Finding }) => (
  <div className="ps-find"><span className={"chip " + chip(f.status)}>{f.status}</span>
    <div>{f.message}{f.case && <span className="muted"> ({f.case})</span>}{f.suggested_fix && <div className="muted">{f.suggested_fix}</div>}<span className="id">{f.rule_id ?? "-"}{f.rule_version != null ? ` v${f.rule_version}` : ""} - {f.check}</span></div></div>
);

export default function PayloadSwapCheck({ r, did }: { r: SwapReport; did: number }) {
  const [all, setAll] = useState(false);
  const rg = r.range;
  const checks = Array.from(new Set(r.table.flatMap((t) => Object.keys(t.checks))));
  const fs = r.findings.filter((f) => !f.check.startsWith("flag."));
  const shown = all ? fs : fs.filter((f) => f.status !== "PASS");
  return (
    <div data-testid="swap-result">
      <div className={"alert " + chip(r.verdict)} role="status" data-testid="swap-verdict">
        <b>Swap check: {r.verdict}</b>
        {rg && <> - the CG {rg.stays_in_envelope === true ? "stays inside the envelope across the whole swap range" : rg.stays_in_envelope === false ? "leaves the envelope somewhere in the swap range" : "cannot be placed in the envelope (no wing MAC)"}.</>}
        {r.required_checks_not_pass.length > 0 && <> Required checks not at PASS: {r.required_checks_not_pass.map((c) => CHECK_LABEL[c] ?? c).join(", ")}.</>}
        <span className="muted"> {r.applied}</span>
      </div>
      <div className="ps-kpis">
        <Kpi label="CG shift over the range" v={rg ? `${f1(Math.abs(rg.shift_mm))} mm` : "-"} sub={rg?.shift_pct_mac != null ? `${f2(Math.abs(rg.shift_pct_mac))}% MAC (${f1(rg.cg_pct_mac_min)} to ${f1(rg.cg_pct_mac_max)}% MAC)` : "no wing MAC"} />
        <Kpi label="Without the swap payload" v={`${f1(r.base.total_mass_g)} g`} sub={`CG x ${f1(r.base.cg_mm[0])} mm${r.base.cg_pct_mac != null ? ` (${f1(r.base.cg_pct_mac)}% MAC)` : ""}${r.base.replaced_point_mass ? `; replaced '${r.base.replaced_point_mass.name}'` : ""}`} />
        <Kpi label="Max payload at the mass limit" v={`${f1(r.allowed_payload_mass.mass_limit_max_payload_g)} g`} sub={`${r.envelope.mass_rule_id ?? "BAL-MASS-001"}: ${r.envelope.max_total_mass_g} g all-up`} />
        <Kpi label="Battery travel to compensate" v={r.tray.travel_needed_mm != null ? `${f1(r.tray.travel_needed_mm)} mm` : "-"} st={r.tray.status as Status}
          sub={r.tray.travel_limit_mm != null ? `limit ${r.tray.travel_limit_mm} mm (${r.tray.rule_id})` : r.tray.text} />
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>CG across the swap range</h3>
        <SwapBar r={r} />
        {rg && <p className="muted" style={{ marginBottom: 0 }}>{rg.monotone_note} The bar shows the check only; nothing is moved.</p>}
      </div>

      <div className="card ps-table">
        <h3 style={{ marginTop: 0 }}>Options and verdicts</h3>
        <table data-testid="swap-table"><thead><tr><th>Case</th><th className="num">Payload g</th><th className="num">All-up g</th><th className="num">CG x mm</th><th className="num">CG % MAC</th>
          {checks.map((c) => <th key={c}>{CHECK_LABEL[c] ?? c}</th>)}<th>Verdict</th><th>Battery move</th><th>Ballast</th><th>Rules</th></tr></thead><tbody>
          {r.table.map((t) => (
            <tr key={t.case} className={t.kind} data-testid="swap-row">
              <td className="case">{t.case}{t.kind !== "option" && <span className="muted"> ({t.kind === "min" ? "range minimum" : "range maximum"})</span>}</td>
              <td className="num">{f1(t.mass_g)}</td><td className="num">{f1(t.total_mass_g)}</td><td className="num">{f1(t.cg_mm[0])}</td><td className="num">{t.cg_pct_mac == null ? "-" : f2(t.cg_pct_mac)}</td>
              {checks.map((c) => <td key={c}>{t.checks[c] ? <span className={"chip " + chip(t.checks[c].status)} title={t.checks[c].rule_id ?? ""}>{t.checks[c].status}</span> : "-"}</td>)}
              <td><span className={"chip " + chip(t.verdict)}>{t.verdict}</span></td>
              <td className="num">{t.tray ? (t.tray.compensation_needed ? `${t.tray.move_mm >= 0 ? "+" : ""}${f1(t.tray.move_mm)} mm` : "none") : "-"}</td>
              <td className="num">{t.ballast ? (t.ballast.needed ? (t.ballast.possible ? `${f1(t.ballast.mass_g)} g` : "not possible") : "none") : "-"}</td>
              <td className="ps-rules">{t.rule_ids.join(", ")}</td>
            </tr>))}
        </tbody></table>
      </div>

      <div className="grid2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Allowed payload mass at the mount (x {f1(r.allowed_payload_mass.mount_x_mm)} mm)</h3>
          <table><thead><tr><th>Band</th><th className="num">Min g</th><th className="num">Max g</th><th>Covers range</th></tr></thead><tbody>
            {r.allowed_payload_mass.per_band.map((b) => (
              <tr key={b.name}><td>{b.name}<div className="ps-rules">{b.rule_id} - x {f1(b.band_x_mm[0])} to {f1(b.band_x_mm[1])} mm</div></td>
                <td className="num">{b.feasible ? f1(b.min_g) : "-"}</td><td className="num">{!b.feasible ? "none" : b.unbounded ? "no limit (mass limit only)" : f1(b.max_g)}</td>
                <td>{b.covers_swap_range == null ? "-" : <span className={"chip " + (b.covers_swap_range ? "ok" : "warn")}>{b.covers_swap_range ? "yes" : "no"}</span>}</td></tr>))}
          </tbody></table>
          <p className="muted">Inverse of the CG formula at the mount; everything else fixed. The aircraft mass limit caps it at {f1(r.allowed_payload_mass.mass_limit_max_payload_g)} g.</p>
        </div>
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Battery tray and ballast (suggestions)</h3>
          <p><span className={"chip " + chip(r.tray.status)}>{r.tray.status}</span> {r.tray.text}</p>
          <p><span className={"chip " + chip(r.ballast.status)}>{r.ballast.status}</span> {r.ballast.text}</p>
          <p className="muted">{r.tray.note} Rules {r.tray.rule_id}, {r.ballast.rule_id}.</p>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Connectors (payload side vs aircraft side)</h3>
        <div className="ps-table"><table><thead><tr><th>Slot</th><th>Connector</th><th>Role</th><th className="num">Current A</th><th className="num">Catalogue rating A</th><th>Aircraft slot</th><th>Status</th></tr></thead><tbody>
          {r.table[0].connectors.map((c) => (
            <tr key={c.slot_id}><td>{c.slot_id}</td><td>{c.connector_id}<div className="ps-rules">{c.connector_rule_id}</div></td><td>{c.role}</td><td className="num">{c.current_a ?? "-"}</td>
              <td className="num">{c.rating_a ?? "unknown"}</td><td>{c.aircraft_slot_id ?? "no match"}</td><td><span className={"chip " + chip(c.status)}>{c.status}</span></td></tr>))}
        </tbody></table></div>
        {(r.protocol_tag || r.bus_tag) && <p className="muted">Tags (metadata only): {[r.protocol_tag, r.bus_tag].filter(Boolean).join(", ")}. {r.tags_note}</p>}
      </div>

      <div className="card">
        <div className="row between"><h3 style={{ margin: 0 }}>Findings</h3>
          <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />show PASS too</label></div>
        {shown.length === 0 ? <p className="muted">No findings other than PASS.</p> : shown.map((f, i) => <FindRow key={i} f={f} />)}
      </div>

      <div className="card" data-testid="swap-flags">
        <h3 style={{ marginTop: 0 }}>Engineer checklist (never PASS)</h3>
        <p className="muted">These topics are not analysed by this software. Each needs an engineer sign-off for the real payload.</p>
        {r.flags.map((f) => <div className="ps-find" key={f.topic}><span className={"chip " + chip(f.status)}>{f.status}</span><div>{f.text}<span className="id" style={{ display: "block" }}>{f.rule_id} - sign-off: {f.required_signoff_role}</span></div></div>)}
      </div>

      <p className="muted">{r.disclaimer}</p>
      <p className="muted mono">Input hash {r.input_hash} - rule set {r.ruleset_id}{r.placeholder_rules.length ? ` - placeholder files: ${r.placeholder_rules.join(", ")}` : ""} -{" "}
        <a href={payloadApi.reportUrl(did, "md")}>report (md)</a> - <a href={payloadApi.reportUrl(did, "csv")}>table (csv)</a></p>
    </div>
  );
}
