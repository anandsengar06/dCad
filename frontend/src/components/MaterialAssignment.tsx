import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMe } from "../auth";
import { MatApiError, matApi, Selectable } from "../materialsApi";
import MaterialAutoAssign from "./MaterialAutoAssign";
import PartThumb from "../previews/PartThumb";
import { useBodySkip } from "../skip/BodySkip";
import { SkipBar, SkippedChip, SkipToggle } from "../skip/SkipUi";
import { applyFilter, skippedSignature, SkipFilter, thumbSource } from "../skip/helpers";
import "./materials.css";

/** Per-body material assignment of an assembly (inside the Assembly page). Bodies without an assignment keep the material of the
 *  confirmation, which is the PLACEHOLDER; the count of those is always visible. Only released materials can be chosen. */
type Props = { uid: number; roles: { id: string; label: string }[]; processFamilies: string[]; pfLabel: Record<string, string> };

function MatSelect({ value, options, onChange, label, empty }: { value: string; options: Selectable[]; onChange: (v: string) => void; label: string; empty: string }) {
  const rules = options.filter((o) => o.source === "rules"), lib = options.filter((o) => o.source === "library");
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{empty}</option>
      <optgroup label="Company rule file (placeholder values)">{rules.map((o) => <option key={o.id} value={o.id}>{o.id} ({o.family}, {o.density_kg_m3} kg/m3)</option>)}</optgroup>
      {lib.length > 0 && <optgroup label="Imported and released">{lib.map((o) => <option key={o.id} value={o.id}>{o.id} ({o.family}, {o.density_kg_m3} kg/m3)</option>)}</optgroup>}
    </select>
  );
}

