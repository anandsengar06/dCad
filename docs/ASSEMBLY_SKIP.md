# Skip and delete unwanted bodies of an imported assembly

**Skip** = the body's existing `include` flag set to false (stays listed, reversible; not a part, not in mass / plans / BOM / material counts; finding `assembly.excluded`).
**Delete** = soft delete: `deleted: true` (and `include: false`, `prev_include` = the state before) in `Upload.confirm.bodies[i]` (before confirmation: `Upload.ingest.body_flags`). The body leaves the tables, counts, thumbnails, viewer and mass; the original file, `assembly_meshes.npz` and `preview.glb` are never touched. **Restore** = back to `prev_include`. Old records without the new keys read as not deleted; no migration.

| Endpoint | Purpose |
|---|---|
| `POST /api/uploads/{id}/bodies/skip` `{ids, skip, confirm_dependents?, by?}` | skip (`skip: true`) or include again |
| `POST /api/uploads/{id}/bodies/delete` `{ids, reason?, confirm: true, confirm_dependents?, by?}` | soft delete; `confirm` must be true (422 `CONFIRM_REQUIRED`) |
| `POST /api/uploads/{id}/bodies/restore` `{ids}` or `{all: true}` | restore deleted bodies |
| `GET /api/uploads/{id}/bodies/preview-change?action=skip\|include\|delete\|restore&ids=1,2` | counts, total mass before / after (same `part_mass` / `rollup` as the assembly view), dependents, blockers; writes nothing |
| `GET /api/uploads/{id}/glb-with-skipped` | confirmed model plus skipped bodies (nodes by label, drawn grey); used for skipped thumbnails and the viewer's *Show skipped* |
| `GET /api/uploads/{id}/bodies` | adds `bodies[].state {include, skipped, deleted}`, `deleted[]`, `body_counts`, finding `assembly.deleted` |
| `PUT /api/uploads/{id}/bodies` | `BodyConfirmIn.deleted` (null keeps the recorded state: a re-confirmation never revives a deleted body) |

Permission: the one of editing bodies (`upload` via the `/api/uploads/` prefix); preview-change is a read (`view`). The signed-in user is recorded; with auth off the optional `by` is used.
Skip / include / delete / restore on a READY upload re-runs the publish job synchronously (same job as a confirmation) so parts, mass and `model.glb` are consistent in the answer.

Errors are `{code, message, hint, ...}` in `detail` (like the trash API): `BODY_UNKNOWN` 422, `CONFIRM_REQUIRED` 422, `BODY_IDS_MISSING` 422, `BODY_DELETED` 409 (skip a deleted body), `ASSEMBLY_NOT_READY` 409, `ASSEMBLY_WOULD_BE_EMPTY` 409 (no included body would be left), `BODY_DELETE_BLOCKED_DEPENDENTS` 409 (also from `PUT .../bodies`): designs built from the upload that are IN_REVIEW / APPROVED / RELEASED / SUPERSEDED / WITHDRAWN always refuse (`can_override: false`, hint: create a new version); DRAFT / READY designs refuse unless `confirm_dependents: true`. Only changes of the included set are blocked.
Audit: `bodies.skipped | included | deleted | restored | refused` with upload id, body ids and labels, counts before / after, mass before / after, reason, dependents acknowledged.
