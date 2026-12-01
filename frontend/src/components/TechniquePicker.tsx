import { useState } from "react";
import type { Catalogue, Technique } from "../techniquesApi";
import { CLASS_LABEL, VERDICT_LABEL, VERDICT_TONE } from "../techniquesApi";
import "./techniques.css";

/** Technique picker: one card per technique from GET /api/techniques, sorted by the server (suitability for the typed volume, then
 *  distance from the volume window). Definition-only techniques are shown but cannot be selected; the reason and the technique to
 *  use meanwhile are on the card. */
export function VerdictBadge({ t }: { t: Technique }) {
  return <span className={"chip " + VERDICT_TONE[t.verdict]} data-testid={`verdict-${t.id}`}>{VERDICT_LABEL[t.verdict]}</span>;
}

export function Reasons({ t }: { t: Technique }) {
  return (
    <ul className="tq-reasons">
      {t.reasons.map((r, i) => (
        <li key={i} className={"tq-r " + r.effect}><span>{r.text}</span>{r.rule_id && <code>{r.rule_id}</code>}</li>
      ))}
    </ul>
  );
}

export const fmtWindow = (t: Technique) => `${t.volume_window.min_per_month.toLocaleString()} - ${t.volume_window.max_per_month.toLocaleString()} / month`;

export default function TechniquePicker({ cat, value, onPick, method }: { cat: Catalogue | undefined; value: string; method: string; onPick: (t: Technique) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!cat) return <p className="muted">Loading techniques...</p>;
  const byId = Object.fromEntries(cat.techniques.map((t) => [t.id, t]));
  return (
    <div className="tq-grid" role="radiogroup" aria-label="Manufacturing technique">
      {cat.techniques.map((t) => {
        const usable = t.generator_available && t.generator_available_for_class;
        const on = usable && (t.id === value || (!value && t.generator_method === method));
        const alt = t.use_instead ? byId[t.use_instead] : null;
        return (
          <div key={t.id} className={"tq-card " + (on ? "on " : "") + (usable ? "" : "off ") + t.verdict} data-testid={`tq-${t.id}`}>
            <button className="tq-head" role="radio" aria-checked={on} disabled={!usable} onClick={() => usable && onPick(t)}
                    title={usable ? `Use ${t.label}` : t.reasons.filter((r) => r.effect === "info").map((r) => r.text).join(" ")}>
              <div className="row between" style={{ width: "100%" }}><b>{t.label}</b><VerdictBadge t={t} /></div>
              <span className="tq-sum">{t.summary}</span>
            </button>
            <div className="tq-facts">
              <span title="Typical monthly volume window (rule)">{fmtWindow(t)}</span>
              <span>{t.tooling_required ? "Tooling needed" : "No tooling"}</span>
              <span>Lead time: {t.lead_time_class}</span>
            </div>
            {!t.generator_available && <div className="tq-note">Definition only - no generator yet. Use <b>{alt?.label ?? t.use_instead}</b> meanwhile.</div>}
            {t.generator_available && !t.generator_available_for_class && cat.part_class && (
              <div className="tq-note">The generator does not build {CLASS_LABEL[cat.part_class]?.toLowerCase() ?? cat.part_class} parts yet.</div>)}
            <button className="sm tq-more" onClick={() => setOpen(open === t.id ? null : t.id)} aria-expanded={open === t.id}>{open === t.id ? "Hide details" : "Why? Details"}</button>
            {open === t.id && (
              <div className="tq-detail">
                <Reasons t={t} />
                <div className="tq-cols">
                  <div><h4>Generates</h4><ul>{t.generates.map((g) => <li key={g}>{g}</li>)}</ul></div>
                  <div><h4>Pros</h4><ul>{t.pros.map((g) => <li key={g}>{g}</li>)}</ul><h4>Cons</h4><ul>{t.cons.map((g) => <li key={g}>{g}</li>)}</ul></div>
                  <div><h4>Not done yet</h4><ul>{t.limitations.map((g) => <li key={g}>{g}</li>)}</ul></div>
                </div>
                <p className="muted" style={{ margin: 0 }}>Rule {t.rule_id} v{t.rule_version}; DFM processes: {t.dfm_processes.join(", ") || "none"}; materials: {t.materials.join(", ")}.</p>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
