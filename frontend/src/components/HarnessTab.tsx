import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Finding, HxChannel, HxInput, HxLink, HxNode, HxPin, Status, emptyInput, errText, harnessApi } from "../harnessApi";
import { useMe } from "../auth";
import "./sourcing.css";
import "./harness.css";

const CHIP: Record<Status, string> = { PASS: "ok", INFO: "", WARN: "warn", FAIL: "bad" };
const num = (s: string): number | null => { const t = s.trim(); if (t === "") return null; const v = Number(t); return Number.isFinite(v) ? v : NaN; };
const connText = (n: HxNode) => n.connectors.map((c) => (c.connector_id ? `${c.id}=${c.connector_id}` : c.id)).join(", ");
const parseConns = (t: string): HxNode["connectors"] => t.split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [id, cid] = x.split("="); return { id: id.trim(), connector_id: cid?.trim() || null, label: "", offset_mm: null }; });
const viaText = (l: HxLink) => l.via.map((v) => ("channel" in v ? `ch:${v.channel}` : v.point_mm.join("/"))).join(", ");
const parseVia = (t: string): HxLink["via"] => t.split(",").map((x) => x.trim()).filter(Boolean).map((x) => x.startsWith("ch:") ? { channel: x.slice(3) } : { point_mm: x.split("/").map(Number) });
const ptsText = (c: HxChannel) => c.points_mm.map((p) => p.join("/")).join("; ");
const parsePts = (t: string) => t.split(";").map((x) => x.trim()).filter(Boolean).map((x) => x.split("/").map(Number));
const endText = (n: string, c: string | null) => (c ? `${n}/${c}` : n);

function FindingList({ items }: { items: Finding[] }) {
  if (!items.length) return <p className="muted">No finding.</p>;
  return <>{items.map((f, i) => <div className="sr-finding" key={i}><span className={"chip " + CHIP[f.status]}>{f.status}</span>
    <div><b>{f.message}</b><div className="muted"><code>{f.rule_id}</code> {f.code} - {f.hint}</div></div></div>)}</>;
}

