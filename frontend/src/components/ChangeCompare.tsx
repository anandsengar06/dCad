// Comparison tables for design version N vs N+1: geometry, mass / CG, findings, BOM and cost, tooling, stale documents, carry-over offers.
// Pure view of the server's comparison (every row carries its CHG-* / original rule id); the carry-over confirm is a person's action.
import { useEffect, useState } from "react";
import type { CarryOffer, CarryOver, Comparison, Delta } from "../changeApi";
import "./changereq.css";

const fmt = (v: unknown, n = 2) => (v === null || v === undefined || v === "" ? "-" : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: n }) : String(v));
const sign = (v: number | null | undefined, n = 2) => (v === null || v === undefined ? "-" : `${v > 0 ? "+" : ""}${fmt(v, n)}`);
const St = ({ s }: { s: string }) => <span className={"cc-st " + s}>{s.replace(/_/g, " ").toLowerCase()}</span>;
const Rule = ({ id }: { id?: string | null }) => (id ? <code className="cc-small">{id}</code> : <span className="muted">-</span>);

function Sec({ title, rule, children, id }: { title: string; rule?: string; children: React.ReactNode; id?: string }) {
  return <section className="cc-sec" id={id}><h3>{title} {rule && <Rule id={rule} />}</h3>{children}</section>;
}
const Empty = ({ text }: { text: string }) => <p className="muted">{text}</p>;

function partChange(c: Record<string, any>): string {
  const bits: string[] = [];
  if (c.volume_cm3) bits.push(`volume ${sign(c.volume_cm3.delta_pct, 1)} %`);
  if (c.mass_g) bits.push(`mass ${sign(c.mass_g.delta, 1)} g`);
  if (c.bbox_mm) bits.push(`bbox moved up to ${fmt(c.bbox_mm.max_delta_mm, 1)} mm`);
  if (c.centroid_mm) bits.push(`centroid moved ${fmt(c.centroid_mm.max_delta_mm, 1)} mm`);
  for (const k of ["material_id", "process", "kind", "qty"]) if (c[k]) bits.push(`${k.replace("_id", "")} ${fmt(c[k].a)} to ${fmt(c[k].b)}`);
  if (c.features) bits.push(`features +${(c.features.added_rule_ids ?? []).length} / -${(c.features.removed_rule_ids ?? []).length}`);
  return bits.join("; ");
}

export function CarryList({ co, onConfirm, busy, disabled, disabledWhy }: { co: CarryOver; onConfirm: (items: { store: string; part_no: string }[], note: string) => void; busy: boolean; disabled?: boolean; disabledWhy?: string }) {
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [note, setNote] = useState("");
  const key = co.offers.map((o) => o.id + o.state).join("|");
  useEffect(() => setSel({}), [key]);                      // nothing is ticked for the person: they choose (CHG-CAR-001: a person confirms)
  const open = co.offers.filter((o) => o.state !== "already_present");
  const picked = open.filter((o) => sel[o.id]);
  const label = (o: CarryOffer) => Object.entries(o.choice).map(([k, v]) => `${k}: ${fmt(v)}`).join(", ") || "(no fields)";
  return (
    <div id="carry-over">
      <p className="muted">Accepted choices of the old version that apply unchanged to unchanged part numbers. Nothing is applied until you tick items and confirm. The app does not decide acceptance.</p>
      {co.offers.length === 0 ? <Empty text="No accepted choices to carry over (none recorded on the base version, or every part changed)." /> : (
        <div className="cc-scroll"><table className="cc-carry" aria-label="Carry-over offers">
          <thead><tr><th><span className="sr-only">Pick</span></th><th>Store</th><th>Part</th><th>Choice to carry</th><th>State</th><th>Rule</th></tr></thead>
          <tbody>{co.offers.map((o) => (
            <tr key={o.id}>
              <td><input type="checkbox" aria-label={`Carry ${o.store} choice of ${o.part_no}`} disabled={o.state === "already_present" || disabled} checked={!!sel[o.id]} onChange={(e) => setSel({ ...sel, [o.id]: e.target.checked })} /></td>
              <td>{o.store}</td><td>{o.part_no}{o.within_tolerance_only && <div className="muted cc-small">geometry within tolerance</div>}{o.qty_changed && <div className="muted cc-small">quantity differs</div>}</td>
              <td>{label(o)}{o.state === "overwrites_existing" && <div className="cc-small" style={{ color: "var(--warn)" }}>replaces the choice already on N+1: {Object.entries(o.existing_on_new ?? {}).map(([k, v]) => `${k}: ${fmt(v)}`).join(", ")}</div>}</td>
              <td><span className={"chip " + (o.state === "already_present" ? "ok" : o.state === "overwrites_existing" ? "warn" : "")}>{o.state.replace(/_/g, " ")}</span></td>
              <td><Rule id={o.rule_id} /></td>
            </tr>))}</tbody></table></div>)}
      {co.withheld.length > 0 && (
        <details style={{ marginTop: 8 }}><summary>{co.withheld.length} choice(s) not offered</summary>
          <ul>{co.withheld.map((w, i) => <li key={i}><b>{w.store}</b> {w.part_no ?? "(design)"}: {w.reason} <Rule id={w.rule_id} /></li>)}</ul></details>)}
      {open.length > 0 && (
        <div className="row" style={{ marginTop: 10, flexWrap: "wrap" }}>
          <input aria-label="Note for the record" placeholder="Note for the record (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
          <button className="sm" onClick={() => setSel(Object.fromEntries(open.map((o) => [o.id, true])))} disabled={disabled}>Tick all</button>
          <button className="primary" disabled={busy || disabled || picked.length === 0} onClick={() => onConfirm(picked.map((o) => ({ store: o.store, part_no: o.part_no })), note)}>
            Confirm carry-over of {picked.length} choice{picked.length === 1 ? "" : "s"}</button>
          {disabled && disabledWhy && <span className="muted cc-small">{disabledWhy}</span>}
        </div>)}
    </div>
  );
}

