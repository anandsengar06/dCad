// Small illustrations: a plan-view silhouette of a detected wing, and a generic delta-wing mark.
export function PlanArt({ plan }: { plan: { semispan_mm: number; root_chord_mm: number; tip_chord_mm: number; le_sweep_deg: number } | null }) {
  if (!plan) return <Mark size={56} muted />;
  const { semispan_mm: s, root_chord_mm: rc, tip_chord_mm: tc, le_sweep_deg: sw } = plan;
  const sweep = s * Math.tan(((sw ?? 0) * Math.PI) / 180);
  const W = 220, H = 110, pad = 8;
  const k = Math.min((W - 2 * pad) / s, (H - 2 * pad) / Math.max(rc, sweep + tc));
  const pt = (x: number, y: number) => `${pad + x * k},${pad + y * k}`;   // x = span, y = chord (aft is down)
  const poly = [pt(0, 0), pt(s, sweep), pt(s, sweep + tc), pt(0, rc)].join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="220" height="110" aria-hidden>
      <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#7d9bff" /><stop offset="1" stopColor="#2b59ff" /></linearGradient></defs>
      <polygon points={poly} fill="url(#g)" opacity="0.9" stroke="#1d3fd1" strokeWidth="1.2" strokeLinejoin="round" />
      <line x1={pad} y1={pad} x2={pad} y2={pad + rc * k} stroke="#fff" strokeOpacity=".6" strokeDasharray="3 3" />
    </svg>
  );
}

export function Mark({ size = 20, muted = false }: { size?: number; muted?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden>
      <path d="M3 13.5 21 4l-4.2 15.5-4.3-5.2-3.7 3.2-.3-5.3L3 13.5Z" fill={muted ? "var(--muted)" : "currentColor"} />
    </svg>
  );
}

export function PrinterIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#3b4656" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M4 7h16M6 7v13h12V7" /><path d="M9 3h6v4H9zM9 14h6" />
    </svg>
  );
}

// Line-art plan view for the mission theme: outline, rib stations, dashed spar line and dimension callouts.
export function PlanWire({ plan, labels = false, kind }: { plan: { semispan_mm: number; root_chord_mm: number; tip_chord_mm: number; le_sweep_deg: number } | null; labels?: boolean; kind?: string | null }) {
  if (!plan && kind === "fuselage") {
    // side view of a barrel with frame stations and a dashed centreline
    return (
      <svg viewBox="0 0 260 130" width="100%" height="100%" aria-hidden style={{ maxWidth: 340 }}>
        <path d="M24,65 C24,38 60,30 110,30 L200,34 C226,36 238,50 238,65 C238,80 226,94 200,96 L110,100 C60,100 24,92 24,65 Z" fill="none" stroke="var(--ink)" strokeWidth="1.1" />
        {Array.from({ length: 9 }, (_, i) => 52 + i * 20).map((x) => <line key={x} x1={x} y1={34} x2={x} y2={96} stroke="var(--muted)" strokeWidth=".5" />)}
        <line x1="16" y1="65" x2="246" y2="65" stroke="var(--ink)" strokeWidth=".8" strokeDasharray="3 2" />
        {labels && <text x="130" y="122" textAnchor="middle" fontSize="7" fill="var(--muted)" fontFamily="var(--mono)">FUSELAGE BARREL</text>}
      </svg>
    );
  }
  if (!plan) return <Mark size={56} muted />;
  const { semispan_mm: s, root_chord_mm: rc, tip_chord_mm: tc, le_sweep_deg: sw } = plan;
  const sweep = s * Math.tan(((sw ?? 0) * Math.PI) / 180);
  const W = 260, H = 130, padL = 14, padT = 14;
  const k = Math.min((W - padL - 30) / s, (H - 2 * padT - (labels ? 14 : 0)) / Math.max(rc, sweep + tc));
  const P = (x: number, y: number) => [padL + x * k, padT + y * k] as const;       // x = span, y = chord (aft is down)
  const pts = [P(0, 0), P(s, sweep), P(s, sweep + tc), P(0, rc)];
  const poly = pts.map((p) => p.join(",")).join(" ");
  const ribs = Array.from({ length: 9 }, (_, i) => (i + 1) / 10);
  const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height="100%" aria-hidden style={{ maxWidth: 340 }}>
      <polygon points={poly} fill="none" stroke="var(--ink)" strokeWidth="1.1" strokeLinejoin="round" />
      {ribs.map((t, i) => { const a = P(s * t, lerp(0, sweep, t)), b = P(s * t, lerp(rc, sweep + tc, t)); return <line key={i} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke="var(--muted)" strokeWidth=".5" />; })}
      {(() => { const a = P(0, rc * 0.25), b = P(s, sweep + tc * 0.25); return <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke="var(--ink)" strokeWidth=".8" strokeDasharray="3 2" />; })()}
      {labels && <>
        <text x={padL + (s * k) / 2} y={H - 4} textAnchor="middle" fontSize="7" fill="var(--muted)" fontFamily="var(--mono)">SPAN {s.toFixed(0)} MM</text>
        <text x={W - 4} y={padT + (rc * k) / 2} textAnchor="end" fontSize="7" fill="var(--muted)" fontFamily="var(--mono)">ROOT {rc.toFixed(0)}</text>
      </>}
    </svg>
  );
}

// Line-art of the printer: enclosed CoreXY cabinet (H2S) or open bed-slinger with tower (A1). Drawn, not a product photo.
export function PrinterArt({ enclosed, label, height = 120 }: { enclosed: boolean; label?: string; height?: number }) {
  return (
    <svg viewBox="0 0 220 150" height={height} role="img" aria-label={label ?? (enclosed ? "Enclosed printer" : "Open-frame printer")} fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" strokeLinecap="round">
      {enclosed ? (
        <g>
          <rect x="34" y="14" width="152" height="112" rx="5" />
          <rect x="44" y="24" width="132" height="86" rx="3" strokeOpacity=".55" />
          <path d="M44 24 L176 110 M60 24 L176 100" strokeOpacity=".15" />
          <line x1="52" y1="48" x2="168" y2="48" /><rect x="96" y="40" width="22" height="16" rx="2" /><path d="M107 56 v7" />
          <rect x="58" y="100" width="104" height="6" rx="1.5" />
          <circle cx="170" cy="18" r="4" /><rect x="26" y="126" width="168" height="8" rx="2" /><circle cx="40" cy="138" r="3" /><circle cx="180" cy="138" r="3" />
          <rect x="78" y="116" width="64" height="5" rx="2" strokeOpacity=".5" />
        </g>
      ) : (
        <g>
          <rect x="28" y="116" width="164" height="12" rx="2" />
          <rect x="56" y="104" width="96" height="6" rx="1.5" /><path d="M56 110 v6 M152 110 v6" />
          <path d="M40 116 V22 H64 V116" /><line x1="40" y1="30" x2="150" y2="30" /><line x1="40" y1="38" x2="150" y2="38" />
          <rect x="94" y="26" width="22" height="22" rx="2" /><path d="M105 48 v10" />
          <path d="M150 22 V30" /><circle cx="176" cy="46" r="10" /><circle cx="176" cy="46" r="3" />
          <circle cx="44" cy="134" r="3" /><circle cx="176" cy="134" r="3" />
        </g>
      )}
    </svg>
  );
}
