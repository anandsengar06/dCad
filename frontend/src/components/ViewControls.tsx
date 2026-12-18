import { useRef, useState } from "react";
import { useViewer, ViewName } from "../store";

// Zoom, reset and exploded-view controls shared by the dashboard overview and both 3D viewers.
const KEY = () => `explode:${location.pathname}`;

export default function ViewControls({ explodable = true, showView = true }: { explodable?: boolean; showView?: boolean }) {
  const { zoomBy, resetCamera, explode, setExplode, explodeAxis, setExplodeAxis, setView, view, moveMode, setMoveMode, selected, offsets, clearOffsets, stepLabels, stepScale, setStepScale, showTrace, setShowTrace, sequential, setSequential, stepOrder, moveStep, loadExplode, ground, setGround, groundGapMm, setGroundGap, belowMm } = useViewer();
  const raf = useRef(0);
  const [rec, setRec] = useState<string>("");
  // animate explode / collapse like SolidWorks "Animate explode": ease 0 -> 1, hold, then 1 -> 0
  const animate = () => {
    cancelAnimationFrame(raf.current);
    const t0 = performance.now(), D = 2600, H = 700;
    const ease = (x: number) => (x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2);
    const tick = (now: number) => {
      const t = now - t0;
      const v = t < D ? ease(t / D) : t < D + H ? 1 : t < 2 * D + H ? 1 - ease((t - D - H) / D) : 0;
      setExplode(v);
      if (t < 2 * D + H) raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
  };
  // record the explode/collapse animation from the 3D canvas and download it as a WebM video
  const record = () => {
    const cv = document.querySelector("canvas") as (HTMLCanvasElement & { captureStream?: (fps: number) => MediaStream }) | null;
    if (!cv || !cv.captureStream || typeof MediaRecorder === "undefined") { setRec("This browser cannot record the canvas."); return; }
    const mime = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find((m) => MediaRecorder.isTypeSupported(m));
    if (!mime) { setRec("No WebM recording support in this browser."); return; }
    const chunks: Blob[] = [];
    const r = new MediaRecorder(cv.captureStream(30), { mimeType: mime, videoBitsPerSecond: 6_000_000 });
    r.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    r.onstop = () => {
      const url = URL.createObjectURL(new Blob(chunks, { type: "video/webm" }));
      const a = document.createElement("a"); a.href = url; a.download = "exploded-view.webm"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 5000); setRec("Saved exploded-view.webm");
    };
    setRec("Recording…"); r.start(); animate();
    setTimeout(() => r.stop(), 2 * 2600 + 700 + 500);
  };
  return (
    <div className="vctl" role="group" aria-label="View controls">
      <div className="grp">
        <button aria-label="Zoom in" title="Zoom in" onClick={() => zoomBy(0.8)}>+</button>
        <button aria-label="Zoom out" title="Zoom out" onClick={() => zoomBy(1.25)}>−</button>
        <button aria-label="Reset view" title="Reset view" onClick={resetCamera}>Reset</button>
      </div>
      {showView && <div className="grp">
        <label htmlFor="viewsel">View</label>
        <select id="viewsel" aria-label="Camera view" value={view.name} onChange={(e) => setView(e.target.value as ViewName)}>
          <option value="iso">Isometric</option><option value="top">Top</option><option value="bottom">Bottom</option>
          <option value="front">Front</option><option value="back">Back</option><option value="left">Left side</option><option value="right">Right side</option>
        </select>
      </div>}
      <div className="grp" data-testid="ground-controls">
        <label htmlFor="groundsel" title="View-only: lifts what you see, never changes the geometry">Ground</label>
        <select id="groundsel" aria-label="Ground placement" value={ground} onChange={(e) => setGround(e.target.value as "off" | "above" | "snap")}>
          <option value="off">As modelled</option><option value="above">Move above ground</option><option value="snap">Snap to ground</option>
        </select>
        {ground !== "off" && <input type="number" min={0} max={500} step={1} value={groundGapMm} onChange={(e) => setGroundGap(Math.max(0, Number(e.target.value)))} aria-label="Gap above ground in millimetres" title="Gap above the ground plane, mm" style={{ width: 52 }} />}
        {ground === "off" && belowMm > 0.5 && <span className="muted mono" role="status" style={{ fontSize: 11 }}>{belowMm.toFixed(0)} mm below ground</span>}
      </div>
      {explodable && (
        <div className="grp">
          <button className={moveMode ? "on" : ""} disabled={!selected} aria-pressed={moveMode} title="Select a part, then drag its arrows to move it" onClick={() => setMoveMode(!moveMode)}>Move part</button>
          {Object.keys(offsets).length > 0 && <button onClick={clearOffsets}>Undo moves</button>}
        </div>
      )}
      {explodable && (
        <div className="grp ex">
          <label htmlFor="explode">Explode</label>
          <input id="explode" type="range" min={0} max={1} step={0.01} value={explode} onChange={(e) => setExplode(Number(e.target.value))} aria-label="Explode amount" />
          <button onClick={animate} title="Animate explode and collapse" aria-label="Animate explode">Animate</button>
          <button onClick={record} disabled={rec === "Recording…"} title="Record the animation as a WebM video" aria-label="Record explode video">Record video</button>
          {rec && <span className="muted mono" role="status" style={{ fontSize: 11 }}>{rec}</span>}
          <select aria-label="Explode direction" value={explodeAxis} onChange={(e) => setExplodeAxis(e.target.value as "cad" | "axial" | "mating" | "radial" | "x" | "y" | "z")}>
            <option value="cad">CAD-style steps (auto-spaced)</option><option value="axial">Along assembly axis</option><option value="mating">Per-part mating axis</option><option value="radial">Radial</option><option value="x">Along X</option><option value="y">Along Y (span)</option><option value="z">Along Z</option>
          </select>
        </div>
      )}
      {explodable && explodeAxis === "cad" && explode > 0 && (
        <div className="steps" data-testid="explode-steps">
          <div className="row" style={{ gap: 14 }}>
            <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={showTrace} onChange={(e) => setShowTrace(e.target.checked)} />Explode lines</label>
            <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={sequential} onChange={(e) => setSequential(e.target.checked)} />Step by step</label>
          </div>
          {[...stepLabels.keys()].sort((a, b) => stepOrder.indexOf(a) - stepOrder.indexOf(b)).map((i) => (
            <div key={stepLabels[i]} className="stepr">
              <span title={stepLabels[i]}>{stepOrder.indexOf(i) + 1}. {stepLabels[i]}</span>
              <span className="row" style={{ gap: 4 }}>
                {!sequential && <input type="range" min={0} max={1.5} step={0.05} value={stepScale[i] ?? 1} onChange={(e) => setStepScale(i, Number(e.target.value))} aria-label={`Step ${i + 1} distance`} />}
                {!sequential && <input type="number" min={0} max={150} step={5} value={Math.round((stepScale[i] ?? 1) * 100)} onChange={(e) => setStepScale(i, Math.max(0, Number(e.target.value)) / 100)} aria-label={`Step ${i + 1} distance percent`} style={{ width: 52 }} />}
                <button aria-label={`Move step ${i + 1} earlier`} onClick={() => moveStep(i, -1)}>↑</button>
                <button aria-label={`Move step ${i + 1} later`} onClick={() => moveStep(i, 1)}>↓</button>
              </span>
            </div>))}
          <div className="row" style={{ gap: 8, marginTop: 6 }}>
            <button onClick={() => { try { localStorage.setItem(KEY(), JSON.stringify({ scale: stepScale, order: stepOrder })); } catch { /* private mode */ } }}>Save this explode</button>
            <button onClick={() => { try { const c = JSON.parse(localStorage.getItem(KEY()) ?? "null"); if (c) loadExplode(c); } catch { /* none saved */ } }}>Restore saved</button>
          </div>
        </div>
      )}
    </div>
  );
}