export default function MaterialAssignment({ uid, roles, processFamilies, pfLabel }: Props) {
  const qc = useQueryClient();
  const me = useMe().data;
  const who = me?.user?.username ?? "";
  const { data, error } = useQuery({ queryKey: ["matassign", uid], queryFn: () => matApi.assignView(uid) });
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [onlyPh, setOnlyPh] = useState(false);
  const [q, setQ] = useState("");
  const [scope, setScope] = useState<"selected" | "role" | "pf" | "unassigned" | "all">("selected");
  const [scopeVal, setScopeVal] = useState("");
  const [bulkMat, setBulkMat] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const sk = useBodySkip();
  const [skipFilter, setSkipFilter] = useState<SkipFilter>("all");
  const done = (r: { changed: unknown[]; parts_updated: number; skipped_excluded: string[] }) => {
    setMsg(`${r.changed.length} body assignment(s) changed${r.parts_updated ? `, ${r.parts_updated} part(s) updated` : " (applied when the bodies are confirmed)"}${r.skipped_excluded.length ? `; ${r.skipped_excluded.length} excluded bod${r.skipped_excluded.length === 1 ? "y" : "ies"} skipped` : ""}.`);
    qc.invalidateQueries({ queryKey: ["matassign", uid] }); qc.invalidateQueries({ queryKey: ["bodies", uid] }); qc.invalidateQueries({ queryKey: ["parts", uid] });
  };
  const assign = useMutation({ mutationFn: (b: Parameters<typeof matApi.assign>[1]) => matApi.assign(uid, b), onSuccess: done, onError: () => setMsg(null) });
  const rows = useMemo(() => applyFilter((data?.bodies ?? []).map((b) => ({ ...b, skipped: !b.include })), skipFilter).filter((b) => (!onlyPh || (b.include && b.placeholder)) &&
    (!q || (b.label + " " + b.name + " " + (b.part_no ?? "")).toLowerCase().includes(q.toLowerCase()))), [data, onlyPh, q, skipFilter]);
  const skipRows = useMemo(() => (data?.bodies ?? []).map((b) => ({ index: b.index, skipped: !b.include, included: b.include })), [data]);
  const skippedSig = useMemo(() => skippedSignature(skipRows), [skipRows]);
  if (error) return <div className="alert bad">{(error as unknown as MatApiError).message}</div>;
  if (!data) return <p className="muted">Loading material assignment...</p>;
  const c = data.counts, ph = data.placeholder_material_id;
  const roleLabel = (id: string) => roles.find((r) => r.id === id)?.label ?? id;
  const allSel = rows.length > 0 && rows.every((b) => sel.has(b.index));
  const applyBulk = () => {
    const mat = bulkMat || null;
    const bulk = scope === "selected" ? { indexes: [...sel] } : scope === "role" ? { roles: [scopeVal] } : scope === "pf" ? { process_families: [scopeVal] }
      : scope === "unassigned" ? { all_bodies: true, only_unassigned: true } : { all_bodies: true };
    assign.mutate({ assigned_by: who, bulk: { material_id: mat, ...bulk } });
  };
  const bulkReady = (scope === "selected" ? sel.size > 0 : scope === "role" || scope === "pf" ? !!scopeVal : true) && !assign.isPending && !!who;
  return (
    <div className="card" data-testid="mat-assign">
      <h2 style={{ marginTop: 0 }}>Material per body</h2>
      <div className="mat-count" data-testid="mat-counts">
        <span className="chip">{c.included} included bodies</span>
        <span className="chip ok">{c.assigned} assigned</span>
        <span className={"chip " + (c.on_placeholder ? "warn" : "ok")} data-testid="mat-placeholder-count">{c.on_placeholder} still on placeholder{ph ? ` (${ph})` : ""}</span>
        {(c.skipped ?? 0) > 0 && <span className="chip warn" data-testid="mat-skipped-count">{c.skipped} skipped</span>}
        {(c.deleted ?? 0) > 0 && <span className="chip warn" data-testid="mat-deleted-count">{c.deleted} deleted</span>}
        {c.without_material > 0 && <span className="chip bad">{c.without_material} without any material</span>}
      </div>
      <p className="muted" style={{ marginTop: 0 }}>A body with no assignment keeps the material chosen at confirmation, which is the placeholder{ph ? <> <code>{ph}</code></> : ""}: its mass, process choice and cost are placeholders.
        Assign the real material per body or in bulk by role / process family. Only released materials appear; <Link to="/materials">import and release materials on the Materials page</Link>.</p>
      {data.findings.map((f, i) => <div key={i} className="alert warn" data-testid={`mat-finding-${f.rule_id}`}><span className="badge WARN">{f.status}</span> {f.message} <span className="muted">[{f.rule_id}]</span>
        <div className="muted">{f.suggested_fix}</div></div>)}
      <div className="mat-bulk" aria-label="Bulk material assignment">
        <b>Bulk:</b>
        <label className="field">Bodies<select aria-label="Bulk scope" value={scope} onChange={(e) => { setScope(e.target.value as typeof scope); setScopeVal(""); }}>
          <option value="selected">Selected rows ({sel.size})</option><option value="role">All with role</option><option value="pf">All with process family</option>
          <option value="unassigned">All still unassigned</option><option value="all">All included bodies</option></select></label>
        {scope === "role" && <select aria-label="Bulk role" value={scopeVal} onChange={(e) => setScopeVal(e.target.value)}><option value="">(choose role)</option>{roles.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select>}
        {scope === "pf" && <select aria-label="Bulk process family" value={scopeVal} onChange={(e) => setScopeVal(e.target.value)}><option value="">(choose process family)</option>{processFamilies.map((p) => <option key={p} value={p}>{pfLabel[p] ?? p}</option>)}</select>}
        <label className="field">Material<MatSelect value={bulkMat} options={data.selectable} onChange={setBulkMat} label="Bulk material" empty="(clear assignment)" /></label>
        <button className="primary" disabled={!bulkReady} onClick={applyBulk}>Apply</button>
        <button onClick={() => setSel(new Set())}>Clear selection</button>
        <MaterialAutoAssign uid={uid} who={who} auto={data.auto} selected={[...sel]} roleLabel={roleLabel} pfLabel={pfLabel} onDone={setMsg} />
      </div>
      <div className="row" style={{ marginBottom: 8 }}>
        <input placeholder="Search part no, label or name" aria-label="Search material table" value={q} onChange={(e) => setQ(e.target.value)} />
        <label><input type="checkbox" checked={onlyPh} onChange={(e) => setOnlyPh(e.target.checked)} /> only bodies still on placeholder</label>
        <span className="muted">{rows.length} shown</span>
      </div>
      <SkipBar rows={skipRows} sel={sel} filter={skipFilter} onFilter={setSkipFilter} onClear={() => setSel(new Set())} />
      {msg && <div className="alert ok" role="status">{msg}</div>}
      {assign.error && <div className="alert bad" role="alert">{(assign.error as unknown as MatApiError).message}</div>}
      <div style={{ overflowX: "auto" }}>
        <table className="mat-table" data-testid="mat-table">
          <thead><tr>
            <th><input type="checkbox" aria-label="Select all shown bodies" checked={allSel} onChange={() => setSel((s) => { const n = new Set(s); rows.forEach((b) => (allSel ? n.delete(b.index) : n.add(b.index))); return n; })} /></th>
            <th aria-label="Preview">3D</th><th>Part no</th><th>Name</th><th>Role</th><th>Process</th><th>Material</th><th>Basis</th><th>Skip</th></tr></thead>
          <tbody>
            {rows.map((b, i) => (
              <tr key={b.index} data-testid={`matrow-${b.label}`} className={(b.include && b.placeholder ? "mat-ph" : "") + (b.skipped ? " sk-row-skipped" : "")}>
                <td><input type="checkbox" aria-label={`Select ${b.label} for bulk`} checked={sel.has(b.index)} onChange={() => setSel((s) => { const n = new Set(s); n.has(b.index) ? n.delete(b.index) : n.add(b.index); return n; })} /></td>
                <td className="pt-cell"><PartThumb {...thumbSource(uid, data.status, b, skippedSig)} size={44} partClass={b.role} name={b.name} role={roleLabel(b.role)}
                  eager={i < 300} selected={sel.has(b.index)} skipped={b.skipped} actions={data.status === "PUBLISHING" ? undefined : sk.thumbActions(b.index, b.label, b.skipped)} /></td>
                <td className="mono">{b.part_no ?? b.label}{b.part_no && <div className="muted">{b.label}</div>}</td>
                <td>{b.name}{b.skipped && <div><SkippedChip /></div>}</td>
                <td>{roleLabel(b.role)}</td>
                <td>{b.process_family ? pfLabel[b.process_family] ?? b.process_family : <span className="muted">-</span>}</td>
                <td><MatSelect value={b.assignment?.material_id ?? ""} options={data.selectable} label={`Material of ${b.label}`}
                  empty={b.confirmed_material_id ? `(placeholder: ${b.confirmed_material_id})` : "(none)"}
                  onChange={(v) => assign.mutate({ assigned_by: who, items: [{ index: b.index, material_id: v || null }] })} /></td>
                <td>{b.assignment ? <span className="chip ok" title={`${b.assignment.source}, by ${b.assignment.by}`}>{b.assignment.basis === "auto" ? `auto ${b.assignment.rule_id ?? ""}` : "manual"}</span>
                  : b.placeholder ? <span className="chip warn" title="No assignment: the confirmation's default material is a placeholder">placeholder{b.material_id ? ` ${b.material_id}` : " (none)"}</span>
                  : <span className="chip">from confirmation: {b.material_id}</span>}</td>
                <td className="sk-keep"><SkipToggle index={b.index} label={b.label} skipped={b.skipped} /></td>
              </tr>))}
          </tbody>
        </table>
      </div>
      <p className="muted" style={{ marginBottom: 0 }}>{data.note}</p>
    </div>
  );
}
