# Antenna and GPS keep-out zones (ROADMAP item 3)

A geometry check: antenna and GPS items get a box, a zone around each box is that box grown by a distance per source kind, and carbon parts, metal parts, batteries, motors and ESCs whose boxes come inside the zone are flagged.

**There is no RF analysis.** No propagation, antenna pattern, gain, ground plane, detuning, shielding, interference or link budget is computed, and a clear result is not a statement that the radio link or the GPS works. Every distance in `config/rules/keepout.yaml` (KOZ-*) is PLACEHOLDER. Flags (KOZ-FLG-001..004) are always WARN or INFO, so the overall result is never PASS.

## Input (stored per design version in `Design.options["keepout"]`)
- `antennas[]`: `id`, `name`, `kind` (gps, rf_link, video, other from KOZ-ANT-001), `center_mm`, `size_mm` (design frame: X aft, Y starboard, Z up).
- Installed antenna components (component type `antenna`) become antennas automatically (their part box); `antenna_kinds{part_no: kind}` sets their kind, default `component_default_kind`.
- `sources[]`: extra motors, ESCs or other items typed by a person (same shape, `kind` from carbon, metal, battery, motor, esc).
- Design parts are classified by KOZ-SRC-001: carbon by material id, metal by material family, batteries by installed component type. A wing panel modelled once is mirrored about y = 0 and the mirror copy is checked as `<part>/mirror`.
- `point_mass_kinds{name: kind | "ignore"}`: a point mass is checked only when a person gives it a kind. Name keywords only PROPOSE a kind (shown in the UI, never applied).
The payload interface mount data is not used; antennas on a payload are entered by hand.

## Method
`zone = antenna box grown by d on every axis`, `d = KOZ-DST-001 distance(antenna kind, source kind)`; `gap = max over axes of the axis gap between the two boxes` (0 when they touch); flagged when `d - gap > overlap_tolerance` (KOZ-CHK-001) with the status `overlap_status` (WARN); two antennas closer than `min_antenna_gap_mm` are flagged (KOZ-SEP-001). Every finding names its rule id. No antenna entered or installed gives `NO_ANTENNA` (WARN). A part without a bounding box gives `SOURCE_NO_BOX` (INFO).

## API (installed by `install_keepout`, `app/keepout_service.py`)
- `GET /api/designs/{id}/keepout`: input, report (antennas, sources, zones, overlaps, separations, findings, flags), presets (kinds, distance table, keyword proposals). Permission `view`.
- `PUT /api/designs/{id}/keepout` `{keepout, updated_by}` (permission `edit_point_masses`; `DESIGN_FROZEN` once in review / approved / released). Invalid input: `KEEPOUT_INPUT_INVALID` (422).
- `GET /api/designs/{id}/keepout/export?format=csv|md` (permission `export`).
Without keepout.yaml: `KEEPOUT_RULES_MISSING` (409).

## UI
Design page, tab Keep-out: item tables, a top view with the zones and overlaps, findings and the checklist. Viewer: the "Keep-out" toggle (or `?keepout=1`) draws the antenna boxes, zones and sources in 3D.

## Package and release record
With a keep-out input or an installed antenna: `keepout_report.csv`, `keepout.json`, a "keep-out" section in `design_document.md` (`<!-- KEEPOUT-BEGIN/END -->`) and `keepout.*` rows in `findings.csv`; otherwise the package is unchanged. The release record gets a `keepout` section only then.

## Limits
Axis-aligned boxes only (a swept or rotated part is its bounding box); metal fasteners and wiring that are not modelled are not seen; the zone is the same on all sides (no direction or sky view).
