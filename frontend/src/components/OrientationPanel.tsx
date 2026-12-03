import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useViewer } from "../store";
import { orientationApi } from "../orientationApi";
import {
  DIRS, Dir, Mat, VIEW_IDENTITY, ViewOrient, equal, fmtAngles, isFineZero, isIdentityView, isQuarterTurnMatrix, label, legend, loadView, mul,
  presetMatrix, roundMat, saveView, toSteps, transpose, turnView, viewMatrix,
} from "../orientation";

// Orientation of the model in the viewers. Two levels, the person chooses:
//  1. VIEW ONLY: turn the drawn model (presets, 90-degree steps, fine angles). Nothing is stored on the server; remembered in this browser.
//  2. SAVE: when the turn is an exact multiple of 90 degrees, record it as the upload's orientation (PUT /api/uploads/{id}/orientation).
//     It is applied once, where the proposed axis permutation is applied, and every downstream result uses it.
export interface Suggestion { matrix: Mat; text: string }
interface Props {
  storageKey: string;                         // "upload:12" | "design:5": the view turn is remembered per upload / design
  uploadId?: number;                          // present: the model's orientation can be saved for this upload
  suggestion?: Suggestion | null;             // the ingest's proposed axis permutation, offered as a ready preset
  saveBlocked?: string;                       // reason when saving is not possible here (e.g. a generated design)
  fileFrame?: { proposal: Mat };              // the model shown is the file's own axes (before confirmation); proposal = the axis permutation that will be applied (identity if not ticked)
  className?: string;
}

const AXC = ["#ff5a4d", "#4dd27a", "#5b8cff"];
const AXN = ["X (aft)", "Y (starboard)", "Z (up)"];

