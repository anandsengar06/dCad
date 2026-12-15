import { useTab } from "../useTab";
import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMe } from "../auth";
import HelpLink from "../components/HelpLink";
import { errText, ImportProblem, RecordIn, sourcingApi, SrcError, SrcItem, SrcRecord, SrcStatus, SrcSupplier } from "../sourcingApi";
import "../components/sourcing.css";

const STATUS_CHIP: Record<SrcStatus, string> = { approved: "ok", pending: "warn", blocked: "bad" };
const blank = (key: string, sid: number): RecordIn => ({ item_key: key, supplier_id: sid, supplier_pn: "", unit_price: null, currency: "EUR", lead_time_days: null, moq: null,
  preferred: false, status: null, note: "", updated_by: "" });
const num = (v: string) => (v.trim() === "" ? null : Number(v));

function RecordForm({ initial, suppliers, onSave, onCancel, busy }: { initial: RecordIn; suppliers: SrcSupplier[]; onSave: (r: RecordIn) => void; onCancel?: () => void; busy: boolean }) {
  const [r, setR] = useState(initial);
  const set = (p: Partial<RecordIn>) => setR({ ...r, ...p });
  return (
    <form className="sr-form" onSubmit={(e) => { e.preventDefault(); onSave(r); }}>
      <label className="field">Supplier<select value={r.supplier_id} onChange={(e) => set({ supplier_id: Number(e.target.value) })} required>
        <option value={0} disabled>choose...</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <label className="field">Supplier part no.<input value={r.supplier_pn} onChange={(e) => set({ supplier_pn: e.target.value })} maxLength={80} /></label>
      <label className="field">Unit price<input inputMode="decimal" value={r.unit_price ?? ""} onChange={(e) => set({ unit_price: num(e.target.value) })} placeholder="not recorded" /></label>
      <label className="field">Currency<input value={r.currency ?? ""} onChange={(e) => set({ currency: e.target.value.toUpperCase() || null })} maxLength={3} placeholder="EUR" /></label>
      <label className="field">Lead time (days)<input inputMode="numeric" value={r.lead_time_days ?? ""} onChange={(e) => set({ lead_time_days: num(e.target.value) })} /></label>
      <label className="field">MOQ<input inputMode="numeric" value={r.moq ?? ""} onChange={(e) => set({ moq: num(e.target.value) })} /></label>
      <label className="field">Status<select value={r.status ?? ""} onChange={(e) => set({ status: (e.target.value || null) as SrcStatus | null })}>
        <option value="">default</option><option value="approved">approved</option><option value="pending">pending</option><option value="blocked">blocked</option></select></label>
      <label className="field row" style={{ flexDirection: "row", gap: 6, alignItems: "center" }}><input type="checkbox" checked={r.preferred} onChange={(e) => set({ preferred: e.target.checked })} />Preferred</label>
      <label className="field wide">Note<input value={r.note} onChange={(e) => set({ note: e.target.value })} maxLength={500} /></label>
      <div className="row wide"><button className="primary" disabled={busy || !r.supplier_id}>{initial.item_key && (initial as any).id ? "Save record" : "Add record"}</button>
        {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}</div>
    </form>
  );
}

