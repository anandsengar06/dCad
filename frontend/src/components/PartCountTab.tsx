import { useQuery } from "@tanstack/react-query";
import { remainingApi, PartCountGroup } from "../remainingApi";

function Section({ title, rows, id }: { title: string; rows: PartCountGroup[]; id: string }) {
  return (
    <div className="card" data-testid={id} style={{ padding: 12 }}>
      <b>{title}</b>
      {rows.length === 0 ? <div className="muted">Nothing found.</div> : (
        <ul>{rows.map((r, i) => <li key={i}>{r.message} <span className="muted">[{r.rule_id}]</span>{r.part_nos ? <> Parts: {r.part_nos.join(", ")}.</> : null}</li>)}</ul>)}
    </div>
  );
}

/** Part-count report: parts that could merge, handed parts that may be symmetric, variant families. Advice only (RMN-PCT-001). */
export default function PartCountTab({ did }: { did: number }) {
  const q = useQuery({ queryKey: ["part-count", did], queryFn: () => remainingApi.partCount(did) });
  const r = q.data;
  return (
    <div style={{ display: "grid", gap: 12 }} data-testid="part-count-tab">
      {q.error && <div className="alert bad" role="alert">{String((q.error as Error).message)}</div>}
      {r && (<>
        <div className="alert">{r.part_numbers} part numbers. {r.part_numbers_saved_if_merged} could be saved by merging near-identical parts. {r.note}</div>
        <Section id="pc-merge" title="Near-identical parts (one part number)" rows={r.merge_candidates} />
        <Section id="pc-sym" title="Left/right parts that may be symmetric (one part or mould)" rows={r.symmetry_candidates} />
        <Section id="pc-fam" title="Fastener and component variants to consolidate" rows={r.variant_families} />
        <div className="muted">{r.disclaimer}</div>
      </>)}
    </div>
  );
}
