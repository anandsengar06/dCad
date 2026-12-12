# Monthly quantity drives the manufacturing process

A person states once, per project, "about N aircraft per month". DroneCAD then recommends the process for every part from the existing
technique catalogue (`techniques.yaml`), explains each recommendation in one plain sentence with its rule ids, and keeps any other choice
as a recorded override. No new process is defined; nothing is invented. User guide: section 47, *How many per month*.

Rule-checked is not a structural analysis and not an airworthiness certification. A recommendation is not a quote and not a process
qualification. All break points are PLACEHOLDER example values.

## Behaviour

| Project quantity | What happens |
|---|---|
| Not set (default, `projects.monthly_quantity` NULL) | Exactly as before: Simple mode pre-selects the last technique on this computer, else the best suitable one at the default / typed volume; the production plan uses its own default volume; technique choices are stored exactly as before (no `quantity` key). |
| Set | The quantity is the volume of the technique screening. Simple mode and the Advanced New design page pre-select the technique DroneCAD generates for the recommendation and show the one-sentence reason. The production plan uses it as its volume when no volume is given and none is stored (and says so in its notes). Every technique choice (design creation, per-body choice on an assembly) records whether it follows the recommendation or overrides it. |
| Set, but the active rule set has no `monthly_quantity.yaml` | Loud: `QUANTITY_RULES_MISSING` (409) on the recommendation; choices record `basis: not_checked`. Clearing the quantity returns to the old behaviour. |

## Rule file: `config/rules/monthly_quantity.yaml` (schema `monthly_quantity.schema.yaml`, model `rules/monthly_quantity_model.py`)

| Rule | What it holds |
|---|---|
| `QTY-INP-001` | Accepted range of the stated quantity (`min_units_per_month_count` 1, `max_units_per_month_count` 20,000). |
| `QTY-BND-001..005` | Quantity bands (`from_units_per_month_count`, `to_units_per_month_count`), a plain `reason` clause, and one `techniques.yaml` id per part class. |
| `QTY-CMP-001` | Composite variant (`variants.yaml` `composite`): its lifting surfaces get `composite_layup` up to `max_units_per_month_count` (1,500). |

The 13 numeric values are `_count` fields inside rules, so they appear on the Rule Values page like every other rule value.

Cross-file checks when the rule set loads (an invalid file is never used; every issue names its QTY rule):

- bands start at `input.min`, end at `input.max`, no gap, no overlap;
- every part class has a technique, the technique exists in `techniques.yaml` and makes that class (`applies_to`);
- the technique's own volume window (`TEC-SEL-001`, `possible_band_factor`) does not call it *not suitable* at either end of the band;
- the composite technique makes the composite part classes, is suitable at the composite limit, and the variant exists and is built by
  the technique's generator method.

### Recommendation table (PLACEHOLDER break points)

| Per month | Band | Wing / tail / control surface | Fuselage | Fittings | Rib / plate | Spar |
|---|---|---|---|---|---|---|
| 1-9 | `QTY-BND-001` prototype | 3D printed (`TEC-PRT-001`) | 3D printed | 3D printed | CNC routed plate (`TEC-CNC-PLATE`) | Purchased tube (`TEC-TUB-001`) |
| 10-99 | `QTY-BND-002` soft tooling | Foam core hot-wire (`TEC-FHW-001`) | Vacuum cast (`TEC-VCS-001`), made as 3D printed meanwhile | Vacuum cast | CNC routed plate | Purchased tube |
| 100-299 | `QTY-BND-003` pre-series | Foam core hot-wire | 3D printed (bridge) | 3D printed | CNC routed plate | Purchased tube |
| 300-999 | `QTY-BND-004` volume | EPP moulded (`TEC-EPP-001`) | EPP moulded | CNC milled metal fitting (`TEC-CNC-MILL`) | CNC routed plate | Purchased tube |
| 1,000-20,000 | `QTY-BND-005` full volume | EPP moulded | EPP moulded | Injection moulded (`TEC-INJ-001`), made as 3D printed meanwhile | CNC routed plate | Purchased tube |
| composite units (≤ 1,500) | `QTY-CMP-001` | Composite layup (`TEC-CMP-001`) | - | - | - | - |

