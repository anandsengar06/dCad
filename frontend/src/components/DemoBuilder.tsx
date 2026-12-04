import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useState } from "react";
import { demoApi } from "../demoApi";
import { can, useMe } from "../auth";

/** The demo project's state, the create / resume / reset buttons and the build progress ('Step n/m: ...'). */
export function useDemo() {
  return useQuery({ queryKey: ["demo"], queryFn: demoApi.state, refetchInterval: (q) => (q.state.data?.state === "building" ? 1000 : 5000) });
}

export function DemoButton({ label = "Create the demo project", testid = "create-demo" }: { label?: string; testid?: string }) {
  const { data } = useDemo(); const qc = useQueryClient(); const { data: me } = useMe();
  const [err, setErr] = useState("");
  const ok = can(me, "generate_design") && can(me, "upload") && can(me, "edit_point_masses");
  if (data?.state === "ready") return <Link className="btn accent" to="/demo" data-testid={testid}>Open the demo project</Link>;
  const busy = data?.state === "building";
  const go = async () => { setErr(""); try { await demoApi.create(); qc.invalidateQueries({ queryKey: ["demo"] }); } catch (e) { setErr((e as Error).message); } };
  return <>
    <button className="accent" data-testid={testid} disabled={busy || !ok} title={ok ? "" : "Needs a role that can upload, generate designs and edit point masses"} onClick={go}>
      {busy ? "Building the demo project..." : data?.state === "failed" || data?.state === "incomplete" ? "Resume building the demo project" : label}</button>
    {err && <div className="alert bad" role="alert" style={{ marginTop: 8 }}>{err}</div>}
  </>;
}

export function DemoProgress() {
  const { data } = useDemo();
  if (!data) return null;
  const p = data.progress;
  if (data.state === "failed") return <div className="alert bad" role="alert" data-testid="demo-error"><b>{data.error?.code}</b>: {data.error?.message}<br />{data.error?.hint}</div>;
  if (data.state !== "building") return null;
  const total = p.total ?? data.steps_total;
  return (
    <div className="progress-banner" role="status" aria-live="polite" data-testid="demo-progress">
      <div className="pb-line"><span className="pb-spin" aria-hidden="true" /><span className="pb-text">{p.stage ?? "Starting..."} - elapsed {Math.round(p.elapsed_s)} s</span></div>
      <div className="pb-bar" aria-hidden="true"><div className="pb-fill" style={{ width: `${Math.min(100, (100 * p.step) / Math.max(1, total))}%` }} /></div>
      <div className="pb-note">Made with the real generators and the real rule set. It takes about two minutes. You can leave this page; it keeps going.</div>
    </div>
  );
}

/** Banner on the Projects page: offer (no demo yet), progress, or a link to the demo. */
export function DemoBanner({ hasRealProjects }: { hasRealProjects: boolean }) {
  const { data } = useDemo();
  if (!data) return null;
  if (data.state === "ready" && hasRealProjects) return <div className="section"><Link to="/demo" data-testid="demo-link">Demo project and guided tour</Link></div>;
  if (data.state === "ready") return null;
  return (
    <div className="card demo-banner" data-testid="demo-banner">
      <div className="eyebrow">{hasRealProjects ? "Sample project" : "New here?"}</div>
      <b>See what every feature makes, with sample parts</b>
      <p className="muted" style={{ margin: "6px 0 10px" }}>One click builds a complete mini aircraft with the real generators: wing, fuselage, bay, mounts, harness and more. It is marked DEMO, can never be released, and can be deleted at any time.</p>
      <div className="row"><DemoButton /> <Link to="/demo">What is this?</Link></div>
      <DemoProgress />
    </div>
  );
}

export const DemoBadge = () => <span className="chip warn demo-badge" data-testid="demo-badge" title="Sample data from illustrative inputs. Never released.">DEMO</span>;
export const DemoNotice = () => <div className="alert warn" data-testid="demo-notice"><b>DEMO</b> - sample data from illustrative inputs ("illustrative, not datasheet data"). It cannot be released and is not part of your real numbers.</div>;