function Items({ who, items, suppliers, records }: { who: string; items: SrcItem[]; suppliers: SrcSupplier[]; records: SrcRecord[] }) {
  const qc = useQueryClient();
  const [sel, setSel] = useState<string>("");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [only, setOnly] = useState(false);
  const [edit, setEdit] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [freeName, setFreeName] = useState("");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["src"] }); setErr(""); };
  const fail = (e: unknown) => setErr(errText(e));
  const shown = useMemo(() => items.filter((i) => (!kind || i.kind === kind) && (!only || i.records > 0) && (i.label + i.key).toLowerCase().includes(q.toLowerCase())), [items, q, kind, only]);
  const cur = items.find((i) => i.key === sel);
  const recs = records.filter((r) => r.item_key === sel).sort((a, b) => a.position - b.position);
  const add = useMutation({ mutationFn: (r: RecordIn) => sourcingApi.addRecord({ ...r, updated_by: who }), onSuccess: refresh, onError: fail });
  const save = useMutation({ mutationFn: (a: { id: number; r: RecordIn }) => sourcingApi.editRecord(a.id, { ...a.r, updated_by: who }), onSuccess: () => { setEdit(null); refresh(); }, onError: fail });
  const del = useMutation({ mutationFn: (id: number) => sourcingApi.delRecord(id, who), onSuccess: refresh, onError: fail });
  const move = useMutation({ mutationFn: (a: { i: number; d: number }) => {
    const ids = recs.map((r) => r.id); const j = a.i + a.d; [ids[a.i], ids[j]] = [ids[j], ids[a.i]];
    return sourcingApi.order(sel, ids, who);
  }, onSuccess: refresh, onError: fail });
  return (
    <div className="sr-layout">
      <div>
        <div className="row" style={{ marginBottom: 8 }}>
          <input aria-label="Search items" placeholder="Search items" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1, minWidth: 120 }} />
          <select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">all kinds</option>
            {["component", "connector", "fastener", "material", "free"].map((k) => <option key={k}>{k}</option>)}</select>
        </div>
        <label className="row muted" style={{ marginBottom: 8 }}><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />only items with records</label>
        <div className="sr-list" role="listbox" aria-label="Bought-in items">
          {shown.map((i) => (
            <button key={i.key} className={"sr-item" + (sel === i.key ? " on" : "")} onClick={() => { setSel(i.key); setEdit(null); }} role="option" aria-selected={sel === i.key}>
              <span className={"n " + (i.records ? "some" : "zero")}>{i.records ? `${i.records} rec` : "none"}</span>{i.label}<div className="k">{i.key}</div></button>))}
          {shown.length === 0 && <p className="muted" style={{ padding: 12 }}>No item matches.</p>}
        </div>
        <form className="row" style={{ marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); if (freeName.trim()) { setSel("free:" + freeName.trim().replace(/\s+/g, " ")); setFreeName(""); } }}>
          <input aria-label="Free-text item" placeholder="Other item (free text), e.g. foam sheet" value={freeName} onChange={(e) => setFreeName(e.target.value)} style={{ flex: 1, minWidth: 120 }} />
          <button className="sm">Add item</button>
        </form>
      </div>
      <div>
        {!sel && <div className="card soft"><p className="muted" style={{ margin: 0 }}>Choose a bought-in item on the left, or enter a free-text item, to see and edit how it is bought: supplier, part number, price, lead time, MOQ and the ordered alternates.</p></div>}
        {sel && (
          <div className="card">
            <div className="row between"><div><div className="eyebrow">{cur?.kind ?? "free"} item</div><h2 style={{ margin: 0 }}>{cur?.label ?? sel.replace("free:", "")}</h2><code>{sel}</code></div>
              <span className="chip">{recs.length} record{recs.length === 1 ? "" : "s"}</span></div>
            {err && <div className="alert bad" role="alert">{err}</div>}
            {suppliers.length === 0 && <div className="alert warn">No supplier is in the directory yet. Add one on the Suppliers tab first.</div>}
            <div className="sr-scroll"><table className="sr-bom"><thead><tr><th>#</th><th>Supplier</th><th>Part no.</th><th className="num">Price</th><th className="num">Lead (d)</th><th className="num">MOQ</th><th>Status</th><th /></tr></thead><tbody>
              {recs.map((r, i) => edit === r.id ? (
                <tr key={r.id}><td colSpan={8}><RecordForm initial={{ ...r, status: r.status, updated_by: who, ...({ id: r.id } as object) } as RecordIn} suppliers={suppliers} busy={save.isPending}
                  onSave={(x) => save.mutate({ id: r.id, r: x })} onCancel={() => setEdit(null)} /></td></tr>
              ) : (
                <tr key={r.id}><td>{r.position}{r.preferred && <span className="sr-star" title="preferred"> &#9733;</span>}</td><td className="name">{r.supplier}{r.note && <div className="muted">{r.note}</div>}</td>
                  <td className="mono">{r.supplier_pn || "-"}</td>
                  <td className="num">{r.unit_price == null ? <span className="muted">no price recorded</span> : `${r.unit_price} ${r.currency ?? ""}`}</td>
                  <td className="num">{r.lead_time_days ?? "-"}</td><td className="num">{r.moq ?? "-"}</td>
                  <td><span className={"chip " + STATUS_CHIP[r.status]}>{r.status}</span></td>
                  <td><div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
                    <button className="sm" aria-label="Move up" disabled={i === 0 || move.isPending} onClick={() => move.mutate({ i, d: -1 })}>&uarr;</button>
                    <button className="sm" aria-label="Move down" disabled={i === recs.length - 1 || move.isPending} onClick={() => move.mutate({ i, d: 1 })}>&darr;</button>
                    <button className="sm" onClick={() => setEdit(r.id)}>Edit</button>
                    <button className="sm" onClick={() => window.confirm(`Delete the record for ${r.supplier}?`) && del.mutate(r.id)}>Delete</button></div></td></tr>))}
              {recs.length === 0 && <tr><td colSpan={8} className="muted">No sourcing record yet: this item shows "no supplier recorded" on a BOM.</td></tr>}
            </tbody></table></div>
            {suppliers.length > 0 && <><h3 style={{ marginTop: 18 }}>Add a record</h3>
              <RecordForm key={sel + recs.length} initial={blank(sel, 0)} suppliers={suppliers} busy={add.isPending} onSave={(r) => add.mutate(r)} /></>}
            <p className="muted" style={{ marginBottom: 0 }}>Order matters: the preferred record (else the first one that is not blocked) is the one the BOM shows; the rest count as alternates.</p>
          </div>)}
      </div>
    </div>
  );
}

