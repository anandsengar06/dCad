# Delete: move to trash, restore, delete forever

DroneCAD never destroys work in one click. **Delete** moves an item to the **Trash**; **Delete forever** is possible only from the Trash, only for items that were never released, and leaves a line in the audit trail.

## What can be deleted

| Item | Takes along | Button |
|---|---|---|
| Project or sub-project | all its sub-projects, uploaded files and design versions (one batch) | Dashboard card, project page, Organise tree |
| Uploaded part / CAD file | the design versions and variant sets built from it, only after you confirm | Files table on the project page |
| Design version | itself | design page |

Trashed items disappear from every list, dashboard total, mass / BOM / sourcing view, roll-up, picker, change-request list and release inbox (`GET /api/release/inbox`). Asking for one by id answers `410 ITEM_IN_TRASH` with a hint to restore it.

## What is refused (409, with the list of blocking items and a hint)

* `DELETE_BLOCKED_RELEASED`: a design version that is IN_REVIEW, APPROVED, RELEASED, SUPERSEDED or WITHDRAWN, or has a release record. Withdraw / supersede it through the release workflow first; a released version is evidence and is never removed.
* `DELETE_BLOCKED_CHANGE_REQUEST`: the version is the base or new version of a change request that is not closed (rejected / closed are closed).
* `DELETE_BLOCKED_IN_USE`: an upload that other (not trashed) design versions or variant sets are built from, or that a wing is mounted on as fuselage. The answer lists them; repeat with `also_dependents=true` (the dialog's "Also move these to the trash" box) to take them along. Release blockers among them still refuse.
* `DELETE_BLOCKED_BUSY`: a job is still running (upload ingesting / publishing, design queued / generating).

Draft or checked versions, failed designs, uploads and empty projects can be deleted.

## Restore

`POST /api/trash/{batch}/restore` brings back exactly the items of that batch, unchanged. If the parent (project, upload) is still in the trash the answer is `ITEM_PARENT_IN_TRASH`: restore the parent first. Version numbers and part numbers are allocated over trashed items too, so a restore never clashes.

## Delete forever

`DELETE /api/trash/{batch}` with body `{"confirm_name": "<exact name>"}` (project name, file name, or `v<number>`). Refused with `PURGE_BLOCKED` when anything in the batch has a release record, release history (submitted / reviewed), a released package on disk, or any change request. `DELETE /api/trash` empties only the purgeable batches and reports the skipped ones with the reason. Nothing is ever deleted on a timer.

What is removed: the database rows (children first), `state/uploads/<id>` and `state/designs/<id>` (only folders named by database ids, never following a symlink) and the matching artifact-store prefixes (`delete_prefix`, S3 too). The audit trail gets a `trash.purged` entry: who, when, name, counts, who trashed it and why, every upload's file name and sha256, and one sha256 over all removed files. If a file could not be removed a `trash.purge_files_left` entry lists it.

## Permissions and audit

| Permission | Roles (placeholder policy, `config/rules/roles.yaml`) | Allows |
|---|---|---|
| `trash` | designer, engineer, admin | Move to trash, restore |
| `purge` | admin | Delete forever, empty trash |

Everyone with `view` can open the Trash page and the dry-run previews. Who deleted comes from the login, never from the request body. Audit actions: `trash.moved`, `trash.restored`, `trash.purged`, `trash.emptied`; refused attempts appear as `refused DELETE ...` / `denied DELETE ...`. The hash chain stays valid.

## API

`GET /api/{projects|uploads|designs}/{id}/delete-preview` (what would go, counts, blockers, used-by; deterministic, writes nothing), `DELETE /api/{projects|uploads|designs}/{id}?reason=&also_dependents=`, `GET /api/trash`, `POST /api/trash/{batch}/restore`, `DELETE /api/trash/{batch}`, `DELETE /api/trash`. Errors are `{code, message, hint, ...}`.

## Existing databases

Four nullable columns are added to `projects`, `uploads` and `designs` at start-up (`ALTER TABLE ADD COLUMN`, SQLite and PostgreSQL). Existing rows are untouched (NULL = live).
