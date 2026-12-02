import { useState } from "react";
import ProgressBanner from "./ProgressBanner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { cncApi, CncChoiceIn, CncNestGroup, CncPart, CncReport, Target } from "../cncApi";
import HelpLink from "./HelpLink";

/** CNC machining: per machined part (plate / prismatic / turned / needs 5-axis) the setups, stock, cycle time, unit cost range and the
 *  DFM findings with their locations; nested plate sheets with utilisation and DXF downloads; machine hours by scenario. Rule checks and
 *  ESTIMATES only - not a CAM program; no G-code. */

const n = (v: number | null | undefined, d = 1) => (v == null ? "-" : v.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: d }));
const loc = (p: number[] | null | undefined) => (p ? `[${p.map((x) => x.toFixed(1)).join(", ")}]` : "");
const CLASS_LABEL: Record<string, string> = { plate: "Plate (2.5D profile)", prismatic: "Prismatic (3-axis mill)", turned: "Turned (lathe)", needs_5axis: "Needs 5-axis / not machinable" };
const CLASS_TONE: Record<string, string> = { plate: "accent", prismatic: "ok", turned: "ok", needs_5axis: "bad" };
const eur = (r: [number, number] | null | undefined) => (r ? `${n(r[0], 2)}-${n(r[1], 2)} EUR` : "-");
const PROCESS_LABEL: Record<string, string> = { "": "automatic (tag / material / geometry)", machined: "machined", none: "not machined" };

/** Per-part process choice (POST .../cnc/choices, append-only with who / when). Keeps the part's other stored CNC choices. */
function ProcessChoice({ t, id, part_no, rep, onSaved }: { t: Target; id: number; part_no: string; rep: CncReport; onSaved: () => void }) {
  const stored = rep.choices[part_no];
  const [proc, setProc] = useState<string>(stored?.process ?? "");
  const [who, setWho] = useState("");
  const save = useMutation({
    mutationFn: () => cncApi.save(t, id, { part_no, process: (proc || null) as CncChoiceIn["process"], machine: stored?.machine ?? null, stock: stored?.stock ?? null,
      finishes: stored?.finishes ?? [], accepted_by: who.trim() }),
    onSuccess: onSaved,
  });
  return (
    <span className="row" style={{ gap: 6, flexWrap: "wrap" }} data-testid={`cnc-process-${part_no}`}>
      <select aria-label={`Process ${part_no}`} value={proc} onChange={(e) => setProc(e.target.value)}>
        {Object.entries(PROCESS_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      <input aria-label={`Process chosen by ${part_no}`} placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 110 }} />
      <button className="sm accent" disabled={!who.trim() || save.isPending || proc === (stored?.process ?? "")} onClick={() => save.mutate()}>Save</button>
      {stored?.process && <span className="muted" style={{ fontSize: 12 }}>{PROCESS_LABEL[stored.process]} - set by {stored.by}, {new Date(stored.at).toLocaleString()}</span>}
      {save.error && <span className="alert bad" role="alert" style={{ margin: 0 }}>{(save.error as Error).message}</span>}
    </span>
  );
}

