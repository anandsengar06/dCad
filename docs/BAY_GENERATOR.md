# Printable bay, canopy and fit-check generator (WP-B2)

Extends the bay check ([BAY_CHECK.md](BAY_CHECK.md)) and the payload swap ([PAYLOAD_SWAP.md](PAYLOAD_SWAP.md)): after a bay check says the item fits, this builds the printed
parts. It is a **rule check, not structural, thermal, EMI or airworthiness analysis**. Every rule value is a **PLACEHOLDER** until company engineers release real ones.
Generated sets are labelled **DRAFT / UNRELEASED**; there is no release path for them. The uploaded geometry is only READ (the host box or section); nothing is cut, moved or shrunk.

## Rules

| File | Rules | Used for |
|---|---|---|
| `bay_generator.yaml` (new, optional, PLACEHOLDER) | BGN-SHL-001 shell, BGN-TRY-001 tray, BGN-LAT-001 latch, BGN-WIN-001 window, BGN-CBL-001 cable channel, BGN-MNT-001 flange, BGN-RET-001 retention, BGN-CAN-001 canopy frame, BGN-FIT-001 fit-check parts, BGN-NUM-001 part numbers, BGN-FLG-001/002 always-WARN flags | wall / rib / rail / latch sizes |
| `payload_bays.yaml` | PBY-CLR, PBY-RET, PBY-CON, PBY-TRY | pack pocket, retention choice, connector zone, tray travel and detent pitch |
| `canopy.yaml` | CNP-* (17) | every latch, opening and sealing option, hinge sides, rim, flush step |
| `connectors.yaml` | CON-* | connector footprint (panel cut-out or housing size) for the window |
| `fitcheck.yaml` | FIT-PRT-001, FIT-GAU-001, FIT-TIM-001, FIT-REC-001, FIT-LNK-001 | gauges, print profile, time estimate, record checklist and waiver role, EPP gate link |
| `process` PRC-PRINT-001, `joints` JNT-SNP-001 | | print minimum wall / rib, snap strain limit |

Missing file: `BAY_GENERATOR_RULES_MISSING` (409). Invalid files are never used (schema, Pydantic model, unit-suffix lint, cross-file checks as for every rule file).

## Geometry

Frame: X aft, Y starboard, Z up, mm. All parts are single solids (a disconnected result is refused with `BAY_PART_DISCONNECTED`).

- `BAY-nnn-SHL` open-top shell around the bay envelope. Swappable: ledges under the tray rails, an asymmetric orientation key rib with a lead-in chamfer, a rack block with one notch per detent
  (pitch PBY-TRY-001). Fixed: support strips and ONE retention type: strap slots (+ pad BOM row), clip hooks (snap strain checked against the JNT-SNP-001 material limit with
  eps = 1.5 t y / L^2 and the BGN-LAT-001 utilisation ratio) or screw bosses with hold-down bars `BAA` / `BAB`. Swappable + screws is refused (`BAY_RETENTION_NOT_GENERATED`).
- `BAY-nnn-TRY` tray: pocket = pack + 2 x print pocket clearance, rails, skirt channel for the key, pull handle, position-latch cantilever with hook on the end opposite an X-facing connector exit.
- Connector window from the footprint panel cut-out, or housing + 2 x margin; with the check skipped a cable hole and a WARN. A web narrower than `min_web_mm` is refused (`BAY_WINDOW_TOO_LARGE_FOR_WALL`).
- Cable channel (horizontal exits), tie-wrap slots, outer ribs, mounting flange with an edge-distance check (`BAY_FLANGE_TOO_NARROW`).
- Tray / shell interference is checked with a boolean at both ends of the travel.
- Optional payload interface plate (`bolt_plate` only; other kinds: `PAYLOAD_KIND_NOT_GENERATED`).
- `CAN-nnn-CVR` cover and `CAN-nnn-FRM` frame ring follow the host outer top profile (BGN-CAN-001 `surface_samples_count` stations); latch types magnet_pin, quarter_turn, cam, hook,
  screws, snap; opening hinged (knuckles, pin bore, pin BOM row) or removable; seals drip_lip or gasket_groove (ledge and frame thickened to keep the minimum wall; gasket BOM row);
  finger notch; cut-out template `CAN-nnn-TPL` and `cutout_template.svg`. Only swap direction `top` is generated (`CANOPY_DIRECTION_NOT_GENERATED`); disabled or invalid options give
  `CANOPY_OPTION_DISABLED` / `CANOPY_OPTION_INVALID`. The 0.4 mm flush step is above the CNP-INT-001 limit 0.2 mm: a WARN, not a silent change.
