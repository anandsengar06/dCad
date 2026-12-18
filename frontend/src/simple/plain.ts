// Plain-language helpers for Simple mode. Every message keeps its CODE and hint (traceable to the server / rule); this file only adds a
// short sentence in front. Nothing here decides anything: it words what the server already said.
import { allFindings, type Design, type Finding, type Upload } from "../api";

export interface PlainError { lead: string; code: string; message: string; hint: string }

const LEAD: Record<string, string> = {
  NOT_STEP: "This file is not a STEP file that DroneCAD can read.",
  EMPTY_FILE: "This file has no 3D shapes in it.",
  NO_SOLID: "This file has no solid part in it.",
  OPEN_SHELL: "The part has a gap in its surface, so it is not a closed solid.",
  OPEN_SURFACE: "The part is made of surfaces that do not close into a solid.",
  ZERO_VOLUME: "The part has no volume (it is flat or empty).",
  PARSE_FAILED: "DroneCAD could not read this file.",
  EMPTY_TESSELLATION: "The part could not be turned into a 3D shape for display.",
  UNSUPPORTED_FORMAT: "This kind of file is not supported.",
  MESH_NOT_WATERTIGHT: "The mesh has holes, so it is not a closed solid.",
};
const GENERIC = "Something went wrong.";

/** 'CODE: message Hint: hint' (the shape api.ts joins errors into) or {code,message,hint} -> parts. */
export function parseError(e: unknown, fallbackLead = GENERIC): PlainError {
  if (e && typeof e === "object" && "code" in e && "message" in e) {
    const x = e as { code?: string; message?: string; hint?: string };
    const code = x.code ?? "";
    return { lead: LEAD[code] ?? fallbackLead, code, message: x.message ?? "", hint: x.hint ?? "" };
  }
  const raw = e && typeof e === "object" && "message" in e ? String((e as { message: unknown }).message) : String(e ?? "");
  const m = /^([A-Z][A-Z0-9_]{2,}):\s*([\s\S]*?)(?:\s+Hint:\s*([\s\S]*))?$/.exec(raw.trim());
  if (m) return { lead: LEAD[m[1]] ?? fallbackLead, code: m[1], message: m[2], hint: m[3] ?? "" };
  return { lead: fallbackLead, code: "", message: raw, hint: "" };
}
export const fromUpload = (u: Upload): PlainError | null => (u.error ? parseError(u.error, "DroneCAD could not read this file.") : null);
export const fromDesign = (d: Design): PlainError | null => (d.error ? parseError(d.error, "The production files could not be made.") : null);

/** Unit scale (file units -> mm) in words. */
export function unitWords(scale: number): string {
  const s = Math.round(scale * 1e6) / 1e6;
  if (s === 1) return "millimetres";
  if (s === 1000) return "metres";
  if (s === 10) return "centimetres";
  if (s === 25.4) return "inches";
  if (s === 304.8) return "feet";
  if (s === 0.001) return "micrometres";
  return `a custom unit (x ${s} to millimetres)`;
}

export const PART_LABEL: Record<string, string> = { wing: "wing", horizontal_tail: "horizontal tail", vertical_tail: "vertical tail", control_surface: "control surface",
  fuselage: "fuselage section", component: "component or fitting", unknown: "part (type not recognised)" };
export const partWords = (c: string) => PART_LABEL[c] ?? c.replace(/_/g, " ");

export type StatusKey = "needs_ok" | "making" | "ready" | "attention" | "released";
export const STATUS_TEXT: Record<StatusKey, string> = { needs_ok: "Needs your OK", making: "Making...", ready: "Ready", attention: "Needs attention", released: "Released" };
export const STATUS_TONE: Record<StatusKey, string> = { needs_ok: "warn", making: "", ready: "ok", attention: "bad", released: "ok" };

