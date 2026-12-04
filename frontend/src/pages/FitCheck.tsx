// Fit-check record: print record, PASS / FAIL per item with measured value and attachment, approver waivers, the gate state the later EPP step will read.
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { can, fmtTime, useMe } from "../auth";
import { FitItemState, SetBrief, bayGenApi, errText } from "../bayGenApi";
import HelpLink from "../components/HelpLink";
import "../components/bay.css";

export const gateChip = (g: string) => (g === "PASSED" ? "ok" : g === "WAIVED" ? "warn" : g === "BLOCKED_FAILED" ? "bad" : "");
const itemChip = (s: string) => (s === "passed" ? "ok" : s === "waived" ? "warn" : s === "failed" ? "bad" : "");

function SetList() {
  const q = useQuery({ queryKey: ["baysets-all"], queryFn: bayGenApi.all });
  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between" }}><h2 style={{ margin: 0 }}>Fit-check records</h2><HelpLink to="bay-canopy-fitcheck" label="Fit-check" /></div>
      <p className="muted">Every generated bay set with its fit-check gate. Generate a set on the Bay page (pick a design). The EPP step is not built; the gate below is what it will read.</p>
      {q.error && <div className="alert bad" role="alert">{errText(q.error)}</div>}
      <div className="bay-scroll"><table className="bay-t" data-testid="fit-list"><thead><tr><th>Set</th><th>Design</th><th>Item</th><th>Printer</th><th>By</th><th>Gate</th><th>EPP step</th><th></th></tr></thead><tbody>
        {(q.data?.sets ?? []).map((s: SetBrief) => <tr key={s.id}><td>{String(s.id).padStart(3, "0")}</td><td><Link to={`/bay/design/${s.design_id}`}>design {s.design_id}</Link></td><td>{s.item}</td><td>{s.printer_id} / {s.material_id}</td><td>{s.created_by}</td>
          <td>{s.gate ? <span className={"chip " + gateChip(s.gate.gate)}>{s.gate.gate}</span> : "-"}</td><td>{s.gate ? (s.gate.epp_step_allowed ? "would be allowed" : "blocked") : "-"}</td><td><Link to={`/fit-check/${s.id}`}>Open</Link></td></tr>)}</tbody></table></div>
      {q.data && q.data.sets.length === 0 && <p className="muted">No bay sets yet.</p>}
    </div>
  );
}