const Row3 = ({ label, d, unit, n = 2 }: { label: string; d?: Delta; unit?: string; n?: number }) => d ? (
  <tr><th scope="row">{label}</th><td className="cc-num">{fmt(d.a, n)}{unit}</td><td className="cc-num">{fmt(d.b, n)}{unit}</td><td className="cc-num">{sign(d.delta, n)}{unit}{d.delta_pct != null ? ` (${sign(d.delta_pct, 1)} %)` : ""}</td></tr>) : null;

export default function ChangeCompare({ c, carry }: { c: Comparison; carry?: React.ReactNode }) {
  const changedParts = c.parts.rows.filter((r) => r.status !== "unchanged");
  const m = c.mass_cg;
  const stale = c.documents.documents.filter((d) => d.status === "OUT_OF_DATE");
  return (
    <div>
      <p className="cc-small muted" style={{ margin: "0 0 6px" }}>Comparison hash <span className="cc-hash">{c.comparison_sha}</span> - rules {c.rule_ids.join(", ")}</p>
      <ul aria-label="Summary">{c.summary.findings.map((f, i) => (
        <li key={i}><span className={"chip " + (f.status === "FAIL" ? "bad" : f.status === "WARN" ? "warn" : f.status === "PASS" ? "ok" : "")}>{f.status}</span> <Rule id={f.rule_id} /> {f.message}</li>))}</ul>

      <Sec title="Geometry" rule={c.parts.rule_id}>
        <p className="muted cc-small">{Object.entries(c.parts.counts).map(([k, v]) => `${v} ${k}`).join(", ")}. Tolerances: volume {c.parts.tolerances.part_volume_tol_pct} %, position {c.parts.tolerances.part_position_tol_mm} mm.</p>
        {changedParts.length === 0 ? <Empty text="No part differs beyond the tolerances." /> : (
          <div className="cc-scroll"><table aria-label="Parts that differ"><thead><tr><th>Part</th><th>Status</th><th>What changed</th></tr></thead>
            <tbody>{changedParts.map((r) => (
              <tr key={r.part_no}><td><b>{r.part_no}</b><div className="muted cc-small">{r.name}</div></td><td><St s={r.status} /></td>
                <td>{r.status === "added" ? `new, mass ${fmt(r.mass_g_b, 1)} g` : r.status === "removed" ? `gone, mass ${fmt(r.mass_g_a, 1)} g` : partChange(r.changes)}</td></tr>))}</tbody></table></div>)}
        {c.options.length > 0 && <p className="cc-small">Options that differ: {c.options.map((o) => o.option).join(", ")}.</p>}
      </Sec>

      <Sec title="Mass and CG" rule={m.rule_id}>
        {!m.available ? <div className="alert warn">Not available: {m.reason?.code} {m.reason?.message} {m.reason?.hint}</div> : (
          <div className="cc-scroll"><table aria-label="Mass and CG"><thead><tr><th /><th className="cc-num">N</th><th className="cc-num">N+1</th><th className="cc-num">Delta</th></tr></thead>
            <tbody><Row3 label="Total mass" d={m.total_mass_g} unit=" g" n={1} /><Row3 label="CG x" d={m.cg_x_mm} unit=" mm" /><Row3 label="CG y" d={m.cg_y_mm} unit=" mm" />
              <Row3 label="CG z" d={m.cg_z_mm} unit=" mm" /><Row3 label="CG % MAC" d={m.cg_pct_mac} unit=" %" /></tbody></table></div>)}
        {m.note && <p className="muted cc-small">{m.note}</p>}
        {m.findings.map((f, i) => <div key={i} className="alert warn"><Rule id={f.rule_id} /> {f.message}</div>)}
      </Sec>

      <Sec title="Findings delta">
        <div className="cc-scroll"><table aria-label="Checks per version" data-testid="cc-checks"><thead><tr><th>Checks ({c.findings.scope ?? "design"})</th><th className="cc-num">PASS</th><th className="cc-num">REVIEW</th><th className="cc-num">FAIL</th><th>Balance</th></tr></thead>
          <tbody>{([["N", c.findings.counts_a, c.findings.balance_a], ["N+1", c.findings.counts_b, c.findings.balance_b]] as const).map(([k, n, b]) => (
            <tr key={k}><th scope="row">{k}</th><td className="cc-num">{n.PASS ?? 0}</td><td className="cc-num">{n.WARN ?? 0}</td><td className="cc-num">{n.FAIL ?? 0}</td>
              <td>{!b ? <span className="muted">not included</span> : b.status === "checked" ? "included" : <span className="chip warn" title={b.error ?? ""}>balance not checked: {b.code ?? "UNKNOWN"}</span>}</td></tr>))}</tbody></table></div>
        {c.findings.new.length + c.findings.resolved.length + c.findings.changed.length === 0 ? <Empty text="No FAIL or WARN appeared, disappeared or changed." /> : (
          <div className="cc-scroll"><table aria-label="Findings delta"><thead><tr><th>Change</th><th>Status</th><th>Rule</th><th>Check / part</th><th>Message</th></tr></thead>
            <tbody>
              {c.findings.new.map((f, i) => <tr key={"n" + i}><td><St s="new" /></td><td>{f.status}</td><td><Rule id={f.rule_id} /></td><td>{f.check}{f.part_no ? ` (${f.part_no})` : ""}</td><td>{f.message}</td></tr>)}
              {c.findings.changed.map((f, i) => <tr key={"c" + i}><td><St s="changed" /></td><td>{f.status_a} to {f.status_b}</td><td><Rule id={f.rule_id} /></td><td>{f.check}{f.part_no ? ` (${f.part_no})` : ""}</td><td>{f.message}</td></tr>)}
              {c.findings.resolved.map((f, i) => <tr key={"r" + i}><td><St s="removed" /> resolved</td><td>{f.status} to {f.now ?? "gone"}</td><td><Rule id={f.rule_id} /></td><td>{f.check}{f.part_no ? ` (${f.part_no})` : ""}</td><td>{f.message}</td></tr>)}
            </tbody></table></div>)}
      </Sec>

      <Sec title="Bill of materials and cost">
        {c.bom.rows.filter((r) => r.status !== "unchanged").length === 0 ? <Empty text="The BOM is unchanged." /> : (
          <div className="cc-scroll"><table aria-label="BOM delta"><thead><tr><th>Part</th><th>Status</th><th className="cc-num">Qty N</th><th className="cc-num">Qty N+1</th><th>Changes (incl. sourcing columns)</th></tr></thead>
            <tbody>{c.bom.rows.filter((r) => r.status !== "unchanged").map((r) => (
              <tr key={r.part_no}><td>{r.part_no}<div className="muted cc-small">{r.name}</div></td><td><St s={r.status} /></td><td className="cc-num">{fmt(r.qty_a, 0)}</td><td className="cc-num">{fmt(r.qty_b, 0)}</td>
                <td>{Object.entries(r.changes).map(([k, v]) => `${k}: ${fmt(v.a)} to ${fmt(v.b)}`).join("; ")}</td></tr>))}</tbody></table></div>)}
        {c.cost.per_currency.length === 0 ? <p className="muted">{c.cost.note || "No recorded prices: no cost delta is given."}</p> : (
          <div className="cc-scroll"><table aria-label="Cost delta"><thead><tr><th>Currency</th><th className="cc-num">N</th><th className="cc-num">N+1</th><th className="cc-num">Delta</th></tr></thead>
            <tbody>{c.cost.per_currency.map((x) => <tr key={x.currency}><td>{x.currency}</td><td className="cc-num">{fmt(x.a)}</td><td className="cc-num">{fmt(x.b)}</td><td className="cc-num">{sign(x.delta)}</td></tr>)}</tbody></table>
            <p className="muted cc-small">{c.cost.basis}. Purchased parts without a recorded price: {[...new Set([...c.cost.unpriced_purchased_parts_a, ...c.cost.unpriced_purchased_parts_b])].join(", ") || "none"}.</p></div>)}
      </Sec>

      <Sec title="Tooling and process" rule={c.tooling.rule_id}>
        <p className="muted cc-small">{c.tooling.tool_count_a} tools in N, {c.tooling.tool_count_b} in N+1; {c.tooling.unaffected_tool_count} unaffected. {c.tooling.eur_values_reported ? "" : "No EUR values are reported (rule policy)."}</p>
        {c.tooling.pending_choices.length > 0 && <p className="muted cc-small">{c.tooling.pending_choices.length} tool(s) are not listed as changes: {c.tooling.pending_choices.map((x) => x.tool_id).join(", ")} - the part is unchanged but its accepted choice exists on only one version (see carry-over).</p>}
        {c.tooling.affected.length === 0 ? <Empty text="No tool is affected." /> : (
          <div className="cc-scroll"><table aria-label="Tooling delta"><thead><tr><th>Tool</th><th>Kind</th><th>Status</th><th>Why</th>{c.tooling.eur_values_reported && <th className="cc-num">Rework EUR</th>}</tr></thead>
            <tbody>{c.tooling.affected.map((t) => <tr key={t.tool_id}><td><b>{t.tool_id}</b></td><td>{t.kind} ({t.family})</td><td><St s={t.status} /></td><td>{t.reason}</td>{c.tooling.eur_values_reported && <td className="cc-num">{fmt(t.rework_cost_eur)}</td>}</tr>)}</tbody></table></div>)}
      </Sec>

      <Sec title="Documents that are now out of date" rule={c.documents.rule_id} id="documents">
        <p className="muted cc-small">{stale.length} of {c.documents.documents.length} documents depend on an input that changed ({Object.keys(c.documents.changed_inputs).join(", ") || "none"}). Released versions are frozen and are never altered.</p>
        <div className="cc-scroll"><table aria-label="Document staleness"><thead><tr><th>Document</th><th>Status</th><th>Because</th></tr></thead>
          <tbody>{c.documents.documents.map((d) => <tr key={d.id}><td>{d.label}<div className="muted cc-small">{d.id}</div></td><td><St s={d.status} /></td>
            <td>{d.status === "UP_TO_DATE" ? <span className="muted">inputs unchanged</span> : d.reasons.slice(0, 3).map((r) => r.detail).join("; ") + (d.reasons.length > 3 ? ` (+${d.reasons.length - 3})` : "")}</td></tr>)}</tbody></table></div>
        {c.documents.released_packages.map((p) => (
          <div key={p.design_id} className="card soft" style={{ marginTop: 8 }}>
            <b>Released package of v{p.number}</b> <span className="chip">{p.state.toLowerCase()}</span> <span className="chip">frozen</span>
            <p className="muted cc-small" style={{ margin: "4px 0" }}>{p.note}</p>
            {p.files_to_reissue.length === 0 ? <span className="muted">No file needs reissue.</span> : <>Reissue from N+1: <ul>{p.files_to_reissue.map((f) => <li key={f.path}><code>{f.path}</code> ({f.document_id})</li>)}</ul></>}
            {p.unmapped_files.length > 0 && <p className="muted cc-small">Files not in the dependency map (judge by hand): {p.unmapped_files.join(", ")}</p>}
          </div>))}
      </Sec>

      <Sec title="Carry-over of accepted choices" rule={c.carry_over.rule_id}>{carry}</Sec>
      <p className="muted cc-small">{c.disclaimer}</p>
    </div>
  );
}
