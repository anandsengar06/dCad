// Pure helpers of the moulding viewer overlays and the mould pack card (no React, no three.js): unit-tested by scripts/test-mould.mjs.
import type { MouldPack } from "./mouldingApi";

export const CLASS_COLOURS = ["#5b8cff", "#35b37e", "#f5b82e", "#e5534b"];       // cavity OK, core OK, low draft, undercut
export const DRAFT_COLOURS = ["#e5534b", "#f5b82e", "#9bd77c", "#2e9e6a"];       // undercut, below rule, at rule (+1°), comfortably above
export const WALL_COLOURS = ["#e5534b", "#f5b82e", "#35b37e", "#c05bff", "#8a8f98"]; // thin, near min, in range, thick, not measured

/** Band index per triangle for the draft map: 0 undercut (negative draft), 1 below the rule, 2 within 1° above it, 3 above. */
export function draftBand(d: number, req: number): number {
  if (d < 0) return 0;
  if (d < req - 1e-6) return 1;
  return d < req + 1 ? 2 : 3;
}
/** Band index per triangle for the wall map: 0 thin, 1 within 25 % above the minimum, 2 in range, 3 thick, 4 not measured. */
export function wallBand(w: number | null | undefined, min: number, max: number): number {
  if (w == null || !Number.isFinite(w)) return 4;
  if (w < min - 1e-9) return 0;
  if (w < min * 1.25) return 1;
  return w > max + 1e-9 ? 3 : 2;
}

/** Simple mode counts problems (one per part and problem, as the Simple list shows them); Advanced counts every rule finding. */
export function packTitle(p: Pick<MouldPack, "status" | "attention_count"> & { problem_count?: number }, simple = false): string {
  if (p.status === "ready") return "Mould pack ready";
  if (p.status === "no_moulded_parts") return "No moulded parts";
  return `Mould pack needs attention (${simple && p.problem_count != null ? p.problem_count : p.attention_count})`;
}

