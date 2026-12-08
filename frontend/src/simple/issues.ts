// Groups the findings of a design for the Simple workspace. Pure and deterministic: the same findings always give the same groups, in the
// same order, with the same words. Nothing is invented: every number in a headline is read from a finding's own message, every group keeps
// the rule id / version / check name of EVERY finding it merged (shown in a small line and on hover), and when a message does not match a
// known shape the finding's own text is used as the headline.
import type { Finding } from "../api";

export type Level = "FAIL" | "WARN";
export interface RuleRef { rule_id: string | null; rule_version: number | null; check: string; message: string; status: "FAIL" | "WARN" }
export interface IssueGroup {
  key: string; part_no: string | null; topic: string; level: Level;
  headline: string;          // one plain sentence, no rule ids
  fix: string;               // the suggested fix of the strictest finding, in plain words ('' when the finding carries none)
  todo: string;              // what the person should DO: the fix when there is one, else a generic step for the topic (never a made-up number)
  rules: RuleRef[];          // every merged finding (rule id, version, check, original message)
  count: number;             // how many findings were merged
  location_mm: number[] | null;  // the first measured spot any merged finding carries
}

/** 'mould.foam_wall' and 'dfm.wall' both say "the wall is too thin", so they are one topic; likewise the two undercut, two draft and two
 *  parting-line checks. Anything else is its own topic (the check name after the first dot). */
export function topicOf(check: string): string {
  const t = check.includes(".") ? check.slice(check.indexOf(".") + 1) : check;
  if (t === "foam_wall" || t === "wall" || t === "min_wall" || t === "wall_thickness") return "wall";
  if (t === "shut_off" || t === "parting") return "parting";
  return t;
}

const num = (s: string | undefined) => (s === undefined ? null : Number(s));
const fmt = (v: number) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1).replace(/\.0$/, "") : v.toFixed(2).replace(/0$/, "").replace(/\.0$/, ""));
/** Plain-word cleanup of a suggested fix: '>=' -> 'at least', supplier remarks and doubled spaces removed. Same meaning, no new advice. */
export function plainFix(s: string): string {
  const t = s.replace(/>=\s*/g, "at least ").replace(/<=\s*/g, "at most ").replace(/\s*\(supplier data\)/gi, "").replace(/\s+/g, " ").trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
}
/** The finding's own message without the leading 'PART-NO: ' (the part is named by the group) and without a '(process)' tag. */
export function bareMessage(f: Finding): string {
  let m = f.message;
  if (f.part_no && m.startsWith(f.part_no + ":")) m = m.slice(f.part_no.length + 1).trim();
  return m.replace(/^\([a-z_]+\):\s*/, "").replace(/^\(([a-z_]+)\)\s*/, "");
}
const stripProc = (m: string) => m.replace(/^\([^)]*\):\s*/, "").replace(/^[A-Z0-9-]+ \([^)]*\):\s*/, "");

/** The sentence a topic gets. `msgs` are the bare messages of the merged findings of that part and topic, strictest first. */
function sentence(topic: string, part: string, msgs: string[]): string | null {
  const all = msgs.map(stripProc);
  if (topic === "wall") {
    const have = all.map((m) => /([\d.]+) mm \(10th percentile\) is below[^.]*?minimum ([\d.]+) mm/.exec(m)).filter(Boolean) as RegExpExecArray[];
    if (have.length) {
      const thin = Math.min(...have.map((m) => Number(m[1])));
      const need = Math.max(...have.map((m) => Number(m[2])));
      return `${part} is too thin: ${fmt(thin)} mm, needs at least ${fmt(need)} mm.`;
    }
  }
  if (topic === "cg_envelope") {          // balance (BAL-CG-001): the numbers are read from the finding's own text
    const m = all.map((x) => /CG at ([\d.]+)% MAC.*?allowed ([\d.]+)-([\d.]+)% MAC/.exec(x)).find(Boolean);
    if (m) return `The centre of gravity is at ${m[1]}% of the wing's mean chord; the allowed range is ${m[2]}% to ${m[3]}%.`;
  }
  if (topic === "undercut") {
    const ids = new Set<string>(); let more = 0;
    for (const m of all) { for (const x of m.matchAll(/\bUC-\d+\b/g)) ids.add(x[0]); const k = /and (\d+) more/.exec(m); if (k) more += Number(k[1]); }
    const n = ids.size + more;
    if (n > 0) return `${part} has ${n} undercut${n === 1 ? "" : "s"} that need${n === 1 ? "s" : ""} a side action in the tool.`;
    return `${part} has undercuts that need a side action in the tool.`;
  }
  if (topic === "draft") {
    const ids = new Set<string>(); let more = 0;
    for (const m of all) { for (const x of m.matchAll(/\bDR-\d+\b/g)) ids.add(x[0]); const k = /and (\d+) more/.exec(m); if (k) more += Number(k[1]); }
    const n = ids.size + more;
    return n > 0 ? `${part} has ${n} area${n === 1 ? "" : "s"} with too little draft (under 1 degree) to release from the mould.` : `${part} has faces with too little draft to release from the mould.`;
  }
  if (topic === "parting") {
    const m = all.map((x) => /levels? vary by ([\d.]+) mm|Stepped parting line \(([\d.]+) mm\)/.exec(x)).find(Boolean);
    const v = m ? num(m[1] ?? m[2]) : null;
    return v !== null ? `${part} needs a stepped parting line (it steps ${fmt(v)} mm), so the tool needs shut-offs.` : `${part} needs a stepped parting line, so the tool needs shut-offs.`;
  }
  if (topic === "foam_uniformity") {
    const m = all.map((x) => /varies ([\d.]+):1/.exec(x)).find(Boolean);
    return m ? `${part} has uneven wall thickness (thickest to thinnest is ${fmt(Number(m[1]))} to 1).` : `${part} has uneven wall thickness.`;
  }
  if (topic === "sharp_corner") {
    const m = all.map((x) => /(\d+) sharp inside edges/.exec(x)).find(Boolean);
    return m ? `${part} has ${m[1]} sharp inside edge${m[1] === "1" ? "" : "s"} without a rounded corner.` : `${part} has sharp inside corners.`;
  }
  return null;
}

