import { useEffect, useState } from "react";
import ProgressBanner from "./ProgressBanner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MouldPart, mouldingApi, MQuery, Target } from "../mouldingApi";
import MouldPackCard from "./MouldPackCard";
import MouldingViewer from "./MouldingViewer";
import HelpLink from "./HelpLink";

const n = (v: number | null | undefined, d = 1) => (v == null ? "-" : v.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: d }));
const loc = (p: number[] | null | undefined) => (p ? `[${p.map((x) => x.toFixed(0)).join(", ")}]` : "-");
const FAM: Record<string, string> = { injection: "injection moulded", foam: "EPP / EPO bead foam", composite: "composite layup mould" };

function Findings({ p }: { p: MouldPart }) {
  const rows = p.findings.filter((f) => f.status !== "PASS");
  return (
    <div>
      {rows.map((f, i) => (
        <div key={i} className="finding" style={{ gridTemplateColumns: "52px 1fr", padding: "4px 0" }}>
          <span className={"badge " + f.status}>{f.status}</span>
          <div><b>{f.check}</b> <code>{f.rule_id}</code> {f.message}{f.location_mm && <span className="muted mono"> @ {loc(f.location_mm)} mm</span>}
            {f.suggested_fix && <div className="fix">Fix: {f.suggested_fix}</div>}</div>
        </div>))}
      {rows.length === 0 && <p className="muted">No WARN or FAIL findings.</p>}
      <details><summary className="muted">{p.findings.filter((f) => f.status === "PASS").length} PASS findings</summary>
        <ul>{p.findings.filter((f) => f.status === "PASS").map((f, i) => <li key={i}><code>{f.rule_id}</code> {f.message}</li>)}</ul></details>
    </div>
  );
}

