import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { remainingApi, errText, Finding } from "../remainingApi";

const Verdict = ({ v }: { v: string }) => <span className={"badge " + v} data-testid="verdict">{v}</span>;
const Findings = ({ fs }: { fs: Finding[] }) => (
  <ul className="rmn-findings" style={{ margin: "8px 0 0", paddingLeft: 18 }}>
    {fs.map((f, i) => (
      <li key={i}><span className={"badge " + f.status}>{f.status}</span> <code>{f.code}</code> <span className="muted">{f.rule_id}</span><div>{f.message}</div>{f.hint && <div className="muted">{f.hint}</div>}</li>
    ))}
  </ul>
);
const num = (s: string) => (s.trim() === "" ? undefined : Number(s));

/** Rule-checked kinematic and mesh tools (rules in remaining.yaml, all PLACEHOLDER). None of them changes geometry, a design or a rule. */
export default function Remaining() {
  const sum = useQuery({ queryKey: ["rmn-summary"], queryFn: remainingApi.summary });
  const d = sum.data;
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Checks</div><h1>Linkage, hinge and mesh checks</h1>
        <p>Servo linkage kinematics, living hinges, the sliver guard for uploaded meshes and snapshot parity. These are rule checks: <b>not structural analysis and not airworthiness</b>. Rule values are placeholders until engineers release real ones.</p></div></div>
      {sum.error && <div className="alert bad" role="alert">{errText(sum.error)}</div>}
      {d && !d.available && <div className="alert bad" role="alert">{d.error ? `${d.error.code}: ${d.error.message} ${d.error.hint}` : "remaining.yaml is not loaded"}</div>}
      {d?.available && (
        <>
          {d.placeholder && <div className="alert warn">All values in remaining.yaml are placeholders.</div>}
          <Linkage defaults={d.rules!.linkage_defaults} />
          <Hinge defaults={d.rules!.living_hinge_defaults} />
          <Mesh />
          <Parity note={d.interpretation.snapshot_parity} />
        </>
      )}
    </>
  );
}

function Linkage({ defaults }: { defaults: { servo_arm_length_mm: number; max_pushrod_angle_deg: number; servo_max_rotation_deg: number } }) {
  const [horn, setHorn] = useState("15"), [dist, setDist] = useState("60"), [arm, setArm] = useState(String(defaults.servo_arm_length_mm)), [defl, setDefl] = useState("25");
  const m = useMutation({ mutationFn: () => remainingApi.linkage({ horn_radius_mm: num(horn), servo_distance_mm: num(dist), arm_length_mm: num(arm), deflection_deg: num(defl) }) });
  const r = m.data;
  return (
    <section className="card" aria-labelledby="rmn-l" data-testid="card-linkage">
      <h2 id="rmn-l">Servo linkage</h2>
      <p className="muted">Servo arm length, throw and pushrod angle for a servo in front of the hinge line (RMN-LNK-001). Allowed pushrod angle {defaults.max_pushrod_angle_deg} deg, servo travel +/-{defaults.servo_max_rotation_deg} deg.</p>
      <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <label>Horn hole from hinge (mm)<input aria-label="Horn radius" type="number" value={horn} onChange={(e) => setHorn(e.target.value)} style={{ width: 110 }} /></label>
        <label>Servo shaft forward (mm)<input aria-label="Servo distance" type="number" value={dist} onChange={(e) => setDist(e.target.value)} style={{ width: 110 }} /></label>
        <label>Servo arm (mm)<input aria-label="Arm length" type="number" value={arm} onChange={(e) => setArm(e.target.value)} style={{ width: 110 }} /></label>
        <label>Deflection (deg)<input aria-label="Deflection" type="number" value={defl} onChange={(e) => setDefl(e.target.value)} style={{ width: 110 }} /></label>
        <button className="primary" onClick={() => m.mutate()} disabled={m.isPending}>Check linkage</button>
      </div>
      {m.error && <div className="alert bad" role="alert">{errText(m.error)}</div>}
      {r && (
        <div data-testid="linkage-result">
          <p><Verdict v={r.verdict} /> rod length <b>{r.result.rod_length_mm} mm</b>, lever ratio {r.result.lever_ratio}, largest servo angle {r.result.max_servo_deg} deg, largest pushrod angle {r.result.max_horn_angle_deg} deg.
            Reachable deflection +{r.result.achievable_deflection_deg.plus} / -{r.result.achievable_deflection_deg.minus} deg.</p>
          <Findings fs={r.findings} />
          {r.arm_options && r.arm_options.length > 0 && (
            <table style={{ marginTop: 8 }}><thead><tr><th>Arm (mm)</th><th>Verdict</th><th>Servo angle (deg)</th><th>Pushrod angle (deg)</th><th>Codes</th></tr></thead>
              <tbody>{r.arm_options.map((o) => <tr key={o.arm_length_mm}><td className="num">{o.arm_length_mm}</td><td><Verdict v={o.status} /></td><td className="num">{o.max_servo_deg ?? "bind"}</td><td className="num">{o.max_pushrod_angle_deg ?? "bind"}</td><td>{o.codes.join(", ")}</td></tr>)}</tbody></table>)}
        </div>)}
    </section>
  );
}

