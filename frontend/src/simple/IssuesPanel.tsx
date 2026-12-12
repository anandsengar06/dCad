import { useState } from "react";
import { Link } from "react-router-dom";
import type { Finding } from "../api";
import { ruleLine, type IssueGroup } from "./issues";
import { tabFor } from "./plain";
import { fixesFor, type FixView } from "../fixApi";
import { FixButton } from "./FixIt";

/** What the person reads under the action card: one plain sentence and what to do about it, per part and kind of problem. Rule ids, versions and
 *  numbers are under each issue's Details (every merged finding keeps its own rule id and text there). Clicking an issue highlights the part in 3D
 *  and shows the measured spot when the finding carries a location. */
export default function Issues({ groups, partName, did, active, onPick, pass, fixes, onFix }: { groups: IssueGroup[]; partName: (p: string) => string; did: number; active: string | null; onPick: (g: IssueGroup) => void; pass: number;
  fixes?: FixView; onFix?: (ids: string[], all?: boolean) => void }) {
  const [all, setAll] = useState(false);
  const shown = all ? groups : groups.slice(0, 3);
  const parts: { part: string | null; items: IssueGroup[] }[] = [];
  for (const g of shown) { const last = parts[parts.length - 1]; if (last && last.part === g.part_no) last.items.push(g); else parts.push({ part: g.part_no, items: [g] }); }
  const fails = groups.filter((g) => g.level === "FAIL").length, warns = groups.length - fails;
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  return (
    <section className="ws-issues" aria-labelledby="iss-h" data-testid="issues">
      <h2 id="iss-h">{groups.length === 0 ? "No problems found" : [fails ? `${plural(fails, "problem")} to fix` : "", warns ? `${warns} to review` : ""].filter(Boolean).join(", ")}</h2>
      {groups.length > 0 && <p className="muted" style={{ marginTop: -4, fontSize: 13 }}>Click one to see the part in 3D.{fixes && fixes.fixes.length > 0 ? " Fix it makes a corrected copy as a new version; nothing changes before you confirm." : ""}</p>}
      {fixes && onFix && fixes.fix_all.fix_ids.length >= 2 && <button className="fx-btn fx-all" data-testid="fix-all" onClick={() => onFix(fixes.fix_all.fix_ids, true)}>Fix all that can be fixed ({fixes.fix_all.fix_ids.length})</button>}
      {parts.map((p, i) => (
        <div key={i} className="ws-igroup">
          <div className="ws-ihead">{p.part ? partName(p.part) : "Whole design"}</div>
          {p.items.map((g) => (
            <div key={g.key} className={"ws-issue " + g.level + (active === g.key ? " on" : "")} data-testid="issue-group" data-level={g.level} data-part={g.part_no ?? ""} data-count={g.count}>
              <button className="ws-ibtn" aria-pressed={active === g.key} onClick={() => onPick(g)} title={g.rules.map((r) => `${r.rule_id ?? r.check}: ${r.message}`).join("\n")}>
                <span className={"badge " + (g.level === "FAIL" ? "FAIL" : "WARN")}>{g.level === "FAIL" ? "FIX" : "REVIEW"}</span>
                <span className="ws-itext"><span className="ws-ihl" data-testid="issue-headline">{g.headline}</span>
                  <span className="ws-ifix" data-testid="issue-fix"><b>What to do:</b> {g.todo}</span>
                </span>
              </button>
              {onFix && fixesFor(fixes, g.part_no, g.topic).length > 0 && <div className="fx-row ws-ifixrow"><FixButton fixes={fixesFor(fixes, g.part_no, g.topic)} onOpen={(ids) => onFix(ids)} />
                <span className="muted" style={{ fontSize: 12 }}>DroneCAD can do this for you: preview first.</span></div>}
              <details className="ws-idetail">
                <summary>Details</summary>
                <div className="ws-irule" data-testid="issue-rule">{ruleLine(g)}{g.count > 1 ? ` · ${g.count} checks merged` : ""}{g.location_mm ? ` · measured at ${g.location_mm.map((v) => Math.round(v)).join(", ")} mm` : ""}</div>
                <Link className="ws-idet" to={`/designs/${did}?full=1&tab=${tabFor({ check: g.rules[0].check, rule_id: g.rules[0].rule_id } as Finding)}`}>Open the full check</Link>
              </details>
            </div>
          ))}
        </div>
      ))}
      {groups.length > 3 && <button className="sm-link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${groups.length}`}</button>}
      <div className="sm-links"><Link className="sm-link" to={`/designs/${did}?full=1&tab=validation`}>All checks, including the {pass} that passed</Link></div>
    </section>
  );
}
