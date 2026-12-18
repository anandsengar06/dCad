import { useProgress } from "./ProgressBanner";
import { percentLabel, remainingLabel } from "../progressApi";

/** The status badge of a file being read: 'INGESTING 42 % - about 20 s left'. Real step counts when the server reports them,
 * otherwise an estimate worded 'about'. */
export default function IngestStatus({ id, status }: { id: number; status: string }) {
  const { progress, localElapsedS, percent } = useProgress("upload", id, "ingest", true);
  const pct = percent;
  const left = remainingLabel(progress, localElapsedS, "ingest", percent);
  return (
    <span data-testid="ingest-status" style={{ display: "inline-grid", gap: 4 }}>
      <span className={"badge " + status}>{status.replace("_", " ")} {percentLabel(pct)}</span>
      <span role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct.pct} style={{ display: "block", minWidth: 120, height: 4, background: "var(--line2)", borderRadius: 2, overflow: "hidden" }}><span style={{ width: `${pct.pct}%`, display: "block", height: "100%", background: "var(--ink, #111)", transition: "width .4s" }} /></span>
      {left && <span className="muted" style={{ fontSize: 12 }}>{left}</span>}
    </span>);
}
