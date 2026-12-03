# Swappable payload mode (WP-C)

Rule checks only. This feature reports what happens to the centre of gravity (CG) and the all-up mass when the payload of an aircraft is swapped. It never moves a part, a point mass or a stored mass, and it is **not** a structural, thermal, EMI, vibration or airworthiness analysis. All rule values it reads are PLACEHOLDER examples until engineers release real ones.

## Inputs

* **Aircraft state**: the design's balance report (`GET /api/designs/{id}/balance`): total mass, CG, MAC, CG envelope `BAL-CG-001`, all-up mass limit `BAL-MASS-001`, the optional design CG target `BAL-TGT-001`, the point masses.
* **The user's own payload interface** (per project, table `payload_interfaces_user`): name, mounting pattern kind (enabled kinds from `PIF-DEF-001`), mount position and payload CG offset (aircraft frame, mm), connector slots (ids of `connectors.yaml`, role, optional current in A, blind-mate requirement), the connector slots the aircraft side offers, payload mass range in kg, UAV class in kg, keep-out envelope, bay envelope, protocol and bus **tags (metadata only, nothing implements a protocol)**, the point mass to replace, the battery point mass, a tray travel limit, a ballast arm. A rule template (`PIF-IFC-*`) can seed the form; the definition is the user's own.
* **Named options** (table `payload_options`): name, mass, optional CG offset, envelope, current. Example: "EO camera 0.3 kg", "LiDAR 1.8 kg", "parachute 4.5 kg".
* The defaults **0.2 to 5 kg payload** and **5 to 35 kg UAV class** are editable initial values of the form (taken from `payload_bays.yaml` `ui_defaults`, falling back to the same numbers). **No rule or code constant enforces them.**

## Method (deterministic, closed form)

With base mass `M0` and CG `x0` (the balance without the swap payload; when the current payload is a point mass, name it in `replace_point_mass` and it is taken out first) and a payload of mass `m` whose CG is at `p` (mount position + CG offset):

    M(m) = M0 + m          x(m) = (M0 x0 + m p) / (M0 + m)

`x(m)` is monotone in `m`, so the lightest and the heaviest payload bound the CG for every mass in between. Both are always checked, plus each named option. `% MAC = (x - x_LE) / MAC`.

* **Verdicts per case** (PASS / WARN / FAIL, each traced to a rule id): CG in the envelope (`BAL-CG-001`, WARN inside the warn margin, FAIL outside, severity from the rule set), lateral CG when the envelope sets a limit, design CG target (`BAL-TGT-001`: PASS within tolerance, WARN up to the rule's multiple, FAIL beyond), all-up mass (`BAL-MASS-001`), payload mass inside the interface range and bay fit of the envelope (`PIF-SWP-001`, tolerance from the rule, no rotation), connector compatibility.
* **Range**: CG shift over the swap range in mm and % MAC; does the CG stay inside the envelope, the warn margin and the target band.
* **Allowed payload mass at the mount**: inverse of the formula for the envelope, the warn-margin band and the target band, and the cap from the mass limit.
* **Battery travel**: for each case the battery position window that brings the CG back inside the band (design target band if set, else the envelope inside the warn margin), via `point_mass_travel` of the balance module. One common battery position when the windows intersect; otherwise the tray travel needed, compared with the interface limit or `PBY-TRY-001`.
* **Ballast**: the smallest ballast at the chosen arm that brings the CG to the nearest band edge, `b = M (x_edge - x) / (arm - x_edge)`, compared with `PIF-BAL-001` (max ballast, allowed) and the mass limit.
* **Connectors**: each payload slot must have an aircraft slot with the same role and connector id (`PIF-CMP-001` severity on mismatch); the entered current is compared with the catalogue rating (FAIL above; WARN when the rating is unknown, or the sources disagree: `rating_conflict`); a blind-mate requirement is checked against the catalogue. Derating is not analysed. A connector whose housing size is a PLACEHOLDER is flagged WARN (`CON-*`); with `require_footprints: true` the check refuses with `CONNECTOR_FOOTPRINT_MISSING` (409) instead.
* **Flags** (`PBY-FLG-*`): structure at the mounts, vibration, thermal, EMI and ingress, aerodynamic effect of openings. Always WARN (or INFO as the rule says), never PASS, engineer sign-off.
* **Input hash**: sha256 of the canonical inputs (balance state, interface, options, flags, rule versions). Same inputs give a byte-identical report and the same hash.

## API

| Method and path | Purpose |
|---|---|
| `GET /api/projects/{pid}/payload-interface` | the interface, options, editable defaults, templates, enabled mounting kinds, connector catalogue |
| `PUT /api/projects/{pid}/payload-interface` | create or replace the interface (validated; nothing saved on a refusal) |
| `DELETE /api/projects/{pid}/payload-interface` | remove the interface and its options |
| `PUT /api/projects/{pid}/payload-options` | replace the named options `{options: [...]}` |
| `DELETE /api/projects/{pid}/payload-options/{name}` | remove one option |
| `POST /api/designs/{did}/payload/swap-check` | the check (check-only); the body may carry an unsaved `interface` and `options`, `require_footprints`, `battery_point_mass` |
| `POST /api/uploads/{uid}/payload/swap-check` | the same for the newest READY design of an upload (assemblies), check-only |
| `GET /api/designs/{did}/payload/swap-report?format=json\|md\|csv` | the stored definition checked and rendered |

Errors are `422 CODE: message Hint: ...` (for example `PAYLOAD_MASS_RANGE_INVALID`, `PAYLOAD_MOUNT_KIND_INVALID`, `CONNECTOR_UNKNOWN`, `PAYLOAD_TAG_INVALID`, `PAYLOAD_OPTION_DUPLICATE`) or `409` for a missing prerequisite (`PAYLOAD_INTERFACE_MISSING`, `PAYLOAD_INTERFACES_RULES_MISSING`, `CONNECTORS_RULES_MISSING`, `PAYLOAD_BAYS_RULES_MISSING`, `BALANCE_NOT_READY`, `CONNECTOR_FOOTPRINT_MISSING`). Installed by one line in `app/main.py` (`install_payload`).

## UI

Design page, **Payload swap** button: form for the interface and options, **Run swap check**, result with the verdict banner, a CG bar across the swap range against the envelope and the target tolerance band, a table of options against verdicts with rule ids, the allowed mass intervals, battery and ballast suggestions, connector table, findings and the engineer checklist. Guide section 30.

## What it does not do

No payload datasheets, protocol or standard is invented or implemented. No structural, thermal, EMI, vibration, ingress, fatigue or airworthiness analysis. No automatic change of geometry, point masses or stored masses. The fit of the payload into a generated bay is the bay work package's job (this check only compares your two envelopes).
