// Plain words for the monthly quantity (docs/MONTHLY_QUANTITY.md). Pure functions, no React; unit tested on a real server answer
// (scripts/test-quantity.mjs, fixture scripts/fixtures/monthly_quantity_view.json).
import type { QtyPart, QtyRec } from "../quantityApi";

/** What a person typed in "How many per month?" -> a whole positive count, or null (empty or not a number). "1,000" and "1 000" are 1000. */
export function parseCount(text: string): number | null {
  const t = text.replace(/[\s,_']/g, "");
  if (!/^\d+$/.test(t)) return null;
  const n = Number(t);
  return n > 0 && Number.isSafeInteger(n) ? n : null;
}

/** The technique DroneCAD will actually generate for this recommendation (the stand-in when the recommended one has no generator yet). */
export const makeWithId = (r: QtyRec): string | null => r.make_with?.id ?? null;

/** One line when the person's choice is not the recommendation; null when it follows it. The server records the override with the name. */
export function overrideWords(r: QtyRec | null | undefined, chosenId: string, chosenLabel: string): string | null {
  if (!r || !chosenId) return null;
  if (chosenId === r.technique.id || chosenId === r.make_with?.id) return null;
  if (r.composite && !r.composite.above_limit && chosenId === r.composite.technique.id) return null;
  return `You chose ${chosenLabel} instead of ${r.technique.label} (recommended for about ${r.units_per_month.toLocaleString("en-GB")} a month, ${r.band.rule_id}). Your choice is kept and recorded with your name.`;
}

const PLURAL: Record<string, string> = { wing: "wings", tail: "tail surfaces", fuselage: "fuselage", control_surface: "control surfaces", fittings: "fittings",
  spar: "spars", rib_plate: "ribs and plates" };

/** The per-part recommendations of a project grouped by technique, in first-seen order: [{label, rule ids, part count, classes in words}].
 *  Parts with no recommendation (no part class) are counted separately. */
export function groupByTechnique(parts: QtyPart[]): { groups: { technique: string; label: string; ruleId: string; bandRuleId: string; count: number; classes: string }[]; uncovered: number } {
  const map = new Map<string, { technique: string; label: string; ruleId: string; bandRuleId: string; count: number; cls: string[] }>();
  let uncovered = 0;
  for (const p of parts) {
    const r = p.recommendation;
    if (!r) { uncovered++; continue; }
    const g = map.get(r.technique.id) ?? { technique: r.technique.id, label: r.technique.label, ruleId: r.technique.rule_id, bandRuleId: r.band.rule_id, count: 0, cls: [] };
    g.count++;
    const w = PLURAL[r.part_class] ?? r.part_class;
    if (!g.cls.includes(w)) g.cls.push(w);
    map.set(r.technique.id, g);
  }
  return { groups: [...map.values()].map(({ cls, ...g }) => ({ ...g, classes: cls.join(", ") })), uncovered };
}
