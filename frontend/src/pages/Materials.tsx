import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { can, fmtTime, useMe } from "../auth";
import { LibMaterialRow, MAT_TEMPLATE_CSV, MatApiError, matApi, MatData } from "../materialsApi";
import "../components/materials.css";

/** Materials: import a CSV / YAML of materials into the PROPOSALS store, release them for use (engineer), and see the company rule-file
 *  materials. Imports never change materials.yaml; an unreleased material cannot be assigned to a body. */

const STATUS_CHIP: Record<string, string> = { proposed: "warn", released: "ok", revoked: "bad" };
const FIELD_LABEL: [keyof MatData, string, string][] = [
  ["density_kg_m3", "density", "kg/m3"], ["mass_allowance_pct", "mass allowance", "%"], ["shrink_pct", "shrinkage", "%"], ["thickness_min_mm", "min thickness", "mm"],
  ["thickness_max_mm", "max thickness", "mm"], ["allowable_tensile_mpa", "tensile", "MPa"], ["allowable_compressive_mpa", "compressive", "MPa"], ["allowable_shear_mpa", "shear", "MPa"]];

function Props({ d }: { d: MatData }) {
  const shown = FIELD_LABEL.filter(([k]) => d[k] !== undefined);
  const missing = FIELD_LABEL.filter(([k]) => d[k] === undefined).map(([, l]) => l);
  return (
    <div className="mat-props">
      {shown.map(([k, l, u]) => <span key={k}><span className="muted">{l}</span> <b>{String(d[k])}</b> {u}</span>)}
      {d.processes && <span><span className="muted">processes</span> <b>{d.processes.join(", ")}</b></span>}
      {d.datasheet_ref && <span><span className="muted">datasheet</span> {d.datasheet_ref}</span>}
      {missing.length > 0 && <span className="muted" title="Not given in the import; never filled with a guess">not given: {missing.join(", ")}</span>}
    </div>
  );
}

function Importer({ who }: { who: string }) {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [by, setBy] = useState(who);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [errs, setErrs] = useState<MatApiError | null>(null);
  const run = useMutation({
    mutationFn: (dry: boolean) => matApi.importFile(file!, note.trim(), by.trim(), dry),
    onSuccess: (r) => {
      setErrs(null);
      setMsg({ ok: true, text: r.dry_run ? `Valid: ${r.entries.length} material(s) would be imported (${r.new.length} new, ${r.replaced.length} replacing an unreleased proposal). Nothing was stored.`
        : `Imported ${r.entries.length} material(s) as UNVERIFIED proposals (${r.new.length} new, ${r.replaced.length} replaced). An engineer must release them before they can be assigned.` });
      if (!r.dry_run) { qc.invalidateQueries({ queryKey: ["materials"] }); setFile(null); if (fileRef.current) fileRef.current.value = ""; }
    },
    onError: (e: MatApiError) => { setMsg(null); setErrs(e); },
  });
  const tpl = "data:text/csv;charset=utf-8," + encodeURIComponent(MAT_TEMPLATE_CSV);
  return (
    <div className="card" data-testid="mat-import">
      <h2>Import materials</h2>
      <p className="muted" style={{ marginTop: 0 }}>A CSV or YAML file with one row per material. Required: <code>id</code>, <code>name</code>, <code>family</code> (composite, foam, polymer, metal, wood, or a grade such as
        EPP, ABS, PLA, PETG, nylon, CFRP, aluminium, steel), <code>density_kg_m3</code>. Optional columns use the same SI names as the company rule file
        (<code>thickness_min_mm</code>, <code>allowable_tensile_mpa</code>, <code>mass_allowance_pct</code>, <code>shrink_pct</code> ...). The whole file is accepted or refused; every bad row is listed.
        <a href={tpl} download="materials_template.csv"> Download a template</a>.</p>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field">File (.csv, .yaml)<input ref={fileRef} type="file" accept=".csv,.yaml,.yml,text/csv" aria-label="Material file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
        <label className="field" style={{ flex: "1 1 260px" }}>Source note (required)<input value={note} onChange={(e) => setNote(e.target.value)} aria-label="Source note" placeholder="Where the numbers come from: datasheet, supplier, test report" /></label>
        <label className="field">Imported by<input value={by} onChange={(e) => setBy(e.target.value)} aria-label="Imported by" /></label>
        <button disabled={!file || !by.trim() || run.isPending} onClick={() => run.mutate(true)}>Validate only</button>
        <button className="primary" disabled={!file || !by.trim() || note.trim().length < 5 || run.isPending} onClick={() => run.mutate(false)}>Import as proposals</button>
      </div>
      {msg && <div className="alert ok" role="status">{msg.text}</div>}
      {errs && (
        <div className="alert bad" role="alert" data-testid="mat-import-errors">
          <b>{errs.code ?? "Import refused"}</b>: {errs.message.replace(/^[A-Z_]+: /, "").split(" Fix every")[0]}
          {errs.errors && (
            <table className="mat-errs"><thead><tr><th>Row</th><th>Id</th><th>Field</th><th>Code</th><th>Problem and fix</th></tr></thead>
              <tbody>{errs.errors.map((e, i) => (
                <tr key={i}><td className="mono">{e.row || "header"}{e.line ? <span className="muted"> (line {e.line})</span> : ""}</td><td className="mono">{e.id ?? "-"}</td><td className="mono">{e.field ?? "-"}</td>
                  <td className="mono">{e.code}</td><td>{e.message}{e.hint && <div className="muted" style={{ whiteSpace: "pre-wrap" }}>{e.hint}</div>}</td></tr>))}</tbody></table>)}
        </div>)}
    </div>
  );
}

