# DroneCAD roadmap: all gap-check items (user decision 2026-12-02: build all of them)

Rules for every item: deterministic; every finding has a rule_id; nothing silently changes user geometry; rule values are PLACEHOLDER until engineers release real ones; never claims airworthiness; fail loudly (CODE + message + hint). Items that need company data (real materials, regulator format) get the CAPABILITY built (entry, import, assignment, validation) and ship with clearly flagged placeholders.

| # | Item | What gets built | Needs from user | Depends on |
|---|---|---|---|---|
| 1 | Wiring harness | Harness model: connectors (from connectors.yaml), wire-gauge selection from current and length rules, routing length estimate through bays/fuselage, pinout table, harness BOM and drawing-style table. Flags voltage drop. | Connector pinouts, wire standards | WP-A (connectors.yaml), bay (B1) |
| 2 | Power budget | Battery capacity, motor/payload current draw table, endurance estimate (stated as estimate, assumptions listed), C-rate and connector-rating check. | Motor/ESC data, flight profile | WP-A |
| 3 | Antenna/GPS keep-out | Keep-out zones around antennas/GPS from carbon, batteries, motors; check overlaps; flag only (no RF analysis). | Antenna positions/sizes | bay (B1) |
| 4 | Motor / prop / landing-gear mounts | Check first what exists; generate mounts as components with keep-out, prop-clearance check, and mass in balance. | Motor and gear dimensions | components framework |
| 5 | Parachute / recovery hatch | Recovery bay + hatch as a canopy variant, deployment-path keep-out, mass in balance. | Parachute sizes | canopy (WP-B2) |
| 6 | BOM with supplier data | Supplier, supplier part no., lead time, MOQ, alternates per bought-in part; BOM export with these columns; 'single-source' and 'lead time over X' flags. | Supplier list | existing BOM export |
| 7 | Real material properties | Materials library import (CSV/YAML) with validation and source field; material assignment per body in the UI (bulk by role); unassigned = loud warning on every downstream plan. **Built (capability, no real data): docs/MATERIALS.md.** | Real material data | none |
| 8 | Traceability | Serial/batch numbers per aircraft, tied to released design version + quality records; lookup page and export. | Numbering scheme | release workflow |
| 9 | Tool-change tracking | Tool register (revision, wear/shot count), batch-to-tool link, change log. | Tool IDs | 8 |
| 10 | Acceptance test procedures | Per-aircraft bench/functional/flight-test cards generated from design options (servo, motor, payload, battery); pass/fail record with measured values. | Test limits | work instructions, quality |
| 11 | Regulatory/audit record | Exportable design record (rules used, versions, approvals, findings, hashes) in a configurable template; the format is user-defined. | Regulator/customer format | release workflow |
| 12 | Customer-specific documents | Manual/datasheet per variant from templates with design data. | Template wording | variants |
| 13 | Backups and multi-user | Scheduled backup of state (local folder and Google Drive upload), restore tool, shared-server mode with the existing roles. | Drive folder, server host | auth/roles |
| 14 | Speed and progress | Background jobs with progress status ('computing... step n/m') for first-call analyses; cached results shown; no behaviour change. | none | none |
| 15 | Real file clean-up | Spar-role recognition, no-feasible-process list review UI, per-body material assignment (item 7). Engineers decide geometry questions. | Engineers' answers | 7 |
| 16 | Installer | Build via GitHub Actions once billing works, else local build_windows.ps1. | Billing fix or local build | none |

Already approved earlier and part of this roadmap: design CG target (built), battery/payload bay generator, swappable payload mode, change-request comparison, connectors library, fit-check prints, canopy (all latch/opening/sealing options selectable), print-first then EPP.

## Delivery waves
- Wave 0: merge design CG target (branch cgtarget) after full tests.
- Wave 1 (rules + foundations, parallel, no shared files): WP-A rules incl. connectors.yaml; item 14 progress/jobs; item 7 materials library; item 6 BOM supplier data.
- Wave 2: bay B1 (sizing/check), swap mode, change-request comparison, canopy rules, item 2 power budget.
- Wave 3: bay B2 + canopy print generator, fit-check prints, items 1, 3, 4.
- Wave 4: EPP bays/canopy (after recorded fit-check PASS or waiver), item 5, items 8, 9, 10.
- Wave 5: items 11, 12, 13, 15, UI integration, guide sections, end-to-end tests, release.
Each wave ends with the full test suite and the browser smoke test before merge to main.
