import { useState } from "react";
import { Link } from "react-router-dom";
import type { Finding } from "../api";
import { ruleLine, type IssueGroup } from "./issues";
import { tabFor } from "./plain";

/** What the person reads under the action card: one plain sentence and the fix per part and kind of problem. The rule ids and numbers are in
 *  the small line (and the tooltip lists every merged finding with its own text). Clicking an issue highlights the part in 3D and shows the
 *  measured spot when the finding carries a location. */
export default function Issues({ groups, partName, did, active, onPick, pass }: { groups: IssueGroup[]; partName: (p: string) => string; did: number; active: string | null; onPick: (g: IssueGroup) => void; pass: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? groups : groups.slice(0, 6);
  const parts: { part: string | null; items: IssueGroup[] }[] = [];
  for (const g of shown) { const last = parts[parts.length - 1]; if (last && last.part === g.part_no) last.items.push(g); else parts.push({ part: g.part_no, items: [g] }); }
  const fails = groups.filter((g) => g.level === "FAIL").length, warns = groups.length - fails;
  return (
    <section className="ws-issues" aria-labelledby="iss-h" data-testid="issues">
      <h2 id="iss-h">{groups.length === 0 ? "No problems found" : `${groups.length} thing${groups.length === 1 ? "" : "s"} to look at`}</h2>
      <p className="muted" style={{ marginTop: -4, fontSize: 13 }}>{fails} to fix, {warns} to review, {pass} checks passed. Click one to see the part in 3D.</p>
      {parts.map((p, i) => (
        <div key={i} className="ws-igroup">
          <div className="ws-ihead">{p.part ? partName(p.part) : "Whole design"}</div>
          {p.items.map((g) => (
            <div key={g.key} className={"ws-issue " + g.level + (active === g.key ? " on" : "")} data-testid="issue-group" data-level={g.level} data-part={g.part_no ?? ""} data-count={g.count}>
              <button className="ws-ibtn" aria-pressed={active === g.key} onClick={() => onPick(g)} title={g.rules.map((r) => `${r.rule_id ?? r.check}: ${r.message}`).join("\n")}>
                <span className={"badge " + (g.level === "FAIL" ? "FAIL" : "WARN")}>{g.level === "FAIL" ? "FIX" : "REVIEW"}</span>
                <span className="ws-itext"><span className="ws-ihl" data-testid="issue-headline">{g.headline}</span>
                  {g.fix && <span className="ws-ifix" data-testid="issue-fix">How to fix it: {g.fix}</span>}
                  <span className="ws-irule" data-testid="issue-rule">{ruleLine(g)}{g.count > 1 ? ` · ${g.count} checks merged` : ""}{g.location_mm ? ` · measured at ${g.location_mm.map((v) => Math.round(v)).join(", ")} mm` : ""}</span>
                </span>
              </button>
              <Link className="ws-idet" to={`/designs/${did}?full=1&tab=${tabFor({ check: g.rules[0].check, rule_id: g.rules[0].rule_id } as Finding)}`}>Details</Link>
            </div>
          ))}
        </div>
      ))}
      {groups.length > 6 && <button className="sm-link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${groups.length}`}</button>}
      <div className="sm-links"><Link className="sm-link" to={`/designs/${did}?full=1&tab=validation`}>See every check, including the {pass} that passed</Link></div>
    </section>
  );
}
