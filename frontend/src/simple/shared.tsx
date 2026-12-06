import { Link } from "react-router-dom";
import type { PlainError } from "./plain";
import "./simple.css";

/** CODE + message + hint, led by one plain sentence. `children` are the fix buttons (always at least one: no dead ends). */
export function PlainErrorBox({ err, children, testid = "plain-error" }: { err: PlainError; children?: React.ReactNode; testid?: string }) {
  return (
    <div className="sm-err" role="alert" data-testid={testid}>
      <div className="lead">{err.lead}</div>
      {err.code && <div className="code" data-testid="err-code">{err.code}</div>}
      {err.message && <div className="detail">{err.message}</div>}
      {err.hint && <div className="detail"><b>How to fix it:</b> {err.hint}</div>}
      {children && <div className="actions">{children}</div>}
    </div>
  );
}

const STEPS = ["Drop", "Check", "Make", "Download"] as const;
export function Steps({ now }: { now: 0 | 1 | 2 | 3 }) {
  return <ol className="sm-steps" aria-label="Steps">{STEPS.map((s, i) => <li key={s} className={i === now ? "now" : i < now ? "done" : ""} aria-current={i === now ? "step" : undefined}>{i + 1} {s}</li>)}</ol>;
}

export const RULE_NOTE = "Rule-checked only. These checks use the company rule set. They are not a structural analysis and not an airworthiness certification. Rule values are PLACEHOLDER until engineers release real ones.";
export function RuleNote() { return <p className="sm-note" data-testid="rule-note" role="note">{RULE_NOTE}</p>; }

export function BackHome() { return <p><Link to="/">&larr; Projects</Link></p>; }
