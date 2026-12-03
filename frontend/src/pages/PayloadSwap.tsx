import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import HelpLink from "../components/HelpLink";
import PayloadSwapCheck from "../components/PayloadSwapCheck";
import { Option, PayloadView, Slot, SwapReport, Template, payloadApi } from "../payloadApi";
import "../components/payload.css";

// Form state keeps every number as text so a typing mistake reaches the server and is refused there with its CODE (never silently coerced).
interface SlotF { slot_id: string; connector_id: string; role: string; current_a: string; blind: boolean }
interface OptF { name: string; mass_kg: string; cg: [string, string, string]; env: [string, string, string]; current_a: string }
interface Form {
  name: string; kind: string; face: string; tpl: string; mount: [string, string, string]; cg: [string, string, string];
  massMin: string; massMax: string; classMin: string; classMax: string; keep: [string, string, string]; bay: [string, string, string];
  slots: SlotF[]; acSlots: SlotF[]; protocol: string; bus: string; replace: string; battery: string; trayLimit: string; ballastArm: string; notes: string; options: OptF[];
}
const t3 = (v?: number[] | null): [string, string, string] => (v ? [String(v[0]), String(v[1]), String(v[2])] : ["", "", ""]);
const dims = (d?: { length_mm: number; width_mm: number; height_mm: number } | null): [string, string, string] => (d ? [String(d.length_mm), String(d.width_mm), String(d.height_mm)] : ["", "", ""]);
const num = (s: string): number | string => (s.trim() !== "" && Number.isFinite(Number(s)) ? Number(s) : s);       // non-numeric text goes to the server as typed
const opt = (s: string) => (s.trim() === "" ? null : num(s));
const vec = (v: [string, string, string]) => v.map((x) => num(x === "" ? "0" : x));
const dimsOut = (v: [string, string, string]) => (v.every((x) => x.trim() === "") ? null : { length_mm: num(v[0]), width_mm: num(v[1]), height_mm: num(v[2]) });
const slotOut = (s: SlotF) => ({ slot_id: s.slot_id, connector_id: s.connector_id, role: s.role, blind_mate_required: s.blind, ...(s.current_a.trim() ? { current_a: num(s.current_a) } : {}) });
const slotIn = (s: Slot): SlotF => ({ slot_id: s.slot_id, connector_id: s.connector_id, role: s.role, current_a: s.current_a != null ? String(s.current_a) : "", blind: !!s.blind_mate_required });

// Clearly fake demo content, marked as an example, to try the page without typing.
export const EXAMPLE: Form = {
  name: "EXAMPLE payload mount (demo values, not a real product)", kind: "bolt_plate", face: "-z", tpl: "", mount: ["60", "0", "0"], cg: ["0", "0", "0"],
  massMin: "0.2", massMax: "5", classMin: "5", classMax: "35", keep: ["220", "160", "140"], bay: ["240", "180", "150"],
  slots: [{ slot_id: "power", connector_id: "molex_microfit_3", role: "power", current_a: "3", blind: false }, { slot_id: "data", connector_id: "jst_gh", role: "data", current_a: "", blind: false }],
  acSlots: [{ slot_id: "ac_power", connector_id: "molex_microfit_3", role: "power", current_a: "", blind: false }, { slot_id: "ac_data", connector_id: "jst_gh", role: "data", current_a: "", blind: false }],
  protocol: "example_protocol", bus: "example_bus", replace: "", battery: "", trayLimit: "", ballastArm: "", notes: "Example only.",
  options: [{ name: "EXAMPLE EO camera", mass_kg: "0.3", cg: ["", "", ""], env: ["90", "70", "80"], current_a: "1.5" },
            { name: "EXAMPLE LiDAR", mass_kg: "1.8", cg: ["", "", ""], env: ["180", "120", "110"], current_a: "4" },
            { name: "EXAMPLE parachute", mass_kg: "4.5", cg: ["-30", "0", "0"], env: ["210", "150", "130"], current_a: "" }],
};

