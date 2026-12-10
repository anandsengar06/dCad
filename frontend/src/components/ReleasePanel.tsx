import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { authApi, fmtTime, STATE_CHIP, useMe, type Action, type Blocker, type ReleaseStatus } from "../auth";
import HelpLink from "./HelpLink";

const FLOW = ["DRAFT", "READY", "IN_REVIEW", "APPROVED", "RELEASED"];
const KIND: Record<string, string> = { fail_findings: "FAIL findings", stale_rules: "Rules changed since generation", placeholder_rules: "Placeholder rule values",
  missing_reviews: "Review", missing_approvals: "Release approval", not_generated: "Generated design" };
const VERB: Record<string, string> = { submit: "submitted for review", review: "reviewed", waiver: "waived", approve: "approved the release", release: "released",
  recall: "recalled the submission", withdraw: "withdrew", supersede: "superseded" };
// Reasons that mean "this is not your step" (hide the button) rather than "your step, but blocked" (show it disabled with the reason).
const HIDE = /^(PERMISSION_DENIED|AUTH_REQUIRED|RELEASE_WRONG_STATE|RECALL_NOT_ALLOWED|RELEASE_POLICY_NOT_ONE_PERSON)/;
const NAME_KEY = "dronecad.rv.name";            // the same optional name as the Rule values page
const loadName = () => { try { return localStorage.getItem(NAME_KEY) ?? ""; } catch { return ""; } };
const saveName = (n: string) => { try { localStorage.setItem(NAME_KEY, n); } catch { /* storage blocked: just not remembered */ } };
const visible = (a: Action) => a.allowed || !HIDE.test(a.reason);

interface Dlg { title: string; label: string; min: number; confirm: string; step: "submit" | "recall" | "review" | "waivers" | "approve" | "withdraw"; extra?: Record<string, unknown>; field: "comment" | "reason"; optional?: boolean; text: string }

function Dialog({ dlg, onClose, onSubmit, busy, error }: { dlg: Dlg; onClose: () => void; onSubmit: (t: string) => void; busy: boolean; error: string }) {
  const [t, setT] = useState("");
  const ok = dlg.optional || t.trim().length >= dlg.min;
  return (
    <div className="modal-back" role="dialog" aria-modal="true" aria-label={dlg.title} onClick={onClose}>
      <div className="card modal" onClick={(e) => e.stopPropagation()}>
        <h2>{dlg.title}</h2>
        <p className="muted" style={{ marginTop: 0 }}>{dlg.text}</p>
        <label className="field">{dlg.label}{!dlg.optional && <span className="muted"> (at least {dlg.min} characters, recorded with your name)</span>}
          <textarea autoFocus rows={4} value={t} onChange={(e) => setT(e.target.value)} aria-label={dlg.label} /></label>
        {error && <div className="alert bad" role="alert">{error}</div>}
        <div className="row between" style={{ marginTop: 12 }}>
          <button onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!ok || busy} onClick={() => onSubmit(t.trim())}>{dlg.confirm}</button>
        </div>
      </div>
    </div>
  );
}

function Btn({ a, label, onClick, primary }: { a: Action; label: string; onClick: () => void; primary?: boolean }) {
  if (!visible(a)) return null;
  return <button className={primary ? "primary" : ""} disabled={!a.allowed} title={a.allowed ? "" : a.reason} onClick={onClick}>{label}</button>;
}

/** One person: the waiver reason is typed next to the blocker and sent with the Release request (all or nothing). */
function BlockerRow({ b, canWaive, onWaive, inline }: { b: Blocker; canWaive: Action; onWaive: () => void;
  inline?: { min: number; value: string; set: (v: string) => void } }) {
  const ok = b.waived;
  return (
    <div className="blocker">
      <span className={"chip " + (ok ? "ok" : b.kind.startsWith("missing") ? "" : "bad")}>{ok ? "waived" : b.kind.startsWith("missing") ? "pending" : "blocking"}</span>
      <div style={{ flex: 1 }}>
        <b>{KIND[b.kind] ?? b.kind}</b> <span className="muted">- {b.message}</span>
        {ok && b.waiver && <div className="muted">Waived by <b>{b.waiver.actor}</b>, {fmtTime(b.waiver.at)}: "{b.waiver.comment}"</div>}
        {!ok && <div className="muted" style={{ fontSize: 12 }}>{b.hint}</div>}
        {!ok && b.kind === "placeholder_rules" && <Link to="/rule-values" className="btn sm" style={{ marginTop: 6 }} data-testid="blocker-rule-values">Fill in real rule values</Link>}
        {b.kind === "fail_findings" && b.items.length > 0 && <ul className="muted" style={{ margin: "4px 0 0", fontSize: 12 }}>
          {b.items.slice(0, 5).map((f, i) => <li key={i}><code>{f.rule_id ?? f.check}</code> {f.part_no ?? ""} {f.message}</li>)}
          {b.items.length > 5 && <li>... {b.items.length - 5} more</li>}</ul>}
        {!ok && b.waivable && inline && <label className="field" style={{ marginTop: 6 }}>Waive it: reason (at least {inline.min} characters, kept on the release record)
          <textarea rows={2} value={inline.value} onChange={(e) => inline.set(e.target.value)} data-testid={`waive-${b.kind}`} aria-label={`Reason to waive ${KIND[b.kind] ?? b.kind}`} /></label>}
      </div>
      {!ok && b.waivable && !inline && visible(canWaive) && <button className="sm" disabled={!canWaive.allowed} title={canWaive.allowed ? "" : canWaive.reason} onClick={onWaive}>Waive...</button>}
    </div>
  );
}

