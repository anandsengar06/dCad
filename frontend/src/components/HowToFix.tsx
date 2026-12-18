import { useState } from "react";
import { howToFix } from "../howToFix";

/** "How to fix" button: opens plain steps for what to change in the person's own CAD. Read-only: nothing is changed by clicking it. */
export default function HowToFix({ check, message, ruleId, suggested, partNo }: { check: string; message: string; ruleId?: string | null; suggested?: string; partNo?: string | null }) {
  const [open, setOpen] = useState(false);
  const h = howToFix(check, suggested);
  if (!h) return null;
  return (
    <>
      <button className="btn sm" data-testid="how-to-fix" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide how to fix" : "How to fix"}</button>
      {open && (
        <div className="howto card" role="region" aria-label="How to fix" data-testid="how-to-fix-panel" style={{ flexBasis: "100%", textAlign: "left", fontSize: 13 }}>
          <b>{h.title}</b>
          <p className="muted" style={{ margin: "4px 0" }}>{message}{ruleId && <> Rule <code>{ruleId}</code>{partNo && <> · part <code>{partNo}</code></>}.</>}</p>
          <ol style={{ paddingLeft: 18, margin: "6px 0" }}>{h.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
          <p className="muted" style={{ margin: 0 }}>{h.after} DroneCAD never changes your geometry by itself. Rule-checked is not a structural analysis, not an airworthiness certification.</p>
        </div>)}
    </>
  );
}