function Hinge({ defaults }: { defaults: { hinge_thickness_mm: number; flex_length_mm: number; max_deflection_deg: number; materials: { material: string; process: string; allowable_strain_pct: number }[] } }) {
  const [mat, setMat] = useState(`${defaults.materials[0].material}|${defaults.materials[0].process}`);
  const [t, setT] = useState(String(defaults.hinge_thickness_mm)), [L, setL] = useState(String(defaults.flex_length_mm)), [th, setTh] = useState(String(defaults.max_deflection_deg));
  const m = useMutation({ mutationFn: () => { const [material, process] = mat.split("|"); return remainingApi.hinge({ material, process, thickness_mm: num(t), flex_length_mm: num(L), deflection_deg: num(th), printed_flat: process === "print" ? true : undefined }); } });
  const r = m.data;
  return (
    <section className="card" aria-labelledby="rmn-h" data-testid="card-hinge">
      <h2 id="rmn-h">Living hinge</h2>
      <p className="muted">Strain in a thin web hinge, strain = thickness x angle / (2 x flex length), against a per-material allowable (RMN-LHG-001, placeholder). A printable bend-test coupon is generated from the same values.</p>
      <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <label>Material<select aria-label="Hinge material" value={mat} onChange={(e) => setMat(e.target.value)}>{defaults.materials.map((x) => <option key={x.material + x.process} value={`${x.material}|${x.process}`}>{x.material} ({x.process}, {x.allowable_strain_pct} %)</option>)}</select></label>
        <label>Web thickness (mm)<input aria-label="Web thickness" type="number" step="0.1" value={t} onChange={(e) => setT(e.target.value)} style={{ width: 100 }} /></label>
        <label>Flex length (mm)<input aria-label="Flex length" type="number" step="0.5" value={L} onChange={(e) => setL(e.target.value)} style={{ width: 100 }} /></label>
        <label>Deflection (deg)<input aria-label="Hinge deflection" type="number" value={th} onChange={(e) => setTh(e.target.value)} style={{ width: 100 }} /></label>
        <button className="primary" onClick={() => m.mutate()} disabled={m.isPending}>Check hinge</button>
        <a className="chip accent" href={remainingApi.coupon("step")}>Coupon STEP</a><a className="chip accent" href={remainingApi.coupon("stl")}>Coupon STL</a>
      </div>
      {m.error && <div className="alert bad" role="alert">{errText(m.error)}</div>}
      {r && (
        <div data-testid="hinge-result">
          <p><Verdict v={r.verdict} /> strain <b>{r.strain_pct} %</b> of {r.allowable_strain_pct} % allowed ({Math.round(r.utilisation_ratio * 100)} % used); at this thickness the hinge tolerates {r.max_deflection_deg} deg, or needs a flex length of at least {r.min_flex_length_mm} mm.</p>
          <Findings fs={r.findings} />
        </div>)}
    </section>
  );
}