- Fit-check parts `FIT-nnn-*`: BAY coaster (trimmed shell) with two datum pins, DTM datum plate with holes, GGO GO plug (pack - tolerance), GNG NO-GO plug (pocket + margin + tolerance),
  GCN connector plug (only with a known footprint), GKO keep-out plug, STP step gauge (0.1 mm steps), OPN opening plate and CFC flat cover with a canopy. Labels are engraved (WARN if the text engine fails).
  Not implemented (INFO): FIT-PRT-001 `include_frame_slice` and `region_margin_mm`.

Part numbers are `BAY|CAN|FIT-<set>-<code>` with the set serial from the row id (BGN-NUM-001). Mass comes from the existing print mass function; print orientation, build volume, support and
minimum wall findings reuse the print path (`choose_orientation`, `layout_plates`, `write_3mf`). Plate-like parts are laid flat; the tray prints standing on its end per the shared chooser.
Hardware with unknown mass (screws, straps, magnets, gaskets) is a Buy BOM row with mass `null` and is NOT in the CG.

## API (`app/baygen_service.py`)

| Route | Permission | |
|---|---|---|
| `GET /api/baygen/options` | view | bay options, all canopy options with `enabled`, printers, fit-check lists |
| `POST /api/designs/{id}/bay-sets` | generate_design | body `{check, bay?, canopy?, fitcheck?, printer_id?, material_id?, payload_interface_id?, label?}`; identical input returns the stored set |
| `GET /api/designs/{id}/bay-sets`, `GET /api/bay-sets`, `GET /api/bay-sets/{sid}` | view | with gate state |
| `GET /api/bay-sets/{sid}/download`, `/bom.csv` | export / view | zip with STEP, STL, print STL, 3MF plates, BOM, print sheet, findings, checklist, template, manifest (sha256) |
| `POST /api/bay-sets/{sid}/point-masses` | edit_point_masses | explicit: adds one point mass per printed part (name = part number); refused for APPROVED / RELEASED designs |
| `GET /api/bay-sets/{sid}/fitcheck`, `/fitcheck/gate` | view | checklist state and gate |
| `POST .../fitcheck/print`, `/events`, `/attachments` | generate_design | record the print, PASS / FAIL with measured value, photo / pdf / csv (10 MB) |
| `POST .../fitcheck/waivers` | approve_release + role in FIT-REC-001 `waiver_roles` | waiver with a reason of at least 20 characters |

Errors are `{code, message, hint}`. Generation refuses (409, nothing stored) with `BAY_ENVELOPE_DOES_NOT_FIT`, `BAY_SHELL_DOES_NOT_FIT` or `BAY_HOST_UNKNOWN`.

## Fit-check record and gate

Tables `bay_fit_events` and `bay_fit_attachments` are append-only (database triggers). The LATEST event of an item decides its state. Gate: `PASSED` (all mandatory items passed),
`WAIVED` (none failed, at least one waived), `BLOCKED_FAILED`, `BLOCKED_OPEN` (no print record or a mandatory item open). Mandatory items always stay: without a connector footprint
`connector_footprint` and `connector_mating` cannot be passed (`FITCHECK_ITEM_NOT_TESTABLE`) and need an approver waiver. A PASS outside the expected band is refused. With
authentication off the anonymous principal (admin) may waive. `epp_step_allowed` follows FIT-LNK-001; `epp_step_built` is always false: the EPP step does not exist yet.

## Limits

Placeholder values; one interface kind and one swap direction; hatch merge not generated; synchronous generation (about 10 s); the contact with the fuselage wall, the load path
and the strength of walls, ribs, rails and latches are not analysed (BGN-FLG-001); a fit-check print says nothing about EPP or moulded fit (BGN-FLG-002).
