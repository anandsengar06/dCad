/** Pure helpers of shop-floor mode (no React, no three.js): unit label check (same rule as the server), progress, the next step to do,
 *  grouping by station and plain words for times. Unit tests: scripts/test-shopfloor.mjs. */
export const UNIT_RE = /^[A-Za-z0-9][A-Za-z0-9 ._/#-]{0,59}$/;

/** null when the label can be used, else the reason (the server refuses the same labels with SHOP_UNIT_REQUIRED / SHOP_BAD_UNIT). */
export function unitProblem(raw: string): string | null {
  const u = raw.trim();
  if (!u) return "Type the serial number or batch label first.";
  if (!UNIT_RE.test(u)) return "Use 1 to 60 letters, digits, spaces or . _ / # - and start with a letter or digit.";
  return null;
}

export interface StepLike { id: string; station: { code: string; name: string } }
export interface TickLike { done: boolean }

/** n of N: only ticks of steps that exist now count (a tick of a step that is no longer in the list is not progress). */
export function progress(steps: StepLike[], state: Record<string, TickLike> | undefined): { done: number; total: number; pct: number; label: string } {
  const total = steps.length;
  const done = steps.filter((s) => state?.[s.id]?.done).length;
  const pct = total ? Math.round((done / total) * 100) : 0;
  return { done, total, pct, label: `${done} of ${total} step${total === 1 ? "" : "s"} done` };
}

/** The first step in assembly order that is not ticked, or null when all are done. */
export function nextStep<T extends StepLike>(steps: T[], state: Record<string, TickLike> | undefined): T | null {
  return steps.find((s) => !state?.[s.id]?.done) ?? null;
}

/** Steps grouped by station, keeping the assembly order. */
export function byStation<T extends StepLike>(steps: T[]): { code: string; name: string; steps: T[] }[] {
  const out: { code: string; name: string; steps: T[] }[] = [];
  for (const s of steps) {
    const last = out[out.length - 1];
    if (last && last.code === s.station.code) last.steps.push(s);
    else out.push({ code: s.station.code, name: s.station.name, steps: [s] });
  }
  return out;
}

/** Step time in plain words (seconds in, rounded). */
export function minutes(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s) || s <= 0) return "";
  if (s < 60) return `about ${Math.max(1, Math.round(s))} s`;
  const m = s / 60;
  return `about ${m < 10 ? (Math.round(m * 2) / 2).toString() : Math.round(m).toString()} min`;
}

/** "12 Dec 2026, 14:05" in the browser's time zone, from an ISO time. */
export function when(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