function Suppliers({ who, suppliers }: { who: string; suppliers: SrcSupplier[] }) {
  const qc = useQueryClient();
  const [name, setName] = useState(""); const [contact, setContact] = useState(""); const [edit, setEdit] = useState<SrcSupplier | null>(null); const [err, setErr] = useState("");
  const done = () => { qc.invalidateQueries({ queryKey: ["src"] }); setErr(""); setName(""); setContact(""); setEdit(null); };
  const add = useMutation({ mutationFn: () => sourcingApi.addSupplier({ name, contact_note: contact, updated_by: who }), onSuccess: done, onError: (e) => setErr(errText(e)) });
  const save = useMutation({ mutationFn: () => sourcingApi.editSupplier(edit!.id, { name: edit!.name, contact_note: edit!.contact_note, updated_by: who }), onSuccess: done, onError: (e) => setErr(errText(e)) });
  const del = useMutation({ mutationFn: (id: number) => sourcingApi.delSupplier(id, who), onSuccess: done, onError: (e) => setErr(errText(e)) });
  return (
    <div className="card">
      {err && <div className="alert bad" role="alert">{err}</div>}
      <form className="sr-form" onSubmit={(e) => { e.preventDefault(); add.mutate(); }} style={{ marginBottom: 16 }}>
        <label className="field">Supplier name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required /></label>
        <label className="field" style={{ gridColumn: "span 2" }}>Contact note<input value={contact} onChange={(e) => setContact(e.target.value)} maxLength={1000} placeholder="who to ask, how to order" /></label>
        <button className="primary" disabled={add.isPending || !name.trim()}>Add supplier</button>
      </form>
      <div className="sr-scroll"><table className="sr-bom"><thead><tr><th>Supplier</th><th>Contact note</th><th className="num">Records</th><th /></tr></thead><tbody>
        {suppliers.map((s) => edit?.id === s.id ? (
          <tr key={s.id}><td><input aria-label="Name" value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></td>
            <td><input aria-label="Contact" value={edit.contact_note} onChange={(e) => setEdit({ ...edit, contact_note: e.target.value })} style={{ width: "100%" }} /></td><td />
            <td><div className="row" style={{ gap: 4 }}><button className="sm primary" onClick={() => save.mutate()}>Save</button><button className="sm" onClick={() => setEdit(null)}>Cancel</button></div></td></tr>
        ) : (
          <tr key={s.id}><td><b>{s.name}</b></td><td className="name">{s.contact_note || <span className="muted">-</span>}</td><td className="num">{s.records}</td>
            <td><div className="row" style={{ gap: 4 }}><button className="sm" onClick={() => setEdit(s)}>Edit</button>
              <button className="sm" disabled={s.records > 0} title={s.records ? "Remove its records first" : ""} onClick={() => window.confirm(`Delete ${s.name}?`) && del.mutate(s.id)}>Delete</button></div></td></tr>))}
        {suppliers.length === 0 && <tr><td colSpan={4} className="muted">The directory has no supplier. DroneCAD ships none: purchasing adds them here or imports a file.</td></tr>}
      </tbody></table></div>
    </div>
  );
}

