import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KoBox, KoInput, KoItem, KoReport, emptyKo, errText, keepoutApi } from "../keepoutApi";
import { Status } from "../harnessApi";
import { useMe } from "../auth";
import "./sourcing.css";
import "./harness.css";

const CHIP: Record<Status, string> = { PASS: "ok", INFO: "", WARN: "warn", FAIL: "bad" };
const SRC_COL: Record<string, string> = { carbon: "#8b5cf6", metal: "#64748b", battery: "#f59e0b", motor: "#ef4444", esc: "#ec4899" };
const num = (s: string): number => { const v = Number(s); return Number.isFinite(v) ? v : 0; };
const f1 = (v: number) => v.toFixed(1);

/** Top view (X aft, Y starboard) of the antenna boxes, their keep-out zones and the checked sources. Boxes only: no RF pattern is drawn. */
export function TopView({ rep }: { rep: KoReport }) {
  const boxes: KoBox[] = [...rep.antennas.map((a) => a.box), ...rep.sources.map((s) => s.box), ...rep.zones.flatMap((z) => Object.values(z.boxes))];
  if (!boxes.length) return null;
  const x0 = Math.min(...boxes.map((b) => b.min[0])), x1 = Math.max(...boxes.map((b) => b.max[0]));
  const y0 = Math.min(...boxes.map((b) => b.min[1])), y1 = Math.max(...boxes.map((b) => b.max[1]));
  const W = 720, pad = 14, sc = Math.min((W - 2 * pad) / Math.max(x1 - x0, 1), 360 / Math.max(y1 - y0, 1));
  const H = (y1 - y0) * sc + 2 * pad;
  // aft (+X) is drawn to the left like the aircraft plan view with the nose to the right; starboard (+Y) is down
  const X = (x: number) => W - pad - (x - x0) * sc, Y = (y: number) => pad + (y - y0) * sc;
  const rect = (b: KoBox, props: React.SVGProps<SVGRectElement>, k: string) => <rect key={k} x={X(b.max[0])} y={Y(b.min[1])} width={Math.max((b.max[0] - b.min[0]) * sc, 1.5)} height={Math.max((b.max[1] - b.min[1]) * sc, 1.5)} {...props} />;
  const hit = new Set(rep.overlaps.map((o) => o.source));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Top view of the antenna keep-out zones" data-testid="ko-topview" style={{ maxHeight: 420, background: "var(--soft)", borderRadius: 8 }}>
      {rep.zones.flatMap((z) => Object.entries(z.boxes).filter(([, b], i, a) => a.findIndex(([, c]) => c.min.join() === b.min.join() && c.max.join() === b.max.join()) === i)
        .map(([k, b]) => rect(b, { fill: SRC_COL[k], fillOpacity: 0.05, stroke: SRC_COL[k], strokeOpacity: 0.5, strokeDasharray: "4 3", strokeWidth: 1 }, `z-${z.antenna}-${k}`)))}
      {rep.sources.map((s) => rect(s.box, { fill: SRC_COL[s.kind], fillOpacity: 0.55, stroke: hit.has(s.id) ? "var(--bad)" : SRC_COL[s.kind], strokeWidth: hit.has(s.id) ? 2.5 : 1 }, "s-" + s.id))}
      {rep.antennas.map((a) => rect(a.box, { fill: "var(--accent)", stroke: "var(--ink)", strokeWidth: 1.5 }, "a-" + a.id))}
      {rep.antennas.map((a) => <text key={"t" + a.id} x={X(a.box.max[0])} y={Y(a.box.min[1]) - 3} fontSize="11" fill="var(--ink)">{a.id}</text>)}
    </svg>
  );
}