function Row({ m, canRelease, who, noteMin }: { m: LibMaterialRow; canRelease: boolean; who: string; noteMin: number }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState<"" | "release" | "revoke">("");
  const [note, setNote] = useState("");
  const done = () => { setOpen(""); setNote(""); qc.invalidateQueries({ queryKey: ["materials"] }); };
  const rel = useMutation({ mutationFn: () => matApi.release(m.id, who, note.trim()), onSuccess: done });
  const rev = useMutation({ mutationFn: () => matApi.revoke(m.id, who, note.trim()), onSuccess: done });
  const dis = useMutation({ mutationFn: () => matApi.discard(m.id, who), onSuccess: done });
  const err = (rel.error ?? rev.error ?? dis.error) as unknown as MatApiError | null;
  return (
    <tr data-testid={`lib-${m.id}`}>
      <td><b className="mono">{m.id}</b><div>{m.name}</div><div className="muted">family {m.family}{m.data.family_label && m.data.family_label.toLowerCase() !== m.family ? ` (${m.data.family_label})` : ""} - rev {m.revision}</div></td>
      <td><Props d={m.data} /></td>
      <td><span className={"chip " + STATUS_CHIP[m.status]}>{m.status === "proposed" ? "unverified" : m.status}</span>
        {m.released && <div className="muted">released by {m.released_by}, {fmtTime(m.released_at)}<div>{m.release_note}</div></div>}
        {m.status === "revoked" && <div className="muted">revoked by {m.revoked_by}, {fmtTime(m.revoked_at)}<div>{m.revoke_note}</div></div>}</td>
      <td className="muted" style={{ maxWidth: 260 }}>{m.source_note}<div>{m.source_file} - imported by {m.imported_by}, {fmtTime(m.imported_at)}</div></td>
      <td style={{ minWidth: 190 }}>
        {canRelease && !m.released && open !== "release" && <button className="sm primary" onClick={() => setOpen("release")} aria-label={`Release ${m.id}`}>Release for use</button>}
        {canRelease && m.released && open !== "revoke" && <button className="sm" onClick={() => setOpen("revoke")} aria-label={`Revoke ${m.id}`}>Revoke</button>}
        {!canRelease && !m.released && <span className="muted">An engineer (permission release_materials) must release it.</span>}
        {!m.released && <button className="sm" style={{ marginLeft: 6 }} onClick={() => dis.mutate()} aria-label={`Discard ${m.id}`}>Discard</button>}
        {open && (
          <div style={{ marginTop: 8 }}>
            <label className="field">{open === "release" ? "What you checked, against which source" : "Why the release is withdrawn"}
              <input value={note} onChange={(e) => setNote(e.target.value)} aria-label={`${open} note ${m.id}`} /></label>
            <div className="row" style={{ marginTop: 6 }}>
              <button className="sm primary" disabled={note.trim().length < noteMin || rel.isPending || rev.isPending} onClick={() => (open === "release" ? rel : rev).mutate()}>
                {open === "release" ? "Verify and release" : "Revoke release"}</button>
              <button className="sm" onClick={() => setOpen("")}>Cancel</button>
            </div>
            <div className="muted">At least {noteMin} characters; recorded with your name in the audit trail.</div>
          </div>)}
        {err && <div className="alert bad" role="alert">{err.message}</div>}
      </td>
    </tr>
  );
}

