// Plain words for the revision comparison (docs/REMEMBER_DECISIONS.md). Pure: unit tested in scripts/test-remember.mjs on a real server answer.
import type { RevDiff, RevStatus } from "../api";
import { partWords } from "./plain";

const trim = (s: string) => (s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s);
const num = (v: unknown, d = 1) => (typeof v === "number" ? (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en") : trim(v.toFixed(d))) : String(v ?? "-"));

/** One plain line per difference, from the server's numbers (never invented). */
export function diffWords(d: RevDiff): string {
  if (d.what === "volume") return `volume ${num(Number(d.source) / 1000, 2)} → ${num(Number(d.new) / 1000, 2)} cm³${d.change_pct != null ? ` (${d.change_pct > 0 ? "+" : ""}${num(d.change_pct, 0)} %)` : ""}`;
  if (d.what === "surface area") return `surface ${num(Number(d.source) / 100, 1)} → ${num(Number(d.new) / 100, 1)} cm²`;
  if (d.what.startsWith("size ")) return `${d.what} ${num(d.source, 1)} → ${num(d.new, 1)} mm`;
  if (d.what === "position") return d.moved_mm != null ? `moved ${num(d.moved_mm, 1)} mm` : "moved";
  if (d.what === "units") return "the units look different";
  if (d.what === "kind") return `was ${d.source}, now ${d.new}`;
  if (d.what === "detected part type") return `detected as ${partWords(String(d.new))}, was ${partWords(String(d.source))}`;
  if (d.what === "fingerprint") return d.note || "no stored fingerprint to compare";
  return `${d.what} changed`;
}

/** "21 parts same as rev 3 — answers carried over · 2 changed · 1 new · 1 removed" as separate pieces (the UI colours them). */
export function summaryParts(c: Record<RevStatus, number>, rev: number): string[] {
  const out = [`${c.same} part${c.same === 1 ? "" : "s"} same as rev ${rev} — answers carried over`];
  if (c.changed) out.push(`${c.changed} changed`);
  if (c.new) out.push(`${c.new} new`);
  if (c.removed) out.push(`${c.removed} removed`);
  return out;
}
