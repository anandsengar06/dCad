import { useViewer } from "../store";

// Show / hide and transparency controls for the part tree (like SolidWorks Hide/Show and Change Transparency).
export default function VisibilityBar({ parts }: { parts: string[] }) {
  const { hidden, hideAll, showAll, invertHidden, hideOthers, selected, xray, setXray, xrayOpacity, setXrayOpacity, partOpacity, setPartOpacity } = useViewer();
  const op = selected ? partOpacity[selected] ?? 1 : 1;
  return (
    <div className="visbar" data-testid="visibility-bar">
      <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
        <button onClick={() => hideAll(parts)} disabled={hidden.size === parts.length} aria-label="Hide all parts">Hide all</button>
        <button onClick={showAll} disabled={hidden.size === 0} aria-label="Show all parts">Show all</button>
        <button onClick={() => invertHidden(parts)} aria-label="Invert visibility">Invert</button>
        <button onClick={() => selected && hideOthers(selected, parts)} disabled={!selected} aria-label="Hide all except selected">Only selected</button>
      </div>
      <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "wrap" }}>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={xray} onChange={(e) => setXray(e.target.checked)} aria-label="X-ray transparency mode" />X-ray all</label>
        {xray && <input type="range" min={0.05} max={0.9} step={0.05} value={xrayOpacity} onChange={(e) => setXrayOpacity(Number(e.target.value))} aria-label="X-ray opacity" style={{ width: 90 }} />}
      </div>
      <div className="row" style={{ gap: 8, marginTop: 6 }}>
        <span className="muted" style={{ font: "500 11px var(--mono)", textTransform: "uppercase", letterSpacing: ".06em" }}>Selected opacity</span>
        <input type="range" min={0.1} max={1} step={0.05} value={op} disabled={!selected} onChange={(e) => selected && setPartOpacity(selected, Number(e.target.value))} aria-label="Selected part opacity" style={{ width: 90 }} />
      </div>
    </div>
  );
}
