import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Balance, Design, PointMass } from "../api";
import HelpLink from "./HelpLink";
import CgTargetCard from "./CgTargetCard";

type Row = { name: string; mass_g: string; x_mm: string; y_mm: string; z_mm: string; box_mm?: number[] };
const toRow = (p: PointMass): Row => ({ name: p.name, mass_g: String(p.mass_g), x_mm: String(p.x_mm), y_mm: String(p.y_mm), z_mm: String(p.z_mm), box_mm: p.box_mm });
const f1 = (v: number) => v.toFixed(1);

/** Where the CG sits in the allowed range: red outside, amber in the warn margins, green inside. */
export function EnvelopeBar({ b }: { b: Balance }) {
  const e = b.envelope;
  if (b.cg_pct_mac == null) return <div className="alert warn">No % MAC: {b.no_mac_reason}.</div>;
  const cg = b.cg_pct_mac, lo = e.forward_limit_pct_mac, hi = e.aft_limit_pct_mac, m = e.warn_margin_pct_mac;
  const a = Math.min(lo - (hi - lo) * 0.6, cg - 3), z = Math.max(hi + (hi - lo) * 0.6, cg + 3);
  const pos = (v: number) => `${((v - a) / (z - a)) * 100}%`;
  const w = (p: number, q: number) => `${((q - p) / (z - a)) * 100}%`;
  const state = cg < lo || cg > hi ? "bad" : cg < lo + m || cg > hi - m ? "warn" : "ok";
  return (
    <div className="cgbar" data-testid="cg-bar" aria-label={`CG at ${f1(cg)}% MAC, allowed ${lo} to ${hi}% MAC`}>
      <div className="track">
        <span className="zone bad" style={{ left: 0, width: pos(lo) }} />
        <span className="zone warn" style={{ left: pos(lo), width: w(lo, lo + m) }} />
        <span className="zone ok" style={{ left: pos(lo + m), width: w(lo + m, hi - m) }} />
        <span className="zone warn" style={{ left: pos(hi - m), width: w(hi - m, hi) }} />
        <span className="zone bad" style={{ left: pos(hi), right: 0 }} />
        <span className={"mark " + state} style={{ left: pos(cg) }} title={`CG ${f1(cg)}% MAC`} />
      </div>
      <div className="scale">
        <span style={{ left: pos(lo) }}>{lo}%</span><span style={{ left: pos(hi) }}>{hi}%</span>
        <span className={"cgl " + state} style={{ left: pos(cg) }}>CG {f1(cg)}%</span>
      </div>
      <div className="muted" style={{ marginTop: 4 }}>Forward (nose) on the left, aft on the right. % of the mean aerodynamic chord from its leading edge.</div>
    </div>
  );
}

