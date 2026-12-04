import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BayRequest } from "../bayApi";
import { GenFinding, GenOptions, Opt, SetFull, bayGenApi, errText } from "../bayGenApi";
import { gateChip } from "../pages/FitCheck";
import "./bay.css";

const chip = (s: string) => (s === "PASS" ? "ok" : s === "WARN" ? "warn" : s === "FAIL" ? "bad" : "");
const f1 = (v: number | null | undefined) => (v == null ? "-" : String(Math.round(v * 100) / 100));

function Pick({ label, v, set, opts }: { label: string; v: string; set: (x: string) => void; opts: Opt[] | { id: string; enabled: boolean; label?: string }[] }) {
  return (
    <label className="field">{label}
      <select value={v} onChange={(e) => set(e.target.value)} aria-label={label}>
        {opts.map((o) => <option key={o.id} value={o.id} disabled={!o.enabled}>{(o as Opt).label ?? o.id}{o.enabled ? "" : " (switched off in the rules)"}</option>)}
      </select>
    </label>
  );
}

export function SetResult({ s }: { s: SetFull }) {
  const qc = useQueryClient();
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const add = useMutation({ mutationFn: () => bayGenApi.addMasses(s.id), onSuccess: (r) => { setMsg(`Added ${r.added.length} masses to the design. ${r.note}`); setErr(""); qc.invalidateQueries(); }, onError: (e) => { setErr(errText(e)); setMsg(""); } });
  const bad = s.findings.filter((x) => x.status !== "PASS");
  return (
    <div data-testid="bayset-result">
      <div className="bay-verdict">
        <span className="big">Set {String(s.id).padStart(3, "0")}</span><span className="chip">DRAFT / UNRELEASED</span>
        {(["FAIL", "WARN", "INFO", "PASS"] as const).map((k) => <span key={k} className={"chip " + chip(k)}>{s.counts?.[k] ?? 0} {k}</span>)}
        {s.reused && <span className="chip">identical set reused</span>}
        {s.gate && <span className={"chip " + gateChip(s.gate.gate)} data-testid="bayset-gate">fit-check: {s.gate.gate}</span>}
      </div>
      <p className="muted" style={{ fontSize: 12 }}>{s.summary.disclaimer}</p>
      <div className="row" style={{ gap: 8, flexWrap: "wrap", margin: "6px 0 10px" }}>
        <a className="btn" href={bayGenApi.downloadUrl(s.id)}>Download set (zip)</a>
        <a className="btn" href={bayGenApi.bomUrl(s.id)}>BOM (csv)</a>
        {s.has_fitcheck && <Link className="btn" to={`/fit-check/${s.id}`}>Open the fit-check record</Link>}
        <button className="btn" onClick={() => add.mutate()} disabled={add.isPending}>Add printed masses to the design</button>
      </div>
      {msg && <div className="alert ok" role="status">{msg}</div>}{err && <div className="alert bad" role="alert">{err}</div>}
      {s.cg && <p data-testid="bayset-cg">{s.cg.before && s.cg.after ? <>CG x {f1(s.cg.before.cg_mm[0])} to {f1(s.cg.after.cg_mm[0])} mm ({s.cg.shift_pct_mac != null ? `${s.cg.shift_pct_mac > 0 ? "+" : ""}${s.cg.shift_pct_mac} % MAC, ` : ""}total {f1(s.cg.before.total_mass_g)} to {f1(s.cg.after.total_mass_g)} g). </> : null}<span className="muted">{s.cg.note}</span></p>}
      <h3>Parts ({s.summary.parts.length})</h3>
      <div className="bay-scroll"><table className="bay-t" data-testid="bayset-parts"><thead><tr><th>Part no.</th><th>Name</th><th className="num">Mass g</th><th>Size mm</th><th>Print</th><th>Use</th></tr></thead><tbody>
        {s.summary.parts.map((p) => <tr key={p.part_no}><td>{p.part_no}</td><td>{p.name}</td><td className="num">{f1(p.mass_g)}</td><td>{p.orientation.size_mm.map((v) => Math.round(v)).join(" x ")}</td>
          <td>{p.orientation.build_direction}{p.orientation.supports_needed ? ", supports" : ""}{p.orientation.fits ? "" : ", DOES NOT FIT BED"}</td><td>{p.in_aircraft ? "aircraft" : "fit-check tool"}</td></tr>)}</tbody></table></div>
      <h3>BOM ({s.bom.length} rows)</h3>
      <div className="bay-scroll"><table className="bay-t"><thead><tr><th>Part no.</th><th>Name</th><th className="num">Qty</th><th>Make / Buy</th><th className="num">Mass each g</th></tr></thead><tbody>
        {s.bom.map((b, i) => <tr key={i}><td>{b.part_no}</td><td>{b.name}</td><td className="num">{b.qty}</td><td>{b.make_buy}</td><td className="num">{b.mass_each_g == null ? "unknown (not in the CG)" : f1(b.mass_each_g)}</td></tr>)}</tbody></table></div>
      <h3>Findings ({bad.length} to look at, {s.findings.length} total)</h3>
      <div className="card" style={{ padding: 0 }}>{(bad.length ? bad : s.findings.slice(0, 6)).map((x: GenFinding, i) =>
        <div className="bay-find" key={i}><span className={"chip " + chip(x.status)}>{x.status}</span><div>{x.message}{x.suggested_fix && <div className="muted" style={{ fontSize: 12 }}>{x.suggested_fix}</div>}<div className="rid">{x.rule_id ?? ""}{x.part_no ? ` - ${x.part_no}` : ""}</div></div></div>)}</div>
      <h3>Checklist flags (always WARN or INFO, never PASS)</h3>
      {s.flags.map((x) => <div key={x.rule_id + x.topic} className={"bay-flag " + x.status}><b>{x.status}</b> {x.text}<div className="rid muted" style={{ fontSize: 11 }}>{x.rule_id}</div></div>)}
    </div>
  );
}

