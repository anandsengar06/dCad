// Product variants from ONE source design: the Variants panel on the project page and the variant-set comparison page.
import { useTab } from "../useTab";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Design, Upload } from "../api";
import { balanceNote } from "../api";
import { useMe } from "../auth";
import { BomRow, DeltaRow, VariantRow, VariantSet, variantsApi, VFinding } from "../variantsApi";
import "./variants.css";

const fmt = (v: number | null | undefined, n = 1) => (v === null || v === undefined ? "-" : v.toLocaleString(undefined, { minimumFractionDigits: n, maximumFractionDigits: n }));
const sign = (v: number | null | undefined, n = 1, unit = "") => (v === null || v === undefined ? "" : `${v > 0 ? "+" : ""}${fmt(v, n)}${unit}`);
const errMsg = (e: unknown) => (e as { message?: string })?.message ?? String(e);

function useWho() {
  const { data: me } = useMe();
  const [who, setWho] = useState("");
  useEffect(() => { if (!who && me?.user && me.user.source !== "anonymous") setWho(me.user.display_name || me.user.username); }, [me, who]);
  return [who, setWho] as const;
}

// ------------------------------------------------------------------ panel on the project page
function CreateForUpload({ u, designs, pid }: { u: Upload; designs: Design[]; pid: number }) {
  const qc = useQueryClient();
  const { data: opts, error } = useQuery({ queryKey: ["variant-options", u.id], queryFn: () => variantsApi.options(u.id) });
  const [pick, setPick] = useState<Record<string, boolean>>({});
  const [base, setBase] = useState<string>("");
  const [name, setName] = useState("");
  const [who, setWho] = useWho();
  useEffect(() => {
    if (opts && Object.keys(pick).length === 0) {
      const p: Record<string, boolean> = {};
      opts.variants.forEach((v) => { p[v.id] = v.available && v.method !== "print"; });
      setPick(p);
    }
  }, [opts, pick]);
  const mine = designs.filter((d) => d.upload_id === u.id && d.status === "READY");
  const go = useMutation({
    mutationFn: () => variantsApi.create(u.id, { variants: Object.keys(pick).filter((k) => pick[k]), created_by: who.trim(), name: name.trim(),
                                                base_design_id: base ? Number(base) : null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["variant-sets", pid] }); qc.invalidateQueries({ queryKey: ["designs", pid] }); },
  });
  if (error) return <div className="alert bad">{errMsg(error)}</div>;
  if (!opts) return <span className="muted">Loading variant methods...</span>;
  const chosen = Object.keys(pick).filter((k) => pick[k]);
  return (
    <div className="vr-create">
      <div className="row between"><b>{u.filename}</b><span className="chip">{opts.source_kind === "assembly" ? "assembly: bodies mapped per variant" : "generated with the existing generators"}</span></div>
      <div className="vr-checks" role="group" aria-label={`Variants for ${u.filename}`}>
        {opts.variants.map((v) => (
          <label key={v.id} className={"vr-check" + (v.available ? "" : " off")} title={v.available ? v.description : v.reason}>
            <input type="checkbox" checked={!!pick[v.id]} disabled={!v.available} onChange={(e) => setPick({ ...pick, [v.id]: e.target.checked })} />
            <span><b>{v.display_name}</b> <span className="muted">{v.method} · suffix {v.part_suffix} · {v.rule_id}</span>
              {!v.available && <><br /><span className="vr-why">{v.reason}</span></>}</span>
          </label>))}
      </div>
      <div className="row">
        {opts.source_kind === "design" && <label>Shared inputs from{" "}
          <select value={base} onChange={(e) => setBase(e.target.value)} aria-label="Base design">
            <option value="">none (empty inputs)</option>
            {mine.map((d) => <option key={d.id} value={d.id}>design v{d.number} ({d.method})</option>)}
          </select></label>}
        <label>Set name <input value={name} onChange={(e) => setName(e.target.value)} placeholder={`${u.filename} variants`} aria-label="Variant set name" /></label>
        <label>Your name <input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Created by" /></label>
        <button className="accent" disabled={!chosen.length || !who.trim() || go.isPending} onClick={() => go.mutate()}>
          Create {chosen.length} variant{chosen.length === 1 ? "" : "s"}</button>
      </div>
      <p className="muted vr-note">Shared inputs ({opts.shared_inputs.join(", ")}) are copied from the base to every variant; the source upload is never changed.</p>
      {go.error && <div className="alert bad" role="alert">{errMsg(go.error)}</div>}
      {go.data && <div className="alert ok">Variant set <Link to={`/variant-sets/${go.data.id}`}>#{go.data.id} {go.data.name}</Link> created
        {go.data.designs.length ? <> - designs {go.data.designs.map((d) => `${d.variant} v${d.number}`).join(", ")} are generating.</> : "."}</div>}
    </div>
  );
}