function fromView(v: PayloadView): Form {
  const i = v.interface;
  const base: Form = {
    name: "", kind: v.mounting_kinds[0]?.id ?? "bolt_plate", face: "-z", tpl: "", mount: ["", "0", "0"], cg: ["0", "0", "0"],
    massMin: String(v.defaults.payload_mass_range_kg[0]), massMax: String(v.defaults.payload_mass_range_kg[1]),
    classMin: String(v.defaults.uav_class_mass_range_kg[0]), classMax: String(v.defaults.uav_class_mass_range_kg[1]), keep: ["", "", ""], bay: ["", "", ""],
    slots: [{ slot_id: "power", connector_id: "", role: "power", current_a: "", blind: false }], acSlots: [], protocol: "", bus: "", replace: "", battery: "", trayLimit: "", ballastArm: "", notes: "", options: [],
  };
  if (!i) return base;
  return { name: i.name, kind: i.mounting_pattern.kind, face: i.mounting_pattern.face ?? "", tpl: i.from_template ?? "", mount: t3(i.mount_position_mm), cg: t3(i.cg_offset_mm),
    massMin: String(i.mass_range_kg[0]), massMax: String(i.mass_range_kg[1]), classMin: String(i.uav_class_mass_range_kg[0]), classMax: String(i.uav_class_mass_range_kg[1]),
    keep: dims(i.keepout_mm), bay: dims(i.bay_envelope_mm), slots: i.connector_slots.map(slotIn), acSlots: i.aircraft_connector_slots.map(slotIn),
    protocol: i.protocol_tag ?? "", bus: i.bus_tag ?? "", replace: i.replace_point_mass ?? "", battery: i.battery_point_mass ?? "", trayLimit: i.tray_travel_limit_mm != null ? String(i.tray_travel_limit_mm) : "",
    ballastArm: i.ballast_arm_x_mm != null ? String(i.ballast_arm_x_mm) : "", notes: i.notes ?? "",
    options: v.options.map((o: Option) => ({ name: o.name, mass_kg: String(o.mass_kg), cg: o.cg_offset_mm ? t3(o.cg_offset_mm) : ["", "", ""], env: dims(o.envelope_mm), current_a: o.current_a != null ? String(o.current_a) : "" })) };
}

function ifaceOut(f: Form) {
  const o: Record<string, unknown> = {
    name: f.name, mounting_pattern: { kind: f.kind, ...(f.face ? { face: f.face } : {}) }, mount_position_mm: vec(f.mount), cg_offset_mm: vec(f.cg),
    connector_slots: f.slots.map(slotOut), aircraft_connector_slots: f.acSlots.map(slotOut), mass_range_kg: [num(f.massMin), num(f.massMax)],
    uav_class_mass_range_kg: [num(f.classMin), num(f.classMax)], keepout_mm: dimsOut(f.keep), bay_envelope_mm: dimsOut(f.bay),
    protocol_tag: f.protocol.trim() || null, bus_tag: f.bus.trim() || null, replace_point_mass: f.replace.trim() || null, battery_point_mass: f.battery.trim() || null,
    tray_travel_limit_mm: opt(f.trayLimit), ballast_arm_x_mm: opt(f.ballastArm), notes: f.notes,
  };
  if (f.tpl) o.from_template = f.tpl;
  return o;
}
const optsOut = (f: Form) => f.options.map((o) => ({ name: o.name, mass_kg: num(o.mass_kg), cg_offset_mm: o.cg.every((x) => x.trim() === "") ? null : vec(o.cg), envelope_mm: dimsOut(o.env), current_a: opt(o.current_a) }));

function Triple({ label, v, set, unit = "mm", ph = ["x", "y", "z"] }: { label: string; v: [string, string, string]; set: (v: [string, string, string]) => void; unit?: string; ph?: string[] }) {
  return (
    <label className="field">{label} ({unit})
      <span className="ps-triple">{[0, 1, 2].map((i) => <input key={i} inputMode="decimal" aria-label={`${label} ${ph[i]}`} placeholder={ph[i]} value={v[i]}
        onChange={(e) => { const n = [...v] as [string, string, string]; n[i] = e.target.value; set(n); }} />)}</span>
    </label>
  );
}

