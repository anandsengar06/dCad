import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BayFinding, BayPresets, BayRequest, BayResult, bayApi, errText } from "../bayApi";
import "./bay.css";

const n = (v: string) => (v.trim() === "" ? NaN : Number(v));
const f = (v: number | null | undefined, d = 2) => (v == null || !Number.isFinite(v) ? "-" : String(Math.round(v * 10 ** d) / 10 ** d));
const chip = (s: string) => (s === "PASS" ? "ok" : s === "WARN" ? "warn" : s === "FAIL" ? "bad" : "");
const FACES: [string, string][] = [["fore", "fore (-X)"], ["aft", "aft (+X)"], ["port", "port (-Y)"], ["starboard", "starboard (+Y)"], ["bottom", "bottom (-Z)"], ["top", "top (+Z)"]];

const PRESET_NONE = "";
interface FormState {
  preset: string; kind: "battery" | "payload"; name: string; L: string; W: string; H: string; mass: string; ox: string; oy: string; oz: string; cell: string;
  connector: string; footprint: string; skipConn: boolean; x: string; y: string; z: string; rot: boolean; swappable: boolean | null; retention: string; process: string;
  rmin: string; rmax: string; useAvail: boolean; a0: string[]; a1: string[]; wall: string; harness: boolean; hx: string; hy: string; hz: string; wire: string;
  canopy: boolean; cl: string; cw: string; dir: string; cands: string; replace: string;
}
const blank: FormState = { preset: PRESET_NONE, kind: "battery", name: "", L: "", W: "", H: "", mass: "", ox: "0", oy: "0", oz: "0", cell: "", connector: "", footprint: "", skipConn: false,
  x: "", y: "0", z: "0", rot: false, swappable: null, retention: "", process: "", rmin: "", rmax: "", useAvail: false, a0: ["", "", ""], a1: ["", "", ""], wall: "", harness: false,
  hx: "", hy: "0", hz: "0", wire: "", canopy: false, cl: "", cw: "", dir: "top", cands: "", replace: "" };

function build(s: FormState, pr: BayPresets): { body?: BayRequest; error?: string } {
  const pos = [n(s.x), n(s.y), n(s.z)];
  if (pos.some((v) => !Number.isFinite(v))) return { error: "Enter the wanted position X, Y, Z in mm (the centre of the pack in the aircraft frame: X aft, Y starboard, Z up)." };
  const body: BayRequest = { position_mm: pos, rotate_90: s.rot, connector_check: s.skipConn ? "skip" : "require" };
  const preset = pr.components.find((c) => c.id === s.preset);
  if (s.preset) body.component_id = s.preset;
  else {
    const d = [n(s.L), n(s.W), n(s.H), n(s.mass)];
    if (d.some((v) => !Number.isFinite(v) || v <= 0)) return { error: "Custom item: length, width, height (mm) and mass (g) must be positive numbers - they are your inputs, not datasheet values." };
    const off = [n(s.ox), n(s.oy), n(s.oz)];
    if (off.some((v) => !Number.isFinite(v))) return { error: "CG offset must be three numbers in mm (0 = body centre)." };
    body.custom = { kind: s.kind, name: s.name || `Custom ${s.kind}`, length_mm: d[0], width_mm: d[1], height_mm: d[2], mass_g: d[3], cg_offset_mm: off,
      ...(s.cell ? { cell_format: s.cell } : {}), ...(s.connector ? { connector_id: s.connector } : {}) };
  }
  const kind = preset?.kind ?? s.kind;
  if (s.swappable !== null) body.swappable = s.swappable;
  if (s.retention) body.retention = s.retention;
  if (s.process) body.process = s.process;
  if (kind === "payload" && (s.swappable ?? false)) {
    const r = [n(s.rmin), n(s.rmax)];
    if (r.some((v) => !Number.isFinite(v) || v <= 0) || r[0] > r[1]) return { error: "Payload mass range: enter min and max in g with min <= max." };
    body.mass_range_g = r;
  }
  if (s.footprint.trim()) {
    const fp = s.footprint.split(/[,\s]+/).filter(Boolean).map(Number);
    if (fp.length !== 3 || fp.some((v) => !Number.isFinite(v) || v <= 0)) return { error: "Measured connector size: three numbers 'length width height' in mm." };
    body.connector_footprint_mm = fp;
  }
  if (s.useAvail) {
    const a0 = s.a0.map(n), a1 = s.a1.map(n);
    if ([...a0, ...a1].some((v) => !Number.isFinite(v))) return { error: "Available interior box: enter min and max X, Y, Z (mm)." };
    body.available_mm = { min: a0, max: a1 };
  }
  if (s.wall.trim()) body.wall_mm = n(s.wall);
  if (s.harness) {
    const h = [n(s.hx), n(s.hy), n(s.hz)];
    if (h.some((v) => !Number.isFinite(v))) return { error: "Harness destination: enter X, Y, Z in mm." };
    body.harness = { to_mm: h, wire_class: s.wire || null };
  }
  if (s.canopy) {
    const ol = s.cl.trim() === "" ? null : n(s.cl), ow = s.cw.trim() === "" ? null : n(s.cw);
    if ((ol === null) !== (ow === null)) return { error: "Canopy: give both opening length and width, or neither (then the required opening is reported)." };
    body.canopy = { opening_length_mm: ol, opening_width_mm: ow, swap_direction: s.dir };
    const c = s.cands.split(/[,\s]+/).filter(Boolean);
    if (c.length) body.swap_candidates = c;
  }
  if (s.replace.trim()) body.replace_point_mass = s.replace.trim();
  return { body };
}

