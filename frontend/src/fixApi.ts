// Fix-it buttons (docs/FIX_IT.md): what DroneCAD can fix itself on a design version, the preview of exactly what changes, and the corrected
// copy it makes as a NEW version (the upload and the current version are never changed). Pure helpers at the bottom are unit tested
// (scripts/test-fixit.mjs).
import type { Finding } from "./api";

export interface FixChange { option: string; label: string; old: unknown; new: unknown; unit: string | null; text: string }
export interface Fix {
  fix_id: string; kind: "accept_supports" | "segments_auto" | "ballast" | string; title: string; changes: FixChange[]; why: string; value_source: string;
  note?: string; changes_geometry: boolean; clears: { check: string; part_no: string | null }; rule_id: string | null; rule_version: number | null;
  check: string; part_no: string | null; status: "FAIL" | "WARN"; finding: string;
}
export interface NoFix { check: string; part_no: string | null; rule_id: string | null; status: "FAIL" | "WARN"; code: string; reason: string }
export interface FixView {
  design_id: number; number: number; method: string; basis: string; fixes: Fix[]; unavailable: NoFix[];
  fix_all: { fix_ids: string[]; left_out: { fix_id: string; reason: string }[] }; counts: { PASS: number; WARN: number; FAIL: number }; disclaimer: string;
}
export interface FixResult {
  design_id: number; number: number; of_design_id: number; of_number: number; note: string; status: string; ready: boolean; disclaimer: string;
  fixes: { fix_id: string; title: string; rule_id: string | null; cleared: boolean | null; was?: string | null; now?: string; still?: string[] }[];
  fixed?: number; not_cleared?: number; before?: { PASS: number; WARN: number; FAIL: number }; after?: { PASS: number; WARN: number; FAIL: number };
  error?: { code: string; message: string; hint: string } | null;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) {
    let err: { code: string; message: string; hint: string } = { code: "", message: r.statusText, hint: "" };
    try { const j = await r.json(); err = typeof j.detail === "string" ? { code: "", message: j.detail, hint: "" } : { code: j.detail?.code ?? "", message: j.detail?.message ?? JSON.stringify(j.detail), hint: j.detail?.hint ?? "" }; } catch { /* ignore */ }
    if (r.status === 401) window.dispatchEvent(new CustomEvent("dronecad:auth"));
    throw { status: r.status, ...err };
  }
  return r.json() as Promise<T>;
}

export const fixApi = {
  fixes: (did: number) => req<FixView>(`/api/designs/${did}/fixes`),
  apply: (did: number, fix_ids: string[], basis: string, created_by: string) =>
    req<{ design: { id: number; number: number; status: string; previous_design_id: number }; note: string }>(`/api/designs/${did}/fixes/apply`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fix_ids, basis, created_by }) }),
  result: (did: number) => req<FixResult>(`/api/designs/${did}/fix-result`),
};

/** Same topic rule as the Simple issue list (src/simple/issues.ts topicOf), so a fix lands on the line that shows its finding. */
export function topicOf(check: string): string {
  const t = check.includes(".") ? check.slice(check.indexOf(".") + 1) : check;
  if (t === "foam_wall" || t === "wall" || t === "min_wall" || t === "wall_thickness") return "wall";
  if (t === "shut_off" || t === "parting") return "parting";
  return t;
}

/** The fixes for one issue line (part + topic). A fix that clears a check on any part (segments, ballast) matches by topic alone. */
export function fixesFor(view: FixView | undefined, part_no: string | null, topic: string): Fix[] {
  if (!view) return [];
  return view.fixes.filter((f) => topicOf(f.check) === topic && (f.clears.part_no === null ? true : f.part_no === part_no));
}

/** The fixes for one finding row of the full design page. */
export function fixesForFinding(view: FixView | undefined, f: Finding): Fix[] {
  if (!view) return [];
  // an improvement (round nose) hangs on its PASS row; every other fix only on a FAIL / WARN row
  return view.fixes.filter((x) => (f.status !== "PASS" || x.kind === "round_nose") && x.check === f.check && (x.clears.part_no === null ? true : x.part_no === f.part_no));
}

/** "Corrected copy of v1: 2 problems fixed, 3 left" (left = issue lines still shown on the new version). */
export function resultLine(r: FixResult, left: number): string {
  if (!r.ready) return `Corrected copy of v${r.of_number}: being made and checked again...`;
  const n = r.fixed ?? 0;
  return `Corrected copy of v${r.of_number}: ${n} problem${n === 1 ? "" : "s"} fixed, ${left} left`;
}

/** Plain sentences for each fix that did NOT clear its finding (never hidden). */
export function notCleared(r: FixResult): string[] {
  return r.fixes.filter((f) => f.cleared === false).map((f) => {
    const moved = f.was && f.now && f.was !== f.now ? ` It is now ${f.now === "WARN" ? "a warning" : f.now} instead of ${f.was === "FAIL" ? "a failure" : f.was}, but still open` : "";
    return `"${f.title}" did not clear the problem.${moved}${f.still && f.still.length ? `${moved ? "" : " Still open"}: ${f.still[0]}` : moved ? "." : ""}`;
  });
}