function ImportExport({ who }: { who: string }) {
  const qc = useQueryClient();
  const file = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<"merge" | "replace_all">("merge");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [problems, setProblems] = useState<ImportProblem[]>([]);
  const run = useMutation({
    mutationFn: (dry: boolean) => { const f = file.current?.files?.[0]; if (!f) throw { code: "NO_FILE", message: "Choose a .csv or .xlsx file first.", hint: "" }; return sourcingApi.import(f, mode, dry, who); },
    onSuccess: (r) => { setProblems([]); setMsg({ ok: true, text: `${r.dry_run ? "Check only, nothing changed: " : "Imported: "}${r.rows_read} row(s); ${r.records_created} record(s) new, ${r.records_updated} updated; ${r.suppliers_created} supplier(s) new.` }); if (!r.dry_run) qc.invalidateQueries({ queryKey: ["src"] }); },
    onError: (e) => { const x = e as unknown as SrcError; setProblems(x.errors ?? []); setMsg({ ok: false, text: x.code ? `${x.code}: ${x.message} ${x.hint}` : errText(e) }); },
  });
  return (
    <div className="grid2">
      <div className="card">
        <h2>Export</h2>
        <p className="muted">The whole directory as one table, one row per sourcing record, ordered by item and rank. With an empty directory you get the header row: a template to fill in.</p>
        <div className="row"><a className="btn" href={sourcingApi.exportUrl("csv")}>Download CSV</a><a className="btn" href={sourcingApi.exportUrl("xlsx")}>Download XLSX</a></div>
        <p className="muted" style={{ marginBottom: 0 }}>Columns: <code>item_key, rank, supplier, supplier_pn, unit_price, currency, lead_time_days, moq, preferred, status, record_note, supplier_contact</code>. The XLSX has a second sheet for the supplier contact notes.</p>
      </div>
      <div className="card">
        <h2>Import</h2>
        <p className="muted">All or nothing: if one row is wrong, nothing is imported and every problem is listed with its row and column.</p>
        <div className="row"><input ref={file} type="file" accept=".csv,.xlsx,.txt" aria-label="Directory file" />
          <select aria-label="Import mode" value={mode} onChange={(e) => setMode(e.target.value as "merge" | "replace_all")}>
            <option value="merge">merge (update same item + supplier + part no., add the rest)</option><option value="replace_all">replace all records</option></select></div>
        <div className="row" style={{ marginTop: 10 }}><button disabled={run.isPending} onClick={() => run.mutate(true)}>Check only</button>
          <button className="primary" disabled={run.isPending} onClick={() => { if (mode !== "replace_all" || window.confirm("Replace ALL sourcing records with the file? Suppliers are kept.")) run.mutate(false); }}>Import</button></div>
        {msg && <div className={"alert " + (msg.ok ? "ok" : "bad")} role="status">{msg.text}</div>}
        {problems.length > 0 && <div className="sr-scroll"><table className="sr-problems"><thead><tr><th>Row</th><th>Column</th><th>Code</th><th>Problem</th><th>What to do</th></tr></thead><tbody>
          {problems.map((p, i) => <tr key={i}><td>{p.sheet ? `${p.sheet} ` : ""}{p.row}</td><td>{p.column}</td><td><code>{p.code}</code></td><td>{p.message}</td><td className="muted">{p.hint}</td></tr>)}</tbody></table></div>}
      </div>
    </div>
  );
}