function PartDetail({ t, id, p, onSaved }: { t: Target; id: number; p: MouldPart; onSaved: () => void }) {
  const [pull, setPull] = useState("");
  const [eject, setEject] = useState("");
  const [finish, setFinish] = useState("");
  const [fix, setFix] = useState<boolean | undefined>(undefined);
  const [who, setWho] = useState("");
  useEffect(() => { setPull(""); setEject(""); setFinish(""); setFix(undefined); }, [p.part_no]);
  const q: MQuery = { part: p.part_no, pull: pull || undefined, eject: eject || undefined, finish: finish || undefined, draft_fix: fix };
  const detail = useQuery({ queryKey: ["moulding", t, id, q], queryFn: () => mouldingApi.report(t, id, q), placeholderData: (x) => x, retry: false });
  const view = useQuery({ queryKey: ["moulding-view", t, id, q], queryFn: () => mouldingApi.viewer(t, id, q), placeholderData: (x) => x, retry: false });
  const cur = detail.data?.parts.find((x) => x.part_no === p.part_no) ?? p;
  const save = useMutation({
    mutationFn: () => mouldingApi.save(t, id, { part_no: p.part_no, pull: pull || cur.pull.axis, eject: eject || cur.eject, finish: finish || cur.finish,
      draft_fix: fix ?? cur.draft_correction?.status === "derived", accepted_by: who.trim() || "web" }),
    onSuccess: onSaved,
  });
  const g = cur.gating, tl = cur.tooling, f = cur.foam, ej = cur.ejection;
  const stored = detail.data?.choices[p.part_no];
  return (
    <div className="card" data-testid="moulding-part">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}><span className="mono">{cur.part_no}</span> <span className="muted" style={{ fontSize: 14 }}>{cur.name} · {FAM[cur.family]} · {cur.material_id ?? "no material"}</span></h2>
        {(detail.isFetching || view.isFetching) && <span className="muted">updating...</span>}
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <label>Pull direction <select aria-label="Pull direction" value={pull} onChange={(e) => setPull(e.target.value)}>
          <option value="">{stored?.pull ? `stored (${stored.pull})` : `rule (${p.pull.axis.toUpperCase()})`}</option>
          <option value="auto">auto</option><option value="z">Z</option><option value="y">Y</option><option value="x">X</option></select></label>
        <label>Ejection side <select aria-label="Ejection side" value={eject} onChange={(e) => setEject(e.target.value)}>
          <option value="">{stored?.eject ? `stored (${stored.eject})` : "rule"}</option><option value="auto">auto</option><option value="+">+ axis</option><option value="-">- axis</option></select></label>
        <label>Finish <select aria-label="Finish" value={finish} onChange={(e) => setFinish(e.target.value)}>
          <option value="">{stored?.finish ? `stored (${stored.finish})` : "polished"}</option><option value="polished">polished</option><option value="textured">textured (cosmetic side)</option></select></label>
        <label><input type="checkbox" aria-label="Draft-corrected variant" checked={fix ?? !!stored?.draft_fix} onChange={(e) => setFix(e.target.checked)} /> derived draft-corrected variant</label>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <input aria-label="Accepted by" placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 150 }} />
        <button className="accent" disabled={save.isPending} onClick={() => save.mutate()}>Accept these choices</button>
        <span className="muted">{stored ? `accepted: pull ${stored.pull}, eject ${stored.eject}, ${stored.finish}${stored.draft_fix ? ", draft fix" : ""} by ${stored.by}, ${new Date(stored.at).toLocaleString()}` : "no accepted choices (rule defaults)"}</span>
      </div>
      {save.error && <div className="alert bad" role="alert">{(save.error as Error).message}</div>}
      {detail.error && <div className="alert bad" role="alert">{(detail.error as Error).message}</div>}

      <div className="grid2" style={{ marginTop: 12, alignItems: "start" }}>
        <div>
          {view.data ? <MouldingViewer v={view.data} /> : <div className="muted" style={{ height: 380 }}>{view.error ? (view.error as Error).message : "Loading overlay..."}</div>}
          <p className="muted" style={{ fontSize: 12 }}>Pull {cur.parting.axis.toUpperCase()} ({cur.pull.chosen_by === "rule" ? `rule: ${cur.pull.rule}` : "chosen by a person"}). Candidates: {cur.pull.candidates.map((c) => `${c.axis.toUpperCase()} undercut ${n(c.undercut_area_mm2, 0)} mm², min draft ${c.min_draft_deg}°`).join(" · ")}</p>
        </div>
        <div>
          <div className="kpis" style={{ gridTemplateColumns: "repeat(2, 1fr)" }}>
            <div className="kpi"><div className="eyebrow">Parting line</div><div className="v" style={{ fontSize: 20 }}>{n(cur.parting.length_mm, 0)} mm</div>
              <div className="s">{cur.parting.planar ? `flat plane at ${cur.parting.axis.toUpperCase()} = ${cur.parting.level_mm} mm` : `STEPPED (${cur.parting.level_range_mm} mm)`} · {cur.parting.loops.length} loop(s)</div></div>
            <div className="kpi"><div className="eyebrow">Side actions</div><div className="v">{tl.slides} / {tl.lifters}</div><div className="s">slides / lifters · undercut {n(cur.undercut_area_mm2, 0)} mm²</div></div>
            {g && <div className="kpi"><div className="eyebrow">Gates · flow / wall</div><div className="v">{g.gate_count} · {n(g.worst_flow_ratio, 0)}:1</div><div className="s">limit {g.max_flow_length_ratio ?? "-"}:1, wall {g.nominal_wall_mm ?? "-"} mm</div></div>}
            {tl.clamp_force_t != null && <div className="kpi"><div className="eyebrow">Clamp force</div><div className="v">{n(tl.clamp_force_t, 1)} t</div><div className="s">{tl.cavities_total} cav · shot {n(tl.shot_weight_g)} g · press {tl.press ?? "NONE FITS"}</div></div>}
            {f && <div className="kpi"><div className="eyebrow">Foam wall</div><div className="v" style={{ fontSize: 20 }}>{f.wall_p10_mm ?? "-"} – {f.wall_p90_mm ?? "-"} mm</div><div className="s">min {f.min_wall_mm} / max {f.max_thickness_mm} mm · {f.fill_guns.length} fill gun(s)</div></div>}
            {cur.wall_map && <div className="kpi" data-testid="wall-kpi"><div className="eyebrow">Wall map</div><div className="v" style={{ fontSize: 20 }}>
              {cur.wall_map.status === "measured" ? `${n(cur.wall_map.min_mm, 1)} – ${n(cur.wall_map.max_mm, 1)} mm` : "not measured"}</div>
              <div className="s">rule {cur.wall_map.min_wall_mm} – {cur.wall_map.max_wall_mm} mm · thin {n(cur.wall_map.thin_pct)} % · thick {n(cur.wall_map.thick_pct)} %
                {cur.wall_map.variation_ratio != null && ` · p90/p10 ${n(cur.wall_map.variation_ratio, 2)} (max ${cur.wall_map.max_wall_variation_ratio})`} · <code>{cur.wall_map.rule_id}</code></div></div>}
            <div className="kpi"><div className="eyebrow">Draft</div><div className="v" style={{ fontSize: 20 }}>{cur.draft.min_draft_deg ?? "-"}° min</div><div className="s">{cur.draft.deficiency_count} region(s) below {cur.draft.required_deg.polished}° / {cur.draft.required_deg.textured}° textured · <code>{cur.draft.rule_id}</code></div></div>
          </div>
          <table style={{ marginTop: 8 }}><tbody>
            <tr><td>Tool</td><td>{tl.cavities_total} cavit{tl.cavities_total === 1 ? "y" : "ies"} ({tl.layout}) × {tl.tools} tool(s), {tl.mould_mm.map((x) => n(x, 0)).join(" × ")} mm, {n(tl.mould_weight_kg, 0)} kg, SPI {tl.spi_class}</td></tr>
            <tr><td>Cycle / loading</td><td>{n(tl.cycle_s)} s · {n(tl.machine_loading_pct)} % · {n(tl.cycles_per_tool_over_amortisation, 0)} cycles / tool over {tl.amortisation_months} months</td></tr>
            {cur.shrink && <tr><td>Shrink</td><td>{cur.shrink.shrink_pct} % (<code>{cur.shrink.rule_id}</code>): {cur.shrink.key_dimensions.map((k) => `${k.dimension.replace("_mm", "")} ${k.part_mm} → ${k.cavity_mm} mm`).join(" · ")}</td></tr>}
            {cur.warpage && <tr><td>Warpage</td><td><span className={"chip " + (cur.warpage.status === "WARN" ? "warn" : "ok")}>{cur.warpage.status}</span> L / wall {n(cur.warpage.ratio, 0)}:1 (limit {cur.warpage.limit}:1)</td></tr>}
            {cur.vents && <tr><td>{cur.vents.kind === "steam_vent" ? "Steam vents" : "Air vents"}</td><td>{cur.vents.note} <code>{cur.vents.rule_id}</code></td></tr>}
            {ej && <tr><td>Ejection</td><td>{ej.message} Push {ej.push_direction}.</td></tr>}
            {cur.draft_correction && <tr><td>Draft correction</td><td><span className={"chip " + (cur.draft_correction.status === "derived" ? "ok" : cur.draft_correction.status === "refused" ? "warn" : "")}>{cur.draft_correction.status}</span>{" "}
              {cur.draft_correction.status === "derived" ? `${cur.draft_correction.faces_changed_count} wall(s) tilted; volume ${n(cur.draft_correction.volume_before_mm3, 0)} → ${n(cur.draft_correction.volume_after_mm3, 0)} mm³ (${cur.draft_correction.change_id}); source unchanged` :
                `${cur.draft_correction.code ?? ""} ${cur.draft_correction.message} ${cur.draft_correction.hint ?? ""}`}</td></tr>}
          </tbody></table>
        </div>
      </div>

      {g && <><h3>Gates and weld lines</h3>
        <table><thead><tr><th>Gate</th><th>Location mm</th><th className="num">Flow length mm</th><th className="num">Flow / wall</th><th>Placement</th></tr></thead><tbody>
          {g.gates.map((x) => <tr key={x.id}><td className="mono">{x.id}</td><td className="mono">{loc(x.location_mm)}</td><td className="num">{n(x.flow_length_mm)}</td>
            <td className="num"><span className={"chip " + (x.within_limit === false ? "bad" : "ok")}>{n(x.flow_ratio, 0)}:1</span></td><td className="muted">{x.placement}</td></tr>)}
          {g.weld_lines.map((w) => <tr key={w.id}><td className="mono">{w.id}</td><td className="mono">{loc(w.location_mm)}</td><td colSpan={3} className="muted">weld line ({w.kind.replace(/_/g, " ")})</td></tr>)}
        </tbody></table>
        <p className="muted" style={{ fontSize: 12 }}>Fill {n(g.fill_volume_cm3, 2)} cm³ · part {n(g.part_mass_g)} g · {g.flow_method}.</p></>}
      {f && <><h3>Bead-foam moulding</h3><ul>{f.orientation_hints.map((h, i) => <li key={i}>{h}</li>)}</ul></>}
      {(cur.side_actions.length > 0 || cur.shut_offs.length > 0) && <><h3>Undercuts and shut-offs</h3>
        <table><thead><tr><th>Id</th><th>Kind</th><th>Where (mm)</th><th className="num">Area mm²</th><th>Action</th></tr></thead><tbody>
          {cur.side_actions.map((s) => <tr key={s.id}><td className="mono">{s.id}</td><td>undercut</td><td className="mono">{loc(s.centre_mm)}</td><td className="num">{n(s.area_mm2, 0)}</td><td>{s.action} moving {s.direction} ({s.free_pct}% free)</td></tr>)}
          {cur.shut_offs.map((s) => <tr key={s.id}><td className="mono">{s.id}</td><td>{s.kind.replace(/_/g, " ")}</td><td className="mono">{loc(s.centre_mm)}</td><td className="num">-</td><td><span className={"chip " + (s.risk === "high" ? "warn" : "")}>{s.risk} risk</span> {s.wall_min_draft_deg != null && `wall draft ${s.wall_min_draft_deg}°`}</td></tr>)}
        </tbody></table></>}
      {cur.draft.deficiencies.length > 0 && <><h3>Draft deficiencies</h3>
        <table><thead><tr><th>Id</th><th>Side</th><th>Where (mm)</th><th className="num">Area mm²</th><th className="num">Draft</th><th className="num">Required</th></tr></thead><tbody>
          {cur.draft.deficiencies.slice(0, 20).map((r) => <tr key={r.id}><td className="mono">{r.id}</td><td>{r.half} ({r.surface})</td><td className="mono">{loc(r.centre_mm)}</td><td className="num">{n(r.area_mm2, 0)}</td><td className="num">{r.min_draft_deg}°</td><td className="num">{r.required_deg}°</td></tr>)}
        </tbody></table></>}
      <h3>Findings</h3>
      <Findings p={cur} />
    </div>
  );
}

