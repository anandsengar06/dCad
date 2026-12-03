# Delete and the Trash

You will: delete a project, a sub-project, an uploaded file or a design version without risk, get it back from the Trash, and know when "Delete forever" is allowed.

## Delete moves things to the Trash

Press **Delete** on a project card (Dashboard), on the project page (**Delete project**, and **Delete** in the Files table), on a sub-project row in **Organise**, or **Delete this version** on a design page. A window opens and shows what would go: the number of sub-projects, files, parts and design versions. Nothing is destroyed. Press **Move to trash**. You can add a reason; it is kept in the audit trail.

Trashed items disappear from every list and total. Opening one by its address says **ITEM_IN_TRASH** and tells you to restore it.

## When Delete is refused

The window shows the code and the reason in plain words, and **Move to trash** stays off.

- **DELETE_BLOCKED_RELEASED**: the project holds a design version that is in review, approved, released, superseded or withdrawn. These are evidence and are never removed. Use the release workflow first (recall a submission, or withdraw), then delete.
- **DELETE_BLOCKED_CHANGE_REQUEST**: an open change request refers to the version. Close or reject it on the Changes page.
- **DELETE_BLOCKED_IN_USE**: other design versions or variants are built from this file. The window lists them; tick **Also move these to the trash** to take them along. Nothing is ever added silently.
- **DELETE_BLOCKED_BUSY**: a job is still running. Wait until it finishes.

## The Trash page

Open **Trash** in the top bar. Each entry shows what it is, who deleted it and when, and how many files and versions it holds.

- **Restore** brings back exactly that entry, as it was. If its parent project is still in the Trash, restore the parent first (ITEM_PARENT_IN_TRASH).
- **Delete forever** removes the entry and its files for good. You must type its exact name. It is available only to administrators, and only when nothing in it was ever released, reviewed or referenced by a change request; otherwise the page says why. The audit trail keeps a line with who, when, what and a checksum.
- **Empty trash** deletes forever everything that is allowed and lists what was kept.

Nothing in the Trash is ever removed automatically.

## Roles

Designers, engineers and administrators can delete and restore. Only administrators can delete forever. Viewers, reviewers and approvers can look at the Trash but not change it.
