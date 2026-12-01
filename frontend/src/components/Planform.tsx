// Plan view of a lifting surface drawn from the detected parameters (span down, chord to the right).
export default function Planform({ p }: { p: Record<string, any> }) {
  const span = p.semispan_mm, rc = p.root_chord_mm, tc = p.tip_chord_mm;
  if (!span || !rc || !tc) return null;
  const sweep = span * Math.tan(((p.le_sweep_deg ?? 0) * Math.PI) / 180);
  const W = 360, H = 260, pad = 24;
  const k = Math.min((W - 2 * pad) / Math.max(rc, sweep + tc), (H - 2 * pad) / span);
  const pt = (x: number, y: number) => `${pad + x * k},${pad + y * k}`;
  const poly = [pt(0, 0), pt(rc, 0), pt(sweep + tc, span), pt(sweep, span)].join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Detected planform" style={{ width: "100%", maxWidth: 380 }}>
      <polygon points={poly} fill="color-mix(in srgb, var(--accent) 18%, transparent)" stroke="var(--accent)" strokeWidth="2" />
      <line x1={pad} y1={pad} x2={pad + rc * k} y2={pad} stroke="var(--muted)" strokeDasharray="4 3" />
      <text x={pad + (rc * k) / 2} y={pad - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">root chord {rc} mm</text>
      <text x={pad + (sweep + tc / 2) * k} y={pad + span * k + 14} textAnchor="middle" fontSize="11" fill="var(--muted)">tip chord {tc} mm</text>
      <text x={W - 6} y={H / 2} textAnchor="end" fontSize="11" fill="var(--muted)" transform={`rotate(90 ${W - 6} ${H / 2})`}>span {span} mm</text>
    </svg>
  );
}