export function VariantsPanel({ pid, uploads, designs }: { pid: number; uploads: Upload[]; designs: Design[] }) {
  const { data: sets } = useQuery({ queryKey: ["variant-sets", pid], queryFn: () => variantsApi.setsOfProject(pid) });
  const ready = uploads.filter((u) => u.status === "READY");
  return (
    <>
      <h2>Variants</h2>
      <div className="card vr-panel">
        <p className="muted" style={{ marginTop: 0 }}>One source design, several build variants (foam + injection-moulded plastic, composite, printed prototype) with the same
          interfaces, shared hardware and inputs. Rule checks and estimates only - not a structural analysis or certification.</p>
        {!ready.length ? <span className="muted">Confirm a file first; variants are made from a confirmed upload.</span> :
          ready.map((u) => <CreateForUpload key={u.id} u={u} designs={designs} pid={pid} />)}
        {!!sets?.length && <table className="vr-sets"><thead><tr><th>Set</th><th>Source</th><th>Variants</th><th>Reference</th><th>Record</th><th></th></tr></thead><tbody>
          {sets.map((s) => <tr key={s.id}><td><b>#{s.id}</b> {s.name}</td><td>upload {s.upload_id} <span className="muted">({s.source_kind})</span></td>
            <td>{s.variants.map((v) => <span key={v.id} className={"chip" + (v.diverged ? " warn" : "")} style={{ marginRight: 4 }}>{v.id}{v.diverged ? " · diverged" : ""}</span>)}</td>
            <td>{s.reference}</td><td>{s.record_entries} entr{s.record_entries === 1 ? "y" : "ies"}</td>
            <td><Link className="btn sm accent" to={`/variant-sets/${s.id}`}>Compare</Link></td></tr>)}
        </tbody></table>}
      </div>
    </>
  );
}

// ------------------------------------------------------------------ comparison page
function Delta({ v, level, n = 1, unit = "" }: { v: number | null | undefined; level?: string; n?: number; unit?: string }) {
  if (v === null || v === undefined) return null;
  const cls = level === "warn" ? "vr-d warn" : level === "same" ? "vr-d same" : v > 0 ? "vr-d up" : "vr-d down";
  return <span className={cls} title={level === "warn" ? "beyond the VAR-CMP-001 threshold" : "within the threshold"}>{level === "same" ? "=" : sign(v, n, unit)}</span>;
}