function Num({ label, v, set, ph, w }: { label: string; v: string; set: (x: string) => void; ph?: string; w?: boolean }) {
  return <label className={"field" + (w ? " wide" : "")}>{label}<input inputMode="decimal" value={v} onChange={(e) => set(e.target.value)} placeholder={ph} /></label>;
}

function Form({ pr, busy, onRun, init }: { pr: BayPresets; busy: boolean; onRun: (b: BayRequest) => void; init: FormState }) {
  const [s, setS] = useState<FormState>(init);
  const [err, setErr] = useState("");
  const set = (p: Partial<FormState>) => setS((o) => ({ ...o, ...p }));
  const preset = pr.components.find((c) => c.id === s.preset);
  const kind = preset?.kind ?? s.kind;
  const swappable = s.swappable ?? (kind === "battery" ? pr.defaults.batteries_swappable : false);
  useEffect(() => {      // the payload range defaults come from payload_bays.yaml ui_defaults (editable, not a rule)
    if (kind === "payload" && swappable && !s.rmin && !s.rmax) set({ rmin: String(pr.defaults.payload_mass_range_g[0]), rmax: String(pr.defaults.payload_mass_range_g[1]) });
  }, [kind, swappable]);        // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <form className="bay-form" data-testid="bay-form" onSubmit={(e) => { e.preventDefault(); const r = build({ ...s, swappable: s.swappable }, pr); if (r.error) setErr(r.error); else { setErr(""); onRun(r.body!); } }}>
      <label className="field wide">Item<select value={s.preset} onChange={(e) => set({ preset: e.target.value })} aria-label="Battery or payload preset">
        <option value="">Custom size (my own numbers)</option>
        {pr.components.map((c) => <option key={c.id} value={c.id}>{c.kind}: {c.name} ({c.rule_id})</option>)}</select></label>
      {preset ? (
        <div className="wide muted" style={{ fontSize: 12 }}>{preset.dimensions_mm.join(" x ")} mm, {preset.mass_g} g, CG offset {preset.cg_offset_mm.join(", ")} mm. Placeholder values from the rule file {preset.rule_id}.</div>
      ) : (
        <fieldset><legend>Custom item (your inputs)</legend>
          <div className="bay-form">
            <label className="field">Kind<select value={s.kind} onChange={(e) => set({ kind: e.target.value as "battery" | "payload" })}><option value="battery">battery</option><option value="payload">payload</option></select></label>
            <label className="field">Name<input value={s.name} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. Pack A" /></label>
            <Num label="Length X (mm)" v={s.L} set={(v) => set({ L: v })} /><Num label="Width Y (mm)" v={s.W} set={(v) => set({ W: v })} /><Num label="Height Z (mm)" v={s.H} set={(v) => set({ H: v })} />
            <Num label="Mass (g)" v={s.mass} set={(v) => set({ mass: v })} />
            <label className="field">Cell format<select value={s.cell} onChange={(e) => set({ cell: e.target.value })}><option value="">none (no swell allowance)</option><option value="pouch">pouch</option><option value="cylindrical">cylindrical</option></select></label>
            <div className="wide trio"><Num label="CG offset X (mm)" v={s.ox} set={(v) => set({ ox: v })} /><Num label="CG offset Y" v={s.oy} set={(v) => set({ oy: v })} /><Num label="CG offset Z" v={s.oz} set={(v) => set({ oz: v })} /></div>
            <label className="field wide">Power connector<select value={s.connector} onChange={(e) => set({ connector: e.target.value })}><option value="">none selected</option>
              {pr.connectors.filter((c) => c.use === "battery_power" || kind === "payload").map((c) => <option key={c.id} value={c.id}>{c.name} ({c.rule_id}){c.footprint_known ? "" : " - size unknown"}</option>)}</select></label>
          </div>
        </fieldset>
      )}
      <fieldset><legend>Connector footprint</legend>
        <label className="field">Measured housing L W H (mm), optional<input value={s.footprint} onChange={(e) => set({ footprint: e.target.value })} placeholder="e.g. 30 10 10" /></label>
        <label className="row" style={{ gap: 6, marginTop: 6 }}><input type="checkbox" checked={s.skipConn} onChange={(e) => set({ skipConn: e.target.checked })} /> Skip the connector check (reported as not checked)</label>
        <div className="muted" style={{ fontSize: 12 }}>Catalogue connectors with an unknown housing size are refused (CONNECTOR_FOOTPRINT_MISSING) unless you type the measured size or skip the check.</div>
      </fieldset>
      <fieldset><legend>Wanted position (centre of the pack, mm)</legend>
        <div className="trio"><Num label="X (aft)" v={s.x} set={(v) => set({ x: v })} /><Num label="Y (starboard)" v={s.y} set={(v) => set({ y: v })} /><Num label="Z (up)" v={s.z} set={(v) => set({ z: v })} /></div>
        <div className="row" style={{ gap: 14, marginTop: 8, flexWrap: "wrap" }}>
          <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={swappable} onChange={(e) => set({ swappable: e.target.checked })} /> Swappable (tray + latch)</label>
          <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={s.rot} onChange={(e) => set({ rot: e.target.checked })} /> Turn 90 degrees about Z</label>
        </div>
      </fieldset>
      {kind === "payload" && swappable && (
        <fieldset><legend>Payload mass range (g) - editable default, not a rule</legend>
          <div className="trio"><Num label="Min (g)" v={s.rmin} set={(v) => set({ rmin: v })} /><Num label="Max (g)" v={s.rmax} set={(v) => set({ rmax: v })} /></div>
          <div className="muted" style={{ fontSize: 12 }}>{pr.defaults.note}</div></fieldset>
      )}
      <label className="field">Retention<select value={s.retention} onChange={(e) => set({ retention: e.target.value })}><option value="">default ({swappable ? pr.retention.default : "strap"})</option>
        {pr.retention.choices.map((c) => <option key={c} value={c}>{c}</option>)}</select></label>
      <label className="field">Process<select value={s.process} onChange={(e) => set({ process: e.target.value })}><option value="">auto (from the design)</option>
        {pr.processes.map((c) => <option key={c} value={c}>{c}</option>)}</select></label>
      <fieldset><legend>Available space</legend>
        <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>Default: from the design or assembly geometry. Or type the free interior box.</div>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={s.useAvail} onChange={(e) => set({ useAvail: e.target.checked })} /> Type the available interior box (mm)</label>
        {s.useAvail && <div className="trio" style={{ marginTop: 8 }}>
          {["X", "Y", "Z"].map((a, i) => <Num key={"a0" + i} label={`min ${a}`} v={s.a0[i]} set={(v) => set({ a0: s.a0.map((o, k) => (k === i ? v : o)) })} />)}
          {["X", "Y", "Z"].map((a, i) => <Num key={"a1" + i} label={`max ${a}`} v={s.a1[i]} set={(v) => set({ a1: s.a1.map((o, k) => (k === i ? v : o)) })} />)}</div>}
        <Num label="Wall / skin thickness (mm), optional" v={s.wall} set={(v) => set({ wall: v })} />
      </fieldset>
      <fieldset><legend>Harness</legend>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={s.harness} onChange={(e) => set({ harness: e.target.checked })} /> Estimate the harness to a destination</label>
        {s.harness && <><div className="trio" style={{ marginTop: 8 }}><Num label="To X" v={s.hx} set={(v) => set({ hx: v })} /><Num label="To Y" v={s.hy} set={(v) => set({ hy: v })} /><Num label="To Z" v={s.hz} set={(v) => set({ hz: v })} /></div>
          <label className="field">Wire class<select value={s.wire} onChange={(e) => set({ wire: e.target.value })}><option value="">default</option>{pr.wire_classes.map((w) => <option key={w.id} value={w.id}>{w.label}</option>)}</select></label></>}
      </fieldset>
      {pr.canopy && <fieldset><legend>Canopy opening ({pr.canopy.rule_id})</legend>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={s.canopy} onChange={(e) => set({ canopy: e.target.checked })} /> Check a canopy opening against the largest swap item</label>
        {s.canopy && <><div className="trio" style={{ marginTop: 8 }}><Num label="Opening length (mm)" v={s.cl} set={(v) => set({ cl: v })} ph="optional" /><Num label="Opening width (mm)" v={s.cw} set={(v) => set({ cw: v })} ph="optional" />
          <label className="field">Swap direction<select value={s.dir} onChange={(e) => set({ dir: e.target.value })}>{pr.canopy.directions.map((d) => <option key={d} value={d}>{d}</option>)}</select></label></div>
          <label className="field">Other swap candidates (preset ids, comma separated)<input value={s.cands} onChange={(e) => set({ cands: e.target.value })} placeholder="e.g. battery_4s_1500" /></label></>}
      </fieldset>}
      <label className="field wide">Replace this point mass in the CG after (optional, never automatic)<input value={s.replace} onChange={(e) => set({ replace: e.target.value })} placeholder="e.g. Battery" /></label>
      {err && <div className="alert bad wide" role="alert">{err}</div>}
      <div className="row wide"><button className="primary" disabled={busy}>{busy ? "Checking..." : "Check the bay"}</button></div>
    </form>
  );
}

