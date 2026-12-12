# Change requests and version comparison

You will: record why a design version should change, compare version N with version N+1, see which documents are now out of date, and carry over the accepted manufacturing choices of unchanged parts, with a person confirming each one.

## What a change request is

A late change (a bigger battery, a heavier payload) starts as a **change request**: a title, a reason (at least 10 characters), who asked, when, and the requested change as free text. It is a record. It does **not** change any design, it does **not** release anything, and the normal review and approval still applies to the new version. A released version is frozen and is never altered.

Open **Changes** in the top bar and choose the project.

1. **File request**: pick the version to change (the base), write the title, the reason and the requested change. The request starts as *open*.
2. **Create next version** makes version N+1 as a copy of the base version's settings (the same thing as **New version** on the design page), and links it. Then make the requested change on that new version with the usual tools (components, control surfaces, point masses). The text of the request is a description; nothing is applied from it automatically. You can instead **link an existing version** of the same project.
3. **Compare and store hash** runs the comparison and records its hash and who ran it. **Refresh view** shows the live comparison and warns when the versions changed since the stored one.
4. Set the status (open, in review, accepted, rejected, closed) as the work moves on. A rejected or closed request is kept as it is; open a new one for further changes. Every step is in the history of the request and in the audit trail.

You can also compare **any two ready versions** of a project without a request.

## The comparison

Every row names the rule that produced it (`CHG-*`, or the original rule id of a validation finding).

- **Geometry**: parts added, removed or changed by part number (volume, bounding box, centroid, mass, material, process, features). Differences inside the tolerances of `CHG-TOL-001` are not changes.
- **Mass and CG**: total mass, CG position and CG in % MAC for both versions, with a warning when a change is larger than the `CHG-TOL-001` thresholds.
- **Findings**: pass / review / fail of N and N+1 (design + balance checks; **balance not checked: CODE** when a version's balance check could not run), then new, resolved and changed FAIL and WARN findings with their rule ids, including balance findings such as `BAL-CG-001`.
- **Bill of materials and cost**: what changed per part, including the sourcing columns. The cost delta uses recorded unit prices only, per currency. A purchased part without a price is listed as unpriced; nothing is estimated.
- **Tooling and process**: only the moulds and CNC programs that are new, obsolete or affected by a changed part. **No EUR value** is shown unless the company enables it in the rules (`CHG-TLG-001`) and has entered the rework costs.
- **Documents out of date** (`CHG-DOC-001`): for each document (design document, BOM, findings, balance, assembly instructions, production plan, moulding report, tooling list, CNC report, work instructions, quality plan, release record, variant matrix) whether it is *up to date* or *out of date* and why. For a released base version the report lists the files of its released package that must be **reissued** from the new version. The released package itself is never changed. Files that are not covered by the dependency map are listed so you can judge them by hand.

Download the report as **MD**, **HTML**, **XLSX** or **CSV**. The comparison has a stable **hash**: the same two versions with the same rules and choices always give the same hash.

> **Note:** an open change request does not block releasing a version unless the company switches that on (`CHG-REL-001`). The design page's release information can show which documents are out of date when a newer version exists.

## Carry over accepted choices

Moulding, CNC and production choices that a person accepted on version N can be offered for N+1, **per part, only for part numbers that did not change** (same geometry within tolerance, same material and process). The list shows each choice, whether N+1 already has it, and whether it would replace a choice already on N+1. Changed and new parts get no offer; the reasons are listed.

Nothing is applied by comparing or by looking at the list. **Tick** the choices you accept, optionally write a note, and press **Confirm carry-over**. The app records who confirmed, when and where the choice came from; the choices are added to N+1 (the old ones stay in its history). A frozen (approved or released) N+1 refuses the carry-over: create another version.

## Roles

Filing, comparing and confirming need the same permission as generating a design (designer, admin). Everybody who can view can read the comparison and the reports.

## What this is not

The comparison is a rule-checked list of differences. It is not a structural, thermal, EMI or aerodynamic analysis, and the rule values are placeholders until the company's engineers replace them. The tool never decides that a change is acceptable: a person does.