/** Wiring harness planning: nodes with connectors, links with a current, optional waypoints / channels, pinouts. Rule checks and estimates only. */
export default function HarnessTab({ did, locked }: { did: number; locked: boolean }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["harness", did], queryFn: () => harnessApi.get(did) });
  const [inp, setInp] = useState<HxInput | null>(null);
  const [who, setWho] = useState("");
  const [pinKey, setPinKey] = useState("");
  const [pinFile, setPinFile] = useState<File | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { if (q.data && inp === null) setInp(q.data.input.nodes.length || q.data.input.links.length ? q.data.input : emptyInput()); }, [q.data, inp]);
  const save = useMutation({
    mutationFn: (x: HxInput) => harnessApi.put(did, x, who || me?.user?.username || ""),
    onSuccess: (s) => { setInp(s.input); setMsg({ ok: true, text: "Saved." }); qc.setQueryData(["harness", did], s); qc.invalidateQueries({ queryKey: ["design", did] }); },
    onError: (e) => setMsg({ ok: false, text: errText(e) }),
  });
  const imp = useMutation({
    mutationFn: ({ f, dry }: { f: File; dry: boolean }) => harnessApi.importPins(did, f, dry, who || me?.user?.username || ""),
    onSuccess: (r) => { setMsg({ ok: true, text: r.dry_run ? `Checked ${r.rows_read} rows (${r.pins_count} pins, ${r.connectors.join(", ")}): valid, nothing stored yet.` : `Imported ${r.pins_count} pins.` });
      if (!r.dry_run) { qc.invalidateQueries({ queryKey: ["harness", did] }); setInp(null); } },
    onError: (e: any) => setMsg({ ok: false, text: errText(e) + (e?.errors ? "\n" + e.errors.slice(0, 12).map((p: any) => `row ${p.row} ${p.column}: ${p.message}`).join("\n") : "") }),
  });
  if (q.error) return <div className="alert bad" role="alert">{errText(q.error)}</div>;
  if (!q.data || !inp) return <p className="muted">Loading...</p>;
  const { presets, report: rep, rules_missing } = q.data;
  const dirty = JSON.stringify(inp) !== JSON.stringify(q.data.input);
  const setNode = (i: number, p: Partial<HxNode>) => setInp({ ...inp, nodes: inp.nodes.map((n, j) => (j === i ? { ...n, ...p } : n)) });
  const setLink = (i: number, p: Partial<HxLink>) => setInp({ ...inp, links: inp.links.map((l, j) => (j === i ? { ...l, ...p } : l)) });
  const setCh = (i: number, p: Partial<HxChannel>) => setInp({ ...inp, channels: inp.channels.map((c, j) => (j === i ? { ...c, ...p } : c)) });
  const conns = inp.nodes.flatMap((n) => n.connectors.map((c) => `${n.id}/${c.id}`));
  const pins: HxPin[] = inp.pinouts[pinKey] ?? [];
  const setPins = (p: HxPin[]) => setInp({ ...inp, pinouts: { ...inp.pinouts, [pinKey]: p } });
  const addNode = () => { let k = inp.nodes.length + 1; while (inp.nodes.some((n) => n.id === `n${k}`)) k++; setInp({ ...inp, nodes: [...inp.nodes, { id: `n${k}`, name: `Node ${k}`, kind: "other", position_mm: null, source: null, connectors: [], note: "" }] }); };
  const addLink = () => { let k = inp.links.length + 1; while (inp.links.some((l) => l.id === `l${k}`)) k++; const a = inp.nodes[0]?.id ?? "", b = inp.nodes[1]?.id ?? a;
    setInp({ ...inp, links: [...inp.links, { id: `l${k}`, name: `Link ${k}`, kind: "power", from: { node: a, connector: null }, to: { node: b, connector: null }, current_a: null, voltage_v: null, conductors_count: null, via: [], length_override_mm: null, wire_class: null, note: "" }] }); };
  const addCh = () => { let k = inp.channels.length + 1; while (inp.channels.some((c) => c.id === `c${k}`)) k++; setInp({ ...inp, channels: [...inp.channels, { id: `c${k}`, name: `Channel ${k}`, points_mm: [[0, 0, 0], [100, 0, 0]], source: "" }] }); };
  const posIn = (n: HxNode, k: number) => <input aria-label={`${n.id} ${"xyz"[k]} mm`} className="hx-xyz" inputMode="decimal" disabled={locked} value={n.position_mm ? String(n.position_mm[k]) : ""} placeholder={n.source ? "from source" : "-"}
    onChange={(e) => { const cur = n.position_mm ?? [0, 0, 0]; const v = num(e.target.value); if (e.target.value.trim() === "" && k === 0 && !cur.some((x, j) => j !== 0 && x)) setNode(inp.nodes.indexOf(n), { position_mm: null }); else setNode(inp.nodes.indexOf(n), { position_mm: cur.map((x, j) => (j === k ? (v ?? 0) : x)) }); }} />;
  return (
    <div style={{ display: "grid", gap: 14 }} data-testid="harness-tab">
      <div className="alert warn" role="note"><b>Planning only.</b> {presets.disclaimer}</div>
      {rules_missing && <div className="alert bad" role="alert"><b>{rules_missing.code}</b>: {rules_missing.message}</div>}
      {locked && <div className="alert">This design version is frozen (in review, approved or released): create a new version to change the harness.</div>}
      {msg && <div className={"alert " + (msg.ok ? "ok" : "bad")} role="status" style={{ whiteSpace: "pre-line" }}>{msg.text}</div>}
      <div className="row between">
        <div className="row">
          <label className="field">Nominal voltage (V)<input aria-label="Nominal voltage" inputMode="decimal" disabled={locked} value={inp.settings.nominal_voltage_v ?? ""} style={{ width: 110 }}
            onChange={(e) => setInp({ ...inp, settings: { nominal_voltage_v: num(e.target.value) } })} /></label>
          {!me?.user && <label className="field">Your name<input value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 140 }} /></label>}
          <button className="primary" data-testid="harness-save" disabled={locked || !dirty || save.isPending} onClick={() => save.mutate(inp)}>{save.isPending ? "Saving..." : "Save harness"}</button>
          {dirty && <span className="muted">unsaved changes</span>}
        </div>
        <div className="row"><a className="btn" href={harnessApi.exportUrl(did, "csv")}>CSV</a><a className="btn" href={harnessApi.exportUrl(did, "xlsx")}>XLSX</a><a className="btn" href={harnessApi.exportUrl(did, "svg")}>SVG table</a></div>
      </div>

      <div className="card flat"><div className="row between"><h2>Nodes</h2><button disabled={locked} onClick={addNode} data-testid="harness-add-node">Add node</button></div>
        <p className="muted">Parts of the harness (battery, ESC, flight controller...). Connectors: <code>id=catalogue_id</code>, comma separated, e.g. <code>main=xt60, aux</code>. Position in mm (X aft, Y starboard, Z up); empty = take it from a source.</p>
        <div className="sr-scroll"><table className="sr-bom"><thead><tr><th>Id</th><th>Name</th><th>Kind</th><th>X</th><th>Y</th><th>Z</th><th>Position from</th><th>Connectors</th><th /></tr></thead><tbody>
          {inp.nodes.map((n, i) => (<tr key={i}>
            <td><input aria-label="node id" className="hx-id" disabled={locked} value={n.id} onChange={(e) => setNode(i, { id: e.target.value })} /></td>
            <td><input aria-label="node name" disabled={locked} value={n.name} onChange={(e) => setNode(i, { name: e.target.value })} /></td>
            <td><select aria-label="node kind" disabled={locked} value={n.kind} onChange={(e) => setNode(i, { kind: e.target.value })}>{presets.node_kinds.map((k) => <option key={k}>{k}</option>)}</select></td>
            <td>{posIn(n, 0)}</td><td>{posIn(n, 1)}</td><td>{posIn(n, 2)}</td>
            <td><div className="row"><select aria-label="source type" disabled={locked} value={n.source?.type ?? ""} onChange={(e) => setNode(i, { source: e.target.value ? { type: e.target.value, ref: n.source?.ref ?? "" } : null })}><option value="">-</option>{presets.source_types.filter((t) => t === "component" || t === "point_mass").map((t) => <option key={t}>{t}</option>)}</select>
              {n.source && <input aria-label="source ref" placeholder="part no. / point mass name" disabled={locked} value={n.source.ref} onChange={(e) => setNode(i, { source: { type: n.source!.type, ref: e.target.value } })} />}</div></td>
            <td><input aria-label="node connectors" defaultValue={connText(n)} key={connText(n)} disabled={locked} onBlur={(e) => setNode(i, { connectors: parseConns(e.target.value) })} /></td>
            <td><button disabled={locked} aria-label="remove node" onClick={() => setInp({ ...inp, nodes: inp.nodes.filter((_, j) => j !== i), links: inp.links.filter((l) => l.from.node !== n.id && l.to.node !== n.id) })}>Remove</button></td></tr>))}
          {!inp.nodes.length && <tr><td colSpan={9} className="muted">No node yet. Add a battery, an ESC and the flight controller to start.</td></tr>}
        </tbody></table></div></div>

      <div className="card flat"><div className="row between"><h2>Links</h2><button disabled={locked || inp.nodes.length < 2} onClick={addLink} data-testid="harness-add-link">Add link</button></div>
        <p className="muted">Each link joins two node connectors. Current is per conductor in A. Empty wire class = the rules select one (smallest class that carries current x margin with an acceptable voltage drop). Via: <code>ch:channel_id</code> or <code>x/y/z</code> waypoints, comma separated.</p>
        <div className="sr-scroll"><table className="sr-bom"><thead><tr><th>Id</th><th>Name</th><th>Kind</th><th>From</th><th>To</th><th>Current A</th><th>Voltage V</th><th>Cond.</th><th>Wire class</th><th>Length mm (override)</th><th>Via</th><th /></tr></thead><tbody>
          {inp.links.map((l, i) => { const opt = (nid: string) => [<option key="" value={nid}>{nid || "-"}</option>, ...(inp.nodes.find((n) => n.id === nid)?.connectors ?? []).map((c) => <option key={c.id} value={`${nid}/${c.id}`}>{nid}/{c.id}</option>)];
            const pick = (v: string) => { const [node, connector] = v.split("/"); return { node, connector: connector ?? null }; };
            const ends = () => inp.nodes.flatMap((n) => opt(n.id)).filter((o, k, a) => a.findIndex((x) => x.props.value === o.props.value) === k).map((o) => <option key={o.props.value} value={o.props.value}>{o.props.value}</option>);
            return (<tr key={i}>
              <td><input aria-label="link id" className="hx-id" disabled={locked} value={l.id} onChange={(e) => setLink(i, { id: e.target.value })} /></td>
              <td><input aria-label="link name" disabled={locked} value={l.name} onChange={(e) => setLink(i, { name: e.target.value })} /></td>
              <td><select aria-label="link kind" disabled={locked} value={l.kind} onChange={(e) => setLink(i, { kind: e.target.value })}>{presets.link_kinds.map((k) => <option key={k}>{k}</option>)}</select></td>
              <td><select aria-label="from" disabled={locked} value={endText(l.from.node, l.from.connector)} onChange={(e) => setLink(i, { from: pick(e.target.value) })}>{ends()}</select></td>
              <td><select aria-label="to" disabled={locked} value={endText(l.to.node, l.to.connector)} onChange={(e) => setLink(i, { to: pick(e.target.value) })}>{ends()}</select></td>
              <td><input aria-label="current" className="hx-num" inputMode="decimal" disabled={locked} value={l.current_a ?? ""} onChange={(e) => setLink(i, { current_a: num(e.target.value) })} /></td>
              <td><input aria-label="voltage" className="hx-num" inputMode="decimal" disabled={locked} value={l.voltage_v ?? ""} placeholder={inp.settings.nominal_voltage_v ? String(inp.settings.nominal_voltage_v) : ""} onChange={(e) => setLink(i, { voltage_v: num(e.target.value) })} /></td>
              <td><input aria-label="conductors" className="hx-num" inputMode="numeric" disabled={locked} value={l.conductors_count ?? ""} onChange={(e) => setLink(i, { conductors_count: num(e.target.value) })} /></td>
              <td><select aria-label="wire class" disabled={locked} value={l.wire_class ?? ""} onChange={(e) => setLink(i, { wire_class: e.target.value || null })}><option value="">auto (rules)</option>{presets.wire_classes.map((w) => <option key={w.id} value={w.id}>{w.id} ({w.max_current_a} A)</option>)}</select></td>
              <td><input aria-label="length override" className="hx-num" inputMode="decimal" disabled={locked} value={l.length_override_mm ?? ""} placeholder="estimate" onChange={(e) => setLink(i, { length_override_mm: num(e.target.value) })} /></td>
              <td><input aria-label="via" defaultValue={viaText(l)} key={viaText(l)} disabled={locked} onBlur={(e) => setLink(i, { via: parseVia(e.target.value) })} /></td>
              <td><button disabled={locked} aria-label="remove link" onClick={() => setInp({ ...inp, links: inp.links.filter((_, j) => j !== i) })}>Remove</button></td></tr>); })}
          {!inp.links.length && <tr><td colSpan={12} className="muted">No link yet.</td></tr>}
        </tbody></table></div></div>

      <details className="card flat"><summary><b>Cable channels ({inp.channels.length})</b> - routes through bays, fuselage and wing</summary>
        <div className="row between" style={{ marginTop: 8 }}><p className="muted" style={{ margin: 0 }}>Points along the channel as <code>x/y/z; x/y/z</code> in mm. A link using it enters at the nearer end and follows it.</p><button disabled={locked} onClick={addCh}>Add channel</button></div>
        <table className="sr-bom"><tbody>{inp.channels.map((c, i) => <tr key={i}>
          <td><input aria-label="channel id" className="hx-id" disabled={locked} value={c.id} onChange={(e) => setCh(i, { id: e.target.value })} /></td>
          <td><input aria-label="channel name" disabled={locked} value={c.name} onChange={(e) => setCh(i, { name: e.target.value })} /></td>
          <td><input aria-label="channel points" style={{ minWidth: 320 }} defaultValue={ptsText(c)} key={ptsText(c)} disabled={locked} onBlur={(e) => setCh(i, { points_mm: parsePts(e.target.value) })} /></td>
          <td><button disabled={locked} onClick={() => setInp({ ...inp, channels: inp.channels.filter((_, j) => j !== i), links: inp.links.map((l) => ({ ...l, via: l.via.filter((v) => !("channel" in v) || v.channel !== c.id) })) })}>Remove</button></td></tr>)}</tbody></table></details>

      <div className="card flat"><h2>Pinouts</h2>
        <p className="muted">Pinouts are entered or imported by people; DroneCAD never invents one. A used connector without a pinout is a warning ({presets.policy ? "HAR-PIN-001" : ""}).</p>
        <div className="row">
          <label className="field">Connector<select aria-label="pinout connector" value={pinKey} onChange={(e) => setPinKey(e.target.value)}><option value="">-</option>{conns.map((c) => <option key={c}>{c}</option>)}</select></label>
          {pinKey && <button disabled={locked} onClick={() => setPins([...pins, { pin: String(pins.length + 1), signal: "", link: null, note: "" }])}>Add pin</button>}
          <label className="field">Import CSV / XLSX (node, connector, pin, signal, link, note)<input type="file" accept=".csv,.xlsx,.txt" data-testid="harness-import" disabled={locked}
            onChange={(e) => { const f = e.target.files?.[0] ?? null; setPinFile(f); if (f) imp.mutate({ f, dry: true }); }} /></label>
          {pinFile && imp.isSuccess && imp.data?.dry_run && <button className="primary" disabled={locked} onClick={() => imp.mutate({ f: pinFile, dry: false })}>Store the imported pinouts</button>}
        </div>
        {pinKey && <table className="sr-bom"><thead><tr><th>Pin</th><th>Signal</th><th>Link</th><th>Note</th><th /></tr></thead><tbody>{pins.map((p, i) => <tr key={i}>
          <td><input aria-label="pin" className="hx-id" disabled={locked} value={p.pin} onChange={(e) => setPins(pins.map((x, j) => (j === i ? { ...x, pin: e.target.value } : x)))} /></td>
          <td><input aria-label="signal" disabled={locked} value={p.signal} onChange={(e) => setPins(pins.map((x, j) => (j === i ? { ...x, signal: e.target.value } : x)))} /></td>
          <td><select aria-label="pin link" disabled={locked} value={p.link ?? ""} onChange={(e) => setPins(pins.map((x, j) => (j === i ? { ...x, link: e.target.value || null } : x)))}><option value="">-</option>{inp.links.map((l) => <option key={l.id}>{l.id}</option>)}</select></td>
          <td><input aria-label="pin note" disabled={locked} value={p.note} onChange={(e) => setPins(pins.map((x, j) => (j === i ? { ...x, note: e.target.value } : x)))} /></td>
          <td><button disabled={locked} onClick={() => setPins(pins.filter((_, j) => j !== i))}>Remove</button></td></tr>)}</tbody></table>}
      </div>

      {rep && <>
        <div className="kpis">
          <div className="kpi"><div className="eyebrow">Result</div><div className="v"><span className={"chip " + CHIP[rep.status]} data-testid="harness-status">{rep.status}</span></div><div className="muted">flags need sign-off</div></div>
          <div className="kpi"><div className="eyebrow">Wire length</div><div className="v">{(rep.totals.wire_length_mm / 1000).toFixed(2)} m</div><div className="muted">estimate, per link x1</div></div>
          <div className="kpi"><div className="eyebrow">Wire mass</div><div className="v">{rep.totals.wire_mass_g.toFixed(1)} g</div><div className="muted">estimate</div></div>
          <div className="kpi"><div className="eyebrow">Pinouts missing</div><div className="v">{rep.totals.pinouts_missing}</div><div className="muted">connectors</div></div>
        </div>
        {dirty && <div className="alert">The report below is for the saved harness; save to update it.</div>}
        <div className="card flat"><h2>Links (estimates)</h2><div className="sr-scroll"><table className="sr-bom" data-testid="harness-links"><thead><tr><th>Link</th><th>Length mm</th><th>Routed</th><th>Wire class</th><th>Drop</th><th>Mass g</th><th>Status</th></tr></thead><tbody>
          {rep.links.map((l) => <tr key={l.id}><td><b>{l.name}</b><div className="muted mono">{l.id}</div></td><td className="num">{l.length.length_mm ?? "-"}</td>
            <td className="muted">{l.length.basis === "estimate" ? `${l.length.path_mm} mm path, ${l.length.bends} bends` : l.length.basis}</td>
            <td>{l.wire ? <><b>{l.wire.class_id}</b><div className="muted">{l.wire.max_current_a} A</div></> : "-"}</td>
            <td className="num">{l.voltage_drop ? `${l.voltage_drop.drop_pct}% (${l.voltage_drop.drop_v} V)` : "-"}</td><td className="num">{l.mass_g ?? "-"}</td>
            <td><span className={"chip " + CHIP[l.status]}>{l.status}</span></td></tr>)}</tbody></table></div></div>
        <div className="grid2">
          <div className="card flat"><h2>Findings ({rep.findings.length})</h2><div data-testid="harness-findings">
            <FindingList items={rep.findings} />{rep.pinouts.flatMap((p) => p.findings).length > 0 && <FindingList items={rep.pinouts.flatMap((p) => p.findings)} />}</div></div>
          <div className="card flat"><h2>Checklist (never PASS)</h2>{rep.flags.map((f) => <div className="sr-finding" key={f.rule_id}><span className={"chip " + CHIP[f.status]}>{f.status}</span><div>{f.text}<div className="muted"><code>{f.rule_id}</code> sign-off: {f.required_signoff_role}</div></div></div>)}</div>
        </div>
        <div className="card flat"><h2>Harness bill of materials</h2><div className="sr-scroll"><table className="sr-bom"><thead><tr><th>Item</th><th>Description</th><th className="num">Qty</th><th>Unit</th><th>Make / buy</th><th>Basis</th></tr></thead><tbody>
          {rep.bom.map((b, i) => <tr key={i}><td><b>{b.item}</b></td><td className="muted">{b.description}</td><td className="num">{b.qty}</td><td>{b.unit}</td><td><span className={"chip " + (b.make_buy === "buy" ? "" : "accent")}>{b.make_buy}</span></td><td className="muted">{b.basis}</td></tr>)}</tbody></table></div>
          <p className="muted" style={{ marginBottom: 0 }}>No supplier, part number or price is invented: link the rows to the supplier directory on the Sourcing page.</p></div>
      </>}
    </div>
  );
}