function FindingRow({ x }: { x: BayFinding }) {
  return (
    <div className="bay-find" data-testid="bay-finding">
      <span className={"chip " + chip(x.status)}>{x.status}</span>
      <div><div>{x.message}</div>{x.suggested_fix && <div className="muted" style={{ fontSize: 12 }}>Fix: {x.suggested_fix}</div>}<div className="rid">{x.rule_id ?? "-"} - {x.check}</div></div>
    </div>
  );
}

function XBar({ r }: { r: BayResult }) {
  const host = r.host?.interior_box_mm ?? r.host?.outer_bounds_mm;
  if (!host) return null;
  const a = host.min[0], z = host.max[0], span = z - a || 1;
  const pos = (v: number) => `${Math.max(0, Math.min(100, ((v - a) / span) * 100))}%`;
  const wd = (p: number, q: number) => `${Math.max(0.5, Math.min(100, ((q - p) / span) * 100))}%`;
  const body = r.envelope.swept?.body ?? r.envelope.body, zone = r.envelope.swept?.zone ?? r.envelope.zone;
  const fit = r.fit.rows[0]?.fits;
  return (
    <div role="img" aria-label={`Bay envelope along X from ${f(body.min[0])} to ${f(body.max[0])} mm inside the host from ${f(a)} to ${f(z)} mm`}>
      <div className="bay-bar" data-testid="bay-xbar">
        <span className={"seg" + (fit === false ? " bad" : "")} style={{ left: pos(body.min[0]), width: wd(body.min[0], body.max[0]) }} title="Body envelope" />
        {zone && <span className="seg zone" style={{ left: pos(zone.min[0]), width: wd(zone.min[0], zone.max[0]) }} title="Connector access zone" />}
        <span className="tick" style={{ left: pos(r.inputs.cg_position_mm[0]) }} title="Pack CG" />
      </div>
      <div className="muted" style={{ fontSize: 12 }}>X from {f(a)} to {f(z)} mm (host interior). Blue: pack body envelope{r.envelope.swept ? " swept over the tray travel" : ""}; amber: connector access zone; line: pack CG.</div>
    </div>
  );
}

