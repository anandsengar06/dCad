import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MResult, errText, recoveryApi } from "../mountsApi";
import { Field, ResultView, Vec, f } from "./MountsCommon";

const N = (v: string, what: string) => { if (v.trim() === "") return undefined; const n = Number(v); if (!Number.isFinite(n)) throw new Error(`${what}: '${v}' is not a number`); return n; };
const blank = { pos: ["", "0", ""], dir: "up", cd: "", pd: "", pl: "", mass: "", line: "0", latch: "", material: "", vol: "" };

export default function RecoveryTab({ did }: { did: number }) {
  const qc = useQueryClient();
  const pq = useQuery({ queryKey: ["rcv-presets"], queryFn: recoveryApi.presets });
  const sq = useQuery({ queryKey: ["rcv-stored", did], queryFn: () => recoveryApi.get(did) });
  const [s, setS] = useState({ ...blank });
  const [obst, setObst] = useState<any[]>([]);
  const [props, setProps] = useState<any[]>([]);
  const [useParts, setUseParts] = useState(true);
  const [by, setBy] = useState("");
  const [accept, setAccept] = useState(false);
  const [res, setRes] = useState<MResult | null>(null);
  const [err, setErr] = useState("");
  const [loaded, setLoaded] = useState(false);
  const up = (k: string) => (v: any) => setS((x) => ({ ...x, [k]: v }));

  const fromRequest = (r: any) => {
    const p = r.parachute ?? {};
    setS({ pos: (r.position_mm ?? ["", "0", ""]).map(String), dir: r.direction ?? "up", cd: String(p.canopy_diameter_mm ?? ""), pd: String(p.packed_diameter_mm ?? ""), pl: String(p.packed_length_mm ?? ""), mass: String(p.mass_g ?? ""),
      line: String(p.line_length_mm ?? "0"), latch: r.latch_type ?? "", material: r.material_id ?? "", vol: r.volume_per_month == null ? "" : String(r.volume_per_month) });
    setObst((r.obstacles ?? []).map((o: any) => ({ name: o.name, kind: o.kind, box_mm: Array.isArray(o.box_mm) ? o.box_mm.map(String) : [...o.box_mm.min, ...o.box_mm.max].map(String) })));
    setProps((r.props ?? []).map((o: any) => ({ name: o.name, centre: o.centre_mm.map(String), axis: o.axis.map(String), d: String(o.diameter_mm ?? "") })));
    setUseParts(r.use_design_parts !== false);
  };
  useEffect(() => { if (!loaded && sq.data) { if (sq.data.stored && sq.data.request) fromRequest(sq.data.request); setLoaded(true); } }, [sq.data, loaded]);

  const build = () => {
    const boxes = obst.map((o) => ({ name: o.name, kind: o.kind, box_mm: o.box_mm.map((v: string) => N(v, `${o.name} box`)) }));
    return { position_mm: s.pos.map((v, i) => N(v, "position " + "XYZ"[i])), direction: s.dir, parachute: { canopy_diameter_mm: N(s.cd, "canopy diameter"), packed_diameter_mm: N(s.pd, "packed diameter"), packed_length_mm: N(s.pl, "packed length"),
      mass_g: N(s.mass, "parachute mass"), line_length_mm: N(s.line, "line length") ?? 0 }, ...(s.latch ? { latch_type: s.latch } : {}), ...(s.material ? { material_id: s.material } : {}),
      obstacles: boxes, props: props.map((p) => ({ name: p.name, centre_mm: p.centre.map((v: string) => N(v, "prop centre")), axis: p.axis.map((v: string) => N(v, "prop axis")), diameter_mm: N(p.d, "prop diameter") })),
      use_design_parts: useParts, ...(s.vol ? { volume_per_month: N(s.vol, "volume") } : {}) };
  };
  const run = useMutation({ mutationFn: () => recoveryApi.check(did, build()), onSuccess: (r) => { setRes(r); setErr(""); }, onError: (e) => setErr(errText(e)) });
  const apply = useMutation({ mutationFn: () => recoveryApi.apply(did, build(), by.trim(), accept), onSuccess: (r) => { setRes(r.result); setErr(""); qc.invalidateQueries({ queryKey: ["rcv-stored", did] }); qc.invalidateQueries({ queryKey: ["balance"] }); }, onError: (e) => setErr(errText(e)) });
  const remove = useMutation({ mutationFn: () => recoveryApi.remove(did), onSuccess: () => { qc.invalidateQueries({ queryKey: ["rcv-stored", did] }); qc.invalidateQueries({ queryKey: ["balance"] }); }, onError: (e) => setErr(errText(e)) });
  const safe = (fn: () => void) => () => { try { build(); setErr(""); fn(); } catch (e) { setErr((e as Error).message); } };
  const P = pq.data;
  const stored = sq.data?.stored;

  return (
    <div className="mn-grid">
      <div className="mn-form">
        <div className="card" style={{ display: "grid", gap: 8 }}>
          <b>Parachute recovery bay and hatch</b>
          <span className="muted">Enter the parachute's dimensions from its own data. The bay and the hatch are sized by recovery.yaml{P?.placeholder_rules ? " (PLACEHOLDER values)" : ""}{P?.canopy_rules_used ? " and the canopy rim / fit / latch rules (canopy.yaml)" : ""}. The deployment cone is checked against the propellers of the Mounts tab, tail, antennas and structure.</span>
          <div className="row"><button className="btn" onClick={() => P && fromRequest(P.example.request)}>Load illustrative example</button></div>
          {P && <span className="muted">{P.example.note}</span>}
        </div>
        <div className="mn-item"><div className="mn-fields">
          <span className="mn-sec">Hatch centre and deployment direction</span>
          <Vec label="Hatch" v={s.pos} set={up("pos")} />
          <label className="field">Direction<select value={s.dir} onChange={(e) => up("dir")(e.target.value)}>{(P?.directions ?? ["up"]).map((d) => <option key={d}>{d}</option>)}</select></label>
          <span className="mn-sec">Parachute (from your datasheet)</span>
          <Field label="Canopy diameter" unit="mm" v={s.cd} set={up("cd")} /><Field label="Packed diameter" unit="mm" v={s.pd} set={up("pd")} /><Field label="Packed length" unit="mm" v={s.pl} set={up("pl")} />
          <Field label="Mass" unit="g" v={s.mass} set={up("mass")} /><Field label="Line length" unit="mm" v={s.line} set={up("line")} />
          <label className="field">Latch<select value={s.latch} onChange={(e) => up("latch")(e.target.value)}><option value="">default ({P?.default_latch_type})</option>{(P?.latch_types ?? []).map((l) => <option key={l}>{l}</option>)}</select></label>
          <label className="field">Material<select value={s.material} onChange={(e) => up("material")(e.target.value)}><option value="">default ({P?.default_material_id})</option>{(P?.materials ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
        </div></div>
        <div className="card" style={{ display: "grid", gap: 8 }}>
          <b>Tail, antennas, structure and extra propellers</b>
          <label className="row"><input type="checkbox" checked={useParts} onChange={(e) => setUseParts(e.target.checked)} /> also use the bounding boxes of this design's parts (a part that contains the hatch is its host)</label>
          {obst.map((o, i) => (<div className="mn-fields" key={i}>
            <Field label="Name" v={o.name} set={(v) => setObst((a) => a.map((x, k) => (k === i ? { ...x, name: v } : x)))} />
            <label className="field">Kind<select value={o.kind} onChange={(e) => setObst((a) => a.map((x, k) => (k === i ? { ...x, kind: e.target.value } : x)))}>{(P?.obstacle_kinds ?? []).map((k) => <option key={k}>{k}</option>)}</select></label>
            {["min X", "min Y", "min Z", "max X", "max Y", "max Z"].map((l, j) => <Field key={l} label={l} unit="mm" v={o.box_mm[j]} set={(v) => setObst((a) => a.map((x, k) => (k === i ? { ...x, box_mm: x.box_mm.map((y: string, m: number) => (m === j ? v : y)) } : x)))} />)}
            <button className="btn" onClick={() => setObst((a) => a.filter((_, k) => k !== i))}>Remove</button></div>))}
          {props.map((p, i) => (<div className="mn-fields" key={i}>
            <Field label="Propeller name" v={p.name} set={(v) => setProps((a) => a.map((x, k) => (k === i ? { ...x, name: v } : x)))} />
            <Vec label="Centre" v={p.centre} set={(v) => setProps((a) => a.map((x, k) => (k === i ? { ...x, centre: v } : x)))} /><Vec label="Axis" unit="unit" v={p.axis} set={(v) => setProps((a) => a.map((x, k) => (k === i ? { ...x, axis: v } : x)))} />
            <Field label="Diameter" unit="mm" v={p.d} set={(v) => setProps((a) => a.map((x, k) => (k === i ? { ...x, d: v } : x)))} /><button className="btn" onClick={() => setProps((a) => a.filter((_, k) => k !== i))}>Remove</button></div>))}
          <div className="row"><button className="btn" onClick={() => setObst((a) => [...a, { name: `Obstacle ${a.length + 1}`, kind: "tail", box_mm: ["", "", "", "", "", ""] }])}>+ Obstacle box</button>
            <button className="btn" onClick={() => setProps((a) => [...a, { name: `Prop ${a.length + 1}`, centre: ["", "", ""], axis: ["0", "0", "1"], d: "" }])}>+ Propeller disc</button></div>
        </div>
        <div className="card" style={{ display: "grid", gap: 8 }}>
          {err && <div className="alert bad" role="alert">{err}</div>}
          <div className="row"><button className="btn primary" disabled={run.isPending} onClick={safe(() => run.mutate())}>{run.isPending ? "Checking..." : "Check recovery system"}</button></div>
          <div className="mn-store"><Field label="Your name (recorded)" v={by} set={setBy} />
            <label className="row"><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} /> apply even with FAIL findings</label>
            <button className="btn" disabled={!by.trim() || apply.isPending} onClick={safe(() => apply.mutate())}>Apply to the balance</button>
            {stored && <button className="btn" onClick={() => remove.mutate()}>Remove from the balance</button>}</div>
          {stored && <span className="muted">Applied by {sq.data?.updated?.by} at {sq.data?.updated?.at?.slice(0, 16).replace("T", " ")}. <a href={recoveryApi.exportUrl(did)}>Download STEP / STL / BOM / canopy interface package</a></span>}
        </div>
      </div>
      <div>{res ? <ResultView r={res}>
        {res.dims && <section><h3>Bay and hatch, rule by rule</h3><div className="card">
          <div>Opening {f(res.dims.opening_diameter_mm, 1)} mm, bore {f(res.dims.bore_diameter_mm, 1)} mm, bay length {f(res.dims.bay_length_mm, 1)} mm, flange radius {f(res.dims.flange_radius_mm, 1)} mm, hatch {f(res.dims.hatch_thickness_mm, 1)} mm. Deployment cone {f(res.cone?.length_mm, 0)} mm long, half angle {res.cone?.half_angle_deg} deg.</div>
          <div className="mn-contrib">{res.contributions?.map((c: any, k: number) => <div key={k}>{c.what} <span className="rid">{c.rule_id}</span></div>)}</div></div></section>}
        {res.canopy_variant && <section><h3>Canopy-variant interface</h3><div className="card muted">Variant <b>{res.canopy_variant.variant_id}</b>, interface v{res.canopy_variant.interface_version}: opening {f(res.canopy_variant.opening.diameter_mm, 1)} mm, rim rules {res.canopy_variant.rim.rule_ids.join(", ")}, latch {res.canopy_variant.latch.type}. A future canopy generator takes this data over; it is in the export package as canopy_variant.json.</div></section>}
      </ResultView> : <div className="card muted">Enter the parachute on the left, then <b>Check recovery system</b>. Nothing is stored until you choose <b>Apply to the balance</b>.</div>}</div>
    </div>
  );
}
