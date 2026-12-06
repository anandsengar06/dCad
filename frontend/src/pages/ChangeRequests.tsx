// Change requests: list / create, pick two versions to compare, comparison tables, carry-over confirmation.
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useMe, can, fmtTime } from "../auth";
import { changeApi, ChangeRequest, Comparison, errText } from "../changeApi";
import ChangeCompare, { CarryList } from "../components/ChangeCompare";
import HelpLink from "../components/HelpLink";
import "../components/changereq.css";

const STATUS_CHIP: Record<string, string> = { open: "warn", in_review: "warn", accepted: "ok", rejected: "bad", closed: "" };

export default function ChangeRequests() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [sp, setSp] = useSearchParams();
  const pid = Number(sp.get("project")) || 0;
  const cid = Number(sp.get("cr")) || 0;
  const [who, setWho] = useState("");
  useEffect(() => { if (!who && me?.user && me.user.source !== "anonymous") setWho(me.user.display_name || me.user.username); }, [me, who]);
  const mayEdit = !me || can(me, "generate_design");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const fail = (e: unknown) => { setErr(errText(e)); setMsg(""); };
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const meta = useQuery({ queryKey: ["chg-meta"], queryFn: changeApi.meta, retry: false });
  const list = useQuery({ queryKey: ["chg", pid], queryFn: () => changeApi.list(pid), enabled: pid > 0 });
  const designs = useQuery({ queryKey: ["chg-designs", pid], queryFn: () => api.designs(pid), enabled: pid > 0 });
  const cr = useQuery({ queryKey: ["chg-one", cid], queryFn: () => changeApi.get(cid), enabled: cid > 0 });
  const select = (p: Record<string, string>) => { const n = new URLSearchParams(sp); Object.entries(p).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k))); setSp(n); setErr(""); setMsg(""); };

  // ---- create
  const [form, setForm] = useState({ title: "", reason: "", patch: "", base: "" });
  const create = useMutation({
    mutationFn: () => {
      const patch = form.patch.trim() ? (form.patch.trim().startsWith("{") ? JSON.parse(form.patch) : { description: form.patch.trim() }) : {};
      return changeApi.create(Number(form.base), { title: form.title, reason: form.reason, requested_by: who, patch });
    },
    onSuccess: (r) => { setForm({ title: "", reason: "", patch: "", base: "" }); qc.invalidateQueries({ queryKey: ["chg"] }); select({ cr: String(r.id) }); },
    onError: fail });

  // ---- compare (the comparison is live; the stored hash shows whether anything moved since)
  const [adHoc, setAdHoc] = useState<{ a: string; b: string }>({ a: "", b: "" });
  const [cmp, setCmp] = useState<Comparison | null>(null);
  const [stored, setStored] = useState<boolean | null>(null);
  useEffect(() => { setCmp(null); setStored(null); }, [cid, pid]);
  const run = useMutation({ mutationFn: () => changeApi.compareCr(cid, who), onSuccess: (r) => { setCmp(r.comparison); setStored(true); setMsg("Comparison stored on the request."); qc.invalidateQueries({ queryKey: ["chg-one", cid] }); qc.invalidateQueries({ queryKey: ["chg"] }); }, onError: fail });
  const view = useMutation({ mutationFn: () => changeApi.comparison(cid), onSuccess: (r) => { setCmp(r.comparison); setStored(r.matches_stored_sha); }, onError: fail });
  // deep link ?a=<design>&b=<design>: show that comparison straight away (the demo tour uses it)
  const [ab] = useState({ a: sp.get("a") || "", b: sp.get("b") || "" });
  useEffect(() => { if (ab.a && ab.b) { setAdHoc(ab); changeApi.compareDesigns(Number(ab.a), Number(ab.b)).then((r) => { setCmp(r); setStored(null); }).catch(fail); } }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const adhoc = useMutation({ mutationFn: () => changeApi.compareDesigns(Number(adHoc.a), Number(adHoc.b)), onSuccess: (r) => { setCmp(r); setStored(null); select({ cr: "" }); }, onError: fail });
  const setStatus = useMutation({ mutationFn: (status: string) => changeApi.patch(cid, { status, updated_by: who }), onSuccess: () => { qc.invalidateQueries({ queryKey: ["chg-one", cid] }); qc.invalidateQueries({ queryKey: ["chg"] }); }, onError: fail });
  const link = useMutation({ mutationFn: (id: number) => changeApi.patch(cid, { new_design_id: id, updated_by: who }), onSuccess: () => { qc.invalidateQueries({ queryKey: ["chg-one", cid] }); setCmp(null); }, onError: fail });
  const mk = useMutation({ mutationFn: () => changeApi.newVersion(cid, who), onSuccess: (r) => { setMsg(`Version ${r.design.number} created as a copy of the base version. Make the requested change on it with the usual tools, then compare.`); qc.invalidateQueries({ queryKey: ["chg-one", cid] }); qc.invalidateQueries({ queryKey: ["chg-designs"] }); }, onError: fail });
  const carry = useMutation({ mutationFn: (a: { items: { store: string; part_no: string }[]; note: string }) => changeApi.confirmCarry(cid, a.items, who, a.note),
    onSuccess: (r) => { setMsg(`Carried over ${r.applied.length} choice(s) to design ${r.new_design_id}; confirmed by ${r.confirmed_by}.`); view.mutate(); qc.invalidateQueries({ queryKey: ["chg-one", cid] }); }, onError: fail });

  const dl = (r: ChangeRequest | undefined) => r?.new_design_id ? (
    <span className="row" style={{ gap: 6, flexWrap: "wrap" }}>
      {(["md", "html", "xlsx", "csv"] as const).map((f) => <a key={f} className="btn sm" href={changeApi.reportUrl(r.id, f)} target={f === "html" ? "_blank" : undefined} rel="noreferrer">{f.toUpperCase()}</a>)}
    </span>) : null;
  const dname = (id: number | null | undefined) => { const d = (designs.data ?? []).find((x) => x.id === id); return d ? `v${d.number} (${d.state.toLowerCase().replace("_", " ")})` : id ? `design ${id}` : "-"; };
  const ready = useMemo(() => (designs.data ?? []).filter((d) => d.status === "READY"), [designs.data]);
  const c = cr.data;
  const frozenTarget = !!c?.new_design_id && ["APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"].includes((designs.data ?? []).find((d) => d.id === c.new_design_id)?.state ?? "");

  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Late changes</div><h1>Change requests</h1>
        <p>Record why a design version should change, compare version N with N+1, see which documents are out of date and which accepted choices can be carried over. A change request never releases anything and never alters a released version.</p><HelpLink to="change-requests" label="change requests" /></div></div>
      {err && <div className="alert bad" role="alert">{err}</div>}
      {msg && <div className="alert ok" role="status">{msg}</div>}
      {meta.error && <div className="alert bad">{errText(meta.error)}</div>}
      <div className="card">
        <label className="field" style={{ maxWidth: 360 }}>Project<select value={pid || ""} onChange={(e) => select({ project: e.target.value, cr: "" })}>
          <option value="">choose a project...</option>{(projects.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      </div>
      {pid > 0 && (
        <div className="cr-grid" style={{ marginTop: 16 }}>
          <div>
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Requests</h3>
              <div className="cr-list" role="list">
                {(list.data ?? []).map((r) => (
                  <button key={r.id} className={"cr-item" + (cid === r.id ? " on" : "")} onClick={() => select({ cr: String(r.id) })} role="listitem">
                    <b>#{r.id} {r.title}</b> <span className={"chip " + (STATUS_CHIP[r.status] ?? "")}>{r.status.replace("_", " ")}</span>
                    <div className="k">{r.requested_by} - {fmtTime(r.requested_at)}</div></button>))}
                {list.data && list.data.length === 0 && <p className="muted">No change request yet.</p>}
              </div>
            </div>
            <div className="card" style={{ marginTop: 12 }}>
              <h3 style={{ marginTop: 0 }}>New change request</h3>
              <form className="cr-form" onSubmit={(e) => { e.preventDefault(); setErr(""); try { create.mutate(); } catch (x) { fail(x); } }}>
                <label className="field wide">Version to change (base)<select value={form.base} onChange={(e) => setForm({ ...form, base: e.target.value })} required>
                  <option value="">choose...</option>{(designs.data ?? []).map((d) => <option key={d.id} value={d.id}>v{d.number} - {d.method.replace("_", " ")} - {d.state.toLowerCase().replace("_", " ")}</option>)}</select></label>
                <label className="field wide">Title<input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} maxLength={200} required /></label>
                <label className="field wide">Reason (at least {meta.data?.min_reason_chars ?? 10} characters)<textarea rows={3} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} required /></label>
                <label className="field wide">Requested change (free text, or JSON)<textarea rows={2} value={form.patch} onChange={(e) => setForm({ ...form, patch: e.target.value })} placeholder="battery 4S1500 -> 6S4P pack; payload up to 3 kg" /></label>
                <div className="row wide"><label className="field">Requested by<input value={who} onChange={(e) => setWho(e.target.value)} disabled={!!me?.user && me.user.source !== "anonymous"} /></label>
                  <button className="primary" disabled={!mayEdit || create.isPending}>File request</button></div>
              </form>
            </div>
            <div className="card" style={{ marginTop: 12 }}>
              <h3 style={{ marginTop: 0 }}>Compare any two versions</h3>
              <div className="cc-pick">
                {(["a", "b"] as const).map((k) => (
                  <label key={k} className="field">{k === "a" ? "Version N" : "Version N+1"}<select value={adHoc[k]} onChange={(e) => setAdHoc({ ...adHoc, [k]: e.target.value })}>
                    <option value="">choose...</option>{ready.map((d) => <option key={d.id} value={d.id}>v{d.number} ({d.state.toLowerCase().replace("_", " ")})</option>)}</select></label>))}
                <button disabled={!adHoc.a || !adHoc.b || adhoc.isPending} onClick={() => adhoc.mutate()}>Compare</button>
              </div>
            </div>
          </div>
          <div>
            {c && (
              <div className="card">
                <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
                  <h2 style={{ margin: 0 }}>#{c.id} {c.title}</h2>
                  <span className={"chip " + (STATUS_CHIP[c.status] ?? "")}>{c.status.replace("_", " ")}</span></div>
                <p>{c.reason}</p>
                <p className="muted">Requested by {c.requested_by}, {fmtTime(c.requested_at)}. Base {dname(c.base_design_id)}, new {dname(c.new_design_id)}.</p>
                {Object.keys(c.patch ?? {}).length > 0 && <pre className="muted" style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(c.patch, null, 1)}</pre>}
                <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                  {!c.new_design_id && <>
                    <button disabled={!mayEdit || mk.isPending} onClick={() => mk.mutate()}>Create next version (copy of the base)</button>
                    <label className="field">or link an existing version<select value="" onChange={(e) => e.target.value && link.mutate(Number(e.target.value))}>
                      <option value="">choose...</option>{ready.filter((d) => d.id !== c.base_design_id).map((d) => <option key={d.id} value={d.id}>v{d.number}</option>)}</select></label></>}
                  {c.new_design_id && <><button className="primary" disabled={!mayEdit || run.isPending} onClick={() => run.mutate()}>Compare and store hash</button>
                    <button disabled={view.isPending} onClick={() => view.mutate()}>Refresh view</button>{dl(c)}</>}
                  <label className="field">Status<select value={c.status} disabled={!mayEdit || (meta.data?.terminal_statuses ?? []).includes(c.status)} onChange={(e) => setStatus.mutate(e.target.value)}>
                    {(meta.data?.statuses ?? [c.status]).map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select></label>
                </div>
                {c.comparison_sha && <p className="muted cc-small">Stored comparison: <span className="cc-hash">{c.comparison_sha}</span>{stored === false && <b style={{ color: "var(--warn)" }}> - the versions changed since: compare again</b>}</p>}
                <details><summary>History ({c.events?.length ?? 0})</summary><ul>{(c.events ?? []).map((e) => <li key={e.id}>{fmtTime(e.at)} - {e.actor}: {e.kind}{e.to_status && e.from_status !== e.to_status ? ` (${e.from_status} to ${e.to_status})` : ""}</li>)}</ul></details>
              </div>)}
            {cmp && (
              <div className="card" style={{ marginTop: 12 }}>
                <h2 style={{ marginTop: 0 }}>Version {cmp.a.number} to version {cmp.b.number}</h2>
                {!c && <div className="row" style={{ gap: 6 }}>{(["md", "html", "xlsx", "csv"] as const).map((f) => <a key={f} className="btn sm" href={changeApi.compareUrl(cmp.a.id, cmp.b.id, f)}>{f.toUpperCase()}</a>)}</div>}
                <ChangeCompare c={cmp} carry={c ? <CarryList co={cmp.carry_over} busy={carry.isPending} disabled={!mayEdit || frozenTarget}
                  disabledWhy={frozenTarget ? "The new version is frozen (approved or released): create another version." : undefined}
                  onConfirm={(items, note) => carry.mutate({ items, note })} /> : <p className="muted">Carry-over is confirmed from a change request.</p>} />
              </div>)}
            {!c && !cmp && <div className="card soft"><b>Pick a request or compare two versions.</b><p className="muted" style={{ marginBottom: 0 }}>Nothing here changes a design. Documents of released versions stay frozen.</p></div>}
          </div>
        </div>)}
    </>
  );
}
