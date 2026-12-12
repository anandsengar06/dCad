import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import HelpLink from "../components/HelpLink";
import { boardApi, type Board, type BoardDesign, type BoardRow } from "../boardApi";
import { parseError } from "../simple/plain";
import { PlainErrorBox, RULE_NOTE } from "../simple/shared";
import { useMode } from "../simple/mode";
import { boardQuery, checksText, checksTone, filtersFrom, mouldTone, perMonth, perMonthDetail, shopText, statusTone, type BoardFilters } from "./words";
import "./board.css";

/** Batch status board (docs/USER_GUIDE.md, Batch status board): every part of the made designs with its process, material, status,
 *  planned monthly quantity, rule-check counts, mould pack status and shop-floor progress. Read-only: nothing here changes a design.
 *  Simple mode: the plain columns in big type (cards on a phone); Advanced: more columns and every rule id. Filters live in the address. */
export default function BatchBoard() {
  const adv = useMode((m) => m.advanced);
  const [sp, setSp] = useSearchParams();
  const f = useMemo(() => filtersFrom(sp), [sp]);
  const [qDraft, setQDraft] = useState(f.q ?? "");
  useEffect(() => setQDraft(f.q ?? ""), [f.q]);
  const set = (patch: Partial<BoardFilters>) => setSp(new URLSearchParams(boardQuery({ ...f, ...patch }).slice(1)), { replace: true });
  useEffect(() => {                                     // search as you type, a quarter second after the last key
    if ((qDraft ?? "").trim() === (f.q ?? "").trim()) return;
    const t = window.setTimeout(() => set({ q: qDraft }), 250);
    return () => window.clearTimeout(t);
  }, [qDraft]); // eslint-disable-line react-hooks/exhaustive-deps
  const bq = useQuery({ queryKey: ["board", boardQuery(f)], queryFn: () => boardApi.get(f), retry: false, placeholderData: (prev) => prev });
  const b = bq.data;
  const designs = useMemo(() => new Map((b?.designs ?? []).map((d) => [d.id, d])), [b]);
  const filtered = !!(f.project_id || f.process || f.status || (f.q ?? "").trim());
  const reasons = useMemo(() => notSetReasons(b), [b]);

  return (
    <div className={"bb-wrap" + (adv ? " adv" : " simple")} data-testid="batch-board">
      <div className="eyebrow">Production</div>
      <h1>Batch status board</h1>
      <HelpLink to="batch-board" label="batch status board" />
      <p className="sm-note" role="note" data-testid="rule-note">{RULE_NOTE}</p>
      {b && <p className="bb-small muted" data-testid="bb-note">{b.note} Rule set {b.ruleset_id}{b.placeholder_rules ? " (PLACEHOLDER values)" : ""}.</p>}

      <section className="bb-filters" aria-label="Filters" data-testid="bb-filters">
        <label className="bb-field bb-search">Search
          <input type="search" value={qDraft} onChange={(e) => setQDraft(e.target.value)} maxLength={200} placeholder="Part number, name or material" data-testid="bb-search" /></label>
        <label className="bb-field">Process
          <select value={f.process ?? ""} onChange={(e) => set({ process: e.target.value })} data-testid="bb-process">
            <option value="">All processes</option>
            {b && Object.entries(b.labels.process).map(([k, l]) => <option key={k} value={k}>{cap(l)} ({b.facets.process[k as keyof Board["facets"]["process"]] ?? 0})</option>)}
          </select></label>
        <label className="bb-field">Status
          <select value={f.status ?? ""} onChange={(e) => set({ status: e.target.value })} data-testid="bb-status">
            <option value="">All statuses</option>
            {b && <option value="attention">Needs attention ({b.facets.attention})</option>}
            {b && Object.entries(b.labels.status).map(([k, l]) => <option key={k} value={k}>{l} ({b.facets.status[k as keyof Board["facets"]["status"]] ?? 0})</option>)}
          </select></label>
        {b && b.projects.length > 1 && <label className="bb-field">Project
          <select value={f.project_id ?? ""} onChange={(e) => set({ project_id: e.target.value ? Number(e.target.value) : null })} data-testid="bb-project">
            <option value="">All projects</option>
            {b.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select></label>}
        <label className="bb-field">Sort by
          <select value={f.sort ?? "part"} onChange={(e) => set({ sort: e.target.value })} data-testid="bb-sort">
            <option value="part">Project and part number</option><option value="name">Part name</option><option value="process">Process</option>
            <option value="status">Status</option><option value="monthly">Most per month first</option><option value="checks">Most problems first</option>
          </select></label>
        <div className="bb-actions">
          <a className="btn" href={boardApi.csvUrl(f)} download data-testid="bb-csv">Download CSV</a>
          {filtered && <button onClick={() => { setQDraft(""); setSp(new URLSearchParams(), { replace: true }); }} data-testid="bb-clear">Clear filters</button>}
        </div>
      </section>

      {bq.error && <PlainErrorBox err={parseError(bq.error, "The board could not be read.")} testid="bb-error"><button onClick={() => bq.refetch()}>Try again</button></PlainErrorBox>}
      {!b && !bq.error && <div className="sm-prog" role="status" data-testid="bb-wait"><div className="line">Reading the parts...</div><div className="bar" aria-hidden="true"><i className="run" /></div></div>}
      {b && <>
        <p className="bb-count" data-testid="bb-count" aria-live="polite">{b.count === b.total ? `${b.total} part${b.total === 1 ? "" : "s"}` : `${b.count} of ${b.total} parts`}
          {b.facets.attention > 0 && <> · <button className="sm-link" onClick={() => set({ status: "attention" })}>{b.facets.attention} need{b.facets.attention === 1 ? "s" : ""} attention</button></>}
          {bq.isFetching && <span className="muted"> · updating...</span>}</p>
        {b.total === 0 ? <p className="bb-empty" data-testid="bb-empty">Nothing to show yet. Confirm a file and make a design on a project page; its parts then appear here.</p>
          : b.count === 0 ? <p className="bb-empty" data-testid="bb-empty">No part matches these filters.</p>
          : <Table rows={b.rows} designs={designs} adv={adv} notSet={b.not_set} />}
        {reasons.length > 0 && <section className="bb-legend" aria-label="Why a value is not set" data-testid="bb-legend"><h2>Why a value says "not set" or "not checked yet"</h2>
          <ul>{reasons.map(([k, t]) => <li key={k}>{t}</li>)}</ul></section>}
      </>}
    </div>);
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function notSetReasons(b: Board | undefined): [string, string][] {
  if (!b) return [];
  const used = new Set<string>();
  for (const r of b.rows) {
    if (!r.material_id) used.add("material");
    const pm = perMonth(r);
    if (pm.why) used.add(pm.why);
    if (r.mould === "not_checked") used.add("mould_not_checked");
    if (r.process === "not_set") used.add("process");
  }
  if (b.designs.some((d) => d.shop.units > 0 && d.shop.complete == null)) used.add("shop_complete");
  return Object.entries(b.not_set).filter(([k]) => used.has(k));
}

function NotSet({ why, text = "not set" }: { why?: string; text?: string }) {
  return <span className="bb-notset" title={why}>{text}</span>;
}

function Table({ rows, designs, adv, notSet }: { rows: BoardRow[]; designs: Map<number, BoardDesign>; adv: boolean; notSet: Record<string, string> }) {
  return (
    <div className="bb-tablewrap">
      <table className="bb-table" data-testid="bb-table">
        <thead><tr>
          <th>Part</th><th>Process</th><th>Material</th><th>Status</th><th className="num">Per month</th>{adv && <th className="num">Per aircraft</th>}
          <th>Checks</th><th>Mould</th><th>Built</th>
        </tr></thead>
        <tbody>
          {rows.map((r) => <Row key={`${r.upload_id}-${r.design_id ?? 0}-${r.part_no}`} r={r} d={r.design_id ? designs.get(r.design_id) : undefined} adv={adv} notSet={notSet} />)}
        </tbody>
      </table>
    </div>);
}

function Row({ r, d, adv, notSet }: { r: BoardRow; d: BoardDesign | undefined; adv: boolean; notSet: Record<string, string> }) {
  const pm = perMonth(r);
  const where = `${r.project_name} · ${r.filename}${r.design_number ? ` · v${r.design_number}` : ""}`;
  return (
    <tr data-testid="bb-row" data-part={r.part_no} data-status={r.status} data-process={r.process}>
      <td data-label="Part" className="bb-part">
        <div className="bb-pno"><code>{r.part_no}</code></div>
        <div className="bb-name">{r.name}</div>
        <div className="bb-where muted">{r.design_id ? <Link to={`/designs/${r.design_id}`}>{where}</Link> : <Link to={`/projects/${r.project_id}`}>{where}</Link>}</div>
        {r.note && <div className="bb-rnote">{r.note}</div>}
      </td>
      <td data-label="Process">{r.process === "not_set" ? <NotSet why={notSet.process} /> : <span className="bb-proc">{r.process_label}</span>}
        {adv && <div className="bb-small muted">{r.process_detail}{r.process_rule_id ? <> <code>{r.process_rule_id}</code></> : null}</div>}</td>
      <td data-label="Material">{r.material_id ? <code>{r.material_id}</code> : <NotSet why={notSet.material} />}
        {adv && r.material_rule_id && <div className="bb-small"><code>{r.material_rule_id}</code></div>}</td>
      <td data-label="Status"><span className={"chip " + statusTone(r.status)} data-testid="bb-status-chip">{r.status_label}</span></td>
      <td data-label="Per month" className="num">{pm.set ? <b>{pm.text}</b> : <NotSet why={pm.why ? notSet[pm.why] : undefined} />}
        {adv && pm.set && <div className="bb-small muted">{perMonthDetail(r)}{r.quantity_rule_id ? <> <code>{r.quantity_rule_id}</code></> : null}</div>}</td>
      {adv && <td data-label="Per aircraft" className="num">{r.qty_per_aircraft ?? <NotSet why={notSet.qty} />}</td>}
      <td data-label="Checks">{r.status === "not_made" || r.status === "being_made" ? <span className="muted">-</span>
        : <span className={"chip " + checksTone(r.fail, r.warn)}>{checksText(r.fail, r.warn)}</span>}
        {adv && r.check_rule_ids.length > 0 && <div className="bb-rules">{r.check_rule_ids.map((x) => <code key={x}>{x}</code>)}</div>}
        {adv && r.other_checks.length > 0 && <div className="bb-small muted" title="Checks that do not come from a rule have no rule id">Not from a rule: {r.other_checks.join(", ")}</div>}</td>
      <td data-label="Mould">{r.mould === "not_moulded" ? <span className="muted">Not moulded</span>
        : r.mould === "not_checked" ? <NotSet why={notSet.mould_not_checked} text="Not checked yet" />
        : <span className={"chip " + mouldTone(r.mould)}>{r.mould_label}</span>}
        {adv && r.mould_rule_ids.length > 0 && <div className="bb-rules">{r.mould_rule_ids.map((x) => <code key={x}>{x}</code>)}</div>}</td>
      <td data-label="Built" className="bb-built">{d && r.design_id && (d.status === "ready" || d.status === "released" || d.status === "in_review" || d.status === "approved")
        ? <Link to={`/designs/${r.design_id}/shop-floor`} title="Open the shop-floor checklist (read-only here)">{shopText(d.shop)}</Link> : <span className="muted">-</span>}</td>
    </tr>);
}
