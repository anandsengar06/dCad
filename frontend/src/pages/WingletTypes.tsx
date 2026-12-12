import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import HelpLink from "../components/HelpLink";
import { SHAPE_WORDS, WgError, wingletApi, WgPreview, WgShape, WgTypeBody, WingletType } from "../wingletApi";

const EMPTY: WgTypeBody = { id: "", label: "", description: "", shape: "blended", params: {} };

function Issues({ list }: { list: { code: string; message: string; hint: string }[] }) {
  if (!list.length) return null;
  return <div className="alert bad" role="alert" data-testid="wt-issues">{list.map((i, k) => <div key={k}><b>{i.code}</b>: {i.message}{i.hint && <> - {i.hint}</>}</div>)}</div>;
}

/** The owner's winglet library: every tip type with its rule id; add or edit a parametric type (one person, recorded like Rule values). */
export default function WingletTypes() {
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["winglet-types-page"], queryFn: wingletApi.page });
  const [form, setForm] = useState<WgTypeBody | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [source, setSource] = useState("");
  const [reason, setReason] = useState("");
  const [name, setName] = useState("");
  const [preview, setPreview] = useState<WgPreview | null>(null);
  const [err, setErr] = useState<WgError | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => setPreview(null), [form, source]);                 // a changed form needs a new check before it can be saved
  const check = useMutation({ mutationFn: () => wingletApi.previewType(form!, source, name, editing ?? undefined), onSuccess: (p) => { setPreview(p); setErr(null); }, onError: (e: WgError) => setErr(e) });
  const save = useMutation({
    mutationFn: () => (editing ? wingletApi.editType(editing, form!, source, reason, name) : wingletApi.addType(form!, source, reason, name)),
    onSuccess: (r) => { setSaved(`${r.type.label} saved as ${r.type.rule_id} v${r.type.version} (${r.change_id}). Rule set ${r.ruleset_id}.`); setForm(null); setEditing(null); setPreview(null);
      setSource(""); setReason(""); qc.invalidateQueries({ queryKey: ["winglet-types-page"] }); qc.invalidateQueries({ queryKey: ["wingtip"] }); },
    onError: (e: WgError) => setErr(e),
  });
  if (error) { const e = error as unknown as WgError; return <div className="page"><div className="alert bad" role="alert"><b>{e.code}</b>: {e.message} {e.hint}</div></div>; }
  if (!data) return <div className="page"><p className="muted">Loading...</p></div>;
  const f = data.form;
  const start = (t?: WingletType) => {
    setSaved(null); setErr(null); setPreview(null);
    if (t) { setEditing(t.id); setForm({ id: t.id, label: t.label, description: t.description, shape: t.shape, params: { ...t.params } }); }
    else { setEditing(null); setForm({ ...EMPTY, params: {} }); }
  };
  const fields = form ? [...f.shapes[form.shape].required, ...f.shapes[form.shape].optional] : [];
  const setShape = (sh: WgShape) => setForm((x) => x && ({ ...x, shape: sh, params: Object.fromEntries(Object.entries(x.params).filter(([k]) => [...f.shapes[sh].required, ...f.shapes[sh].optional].includes(k))) }));
  const setParam = (k: string, v: string) => setForm((x) => { if (!x) return x; const p = { ...x.params }; if (v === "") delete p[k]; else p[k] = Number(v); return { ...x, params: p }; });
  return (
    <div className="page" data-testid="winglet-types-page">
      <HelpLink to="wingtips" label="Wingtips" />
      <h1>Winglet types</h1>
      <p className="muted">Every tip shape that can be picked on a wing design. Add your own type here: it is checked like a rule file and only offered when it passes. Values are PLACEHOLDER until you enter real ones with their source.</p>
      {saved && <div className="alert ok" role="status" data-testid="wt-saved">{saved}</div>}
      <table data-testid="wt-list"><thead><tr><th>Type</th><th>Shape</th><th>Values</th><th>Rule</th><th>Source</th><th /></tr></thead><tbody>
        {data.types.map((t) => (
          <tr key={t.id}>
            <td><b>{t.label}</b>{t.recommended && <> <span className="chip ok">Recommended</span></>}<div className="muted">{t.description}</div></td>
            <td>{SHAPE_WORDS[t.shape]}</td>
            <td style={{ fontSize: 12 }}>{Object.entries(t.params).map(([k, v]) => <div key={k}>{t.param_words[k] ?? k}: {v}</div>)}</td>
            <td className="mono">{t.rule_id} v{t.version}</td>
            <td style={{ fontSize: 12 }}>{t.owner_type ? <>{t.source}<div className="muted">{t.added_by} · {t.added_at?.slice(0, 10)} · {t.change_id}</div></> : <span className="muted">Built-in (change on Rule values, {data.file})</span>}</td>
            <td>{t.owner_type && <button onClick={() => start(t)} data-testid={`wt-edit-${t.id}`}>Edit</button>}</td>
          </tr>))}
      </tbody></table>
      {!form && <p><button className="accent" onClick={() => start()} data-testid="wt-add">Add a type</button></p>}
      {form && (
        <div className="card" style={{ marginTop: 16 }} data-testid="wt-form">
          <b>{editing ? `Edit ${editing}` : "New winglet type"}</b>
          <div className="row" style={{ flexWrap: "wrap", marginTop: 10 }}>
            <label>Id <input aria-label="Type id" value={form.id} disabled={!!editing} placeholder="tall_blend" onChange={(e) => setForm({ ...form, id: e.target.value.trim() })} /></label>
            <label>Name <input aria-label="Type name" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} /></label>
            <label>Shape <select aria-label="Shape" value={form.shape} onChange={(e) => setShape(e.target.value as WgShape)}>
              {(Object.keys(f.shapes) as WgShape[]).map((s) => <option key={s} value={s}>{SHAPE_WORDS[s]}</option>)}</select></label>
          </div>
          <label style={{ display: "block", marginTop: 8 }}>Description <input aria-label="Description" style={{ width: "100%" }} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          <table style={{ marginTop: 10 }}><thead><tr><th>Value</th><th>Allowed ({f.ranges_rule_id})</th><th /></tr></thead><tbody>
            {fields.map((k) => {
              const d = f.params[k]; const opt = f.shapes[form.shape].optional.includes(k);
              return <tr key={k}><td>{d.words}{opt && <span className="muted"> (optional: lower fin)</span>}</td><td className="muted">{d.min} to {d.max}</td>
                <td><input aria-label={d.words} type="number" step="any" value={form.params[k] ?? ""} onChange={(e) => setParam(k, e.target.value)} style={{ width: 90 }} /></td></tr>;
            })}
          </tbody></table>
          <label style={{ display: "block", marginTop: 8 }}>Where the values come from (required) <input aria-label="Source" style={{ width: "100%" }} value={source} placeholder="e.g. Wind-tunnel test report WT-12 rev 2" onChange={(e) => setSource(e.target.value)} /></label>
          <label style={{ display: "block", marginTop: 8 }}>Reason (optional) <input aria-label="Reason" style={{ width: "100%" }} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <label style={{ display: "block", marginTop: 8 }}>Your name (optional) <input aria-label="Your name" value={name} onChange={(e) => setName(e.target.value)} /></label>
          {err && <Issues list={[{ code: err.code, message: err.message, hint: err.hint }, ...(err.issues ?? [])]} />}
          {preview && !preview.valid && <Issues list={preview.issues} />}
          {preview?.valid && <div className="alert ok" data-testid="wt-valid">Checks passed: {preview.type?.rule_id} v{preview.type?.version}. Press Save to add it.</div>}
          <div className="row" style={{ marginTop: 10 }}>
            <button onClick={() => check.mutate()} disabled={check.isPending} data-testid="wt-check">Check</button>
            <button className="accent" onClick={() => save.mutate()} disabled={!preview?.valid || save.isPending} data-testid="wt-save">Save</button>
            <button onClick={() => { setForm(null); setEditing(null); setPreview(null); setErr(null); }}>Cancel</button>
          </div>
        </div>)}
      <p className="muted" style={{ marginTop: 16 }}>{data.disclaimer}</p>
    </div>
  );
}
