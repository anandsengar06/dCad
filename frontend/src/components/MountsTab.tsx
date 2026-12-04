import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MResult, errText, mountsApi } from "../mountsApi";
import { Field, ResultView, Vec, f } from "./MountsCommon";

type D = any;
const NUMKEY = /(_mm|_g|_in|_deg|_dir|_count|_month|count)$/;
/** Draft values are strings while typing; numbers are made from keys with a unit suffix only (ids and labels stay text). */
function toRequest(v: any, key = ""): any {
  if (Array.isArray(v)) return v.map((x) => toRequest(x, key));
  if (v && typeof v === "object") { const o: any = {}; for (const [k, x] of Object.entries(v)) { const y = toRequest(x, k); if (y !== undefined) o[k] = y; } return o; }
  if (typeof v === "string") {
    if (!NUMKEY.test(key)) return v === "" ? undefined : v;
    if (v.trim() === "") return undefined;
    const n = Number(v);
    if (!Number.isFinite(n)) throw new Error(`${key}: '${v}' is not a number`);
    return n;
  }
  return v;
}
const str = (v: any): any => (typeof v === "number" ? String(v) : Array.isArray(v) ? v.map(str) : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, str(x)])) : v);
const setIn = (o: D, path: (string | number)[], val: any): D => { if (!path.length) return val; const [k, ...r] = path; const c = Array.isArray(o) ? [...o] : { ...o }; c[k as any] = setIn(o?.[k], r, val); return c; };

const newMotor = (n: number): D => ({ id: `M${n}`, label: "", kind: "motor", position_mm: ["0", "0", "0"], arm_dir: ["1", "0", "0"], thrust_dir: ["0", "0", "1"], mirror_y: false, material_id: "",
  motor: { can_diameter_mm: "", can_height_mm: "", shaft_diameter_mm: "", bolt_pattern: { type: "circle", pcd_mm: "", count: "4", a_mm: "", b_mm: "" }, bolt_rotation_deg: "0", screw: "m3", screw_length_mm: "", thread_depth_mm: "", center_bore_mm: "", mass_g: "" },
  prop: { diameter_mm: "", mass_g: "", plane_height_mm: "" }, attach: { type: "tube_clamp", tube_od_mm: "", host_pattern: { type: "rect", a_mm: "", b_mm: "", pcd_mm: "", count: "4" }, host_screw: "m4", host_thickness_mm: "" } });
const newGear = (n: number): D => ({ id: `G${n}`, label: "", kind: "gear", position_mm: ["0", "0", "0"], leg_dir: ["0", "0", "-1"], mirror_y: false, material_id: "", leg: { od_mm: "", mass_g: "", length_mm: "" },
  wheel: { radius_mm: "", mass_g: "" }, contact_below_pad_mm: "", compression_mm: "0", host_pattern: { type: "rect", a_mm: "", b_mm: "" }, host_screw: "m3", host_thickness_mm: "" });

function clean(it: D): D {   // drop the unused alternatives before sending
  const c = JSON.parse(JSON.stringify(it));
  const pat = (p: D) => (p.type === "circle" ? { type: "circle", pcd_mm: p.pcd_mm, count: p.count } : { type: "rect", a_mm: p.a_mm, b_mm: p.b_mm });
  if (c.kind === "motor") {
    c.motor.bolt_pattern = pat(c.motor.bolt_pattern);
    if (c.attach.type === "tube_clamp") c.attach = { type: "tube_clamp", tube_od_mm: c.attach.tube_od_mm };
    else c.attach = { type: "flange", host_pattern: pat(c.attach.host_pattern), host_screw: c.attach.host_screw, host_thickness_mm: c.attach.host_thickness_mm };
    if (!c.arm_dir?.every((x: string) => x !== "")) delete c.arm_dir;
    for (const k of ["leg", "wheel", "leg_dir", "contact_below_pad_mm", "compression_mm", "host_pattern", "host_screw", "host_thickness_mm"]) delete c[k];
  } else {
    for (const k of ["motor", "prop", "attach", "arm_dir", "thrust_dir"]) delete c[k]; c.host_pattern = pat(c.host_pattern); if (!c.wheel.radius_mm) delete c.wheel; }
  if (!c.material_id) delete c.material_id;
  return c;
}