function Mesh() {
  const [uid, setUid] = useState("");
  const g = useMutation({ mutationFn: (fresh: boolean) => remainingApi.meshGuard(Number(uid), fresh) });
  const p = useMutation({ mutationFn: () => remainingApi.repairPreview(Number(uid)) });
  const [who, setWho] = useState("");
  const fix = useMutation({ mutationFn: () => remainingApi.repair(Number(uid), who.trim()) });
  const r = g.data;
  return (
    <section className="card" aria-labelledby="rmn-m" data-testid="card-mesh">
      <h2 id="rmn-m">Mesh sliver guard</h2>
      <p className="muted">Uploaded STL / OBJ wings are checked at upload for sliver and zero-area triangles and near-zero thickness (RMN-MSH-001). Nothing is repaired automatically. The preview shows what a repair would do; after you confirm, the repair makes a NEW upload (your original file is never changed) and only removes zero-area and tiny-edge triangles.</p>
      <div className="row" style={{ gap: 12, alignItems: "end", flexWrap: "wrap" }}>
        <label>Upload number<input aria-label="Upload number" type="number" min={1} value={uid} onChange={(e) => setUid(e.target.value)} style={{ width: 110 }} /></label>
        <button className="primary" disabled={!uid || g.isPending} onClick={() => g.mutate(true)}>Check mesh</button>
        <button disabled={!uid || p.isPending} onClick={() => p.mutate()}>Repair preview</button>
      </div>
      {g.error && <div className="alert bad" role="alert">{errText(g.error)}</div>}
      {fix.error && <div className="alert bad" role="alert" data-testid="repair-error">{errText(fix.error)}</div>}
      {p.error && <div className="alert bad" role="alert">{errText(p.error)}</div>}
      {r && (
        <div data-testid="mesh-result">
          <p><Verdict v={r.verdict} /> {r.triangles} triangles, {r.counts.flagged_total} flagged ({r.flagged_pct} %), {r.counts.thin_wall_sampled_faces} of {r.counts.thin_wall_samples} sampled faces thin.</p>
          <Findings fs={r.findings} />
          {r.locations.length > 0 && <ul>{r.locations.map((l, i) => <li key={i}><b>{l.category}</b> x{l.count}: {l.hint}</li>)}</ul>}
        </div>)}
      {r?.repair && <div className="alert" data-testid="repair-record">This upload is a repaired copy of upload {r.repair.repaired_from_upload} ({r.repair.repaired_from_filename}): {r.repair.removed_triangles} triangle(s) removed, confirmed by {r.repair.confirmed_by}.</div>}
      {p.data && (p.data as any).would_remove_triangles > 0 && !fix.data && (
        <div className="row" style={{ gap: 12, alignItems: "end", flexWrap: "wrap", marginTop: 8 }} data-testid="repair-confirm">
          <label>Who confirms the repair<input aria-label="Who confirms the repair" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: 200 }} /></label>
          <button disabled={!who.trim() || fix.isPending} onClick={() => fix.mutate()}>Make a repaired copy</button>
          <span className="muted">Your original upload stays as it is.</span>
        </div>)}
      {fix.data && <div className="alert ok" data-testid="repair-done">Repaired copy made: upload {fix.data.new_upload_id} ({fix.data.filename}), {fix.data.removed_triangles} triangle(s) removed. Original upload {uid} is unchanged. <a href={`/uploads/${fix.data.new_upload_id}/confirm`}>Open the repaired copy</a></div>}
      {p.data && <div className="alert" data-testid="repair-preview">Preview, not applied (applied = {String(p.data.applied)}): {String((p.data as any).would_remove_triangles)} triangle(s) would be removed. {String((p.data as any).note)}</div>}
    </section>
  );
}

function Parity({ note }: { note: string }) {
  const q = useQuery({ queryKey: ["rmn-parity"], queryFn: remainingApi.parityAll });
  const r = q.data;
  return (
    <section className="card" aria-labelledby="rmn-p" data-testid="card-parity">
      <h2 id="rmn-p">Snapshot parity</h2>
      <p className="muted">{note}</p>
      {q.error && <div className="alert bad" role="alert">{errText(q.error)}</div>}
      {r && (
        <>
          <p><Verdict v={r.verdict} /> active rule set <code>{r.active_ruleset_id.slice(0, 12)}</code>, {r.rulesets.length} rule set(s) recorded by designs.</p>
          {r.rulesets.length === 0 && <p className="muted">No designs yet.</p>}
          {r.rulesets.map((x) => (
            <div key={x.ruleset_id} style={{ marginBottom: 8 }}><Verdict v={x.verdict} /> <code>{x.ruleset_id.slice(0, 12)}</code> designs {x.design_ids?.join(", ")} ({x.changes_total} change(s) against the active set)<Findings fs={x.findings} /></div>))}
        </>)}
    </section>
  );
}