Part classes come from the confirmed part type (`wing`, `horizontal_tail`/`vertical_tail` -> tail, `control_surface`, `fuselage`,
`component` -> fittings) or the assembly body role (`rib_plate`, `spar_tube` -> spar, `hardware`/`complex` -> fittings), the same mapping as
the technique screening. Bodies with other roles (skin, core, block, unknown) have no class: they are listed as *not covered* and keep their
proposed process.

When the recommended technique has no generator for the part (vacuum casting, injection moulding), `make_with` is the technique's own
`use_instead` and the sentence says so; choosing it counts as following the recommendation.

## Sentence

`{Part type} at about {N} a month: {technique}, because {band reason} ({QTY-BND-xxx}, {TEC-xxx}).` plus, when needed, one note for the
stand-in and one for the composite units. Example: *Wings at about 1,500 a month: EPP moulded, because at thousands a month hard tools give
the lowest cost per part and the most repeatable parts (QTY-BND-005, TEC-EPP-001).*

## Tooling facts (Advanced only, existing rule values only)

For each DFM process of the recommended technique (`dfm_processes.yaml`): tooling cost min / max, tooling lead time, and tool life in
months at the quantity = `tool_life_shots_count × cavities_count / N` (one part per aircraft assumed; shown only for techniques that need
tooling). Nothing else is computed; no cost is invented. The technique's own verdict at N (the existing `/api/techniques` screening) is shown
next to it.

## API

| Route | Permission | |
|---|---|---|
| `GET /api/monthly-quantity/recommend?units_per_month=&part_class=&composite_units_per_month=` | view | recommendation per part class |
| `GET /api/projects/{pid}/monthly-quantity` | view | quantity or not set, rule range, band table, recommendation per part, what was chosen, recorded overrides |
| `PUT /api/projects/{pid}/monthly-quantity` `{units_per_month, composite_units_per_month?, updated_by}` | upload | set / replace (signed-in person recorded when auth is on) |
| `DELETE /api/projects/{pid}/monthly-quantity` | upload | clear (idempotent) |

Errors: `BAD_QUANTITY` (not a whole number, outside `QTY-INP-001`), `BAD_COMPOSITE_QUANTITY`, `UNKNOWN_PART_CLASS` (422),
`QUANTITY_RULES_MISSING`, `TECHNIQUES_RULES_MISSING` (409). `GET /api/projects/{pid}` also returns `monthly_quantity`.

## Data

- `projects.monthly_quantity` JSON, nullable: `{units_per_month, composite_units_per_month, set_by, set_at, note, previous_units_per_month, rule_id}`.
  Added to existing databases by `app/db.py::_migrate` (`ALTER TABLE projects ADD COLUMN monthly_quantity JSON`); old rows stay NULL = not set.
- Overrides reuse the existing append-only `technique_choices` table: `data.quantity = {basis, override, units_per_month, band_rule_id,
  recommended_technique_id, make_with_technique_id, chosen_technique_id, sentence}` on design rows (`record_design_choice`) and per-body rows
  (`POST /api/uploads/{uid}/techniques/choices`). Writes to the quantity are audited by the generic access-layer audit.

## UI

- Simple workspace (single part and assembly): one input **How many per month?** under the main button; empty = not set. Under it the
  sentence, the stand-in note, the PLACEHOLDER note and, if the person picked another way, one line saying it is kept and recorded.
  Assemblies show the processes grouped by technique; *Why, per part* opens the project card.
- Advanced: **Monthly quantity** card on the project page (quantity and composite share, band table with the current band, per-part table
  with verdict, tooling facts and chosen technique, recorded overrides). The New design page uses the project quantity as its volume when set.

## Limits

- The break points and the composite limit are PLACEHOLDER examples; they need your own plant and supplier data.
- One part per aircraft is assumed for tool life; the quantity is per project, not per sub-project.
- The whole-airframe Make (`/api/uploads/{id}/make-plan`) keeps its own per-body proposals (built / as drawn / bought); the quantity
  recommendation is shown next to it, not applied to it.
- No cost per part is computed here; the production plan remains the place for estimates.

## Tests

`backend/tests/test_monthly_quantity.py` (rule validation and cross-checks with rule ids, hand-checked band table, stand-in, tooling facts
from rule values, loud errors, migration, API round trip, overrides recorded, not set = unchanged, production plan volume),
`frontend/scripts/test-quantity.mjs` (plain words on a real server answer), `frontend/e2e/monthly_quantity.cjs` (Simple flow end to end).