export default function BalanceTab({ d }: { d: Design }) {
  const projectId = d.project_id;
  const qc = useQueryClient();
  const [movable, setMovable] = useState("");
  const [target, setTarget] = useState<"" | "nearest" | "middle" | "design">("");          // "" = the server default (design target when set)
  const [arm, setArm] = useState("");
  const q = { movable: movable || undefined, target: target || undefined, ballast_x_mm: arm.trim() === "" ? null : Number(arm) };
  const { data: b, error, isFetching } = useQuery({ queryKey: ["balance", d.id, q], queryFn: () => api.balance(d.id, q), placeholderData: (p) => p });
  const [rows, setRows] = useState<Row[] | null>(null);
  const [who, setWho] = useState("");
  useEffect(() => { if (b && rows === null) setRows(b.point_masses.map(toRow)); }, [b, rows]);
  const save = useMutation({
    mutationFn: (list: PointMass[]) => api.setPointMasses(d.id, list, who.trim() || "web"),
    onSuccess: (nb) => { setRows(nb.point_masses.map(toRow)); qc.invalidateQueries({ queryKey: ["balance", d.id] }); qc.invalidateQueries({ queryKey: ["design", d.id] }); },
  });
  if (error && !b) return <div className="alert bad" role="alert">{(error as Error).message}</div>;
  if (!b || rows === null) return <p className="muted">Computing the balance...</p>;
  const saved = JSON.stringify(b.point_masses.map(toRow)) === JSON.stringify(rows);
  const set = (i: number, k: keyof Row, v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const payload = (): PointMass[] => rows.map((r) => ({ name: r.name, mass_g: Number(r.mass_g), x_mm: Number(r.x_mm), y_mm: Number(r.y_mm), z_mm: Number(r.z_mm), ...(r.box_mm ? { box_mm: r.box_mm } : {}) }));
  const I = b.inertia_kg_m2;
  const order = { FAIL: 0, WARN: 1, PASS: 2 } as const;
  return (
    <div data-testid="balance-tab">
      <HelpLink to="balance" label="Balance" />
      <CgTargetCard pid={projectId} b={b} />
      <div className="alert warn">{b.disclaimer}{b.placeholder_rules && " The balance rules (balance.yaml) are PLACEHOLDER values."}</div>
      <div className="kpis">
        <div className="kpi"><div className="eyebrow">Total mass</div><div className="v">{f1(b.total_mass_g)} g</div>
          <div className="s">{f1(b.structure_mass_g)} g structure (both panels) + {f1(b.point_mass_total_g)} g point masses</div></div>
        <div className="kpi"><div className="eyebrow">Centre of gravity</div><div className="v">{b.cg_pct_mac == null ? "-" : `${f1(b.cg_pct_mac)}% MAC`}</div>
          <div className="s mono">x {f1(b.cg_mm[0])} · y {f1(b.cg_mm[1])} · z {f1(b.cg_mm[2])} mm</div></div>
        <div className="kpi"><div className="eyebrow">MAC</div><div className="v">{b.mac ? `${f1(b.mac.length_mm)} mm` : "-"}</div>
          <div className="s">{b.mac ? `LE at x ${f1(b.mac.le_x_mm)} mm, station y ${f1(b.mac.station_y_mm)} mm` : b.no_mac_reason}</div></div>
        <div className="kpi"><div className="eyebrow">Allowed CG</div><div className="v">{b.envelope.forward_limit_pct_mac}–{b.envelope.aft_limit_pct_mac}%</div>
          <div className="s"><code>{b.envelope.rule_id}</code> v{b.envelope.rule_version}, warn ±{b.envelope.warn_margin_pct_mac}% MAC</div></div>
      </div>
      <div className="card"><h2>CG in the allowed range</h2><EnvelopeBar b={b} />
        <p className="muted" style={{ marginBottom: 0 }}>{b.frame.note} <Link to={`/designs/${d.id}/view?balance=1`}>Show the CG and the allowed band on the model</Link> (3D viewer, "CG / MAC" toggle).</p></div>

      <div className="card" style={{ padding: 4 }}>
        <div className="row between" style={{ padding: "12px 12px 0" }}><h2 style={{ margin: 0 }}>Point masses</h2>
          <span className="muted">{b.point_masses_updated ? `last saved by ${b.point_masses_updated.by}, ${new Date(b.point_masses_updated.at).toLocaleString()}` : "none saved yet"}</span></div>
        <p className="muted" style={{ padding: "0 12px" }}>Items the CAD does not model: battery, motor, payload, receiver, fuselage contents. Positions in the design frame (X aft, Y starboard, Z up, mm), entered once each (not mirrored). Saving stores them on this design version; the geometry does not change.</p>
        <table><thead><tr><th>Name</th><th className="num">Mass (g)</th><th className="num">x (mm)</th><th className="num">y (mm)</th><th className="num">z (mm)</th><th /></tr></thead><tbody>
          {rows.length === 0 && <tr><td colSpan={6} className="muted">No point masses. The CG is the modelled structure and installed components only.</td></tr>}
          {rows.map((r, i) => (
            <tr key={i}>
              <td><input aria-label={`Point mass ${i + 1} name`} value={r.name} onChange={(e) => set(i, "name", e.target.value)} style={{ width: "100%" }} /></td>
              {(["mass_g", "x_mm", "y_mm", "z_mm"] as const).map((k) => (
                <td key={k} className="num"><input aria-label={`Point mass ${i + 1} ${k}`} type="number" value={r[k]} onChange={(e) => set(i, k, e.target.value)} style={{ width: 96, textAlign: "right" }} /></td>))}
              <td><button className="sm" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button></td>
            </tr>))}
        </tbody></table>
        <div className="row" style={{ padding: 12 }}>
          <button onClick={() => setRows([...rows, { name: rows.length ? `Mass ${rows.length + 1}` : "Battery", mass_g: "100", x_mm: String(b.mac ? Math.round(b.mac.le_x_mm + 0.3 * b.mac.length_mm) : 0), y_mm: "0", z_mm: "0" }])}>Add point mass</button>
          <input aria-label="Saved by" placeholder="Your name" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 150 }} />
          <button className="accent" disabled={saved || save.isPending} onClick={() => save.mutate(payload())}>{save.isPending ? "Saving..." : "Save point masses"}</button>
          {!saved && <span className="chip warn">unsaved changes</span>}
          {isFetching && <span className="muted">updating...</span>}
        </div>
        {save.error && <div className="alert bad" role="alert" style={{ margin: 12 }}>{(save.error as Error).message}</div>}
      </div>

      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card">
          <h2>Suggestion</h2>
          <div className="row" style={{ marginBottom: 10 }}>
            <label>Move <select aria-label="Mass to move" value={movable} onChange={(e) => setMovable(e.target.value)}>
              <option value="">heaviest point mass</option>{b.point_masses.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}</select></label>
            <label>to <select aria-label="Suggestion target" value={target || (b.design_target?.evaluable ? "design" : "nearest")} onChange={(e) => setTarget(e.target.value as "nearest" | "middle" | "design")}>
              {b.design_target?.evaluable && <option value="design">design CG target</option>}
              <option value="nearest">nearest limit + margin</option><option value="middle">envelope middle</option></select></label>
            <label>Ballast at x <input aria-label="Ballast x mm" type="number" placeholder="auto" value={arm} onChange={(e) => setArm(e.target.value)} style={{ width: 90 }} /> mm</label>
          </div>
          <p data-testid="balance-suggestion" style={{ margin: 0 }}>{b.suggestion.text}</p>
        </div>
        <div className="card">
          <h2>Moments of inertia</h2>
          <table><tbody>
            <tr><th>Ixx (roll)</th><td className="num mono">{I.ixx.toFixed(5)}</td><th>Ixy</th><td className="num mono">{I.ixy.toFixed(5)}</td></tr>
            <tr><th>Iyy (pitch)</th><td className="num mono">{I.iyy.toFixed(5)}</td><th>Ixz</th><td className="num mono">{I.ixz.toFixed(5)}</td></tr>
            <tr><th>Izz (yaw)</th><td className="num mono">{I.izz.toFixed(5)}</td><th>Iyz</th><td className="num mono">{I.iyz.toFixed(5)}</td></tr>
          </tbody></table>
          <p className="muted" style={{ marginBottom: 0 }}>kg·m² about {I.about}. {I.convention}</p>
        </div>
      </div>

      <div className="card">
        <h2>Balance checks</h2>
        {[...b.findings].sort((x, y) => order[x.status] - order[y.status]).map((x, i) => (
          <div className="finding" key={i}>
            <span className={"badge " + x.status}>{x.status}</span>
            <div><div><b>{x.check}</b> {x.rule_id && <code>{x.rule_id}{x.rule_version ? ` v${x.rule_version}` : ""}</code>}</div>
              <div>{x.message}</div>{x.suggested_fix && x.status !== "PASS" && <div className="fix">Fix: {x.suggested_fix}</div>}</div>
            <span />
          </div>))}
        {b.notes.map((n, i) => <div key={i} className="alert">{n}</div>)}
        {b.mac && <p className="muted" style={{ marginBottom: 0 }}>MAC from the confirmed planform: semispan {b.mac.semispan_mm} mm, root {b.mac.root_chord_mm} mm, tip {b.mac.tip_chord_mm} mm, LE sweep {b.mac.le_sweep_deg}°. {b.mac.formula}.</p>}
      </div>
    </div>
  );
}