function Pattern({ p, path, set, label }: { p: D; path: (string | number)[]; set: (path: (string | number)[], v: any) => void; label: string }) {
  return <>
    <label className="field">{label} type<select value={p.type} onChange={(e) => set([...path, "type"], e.target.value)}><option value="circle">circle (PCD + count)</option><option value="rect">rectangle (a x b)</option></select></label>
    {p.type === "circle" ? <><Field label="PCD" unit="mm" v={p.pcd_mm} set={(s) => set([...path, "pcd_mm"], s)} /><Field label="Holes" v={p.count} set={(s) => set([...path, "count"], s)} /></>
      : <><Field label="a" unit="mm" v={p.a_mm} set={(s) => set([...path, "a_mm"], s)} /><Field label="b" unit="mm" v={p.b_mm} set={(s) => set([...path, "b_mm"], s)} /></>}
  </>;
}

export default function MountsTab({ did }: { did: number }) {
  const qc = useQueryClient();
  const pq = useQuery({ queryKey: ["mnt-presets"], queryFn: mountsApi.presets });
  const sq = useQuery({ queryKey: ["mnt-stored", did], queryFn: () => mountsApi.get(did) });
  const [items, setItems] = useState<D[]>([]);
  const [obst, setObst] = useState<D[]>([]);
  const [useParts, setUseParts] = useState(true);
  const [groundZ, setGroundZ] = useState("");
  const [vol, setVol] = useState("");
  const [by, setBy] = useState("");
  const [accept, setAccept] = useState(false);
  const [res, setRes] = useState<MResult | null>(null);
  const [err, setErr] = useState("");
  const [loaded, setLoaded] = useState(false);
  const fscrew = pq.data?.fasteners ?? [];
  const mats = pq.data?.materials ?? [];

  const fromRequest = (r: any) => {
    setItems((r.items ?? []).filter((i: D) => !i.mirrored_from).map((i: D) => { const base = i.kind === "motor" ? newMotor(1) : newGear(1); return { ...base, ...str(i), motor: { ...base.motor, ...str(i.motor ?? {}) }, prop: { ...base.prop, ...str(i.prop ?? {}) },
      attach: { ...base.attach, ...str(i.attach ?? {}), host_pattern: { ...base.attach?.host_pattern, ...str(i.attach?.host_pattern ?? {}) } }, leg: { ...base.leg, ...str(i.leg ?? {}) }, wheel: { ...base.wheel, ...str(i.wheel ?? {}) },
      host_pattern: { ...base.host_pattern, ...str(i.host_pattern ?? {}) } }; }));
    setObst((r.obstacles ?? []).map((o: D) => ({ name: o.name, kind: o.kind, box_mm: Array.isArray(o.box_mm) ? o.box_mm.map(String) : [...o.box_mm.min, ...o.box_mm.max].map(String) })));
    setUseParts(r.use_design_parts !== false); setGroundZ(r.ground_z_mm == null ? "" : String(r.ground_z_mm)); setVol(r.volume_per_month == null ? "" : String(r.volume_per_month));
  };
  useEffect(() => { if (!loaded && sq.data) { if (sq.data.stored && sq.data.request) fromRequest(sq.data.request); setLoaded(true); } }, [sq.data, loaded]);

  const build = () => toRequest({ items: items.map(clean), obstacles: obst.map((o) => ({ name: o.name, kind: o.kind, box_mm: o.box_mm })), use_design_parts: useParts, ground_z_mm: groundZ, volume_per_month: vol });
  const run = useMutation({ mutationFn: () => mountsApi.check(did, build()), onSuccess: (r) => { setRes(r); setErr(""); }, onError: (e) => setErr(errText(e)) });
  const apply = useMutation({ mutationFn: () => mountsApi.apply(did, build(), by.trim(), accept), onSuccess: (r) => { setRes(r.result); setErr(""); qc.invalidateQueries({ queryKey: ["mnt-stored", did] }); qc.invalidateQueries({ queryKey: ["balance"] }); }, onError: (e) => setErr(errText(e)) });
  const remove = useMutation({ mutationFn: () => mountsApi.remove(did), onSuccess: () => { qc.invalidateQueries({ queryKey: ["mnt-stored", did] }); qc.invalidateQueries({ queryKey: ["balance"] }); } , onError: (e) => setErr(errText(e)) });
  const safe = (fn: () => void) => () => { try { build(); setErr(""); fn(); } catch (e) { setErr((e as Error).message); } };
  const set = (i: number) => (path: (string | number)[], v: any) => setItems((a) => a.map((x, k) => (k === i ? setIn(x, path, v) : x)));
  const stored = sq.data?.stored;

  return (
    <div className="mn-grid">
      <div className="mn-form">
        <div className="card" style={{ display: "grid", gap: 8 }}>
          <b>Motor, propeller and landing-gear mounts</b>
          <span className="muted">Enter the dimensions from your own motor, propeller and gear data: the app holds none. Mounts are sized by the rules in mounts.yaml{pq.data?.placeholder_rules ? " (PLACEHOLDER values)" : ""}. Aircraft frame: X aft, Y starboard, Z up, millimetres.</span>
          <div className="row"><button className="btn" onClick={() => pq.data && fromRequest(pq.data.example.request)}>Load illustrative example</button>
            <button className="btn" onClick={() => setItems((a) => [...a, newMotor(a.filter((x) => x.kind === "motor").length + 1)])}>+ Motor mount</button>
            <button className="btn" onClick={() => setItems((a) => [...a, newGear(a.filter((x) => x.kind === "gear").length + 1)])}>+ Gear mount</button></div>
          {pq.data && <span className="muted">{pq.data.example.note}</span>}
        </div>
        {items.map((it, i) => { const s = set(i); return (
          <div className="mn-item" key={i}>
            <h4><span>{it.kind === "motor" ? "Motor mount" : "Landing-gear mount"} {it.id}</span><button className="btn" onClick={() => setItems((a) => a.filter((_, k) => k !== i))}>Remove</button></h4>
            <div className="mn-fields">
              <Field label="Id (letters, digits)" v={it.id} set={(v) => s(["id"], v)} /><Field label="Label" v={it.label} set={(v) => s(["label"], v)} />
              <label className="field">Material<select value={it.material_id} onChange={(e) => s(["material_id"], e.target.value)}><option value="">default ({pq.data?.default_material_id})</option>{mats.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
              <label className="field"><span><input type="checkbox" checked={it.mirror_y} onChange={(e) => s(["mirror_y"], e.target.checked)} /> add the mirrored copy (Y)</span></label>
              <span className="mn-sec">Position of the mount's host face (centre)</span>
              <Vec label="Position" v={it.position_mm} set={(v) => s(["position_mm"], v)} />
              {it.kind === "motor" ? <>
                <span className="mn-sec">Thrust direction (host toward the propeller) and arm direction (motor toward the body)</span>
                <Vec label="Thrust" unit="unit vector" v={it.thrust_dir} set={(v) => s(["thrust_dir"], v)} /><Vec label="Arm" unit="unit vector" v={it.arm_dir} set={(v) => s(["arm_dir"], v)} />
                <span className="mn-sec">Motor (from your datasheet)</span>
                <Field label="Can diameter" unit="mm" v={it.motor.can_diameter_mm} set={(v) => s(["motor", "can_diameter_mm"], v)} /><Field label="Can height" unit="mm" v={it.motor.can_height_mm} set={(v) => s(["motor", "can_height_mm"], v)} />
                <Field label="Shaft diameter" unit="mm" v={it.motor.shaft_diameter_mm} set={(v) => s(["motor", "shaft_diameter_mm"], v)} /><Field label="Mass" unit="g" v={it.motor.mass_g} set={(v) => s(["motor", "mass_g"], v)} />
                <Pattern p={it.motor.bolt_pattern} path={["motor", "bolt_pattern"]} set={s} label="Bolt pattern" />
                <Field label="Pattern rotation" unit="deg" v={it.motor.bolt_rotation_deg} set={(v) => s(["motor", "bolt_rotation_deg"], v)} />
                <label className="field">Screw<select value={it.motor.screw} onChange={(e) => s(["motor", "screw"], e.target.value)}>{fscrew.map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}</select></label>
                <Field label="Thread depth in motor" unit="mm" v={it.motor.thread_depth_mm} set={(v) => s(["motor", "thread_depth_mm"], v)} placeholder="checks screw length" />
                <Field label="Screw length (own)" unit="mm" v={it.motor.screw_length_mm} set={(v) => s(["motor", "screw_length_mm"], v)} placeholder="auto" /><Field label="Centre bore" unit="mm" v={it.motor.center_bore_mm} set={(v) => s(["motor", "center_bore_mm"], v)} placeholder="shaft + clearance" />
                <span className="mn-sec">Propeller</span>
                <Field label="Diameter" unit="mm" v={it.prop.diameter_mm} set={(v) => s(["prop", "diameter_mm"], v)} /><Field label="Mass" unit="g" v={it.prop.mass_g} set={(v) => s(["prop", "mass_g"], v)} />
                <Field label="Plane above host face" unit="mm" v={it.prop.plane_height_mm} set={(v) => s(["prop", "plane_height_mm"], v)} placeholder="plate + can + gap" />
                <span className="mn-sec">Attachment</span>
                <label className="field">Attach to<select value={it.attach.type} onChange={(e) => s(["attach", "type"], e.target.value)}><option value="tube_clamp">arm / boom tube (clamp)</option><option value="flange">wing / fuselage (flange)</option></select></label>
                {it.attach.type === "tube_clamp" ? <Field label="Tube outer diameter" unit="mm" v={it.attach.tube_od_mm} set={(v) => s(["attach", "tube_od_mm"], v)} /> : <>
                  <Pattern p={it.attach.host_pattern} path={["attach", "host_pattern"]} set={s} label="Host bolt pattern" />
                  <label className="field">Host screw<select value={it.attach.host_screw} onChange={(e) => s(["attach", "host_screw"], e.target.value)}>{fscrew.map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}</select></label>
                  <Field label="Host thickness" unit="mm" v={it.attach.host_thickness_mm} set={(v) => s(["attach", "host_thickness_mm"], v)} placeholder="selects length" /></>}
              </> : <>
                <span className="mn-sec">Leg direction (away from the host) and leg tube</span>
                <Vec label="Leg" unit="unit vector" v={it.leg_dir} set={(v) => s(["leg_dir"], v)} />
                <Field label="Leg outer diameter" unit="mm" v={it.leg.od_mm} set={(v) => s(["leg", "od_mm"], v)} /><Field label="Leg mass" unit="g" v={it.leg.mass_g} set={(v) => s(["leg", "mass_g"], v)} />
                <Field label="Wheel radius" unit="mm" v={it.wheel.radius_mm} set={(v) => s(["wheel", "radius_mm"], v)} placeholder="optional" /><Field label="Wheel mass" unit="g" v={it.wheel.mass_g} set={(v) => s(["wheel", "mass_g"], v)} />
                <Field label="Contact point below the pad" unit="mm" v={it.contact_below_pad_mm} set={(v) => s(["contact_below_pad_mm"], v)} /><Field label="Compression at touchdown" unit="mm" v={it.compression_mm} set={(v) => s(["compression_mm"], v)} />
                <Pattern p={it.host_pattern} path={["host_pattern"]} set={s} label="Host bolt pattern" />
                <label className="field">Host screw<select value={it.host_screw} onChange={(e) => s(["host_screw"], e.target.value)}>{fscrew.map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}</select></label>
                <Field label="Host thickness" unit="mm" v={it.host_thickness_mm} set={(v) => s(["host_thickness_mm"], v)} placeholder="selects length" />
              </>}
            </div>
          </div>); })}
        <div className="card" style={{ display: "grid", gap: 8 }}>
          <b>Obstacles for the propeller clearance</b>
          <label className="row"><input type="checkbox" checked={useParts} onChange={(e) => setUseParts(e.target.checked)} /> also use the bounding boxes of this design's parts (conservative; a part that contains a mount is treated as its host)</label>
          {obst.map((o, i) => (<div className="mn-fields" key={i}>
            <Field label="Name" v={o.name} set={(v) => setObst((a) => a.map((x, k) => (k === i ? { ...x, name: v } : x)))} />
            <label className="field">Kind<select value={o.kind} onChange={(e) => setObst((a) => a.map((x, k) => (k === i ? { ...x, kind: e.target.value } : x)))}>{(pq.data?.obstacle_kinds ?? []).map((k) => <option key={k}>{k}</option>)}</select></label>
            {["min X", "min Y", "min Z", "max X", "max Y", "max Z"].map((l, j) => <Field key={l} label={l} unit="mm" v={o.box_mm[j]} set={(v) => setObst((a) => a.map((x, k) => (k === i ? { ...x, box_mm: x.box_mm.map((y: string, m: number) => (m === j ? v : y)) } : x)))} />)}
            <button className="btn" onClick={() => setObst((a) => a.filter((_, k) => k !== i))}>Remove</button></div>))}
          <div className="row"><button className="btn" onClick={() => setObst((a) => [...a, { name: `Obstacle ${a.length + 1}`, kind: "fuselage", box_mm: ["", "", "", "", "", ""] }])}>+ Obstacle box</button></div>
          <div className="mn-fields"><Field label="Ground Z (no gear)" unit="mm" v={groundZ} set={setGroundZ} placeholder="from the gear" /><Field label="Aircraft per month (DFM ranking)" v={vol} set={setVol} placeholder="1000 assumed" /></div>
        </div>
        <div className="card" style={{ display: "grid", gap: 8 }}>
          {err && <div className="alert bad" role="alert">{err}</div>}
          <div className="row"><button className="btn primary" disabled={!items.length || run.isPending} onClick={safe(() => run.mutate())}>{run.isPending ? "Checking..." : "Check mounts"}</button></div>
          <div className="mn-store"><Field label="Your name (recorded)" v={by} set={setBy} />
            <label className="row"><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} /> apply even with FAIL findings</label>
            <button className="btn" disabled={!items.length || !by.trim() || apply.isPending} onClick={safe(() => apply.mutate())}>Apply to the balance</button>
            {stored && <button className="btn" onClick={() => remove.mutate()}>Remove from the balance</button>}</div>
          {stored && <span className="muted">Applied by {sq.data?.updated?.by} at {sq.data?.updated?.at?.slice(0, 16).replace("T", " ")}: {sq.data?.applied?.mass_points.length} mass points in the balance. <a href={mountsApi.exportUrl(did)}>Download STEP / STL / BOM package</a></span>}
        </div>
      </div>
      <div>{res ? <ResultView r={res}>
        {res.items && <section><h3>Sizing, rule by rule</h3>{res.items.map((it: any) => (<div className="card" key={it.id} style={{ marginBottom: 10 }}>
          <b>{it.part_no}</b> {it.label} - {it.kind === "motor" ? it.attach : "gear pad"}, {f(it.mass_g, 1)} g, plate {f(it.thickness_mm, 1)} mm
          <div className="mn-contrib">{it.contributions.map((c: any, k: number) => <div key={k}>{c.what} <span className="rid">{c.rule_id}</span></div>)}</div>
          {it.dfm?.computed && <div className="muted">Print: {it.dfm.orientation.build_direction}, supports {it.dfm.orientation.supports_needed ? "needed" : "not needed"}, fits the bed: {String(it.dfm.orientation.fits)}; plan: {it.dfm.plan.make_buy} / {it.dfm.plan.chosen_process}.</div>}
        </div>))}</section>}
        {res.clearance && <section><h3>Propeller clearance (rule {res.clearance.rule_id})</h3><div className="mn-scroll"><table className="mn-t"><thead><tr><th>Check</th><th>Status</th><th>Result</th></tr></thead>
          <tbody>{res.findings.filter((x) => x.check.startsWith("prop.")).map((x, i) => <tr key={i}><td className="mono">{x.check}</td><td><span className={"chip " + (x.status === "PASS" ? "ok" : x.status === "WARN" ? "warn" : "bad")}>{x.status}</span></td><td>{x.message}</td></tr>)}</tbody></table></div></section>}
      </ResultView> : <div className="card muted">Enter the dimensions on the left, then <b>Check mounts</b>. Nothing is stored until you choose <b>Apply to the balance</b>.</div>}</div>
    </div>
  );
}
