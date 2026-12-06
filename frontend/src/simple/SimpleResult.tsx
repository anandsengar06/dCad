import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, Design, Finding } from "../api";
import { authApi } from "../auth";
import ReleasePanel from "../components/ReleasePanel";
import DownloadPackage from "../components/DownloadPackage";
import { workinstApi } from "../workinstApi";
import { productionApi } from "../productionApi";
import { designVerdict, fromDesign, releaseLine, tabFor } from "./plain";
import { usePack } from "./pack";
import { BackHome, PlainErrorBox, RuleNote, Steps } from "./shared";
import "./simple.css";

const ACTIVE = new Set(["QUEUED", "GENERATING"]);
const METHOD: Record<string, string> = { print: "3D printed", composite: "Composite", foam_plastic: "Foam core and plywood", epp_moulded: "EPP foam, moulded", hybrid: "Hybrid", metal: "Machined metal" };
const KIND: Record<string, string> = { print_segment: "Printed", spar_tube: "Bought", dowel_pin: "Bought", fastener: "Bought", component: "Bought", spar_sleeve: "Bought", skin: "Laminate", spar_cap: "Laminate", spar_web: "Laminate", rib: "Laminate",
  foam_core: "Foam", foam_shell: "EPP moulded", control_surface: "EPP moulded", root_fitting: "Plastic", hatch_cover: "Plastic" };
const g = (v: number | null | undefined) => (v == null ? "-" : v >= 1000 ? `${(v / 1000).toFixed(2)} kg` : `${v.toFixed(1)} g`);
const full = (did: number, tab?: string) => `/designs/${did}?full=1${tab ? "&tab=" + tab : ""}`;

function Making({ d }: { d: Design }) {
  const [t0] = useState(Date.now()); const [now, setNow] = useState(Date.now());
  useEffect(() => { const h = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(h); }, []);
  const s = Math.round((now - t0) / 1000);
  return (
    <div className="sm-wrap narrow" data-testid="simple-making">
      <Steps now={2} />
      <h1 className="sm-h1">Making your production files</h1>
      <div className="sm-prog" role="status" aria-live="polite">
        <div className="line" data-testid="making-text">{d.status === "QUEUED" ? "Waiting for a free worker to start" : "Building the parts, joints and checks"}... {s} s</div>
        <div className="bar" aria-hidden="true"><i className="run" /></div>
        <p className="muted" style={{ marginBottom: 0 }}>This normally takes 30 to 90 seconds. You can leave this page open; it moves on by itself. Then the pack for download is prepared.</p>
      </div>
      <RuleNote />
    </div>
  );
}

function Issue({ f, did }: { f: Finding; did: number }) {
  return (
    <div className="sm-issue" data-testid="issue">
      <span className={"badge " + f.status} title={f.status === "FAIL" ? "Must be fixed" : "To review"}>{f.status === "FAIL" ? "FIX" : "REVIEW"}</span>
      <div><div className="msg">{f.message}</div>
        <div className="rid" data-testid="issue-rule">{f.check}{f.rule_id ? ` · ${f.rule_id}${f.rule_version ? " v" + f.rule_version : ""}` : ""}</div></div>
      <div className="go">
        {f.part_no && <Link className="btn sm" to={`/designs/${did}/view?part=${f.part_no}`}>Show in 3D</Link>}
        <Link className="btn sm" to={full(did, tabFor(f))} data-testid="issue-open">Open details</Link>
      </div>
      {f.suggested_fix && f.status !== "PASS" && <div className="fix">How to fix it: {f.suggested_fix}</div>}
    </div>
  );
}