function SlotEditor({ title, slots, set, catalogue, current }: { title: string; slots: SlotF[]; set: (s: SlotF[]) => void; catalogue: PayloadView["connectors"]; current: boolean }) {
  const up = (i: number, p: Partial<SlotF>) => set(slots.map((s, j) => (j === i ? { ...s, ...p } : s)));
  return (
    <div className="wide"><div className="eyebrow">{title}</div>
      <table className="ps-slots"><thead><tr><th>Slot</th><th>Connector (catalogue)</th><th>Role</th>{current && <th>Current A</th>}{current && <th>Blind mate</th>}<th /></tr></thead><tbody>
        {slots.map((s, i) => (
          <tr key={i}><td><input aria-label={`${title} slot id ${i + 1}`} value={s.slot_id} onChange={(e) => up(i, { slot_id: e.target.value })} /></td>
            <td><select aria-label={`${title} connector ${i + 1}`} value={s.connector_id} onChange={(e) => up(i, { connector_id: e.target.value })}>
              <option value="">choose...</option>{catalogue.map((c) => <option key={c.id} value={c.id}>{c.id} ({c.rule_id}){c.current_rating_a != null ? ` ${c.current_rating_a} A` : ""}</option>)}</select></td>
            <td><select aria-label={`${title} role ${i + 1}`} value={s.role} onChange={(e) => up(i, { role: e.target.value })}><option>power</option><option>data</option><option>power_data</option></select></td>
            {current && <td><input inputMode="decimal" aria-label={`${title} current ${i + 1}`} value={s.current_a} placeholder="optional" onChange={(e) => up(i, { current_a: e.target.value })} /></td>}
            {current && <td><input type="checkbox" aria-label={`${title} blind mate ${i + 1}`} checked={s.blind} onChange={(e) => up(i, { blind: e.target.checked })} /></td>}
            <td><button type="button" className="sm" onClick={() => set(slots.filter((_, j) => j !== i))} aria-label={`Remove ${title} slot ${i + 1}`}>Remove</button></td></tr>))}
      </tbody></table>
      <button type="button" className="sm" onClick={() => set([...slots, { slot_id: `slot${slots.length + 1}`, connector_id: "", role: "power", current_a: "", blind: false }])}>Add slot</button>
    </div>
  );
}

