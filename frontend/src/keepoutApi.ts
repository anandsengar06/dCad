// Antenna / GPS keep-out API (docs/KEEPOUT.md). Geometry only, no RF analysis.
import { Finding, Flag, Status, jsonInit, req } from "./harnessApi";
export { errText } from "./harnessApi";

export interface KoBox { min: number[]; max: number[] }
export interface KoItem { id: string; name: string; kind: string; center_mm: number[]; size_mm: number[]; note: string }
export interface KoInput { antennas: KoItem[]; sources: KoItem[]; point_mass_kinds: Record<string, string>; antenna_kinds: Record<string, string> }
export interface KoAntenna { id: string; name: string; kind: string; origin: string; box: KoBox }
export interface KoSource { id: string; name: string; kind: string; origin: string; box: KoBox }
export interface KoOverlap { antenna: string; source: string; source_name: string; source_kind: string; origin: string; required_mm: number; gap_mm: number; intrusion_mm: number }
export interface KoZone { antenna: string; antenna_kind: string; distances_mm: Record<string, number>; boxes: Record<string, KoBox>; overlaps_count: number }
export interface KoReport { status: Status; checks_status: Status; disclaimer: string; rf_analysis: false; signoff_required: boolean; placeholder_rules: boolean; ruleset_id: string;
  totals: { antennas_count: number; sources_count: number; overlaps_count: number }; antennas: KoAntenna[]; sources: KoSource[]; zones: KoZone[]; overlaps: KoOverlap[];
  separations: { a: string; b: string; gap_mm: number; required_mm: number }[]; findings: Finding[]; flags: Flag[]; unclassified_point_masses: string[] }
export interface KoPresets { available: boolean; source_kinds: string[]; antenna_kinds: { id: string; label: string }[]; distances: Record<string, number | string>[];
  proposals: { name: string; proposed_kind: string | null; keyword: string | null; rule_id: string }[]; placeholder_rules: boolean; disclaimer: string }
export interface KoState { design_id: number; input: KoInput; updated: { by: string; at: string } | null; report: KoReport | null; presets: KoPresets; rules_missing: { code: string; message: string } | null }

export const keepoutApi = {
  get: (did: number) => req<KoState>(`/api/designs/${did}/keepout`),
  put: (did: number, keepout: KoInput, updated_by: string) => req<KoState>(`/api/designs/${did}/keepout`, jsonInit("PUT", { keepout, updated_by })),
  exportUrl: (did: number, format: "csv" | "md") => `/api/designs/${did}/keepout/export?format=${format}`,
};
export const emptyKo = (): KoInput => ({ antennas: [], sources: [], point_mass_kinds: {}, antenna_kinds: {} });