function ItemTable({ title, items, kinds, onChange, locked, testid }: { title: string; items: KoItem[]; kinds: string[]; onChange: (x: KoItem[]) => void; locked: boolean; testid: string }) {
  const set = (i: number, p: Partial<KoItem>) => onChange(items.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const vec = (i: number, key: "center_mm" | "size_mm", k: number, v: string) => set(i, { [key]: items[i][key].map((c, j) => (j === k ? num(v) : c)) } as Partial<KoItem>);
  const add = () => { let k = items.length + 1; const pre = title.startsWith("Antenna") ? "ant" : "src"; while (items.some((x) => x.id === `${pre}${k}`)) k++;
    onChange([...items, { id: `${pre}${k}`, name: `${pre === "ant" ? "Antenna" : "Source"} ${k}`, kind: kinds[0], center_mm: [0, 0, 0], size_mm: [20, 20, 20], note: "" }]); };
  return (
    <div className="card flat"><div className="row between"><h2>{title}</h2><button disabled={locked} onClick={add} data-testid={testid}>Add</button></div>
      <div className="sr-scroll"><table className="sr-bom"><thead><tr><th>Id</th><th>Name</th><th>Kind</th><th colSpan={3}>Centre X / Y / Z mm</th><th colSpan={3}>Size X / Y / Z mm</th><th /></tr></thead><tbody>
        {items.map((x, i) => <tr key={i}>
          <td><input aria-label="id" className="hx-id" disabled={locked} value={x.id} onChange={(e) => set(i, { id: e.target.value })} /></td>
          <td><input aria-label="name" disabled={locked} value={x.name} onChange={(e) => set(i, { name: e.target.value })} /></td>
          <td><select aria-label="kind" disabled={locked} value={x.kind} onChange={(e) => set(i, { kind: e.target.value })}>{kinds.map((k) => <option key={k}>{k}</option>)}</select></td>
          {[0, 1, 2].map((k) => <td key={"c" + k}><input aria-label={`centre ${"xyz"[k]}`} className="hx-xyz" inputMode="decimal" disabled={locked} value={x.center_mm[k]} onChange={(e) => vec(i, "center_mm", k, e.target.value)} /></td>)}
          {[0, 1, 2].map((k) => <td key={"s" + k}><input aria-label={`size ${"xyz"[k]}`} className="hx-xyz" inputMode="decimal" disabled={locked} value={x.size_mm[k]} onChange={(e) => vec(i, "size_mm", k, e.target.value)} /></td>)}
          <td><button disabled={locked} aria-label="remove" onClick={() => onChange(items.filter((_, j) => j !== i))}>Remove</button></td></tr>)}
        {!items.length && <tr><td colSpan={10} className="muted">{title.startsWith("Antenna") ? "No antenna entered. Add the GPS or radio antenna with its centre and box size." : "No extra source entered."}</td></tr>}
      </tbody></table></div></div>
  );
}

/** Antenna / GPS keep-out zones. Geometry only: there is no RF analysis. */
export default function KeepoutTab({ did, locked }: { did: number; locked: boolean }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["keepout", did], queryFn: () => keepoutApi.get(did) });
  const [inp, setInp] = useState<KoInput | null>(null);
  const [who, setWho] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { if (q.data && inp === null) setInp(q.data.input ?? emptyKo()); }, [q.data, inp]);
  const save = useMutation({
    mutationFn: (x: KoInput) => keepoutApi.put(did, x, who || me?.user?.username || ""),
    onSuccess: (s) => { setInp(s.input); setMsg({ ok: true, text: "Saved." }); qc.setQueryData(["keepout", did], s); qc.invalidateQueries({ queryKey: ["design", did] }); },
    onError: (e) => setMsg({ ok: false, text: errText(e) }),
  });
  if (q.error) return <div className="alert bad" role="alert">{errText(q.error)}</div>;
  if (!q.data || !inp) return <p className="muted">Loading...</p>;
  const { presets, report: rep, rules_missing } = q.data;
  const dirty = JSON.stringify(inp) !== JSON.stringify(q.data.input);
  const antKinds = presets.antenna_kinds.map((k) => k.id);
  const pmNames = Array.from(new Set([...presets.proposals.map((p) => p.name), ...Object.keys(inp.point_mass_kinds)])).sort();
  const installed = (rep?.antennas ?? []).filter((a) => a.origin === "installed component");
  return (
    <div style={{ display: "grid", gap: 14 }} data-testid="keepout-tab">
      <div className="alert warn" role="note"><b>Geometry only, no RF analysis.</b> {presets.disclaimer}</div>
      {rules_missing && <div className="alert bad" role="alert"><b>{rules_missing.code}</b>: {rules_missing.message}</div>}
      {locked && <div className="alert">This design version is frozen (in review, approved or released): create a new version to change the keep-out items.</div>}
      {msg && <div className={"alert " + (msg.ok ? "ok" : "bad")} role="status">{msg.text}</div>}
      <div className="row between">
        <div className="row">
          {!me?.user && <label className="field">Your name<input value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 140 }} /></label>}
          <button className="primary" data-testid="keepout-save" disabled={locked || !dirty || save.isPending} onClick={() => save.mutate(inp)}>{save.isPending ? "Saving..." : "Save keep-out items"}</button>
          {dirty && <span className="muted">unsaved changes</span>}
          <Link className="btn" to={`/designs/${did}/view?keepout=1`}>Show zones in 3D</Link>
        </div>
        <div className="row"><a className="btn" href={keepoutApi.exportUrl(did, "csv")}>CSV</a></div>
      </div>
      <ItemTable title="Antenna and GPS items" items={inp.antennas} kinds={antKinds} onChange={(a) => setInp({ ...inp, antennas: a })} locked={locked} testid="keepout-add-antenna" />
      {installed.length > 0 && <div className="card flat"><h2>Installed antenna components</h2><p className="muted">Taken from the design (box = the part's bounding box). Set their kind here; the default is the rule's component default.</p>
        {installed.map((a) => <label className="field" key={a.id}>{a.name} ({a.id.replace("cmp_", "")})<select aria-label={`kind of ${a.id}`} disabled={locked} value={inp.antenna_kinds[a.id.replace("cmp_", "")] ?? a.kind}
          onChange={(e) => setInp({ ...inp, antenna_kinds: { ...inp.antenna_kinds, [a.id.replace("cmp_", "")]: e.target.value } })}>{antKinds.map((k) => <option key={k}>{k}</option>)}</select></label>)}</div>}
      <ItemTable title="Extra sources (motors, ESCs, anything not in the design geometry)" items={inp.sources} kinds={presets.source_kinds} onChange={(a) => setInp({ ...inp, sources: a })} locked={locked} testid="keepout-add-source" />
      {pmNames.length > 0 && <div className="card flat"><h2>Point masses as sources</h2>
        <p className="muted">A point mass is only checked when you give it a source kind. The proposal comes from keywords in its name (KOZ-SRC-001) and is never applied by itself.</p>
        <table className="sr-bom"><tbody>{pmNames.map((n) => { const prop = presets.proposals.find((p) => p.name === n);
          return <tr key={n}><td><b>{n}</b></td><td className="muted">{prop?.proposed_kind ? `proposal: ${prop.proposed_kind} (keyword "${prop.keyword}")` : "no proposal"}</td>
            <td><select aria-label={`kind of ${n}`} disabled={locked} value={inp.point_mass_kinds[n] ?? ""} onChange={(e) => { const m = { ...inp.point_mass_kinds }; if (e.target.value) m[n] = e.target.value; else delete m[n]; setInp({ ...inp, point_mass_kinds: m }); }}>
              <option value="">not checked</option>{presets.source_kinds.map((k) => <option key={k}>{k}</option>)}<option value="ignore">ignore</option></select></td></tr>; })}</tbody></table></div>}

      {rep && <>
        <div className="kpis">
          <div className="kpi"><div className="eyebrow">Result</div><div className="v"><span className={"chip " + CHIP[rep.status]} data-testid="keepout-status">{rep.status}</span></div><div className="muted">never PASS: sign-off flags</div></div>
          <div className="kpi"><div className="eyebrow">Antennas</div><div className="v">{rep.totals.antennas_count}</div></div>
          <div className="kpi"><div className="eyebrow">Sources checked</div><div className="v">{rep.totals.sources_count}</div></div>
          <div className="kpi"><div className="eyebrow">Overlaps</div><div className="v" data-testid="keepout-overlaps">{rep.totals.overlaps_count}</div></div>
        </div>
        {dirty && <div className="alert">The report below is for the saved items; save to update it.</div>}
        <div className="card flat"><h2>Top view</h2><TopView rep={rep} />
          <div className="ko-legend"><span><i style={{ background: "var(--accent)" }} />antenna</span>{Object.entries(SRC_COL).map(([k, c]) => <span key={k}><i style={{ background: c }} />{k}</span>)}<span>dashed = zone, red outline = overlap. X aft is drawn to the left, Y starboard down.</span></div></div>
        <div className="card flat"><h2>Overlaps ({rep.overlaps.length})</h2>
          {rep.overlaps.length === 0 ? <p className="muted">No source is inside a zone. This is not a statement that the radio link or the GPS works.</p> :
            <div className="sr-scroll"><table className="sr-bom" data-testid="keepout-overlap-table"><thead><tr><th>Antenna</th><th>Source</th><th>Kind</th><th className="num">Distance rule mm</th><th className="num">Gap mm</th><th className="num">Intrusion mm</th></tr></thead><tbody>
              {rep.overlaps.map((o, i) => <tr key={i}><td>{o.antenna}</td><td><b>{o.source_name}</b><div className="muted mono">{o.source} ({o.origin})</div></td><td>{o.source_kind}</td><td className="num">{o.required_mm}</td><td className="num">{f1(o.gap_mm)}</td><td className="num"><b>{f1(o.intrusion_mm)}</b></td></tr>)}</tbody></table></div>}</div>
        <div className="grid2">
          <div className="card flat"><h2>Findings ({rep.findings.length})</h2>{rep.findings.length === 0 && <p className="muted">No finding.</p>}
            {rep.findings.map((f, i) => <div className="sr-finding" key={i}><span className={"chip " + CHIP[f.status]}>{f.status}</span><div><b>{f.message}</b><div className="muted"><code>{f.rule_id}</code> {f.code} - {f.hint}</div></div></div>)}</div>
          <div className="card flat"><h2>Checklist (never PASS)</h2>{rep.flags.map((f) => <div className="sr-finding" key={f.rule_id}><span className={"chip " + CHIP[f.status]}>{f.status}</span><div>{f.text}<div className="muted"><code>{f.rule_id}</code> sign-off: {f.required_signoff_role}</div></div></div>)}</div>
        </div>
      </>}
    </div>
  );
}