export default function MouldingTab({ t, id }: { t: Target; id: number }) {
  const qc = useQueryClient();
  const [vol, setVol] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const q: MQuery = { volume_per_month: vol.trim() === "" ? undefined : Number(vol) };
  const { data, error, isFetching } = useQuery({ queryKey: ["moulding", t, id, q], queryFn: () => mouldingApi.report(t, id, q), placeholderData: (x) => x, retry: false });
  useEffect(() => { if (data && vol === "") setVol(String(data.volume.aircraft_per_month)); }, [data, vol]);
  useEffect(() => { if (data && !sel && data.parts.length) setSel(data.parts[0].part_no); }, [data, sel]);
  if (error && !data) return <div className="alert bad" role="alert">{(error as Error).message}</div>;
  if (!data) return <><p className="muted">Checking parting lines, draft, gates and ejection...</p><ProgressBanner t={t} id={id} analysis="moulding" active={isFetching} /></>;
  const T = data.totals;
  const p = data.parts.find((x) => x.part_no === sel);
  return (
    <div data-testid="moulding-tab">
      <ProgressBanner t={t} id={id} analysis="moulding" active={isFetching} />
      <HelpLink to="moulding" label="Moulding" />
      <div className="alert warn">{data.disclaimer}</div>
      <div className="card">
        <div className="row">
          <label>Aircraft per month <input aria-label="Aircraft per month" type="number" min={1} value={vol} onChange={(e) => setVol(e.target.value)} style={{ width: 110 }} /></label>
          {isFetching && <span className="muted">updating...</span>}
          <span className="spacer" />
          <a className="btn sm" href={mouldingApi.exportUrl(t, id, q, "md")}>moulding_report.md</a>
          <a className="btn sm" href={mouldingApi.exportUrl(t, id, q, "csv")}>tooling_list.csv</a>
          <a className="btn sm accent" href={mouldingApi.zipUrl(t, id)}>Tooling export (core / cavity, briefs)</a>
        </div>
        {data.placeholder_rules && <p className="muted" style={{ marginBottom: 0 }}><span className="chip warn">PLACEHOLDER moulding rules</span> every pressure, limit, shrink and press is an example value.</p>}
      </div>
      <MouldPackCard t={t} id={id} />
      <div className="kpis">
        <div className="kpi"><div className="eyebrow">Moulds</div><div className="v">{T.moulds}</div><div className="s">{T.tools} tool(s) incl. duplicates for rate</div></div>
        <div className="kpi"><div className="eyebrow">Slides / lifters</div><div className="v">{T.slides} / {T.lifters}</div><div className="s">side actions over all tools</div></div>
        <div className="kpi"><div className="eyebrow">Tooling estimate</div><div className="v" style={{ fontSize: 20 }}>{n(T.tooling_eur_estimate[0], 0)} – {n(T.tooling_eur_estimate[1], 0)} €</div><div className="s">DFM tooling range + side-action adders</div></div>
        <div className="kpi"><div className="eyebrow">Tool steel / alu</div><div className="v">{n(T.mould_weight_kg, 0)} kg</div><div className="s">estimated mould mass</div></div>
      </div>
      <div className="card" style={{ padding: 4 }}>
        <h2 style={{ padding: "12px 12px 0" }}>Tooling list</h2>
        <table><thead><tr><th>Mould</th><th>Parts</th><th>Kind</th><th className="num">Cav.</th><th className="num">Tools</th><th className="num">Slides / lifters</th><th>Mould mm</th><th className="num">kg</th><th>SPI</th><th>Press</th><th className="num">Clamp t</th><th className="num">Cycle s</th><th>Status</th></tr></thead><tbody>
          {data.tooling_list.map((r) => <tr key={r.mould_id}><td className="mono">{r.mould_id}</td><td className="mono" style={{ fontSize: 12 }}>{r.parts.join(", ")}</td><td className="muted" style={{ fontSize: 12 }}>{r.kind}</td>
            <td className="num">{r.cavities_total}</td><td className="num">{r.tools}</td><td className="num">{r.slides} / {r.lifters}</td><td className="mono" style={{ fontSize: 12 }}>{r.mould_mm.map((x) => n(x, 0)).join(" × ")}</td>
            <td className="num">{n(r.mould_weight_kg, 0)}</td><td>{r.spi_class}</td><td className="mono">{r.press ?? (r.family === "injection" ? "none fits" : "-")}</td><td className="num">{n(r.clamp_force_t)}</td><td className="num">{n(r.cycle_s)}</td>
            <td><span className={"chip " + (r.status === "PASS" ? "ok" : "bad")}>{r.status}</span></td></tr>)}
          {data.tooling_list.length === 0 && <tr><td colSpan={13} className="muted">No moulded parts.</td></tr>}
        </tbody></table>
      </div>
      <div className="row" style={{ flexWrap: "wrap", gap: 8, margin: "12px 0" }}>
        {data.parts.map((x) => (
          <button key={x.part_no} className={"sm " + (x.part_no === sel ? "primary" : "")} onClick={() => setSel(x.part_no)} data-testid={`mould-card-${x.part_no}`}>
            <span className="mono">{x.part_no}</span> · {x.family} · pull {x.parting.axis.toUpperCase()}{" "}
            {x.summary.FAIL > 0 && <span className="chip bad">{x.summary.FAIL} FAIL</span>} {x.summary.WARN > 0 && <span className="chip warn">{x.summary.WARN} WARN</span>}
          </button>))}
      </div>
      {p && <PartDetail key={p.part_no} t={t} id={id} p={p} onSaved={() => qc.invalidateQueries({ queryKey: ["moulding", t, id] })} />}
      {data.not_moulded.length > 0 && <div className="card"><h2>Not moulded</h2><ul>{data.not_moulded.map((x) => <li key={x.part_no}><span className="mono">{x.part_no}</span> {x.name !== x.part_no && x.name} <span className="muted">— {x.reason}</span></li>)}</ul></div>}
      <p className="muted" style={{ fontSize: 12 }}>Rule set <code>{data.ruleset_id}</code> · rules used: {data.rule_ids_used.map((r) => <code key={r} style={{ marginRight: 4 }}>{r}</code>)}</p>
    </div>
  );
}
