import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Design } from "../api";
import PartThumb from "../previews/PartThumb";
import HelpLink from "./HelpLink";
import { useMode } from "../simple/mode";
import { aeroLine, attachWords, SHAPE_WORDS, signedPct, WgAero, WgAeroQuery, WgAeroRow, WgError, WgMake, WgMakeId, wingletApi, WingletType } from "../wingletApi";

const ALL = "*";

function Problem({ e }: { e: WgError | null }) {
  if (!e) return null;
  return <div className="alert bad" role="alert"><b>{e.code || `Error ${e.status}`}</b>: {e.message}{e.hint && <><br />{e.hint}</>}</div>;
}

function TipCard({ t, did, rulesetId, current, busy, onPick, aero }: { t: WingletType; did: number; rulesetId?: string; current: boolean; busy: boolean; onPick: () => void; aero?: WgAeroRow }) {
  const [show, setShow] = useState(false);
  return (
    <div className={`card tip-card${current ? " on" : ""}`} data-testid={`tip-${t.id}`} style={{ minWidth: 200, flex: "1 1 200px" }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <b>{t.label}</b>
        {t.recommended && <span className="chip ok" data-testid="tip-recommended">Recommended</span>}
      </div>
      <div className="muted">{SHAPE_WORDS[t.shape]}{t.owner_type ? " · your type" : ""}</div>
      <div style={{ margin: "8px 0", minHeight: 96 }}>
        {show ? <PartThumb glbUrl={wingletApi.previewUrl(did, t.id, rulesetId)} partNo={ALL} size={120} name={t.label} eager />
          : <button onClick={() => setShow(true)} data-testid={`tip-preview-${t.id}`}>Show 3D preview</button>}
      </div>
      {aero && <div data-testid={`tip-aero-line-${t.id}`}>{aeroLine(aero)}</div>}
      <div className="muted mono" style={{ fontSize: 12 }}>{t.rule_id} v{t.version}</div>
      <button className={t.recommended ? "accent" : ""} disabled={busy || current} onClick={onPick} data-testid={`tip-pick-${t.id}`} style={{ marginTop: 8 }}>
        {current ? "This version has it" : "Use this tip"}
      </button>
    </div>
  );
}

const fmt = (v: number, d = 1) => (Number.isFinite(v) ? v.toFixed(d) : "-");

/** Cruise estimate of every tip against the wing as drawn (WGL-AERO-001): the table (Advanced mode), the cruise point used and a way to
 *  change it. Always with the note that it is an estimate, not CFD or flight test. */
function AeroPanel({ aero, q, setQ, busy }: { aero: WgAero; q: WgAeroQuery; setQ: (q: WgAeroQuery) => void; busy: boolean }) {
  const advanced = useMode((m) => m.advanced);
  const i = aero.inputs;
  const [m, setM] = useState(q.mass_kg ?? "");
  const [v, setV] = useState(q.speed_mps ?? "");
  const [h, setH] = useState(q.altitude_m ?? "");
  const tips = aero.rows.filter((r) => r.type_id !== "none");
  const base = aero.rows.find((r) => r.type_id === "none");
  return (
    <div className="card" style={{ marginTop: 16 }} data-testid="tip-aero">
      <b>Cruise estimate</b>
      <p className="muted" style={{ marginTop: 4 }}>
        At {fmt(i.speed_mps, 1)} m/s, {fmt(i.mass_kg, 2)} kg, air {fmt(i.density_kg_m3, 3)} kg/m3{i.altitude_m !== null ? ` (${fmt(i.altitude_m, 0)} m)` : ""}.
        {" "}Mass: {i.mass_source}. Speed: {i.speed_source}. Air: {i.density_source}.
      </p>
      <form className="row" style={{ flexWrap: "wrap", gap: 8 }} onSubmit={(e) => { e.preventDefault(); setQ({ mass_kg: m, speed_mps: v, altitude_m: h }); }}>
        <label>Aircraft mass (kg) <input aria-label="Aircraft mass (kg)" inputMode="decimal" value={m} placeholder={fmt(i.mass_kg, 2)} onChange={(e) => setM(e.target.value)} style={{ width: 80 }} /></label>
        <label>Cruise speed (m/s) <input aria-label="Cruise speed (m/s)" inputMode="decimal" value={v} placeholder={fmt(i.speed_mps, 1)} onChange={(e) => setV(e.target.value)} style={{ width: 80 }} /></label>
        <label>Altitude (m) <input aria-label="Altitude (m)" inputMode="decimal" value={h} placeholder={i.altitude_m === null ? "" : fmt(i.altitude_m, 0)} onChange={(e) => setH(e.target.value)} style={{ width: 80 }} /></label>
        <button type="submit" disabled={busy} data-testid="tip-aero-update">Update estimate</button>
        {(q.mass_kg || q.speed_mps || q.altitude_m) && <button type="button" disabled={busy} onClick={() => { setM(""); setV(""); setH(""); setQ({}); }}>Use the defaults</button>}
      </form>
      {advanced ? (
        <div style={{ overflowX: "auto", marginTop: 8 }}>
          <table className="table" data-testid="tip-aero-table">
            <thead><tr><th>Tip</th><th>Induced drag</th><th>Total cruise drag</th><th>L/D</th><th>Range / endurance</th><th>Root bending</th><th>Added mass</th><th>Rule</th></tr></thead>
            <tbody>
              {base && <tr><td>No tip (as drawn)</td><td>{fmt(base.induced_drag_n, 3)} N</td><td>{fmt(base.total_drag_n, 3)} N</td><td>{fmt(base.l_over_d, 1)}</td><td>-</td><td>{fmt(base.root_moment_nm, 2)} N m</td><td>-</td><td className="mono">{aero.rule_id} v{aero.rule_version}</td></tr>}
              {tips.map((r) => (
                <tr key={r.type_id} data-testid={`tip-aero-row-${r.type_id}`}>
                  <td>{r.label}</td>
                  <td>{signedPct(r.vs_no_tip.induced_drag_pct)}</td>
                  <td>{signedPct(r.vs_no_tip.total_drag_pct)}</td>
                  <td>{fmt(r.l_over_d, 1)} ({signedPct(r.vs_no_tip.l_over_d_pct)})</td>
                  <td>{signedPct(r.vs_no_tip.range_endurance_pct)}</td>
                  <td>{signedPct(r.vs_no_tip.root_moment_pct)}</td>
                  <td>+{fmt(r.added_mass_g, 0)} g</td>
                  <td className="mono">{r.rule_id} v{r.rule_version}</td>
                </tr>))}
            </tbody>
          </table>
          <p className="muted" style={{ fontSize: 12 }}>
            Against the wing as drawn, same speed and air, lift = weight (both tips' mass added). Span efficiency e: {aero.rows.map((r) => `${r.type_id === "none" ? "no tip" : r.label} ${fmt(r.e, 2)}`).join(", ")}.
            {" "}Added mass: {aero.mass_estimate.words}; both wings. Root bending is a load estimate only, not a strength check.
            {" "}Wing area {fmt(aero.reference.area_m2, 3)} m2, span {fmt(aero.reference.span_m, 2)} m.
            {aero.notes.map((n) => <span key={n}> {n}</span>)}
          </p>
        </div>
      ) : (
        <ul data-testid="tip-aero-simple">{tips.map((r) => <li key={r.type_id}><b>{r.label}</b>: {aeroLine(r)}</li>)}</ul>
      )}
      <p className="muted" data-testid="tip-aero-note">{aero.note}{aero.status === "PLACEHOLDER" ? ` The model values (${aero.rule_id}) are PLACEHOLDER examples.` : ""}</p>
    </div>
  );
}

/** "Make the tip by" on an EPP / composite wing (WGL-MFG-002): 3D printed (its own part, glued on a plug) or the same way as the wing.
 *  The rule default is preselected; changing it on a version that has a tip makes a new version. */
function MakeChoice({ m, value, onChange, busy }: { m: WgMake; value: WgMakeId; onChange: (v: WgMakeId) => void; busy: boolean }) {
  const printer = m.printer_id ?? "the default printer";
  return (
    <fieldset className="card" data-testid="tip-make" style={{ marginBottom: 12 }}>
      <legend><b>Make the tip by</b></legend>
      <div className="row" style={{ flexWrap: "wrap", gap: 16 }}>
        {m.options.map((o) => (
          <label key={o.id}><input type="radio" name="tip-make" value={o.id} checked={value === o.id} disabled={busy}
            onChange={() => onChange(o.id)} data-testid={`tip-make-${o.id}`} /> {o.words}{o.id === m.default ? " (default)" : ""}</label>))}
      </div>
      <p className="muted" style={{ margin: "6px 0 0" }}>
        {value === "print"
          ? <>The tip is its own part, printed in {m.material_id.toUpperCase()} on {printer}, then glued on a plug into the wing tip. It is checked like every printed part (fits the printer, supports, walls, mass).</>
          : <>The tip is made in one piece with the wing, in the same mould.</>}
        {" "}({m.rule_id} v{m.version}{m.status === "PLACEHOLDER" ? ", PLACEHOLDER default" : ""})
      </p>
    </fieldset>
  );
}

/** Wingtip chooser on a wing design: built-in tips (Blended marked recommended), the owner's types, or your own winglet STEP.
 *  Choosing makes a NEW design version; this version is kept. */
export default function WingtipTab({ d }: { d: Design }) {
  const nav = useNavigate();
  const { data, error } = useQuery({ queryKey: ["wingtip", d.id], queryFn: () => wingletApi.designTip(d.id) });
  const [err, setErr] = useState<WgError | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [frame, setFrame] = useState<"wing_file" | "dronecad">("wing_file");
  const [aq, setAq] = useState<WgAeroQuery>({});
  const [makeSel, setMakeSel] = useState<WgMakeId | null>(null);
  const mk = data?.make ?? null;
  const make: WgMakeId | undefined = mk?.choosable ? (makeSel ?? mk.current ?? mk.default) : undefined;
  const okForAero = !!data && data.available && data.eligible;
  const aqm: WgAeroQuery = { ...aq, make };
  const aeroQ = useQuery({ queryKey: ["wingtip-aero", d.id, aqm], queryFn: () => wingletApi.aero(d.id, aqm), enabled: okForAero, retry: false, staleTime: 60_000, placeholderData: keepPreviousData });
  const lastAero = useRef<WgAero | undefined>(undefined);       // a refused cruise input keeps the last good estimate (and its form) on screen
  if (aeroQ.data) lastAero.current = aeroQ.data;
  const go = (r: { design: { id: number } }) => nav(`/designs/${r.design.id}`);
  const pick = useMutation({ mutationFn: (id: string) => wingletApi.choose(d.id, id, "web", id === "none" ? undefined : make), onSuccess: go, onError: (e: WgError) => setErr(e) });
  const up = useMutation({ mutationFn: () => wingletApi.uploadStep(d.id, file!, "web", frame, make), onSuccess: go, onError: (e: WgError) => setErr(e) });
  if (error) return <Problem e={error as unknown as WgError} />;
  if (!data) return <p className="muted">Loading tips...</p>;
  const busy = pick.isPending || up.isPending;
  const cur = data.current;
  const aero = aeroQ.data ?? lastAero.current;
  const rowOf = (id: string) => aero?.rows.find((r) => r.type_id === id);
  const curRow = cur ? rowOf(cur.type_id) : undefined;
  const curMake = mk?.current ?? null;
  const switchMake = !!cur && !!mk?.choosable && !!make && curMake !== make && cur.type_id !== "step";
  return (
    <div data-testid="wingtip-tab">
      <HelpLink to="wingtips" label="Wingtips" />
      <p className="muted">Pick the shape of the wing tip. The tip is built from this wing's own tip section and joined to the wing. Picking a tip makes a <b>new design version</b>; this version stays as it is.</p>
      <div className="alert" data-testid="wingtip-current">
        {cur ? <>This version has: <b>{cur.label}</b> ({cur.rule_id})
          {data.summary && <> - {attachWords(data.summary.attach)}{data.summary.parts?.length ? <> (part {data.summary.parts.join(", ")})</> : null}.</>}</>
          : <>This version has the tip as drawn in the uploaded CAD (no generated tip).</>}
        {curRow && <div data-testid="wingtip-current-aero">Cruise estimate against the tip as drawn: {aeroLine(curRow)}; induced drag {signedPct(curRow.vs_no_tip.induced_drag_pct)},
          L/D {signedPct(curRow.vs_no_tip.l_over_d_pct)}, range / endurance {signedPct(curRow.vs_no_tip.range_endurance_pct)}
          {aero?.bom_added_mass_per_tip_g !== null && aero?.bom_added_mass_per_tip_g !== undefined ? <>, {aero.bom_added_mass_per_tip_g > 0 ? "+" : ""}{aero.bom_added_mass_per_tip_g} g per wing (BOM)</> : null}.
          <div className="muted">{aero?.note}</div></div>}
      </div>
      {d.options?.previous_design_id && <p className="muted">Made from <Link to={`/designs/${d.options.previous_design_id}`}>the previous version</Link>.</p>}
      {!data.available && <Problem e={{ status: 409, code: data.code ?? "", message: data.message ?? "", hint: data.hint ?? "" }} />}
      {data.available && !data.eligible && <div className="alert warn" role="alert"><b>{data.code}</b>: {data.reason}</div>}
      <Problem e={err} />
      {data.available && data.eligible && <>
        {mk?.choosable && make && <MakeChoice m={mk} value={make} onChange={(v) => { setErr(null); setMakeSel(v); }} busy={busy} />}
        {switchMake && <p><button className="accent" disabled={busy} onClick={() => { setErr(null); pick.mutate(cur!.type_id); }} data-testid="tip-make-switch">
          Make this {cur!.label.toLowerCase()} {mk!.options.find((o) => o.id === make)?.words.toLowerCase()} (new version)</button></p>}
        <div className="row" style={{ flexWrap: "wrap", gap: 12, alignItems: "stretch" }}>
          {data.types.map((t) => <TipCard key={t.id} t={t} did={d.id} rulesetId={data.ruleset_id} busy={busy}
            current={cur?.type_id === t.id && cur?.rule_version === t.version && (!mk?.choosable || curMake === make)}
            onPick={() => { setErr(null); pick.mutate(t.id); }} aero={rowOf(t.id)} />)}
        </div>
        {aeroQ.isLoading && <p className="muted" data-testid="tip-aero-loading">Working out the cruise estimate for each tip (the first time can take a minute)...</p>}
        {aeroQ.error && <Problem e={aeroQ.error as unknown as WgError} />}
        {aero && <AeroPanel aero={aero} q={aq} setQ={setAq} busy={aeroQ.isFetching} />}
        {cur && <p><button disabled={busy} onClick={() => { setErr(null); pick.mutate("none"); }} data-testid="tip-none">Go back to the tip as drawn (new version)</button></p>}
        <div className="card" style={{ marginTop: 16 }} data-testid="tip-step">
          <b>Use your own winglet (STEP)</b>
          <p className="muted">The winglet is used exactly as drawn: never scaled or reshaped. Its flat root face must sit on the wing tip and match the tip shape, otherwise it is refused with the reason.</p>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <input type="file" accept=".step,.stp" aria-label="Winglet STEP file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <label>Drawn on <select aria-label="Coordinates" value={frame} onChange={(e) => setFrame(e.target.value as "wing_file" | "dronecad")}>
              <option value="wing_file">the wing file I uploaded</option>
              <option value="dronecad">the wing STEP DroneCAD exported</option></select></label>
            <button className="accent" disabled={!file || busy} onClick={() => { setErr(null); up.mutate(); }}>Check and use</button>
          </div>
        </div>
        <p className="muted" style={{ marginTop: 12 }}>Need another shape? The owner can add winglet types on the <Link to="/winglet-types">Winglet types</Link> page.</p>
      </>}
      <p className="muted" data-testid="wingtip-disclaimer">{data.disclaimer}</p>
    </div>
  );
}