export default function SimpleResult() {
  const did = Number(useParams().did);
  const { data: d, error } = useQuery({ queryKey: ["design", did], queryFn: () => api.design(did), refetchInterval: (q) => (ACTIVE.has(q.state.data?.status ?? "") ? 1500 : false) });
  const ready = d?.status === "READY";
  const { data: proj } = useQuery({ queryKey: ["project", d?.project_id], queryFn: () => api.project(d!.project_id), enabled: !!d });
  const { data: rel } = useQuery({ queryKey: ["release", did], queryFn: () => authApi.release(did), enabled: ready });
  const pack = usePack(did, ready);
  const [allIssues, setAllIssues] = useState(false); const [allParts, setAllParts] = useState(false); const [showRel, setShowRel] = useState(false);
  if (error) return <div className="sm-wrap narrow"><BackHome /><PlainErrorBox err={{ lead: "This design could not be opened.", code: "", message: (error as any).message ?? String(error), hint: "It may have been deleted. Go back to Projects." }}><Link className="btn primary" to="/">Back to Projects</Link></PlainErrorBox></div>;
  if (!d) return <p className="muted" role="status">Loading...</p>;
  if (ACTIVE.has(d.status)) return <Making d={d} />;
  if (d.status === "FAILED") {
    const e = fromDesign(d) ?? { lead: "The production files could not be made.", code: "", message: "", hint: "" };
    return (
      <div className="sm-wrap narrow" data-testid="simple-failed">
        <BackHome /><Steps now={2} />
        <div className="sm-status bad"><span className="word">Can't be made</span><span className="why">DroneCAD stopped before the files were finished. Nothing was released and your CAD file is unchanged.</span></div>
        <PlainErrorBox err={e}>
          <Link className="btn primary" to={`/uploads/${d.upload_id}/design`} data-testid="fix-btn">Change how it is made and try again</Link>
          <Link className="btn" to={`/uploads/${d.upload_id}/confirm`}>Check the part again</Link>
          <Link className="btn" to={full(d.id)}>Technical details</Link>
        </PlainErrorBox>
        <RuleNote />
      </div>
    );
  }
  const sum = d.summary, parts = d.parts ?? [], finds = d.findings ?? [];
  const v = designVerdict(d);
  const fails = finds.filter((f) => f.status === "FAIL"), warns = finds.filter((f) => f.status === "WARN"), pass = finds.filter((f) => f.status === "PASS").length;
  const issues = [...fails, ...warns.sort((a, b) => Number(a.rule_id === null) - Number(b.rule_id === null))];
  const shownIssues = allIssues ? issues : issues.slice(0, 5);
  const sorted = [...parts].sort((a, b) => (a.item ?? "").localeCompare(b.item ?? "", undefined, { numeric: true }));
  const shownParts = allParts ? sorted : sorted.slice(0, 12);
  const why = v.key === "ready" ? (warns.length ? `Everything needed is made. ${warns.length} thing${warns.length === 1 ? "" : "s"} to review below.` : "Everything needed is made and every check passed.")
    : `${fails.length} check${fails.length === 1 ? "" : "s"} failed. The files are made, but fix these before you build.`;
  const placeholder = (rel?.blockers ?? []).some((b) => b.kind === "placeholder_rules");
  const blockers = (rel?.blockers ?? []).filter((b) => !b.kind.startsWith("missing")).map((b) => ({ fail_findings: "failed checks", stale_rules: "rules changed", placeholder_rules: "placeholder rule values", not_generated: "not generated" } as Record<string, string>)[b.kind] ?? b.kind);
  const isDemo = !!(proj as any)?.demo;
  const rl = rel ? releaseLine(rel.state, { blockers }) : releaseLine(d.state, {});
  const pk = pack.state;
  return (
    <div className="sm-wrap" data-testid="simple-result">
      <BackHome /><Steps now={3} />
      <div className={"sm-status " + v.tone} data-testid="verdict">
        <span className="word" data-testid="verdict-word">{v.text}</span>
        <span className="why">{why}<br /><span className="muted" style={{ fontSize: 13 }}>Design v{d.number}, {METHOD[d.method] ?? d.method}{sum ? `, ${sum.parts_count ?? parts.length} parts, about ${g(sum.panel_mass_kg * 1000)}` : ""}.{isDemo ? " DEMO data: it can never be released." : ""}</span></span>
      </div>
      <RuleNote />

      <section className="sm-panel" aria-labelledby="chk" data-testid="sec-check">
        <div className="sm-step">1 Check</div><h2 id="chk">{issues.length === 0 ? "No problems found" : `${issues.length} thing${issues.length === 1 ? "" : "s"} to look at`}</h2>
        <p className="muted" style={{ marginTop: -4 }}>{pass} checks passed, {warns.length} to review, {fails.length} to fix.</p>
        {shownIssues.map((f, i) => <Issue key={i} f={f} did={d.id} />)}
        {issues.length > 5 && <button className="sm-link" onClick={() => setAllIssues(!allIssues)}>{allIssues ? "Show fewer" : `Show all ${issues.length}`}</button>}
        <div className="sm-links"><Link className="sm-link" to={full(d.id, "validation")}>See every check, including the {pass} that passed</Link></div>
      </section>

      <section className="sm-panel" aria-labelledby="bld" data-testid="sec-build">
        <div className="sm-step">2 Build</div><h2 id="bld">Parts and materials</h2>
        <div style={{ overflowX: "auto" }}><table className="sm-parts" aria-label="Parts"><thead><tr><th>Part</th><th>Kind</th><th>Material</th><th className="num">Mass</th></tr></thead><tbody>
          {shownParts.map((p) => <tr key={p.part_no}><td><b>{p.label ?? p.part_no}</b>{p.qty > 1 ? ` x${p.qty}` : ""}<div className="muted" style={{ fontSize: 12 }}>{p.part_no}</div></td>
            <td>{KIND[p.kind] ?? p.kind}</td><td>{p.material_id.toUpperCase()}</td><td className="num">{g(p.mass_g)}</td></tr>)}
        </tbody></table></div>
        {sorted.length > 12 && <button className="sm-link" onClick={() => setAllParts(!allParts)}>{allParts ? "Show fewer parts" : `Show all ${sorted.length} parts`}</button>}
        {sum && <p className="muted" style={{ marginBottom: 0 }}>Total about {g(sum.panel_mass_kg * 1000)} ({g(sum.printed_mass_kg * 1000)} made, {g(sum.purchased_mass_kg * 1000)} bought). Estimates from rule values.</p>}
        <div className="sm-links">
          {(d.method === "print") && <Link className="btn sm" to={full(d.id, "plan")} data-testid="print-plan-btn">Print plan</Link>}
          <DownloadPackage url={workinstApi.exportUrl("design", d.id, undefined, "md")} label="Work instructions (.md)" className="btn sm" />
          <DownloadPackage url={productionApi.exportUrl("design", d.id, {}, "md")} label="Production plan (.md)" className="btn sm" />
          <Link className="btn sm" to={`/designs/${d.id}/view`}>Open in 3D</Link>
        </div>
      </section>

      <section className="sm-panel" aria-labelledby="exp" data-testid="sec-export">
        <div className="sm-step">3 Export</div><h2 id="exp">Production pack</h2>
        <div className="sm-pack">
          <p className="muted" style={{ margin: 0 }}>One zip with the parts (STEP, STL{d.method === "print" ? ", 3MF plates" : ""}), parts list (BOM), work instructions, quality plan, check report and the release record.{" "}
            {rel && rel.state !== "RELEASED" ? "It is marked DRAFT until it is released." : ""}</p>
          {pk.phase === "failed" && pk.error ? <PlainErrorBox err={pk.error}><button className="primary" onClick={pack.retry}>Try again</button><Link className="btn" to={full(d.id, "validation")}>Technical details</Link></PlainErrorBox> : <>
            <button className="primary sm-go huge" data-testid="download-pack" aria-describedby="pack-status" onClick={pack.download} disabled={pack.waiting}>
              {pack.waiting ? "Will download when ready..." : "Download production pack"}</button>
            <div id="pack-status" className="muted" role="status" aria-live="polite" data-testid="pack-status">
              {pk.phase === "preparing" && <>{pk.text}... {pk.seconds} s. You can click now; it downloads when it is ready.</>}
              {pk.phase === "ready" && <>Ready: {pk.filename}</>}
            </div></>}
        </div>
      </section>

      <section className="sm-panel" aria-labelledby="rel" data-testid="sec-release">
        <div className="sm-step">Release</div><h2 id="rel">Release</h2>
        <p data-testid="release-line" style={{ margin: "0 0 8px" }}>{rl}</p>
        {placeholder && <p className="muted" style={{ fontSize: 13, margin: "0 0 8px" }}>Rule values are still PLACEHOLDER, so the release is blocked until engineers release the real ones (or an approver waives it with a reason).</p>}
        <button aria-expanded={showRel} onClick={() => setShowRel(!showRel)} data-testid="release-toggle">{showRel ? "Hide the release panel" : "Open the release panel"}</button>
        {showRel && <div style={{ marginTop: 14 }}><ReleasePanel did={d.id} exportUrl={api.exportUrl(d.id)} /></div>}
      </section>

      <details className="sm-more" data-testid="more">
        <summary>More</summary>
        <div className="sm-links">
          <Link className="btn" to={full(d.id)} data-testid="more-full">Open every tab (full design page)</Link>
          <Link className="btn" to={`/uploads/${d.upload_id}/design`}>Make it another way</Link>
          <Link className="btn" to={`/projects/${d.project_id}`}>Project files</Link>
          <Link className="btn" to={`/designs/${d.id}/payload`}>Payload swap</Link>
        </div>
      </details>
    </div>
  );
}