/** Generic next steps for a topic whose finding carries no suggested fix of its own. They repeat what the rule says in other words and invent no number. */
const TODO: Record<string, string> = {
  wall: "Thicken the wall in your CAD to at least the minimum, then drop the file again.",
  undercut: "Change the shape so the tool opens without a side action, or accept a costlier tool.",
  draft: "Add draft (a slight taper) to the faces so the part releases from the mould.",
  parting: "Keep the parting line flat, or plan shut-offs in the tool.",
  foam_uniformity: "Make the wall thickness more even.",
  sharp_corner: "Round the sharp inside corners in your CAD.",
};
export const GENERIC_TODO = "Ask an engineer to look at this one. Details shows what was measured.";

const ORDER: Record<Level, number> = { FAIL: 0, WARN: 1 };
/** `nameOf` gives the person-readable name of a part number ('Lower shell'). Whole-design findings (no part) are grouped under null. */
export function groupFindings(findings: Finding[], nameOf: (partNo: string) => string): IssueGroup[] {
  const by = new Map<string, Finding[]>();
  for (const f of findings) {
    if (f.status === "PASS") continue;
    const k = `${f.part_no ?? ""}|${topicOf(f.check)}`;
    (by.get(k) ?? by.set(k, []).get(k)!).push(f);
  }
  const out: IssueGroup[] = [];
  for (const [key, fs] of by) {
    const sorted = [...fs].sort((a, b) => Number(a.status === "WARN") - Number(b.status === "WARN"));   // failures first: the strictest finding speaks
    const level: Level = sorted[0].status === "FAIL" ? "FAIL" : "WARN";
    const part = sorted[0].part_no;
    const topic = topicOf(sorted[0].check);
    const who = part ? nameOf(part) : "The whole design";
    const msgs = sorted.map(bareMessage);
    const headline = sentence(topic, who, msgs) ?? (part ? `${who}: ${stripProc(msgs[0])}` : stripProc(msgs[0]));
    const strict = sorted.find((f) => f.suggested_fix) ?? sorted[0];
    const withFix = level === "FAIL" ? sorted.filter((f) => f.status === "FAIL" && f.suggested_fix) : sorted.filter((f) => f.suggested_fix);
    // for walls the fix of the strictest limit (largest minimum) is the one to follow
    let fixFrom = strict;
    if (topic === "wall" && withFix.length > 1) {
      const need = (f: Finding) => Number(/minimum ([\d.]+) mm/.exec(f.message)?.[1] ?? 0);
      fixFrom = [...withFix].sort((a, b) => need(b) - need(a))[0];
    }
    const seen = new Set<string>();
    const rules: RuleRef[] = [];
    for (const f of sorted) {
      const id = `${f.rule_id}|${f.rule_version}|${f.check}|${f.message}`;
      if (seen.has(id)) continue; seen.add(id);
      rules.push({ rule_id: f.rule_id, rule_version: f.rule_version, check: f.check, message: f.message, status: f.status as Level });
    }
    out.push({ key, part_no: part, topic, level, headline, fix: plainFix(fixFrom.suggested_fix), todo: plainFix(fixFrom.suggested_fix) || TODO[topic] || GENERIC_TODO, rules, count: fs.length, location_mm: sorted.find((f) => f.location_mm)?.location_mm ?? null });
  }
  return out.sort((a, b) => ORDER[a.level] - ORDER[b.level] || Number(a.part_no === null) - Number(b.part_no === null) || (a.part_no ?? "").localeCompare(b.part_no ?? "") || a.topic.localeCompare(b.topic));
}

/** Worst level per part number (FAIL > WARN); parts not in the map passed every check that mentions them. */
export function partLevels(groups: IssueGroup[]): Record<string, Level> {
  const o: Record<string, Level> = {};
  for (const g of groups) if (g.part_no && (o[g.part_no] !== "FAIL")) o[g.part_no] = g.level === "FAIL" ? "FAIL" : o[g.part_no] ?? "WARN";
  return o;
}

/** 'MLD-FOAM-001 v1, DFM-PRC-EPP v1' for the small line under a headline (unique, in order of first appearance). */
export function ruleLine(g: IssueGroup): string {
  const ids: string[] = [];
  for (const r of g.rules) { const s = r.rule_id ? `${r.rule_id}${r.rule_version ? " v" + r.rule_version : ""}` : r.check; if (!ids.includes(s)) ids.push(s); }
  return ids.join(" · ");
}