function Results({ r }: { r: BayResult }) {
  const fit = r.fit;
  const ok = fit.status === "FIT";
  const t = r.tray;
  return (
    <div data-testid="bay-result">
      <div className="bay-verdict">
        <span className={"chip " + (fit.status === "NO_FIT" ? "bad" : ok ? "ok" : "warn")} data-testid="bay-fit-chip">{fit.status === "NO_FIT" ? "Does not fit" : ok ? "Fits" : "Fit not checked"}</span>
        <span className={"chip " + chip(r.overall)}>Overall {r.overall} (never PASS: checklist flags)</span>
        <span className="muted" style={{ fontSize: 12 }}>{r.counts.FAIL} FAIL, {r.counts.WARN} WARN, {r.counts.INFO} INFO, {r.counts.PASS} PASS{r.check_only ? " - imported assembly: check only" : ""}{r.cached ? " - cached" : ""}</span>
      </div>
      <div className="bay-ex">Rule-checked, not analysed. {r.placeholder_rules && "PLACEHOLDER rule values."}</div>
      <p className="muted" style={{ fontSize: 12 }}>{r.disclaimer}</p>

      <h3>Fit in the available space</h3>
      <XBar r={r} />
      {r.host && <p className="muted" style={{ fontSize: 12 }}>Host: {r.host.source.replace(/_/g, " ")}{r.host.wall_mm != null ? `, wall ${f(r.host.wall_mm)} mm` : ""}. {r.host.note}</p>}
      <div className="bay-scroll"><table className="bay-t" data-testid="bay-fit-table"><thead><tr><th>Envelope part</th><th className="num">Size X x Y x Z (mm)</th>{FACES.map(([k, l]) => <th key={k} className="num">{l}</th>)}<th>Result</th><th>Rule</th></tr></thead>
        <tbody>{fit.rows.map((x) => (
          <tr key={x.key}><td>{x.label}{x.swept ? " (swept)" : ""}</td><td className="num">{x.size_mm.map((v) => f(v, 1)).join(" x ")}</td>
            {FACES.map(([k]) => { const m = x.margins_mm[k]; return <td key={k} className={"num" + (m != null && m < 0 ? " neg" : "")}>{f(m, 1)}</td>; })}
            <td><span className={"chip " + (x.fits ? "ok" : "bad")}>{x.fits ? "fits" : "does not fit"}</span></td><td>{x.rule_id}</td></tr>))}
          {fit.rows.length === 0 && <tr><td colSpan={10} className="muted">No host space known: type the available interior box.</td></tr>}</tbody></table></div>
      <p className="muted" style={{ fontSize: 12 }}>Margin = room left beyond that face in mm; a negative number (red) is how far the face sticks out.</p>
      <h4>What no longer fits</h4>
      {fit.no_longer_fits.length === 0 ? <p className="muted">Nothing else overlaps the new envelope (bounding boxes).</p> :
        <div className="bay-scroll"><table className="bay-t" data-testid="bay-nofit"><thead><tr><th>Item</th><th>Before</th><th>After</th></tr></thead>
          <tbody>{fit.no_longer_fits.map((x, i) => <tr key={i}><td>{x.name}{x.ref ? ` (${x.ref})` : ""}</td><td>{x.before}</td><td>{x.after}</td></tr>)}</tbody></table></div>}

      <h3>Required bay envelope</h3>
      <p>{r.envelope.union_size_mm.map((v) => f(v, 1)).join(" x ")} mm (X x Y x Z){r.envelope.swept ? `, swept over ${f(r.tray.travel_needed_mm, 1)} mm of tray travel` : ""}. Pack with swell {r.envelope.pack_mm.map((v) => f(v, 2)).join(" x ")} mm; retention {r.envelope.retention}; process {r.envelope.process}.</p>
      <details><summary>Every contribution and its rule ({r.envelope.contributions.length})</summary>
        <div className="bay-scroll"><table className="bay-t"><thead><tr><th>Face</th><th>What</th><th className="num">mm</th><th>Rule</th></tr></thead>
          <tbody>{r.envelope.contributions.map((c, i) => <tr key={i}><td>{c.face}</td><td>{c.what}</td><td className="num">{f(c.mm)}</td><td>{c.rule_id}</td></tr>)}</tbody></table></div></details>

      <h3>CG before and after</h3>
      <div className="bay-scroll"><table className="bay-t" data-testid="bay-cg"><thead><tr><th>Case</th><th className="num">Total mass (g)</th><th className="num">CG X (mm)</th><th className="num">CG % MAC</th><th className="num">Shift X (mm)</th><th>Design target</th></tr></thead>
        <tbody>{r.cg.before && <tr><td>Before (as stored)</td><td className="num">{f(r.cg.before.total_mass_g, 1)}</td><td className="num">{f(r.cg.before.cg_mm[0], 1)}</td><td className="num">{f(r.cg.before.cg_pct_mac, 1)}</td><td className="num">-</td>
          <td>{r.cg.before.design_target ? `${r.cg.before.design_target.verdict} (error ${f(r.cg.before.design_target.error_mm, 1)} mm)` : "not set"}</td></tr>}
          {Object.entries(r.cg.after).map(([k, c]) => <tr key={k}><td>After ({k.replace("_", " ")})</td><td className="num">{f(c.total_mass_g, 1)}</td><td className="num">{f(c.cg_mm[0], 1)}</td><td className="num">{f(c.cg_pct_mac, 1)}</td><td className="num">{f(r.cg.delta_x_mm[k], 1)}</td>
            <td>{c.design_target ? `${c.design_target.verdict} (error ${f(c.design_target.error_mm, 1)} mm, band ${c.design_target.band_x_mm.join(" to ")})` : "not set"}</td></tr>)}</tbody></table></div>
      <p className="muted" style={{ fontSize: 12 }}>{r.cg.note}</p>

      <h3>Tray travel</h3>
      {t.status === "OK" ? (<>
        <p data-testid="bay-tray">Travel needed <b>{f(t.travel_needed_mm, 1)} mm</b> (X {t.range_x_mm?.map((v) => f(v, 1)).join(" to ")} mm); limit {f(t.max_tray_travel_mm)} mm ({t.rule_id}); {t.detent_positions_count} detent position(s) at {f(t.detent_pitch_mm)} mm pitch. {t.swappable ? "" : "A fixed pack has no tray: this is how far it must be moved."}</p>
        <div className="bay-scroll"><table className="bay-t"><thead><tr><th>Mass case</th><th className="num">Mass (g)</th><th className="num">In-tolerance window X (mm)</th><th className="num">Nearest position (mm)</th><th className="num">Move (mm)</th></tr></thead>
          <tbody>{t.cases.map((c) => <tr key={c.key}><td>{c.key.replace("_", " ")}</td><td className="num">{f(c.mass_g, 1)}</td><td className="num">{c.window_mm?.map((v) => f(v, 1)).join(" to ")}</td><td className="num">{f(c.needed_x_mm, 1)}</td><td className="num">{f(c.move_mm, 1)}</td></tr>)}</tbody></table></div></>)
        : <p data-testid="bay-tray">{t.status === "NOT_RUN" ? `Not computed: ${t.reason}.` : "No position inside the host keeps the CG in tolerance."}</p>}

      {r.harness && <><h3>Harness</h3>
        <p data-testid="bay-harness">Length <b>{f(r.harness.length_mm, 1)} mm</b> incl. {f(r.harness.slack_pct)} % slack and {f(r.harness.travel_added_mm, 1)} mm tray travel (routed {f(r.harness.routed_mm, 1)}, straight {f(r.harness.straight_line_mm, 1)}); bend radius {f(r.harness.bend_radius_mm, 1)} mm, {r.harness.bends} bend(s); wire mass {f(r.harness.wire_mass_g)} g ({r.harness.wire_class}); longest run {f(r.harness.max_run_mm)} mm.</p></>}

      <h3>Connectors</h3>
      {r.connectors.length === 0 ? <p className="muted">No connector selected.</p> :
        <ul>{r.connectors.map((c) => <li key={c.id + c.role}>{c.id} ({c.role}): {c.checked ? `housing ${c.footprint?.housing_mm.join(" x ")} mm from ${c.source}` : `NOT checked - ${c.source}`}</li>)}</ul>}

      {r.canopy && <><h3>Canopy opening</h3>
        <p data-testid="bay-canopy"><span className={"chip " + (r.canopy.status === "PASS" ? "ok" : r.canopy.status === "FAIL" ? "bad" : "")}>{r.canopy.status === "REPORT" ? "required" : r.canopy.status}</span>{" "}
          Required {r.canopy.required_mm.map((v) => f(v, 1)).join(" x ")} mm ({r.canopy.plan_axes.join(" x ")}, {r.canopy.direction} swap, largest item {r.canopy.largest_item_mm.map((v) => f(v, 1)).join(" x ")} mm){r.canopy.given_mm ? `; given ${r.canopy.given_mm.join(" x ")} mm, short by ${r.canopy.shortfall_mm?.join(" x ")} mm` : ""}. Check only, no opening is generated.</p></>}

      <h3>Findings ({r.findings.length})</h3>
      <div className="card" style={{ padding: 0 }}>{r.findings.map((x, i) => <FindingRow key={i} x={x} />)}</div>
      <h3>Checklist flags (always WARN or INFO, never PASS)</h3>
      <div data-testid="bay-flags">{r.flags.map((x) => <div key={x.rule_id} className={"bay-flag " + x.status}><b>{x.status}</b> {x.message}<div className="rid muted" style={{ fontSize: 11 }}>{x.rule_id}</div></div>)}</div>
      {r.notes.length > 0 && <div className="muted" style={{ fontSize: 12, marginTop: 10 }}>{r.notes.map((t2, i) => <div key={i}>{t2}</div>)}</div>}
    </div>
  );
}

