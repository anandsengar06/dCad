# Remember decisions across revisions

When a new revision of an airframe (assembly) or a part is uploaded into the same project, DroneCAD recognises the bodies it has
seen before and offers the earlier answers again. Nothing is applied until a person presses one confirmation; every carried answer
is shown as "same as rev N"; the geometry file is never changed.

## Source revision

The latest READY upload of the same kind (assembly with assembly, single part with single part) in the same project with a lower id,
or any earlier upload the person picks (**Compare with**). Revision numbers are positions among the project's non-reference uploads.

## Matching (rule `CHG-REM-001`, `config/rules/changereq.yaml` section `revision_match`, PLACEHOLDER values)

Fingerprints are stored at ingest (assembly: per body in `ingest.assembly.bodies`; single part: `ingest.fingerprint`), so a
comparison reads no geometry (92 bodies well under a second).

| Field | Shipped value | Meaning |
|---|---|---|
| `volume_tol_pct` | 0.5 | volume difference allowed |
| `area_tol_pct` | 0.5 | surface area difference allowed |
| `extent_tol_mm` + `extent_tol_pct` | 0.1 mm + 0.2 % | bounding-box size difference allowed per axis |
| `centroid_tol_mm` | 0.1 | centroid movement allowed |
| `unit_extent_ratio_factor` | 3.0 | overall size ratio above which the units are treated as disagreeing |

1. Bodies are grouped by normalised name (file names only; generated names count as unnamed).
2. Within a group, pairs inside every tolerance are **same**, taken best score first, ties by file order.
3. Remaining bodies of a named group pair in file order as **changed** (each diff lists the value, the tolerance and the rule id).
4. Everything else is **new** or **removed**. A new body whose fingerprint matches a removed one gets a "was it renamed?" hint;
   it is never paired silently.
5. Units: same unit scale and an overall size ratio within the factor, else units are asked again and every body counts as changed.
   Orientation: same detected rotation, else not carried (a saved orientation is carried only when the detection agrees).

The result is deterministic; `match_hash` (sha256 of the comparison) must be sent back with the confirmation.

## What carries over

Part type (role), material (confirmation and library assignment), skip / delete, name, units, orientation, and the process + build per
body in the make plan (rule 0 in [ASSEMBLY_MAKE.md](ASSEMBLY_MAKE.md)). Never onto a changed body unless the person presses
**Keep as rev N** for that row.

## API

| Call | Purpose |
|---|---|
| `GET /api/uploads/{id}/revision-match[?source_upload_id=]` | The comparison; writes nothing |
| `POST /api/uploads/{id}/revision-match/confirm` | One confirmation: `confirmed_by`, `source_upload_id`, `match_hash`, `answers[]` for changed/new bodies, `accept_units`, `apply_orientation`, `single` |
| `GET /api/uploads/{id}/revision-link` | The stored link |

Errors (code, message, hint): `REMEMBER_RULES_MISSING` (409), `REVISION_NOT_READY` (409), `REVISION_SOURCE_INVALID` (422), `REVISION_ALREADY_CONFIRMED` (409),
`REVISION_MATCH_STALE` (409), `REVISION_UNITS_UNCONFIRMED` (422), `REVISION_ANSWERS_MISSING` (422, with `labels`), `UNKNOWN_ROLE`,
`UNKNOWN_PROCESS_FAMILY`, `UNKNOWN_MATERIAL`, `REVISION_ANSWER_INVALID` (422).

A confirmation writes a `revision_links` row (new and source upload, revisions, match hash, rule id and version, counts, carried and
answered labels, who, when), `confirm.carried_from` on the upload and the audit entry `upload.revision_carried_over`.

## Limits

- Unnamed bodies (generated names) are matched by fingerprint only.
- A rename is reported as new + removed with a hint; the person answers it.
- Carry-over is offered before the first confirmation of the new upload only; afterwards edit as usual.
- Assembly units are checked by the overall size ratio, not per body.
- Tolerances are PLACEHOLDER until engineers release real values.
