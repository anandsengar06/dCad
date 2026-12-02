import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Balance, CgTargetStored, CgTargetView, DesignTargetBlock } from "../api";

const f1 = (v: number) => v.toFixed(1);
const SKIPPED = "Skipped - no design CG target (CG is checked against the company envelope only)";

/** Target / tolerance band / envelope band / current CG on one X axis (mm). Forward (nose) is on the left. */
export function TargetBar({ t, b }: { t: DesignTargetBlock; b?: Balance }) {
  if (!t.evaluable || t.target_x_mm == null || t.cg_x_mm == null || !t.band_x_mm) return null;
  const env = b && b.envelope.forward_x_mm != null && b.envelope.aft_x_mm != null ? [b.envelope.forward_x_mm, b.envelope.aft_x_mm] : null;
  const pts = [t.cg_x_mm, t.target_x_mm, ...t.band_x_mm, ...(env ?? [])];
  const lo0 = Math.min(...pts), hi0 = Math.max(...pts), pad = Math.max((hi0 - lo0) * 0.12, 5);
  const a = lo0 - pad, z = hi0 + pad;
  const pos = (v: number) => `${((v - a) / (z - a)) * 100}%`;
  const w = (p: number, q: number) => `${((q - p) / (z - a)) * 100}%`;
  const state = t.verdict === "PASS" ? "ok" : t.verdict === "WARN" ? "warn" : "bad";
  return (
    <div className="tgtbar" data-testid="target-bar" role="img"
      aria-label={`CG x ${f1(t.cg_x_mm)} mm, design target x ${f1(t.target_x_mm)} mm, tolerance ${f1(t.tolerance!.mm)} mm`}>
      <div className="track">
        {env && <span className="env" style={{ left: pos(env[0]), width: w(env[0], env[1]) }} title="Company CG envelope" />}
        <span className="tol" style={{ left: pos(t.band_x_mm[0]), width: w(t.band_x_mm[0], t.band_x_mm[1]) }} title="Target tolerance band" />
        <span className="tgt" style={{ left: pos(t.target_x_mm) }} title={`Design target x ${f1(t.target_x_mm)} mm`} />
        <span className={"mark " + state} style={{ left: pos(t.cg_x_mm) }} title={`CG x ${f1(t.cg_x_mm)} mm`} />
      </div>
      <div className="scale">
        <span className="tl" style={{ left: pos(t.target_x_mm) }}>target {f1(t.target_x_mm)}</span>
        <span className={"cgl " + state} style={{ left: pos(t.cg_x_mm) }}>CG {f1(t.cg_x_mm)}</span>
      </div>
      <div className="legend muted">
        <span><i className="sw tol" /> tolerance band ±{f1(t.tolerance!.mm)} mm</span>
        {env && <span><i className="sw env" /> company CG envelope</span>}
        <span><i className="sw tgt" /> design target</span>
        <span>x in mm, nose on the left</span>
      </div>
    </div>
  );
}

function Form({ pid, view, onDone }: { pid: number; view: CgTargetView; onDone: () => void }) {
  const qc = useQueryClient();
  const cur = view.target;
  const [mode, setMode] = useState<"x_mm" | "pct_mac">(cur?.mode ?? "x_mm");
  const [value, setValue] = useState(cur ? String(cur.value) : "");
  const defTol = (m: string) => String(m === "x_mm" ? view.rule?.default_tolerance_mm ?? "" : view.rule?.default_tolerance_pct_mac ?? "");
  const [tol, setTol] = useState(cur?.tolerance != null ? String(cur.tolerance) : defTol(cur?.mode ?? "x_mm"));
  const [tolTouched, setTolTouched] = useState(cur?.tolerance != null);
  const [source, setSource] = useState(cur?.source ?? "");
  const save = useMutation({
    mutationFn: () => api.setCgTarget(pid, { mode, value: Number(value), tolerance: tolTouched && tol.trim() !== "" ? Number(tol) : null, source }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["cg-target", pid] }); qc.invalidateQueries({ queryKey: ["balance"] }); qc.invalidateQueries({ queryKey: ["project", pid] }); onDone(); },
  });
  const pick = (m: "x_mm" | "pct_mac") => { setMode(m); if (!tolTouched) setTol(defTol(m)); };
  const unit = mode === "x_mm" ? "mm" : "% MAC";
  const bad = value.trim() === "" || !Number.isFinite(Number(value));
  return (
    <div data-testid="cg-target-form">
      <div className="row" role="group" aria-label="Target given as" style={{ marginBottom: 10 }}>
        <button type="button" className={mode === "x_mm" ? "accent" : ""} aria-pressed={mode === "x_mm"} onClick={() => pick("x_mm")}>X position (mm)</button>
        <button type="button" className={mode === "pct_mac" ? "accent" : ""} aria-pressed={mode === "pct_mac"} disabled={!view.mac_available}
          title={view.mac_available ? "" : "% MAC needs a confirmed wing in this project (no wing MAC yet)"} onClick={() => pick("pct_mac")}>% MAC</button>
        {!view.mac_available && <span className="muted">% MAC needs a confirmed wing upload in this project.</span>}
      </div>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field">Target CG ({unit}){mode === "x_mm" ? " from the model datum, X aft" : ", aft of the MAC leading edge"}
          <input aria-label="Target CG value" type="number" value={value} onChange={(e) => setValue(e.target.value)} style={{ width: 130 }} /></label>
        <label className="field">Tolerance ± ({unit})
          <input aria-label="Target tolerance" type="number" min="0" value={tol} onChange={(e) => { setTol(e.target.value); setTolTouched(true); }} style={{ width: 110 }} /></label>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>Source note (optional)
          <input aria-label="Target source note" maxLength={300} placeholder="e.g. from stability analysis rev B" value={source} onChange={(e) => setSource(e.target.value)} /></label>
      </div>
      <p className="muted" style={{ margin: "8px 0" }}>
        {tolTouched ? "Your tolerance is stored with the target." : <>Tolerance not changed: the rule default {view.rule ? <code>{view.rule.rule_id}</code> : null} applies{view.rule?.placeholder ? " (PLACEHOLDER value)" : ""}.</>}
        {" "}Within tolerance = PASS; up to {view.rule?.fail_beyond_tolerance_factor ?? 2}× tolerance = WARN; beyond = FAIL.
      </p>
      <div className="row">
        <button className="accent" disabled={bad || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving..." : "Save target"}</button>
        <button onClick={onDone}>Cancel</button>
      </div>
      {save.error && <div className="alert bad" role="alert">{(save.error as Error).message}</div>}
    </div>
  );
}