export default function BayGenerator({ did, request }: { did: number; request: BayRequest | null }) {
  const qc = useQueryClient();
  const opts = useQuery<GenOptions>({ queryKey: ["baygen-options"], queryFn: bayGenApi.options });
  const past = useQuery({ queryKey: ["baysets", did], queryFn: () => bayGenApi.forDesign(did) });
  const [mount, setMount] = useState("flange");
  const [ribs, setRibs] = useState(true);
  const [chan, setChan] = useState(true);
  const [canopy, setCanopy] = useState(false);
  const [latch, setLatch] = useState("");
  const [style, setStyle] = useState("");
  const [hinge, setHinge] = useState("");
  const [seal, setSeal] = useState("");
  const [ol, setOl] = useState("");
  const [ow, setOw] = useState("");
  const [fit, setFit] = useState(true);
  const [printer, setPrinter] = useState("");
  const [label, setLabel] = useState("");
  const [res, setRes] = useState<SetFull | null>(null);
  const [err, setErr] = useState("");
  const gen = useMutation({ mutationFn: (b: Parameters<typeof bayGenApi.generate>[1]) => bayGenApi.generate(did, b), onSuccess: (r) => { setRes(r); setErr(""); qc.invalidateQueries({ queryKey: ["baysets", did] }); }, onError: (e) => { setErr(errText(e)); setRes(null); } });
  const o = opts.data;
  if (opts.error) return <div className="alert bad" role="alert">{errText(opts.error)}</div>;
  if (!o) return null;
  const c = o.canopy;
  const first = (xs: { id: string; enabled: boolean }[]) => xs.find((x) => x.enabled)?.id ?? "";
  const lv = latch || (c ? first(c.latch_types) : ""), sv = style || (c ? first(c.opening_styles) : ""), hv = hinge || (c ? first(c.hinge_sides) : ""), tv = seal || (c ? first(c.sealing) : "");
  const run = () => {
    if (!request) return;
    const body: Parameters<typeof bayGenApi.generate>[1] = { check: request, bay: { mount, ribs, cable_channel: chan }, fitcheck: fit, printer_id: printer || null, label: label || undefined };
    if (canopy && c) {
      const cn: Record<string, unknown> = { latch_type: lv, opening_style: sv, hinge_side: hv, sealing: tv, swap_direction: "top" };
      if (ol.trim()) cn.opening_length_mm = Number(ol);
      if (ow.trim()) cn.opening_width_mm = Number(ow);
      body.canopy = cn;
    }
    gen.mutate(body);
  };
  return (
    <div className="card" style={{ marginTop: 16 }} data-testid="baygen-panel">
      <h3 style={{ marginTop: 0 }}>Generate the printable bay set</h3>
      <p className="muted" style={{ fontSize: 12 }}>Builds a NEW part set (bay shell, tray and latch, optional canopy, fit-check prints) around the item and position you checked above. The uploaded geometry is never changed.
        Rule values are placeholders ({o.placeholder_files.join(", ") || "none"}); a rule-checked part is not a structural or airworthiness approval.</p>
      {!request && <p className="muted" data-testid="baygen-needs-check">Run the bay check above first: the generator uses the same item, position, retention and connector inputs.</p>}
      <div className="bay-form">
        <Pick label="Mounting" v={mount} set={setMount} opts={o.bay.mount.map((m) => ({ id: m, enabled: true, label: m === "flange" ? "flange with screw holes" : "no flange" }))} />
        <Pick label="Printer" v={printer || o.printers[0]?.id} set={setPrinter} opts={o.printers.map((p) => ({ id: p.id, enabled: true }))} />
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={ribs} onChange={(e) => setRibs(e.target.checked)} /> Outer ribs</label>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={chan} onChange={(e) => setChan(e.target.checked)} /> Cable channel</label>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={fit} onChange={(e) => setFit(e.target.checked)} disabled={!o.fitcheck} /> Fit-check prints (gauges, datum plate)</label>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={canopy} onChange={(e) => setCanopy(e.target.checked)} disabled={!c} /> Canopy / hatch</label>
        {canopy && c && <fieldset data-testid="canopy-options"><legend>Canopy options (every option from canopy.yaml)</legend>
          <div className="bay-form">
            <Pick label="Latch" v={lv} set={setLatch} opts={c.latch_types} />
            <Pick label="Opening" v={sv} set={setStyle} opts={c.opening_styles} />
            <Pick label="Hinge side" v={hv} set={setHinge} opts={c.hinge_sides} />
            <Pick label="Sealing" v={tv} set={setSeal} opts={c.sealing} />
            <label className="field">Opening length (mm), optional<input inputMode="decimal" value={ol} onChange={(e) => setOl(e.target.value)} /></label>
            <label className="field">Opening width (mm), optional<input inputMode="decimal" value={ow} onChange={(e) => setOw(e.target.value)} /></label>
          </div>
          <div className="muted" style={{ fontSize: 12 }}>{[...c.latch_types, ...c.opening_styles, ...c.sealing].filter((x) => [lv, sv, tv].includes(x.id)).map((x) => x.effect_note).filter(Boolean).join(" ")}</div>
        </fieldset>}
        <label className="field wide">Label (optional)<input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. 6S pack tray, hinged hatch" /></label>
      </div>
      <div className="row" style={{ gap: 10, marginTop: 10 }}><button className="primary" onClick={run} disabled={!request || gen.isPending} data-testid="baygen-run">{gen.isPending ? "Generating (about 10 s)..." : "Generate bay set"}</button></div>
      {err && <div className="alert bad" role="alert" data-testid="baygen-error" style={{ marginTop: 10 }}>{err}</div>}
      {res && <div style={{ marginTop: 14 }}><SetResult s={res} /></div>}
      {(past.data?.sets.length ?? 0) > 0 && <><h3>Sets of this design</h3>
        <div className="bay-scroll"><table className="bay-t" data-testid="baygen-past"><thead><tr><th>Set</th><th>Item</th><th>Parts</th><th>By</th><th>Fit-check</th><th></th></tr></thead><tbody>
          {past.data!.sets.map((s) => <tr key={s.id}><td>{String(s.id).padStart(3, "0")}</td><td>{s.item}</td><td>{s.part_numbers.length}</td><td>{s.created_by}</td>
            <td>{s.gate && <span className={"chip " + gateChip(s.gate.gate)}>{s.gate.gate}</span>}</td><td><button className="btn" onClick={() => bayGenApi.get(s.id).then(setRes).catch((e) => setErr(errText(e)))}>Show</button> <Link to={`/fit-check/${s.id}`}>Fit-check</Link></td></tr>)}</tbody></table></div></>}
    </div>
  );
}
