import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { qtyApi, type QtyRec, type QtyView } from "../quantityApi";
import { UPLOAD_CLASS } from "../techniquesApi";
import { groupByTechnique, parseCount } from "./qtyWords";
import { parseError } from "./plain";
import { PlainErrorBox } from "./shared";

/** The project's monthly quantity for one Simple screen: the stored view, and the recommendation for one part type (docs/MONTHLY_QUANTITY.md).
 *  Not set (or an older server without the endpoint) = units null: everything behaves exactly as before. */
export function useProjectQuantity(pid: number | null | undefined, sourceClass: string | null) {
  const view = useQuery({ queryKey: ["monthly-quantity", pid], queryFn: () => qtyApi.view(pid!), enabled: !!pid, retry: false });
  const units = view.data?.quantity?.units_per_month ?? null;
  const comp = view.data?.quantity?.composite_units_per_month ?? 0;
  const cls = sourceClass ? UPLOAD_CLASS[sourceClass] ?? null : null;
  const rec = useQuery({ queryKey: ["monthly-quantity-rec", units, cls, comp], queryFn: () => qtyApi.recommend(units!, cls, comp), enabled: !!units && !!cls, retry: false });
  const r: QtyRec | null = rec.data?.recommendations[0] ?? null;
  return { view: view.data, units, rec: r, placeholder: !!rec.data?.placeholder, recError: rec.error, cls,
    loading: (!!pid && view.isLoading) || (!!units && !!cls && rec.isLoading) };
}

/** "How many per month?" - the one input. Saved on the project when the person presses Enter or leaves the field; empty = not set. */
export function QuantityInput({ pid, view, who }: { pid: number; view: QtyView | undefined; who: string }) {
  const qc = useQueryClient();
  const stored = view?.quantity?.units_per_month ?? null;
  const [text, setText] = useState(stored ? String(stored) : "");
  useEffect(() => { setText(stored ? String(stored) : ""); }, [stored]);
  const done = () => { qc.invalidateQueries({ queryKey: ["monthly-quantity", pid] }); qc.invalidateQueries({ queryKey: ["project", pid] }); };
  const save = useMutation({ mutationFn: (n: number) => qtyApi.set(pid, { units_per_month: n, composite_units_per_month: view?.quantity?.composite_units_per_month ?? 0, updated_by: who || "Anonymous" }), onSuccess: done });
  const clear = useMutation({ mutationFn: () => qtyApi.clear(pid), onSuccess: done });
  const n = parseCount(text);
  const bad = text.trim() !== "" && n === null;
  const commit = () => {
    if (text.trim() === "") { if (stored !== null) clear.mutate(); return; }
    if (n !== null && n !== stored) save.mutate(n);
  };
  const err = save.error ?? clear.error;
  return (
    <div className="qty-box" data-testid="qty-box">
      <label className="qty-in"><b>How many per month?</b>
        <input inputMode="numeric" value={text} placeholder="not set" aria-label="How many per month?" data-testid="qty-input" aria-invalid={bad}
          onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } }} />
        <span className="muted">aircraft</span>
        {(save.isPending || clear.isPending) && <span className="muted" role="status">saving...</span>}
      </label>
      {bad && <div className="muted qty-hint" role="alert">Type a whole number, for example 500.</div>}
      {stored === null && !bad && <div className="muted qty-hint" data-testid="qty-not-set">Not set: the way to make it is chosen as before. Type the number to let DroneCAD pick the process for that quantity.</div>}
      {err && <PlainErrorBox err={parseError(err, "The monthly quantity could not be saved.")} />}
    </div>);
}

/** The recommendation in one sentence, with the rule ids and the PLACEHOLDER note. */
export function QuantitySentence({ rec, placeholder, chosenNote }: { rec: QtyRec; placeholder: boolean; chosenNote?: string | null }) {
  return (
    <div className="qty-rec" data-testid="qty-rec">
      <p data-testid="qty-sentence">{rec.sentence}</p>
      {rec.note && <p className="muted" data-testid="qty-note">{rec.note}</p>}
      {rec.composite && <p className="muted" data-testid="qty-composite">{rec.composite.sentence}</p>}
      {chosenNote && <p className="qty-override" data-testid="qty-override">{chosenNote}</p>}
      {placeholder && <p className="muted qty-ph">Break points are PLACEHOLDER examples ({rec.band.rule_id}) until engineers set real ones.</p>}
    </div>);
}

/** Assemblies: the quantity and the process per kind of part, grouped (the full per-part table is on the project page). */
export function QuantityAssembly({ pid, who }: { pid: number; who: string }) {
  const { data: view, error } = useQuery({ queryKey: ["monthly-quantity", pid], queryFn: () => qtyApi.view(pid), retry: false });
  if (error) return null;           // an older server: nothing to show, nothing changes
  const g = view?.set ? groupByTechnique(view.parts) : null;
  return (
    <div className="qty-asm" data-testid="qty-assembly">
      <QuantityInput pid={pid} view={view} who={who} />
      {g && g.groups.length > 0 && <ul className="qty-groups" data-testid="qty-groups">
        {g.groups.map((x) => <li key={x.technique}><b>{x.label}</b> for {x.classes} <span className="muted">({x.count} part{x.count === 1 ? "" : "s"}, {x.bandRuleId}, {x.ruleId})</span></li>)}
        {g.uncovered > 0 && <li className="muted">{g.uncovered} part{g.uncovered === 1 ? "" : "s"} without a part type the quantity rules cover keep their proposed process.</li>}
      </ul>}
      {view?.set && <Link className="sm-link" to={`/projects/${pid}?qty=1`}>Why, per part</Link>}
    </div>);
}