export default function PayloadSwap() {
  const did = Number(useParams().did);
  const qc = useQueryClient();
  const d = useQuery({ queryKey: ["design", did], queryFn: () => api.design(did) });
  const pid = d.data?.project_id;
  const view = useQuery({ queryKey: ["payload", pid], queryFn: () => payloadApi.get(pid!), enabled: pid != null });
  const bal = useQuery({ queryKey: ["balance-pm", did], queryFn: () => api.balance(did), enabled: d.data?.status === "READY", retry: false });
  const [f, setF] = useState<Form | null>(null);
  const [rep, setRep] = useState<SwapReport | null>(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => { if (view.data && f == null) setF(fromView(view.data)); }, [view.data, f]);
  const set = (p: Partial<Form>) => setF((x) => (x ? { ...x, ...p } : x));
  const pms = useMemo(() => bal.data?.point_masses ?? [], [bal.data]);
  const fail = (e: unknown) => { setErr((e as Error).message ?? String(e)); setNote(""); };
  const run = useMutation({ mutationFn: () => payloadApi.check(did, { interface: ifaceOut(f!), options: optsOut(f!) }), onSuccess: (r) => { setRep(r); setErr(""); }, onError: fail });
  const save = useMutation({ mutationFn: async () => { await payloadApi.putInterface(pid!, ifaceOut(f!)); return payloadApi.putOptions(pid!, optsOut(f!)); },
    onSuccess: (v) => { qc.setQueryData(["payload", pid], v); setErr(""); setNote("Definition saved for this project (no geometry or stored mass was changed)."); }, onError: fail });
  const del = useMutation({ mutationFn: () => payloadApi.del(pid!), onSuccess: (v) => { qc.setQueryData(["payload", pid], v); setF(fromView(v)); setRep(null); setNote("Definition removed."); setErr(""); }, onError: fail });

  if (d.isLoading || view.isLoading || !f) return <p className="muted">Loading...</p>;
  if (d.error) return <div className="alert bad">{(d.error as Error).message}</div>;
  const v = view.data!;
  const tpls: Template[] = v.templates;
  const applyTemplate = (id: string) => {
    const t = tpls.find((x) => x.id === id);
    if (!t) return set({ tpl: "" });
    set({ tpl: id, kind: t.mounting_pattern.kind, face: t.mounting_pattern.face ?? "", massMin: String(t.mass_range_kg[0]), massMax: String(t.mass_range_kg[1]), keep: dims(t.envelope_mm),
      slots: t.connector_slots.map(slotIn), protocol: t.protocol_tag ?? "", bus: t.bus_tag ?? "", name: f.name || t.display_name });
  };
  return (
    <div data-testid="payload-swap">
      <p><Link to={`/designs/${did}`}>&larr; Design</Link></p>
      <div className="pagehead"><div><div className="eyebrow">Design v{d.data?.number} - swappable payload</div><h1>Payload swap</h1>
        <p>Define the payload interface you use, list the payloads you swap, and check what each swap does to the centre of gravity and the all-up mass. The check never moves anything.</p></div>
        <div className="row"><HelpLink to="payload-swap" label="Payload swap" /></div></div>
      {v.rules_error && <div className="alert bad" role="alert">{v.rules_error.code}: {v.rules_error.message} {v.rules_error.hint}</div>}
      {d.data?.status !== "READY" && <div className="alert warn">This design is {d.data?.status}; the check needs its generated parts and balance.</div>}

      <form className="card" onSubmit={(e) => { e.preventDefault(); run.mutate(); }} aria-label="Payload interface">
        <div className="row between"><h3 style={{ margin: 0 }}>Interface (your own definition)</h3>
          <div className="row"><button type="button" className="sm" onClick={() => setF({ ...EXAMPLE })}>Fill with an example</button>
            <label className="field" style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>Template<select value={f.tpl} onChange={(e) => applyTemplate(e.target.value)} aria-label="Start from a rule template">
              <option value="">none (my own)</option>{tpls.map((t) => <option key={t.id} value={t.id}>{t.display_name} ({t.rule_id})</option>)}</select></label></div></div>
        {f.name.startsWith("EXAMPLE") && <p className="ps-example">Example values, not a real product or datasheet</p>}
        <div className="ps-grid" style={{ marginTop: 10 }}>
          <label className="field w2">Name<input value={f.name} onChange={(e) => set({ name: e.target.value })} required maxLength={80} /></label>
          <label className="field">Mounting pattern<select value={f.kind} onChange={(e) => set({ kind: e.target.value })}>{v.mounting_kinds.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}</select></label>
          <label className="field">Mount face<select value={f.face} onChange={(e) => set({ face: e.target.value })}><option value="">not set</option>{["+x", "-x", "+y", "-y", "+z", "-z"].map((x) => <option key={x}>{x}</option>)}</select></label>
          <Triple label="Mount position in the aircraft frame" v={f.mount} set={(m) => set({ mount: m })} />
          <Triple label="Payload CG offset from the mount" v={f.cg} set={(m) => set({ cg: m })} />
          <label className="field">Payload mass min (kg)<input inputMode="decimal" value={f.massMin} onChange={(e) => set({ massMin: e.target.value })} /></label>
          <label className="field">Payload mass max (kg)<input inputMode="decimal" value={f.massMax} onChange={(e) => set({ massMax: e.target.value })} /></label>
          <label className="field">UAV class min (kg)<input inputMode="decimal" value={f.classMin} onChange={(e) => set({ classMin: e.target.value })} /></label>
          <label className="field">UAV class max (kg)<input inputMode="decimal" value={f.classMax} onChange={(e) => set({ classMax: e.target.value })} /></label>
          <Triple label="Payload keep-out envelope" v={f.keep} set={(m) => set({ keep: m })} ph={["length", "width", "height"]} />
          <Triple label="Bay envelope (space offered)" v={f.bay} set={(m) => set({ bay: m })} ph={["length", "width", "height"]} />
          <label className="field">Protocol tag (metadata only)<input value={f.protocol} onChange={(e) => set({ protocol: e.target.value })} placeholder="my_protocol" /></label>
          <label className="field">Bus tag (metadata only)<input value={f.bus} onChange={(e) => set({ bus: e.target.value })} placeholder="my_bus" /></label>
          <label className="field">Replace point mass<select value={f.replace} onChange={(e) => set({ replace: e.target.value })}><option value="">none: add on top</option>{pms.map((p) => <option key={p.name}>{p.name}</option>)}</select></label>
          <label className="field">Battery point mass<select value={f.battery} onChange={(e) => set({ battery: e.target.value })}><option value="">auto (named like battery)</option>{pms.map((p) => <option key={p.name}>{p.name}</option>)}</select></label>
          <label className="field">Tray travel limit (mm)<input inputMode="decimal" value={f.trayLimit} onChange={(e) => set({ trayLimit: e.target.value })} placeholder="rule default" /></label>
          <label className="field">Ballast arm x (mm)<input inputMode="decimal" value={f.ballastArm} onChange={(e) => set({ ballastArm: e.target.value })} placeholder="battery position" /></label>
          <SlotEditor title="Payload connector slots" slots={f.slots} set={(s) => set({ slots: s })} catalogue={v.connectors} current />
          <SlotEditor title="Aircraft connector slots" slots={f.acSlots} set={(s) => set({ acSlots: s })} catalogue={v.connectors} current={false} />
        </div>
        <p className="muted">Defaults 0.2-5 kg payload and 5-35 kg UAV class are editable starting values, not rules. Position values use the point-mass frame of the Balance tab (X aft, Y starboard, Z up, mm).</p>

        <h3>Payload options</h3>
        <table className="ps-slots"><thead><tr><th>Name</th><th>Mass kg</th><th>CG offset x,y,z mm (blank = interface)</th><th>Envelope L,W,H mm</th><th>Current A</th><th /></tr></thead><tbody>
          {f.options.map((o, i) => {
            const up = (p: Partial<OptF>) => set({ options: f.options.map((x, j) => (j === i ? { ...x, ...p } : x)) });
            return (
              <tr key={i} data-testid="option-row"><td><input aria-label={`Option ${i + 1} name`} value={o.name} onChange={(e) => up({ name: e.target.value })} /></td>
                <td><input aria-label={`Option ${i + 1} mass kg`} inputMode="decimal" value={o.mass_kg} onChange={(e) => up({ mass_kg: e.target.value })} /></td>
                <td><span className="ps-triple">{[0, 1, 2].map((k) => <input key={k} aria-label={`Option ${i + 1} cg ${k}`} value={o.cg[k]} onChange={(e) => { const n = [...o.cg] as [string, string, string]; n[k] = e.target.value; up({ cg: n }); }} />)}</span></td>
                <td><span className="ps-triple">{[0, 1, 2].map((k) => <input key={k} aria-label={`Option ${i + 1} envelope ${k}`} value={o.env[k]} onChange={(e) => { const n = [...o.env] as [string, string, string]; n[k] = e.target.value; up({ env: n }); }} />)}</span></td>
                <td><input aria-label={`Option ${i + 1} current`} inputMode="decimal" value={o.current_a} onChange={(e) => up({ current_a: e.target.value })} /></td>
                <td><button type="button" className="sm" onClick={() => set({ options: f.options.filter((_, j) => j !== i) })}>Remove</button></td></tr>);
          })}
        </tbody></table>
        <button type="button" className="sm" onClick={() => set({ options: [...f.options, { name: "", mass_kg: "", cg: ["", "", ""], env: ["", "", ""], current_a: "" }] })}>Add option</button>

        {err && <div className="alert bad" role="alert" data-testid="swap-error">{err}</div>}
        {note && <div className="alert ok" role="status">{note}</div>}
        <div className="row" style={{ marginTop: 14 }}>
          <button className="accent" disabled={run.isPending || d.data?.status !== "READY"}>{run.isPending ? "Checking..." : "Run swap check"}</button>
          <button type="button" disabled={save.isPending} onClick={() => save.mutate()}>Save definition</button>
          {v.interface && <button type="button" disabled={del.isPending} onClick={() => { if (confirm("Remove the saved interface and its options?")) del.mutate(); }}>Delete saved definition</button>}
          {v.interface && <span className="muted">saved revision {v.interface.revision} by {v.interface.updated_by || "unknown"}</span>}
        </div>
      </form>
      {rep && <PayloadSwapCheck r={rep} did={did} />}
    </div>
  );
}
