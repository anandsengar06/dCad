import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Design } from "../api";
import PartThumb from "../previews/PartThumb";
import HelpLink from "./HelpLink";
import { attachWords, SHAPE_WORDS, WgError, wingletApi, WingletType } from "../wingletApi";

const ALL = "*";

function Problem({ e }: { e: WgError | null }) {
  if (!e) return null;
  return <div className="alert bad" role="alert"><b>{e.code || `Error ${e.status}`}</b>: {e.message}{e.hint && <><br />{e.hint}</>}</div>;
}

function TipCard({ t, did, rulesetId, current, busy, onPick }: { t: WingletType; did: number; rulesetId?: string; current: boolean; busy: boolean; onPick: () => void }) {
  const [show, setShow] = useState(false);
  return (
    <div className={`card tip-card${current ? " on" : ""}`} data-testid={`tip-${t.id}`} style={{ minWidth: 200, flex: "1 1 200px" }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <b>{t.label}</b>
        {t.recommended && <span className="chip ok" data-testid="tip-recommended">Recommended</span>}
      </div>
      <div className="muted">{SHAPE_WORDS[t.shape]}{t.owner_type ? " · your type" : ""}</div>
      <div style={{ margin: "8px 0", minHeight: 96 }}>
        {show ? <PartThumb glbUrl={wingletApi.previewUrl(did, t.id, rulesetId)} partNo={ALL} size={120} name={t.label} eager />
          : <button onClick={() => setShow(true)} data-testid={`tip-preview-${t.id}`}>Show 3D preview</button>}
      </div>
      <div className="muted mono" style={{ fontSize: 12 }}>{t.rule_id} v{t.version}</div>
      <button className={t.recommended ? "accent" : ""} disabled={busy || current} onClick={onPick} data-testid={`tip-pick-${t.id}`} style={{ marginTop: 8 }}>
        {current ? "This version has it" : "Use this tip"}
      </button>
    </div>
  );
}

/** Wingtip chooser on a wing design: built-in tips (Blended marked recommended), the owner's types, or your own winglet STEP.
 *  Choosing makes a NEW design version; this version is kept. */
export default function WingtipTab({ d }: { d: Design }) {
  const nav = useNavigate();
  const { data, error } = useQuery({ queryKey: ["wingtip", d.id], queryFn: () => wingletApi.designTip(d.id) });
  const [err, setErr] = useState<WgError | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [frame, setFrame] = useState<"wing_file" | "dronecad">("wing_file");
  const go = (r: { design: { id: number } }) => nav(`/designs/${r.design.id}`);
  const pick = useMutation({ mutationFn: (id: string) => wingletApi.choose(d.id, id, "web"), onSuccess: go, onError: (e: WgError) => setErr(e) });
  const up = useMutation({ mutationFn: () => wingletApi.uploadStep(d.id, file!, "web", frame), onSuccess: go, onError: (e: WgError) => setErr(e) });
  if (error) return <Problem e={error as unknown as WgError} />;
  if (!data) return <p className="muted">Loading tips...</p>;
  const busy = pick.isPending || up.isPending;
  const cur = data.current;
  return (
    <div data-testid="wingtip-tab">
      <HelpLink to="wingtips" label="Wingtips" />
      <p className="muted">Pick the shape of the wing tip. The tip is built from this wing's own tip section and joined to the wing. Picking a tip makes a <b>new design version</b>; this version stays as it is.</p>
      <div className="alert" data-testid="wingtip-current">
        {cur ? <>This version has: <b>{cur.label}</b> ({cur.rule_id})
          {data.summary && <> - {attachWords(data.summary.attach)}{data.summary.parts?.length ? <> (part {data.summary.parts.join(", ")})</> : null}.</>}</>
          : <>This version has the tip as drawn in the uploaded CAD (no generated tip).</>}
      </div>
      {d.options?.previous_design_id && <p className="muted">Made from <Link to={`/designs/${d.options.previous_design_id}`}>the previous version</Link>.</p>}
      {!data.available && <Problem e={{ status: 409, code: data.code ?? "", message: data.message ?? "", hint: data.hint ?? "" }} />}
      {data.available && !data.eligible && <div className="alert warn" role="alert"><b>{data.code}</b>: {data.reason}</div>}
      <Problem e={err} />
      {data.available && data.eligible && <>
        <div className="row" style={{ flexWrap: "wrap", gap: 12, alignItems: "stretch" }}>
          {data.types.map((t) => <TipCard key={t.id} t={t} did={d.id} rulesetId={data.ruleset_id} busy={busy}
            current={cur?.type_id === t.id && cur?.rule_version === t.version} onPick={() => { setErr(null); pick.mutate(t.id); }} />)}
        </div>
        {cur && <p><button disabled={busy} onClick={() => { setErr(null); pick.mutate("none"); }} data-testid="tip-none">Go back to the tip as drawn (new version)</button></p>}
        <div className="card" style={{ marginTop: 16 }} data-testid="tip-step">
          <b>Use your own winglet (STEP)</b>
          <p className="muted">The winglet is used exactly as drawn: never scaled or reshaped. Its flat root face must sit on the wing tip and match the tip shape, otherwise it is refused with the reason.</p>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <input type="file" accept=".step,.stp" aria-label="Winglet STEP file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <label>Drawn on <select aria-label="Coordinates" value={frame} onChange={(e) => setFrame(e.target.value as "wing_file" | "dronecad")}>
              <option value="wing_file">the wing file I uploaded</option>
              <option value="dronecad">the wing STEP DroneCAD exported</option></select></label>
            <button className="accent" disabled={!file || busy} onClick={() => { setErr(null); up.mutate(); }}>Check and use</button>
          </div>
        </div>
        <p className="muted" style={{ marginTop: 12 }}>Need another shape? The owner can add winglet types on the <Link to="/winglet-types">Winglet types</Link> page.</p>
      </>}
      <p className="muted" data-testid="wingtip-disclaimer">{data.disclaimer}</p>
    </div>
  );
}