export default function OrientationPanel({ storageKey, uploadId, suggestion, saveBlocked, fileFrame, className }: Props) {
  const orient = useViewer((s) => s.orient);
  const setOrient = useViewer((s) => s.setOrient);
  const [open, setOpen] = useState(false);
  const [nose, setNose] = useState<Dir>("-X");
  const [up, setUp] = useState<Dir>("+Z");
  const [who, setWho] = useState(() => { try { return localStorage.getItem("orient:who") ?? ""; } catch { return ""; } });
  const [dialog, setDialog] = useState<null | "save" | "reset">(null);
  const qc = useQueryClient();

  useEffect(() => { setOrient(loadView(storageKey)); return () => setOrient(VIEW_IDENTITY); }, [storageKey]); // eslint-disable-line
  const apply = (v: ViewOrient) => { setOrient(v); saveView(storageKey, v); };

  const { data: saved } = useQuery({ queryKey: ["orientation", uploadId], queryFn: () => orientationApi.get(uploadId!), enabled: uploadId != null });
  const V = viewMatrix(orient);
  const lg = useMemo(() => legend(V), [V]);
  const presetM = presetMatrix(nose, up);
  const fineZero = isFineZero(orient);
  // new saved orientation S: the view turn V applied to the model as published (S0 already inside it), or, in the file's own axes, V undone by the proposal: S = V * A^T
  const base0: Mat | null = fileFrame ? transpose(roundMat(fileFrame.proposal)) : saved?.matrix ?? null;
  const target: Mat | null = fineZero && base0 ? mul(orient.base, base0) : null;
  const targetChanged = target != null && saved != null && !equal(target, saved.matrix);

  let reason = "";
  if (saveBlocked) reason = saveBlocked;
  else if (uploadId == null) reason = "Saving needs an upload.";
  else if (!fineZero) reason = "The model is turned by a free angle. Only exact multiples of 90 degrees can be saved; set the fine sliders to 0 (or Reset fine) to save.";
  else if (isIdentityView(orient)) reason = "The view is not turned: nothing to save.";
  else if (!target || !isQuarterTurnMatrix(target)) reason = "This turn is not a proper 90-degree rotation.";
  else if (!targetChanged) reason = "This is already the saved orientation.";

  const done = () => { setDialog(null); apply(VIEW_IDENTITY); ["orientation", "parts", "upload", "mass"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); };
  const remember = () => { try { localStorage.setItem("orient:who", who.trim()); } catch { /* private mode */ } };
  const save = useMutation({ mutationFn: () => { remember(); return orientationApi.save(uploadId!, target!, who.trim()); }, onSuccess: done });
  const reset = useMutation({ mutationFn: () => { remember(); return orientationApi.reset(uploadId!, who.trim()); }, onSuccess: done });
  const deps = saved?.dependents ?? [];
  const turned = !isIdentityView(orient);

  return (
    <div className={"grp orient-grp " + (className ?? "")} data-testid="orientation">
      <button className={open || turned ? "on" : ""} aria-expanded={open} aria-controls="orient-panel" onClick={() => setOpen(!open)} title="Turn the model: view only, or save it as the model's orientation">
        Orientation{turned ? " *" : ""}
      </button>
      {open && (
        <div id="orient-panel" className="orient-pop" role="dialog" aria-label="Orientation">
          <div className="orient-sec">
            <div className="orient-h">Now</div>
            <div data-testid="orient-readout" className="mono orient-ro">View turn: {fmtAngles(orient)}</div>
            <div className="mono orient-ro" data-testid="orient-saved">
              Orientation: {saved ? saved.label : "as imported"}{saved && !saved.is_default && saved.saved_by ? ` - saved by ${saved.saved_by}` : ""}
            </div>
            <div className="orient-legend" data-testid="orient-legend" aria-label="Where the aircraft axes point now">
              {lg.map((l, i) => <span key={l.axis} className="chip" style={{ borderColor: AXC[i] }}><i style={{ background: AXC[i] }} />{AXN[i]} &rarr; world {l.world}</span>)}
            </div>
            <div className="muted orient-note">The ground grid and the axis cube stay fixed in the world; the model, its CG / balance marks, the Move arrows and the explode directions turn with the model.</div>
          </div>

          <div className="orient-sec">
            <div className="orient-h">Presets</div>
            <div className="orient-row">
              <label>Nose points along <select aria-label="Nose direction" value={nose} onChange={(e) => setNose(e.target.value as Dir)}>{DIRS.map((d) => <option key={d}>{d}</option>)}</select></label>
              <label>Up is <select aria-label="Up axis" value={up} onChange={(e) => setUp(e.target.value as Dir)}>{DIRS.map((d) => <option key={d}>{d}</option>)}</select></label>
              <button disabled={!presetM} onClick={() => presetM && apply({ base: presetM, fine: [0, 0, 0] })} aria-label="Apply preset">Apply</button>
            </div>
            {!presetM && <div className="orient-note" style={{ color: "var(--bad)" }}>Nose and up must be different axes.</div>}
            {suggestion && (
              <div className="orient-row" data-testid="orient-suggestion">
                <button className="primary" onClick={() => apply({ base: suggestion.matrix, fine: [0, 0, 0] })}>DroneCAD suggests: {suggestion.text}</button>
                <span className="muted orient-note">Preview only. It is applied for real when you confirm with "Move to aircraft axes" ticked (that also moves the origin).</span>
              </div>
            )}
          </div>

          <div className="orient-sec">
            <div className="orient-h">Turn by 90 degrees (about the fixed axes)</div>
            {[0, 1, 2].map((a) => (
              <div className="orient-row" key={a}>
                <b style={{ color: AXC[a], width: 14 }}>{"XYZ"[a]}</b>
                <button aria-label={`Rotate -90 about ${"XYZ"[a]}`} onClick={() => apply(turnView(orient, a, -1))}>-90</button>
                <button aria-label={`Rotate +90 about ${"XYZ"[a]}`} onClick={() => apply(turnView(orient, a, 1))}>+90</button>
              </div>
            ))}
          </div>

          <div className="orient-sec">
            <div className="orient-h">Fine rotate (view only, any angle)</div>
            {[0, 1, 2].map((a) => (
              <div className="orient-row" key={a}>
                <b style={{ color: AXC[a], width: 14 }}>{"XYZ"[a]}</b>
                <input type="range" min={-180} max={180} step={0.5} value={orient.fine[a]} aria-label={`Fine rotate about ${"XYZ"[a]}`}
                  onChange={(e) => { const f = [...orient.fine] as [number, number, number]; f[a] = Number(e.target.value); apply({ ...orient, fine: f }); }} />
                <span className="mono" style={{ width: 52, textAlign: "right" }}>{orient.fine[a].toFixed(1)}&deg;</span>
              </div>
            ))}
            <div className="orient-row">
              <button disabled={fineZero} onClick={() => apply({ ...orient, fine: [0, 0, 0] })}>Reset fine</button>
              <button disabled={!turned} onClick={() => apply(VIEW_IDENTITY)} aria-label="Reset view turn">Reset view</button>
            </div>
          </div>

          {(uploadId != null || !!saveBlocked) && (
            <div className="orient-sec">
              <div className="orient-h">Model orientation (saved)</div>
              <div className="orient-row">
                <button className="primary" disabled={!!reason} onClick={() => { save.reset(); setDialog("save"); }} data-testid="orient-save">Use as model orientation</button>
                {saved && !saved.is_default && <button onClick={() => { reset.reset(); setDialog("reset"); }} data-testid="orient-reset-saved">Reset to as-imported</button>}
              </div>
              {reason && <div className="muted orient-note" data-testid="orient-reason">{reason}</div>}
              {deps.length > 0 && <div className="alert warn orient-note" data-testid="orient-deps">This upload already has {deps.length} dependent result(s); saving a different orientation will be refused: {deps.slice(0, 4).map((d) => d.label).join("; ")}.</div>}
            </div>
          )}

          {dialog && saved && (
            <div className="orient-dialog" role="alertdialog" aria-label="Confirm orientation" data-testid="orient-dialog">
              <b>{dialog === "save" ? "Save this as the model's orientation?" : "Reset the model to as-imported?"}</b>
              <p className="orient-note">
                {dialog === "save" ? <>The model becomes <b>{label(target!)}</b> ({toSteps(target!).join(", ")}). </> : <>The saved turn <b>{saved.label}</b> is removed. </>}
                Your uploaded file is not changed: the turn is recorded (who and when) and applied when the model is built. Parts, mass, centre of gravity, bay checks, the 3D model,
                BOM and every plan and export computed from this upload use the new orientation, and designs you generate from it later start from it.
                {saved.proposal.applied && <> It is applied after the proposed axis permutation you confirmed.</>}
                {" "}A wing's MAC is not shown for a turned model (its planform was measured in the original axes).
              </p>
              {deps.length > 0
                ? <div className="alert bad" data-testid="orient-dialog-deps">Refused if you continue: these results already depend on the current orientation and would silently change:
                    <ul>{deps.map((d) => <li key={d.kind + d.id}>{d.label} #{d.id}{d.state ? ` [${d.state}]` : ""}</li>)}</ul>
                    Create a new version (upload the file again) and set the orientation there; released and approved designs are never changed.</div>
                : <p className="orient-note">Nothing depends on this upload yet, so nothing else changes.</p>}
              <label className="orient-row">Your name <input aria-label="Saved by" value={who} onChange={(e) => setWho(e.target.value)} placeholder="saved by" /></label>
              <div className="orient-row">
                <button className="primary" disabled={!who.trim() || save.isPending || reset.isPending}
                  onClick={() => (dialog === "save" ? save.mutate() : reset.mutate())}>{dialog === "save" ? "Save orientation" : "Reset"}</button>
                <button onClick={() => setDialog(null)}>Cancel</button>
              </div>
              {(save.error || reset.error) && <div className="alert bad" role="alert" data-testid="orient-error">{((save.error || reset.error) as Error).message}</div>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