export default function Materials() {
  const me = useMe().data;
  const { data, error } = useQuery({ queryKey: ["materials"], queryFn: matApi.list });
  const [showRules, setShowRules] = useState(false);
  const who = me?.user?.username ?? "";
  if (error) return <div className="alert bad">{(error as unknown as MatApiError).message}</div>;
  if (!data) return <p>Loading...</p>;
  const pol = data.policy;
  const lib = data.library;
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Library</div><h1>Materials</h1>
        <p>Imported materials are <b>proposals</b>: unverified until an engineer releases them, and they never change the company rule file. Only released materials can be assigned to bodies.
          Every number is a placeholder until the engineers release real data.</p></div></div>
      {!data.rules_file && <div className="alert bad" role="alert">MATERIAL_IMPORT_RULES_MISSING: rule set {data.ruleset_id} has no material_import.yaml, so materials cannot be imported. Add config/rules/material_import.yaml through the rule approval flow.</div>}
      {data.placeholder_files.length > 0 && <div className="alert warn">The company rule files are still PLACEHOLDER ({data.placeholder_files.length} file{data.placeholder_files.length === 1 ? "" : "s"}); materials.yaml values are not engineering data.</div>}
      {data.rules_file && <Importer who={me?.user?.display_name ?? ""} />}
      <div className="card" style={{ padding: 4 }}>
        <div className="row between" style={{ padding: "12px 16px 0" }}><h2 style={{ margin: 0 }}>Imported materials <span className="chip">{lib.length}</span></h2>
          {pol && <span className="muted">{pol.release_policy.rule_id}: release note of {pol.release_policy.min_release_note_chars_count}+ characters{pol.release_policy.releaser_may_be_importer ? "" : "; a second person must release"}</span>}</div>
        {lib.length === 0 ? <p className="muted" style={{ padding: "0 16px" }}>No imported materials yet.</p> : (
          <div style={{ overflowX: "auto" }}><table data-testid="lib-table">
            <thead><tr><th>Material</th><th>Properties (as imported)</th><th>Status</th><th>Source</th><th /></tr></thead>
            <tbody>{lib.map((m) => <Row key={m.id} m={m} canRelease={can(me, "release_materials")} who={who} noteMin={pol?.release_policy.min_release_note_chars_count ?? 10} />)}</tbody></table></div>)}
      </div>
      <div className="card" style={{ padding: 4 }}>
        <div className="row between" style={{ padding: "12px 16px" }}>
          <h2 style={{ margin: 0 }}>Company rule-file materials <span className="chip">{data.rules.length}</span> <span className="chip warn">placeholder values</span></h2>
          <button className="sm" onClick={() => setShowRules(!showRules)} aria-expanded={showRules}>{showRules ? "Hide" : "Show"}</button></div>
        {showRules && <div style={{ overflowX: "auto" }}><table><thead><tr><th>Id</th><th>Family</th><th className="num">Density [kg/m3]</th><th className="num">Allowance [%]</th><th>Processes</th><th>Rule</th></tr></thead>
          <tbody>{data.rules.map((r) => <tr key={r.id}><td className="mono">{r.id}</td><td>{r.family}</td><td className="num">{r.density_kg_m3}</td><td className="num">{r.mass_allowance_pct}</td><td>{r.processes.join(", ")}</td><td className="mono">{r.rule_id}</td></tr>)}</tbody></table></div>}
      </div>
      <p className="muted">{data.disclaimer}</p>
    </>
  );
}
