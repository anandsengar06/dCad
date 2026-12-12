# Change requests and version comparison (WP-D)

User-facing summary of what is built. The plan is [CHANGE_REQUESTS_PLAN.md](CHANGE_REQUESTS_PLAN.md) (section WP-D), the background is [CHANGE_REQUESTS_RESEARCH.md](CHANGE_REQUESTS_RESEARCH.md), the how-to for people is guide section 31 in [USER_GUIDE.md](USER_GUIDE.md). Rules: `config/rules/changereq.yaml` (CHG-REC-001, CHG-TOL-001, CHG-DOC-001, CHG-REL-001, CHG-CAR-001, CHG-TLG-001), all PLACEHOLDER. Without that file every endpoint answers `CHANGEREQ_RULES_MISSING` (409).

**Warning.** This is a rule-checked comparison of stored versions. It is not a structural, thermal, EMI, aerodynamic or airworthiness analysis. A person decides what is accepted.

## Principles

* A change request is a record (reason, requested change as free text, who, when). It never changes a design, never releases anything, and never alters a released version. The new version N+1 is made with the existing tools; the normal review and approval applies.
* The comparison is a pure function of the two stored versions, the active rule set and the accepted choices. No timestamps are in it; the same input gives the same JSON, reports and `comparison_sha`.
* Every finding and every row carries a rule id (`CHG-*`, or the original id of a validation finding).
* Cost delta only from recorded unit prices, per currency; a missing price is listed, never estimated. Tooling delta lists only affected tools and gives no EUR value unless `CHG-TLG-001` has `report_eur_values: true` and rework costs per family.
* Carry-over of accepted choices is offered per part for unchanged part numbers and is applied only by an explicit confirmation of a named person. Offers are recomputed at confirmation time; one bad item refuses the whole request.

## Data

Tables `change_requests` and `change_request_events` (created by `create_all`; see DATA_MODEL.md). Events are append-only (database triggers). Every state change also writes a hash-chained audit entry (`changereq.created`, `changereq.status`, `changereq.edited`, `changereq.new_version`, `changereq.compared`, `changereq.carry_over`).

Statuses are those of CHG-REC-001: open, in_review, accepted, rejected, closed (terminal: rejected, closed). Requests are never deleted (history is kept); close or reject them.

## API

| Method and path | Purpose | Permission |
|---|---|---|
| `GET /api/change-requests/meta` | statuses, minimum reason length, policy flags, rule ids | view |
| `POST /api/designs/{id}/change-requests` | file a request against a base version (`title`, `reason`, `patch`, optional `new_design_id`) | generate_design |
| `GET /api/projects/{pid}/change-requests`, `GET /api/change-requests/{id}` | list, one request with its events | view |
| `PATCH /api/change-requests/{id}` | status, title, reason, patch, link `new_design_id` | generate_design |
| `POST /api/change-requests/{id}/new-version` | create N+1 as a copy of the base options and link it | generate_design |
| `POST /api/change-requests/{id}/compare` | run the comparison, store `comparison_sha`, record the event | generate_design |
| `GET /api/change-requests/{id}/comparison` | live comparison, `matches_stored_sha` | view |
| `GET /api/change-requests/{id}/report?format=md\|html\|xlsx\|csv\|json` | the report of the request | view |
| `GET /api/designs/{a}/compare/{b}?format=...` | compare any two READY versions of one project | view |
| `GET /api/change-requests/{id}/documents` | CHG-DOC-001 staleness and released files to reissue | view |
| `GET /api/designs/{id}/stale-documents` | release hint: documents of this version out of date relative to the newest later version, open requests, `blocks_release` (false unless CHG-REL-001 is on) | view |
| `GET /api/change-requests/{id}/carry-over` | offers and withheld choices | view |
| `POST /api/change-requests/{id}/carry-choices` | confirm items `[{store, part_no}]` (`confirmed_by` is the signed-in user), refused for a frozen N+1 | generate_design |

Errors are `{code, message, hint}`: `REASON_TOO_SHORT`, `PATCH_REQUIRED`, `BAD_STATUS`, `CHANGE_REQUEST_CLOSED`, `CHANGE_REQUEST_WRONG_PROJECT`, `NO_NEW_VERSION`, `COMPARE_NOT_READY`, `COMPARE_DIFFERENT_PROJECT`, `COMPARE_SAME_DESIGN`, `CARRY_NOT_OFFERED`, `CARRY_TARGET_FROZEN`, `CHANGEREQ_RULES_MISSING`.

## What is compared

Geometry by part number (volume and position tolerances of CHG-TOL-001; mass only counts where geometry or material changed, because mass is derived), options, mass and CG (balance report of the active rule set for both versions), findings (design + balance (CG) findings as the release gate evaluates them; new, resolved, changed, keyed by check, rule id and part; counts per version and `balance_a` / `balance_b` = checked or not_checked with the code), BOM with the sourcing columns, cost (recorded prices, per currency), tooling (one mould per moulded part number and one CNC program per machined part number, from the stored parts and accepted choices; identical-part and mirror sharing needs the full moulding report), and document staleness. An input that no rule classifies (an unknown design option) is treated as a geometry input so documents are reported stale rather than silently current.

## Known limits

* The BOM prices come from the supplier directory as it is now, for both versions (the directory is not versioned).
* Tooling is derived at part-number level (see above); the moulding report remains the source for the full tool list.
* Documents that the CHG-DOC-001 map does not cover (for example nomenclature files) are listed as unmapped in the released-package section.
* The `release_record` document is reported out of date whenever any of its inputs changed.
* The release panel is not changed; `stale-documents` is the API for a hint.
