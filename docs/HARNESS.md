# Wiring harness planning (ROADMAP item 1)

Plan a harness for a design: nodes with connectors, links with a current, a routed length estimate, a wire class chosen by rules, a resistive voltage drop, pinout tables, and a harness bill of materials. It generates no geometry and never changes yours.

**Rule checks and estimates only.** Heat, EMI, vibration, fusing, polarity and connector mating are not analysed (HAR-FLG-001..006, always WARN or INFO, so the overall result is never PASS). Every rule value in `config/rules/harness.yaml` is PLACEHOLDER; the wire table is a set of generic classes with round numbers, not a wire standard and not a datasheet. Pinouts are entered or imported by people and never invented. No supplier, part number or price is invented.

## Input (stored per design version in `Design.options["harness"]`)
- `settings.nominal_voltage_v`: used for links without their own voltage.
- `nodes[]`: `id`, `name`, `kind` (battery, esc, flight_controller, ...), `position_mm` (design frame: X aft, Y starboard, Z up) or a `source` (`component` = part number of an installed component, `point_mass` = its name) whose position is used when none is typed, `connectors[]` (`id`, optional catalogue `connector_id` from connectors.yaml, optional `offset_mm`).
- `channels[]`: cable channels (bays, fuselage, wing) as `points_mm` polylines.
- `links[]`: `from` / `to` (`node`, `connector`), `kind` (power, signal, data), `current_a` per conductor, optional `voltage_v`, `conductors_count`, `via` (waypoints `{point_mm}` or `{channel}`), `length_override_mm`, `wire_class`.
- `pinouts{"node/connector": [{pin, signal, link?, note?}]}`.
Invalid input is refused with `HARNESS_INPUT_INVALID` and the exact path; unknown catalogue connector or wire class: `HARNESS_CONNECTOR_UNKNOWN`, `HARNESS_WIRE_CLASS_UNKNOWN` (422).

## Method (all formulas are in the report as `formulas`)
- Routed length (HAR-RTE-001): axis-aligned (Manhattan) path through the start point, the waypoints and channels (a channel is entered at its nearer end and followed), the end point. `routed = path + bends x bend_allowance + 2 x termination_allowance`, `length = routed x (1 + slack/100)`. A `length_override_mm` replaces the estimate. Missing positions give `LENGTH_UNKNOWN`, never a default.
- Wire class (HAR-SEL-001 / HAR-WIRE-001): the smallest class with `max_current_a >= current x margin` whose voltage drop is within the warning limit; otherwise the largest class with a finding (`NO_WIRE_CLASS`, `VOLTAGE_DROP_*`). A class chosen by hand is checked (`WIRE_BELOW_CURRENT` FAIL, `WIRE_BELOW_MARGIN` WARN).
- Voltage drop (HAR-VDR-001), power links: `drop = I x (resistance_per_m x length x 2 (round trip) + contact resistances of the catalogued connectors)`; WARN above `warn_drop_pct`, FAIL above `limit_drop_pct`. A connector without a catalogue contact resistance is listed (INFO), not guessed.
- Connector rating (HAR-CON-001): current x margin against the catalogue rating of each end: exceeded (WARN, FAIL above the rating itself), unknown, conflicting, unverified.
- Pinout (HAR-PIN-001): a connector without a pinout is a WARN (`PINOUT_EMPTY`), a table that disagrees with the catalogue contact count is a WARN (`PIN_COUNT_MISMATCH`).
- BOM (HAR-BOM-001): wire per class in metres with the cut waste, connectors per catalogue id, terminals (one per conductor end), sleeving over the length, and the harness itself as a make row. Rows carry no supplier data; match them to the supplier directory.

## API (installed by `install_harness`, `app/harness_service.py`)
- `GET /api/designs/{id}/harness`: stored input, report, presets (wire classes, connector catalogue, kinds), `rules_missing` when harness.yaml is absent. Permission `view`.
- `PUT /api/designs/{id}/harness` `{harness, updated_by}`: stores the input (permission `edit_point_masses`, the same as point masses; refused with `DESIGN_FROZEN` once the version is in review, approved or released). Rewrites the harness part of the package.
- `POST /api/designs/{id}/harness/pinouts/import` (multipart `file` CSV/XLSX with columns node, connector, pin, signal, link, note; `dry_run` default true): all-or-nothing, 422 `PINOUT_IMPORT_INVALID` with `errors[{row, column, code, message, hint}]`. Imported connectors' tables are replaced.
- `GET /api/designs/{id}/harness/export?format=csv|xlsx|svg|md` (permission `export`).
Without harness.yaml: `HARNESS_RULES_MISSING` (409).

## Package and release record
When a harness was entered, the design export adds `harness_table.csv`, `harness_table.xlsx`, `harness_table.svg` (a plain table sheet, not a wiring drawing), `harness.json`, a "Wiring harness" section in `design_document.md` (between `<!-- HARNESS-BEGIN/END -->`, idempotent) and `harness.*` rows in `findings.csv`; manifest hashes are refreshed. Output is deterministic (no clock). Without a harness the package is byte-identical to before. The release record gets a `harness` section (status, counts, wire length and mass, warning / fail counts, input hash, who entered it and when) only when a harness exists.

## Limits
Channels are typed by a person (no automatic routing through the model geometry); the path is axis-aligned, bend radii and clamping are not modelled; wire mass is not added to the CG; the voltage drop uses DC resistance at room temperature from the placeholder table.