/** Optional per-project design CG target. Default state = skipped. `b` (the design's balance report) adds the comparison, bar and tables. */
export default function CgTargetCard({ pid, b }: { pid: number; b?: Balance }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const { data: view, error } = useQuery({ queryKey: ["cg-target", pid], queryFn: () => api.cgTarget(pid) });
  const clear = useMutation({
    mutationFn: () => api.clearCgTarget(pid),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["cg-target", pid] }); qc.invalidateQueries({ queryKey: ["balance"] }); qc.invalidateQueries({ queryKey: ["project", pid] }); setEditing(false); },
  });
  if (error) return <div className="card" data-testid="cg-target-card"><div className="alert bad" role="alert">{(error as Error).message}</div></div>;
  if (!view) return <div className="card" data-testid="cg-target-card"><p className="muted">Loading the design CG target...</p></div>;
  const t: CgTargetStored | null = view.target;
  const blk = b?.design_target;
  return (
    <div className="card" data-testid="cg-target-card">
      <div className="row between"><h2 style={{ margin: 0 }}>Design CG target <span className="muted" style={{ fontWeight: 400 }}>(optional)</span></h2>
        {t && !editing && <div className="row"><button className="sm" onClick={() => setEditing(true)}>Change</button>
          <button className="sm" disabled={clear.isPending} onClick={() => clear.mutate()}>Skip / clear target</button></div>}</div>
      {!t && !editing && (
        <div className="row" style={{ marginTop: 8 }}>
          <span data-testid="cg-target-skipped">{SKIPPED}</span>
          <button onClick={() => setEditing(true)}>Set a design CG target</button>
        </div>)}
      {!t && !editing && <p className="muted" style={{ marginBottom: 0 }}>Nothing is required here. A target is a predefined CG (for example from a stability analysis) that this project's balance checks and suggestions work toward; it applies to every design in the project.</p>}
      {editing && <div style={{ marginTop: 10 }}>
        <Form pid={pid} view={view} onDone={() => setEditing(false)} />
        {t && <div className="row" style={{ marginTop: 10 }}><button disabled={clear.isPending} onClick={() => clear.mutate()}>Skip / clear target</button></div>}
        {!t && <div className="row" style={{ marginTop: 10 }}><span className="muted">Or leave it skipped: just press Cancel.</span></div>}
      </div>}
      {clear.error && <div className="alert bad" role="alert">{(clear.error as Error).message}</div>}
      {t && !editing && (
        <p style={{ margin: "8px 0 0" }} data-testid="cg-target-summary">
          Target <b>{t.value} {t.mode === "x_mm" ? "mm" : "% MAC"}</b>
          {t.tolerance != null ? <>, tolerance ±{t.tolerance} {t.mode === "x_mm" ? "mm" : "% MAC"}</> : <>, tolerance from the rule default{view.rule ? <> (<code>{view.rule.rule_id}</code>{view.rule.placeholder ? ", PLACEHOLDER" : ""})</> : null}</>}
          {t.source && <span className="muted"> · source: {t.source}</span>}
        </p>)}
      {t && !editing && b && !blk && <div className="alert warn">The target is set but this design's balance did not include it.</div>}
      {t && !editing && blk && !blk.evaluable && blk.error && (
        <div className="alert warn" role="alert"><b>{blk.error.code}</b>: {blk.error.message} <span>{blk.error.hint}</span></div>)}
      {t && !editing && blk && blk.evaluable && (
        <div data-testid="cg-target-result" style={{ marginTop: 10 }}>
          <div className="kpis">
            <div className="kpi"><div className="eyebrow">Target</div><div className="v">{f1(blk.target_x_mm!)} mm</div>
              <div className="s">{blk.target_pct_mac != null ? `${f1(blk.target_pct_mac)}% MAC · ` : ""}tolerance ±{f1(blk.tolerance!.mm)} mm{blk.tolerance!.pct_mac != null ? ` (${f1(blk.tolerance!.pct_mac)}% MAC)` : ""}</div></div>
            <div className="kpi"><div className="eyebrow">Current CG</div><div className="v">{f1(blk.cg_x_mm!)} mm</div>
              <div className="s">{blk.cg_pct_mac != null ? `${f1(blk.cg_pct_mac)}% MAC` : "no % MAC"}</div></div>
            <div className="kpi"><div className="eyebrow">CG error</div>
              <div className="v" data-testid="cg-target-error">{blk.error_mm! > 0 ? "+" : ""}{f1(blk.error_mm!)} mm</div>
              <div className="s">{blk.error_pct_mac != null ? `${blk.error_pct_mac > 0 ? "+" : ""}${f1(blk.error_pct_mac)}% MAC · ` : ""}{blk.error_mm! === 0 ? "on target" : blk.error_mm! > 0 ? "aft of the target" : "forward of the target"}</div></div>
            <div className="kpi"><div className="eyebrow">Verdict</div><div className="v"><span className={"badge " + blk.verdict} data-testid="cg-target-verdict">{blk.verdict}</span></div>
              <div className="s"><code>{blk.rule_id}</code> v{blk.rule_version} · {blk.within_tolerance ? "within tolerance" : `${(blk.error_over_tolerance_x ?? 0).toFixed(1)}× tolerance`}</div></div>
          </div>
          <TargetBar t={blk} b={b} />
          {blk.envelope_check && blk.envelope_check.startsWith("target ") && blk.envelope_check.includes("outside") &&
            <div className="alert warn">Warning: {blk.envelope_check}. The envelope rule <code>{b!.envelope.rule_id}</code> is not overridden by the target.</div>}
          <h3 style={{ margin: "14px 0 4px" }}>Mass that can be added before the CG leaves the tolerance band</h3>
          <table data-testid="zone-budget"><thead><tr><th>Arm</th><th className="num">x (mm)</th><th className="num">Min (g)</th><th className="num">Max (g)</th><th>Note</th></tr></thead><tbody>
            {blk.zone_mass_budget!.map((z) => (
              <tr key={z.name}><td>{z.name}</td><td className="num">{f1(z.arm_x_mm)}</td>
                <td className="num">{z.feasible ? (z.min_added_g ?? 0) : "-"}</td>
                <td className="num">{!z.feasible ? "none" : z.unbounded ? "no limit" : z.max_added_g}</td>
                <td className="muted">{z.note}{z.feasible && z.max_added_g != null && z.max_added_within_mass_limit_g != null && z.max_added_within_mass_limit_g < z.max_added_g ? ` Capped at ${z.max_added_within_mass_limit_g} g by the all-up mass limit.` : ""}</td></tr>))}
          </tbody></table>
          <h3 style={{ margin: "14px 0 4px" }}>Allowed X travel of each point mass (everything else fixed)</h3>
          {blk.point_mass_travel!.length === 0 ? <p className="muted">No point masses entered.</p> :
            <table data-testid="pm-travel"><thead><tr><th>Point mass</th><th className="num">Mass (g)</th><th className="num">Now x (mm)</th><th className="num">Min x (mm)</th><th className="num">Max x (mm)</th><th>Note</th></tr></thead><tbody>
              {blk.point_mass_travel!.map((p) => (
                <tr key={p.name}><td>{p.name}</td><td className="num">{p.mass_g}</td><td className="num">{f1(p.x_mm)}</td>
                  <td className="num">{p.within_modelled_extent ? f1(p.reachable_min_x_mm!) : "none"}</td><td className="num">{p.within_modelled_extent ? f1(p.reachable_max_x_mm!) : "none"}</td>
                  <td className="muted">{p.within_modelled_extent ? "Inside the modelled extent." : "No travel inside the modelled X extent keeps the CG within tolerance."}</td></tr>))}
            </tbody></table>}
          <p className="muted" style={{ marginBottom: 0 }}>{blk.disclaimer} Suggestions only; nothing is moved.</p>
        </div>)}
    </div>
  );
}