function Metrics({ vs }: { vs: VariantSet }) {
  const d: Record<string, DeltaRow> = Object.fromEntries(vs.deltas.map((x) => [x.key, x]));
  const rows: { label: string; cell: (r: VariantRow) => React.ReactNode }[] = [
    { label: "Design", cell: (r) => r.design_id ? <Link to={`/designs/${r.design_id}`}>v{r.number} (#{r.design_id})</Link> : <span className="muted">mapped bodies</span> },
    { label: "Status", cell: (r) => <><span className={"badge " + r.status}>{r.status}</span>{r.error && <div className="vr-why">{r.error.code}: {r.error.message}</div>}</> },
    { label: "Mass (g)", cell: (r) => <>{fmt(r.mass_g)} <Delta v={d[r.key]?.d_mass_g} level={d[r.key]?.levels?.mass} /> {d[r.key]?.d_mass_pct != null && r.key !== vs.reference && <span className="muted">({sign(d[r.key].d_mass_pct, 1, "%")})</span>}</> },
    { label: "CG x (mm)", cell: (r) => <>{fmt(r.cg_mm?.[0])} <Delta v={d[r.key]?.d_cg_x_mm} level={d[r.key]?.levels?.cg} /></> },
    { label: "CG % MAC", cell: (r) => <>{fmt(r.cg_pct_mac, 2)} <Delta v={d[r.key]?.d_cg_pct_mac} level={d[r.key]?.levels?.cg} n={2} /></> },
    { label: "Parts (per aircraft)", cell: (r) => <>{r.part_count ?? "-"} <span className="muted">({r.parts_per_aircraft ?? "-"})</span> <Delta v={d[r.key]?.d_part_count} level={d[r.key]?.levels?.parts} n={0} /></> },
    { label: "Process families", cell: (r) => Object.entries(r.process_families).sort().map(([k, n]) => <span key={k} className="chip vr-fam">{k.replace("_", " ")} {n}</span>) },
    { label: `Unit cost @ ${vs.volume_per_month.toLocaleString()}/month (EUR)`, cell: (r) => r.cost?.unit_eur?.[0] != null
        ? <>{fmt(r.cost.unit_eur[0], 2)} - {fmt(r.cost.unit_eur[1], 2)} <Delta v={d[r.key]?.d_cost_pct} level={d[r.key]?.levels?.cost} unit="%" />{r.cost.not_costed.length > 0 && <div className="muted vr-small">{r.cost.not_costed.length} not costed</div>}</>
        : <span className="muted">{r.cost_error ?? (vs.dfm ? "-" : "not computed")}</span> },
    { label: "Tooling (EUR)", cell: (r) => r.cost?.tooling_eur?.[0] != null ? `${fmt(r.cost.tooling_eur[0], 0)} - ${fmt(r.cost.tooling_eur[1], 0)}` : "-" },
    { label: "Checks P/W/F (design + balance)", cell: (r) => r.findings ? <><span className="badge PASS">{r.findings.PASS}</span> <span className="badge WARN">{r.findings.WARN}</span> <span className="badge FAIL">{r.findings.FAIL}</span>
        {r.findings.balance === undefined && r.method === "mapped" && <div className="muted vr-small">variant findings (no design)</div>}
        {balanceNote(r.findings) && <div className="chip warn vr-small" data-testid={`variant-balance-not-checked-${r.key}`} title={r.findings.balance_error ?? ""}>{balanceNote(r.findings)}</div>}</> : "-" },
    { label: "Balance suggestion", cell: (r) => <span className="vr-small">{r.balance?.suggestion?.text ?? r.balance?.no_mac_reason ?? r.balance_error?.message ?? "-"}</span> },
  ];
  return (
    <div className="vr-scroll"><table className="vr-cmp"><thead><tr><th></th>{vs.variants.map((r) => <th key={r.key}>
      {r.display_name}<div className="muted vr-small">{r.key} · {r.method} · -{r.part_suffix}{r.key === vs.reference ? " · reference" : ""}</div>
      {r.diverged && <span className="chip warn" title={r.diverge_reason ?? ""}>diverged{r.diverged_fields.length ? `: ${r.diverged_fields.join(", ")}` : ""}</span>}</th>)}</tr></thead>
      <tbody>{rows.map((m) => <tr key={m.label}><th scope="row">{m.label}</th>{vs.variants.map((r) => <td key={r.key}>{m.cell(r)}</td>)}</tr>)}</tbody></table></div>
  );
}

function Findings({ items }: { items: VFinding[] }) {
  const [onlyIssues, setOnly] = useState(false);
  const shown = items.filter((f) => !onlyIssues || f.status !== "PASS");
  return (
    <>
      <label className="row vr-small"><input type="checkbox" checked={onlyIssues} onChange={(e) => setOnly(e.target.checked)} /> only WARN / FAIL</label>
      <table className="vr-find"><thead><tr><th>Status</th><th>Rule</th><th>Check</th><th>Variant</th><th>Finding</th></tr></thead><tbody>
        {shown.map((f, i) => <tr key={i}><td><span className={"badge " + f.status}>{f.status}</span></td><td><code>{f.rule_id}</code></td>
          <td>{f.check.replace("variant.", "")}</td><td>{f.variant ?? "all"}</td>
          <td>{f.message}{f.suggested_fix && f.status !== "PASS" && <div className="muted vr-small">Fix: {f.suggested_fix}</div>}</td></tr>)}
      </tbody></table>
    </>
  );
}

function Bom({ vs }: { vs: VariantSet }) {
  const keys = vs.variants.map((v) => v.key);
  const [filter, setFilter] = useState<"all" | "common" | "specific">("all");
  const rows = vs.bom.rows.filter((b: BomRow) => filter === "all" || (filter === "common" ? b.common : !b.common));
  return (
    <>
      <div className="row"><span className="muted vr-small">{vs.bom.scheme}</span><span className="spacer" />
        {(["all", "common", "specific"] as const).map((f) => <button key={f} className={"sm " + (filter === f ? "primary" : "")} onClick={() => setFilter(f)}>
          {f} ({f === "all" ? vs.bom.rows.length : f === "common" ? vs.bom.common.length : vs.bom.rows.length - vs.bom.common.length})</button>)}</div>
      <div className="vr-scroll"><table className="vr-bom"><thead><tr><th>Part no</th><th>Name</th><th>Kind</th><th>Material</th>
        {keys.map((k) => <th key={k} className="num">qty {k}</th>)}<th>Used in variants</th></tr></thead><tbody>
        {rows.map((b) => <tr key={b.variant_part_no} className={b.common ? "common" : ""}><td className="mono">{b.variant_part_no}</td><td>{b.name}</td><td>{b.kind}</td><td>{b.material_id}</td>
          {keys.map((k) => <td key={k} className="num">{b.qty[k] ?? ""}</td>)}
          <td>{b.common ? <span className="chip ok">common: {b.used_in.join(", ")}</span> : <span className="chip">{b.used_in.join(", ")}</span>}</td></tr>)}
      </tbody></table></div>
    </>
  );
}

function SyncControls({ vs, sid }: { vs: VariantSet; sid: number }) {
  const qc = useQueryClient();
  const [who, setWho] = useWho();
  const [src, setSrc] = useState("");
  const [note, setNote] = useState("");
  const [reason, setReason] = useState<Record<string, string>>({});
  const refresh = () => { qc.invalidateQueries({ queryKey: ["variant-set", sid] }); qc.invalidateQueries({ queryKey: ["variant-sets"] }); };
  const prop = useMutation({ mutationFn: () => variantsApi.propagate(sid, { source_variant: src, note, created_by: who.trim() }), onSuccess: refresh });
  const div = useMutation({ mutationFn: (a: { vid: string; on: boolean }) => variantsApi.diverge(sid, a.vid, { diverged: a.on, fields: [], reason: reason[a.vid] ?? "", updated_by: who.trim() }), onSuccess: refresh });
  const drift = vs.findings.filter((f) => f.check === "variant.sync" && f.status !== "PASS");
  return (
    <>
      {drift.length > 0 && <div className="alert warn">{drift.map((f) => <div key={f.variant ?? ""}>{f.message}</div>)}</div>}
      <div className="row">
        <label>Propagate shared inputs from{" "}
          <select value={src} onChange={(e) => setSrc(e.target.value)} aria-label="Source variant">
            <option value="">choose a variant</option>
            {vs.variants.filter((v) => v.design_id).map((v) => <option key={v.key} value={v.key}>{v.key} (v{v.number})</option>)}
          </select></label>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="note for the record" aria-label="Propagation note" />
        <label>Your name <input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Your name" /></label>
        <button className="primary" disabled={!src || !who.trim() || prop.isPending} onClick={() => prop.mutate()}>Propagate to all variants</button>
      </div>
      {prop.error && <div className="alert bad" role="alert">{errMsg(prop.error)}</div>}
      {prop.data && <div className="alert ok">Record #{prop.data.entry.seq}: {prop.data.entry.results.map((r) => `${r.variant} ${r.action.replace("_", " ")}${r.new_design_id ? ` -> design ${r.new_design_id}` : ""}`).join("; ")}</div>}
      <table className="vr-div"><thead><tr><th>Variant</th><th>Shared inputs</th><th>Reason (recorded)</th><th></th></tr></thead><tbody>
        {vs.variants.map((v) => <tr key={v.key}><td>{v.key}</td>
          <td>{v.diverged ? <span className="chip warn">diverged{v.diverged_fields.length ? `: ${v.diverged_fields.join(", ")}` : " (all)"} - {v.diverge_reason}</span> : <span className="chip ok">follows the set</span>}</td>
          <td><input value={reason[v.key] ?? ""} onChange={(e) => setReason({ ...reason, [v.key]: e.target.value })} placeholder={v.diverged ? "why rejoin (optional)" : "why keep it diverged"} aria-label={`Reason for ${v.key}`} /></td>
          <td><button className="sm" disabled={!who.trim() || div.isPending} onClick={() => div.mutate({ vid: v.key, on: !v.diverged })}>{v.diverged ? "Rejoin the set" : "Keep diverged"}</button></td></tr>)}
      </tbody></table>
      {div.error && <div className="alert bad" role="alert">{errMsg(div.error)}</div>}
    </>
  );
}

export default function VariantSetPage() {
  const sid = Number(useParams().sid);
  const [vol, setVol] = useState<number | null>(null);
  const [dfm, setDfm] = useState(false);
  const { data: vs, error, isFetching } = useQuery({
    queryKey: ["variant-set", sid, vol, dfm], queryFn: () => variantsApi.get(sid, vol, dfm),
    refetchInterval: (q) => (q.state.data?.variants.some((v) => v.status === "QUEUED" || v.status === "GENERATING") ? 3000 : false),
  });
  const ifc = useMemo(() => (vs?.findings ?? []).filter((f) => f.check.startsWith("variant.interface.") || f.check.startsWith("variant.hardware.")), [vs]);
  const other = useMemo(() => (vs?.findings ?? []).filter((f) => !f.check.startsWith("variant.interface.") && !f.check.startsWith("variant.hardware.")), [vs]);
  const [tab, setTab] = useTab<"compare" | "interfaces" | "bom" | "sync">("variants", "compare", ["compare", "interfaces", "bom", "sync"]);
  if (error) return <div className="alert bad">{errMsg(error)}</div>;
  if (!vs) return <p className="muted">Loading variant set...</p>;
  const links = variantsApi.links(sid, vol);
  const bp = vs.battery_plan;
  const ifcFail = ifc.filter((f) => f.status === "FAIL").length, ifcWarn = ifc.filter((f) => f.status === "WARN").length;
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow"><Link to={`/projects/${vs.project_id}`}>Project</Link> · Variant set #{vs.id} · source {vs.source.label}
        {vs.source.sha256 && <> (sha256 {vs.source.sha256.slice(0, 10)}...)</>}</div><h1>{vs.name}</h1></div>
        <div className="row"><a className="btn" href={links.md}>Variant matrix (md)</a><a className="btn" href={links.csv}>Matrix CSV</a>
          <a className="btn" href={links.bom}>Combined BOM CSV</a><a className="btn accent" href={links.zip}>Package (zip)</a></div></div>
      <div className="row vr-head">
        <span className="chip">Reference: {vs.reference}</span><span className="chip">Rule set {vs.ruleset_id}{vs.placeholder_rules ? " - PLACEHOLDER" : ""}</span>
        <span className={"chip " + (ifcFail ? "bad" : ifcWarn ? "warn" : "ok")}>Interfaces: {ifcFail} FAIL · {ifcWarn} WARN</span>
        <span className={"chip " + (bp.status === "PASS" ? "ok" : bp.status === "FAIL" ? "bad" : "warn")}>Battery position: {bp.status}</span>
        <span className="spacer" />
        <label className="row">Volume / month <input type="number" min={1} style={{ width: 110 }} defaultValue={vs.volume_per_month}
          onBlur={(e) => { const n = Number(e.target.value); if (n > 0) setVol(n); }} aria-label="Volume per month" /></label>
        <label className="row"><input type="checkbox" checked={dfm} onChange={(e) => setDfm(e.target.checked)} /> DFM cost estimate</label>
        {isFetching && <span className="muted vr-small">updating...</span>}
      </div>
      <div className="alert">{vs.disclaimer}</div>
      <div className="tabs" role="tablist">
        {([["compare", "Side by side"], ["interfaces", `Interfaces (${ifc.length})`], ["bom", `Combined BOM (${vs.bom.rows.length})`], ["sync", `Propagate / diverge (${vs.propagation_record.length})`]] as const)
          .map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}
      </div>
      {tab === "compare" && <>
        <div className="card"><Metrics vs={vs} /></div>
        <div className="card"><h3 style={{ marginTop: 0 }}>One battery position for every variant <code className="vr-small">{bp.rule_id}</code></h3>
          <p>{bp.text}</p>
          {bp.per_variant.length > 0 && <table className="vr-bat"><thead><tr><th>Variant</th><th className="num">Battery x now</th><th>Allowed window (mm)</th><th className="num">Needed x</th><th className="num">Move</th><th className="num">CG % MAC now</th><th className="num">after</th></tr></thead><tbody>
            {bp.per_variant.map((p) => <tr key={p.key}><td>{p.key}</td><td className="num">{fmt(p.battery_x_now_mm)}</td><td>{fmt(p.window_mm[0])} to {fmt(p.window_mm[1])}</td>
              <td className="num">{fmt(p.battery_x_needed_mm)}</td><td className="num"><Delta v={p.move_mm} level={Math.abs(p.move_mm) < 1e-9 ? "same" : "ok"} /></td>
              <td className="num">{fmt(p.cg_pct_mac_now, 2)}</td><td className="num">{fmt(p.cg_pct_mac_after, 2)}</td></tr>)}</tbody></table>}
          {bp.note && <p className="muted vr-small">{bp.note}</p>}</div>
        {other.some((f) => f.status !== "PASS") && <div className="card"><h3 style={{ marginTop: 0 }}>Other findings</h3><Findings items={other.filter((f) => f.status !== "PASS")} /></div>}
      </>}
      {tab === "interfaces" && <div className="card"><p className="muted" style={{ marginTop: 0 }}>Shared interfaces (wing root joint, spar, servo pockets, hinge lines, mounting holes) must be identical
        within tolerance so a composite wing and a foam wing fit the same fuselage and share the same servos (VAR-IFC-*); shared hardware VAR-HW-*.</p><Findings items={ifc} /></div>}
      {tab === "bom" && <div className="card"><Bom vs={vs} /></div>}
      {tab === "sync" && <div className="card">
        <SyncControls vs={vs} sid={sid} />
        <h3>Propagation record</h3>
        <table className="vr-rec"><thead><tr><th>#</th><th>When (UTC)</th><th>By</th><th>Event</th><th>Fields</th><th>Result</th></tr></thead><tbody>
          {vs.propagation_record.map((e) => <tr key={e.seq}><td>{e.seq}</td><td className="mono vr-small">{e.at}</td><td>{e.by}</td><td>{e.event}{e.variant ? ` ${e.variant}` : ""}</td>
            <td>{e.fields.join(", ") || "-"}</td><td className="vr-small">{e.note && <i>{e.note}. </i>}{e.results.map((r) => `${r.variant}: ${r.action.replace(/_/g, " ")}${r.new_design_id ? ` -> design ${r.new_design_id}` : ""}`).join("; ")}</td></tr>)}
        </tbody></table>
        <h3>Version history</h3>
        {Object.entries(vs.history).map(([k, h]) => <div key={k} className="row vr-small"><b>{k}</b>{h.map((x) => <Link key={x.design_id} className="chip" to={`/designs/${x.design_id}`}>v{x.number} {x.status}</Link>)}</div>)}
      </div>}
    </>
  );
}