function Detail({ sid }: { sid: number }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["fit", sid], queryFn: () => bayGenApi.fit(sid) });
  const set = useQuery({ queryKey: ["baygen-set", sid], queryFn: () => bayGenApi.get(sid) });
  const [who, setWho] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [item, setItem] = useState("");
  const [status, setStatus] = useState("PASS");
  const [val, setVal] = useState("");
  const [unit, setUnit] = useState("mm");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [printedBy, setPrintedBy] = useState("");
  useEffect(() => { if (!who && me?.user && me.user.source !== "anonymous") setWho(me.user.display_name || me.user.username); }, [me, who]);
  const mayWaive = !me || can(me, "approve_release");
  const done = () => { qc.invalidateQueries({ queryKey: ["fit", sid] }); qc.invalidateQueries({ queryKey: ["baysets-all"] }); };
  const fail = (e: unknown) => { setErr(errText(e)); setMsg(""); };
  const ok = (m: string) => { setMsg(m); setErr(""); done(); };
  const printed = useMutation({ mutationFn: () => bayGenApi.printed(sid, { printed_by: printedBy, created_by: who }), onSuccess: () => ok("Print recorded."), onError: fail });
  const result = useMutation({
    mutationFn: async () => {
      let attachment_id: number | undefined;
      if (file) attachment_id = (await bayGenApi.attach(sid, file, who)).id;
      return bayGenApi.result(sid, { item, status, note, created_by: who, ...(val.trim() ? { measured_value: Number(val), unit } : {}), ...(attachment_id ? { attachment_id } : {}) });
    },
    onSuccess: () => { ok(`${status} recorded for ${item}.`); setNote(""); setVal(""); setFile(null); }, onError: fail,
  });
  const waive = useMutation({ mutationFn: () => bayGenApi.waive(sid, { item, reason, created_by: who }), onSuccess: () => { ok(`Waiver recorded for ${item}.`); setReason(""); }, onError: fail });
  if (q.error) return <div className="alert bad" role="alert">{errText(q.error)}</div>;
  if (!q.data) return <p className="muted">Loading...</p>;
  const st = q.data.state;
  const sel: FitItemState | undefined = st.items.find((i) => i.id === item);
  return (
    <div data-testid="fit-detail">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>Fit-check record - set {String(sid).padStart(3, "0")}</h2>
        <span className="row" style={{ gap: 10 }}><Link to="/fit-check">All sets</Link><Link to={`/bay/design/${q.data.design_id}`}>Bay page of the design</Link><HelpLink to="bay-canopy-fitcheck" label="Fit-check" /></span>
      </div>
      <div className="bay-verdict" style={{ marginTop: 10 }}>
        <span className={"chip big " + gateChip(st.gate)} data-testid="fit-gate">{st.gate}</span><span className="chip">record status {st.record_status}</span>
        <span className="chip">EPP step: {st.epp_step_allowed ? "would be allowed" : "blocked"} (not built yet)</span>
        <span className="muted" style={{ fontSize: 12 }}>{st.rule_ids.join(", ")}</span>
      </div>
      {st.reasons.map((r) => <div key={r} className="muted" style={{ fontSize: 13 }}>{r}</div>)}
      <p className="muted" style={{ fontSize: 12 }}>{q.data.disclaimer}</p>
      {set.data && <p><a className="btn" href={bayGenApi.downloadUrl(sid)}>Download the print set (zip)</a> {set.data.summary.info?.fitcheck?.time_estimate && <span className="muted">Fit-check print time about {set.data.summary.info.fitcheck.time_estimate.hours} h (estimate).</span>}</p>}
      {err && <div className="alert bad" role="alert" data-testid="fit-error">{err}</div>}{msg && <div className="alert ok" role="status">{msg}</div>}

      <div className="bay-grid">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Who is recording</h3>
          <label className="field">Your name<input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Recorded by" /></label>
          <h3>1. Print record</h3>
          {st.header ? <p data-testid="fit-header">Printed by <b>{st.header.detail.printed_by}</b> on {st.header.detail.printer_id} / {st.header.detail.material_id}, recorded {fmtTime(st.header.at)} by {st.header.actor}. {Object.keys(st.header.detail.part_hashes || {}).length} part hashes stored.</p> :
            <p className="muted">Not recorded yet. Missing: {st.missing_fields?.join(", ") || "print record"}.</p>}
          <label className="field">Printed by<input value={printedBy} onChange={(e) => setPrintedBy(e.target.value)} aria-label="Printed by" /></label>
          <button className="btn" onClick={() => printed.mutate()} disabled={printed.isPending || !printedBy.trim() || !who.trim()}>Record the print</button>
          <h3>2. Result of one item</h3>
          <div className="bay-form">
            <label className="field wide">Item<select value={item} onChange={(e) => setItem(e.target.value)} aria-label="Checklist item"><option value="">choose...</option>{st.items.map((i) => <option key={i.id} value={i.id}>{i.id}{i.mandatory ? " (mandatory)" : ""} - {i.status}</option>)}</select></label>
            {sel && <div className="wide muted" style={{ fontSize: 12 }}>{sel.label}. {sel.how}{!sel.testable && <b> NOT TESTABLE: {sel.blocked_reason}</b>}{sel.expected?.min != null && ` Expected at least ${sel.expected.min} ${sel.expected.unit ?? ""}.`}</div>}
            <label className="field">Result<select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Result"><option>PASS</option><option>FAIL</option></select></label>
            <label className="field">Measured value<input inputMode="decimal" value={val} onChange={(e) => setVal(e.target.value)} aria-label="Measured value" /></label>
            <label className="field">Unit<input value={unit} onChange={(e) => setUnit(e.target.value)} /></label>
            <label className="field wide">Note (required for FAIL)<input value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note" /></label>
            <label className="field wide">Photo or file (optional, png jpg webp pdf csv txt, 10 MB)<input type="file" accept="image/png,image/jpeg,image/webp,application/pdf,text/plain,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label="Attachment" /></label>
          </div>
          <button className="primary" onClick={() => result.mutate()} disabled={result.isPending || !item || !who.trim()} data-testid="fit-save">Record {status}</button>
          <h3>3. Waiver (approver)</h3>
          <p className="muted" style={{ fontSize: 12 }}>Waives the selected item without a PASS. Needs the approver role (FIT-REC-001; with authentication off every user may) and a reason of at least 20 characters. It is recorded, never hidden: the gate shows WAIVED.</p>
          <label className="field wide">Reason<input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Waiver reason" /></label>
          <button className="btn" onClick={() => waive.mutate()} disabled={!mayWaive || waive.isPending || !item || !who.trim()} title={mayWaive ? "" : "Your role may not waive"}>Record waiver</button>
        </div>
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Checklist</h3>
          <div className="bay-scroll"><table className="bay-t" data-testid="fit-items"><thead><tr><th>Item</th><th>Status</th><th className="num">Measured</th><th>By / when</th><th>Note</th></tr></thead><tbody>
            {st.items.map((i) => <tr key={i.id}><td title={i.how}>{i.id}{i.mandatory ? " *" : ""}</td><td><span className={"chip " + itemChip(i.status)}>{i.status}</span></td>
              <td className="num">{i.measured_value == null ? "-" : `${i.measured_value} ${i.unit ?? ""}`}</td><td>{i.by ? `${i.by}, ${fmtTime(i.at!)}` : "-"}</td>
              <td>{i.note}{i.attachment_id ? <> <a href={bayGenApi.attachmentUrl(sid, i.attachment_id)}>file</a></> : null}</td></tr>)}</tbody></table></div>
          <div className="muted" style={{ fontSize: 12 }}>* mandatory. The latest entry of an item counts; earlier entries stay in the history.</div>
          {q.data.gauges.length > 0 && <><h3>Gauges and parts to print</h3><ul>{q.data.gauges.map((g) => <li key={g.part_no}>{g.part_no}: {g.label} ({g.outline_mm[0]} x {g.outline_mm[1]} mm, height {g.height_mm} mm)</li>)}</ul></>}
          <h3>History (append-only)</h3>
          <div className="bay-scroll"><table className="bay-t" data-testid="fit-history"><thead><tr><th>#</th><th>When</th><th>Who</th><th>Kind</th><th>Item</th><th>Status</th><th>Note</th></tr></thead><tbody>
            {[...q.data.events].reverse().map((e) => <tr key={e.id}><td>{e.id}</td><td>{fmtTime(e.at)}</td><td>{e.actor}{e.actor_role ? ` (${e.actor_role})` : ""}</td><td>{e.kind}</td><td>{e.item ?? ""}</td><td>{e.status ?? ""}</td><td>{e.note}</td></tr>)}</tbody></table></div>
        </div>
      </div>
    </div>
  );
}

export default function FitCheck() {
  const { sid } = useParams();
  const nav = useNavigate();
  void nav;
  if (!sid || !Number.isFinite(Number(sid))) return <SetList />;
  return <Detail key={sid} sid={Number(sid)} />;
}