export default function ReleasePanel({ did, exportUrl }: { did: number; exportUrl: string }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const { data: me } = useMe();
  const { data: st, error } = useQuery({ queryKey: ["release", did], queryFn: () => authApi.release(did) });
  const [dlg, setDlg] = useState<Dlg | null>(null);
  const [why, setWhy] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [name, setName] = useState(loadName);
  const done = (r: ReleaseStatus) => { qc.setQueryData(["release", did], r); qc.invalidateQueries({ queryKey: ["design", did] }); qc.invalidateQueries({ queryKey: ["inbox"] }); setDlg(null); };
  const step = useMutation({ mutationFn: ({ s, body }: { s: Dlg["step"] | "release" | "now"; body?: unknown }) => authApi.releaseStep(did, s, body), onSuccess: done });
  const nv = useMutation({ mutationFn: () => authApi.newVersion(did), onSuccess: (r) => nav(`/designs/${r.id}`) });
  if (error) return <div className="alert bad">{(error as Error).message}</div>;
  if (!st) return null;
  const A = st.actions;
  const ended = st.state === "SUPERSEDED" || st.state === "WITHDRAWN";
  const flow = ended ? [...FLOW, st.state] : FLOW;
  const open = (d: Omit<Dlg, "text"> & { text?: string }) => { step.reset(); setDlg({ text: "", ...d } as Dlg); };
  const pol = st.policy;
  const realBlockers = st.blockers.filter((b) => !b.kind.startsWith("missing"));
  const inRound = st.state === "IN_REVIEW" || st.state === "APPROVED" || !!st.release_record;
  // shipped policy REL-SOD-001: one person releases in one step; a company policy asking for other people keeps the steps
  const onePerson = pol.required_reviews_count === 0 && pol.required_approvals_count === 1 && pol.author_may_approve && pol.submitter_may_approve;
  const canNow = onePerson && visible(A.release_now) && !st.release_record;
  const toWaive = canNow ? realBlockers.filter((b) => !b.waived && b.waivable) : [];
  const missingWhy = toWaive.filter((b) => (why[b.kind] ?? "").trim().length < pol.min_waiver_reason_length_count);
  const releaseNow = () => { step.reset(); step.mutate({ s: "now", body: { comment: note.trim(), name: st.you.name_field ? name.trim() : "",
    waivers: toWaive.map((b) => ({ blocker: b.kind, reason: (why[b.kind] ?? "").trim() })) } }); };
  const flowShown = onePerson && !["IN_REVIEW", "APPROVED"].includes(st.state) ? flow.filter((s) => s !== "IN_REVIEW" && s !== "APPROVED") : flow;
  const curShown = flowShown.indexOf(st.state);

  return (
    <div className="card release" id="release" aria-label="Release panel">
      <HelpLink to="release" label="Release sign-off" />
      {(st as any).demo && <div className="alert warn" role="status" data-testid="demo-release-disabled"><b>Demo project: cannot be released.</b> Every release action is disabled and the server refuses it (DEMO_PROJECT_NOT_RELEASABLE).</div>}
      <div className="row between">
        <div><div className="eyebrow">Release sign-off</div>
          <h2 style={{ margin: "2px 0 0" }}>Design v{st.number} <span className={"chip " + (STATE_CHIP[st.state] ?? "")}>{st.state.replace("_", " ")}</span>
            {st.round > 0 && <span className="chip" style={{ marginLeft: 6 }}>round {st.round}</span>}{(st as any).demo && <span className="chip warn demo-badge" style={{ marginLeft: 6 }}>DEMO</span>}</h2></div>
        <div className="muted" style={{ fontSize: 12, textAlign: "right" }} data-testid="release-policy">Policy <code>{pol.rule_id}</code>: {onePerson ? "one person may release their own design; the checks below still block." : <>{pol.required_reviews_count} review, {pol.required_approvals_count} approval;
          author {pol.author_may_approve ? "may" : "may not"} approve, submitter {pol.submitter_may_approve ? "may" : "may not"} approve.</>}</div>
      </div>

      <ol className="stateline" aria-label="State timeline">
        {flowShown.map((s, i) => <li key={s} className={i < curShown ? "done" : i === curShown ? "now" : ""}><span className="dot" />{s.replace("_", " ")}</li>)}
      </ol>

      <div className="grid2" style={{ gap: 18 }}>
        <div>
          <h3>{st.release_record ? "Checks at release (from the release record)" : "Checks before release"}</h3>
          {st.blockers.length === 0 && <div className="alert ok">Nothing blocks {st.state === "RELEASED" ? "this release" : "the next step"}.</div>}
          {(inRound ? st.blockers : realBlockers).map((b) => (
            <BlockerRow key={b.kind} b={b} canWaive={A.waive}
              inline={canNow ? { min: pol.min_waiver_reason_length_count, value: why[b.kind] ?? "", set: (v) => setWhy((o) => ({ ...o, [b.kind]: v })) } : undefined} onWaive={() => open({ title: `Waive: ${KIND[b.kind] ?? b.kind}`, label: "Reason for the waiver",
              min: pol.min_waiver_reason_length_count, confirm: "Record waiver", step: "waivers", extra: { blocker: b.kind }, field: "reason",
              text: `${b.message} The waiver is listed on the release record with your name and reason. It only covers the current state: if the findings or rules change, it no longer applies.` })} />))}
          {!onePerson && !inRound && realBlockers.length > 0 && st.state === "READY" && <p className="muted" style={{ fontSize: 12 }}>You can still submit: reviewers see these checks, and an approver decides on waivers.</p>}
          {st.notes.map((n, i) => <div key={i} className="muted" style={{ fontSize: 12 }}>{n}</div>)}
        </div>
        <div>
          <h3>{onePerson ? "Release" : "Sign-off"}</h3>
          <div className="spec tight">
            <div><span className="k">Author</span><span className="v">{st.author || "-"}</span></div>
            <div><span className="k">Submitted</span><span className="v">{st.submitted_by ? `${st.submitted_by}, ${fmtTime(st.submitted_at)}` : "-"}</span></div>
            {!onePerson && <div><span className="k">Reviews</span><span className="v">{st.reviews.length ? st.reviews.map((r) => `${r.actor} (${r.decision})`).join(", ") : "-"}</span></div>}
            <div><span className="k">Approvals</span><span className="v">{st.approvals.length ? st.approvals.map((r) => r.actor).join(", ") : "-"}</span></div>
            {st.release_record && <div><span className="k">Released</span><span className="v">{st.release_record.released_by.display_name}, {fmtTime(st.release_record.released_at)}</span></div>}
          </div>
          {canNow && <div className="rel-now" data-testid="release-now">
            {st.you.name_field ? <label className="field">Your name (optional, recorded with the release)
                <input value={name} maxLength={100} autoComplete="name" placeholder={st.you.recorded_as} onChange={(e) => { setName(e.target.value); saveName(e.target.value); }} data-testid="release-name" /></label>
              : <p className="muted" style={{ margin: "10px 0 0" }}>Recorded as <b>{st.you.recorded_as}</b>.</p>}
            <label className="field">Note (optional, kept on the release record)<input value={note} onChange={(e) => setNote(e.target.value)} data-testid="release-note" /></label>
            <div className="row" style={{ marginTop: 10 }}>
              <button className="primary" data-testid="release-now-btn" disabled={!A.release_now.allowed || missingWhy.length > 0 || step.isPending} title={A.release_now.allowed ? "" : A.release_now.reason} onClick={releaseNow}>
                {step.isPending ? "Releasing..." : "Release"}</button>
              {missingWhy.length > 0 && A.release_now.allowed && <span className="muted" data-testid="release-needs-waiver">Fix or waive first: {missingWhy.map((b) => KIND[b.kind] ?? b.kind).join(", ")} (type the reason next to it).</span>}
            </div>
            <p className="muted" style={{ fontSize: 12 }}>Release checks everything again, records your waivers, freezes this version and writes the release record. Nothing changes if a check fails.</p>
          </div>}
          <div className="row" style={{ marginTop: 14 }}>
            {!onePerson && <>
            <Btn a={A.submit} label="Submit for review" primary onClick={() => open({ title: "Submit for review", label: "Note for the reviewers", min: 0, optional: true, confirm: "Submit", step: "submit", field: "comment",
              text: "Point masses are frozen while the version is in review. Reviewers and approvers are notified through the Approvals inbox." })} />
            <Btn a={A.review} label="Review: approve" primary onClick={() => open({ title: "Approve in review", label: "Review comment", min: pol.min_comment_length_count, confirm: "Approve review", step: "review", extra: { decision: "approve" }, field: "comment",
              text: "Say what you checked (BOM, findings, plates, balance...)." })} />
            <Btn a={A.review} label="Reject" onClick={() => open({ title: "Reject and return to the designer", label: "What must change", min: pol.min_comment_length_count, confirm: "Reject", step: "review", extra: { decision: "reject" }, field: "comment",
              text: "The version goes back to READY; the designer fixes it in a new version or resubmits." })} />
            <Btn a={A.approve} label="Approve release" primary onClick={() => open({ title: "Approve the release", label: "Comment", min: 0, optional: true, confirm: "Approve", step: "approve", field: "comment",
              text: "After approval the version is frozen: point masses, components and control surfaces can no longer change." })} />
            <Btn a={A.release} label="Release" primary onClick={() => { step.reset(); step.mutate({ s: "release" }); }} /></>}
            <Btn a={A.recall} label="Recall" onClick={() => open({ title: "Recall the submission", label: "Reason", min: 0, optional: true, confirm: "Recall", step: "recall", field: "reason",
              text: "The version returns to READY; reviews and approvals of this round no longer count." })} />
            <Btn a={A.withdraw} label="Withdraw release" onClick={() => open({ title: "Withdraw the release", label: "Reason", min: pol.min_comment_length_count, confirm: "Withdraw", step: "withdraw", field: "reason",
              text: "The version is marked WITHDRAWN everywhere; its release record and files stay for traceability." })} />
            {st.frozen && visible(A.new_version) && <button disabled={!A.new_version.allowed || nv.isPending} title={A.new_version.reason} onClick={() => nv.mutate()}>Create new version</button>}
          </div>
          {Object.entries(A).filter(([k, a]) => !a.allowed && visible(a) && k !== "new_version" && k !== "waive" && (onePerson ? k === "release_now" : k !== "release_now")).slice(0, 1).map(([k, a]) =>
            <div key={k} className="muted" style={{ fontSize: 12, marginTop: 8 }}><b>Why a button is disabled:</b> {a.reason}</div>)}
          {me?.mode === "local" && !A.approve.allowed && /SEPARATION_OF_DUTIES/.test(A.approve.reason) &&
            <div className="alert" style={{ marginTop: 10 }}>A second person must approve. Add them on the <a href="/users">Users</a> page, then use <b>Sign in as another person</b> in the user menu.</div>}
          {step.error && !dlg && <div className="alert bad" role="alert">{(step.error as Error).message}</div>}
          {nv.error && <div className="alert bad" role="alert">{(nv.error as Error).message}</div>}
        </div>
      </div>

      {st.release_record && (
        <div className="alert ok" style={{ marginTop: 14 }}>
          <b>Release record</b> - sha256 <code>{st.release_record.record_sha256.slice(0, 16)}...</code>, package zip <code>{st.release_record.zip_sha256.slice(0, 16)}...</code>
          <div className="row" style={{ marginTop: 8 }}>
            <a className="btn sm primary" href={exportUrl}>Download released package (.zip)</a>
            <a className="btn sm" href={authApi.recordMdUrl(did)}>Release record (.md)</a></div>
        </div>)}

      {st.timeline.length > 0 && (
        <details style={{ marginTop: 14 }} open={st.timeline.length <= 6}>
          <summary className="eyebrow" style={{ cursor: "pointer" }}>History ({st.timeline.length})</summary>
          <table className="log" style={{ marginTop: 6 }}><tbody>{[...st.timeline].reverse().map((e) => (
            <tr key={e.id}><td>{fmtTime(e.at)}</td><td><b>{e.actor}</b> {VERB[e.kind] ?? e.kind}{e.decision ? `: ${e.decision}` : ""}{e.data?.blocker ? ` ${KIND[e.data.blocker] ?? e.data.blocker}` : ""}
              {e.comment && <div className="muted" style={{ textTransform: "none" }}>"{e.comment}"</div>}</td><td>{e.from_state} -&gt; {e.to_state}</td></tr>))}</tbody></table>
        </details>)}
      <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>{st.warning}</p>
      {dlg && <Dialog dlg={dlg} busy={step.isPending} error={step.error ? (step.error as Error).message : ""} onClose={() => setDlg(null)}
        onSubmit={(t) => step.mutate({ s: dlg.step, body: { ...(dlg.extra ?? {}), [dlg.field]: t } })} />}
    </div>
  );
}