/** One status word for a project card, from what the dashboard already returns. */
export function projectStatus(p: { uploads: { status: string }[]; latest_design: { status: string; state: string; fail: number; checks?: { balance?: string } | null } | null }): StatusKey {
  const d = p.latest_design;
  if (d) {
    if (d.status === "FAILED") return "attention";
    if (d.status !== "READY") return "making";
    if (d.state === "RELEASED") return "released";
    // fail = design + balance (CG) FAILs; a balance check that could not run is never shown as "Ready"
    return d.fail > 0 || d.checks?.balance === "not_checked" ? "attention" : "ready";
  }
  const st = p.uploads.map((u) => u.status);
  if (st.includes("AWAITING_CONFIRMATION")) return "needs_ok";
  if (st.some((s) => ["UPLOADED", "INGESTING", "PUBLISHING"].includes(s))) return "making";
  if (st.includes("FAILED") && !st.includes("READY")) return "attention";
  if (st.includes("READY")) return "needs_ok";
  return "attention";
}

/** Where a project card should lead: the next thing the person has to do. */
export function projectTarget(p: { id: number; demo?: boolean; uploads: { id: number; status: string; filename?: string }[]; latest_design: { id: number } | null }): string {
  if (p.demo) return `/projects/${p.id}`;          // the demo project holds many designs (wing, fuselage, tail, variants): open the whole project, not one of them
  if (p.latest_design) return `/designs/${p.latest_design.id}`;
  const wait = p.uploads.find((u) => u.status === "AWAITING_CONFIRMATION");
  if (wait) return `/uploads/${wait.id}/confirm`;
  const ready = p.uploads.find((u) => u.status === "READY");
  if (ready) return `/uploads/${ready.id}/design`;
  return `/projects/${p.id}`;
}

export type Verdict = { key: "ready" | "attention" | "cant"; text: string; tone: string };
export function designVerdict(d: Design): Verdict {
  if (d.status === "FAILED") return { key: "cant", text: "Can't be made", tone: "bad" };
  const fails = allFindings(d).filter((f) => f.status === "FAIL").length;
  if (fails > 0) return { key: "attention", text: "Needs attention", tone: "warn" };
  if (d.balance_check?.error) return { key: "attention", text: "Needs attention", tone: "warn" };   // balance not checked: never "Ready"
  return { key: "ready", text: "Ready", tone: "ok" };
}

/** Which advanced tab shows the detail for a finding. Unknown rules go to Validation (it lists every finding with its rule). */
export function tabFor(f: Finding): string {
  const s = `${f.rule_id ?? ""} ${f.check}`.toLowerCase();
  if (/bal|centre of gravity|cg\b|point mass/.test(s)) return "balance";
  if (/harn|wire|cable|connector/.test(s)) return "harness";
  if (/keep.?out|antenna/.test(s)) return "keepout";
  if (/mount/.test(s)) return "mounts";
  if (/recover|parachute|hatch/.test(s)) return "recovery";
  if (/epp\.|moulding|mould|draft/.test(s)) return "moulding";
  if (/cnc|machin/.test(s)) return "cnc";
  if (/quality|inspection|\bqc\b/.test(s)) return "quality";
  if (/print|plate|orient|support|overhang/.test(s)) return "plan";
  if (/bom|supplier|sourcing/.test(s)) return "bom";
  return "validation";
}

/** Release state in one plain line. `blockers` are the non-"missing" release blockers (placeholder rules, FAIL findings, stale rules). */
export function releaseLine(state: string, o: { reviews?: number; approvals?: number; needReviews?: number; needApprovals?: number; blockers?: string[] }): string {
  const blk = (o.blockers ?? []).length ? ` Blocking now: ${(o.blockers ?? []).join(", ")}.` : "";
  switch (state) {
    case "DRAFT": case "READY": return "Not released yet. You can release it yourself once nothing blocks it." + blk;
    case "IN_REVIEW": return "Submitted, not released yet." + blk;
    case "APPROVED": return "Approved. Waiting to be released." + blk;
    case "RELEASED": return "Released.";
    case "SUPERSEDED": return "Replaced by a newer released version.";
    case "WITHDRAWN": return "Withdrawn. Do not build from it.";
    default: return state.replace(/_/g, " ").toLowerCase() + ".";
  }
}