export default function BayCheck({ kind, id, example, onRequest }: { kind: "design" | "upload"; id: number; example?: { form: Partial<FormState>; result?: BayResult }; onRequest?: (b: BayRequest) => void }) {
  const pr = useQuery({ queryKey: ["bay-presets"], queryFn: bayApi.presets });
  const [res, setRes] = useState<BayResult | null>(example?.result ?? null);
  const [err, setErr] = useState("");
  const run = useMutation({ mutationFn: (b: BayRequest) => bayApi.check(kind, id, b), onSuccess: (r) => { setRes(r); setErr(""); }, onError: (e) => { setErr(errText(e)); setRes(null); } });
  const init = useMemo(() => ({ ...blank, ...(example?.form ?? {}) }), [example]);
  if (pr.error) return <div className="alert bad" role="alert">{errText(pr.error)}</div>;
  if (!pr.data) return <p className="muted">Loading...</p>;
  return (
    <div className="bay-grid">
      <div className="card"><h3 style={{ marginTop: 0 }}>Battery or payload bay</h3>
        <p className="muted" style={{ fontSize: 12 }}>Sizing and fit check against the rules ({pr.data.ruleset_id}{pr.data.placeholder_rules ? ", placeholder values" : ""}). Nothing is generated or changed{kind === "upload" ? "; imported assemblies are check-only" : ""}.</p>
        <Form pr={pr.data} busy={run.isPending} onRun={(b) => { onRequest?.(b); run.mutate(b); }} init={init} /></div>
      <div className="card">
        {err && <div className="alert bad" role="alert" data-testid="bay-error">{err}</div>}
        {!res && !err && <p className="muted">Fill in the item and the wanted position, then check. You get what fits and what no longer fits with numbers, the CG before and after, the tray travel, the harness length, the canopy opening and the checklist flags.</p>}
        {res && <Results r={res} />}
      </div>
    </div>
  );
}
