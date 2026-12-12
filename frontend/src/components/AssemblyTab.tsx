import { useEffect, useMemo, useState } from "react";
import ProgressBanner from "./ProgressBanner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { WiFixture, WiStation, WiStep, WiTarget, WorkInstructions, workinstApi } from "../workinstApi";
import HelpLink from "./HelpLink";
import PartThumb from "../previews/PartThumb";

const min = (s: number | null | undefined, d = 1) => (s == null ? "-" : (s / 60).toFixed(d));
const METHOD_LABEL: Record<string, string> = { screw: "screw", heat_set_insert: "insert", snap_fit: "snap", press_fit: "press fit", alignment_pin: "pins",
  bond: "bond", hot_melt_weld: "weld", insert_moulded: "moulded-in", quick_release_pin: "QR pin", hinge_pin: "hinge pin", place: "place", tape_hinge: "tape hinge" };

/** Station timeline: one block per station, width proportional to its work content. */
function Timeline({ stations, sel, onSel }: { stations: WiStation[]; sel: string; onSel: (c: string) => void }) {
  const total = stations.reduce((a, s) => a + Math.max(s.work_s, 1), 0) || 1;
  return (
    <div data-testid="station-timeline" style={{ display: "flex", gap: 4, margin: "6px 0 2px", overflowX: "auto" }}>
      {stations.map((s, i) => (
        <button key={s.code} onClick={() => onSel(s.code)} aria-pressed={sel === s.code} title={`${s.name}: ${min(s.work_s)} min`}
          className={sel === s.code ? "primary" : ""}
          style={{ flex: `${Math.max(s.work_s, 1) / total} 1 0`, minWidth: 112, display: "flex", flexDirection: "column", alignItems: "flex-start",
            justifyContent: "flex-start", gap: 2, height: "auto", textAlign: "left", padding: "8px 10px", borderRadius: "var(--r-sm)" }}>
          <div className="mono" style={{ fontSize: 11, opacity: 0.75 }}>{i + 1}. {s.code}</div>
          <div style={{ fontSize: 12, fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", maxWidth: "100%" }}>{s.name}</div>
          <div style={{ fontSize: 11, opacity: 0.75 }}>{s.steps.length} steps · {min(s.work_s)} min</div>
        </button>))}
    </div>
  );
}

/** Line balance: work content per station against the takt (CSS bars, no chart library). */
function BalanceBars({ wi }: { wi: WorkInstructions }) {
  const takt = wi.line.takt_s;
  const max = Math.max(...wi.stations.map((s) => s.work_s), takt ?? 0, 1);
  return (
    <div data-testid="balance-bars" style={{ display: "grid", gap: 6 }}>
      {wi.stations.map((s) => {
        const b = s.balance;
        const over = takt != null && s.work_s > takt;
        return (
          <div key={s.code} style={{ display: "grid", gridTemplateColumns: "54px 1fr 230px", gap: 10, alignItems: "center" }}>
            <span className="mono" style={{ fontSize: 12 }}>{s.code}</span>
            <div style={{ position: "relative", height: 14, background: "var(--soft)", borderRadius: 99 }}>
              <span style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${(s.work_s / max) * 100}%`, borderRadius: 99,
                background: over ? "var(--warn)" : "var(--ok)" }} />
              {takt != null && <span title={`takt ${min(takt, 2)} min`} style={{ position: "absolute", left: `${(takt / max) * 100}%`, top: -3, bottom: -3, width: 2, background: "var(--ink)" }} />}
              <span title={`target ${min(s.target_time_s)} min`} style={{ position: "absolute", left: `${Math.min(s.target_time_s / max, 1) * 100}%`, top: 2, bottom: 2, width: 2, background: "var(--muted)" }} />
            </div>
            <span className="num mono" style={{ fontSize: 12 }}>{min(s.work_s)} min{b.parallel_stations != null && ` · ×${b.parallel_stations} · ${b.utilisation_pct}%`}{b.fixtures_in_loop ? ` · ${b.fixtures_in_loop} fx` : ""}</span>
          </div>);
      })}
      <div className="muted" style={{ fontSize: 12 }}>Bar = work content per aircraft; black line = takt{takt != null ? ` (${min(takt, 2)} min)` : " (unknown)"}; grey line = station target time (placeholder).
        ×n = parallel stations needed at {wi.line.line_balance_pct}% balance; fx = fixtures in the loop (fixture-clamp time / takt).</div>
    </div>
  );
}

function StepCard({ s, open, onToggle, glb }: { s: WiStep; open: boolean; onToggle: () => void; glb: string }) {
  const missing = s.torque.some((t) => t.missing);
  return (
    <div className="card" style={{ padding: "10px 12px", marginBottom: 8 }} data-testid="wi-step">
      <div className="row" style={{ cursor: "pointer", flexWrap: "wrap", gap: 6 }} onClick={onToggle}>
        <b className="mono">{s.id}</b><span style={{ fontWeight: 600 }}>{s.title}</span>
        <span className="spacer" />
        {s.methods.map((m) => <span key={m} className="chip">{METHOD_LABEL[m] ?? m}</span>)}
        {s.torque.length > 0 && (missing ? <span className="chip bad" title="No torque rule: the step says STOP">torque missing</span>
          : <span className="chip ok" title={s.torque.map((t) => `${t.part_no}: ${t.torque_n_m} N m (${t.rule_id})`).join("\n")}>{[...new Set(s.torque.map((t) => `${t.torque_n_m} N·m`))].join(" / ")}</span>)}
        {s.adhesives.map((a) => <span key={a.id} className="chip warn" title={`${a.name} (${a.rule_id}): open ${min(a.open_time_s, 0)} min`}>clamp {min(a.fixture_clamp_s, 0)} min · cure {a.full_cure_h} h</span>)}
        {s.qc.map((q) => <span key={q} className="chip accent mono" style={{ fontSize: 11 }}>{q}</span>)}
        <span className="muted mono" style={{ fontSize: 12 }}>{s.time_s} s</span>
      </div>
      {s.parts.length > 0 && <div className="row" style={{ gap: 4, marginTop: 6, flexWrap: "wrap" }}>{s.parts.map((p) => <PartThumb key={p.part_no} glbUrl={glb} partNo={p.part_no} size={32} name={p.label} eager />)}</div>}
      {s.parts.length > 0 && <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{s.parts.map((p) => `${p.label} (${p.part_no})${p.qty > 1 ? ` ×${p.qty}` : ""}`).join(" · ")}</div>}
      {open && <div style={{ marginTop: 8 }}>
        <ol style={{ margin: "4px 0 6px 18px", padding: 0 }}>{s.instructions.map((t, i) => <li key={i} style={{ margin: "3px 0", color: t.startsWith("STOP") ? "var(--bad)" : undefined }}>{t}</li>)}</ol>
        {s.tools.length > 0 && <div><b>Tools:</b> {s.tools.join("; ")}</div>}
        {s.ppe.length > 0 && <div><b>PPE:</b> {s.ppe.join("; ")}</div>}
        {s.verification.map((v, i) => <div key={i} className="muted">Check: {v}</div>)}
        <div className="muted" style={{ marginTop: 4 }}>Rules: {s.rule_ids.map((r) => <code key={r} style={{ marginRight: 4 }}>{r}</code>)}</div>
      </div>}
    </div>
  );
}

function SaddlePreview({ f }: { f: WiFixture }) {
  const sd = f.geometry?.saddles;
  if (!sd || !sd.length) return null;
  const pts = sd.flatMap((s) => s.outline_uz);
  const xs = pts.map((p) => p[0]), zs = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), z0 = Math.min(...zs), z1 = Math.max(...zs);
  const W = 260, H = 90, k = Math.min((W - 8) / (x1 - x0 || 1), (H - 8) / (z1 - z0 || 1));
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-label={`${f.id} saddle outlines`} style={{ background: "var(--soft)", borderRadius: 6 }}>
      {sd.map((s, i) => <polygon key={s.no} fill="none" strokeWidth={1} stroke={`hsl(${(i * 70) % 360} 60% 55%)`}
        points={s.outline_uz.map(([u, z]) => `${4 + (u - x0) * k},${H - 4 - (z - z0) * k}`).join(" ")} />)}
    </svg>
  );
}

function FixtureCard({ f }: { f: WiFixture }) {
  return (
    <div className="card" style={{ padding: 12 }} data-testid="fixture-card">
      <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
        <b className="mono">{f.id}</b><span className={"chip " + (f.generated ? "ok" : "")}>{f.generated ? "generated" : "definition only"}</span>
        <span className="spacer" /><span className="chip accent" title={f.quantity_basis}>qty {f.quantity}</span>
      </div>
      <div style={{ fontWeight: 600, marginTop: 4 }}>{f.kind}{f.mirror_of && <span className="muted"> (mirror of {f.mirror_of})</span>}</div>
      <div className="muted" style={{ fontSize: 12, margin: "4px 0" }}>{f.purpose}</div>
      <SaddlePreview f={f} />
      <div style={{ fontSize: 12, marginTop: 6 }}><b>Quantity:</b> {f.quantity_basis}</div>
      <div style={{ fontSize: 12 }}><b>Material:</b> {f.material}</div>
      {f.datums.length > 0 && <details style={{ fontSize: 12, marginTop: 4 }}><summary>Datums and clamp points ({f.datums.length + f.clamp_points.length})</summary>
        <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>{f.datums.map((d, i) => <li key={i}><b>{d.datum}</b> {d.what}{d.at_mm ? ` @ [${d.at_mm.join(", ")}] mm` : d.z_mm != null ? ` z ${d.z_mm} mm` : d.x_mm != null ? ` x ${d.x_mm} mm` : ""}</li>)}
          {f.clamp_points.map((c, i) => <li key={"c" + i}>Clamp: {c.what} @ [{c.at_mm.join(", ")}] mm</li>)}</ul></details>}
      {!f.generated && f.definition_only && <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{f.definition_only}</div>}
      {f.files.length > 0 && <div className="row" style={{ marginTop: 8, flexWrap: "wrap", gap: 6 }}>
        {f.files.map((x) => <a key={x.name} className="btn sm" href={x.url} title={x.what} download>{x.kind.toUpperCase()} {x.name.replace(f.id, "").replace(/^-/, "") || x.name}</a>)}</div>}
      <div className="muted" style={{ fontSize: 11, marginTop: 6 }}><code>{f.rule_id}</code> · station {f.station}</div>
    </div>
  );
}

export default function AssemblyTab({ t, id }: { t: WiTarget; id: number }) {
  const qc = useQueryClient();
  const [vol, setVol] = useState("");
  const [sel, setSel] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [svg, setSvg] = useState(false);
  const [who, setWho] = useState("");
  const [note, setNote] = useState("");
  const [choices, setChoices] = useState<Record<string, { method: string; adhesive?: string }>>({});
  const v = vol.trim() === "" ? undefined : Number(vol);
  const { data, error, isFetching } = useQuery({ queryKey: ["workinst", t, id, v], queryFn: () => workinstApi.get(t, id, v), placeholderData: (p) => p, retry: false });
  useEffect(() => { if (data && vol === "") setVol(String(data.volume.aircraft_per_month)); }, [data, vol]);
  useEffect(() => { if (data && !sel) setSel(data.stations.find((s) => s.code !== "KIT")?.code ?? data.stations[0].code); }, [data, sel]);
  useEffect(() => { if (data?.stored_choices?.joint_choices) setChoices(data.stored_choices.joint_choices); }, [data?.stored_choices]);
  const save = useMutation({
    mutationFn: (accepted: boolean) => workinstApi.saveChoices(t, id, { volume_per_month: v ?? null, joint_choices: choices, accepted, note, updated_by: who.trim() || "web" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workinst", t, id] }),
  });
  const st = useMemo(() => data?.stations.find((s) => s.code === sel), [data, sel]);
  if (error && !data) return <div className="alert bad" role="alert">{(error as Error).message}</div>;
  if (!data) return <><p className="muted">Building the joint graph, assembly sequence and fixtures...</p><ProgressBanner t={t} id={id} analysis="workinst" active={isFetching} /></>;
  const L = data.line;
  const stored = data.stored_choices;
  const fxTotal = data.fixtures.reduce((a, f) => a + f.quantity, 0);
  const warn = data.findings.filter((f) => f.status !== "PASS");
  return (
    <div data-testid="assembly-tab">
      <ProgressBanner t={t} id={id} analysis="workinst" active={isFetching} />
      <HelpLink to="work-instructions" label="Assembly work instructions" />
      <div className="alert warn">{data.disclaimer}</div>
      {(data.notes ?? []).map((n, i) => <div key={i} className="alert">{n}</div>)}
      <div className="card">
        <div className="row" style={{ flexWrap: "wrap" }}>
          <label>Aircraft per month <input aria-label="Aircraft per month" type="number" min={1} value={vol} onChange={(e) => setVol(e.target.value)} style={{ width: 110 }} /></label>
          {[1000, 3000, 5000].map((n) => <button key={n} className={"sm " + (data.volume.aircraft_per_month === n ? "primary" : "")} onClick={() => setVol(String(n))}>{n.toLocaleString()}/mo</button>)}
          {isFetching && <span className="muted">updating...</span>}
          <span className="spacer" />
          <a className="btn sm" href={workinstApi.exportUrl(t, id, v, "md")}>assembly_work_instructions.md</a>
          <a className="btn sm" href={workinstApi.exportUrl(t, id, v, "csv")}>.csv</a>
          <a className="btn sm" href={workinstApi.exportUrl(t, id, v, "json")}>.json</a>
        </div>
        <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>PDF: {data.pdf}.</div>
      </div>

      <div className="kpis">
        <div className="kpi"><div className="eyebrow">Takt</div><div className="v">{L.takt_min ?? "-"} min</div><div className="s">{data.volume.aircraft_per_month.toLocaleString()} aircraft / month ({L.takt_rule_id ?? "no DFM rules"})</div></div>
        <div className="kpi"><div className="eyebrow">Work content</div><div className="v">{min(L.total_work_s)} min</div><div className="s">per aircraft, {data.stations.reduce((a, s) => a + s.steps.length, 0)} steps in {data.stations.length} stations</div></div>
        <div className="kpi"><div className="eyebrow">Line</div><div className="v">{L.operators_on_line ?? "-"}</div><div className="s">operators on the line; {L.workstations ?? "-"} workstations, efficiency {L.line_efficiency_pct ?? "-"}%</div></div>
        <div className="kpi"><div className="eyebrow">Fixtures</div><div className="v">{fxTotal}</div><div className="s">{data.fixtures.filter((f) => f.generated).length} of {data.fixtures.length} fixture types generated as CAD</div></div>
      </div>

      <div className="card">
        <h2>Stations</h2>
        <Timeline stations={data.stations} sel={sel} onSel={(c) => { setSel(c); setOpen(null); }} />
        <h3 style={{ marginTop: 14 }}>Line balance</h3>
        <BalanceBars wi={data} />
      </div>

      {st && <div className="card" data-testid="station-detail">
        <div className="row" style={{ flexWrap: "wrap" }}>
          <h2 style={{ margin: 0 }}>{st.code} · {st.name}</h2>
          {st.mirror_of && <span className="chip">mirror image of the starboard wing</span>}
          <span className="spacer" />
          {st.fixture_id && <span className="chip accent">fixture {st.fixture_id}</span>}
          <span className="chip">{min(st.work_s)} min / target {min(st.target_time_s)} min</span>
          {st.balance.fixtures_in_loop ? <span className="chip warn">{st.balance.fixtures_in_loop} fixtures in loop · {st.balance.wip_units_curing} curing</span> : null}
          {!["KIT", "TST"].includes(st.code) && <button className="sm" onClick={() => setSvg(!svg)}>{svg ? "Hide" : "Show"} exploded view</button>}
        </div>
        <div className="muted" style={{ fontSize: 12, margin: "6px 0 10px" }}>PPE: {data.safety.general.join(" ")} · Gate <span className="mono">{st.gate}</span> · <code>{st.rule_id}</code></div>
        {svg && <img alt={`Exploded view of station ${st.code}`} src={workinstApi.stationSvgUrl(t, id, st.code)} style={{ width: "100%", maxWidth: 900, background: "#fff", borderRadius: 8, marginBottom: 10 }} />}
        {st.steps.map((s) => <StepCard key={s.id} glb={t === "design" ? `/api/designs/${id}/glb` : `/api/uploads/${id}/glb`} s={s} open={open === s.id} onToggle={() => setOpen(open === s.id ? null : s.id)} />)}
      </div>}

      <h2>Jigs and fixtures</h2>
      <div data-testid="fixtures" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(290px, 1fr))", gap: 12, marginBottom: 16 }}>
        {data.fixtures.map((f) => <FixtureCard key={f.id} f={f} />)}
      </div>

      <div className="card" style={{ padding: 4 }}>
        <h2 style={{ padding: "12px 12px 0" }}>Joints <span className="muted" style={{ fontSize: 13, fontWeight: 400 }}>({data.contact_basis})</span></h2>
        {data.joint_source && <p className="muted" style={{ fontSize: 12, padding: "0 12px" }}>{data.joint_source}</p>}
        {data.handedness && data.handedness.pairs.length > 0 && <p className="muted" style={{ fontSize: 12, padding: "0 12px" }} data-testid="handedness">
          Left / right parts ({data.handedness.rule_id}): {data.handedness.pairs.map((p) => `${p.starboard} (right) / ${p.port} (left)`).join(", ")}. {data.handedness.note}</p>}
        <table><thead><tr><th>Joint</th><th>Parts</th><th>Method (accepted choice)</th><th>Hardware</th><th>From</th><th>Basis</th><th>Step</th></tr></thead><tbody>
          {data.joints.map((j) => (
            <tr key={j.id}>
              <td className="mono">{j.id}</td>
              <td>{j.a_label} <span className="muted mono">({j.a})</span><br />{j.b_label} <span className="muted mono">({j.b})</span></td>
              <td><select aria-label={`Method for ${j.key}`} value={choices[j.key]?.method ?? j.method}
                onChange={(e) => setChoices({ ...choices, [j.key]: { method: e.target.value } })}>
                {data.methods.map((m) => <option key={m.method} value={m.method}>{METHOD_LABEL[m.method] ?? m.method}</option>)}</select>
                {j.adhesive && <div className="muted" style={{ fontSize: 11 }}>{j.adhesive}</div>}</td>
              <td className="mono" style={{ fontSize: 11 }}>{j.hardware.join(", ") || "-"}</td>
              <td style={{ fontSize: 12 }}>{j.source === "generator"
                ? <><span className="chip ok" title={`Generator joint ${(j.generator_joints ?? []).join(", ")}`}>generator</span>
                  <div className="muted">{(j.joint_type ?? "").replace(/_/g, " ")}</div>
                  {(j.sized_by ?? []).length > 0 && <div className="mono muted" style={{ fontSize: 11 }}>{(j.sized_by ?? []).join(", ")}</div>}
                  {j.locating_keys && <div className="muted" style={{ fontSize: 11 }}>{j.locating_keys.count} locating keys ({j.locating_keys.rule_id})</div>}</>
                : <span className="chip">inferred</span>}</td>
              <td style={{ fontSize: 12 }}>{j.basis}</td><td className="mono">{j.step ?? "-"}</td>
            </tr>))}
        </tbody></table>
        <div className="row" style={{ padding: 12, flexWrap: "wrap" }}>
          <input aria-label="Saved by" placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 150 }} />
          <input aria-label="Note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} style={{ width: 240 }} />
          <button disabled={save.isPending} onClick={() => save.mutate(false)}>Save choices</button>
          <button className="accent" disabled={save.isPending} onClick={() => save.mutate(true)}>Accept work instructions</button>
          <span className="muted">{stored ? `stored by ${stored.by}, ${new Date(stored.at).toLocaleString()}${stored.accepted ? " · ACCEPTED" : ""}` : "no stored choices (rule defaults)"}</span>
        </div>
        {save.error && <div className="alert bad" role="alert">{(save.error as Error).message}</div>}
      </div>

      <details className="card">
        <summary><b>Quality checkpoints ({data.checkpoints.length})</b> - hand-off to the inspection plan</summary>
        <p className="muted">{data.checkpoint_scheme}</p>
        <table><thead><tr><th>Id</th><th>Step</th><th>Kind</th><th>Characteristic</th><th>Acceptance</th></tr></thead><tbody>
          {data.checkpoints.map((c) => <tr key={c.id}><td className="mono">{c.id}</td><td className="mono">{c.step ?? "-"}</td><td>{c.kind}</td><td style={{ fontSize: 12 }}>{c.characteristic}</td><td className="muted" style={{ fontSize: 12 }}>{c.acceptance}</td></tr>)}
        </tbody></table>
      </details>

      <div className="card">
        <h2>Findings ({warn.length})</h2>
        {warn.length === 0 && <p className="muted">No findings.</p>}
        {warn.map((f, i) => (
          <div key={i} className="finding"><span className={"badge " + f.status}>{f.status}</span>
            <div><b>{f.code}</b> {f.rule_id && <code>{f.rule_id}</code>} {f.message}<div className="fix">Hint: {f.hint}</div></div></div>))}
        <p className="muted" style={{ fontSize: 12 }}>Rules used: {data.rule_ids_used.join(" ")}</p>
      </div>
    </div>
  );
}