function PartCard({ t, id, p, rep, onSaved }: { t: Target; id: number; p: CncPart; rep: CncReport; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [stock, setStock] = useState("");
  const [machine, setMachine] = useState("");
  const [finish, setFinish] = useState("");
  const [who, setWho] = useState("");
  const stored = rep.choices[p.part_no];
  const save = useMutation({
    mutationFn: () => cncApi.save(t, id, { part_no: p.part_no, stock: stock || stored?.stock || null, machine: machine || stored?.machine || null,
      finishes: finish ? [finish] : (stored?.finishes ?? []), process: (stored?.process ?? null) as CncChoiceIn["process"], accepted_by: who.trim() || "web" }),
    onSuccess: onSaved,
  });
  const fl = p.findings.filter((f) => f.status !== "PASS");
  const c = p.cost, s = p.stock;
  return (
    <div className="card" data-testid="cnc-part" style={{ margin: 0 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <div><h3 style={{ margin: 0 }} className="mono">{p.part_no}</h3><div style={{ fontSize: 13 }}>{p.name}{p.qty > 1 ? ` x${p.qty}` : ""}</div></div>
        <span className={"chip " + (CLASS_TONE[p.class] ?? "")} title={p.class_reason}>{CLASS_LABEL[p.class] ?? p.class}</span>
      </div>
      <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{p.machine.label} · {s.label}{s.form ? ` ${s.form}` : ""} {s.blank_mm ? s.blank_mm.map((x) => n(x, 1)).join(" x ") + " mm" : ""}
        {s.parts_per_sheet ? ` · ${s.parts_per_sheet} per sheet` : ""}</div>
      <div className="kpis" style={{ gridTemplateColumns: "repeat(2, 1fr)", marginTop: 8 }}>
        <div className="kpi"><div className="eyebrow">Setups</div><div className="v">{p.setups.count}</div><div className="s">{p.setups.setups.map((x) => x.direction).join(" / ")}</div></div>
        <div className="kpi"><div className="eyebrow">Cycle</div><div className="v">{p.cycle ? n(p.cycle.cycle_s / 60, 1) : "-"} min</div><div className="s">{p.cycle ? `${n(p.cycle.cycle_s, 0)} s per part` : s.reason}</div></div>
        <div className="kpi"><div className="eyebrow">Unit cost</div><div className="v" style={{ fontSize: 16 }}>{eur(c?.unit_eur)}</div><div className="s">at {n(rep.volume.aircraft_per_month, 0)}/month, batch {c?.batch_size ?? "-"}</div></div>
        <div className="kpi"><div className="eyebrow">Buy-to-fly</div><div className="v">{n(s.buy_to_fly, 2)}</div><div className="s">stock {n(s.stock_mass_g, 0)} g / part {n(s.part_mass_g, 0)} g</div></div>
      </div>
      <div style={{ marginTop: 8 }}>
        {fl.slice(0, open ? 100 : 4).map((f, i) => (
          <div key={i} className="finding" style={{ gridTemplateColumns: "48px 1fr", padding: "3px 0" }}>
            <span className={"badge " + (f.status === "INFO" ? "PASS" : f.status)}>{f.status}</span>
            <div style={{ fontSize: 12 }}><b>{f.check}</b> <code>{f.rule_id}</code> {f.message}{f.location_mm && <span className="muted mono"> @ {loc(f.location_mm)} mm</span>}
              {f.suggested_fix && <div className="fix">Fix: {f.suggested_fix}</div>}</div>
          </div>))}
        {fl.length === 0 && <p className="muted" style={{ fontSize: 12 }}>No WARN / FAIL findings: meets the CNC rules for this class.</p>}
      </div>
      <div className="row" style={{ marginTop: 6 }}>
        <button className="sm" onClick={() => setOpen(!open)}>{open ? "Less" : `Details${fl.length > 4 ? ` (+${fl.length - 4} findings)` : ""}`}</button>
        <a className="btn sm" href={cncApi.exportUrl(t, id, "md", p.part_no, rep.volume.aircraft_per_month)}>Machining brief</a>
      </div>
      {open && <div style={{ marginTop: 8 }}>
        <table className="compact"><thead><tr><th>Op</th><th>Access</th><th>Features</th></tr></thead>
          <tbody>{p.setups.setups.map((x) => <tr key={x.op}><td>{x.op}</td><td className="mono">{x.direction}</td><td style={{ fontSize: 12 }}>{x.reasons.join("; ")}{x.more ? ` (+${x.more})` : ""}<div className="muted">{x.strategy}</div></td></tr>)}</tbody></table>
        {p.holes.length > 0 && <table className="compact" style={{ marginTop: 6 }}><thead><tr><th>Hole</th><th>d mm</th><th>depth</th><th>type</th><th>operation</th><th>thread / drill</th></tr></thead>
          <tbody>{p.holes.map((h) => <tr key={h.id}><td>{h.id} {h.axis}</td><td className="num">{n(h.diameter_mm, 2)}</td><td className="num">{n(h.depth_mm, 1)}</td><td>{h.kind}</td><td>{h.operation}</td>
            <td>{h.thread ?? (h.drill_mm ? `drill ${h.drill_mm}` : "-")}{h.clearance_for ? ` (clearance ${h.clearance_for})` : ""}</td></tr>)}</tbody></table>}
        {c && <p className="muted" style={{ fontSize: 12 }}>Per part: material {n(c.material_eur, 2)} + machine {n(c.machine_eur, 2)} + setup {n(c.setup_eur, 3)} + labour {n(c.labour_eur, 2)} + finish {n(c.finish_eur, 2)} EUR;
          {" "}{n(c.machine_hours_per_month, 1)} machine h/month, {c.machines_needed} machine(s). Critical features: {p.critical_features.map((k) => `${k.name} (${k.classification}, ${k.gauge})`).join("; ") || "-"}.</p>}
        <div className="row" style={{ marginTop: 6 }}>
          <label>Stock <select aria-label={`Stock ${p.part_no}`} value={stock} onChange={(e) => setStock(e.target.value)}>
            <option value="">{stored?.stock ? `stored (${stored.stock})` : `rule (${s.stock_id})`}</option>
            {rep.options.stocks.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
          <label>Machine <select aria-label={`Machine ${p.part_no}`} value={machine} onChange={(e) => setMachine(e.target.value)}>
            <option value="">{stored?.machine ? `stored (${stored.machine})` : `rule (${p.machine.id})`}</option>
            {rep.options.machines.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
          <label>Finish <select aria-label={`Finish ${p.part_no}`} value={finish} onChange={(e) => setFinish(e.target.value)}>
            <option value="">{p.finishes.join(" + ")}</option>
            {rep.options.finishes.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
          <input aria-label="Accepted by" placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 120 }} />
          <button className="accent sm" disabled={save.isPending} onClick={() => save.mutate()}>Accept</button>
        </div>
        <div className="muted" style={{ fontSize: 12 }}>{stored ? `accepted by ${stored.by}, ${new Date(stored.at).toLocaleString()}` : "no accepted choices (rule defaults)"}</div>
        {save.error && <div className="alert bad" role="alert">{(save.error as Error).message}</div>}
        <div className="row" style={{ marginTop: 6, fontSize: 12 }}>Process <ProcessChoice t={t} id={id} part_no={p.part_no} rep={rep} onSaved={onSaved} /></div>
        {p.notes.map((x, i) => <div key={i} className="muted" style={{ fontSize: 12 }}>{x}</div>)}
      </div>}
    </div>
  );
}

function Nesting({ t, id, vpm }: { t: Target; id: number; vpm: number }) {
  const { data, error } = useQuery({ queryKey: ["cnc-nesting", t, id, vpm], queryFn: () => cncApi.nesting(t, id, vpm), retry: false });
  const [layout, setLayout] = useState<"production" | "kit">("production");
  if (error) return <div className="alert bad">{(error as Error).message}</div>;
  if (!data) return <p className="muted">Nesting...</p>;
  if (!data.groups.length) return <p className="muted">No plate parts to nest.</p>;
  return (
    <div data-testid="cnc-nesting">
      <div className="row"><label>Layout <select aria-label="Nesting layout" value={layout} onChange={(e) => setLayout(e.target.value as "production" | "kit")}>
        <option value="production">production sheet (repeated)</option><option value="kit">one aircraft kit</option></select></label></div>
      {data.groups.map((g: CncNestGroup) => (
        <div key={g.group} className="card" style={{ margin: "8px 0" }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <b>{g.label} {n(g.thickness_mm, 2)} mm · sheet {g.sheet_mm.join(" x ")} mm</b>
            <span className="chip accent">{n(g.utilisation_pct, 1)}% utilisation</span>
          </div>
          <div className="muted" style={{ fontSize: 12 }}>{g.parts_per_aircraft} parts per aircraft ({g.parts.join(", ")}) · {g.basis} · {n(g.sheets_per_month, 0)} sheets/month · {g.kerf_note}</div>
          <div className="row" style={{ marginTop: 8, alignItems: "flex-start", flexWrap: "wrap", gap: 12 }}>
            {(layout === "production" ? g.production_layout : g.kit_layout).sheets.map((sh) => (
              <div key={sh.index} style={{ width: 460, maxWidth: "100%" }}>
                <div className="nest-svg" style={{ background: "var(--bg2, #111)", border: "1px solid var(--line, #333)", borderRadius: 6 }} dangerouslySetInnerHTML={{ __html: sh.svg ?? "" }} />
                <div className="row" style={{ fontSize: 12 }}><span>Sheet {sh.index}: {sh.parts} parts, {n(sh.utilisation_pct, 1)}%</span>{sh.dxf_url && <a className="btn sm" href={sh.dxf_url}>DXF</a>}</div>
              </div>))}
          </div>
          <table className="compact" style={{ marginTop: 6 }}><thead><tr><th>Aircraft</th>{g.sheets_for.map((x, i) => <th key={i} className="num">{n(x.aircraft, 0)}{x.per_month ? " /month" : ""}</th>)}</tr></thead>
            <tbody><tr><td>Sheets</td>{g.sheets_for.map((x, i) => <td key={i} className="num">{n(x.sheets, 0)}</td>)}</tr></tbody></table>
        </div>))}
    </div>
  );
}

export default function CncTab({ t, id }: { t: Target; id: number }) {
  const qc = useQueryClient();
  const [vIn, setVIn] = useState("");
  const vpm = vIn && Number(vIn) > 0 ? Number(vIn) : undefined;
  const { data: rep, error, isFetching } = useQuery({ queryKey: ["cnc", t, id, vpm], queryFn: () => cncApi.report(t, id, vpm), placeholderData: (x) => x, retry: false });
  if (error) return <div className="alert bad" role="alert">{(error as Error).message}</div>;
  if (!rep) return <><p className="muted">Analysing machined parts (classification, holes, corners, setups, stock, nesting)...</p><ProgressBanner t={t} id={id} analysis="cnc" active={isFetching} /></>;
  const refresh = () => { qc.invalidateQueries({ queryKey: ["cnc", t, id] }); qc.invalidateQueries({ queryKey: ["cnc-nesting", t, id] }); };
  return (
    <div data-testid="cnc-tab">
      <ProgressBanner t={t} id={id} analysis="cnc" active={isFetching} />
      <HelpLink to="cnc" label="CNC" />
      <div className="alert warn" style={{ fontSize: 12 }}>{rep.disclaimer}{rep.placeholder_rules && <b> cnc.yaml is PLACEHOLDER.</b>}</div>
      <div className="row" style={{ justifyContent: "space-between", margin: "8px 0" }}>
        <div className="row">
          <label>Aircraft per month <input aria-label="Aircraft per month" type="number" min={1} placeholder={String(rep.volume.aircraft_per_month)} value={vIn}
            onChange={(e) => setVIn(e.target.value)} style={{ width: 100 }} /></label>
          {isFetching && <span className="muted">updating...</span>}
        </div>
        <div className="row">
          <a className="btn" href={cncApi.exportUrl(t, id, "csv", undefined, vpm)}>cnc_plan.csv</a>
          <a className="btn" href={cncApi.exportUrl(t, id, "md", undefined, vpm)}>Plan (Markdown)</a>
          <a className="btn accent" href={cncApi.zipUrl(t, id)}>Export cnc/ (ZIP)</a>
        </div>
      </div>
      <div className="kpis" style={{ gridTemplateColumns: "repeat(4, 1fr)" }}>
        <div className="kpi"><div className="eyebrow">Machined parts</div><div className="v">{rep.summary.machined_parts}</div>
          <div className="s">{Object.entries(rep.summary.by_class).filter(([, v]) => v).map(([k, v]) => `${v} ${k}`).join(" · ") || "-"}</div></div>
        <div className="kpi"><div className="eyebrow">Machined parts per aircraft</div><div className="v" style={{ fontSize: 18 }}>{eur(rep.summary.unit_eur_per_aircraft)}</div>
          <div className="s">at {n(rep.volume.aircraft_per_month, 0)} aircraft/month</div></div>
        <div className="kpi"><div className="eyebrow">Findings</div><div className="v">{rep.counts.FAIL} / {rep.counts.WARN}</div><div className="s">FAIL / WARN ({rep.counts.INFO} info)</div></div>
        <div className="kpi"><div className="eyebrow">Capacity basis</div><div className="v" style={{ fontSize: 16 }}>{n(rep.capacity.hours_per_month, 0)} h/month</div>
          <div className="s">per machine, max {rep.capacity.max_loading_pct}% loading ({rep.capacity.rule_id})</div></div>
      </div>

      <h2>Machine hours by scenario</h2>
      <table data-testid="cnc-hours"><thead><tr><th>Machine</th><th>Parts</th>{rep.scenarios.map((s) => <th key={s.aircraft_per_month} className="num">{n(s.aircraft_per_month, 0)} aircraft/month</th>)}</tr></thead>
        <tbody>
          {rep.machine_hours.map((m) => <tr key={m.machine}><td>{m.label} <code>{m.rule_id}</code></td><td className="mono" style={{ fontSize: 11 }}>{m.parts.join(", ")}</td>
            {m.scenarios.map((s) => <td key={s.aircraft_per_month} className="num">{n(s.machine_hours_per_month, 0)} h · <b>{s.machines_needed}</b> machine{s.machines_needed === 1 ? "" : "s"}</td>)}</tr>)}
          <tr><td><b>Machined parts per aircraft</b></td><td />{rep.scenarios.map((s) => <td key={s.aircraft_per_month} className="num">{eur(s.machined_parts_eur_per_aircraft)}</td>)}</tr>
          {rep.nesting.map((g) => <tr key={g.group}><td>Sheets {g.label} {g.thickness_mm} mm</td><td />{rep.scenarios.map((s) => <td key={s.aircraft_per_month} className="num">{n(s.sheets_per_month[g.group], 0)} / month</td>)}</tr>)}
        </tbody></table>

      <h2>Machined parts</h2>
      <div className="grid2" style={{ gap: 12 }}>
        {rep.parts.map((p) => <PartCard key={p.part_no} t={t} id={id} p={p} rep={rep} onSaved={refresh} />)}
      </div>
      {rep.parts.length === 0 && <p className="muted">No part is machined. Set a part to <b>machined</b> with its <b>Process</b> selector in the list of parts not machined below{t === "upload" ? " (or tag bodies 'machined' or a CNC technique on the Assembly bodies page)" : ""}.</p>}

      <h2>Nesting (plate parts)</h2>
      <Nesting t={t} id={id} vpm={rep.volume.aircraft_per_month} />

      {rep.not_machined.length > 0 && <details style={{ marginTop: 12 }} open={rep.parts.length === 0}><summary>{rep.not_machined.length} part(s) not machined</summary>
        <p className="muted" style={{ fontSize: 12 }}>Choose <b>machined</b> to analyse and cost a part as CNC machined (or <b>not machined</b> to exclude one); the choice is stored with your name and the time and is used by the plan and the package. It never changes the geometry.</p>
        <table className="compact" data-testid="cnc-not-machined"><thead><tr><th>Part</th><th>Why not machined</th><th>Process</th></tr></thead>
          <tbody>{rep.not_machined.map((x) => <tr key={x.part_no}><td><span className="mono">{x.part_no}</span>{x.name ? <div className="muted" style={{ fontSize: 12 }}>{x.name}</div> : null}</td>
            <td style={{ fontSize: 12 }}>{x.reason}</td><td><ProcessChoice t={t} id={id} part_no={x.part_no} rep={rep} onSaved={refresh} /></td></tr>)}</tbody></table></details>}
      <p className="muted" style={{ fontSize: 12 }}>G-code: {rep.gcode}. Rules used: {rep.rule_ids_used.length} ({rep.ruleset_id}).</p>
    </div>
  );
}