export default function Sourcing() {
  const me = useMe().data;
  const [who, setWho] = useState(me?.user?.username && me.user.source !== "anonymous" ? me.user.username : "");
  const [tab, setTab] = useTab<"items" | "suppliers" | "io">("sourcing", "items", ["items", "suppliers", "io"]);
  const sum = useQuery({ queryKey: ["src", "summary"], queryFn: sourcingApi.summary });
  const ok = !!sum.data?.available;
  const cat = useQuery({ queryKey: ["src", "cat"], queryFn: sourcingApi.catalogue, enabled: ok });
  const sup = useQuery({ queryKey: ["src", "sup"], queryFn: sourcingApi.suppliers, enabled: ok });
  const rec = useQuery({ queryKey: ["src", "rec"], queryFn: sourcingApi.records, enabled: ok });
  const s = sum.data;
  const name = who.trim() || "web";
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Purchasing</div><h1>Sourcing</h1>
        <p>The supplier directory for bought-in parts: who sells an item, under which part number, at which price, lead time and MOQ, with ordered alternates. DroneCAD holds no supplier data of its own: everything here is entered or imported by purchasing, and the BOM shows exactly what is recorded.</p></div>
        <div className="row">{s?.policy?.placeholder && <span className="chip warn" title="Thresholds in sourcing.yaml are examples until purchasing releases them">thresholds placeholder</span>}
          <label className="field" style={{ minWidth: 150 }}>Changes made by<input value={who} placeholder="your name" onChange={(e) => setWho(e.target.value)} /></label></div></div>
      <HelpLink to="sourcing" label="Sourcing and the BOM" />
      {sum.error && <div className="alert bad" role="alert">{errText(sum.error)}</div>}
      {s && !s.available && s.error && <div className="alert bad" role="alert"><b>{s.error.code}</b>: {s.error.message} {s.error.hint}</div>}
      {s?.available && (
        <>
          <div className="kpis"><div className="kpi"><div className="eyebrow">Suppliers</div><div className="v">{s.suppliers}</div></div>
            <div className="kpi"><div className="eyebrow">Items with records</div><div className="v">{s.items}</div><div className="s">of {cat.data?.items.length ?? "-"} known items</div></div>
            <div className="kpi"><div className="eyebrow">Sourcing records</div><div className="v">{s.records}</div><div className="s">{s.active ? "BOM columns and findings are on" : "empty: BOMs show no sourcing"}</div></div>
            <div className="kpi"><div className="eyebrow">Lead time warning</div><div className="v">{s.policy?.lead_time_warn_days}<small>days</small></div><div className="s">{s.policy?.rule_ids.join(" ")}</div></div></div>
          <div className="tabs" role="tablist">{([["items", "Items and records"], ["suppliers", "Suppliers"], ["io", "Import / export"]] as const).map(([k, l]) =>
            <button key={k} role="tab" className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
          {tab === "items" && <Items who={name} items={cat.data?.items ?? []} suppliers={sup.data ?? []} records={rec.data ?? []} />}
          {tab === "suppliers" && <Suppliers who={name} suppliers={sup.data ?? []} />}
          {tab === "io" && <ImportExport who={name} />}
        </>)}
    </>
  );
}
