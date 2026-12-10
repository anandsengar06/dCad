# One Make for a whole airframe (assembly Make)

Upload the airframe STEP, confirm the bodies once, press **Make production pack**, download ONE zip with every part, the parts list (BOM)
and the work instructions. Rule-checked against the configured rule set only: **not a structural analysis and not an airworthiness
certification**. State is DRAFT until a person approves a release (existing release gate).

Code: `backend/dronecad/app/assembly_make.py` (proposal, routes, job), called from `pipeline.generate_job` for designs with
`method = "assembly"`. UI: `frontend/src/simple/AssemblyMake.tsx` in the Simple workspace. Tests: `backend/tests/test_assembly_make.py`,
`frontend/e2e/assembly_make.cjs`.

## Flow

1. Upload the multi-body STEP (assembly import, [ASSEMBLY_SKIP.md](ASSEMBLY_SKIP.md) for skip / delete).
2. Confirm the bodies (roles, materials: the material suggestion `MAT-AUTO-*` can fill them) - **Looks right**.
3. The workspace shows the **make plan**: one row per included body with the proposed process, why, and the rule behind it. Change
   any row (process; for a section DroneCAD can build: *Built by DroneCAD* or *As drawn*).
4. **Make production pack** (one button) - a new design version is queued as a background job; the page shows its progress
   (`GET /api/progress/design/{id}/make`: stage and "part i of n", no invented percentages).
5. The result lists every body as **Ready**, **Needs attention** (a FAIL check on that part), **Failed** (not made: code, message,
   what to do), **Bought** (parts list only) or **Skipped**, and has one **Download production pack** button.

## API

| Route | What it does |
|---|---|
| `GET /api/uploads/{id}/make-plan?volume_per_month=` | The proposal per body. No geometry work per request: single-part classes are cached in the upload folder (`make_classes.json`, keyed by file hash). |
| `POST /api/uploads/{id}/make` | `{confirmed_by, volume_per_month?, plan_hash?, parts: [{part_no, choice, build?}]}`; parts not listed keep the proposal. Creates the design (201) with TechniqueChoice rows per part and an audit entry `design.assembly_make`, then queues the job. |
| `POST /api/uploads/{id}/designs` | Unchanged for single sections; for an assembly it still answers `ASSEMBLY_NOT_SUPPORTED` (422), now pointing to `/make`. |

Errors (`detail = {code, message, hint}`): `NOT_AN_ASSEMBLY` (409), `ASSEMBLY_NOT_READY` (409), `TECHNIQUES_RULES_MISSING` (409),
`MAKE_PLAN_STALE` (409: bodies, materials or skips changed since the plan was shown), `BAD_VOLUME`, `PART_NOT_FOUND`,
`PART_LISTED_TWICE`, `UNKNOWN_CHOICE`, `UNKNOWN_BUILD`, `MAKE_CANNOT_GENERATE`, `NOTHING_TO_MAKE` (422).

## How the process is proposed

First rule that applies wins (each row carries `reason` and `rule_id`):

0. A choice carried over from an earlier revision and confirmed by a person ([REMEMBER_DECISIONS.md](REMEMBER_DECISIONS.md), `CHG-REM-001`),
   when it is still possible for this body (`bought`, or among the body's options). The row carries `carried_from {rev, upload_id, label}`;
   a carried *generate* build that is no longer possible falls back with a `carry_note`.
1. A process family a person already chose for the body (Techniques choice / confirm page): `purchased` means bought.
2. Confirmed role *hardware*, or largest size within the hardware size rule (`DFM-ASM-001`, 25 mm in the shipped rules): **bought**.
3. Confirmed role *spar tube*: **bought** (catalogue tube).
4. The technique catalogue (`techniques.yaml`, `TEC-*`) for the body's part class and the volume, best verdict first, preferring a
   technique whose materials are of the same family as the body's material (for example EPP foam for an EPP body).

The part class comes from the single-part shape analysis when it recognises a wing, tail, fuselage or control surface, else from the
confirmed role (`rib_plate`, `spar_tube`, `hardware`, `complex`), else *fittings*. **Build**: *generate* when the technique has a
generator for that class, the body is a closed solid and the shape was recognised with at least medium confidence; otherwise *as drawn*.

## What the job does per body (file order)

| Build | Result |
|---|---|
| **generate** | The body goes through its technique's section generator exactly as a single design (EPP moulded, print, composite, foam). The section is normalised with the single-part analysis, built, and placed back in the aircraft frame; part numbers are the body's part number plus the generator's suffix (`ASM-001-B002-SHU`). Its full package is kept under `parts/<body part no>/` (in the section's own frame). |
| **as drawn** | The body as modelled, never changed: `parts/<no>.step`, `.stl` (and `.3mf` for printed parts). DFM feasibility for the technique's processes (best of them) from the measured model; a technique without DFM process rules gets a WARN `asm.process_not_checked`. An open surface or invalid body is carried but gets FAIL `asm.not_makeable`. |
| **bought** | BOM line only (standard part), mass from the material when one is assigned. |
| **failed** | Any error of that body (`GenerationError` code / message / hint, or `INTERNAL`): FAIL `assembly.make_failed` with the technique rule id, a FAILED line in the BOM and `parts_status.csv`, the body shown in the model. The other bodies are still made. |

Assembly checks: overlapping bodies from the import (`AWC-INT-001`) when both are in the pack, the mass budget (`MSB-TOT-001`, a lower
bound when some parts have no mass), skipped bodies (WARN), and `analysis.structural` (WARN: no structural, flutter or airworthiness
analysis). The balance (CG) is computed and counted as for every design (`balance_check`, release gate).

## The pack

`GET /api/designs/{id}/export` (the same route as every design) zips:

```
README.md              status table, FAILED parts with code / message / fix, disclaimer (no timestamps)
parts_status.csv       one line per body (incl. skipped)
assembly_make.json     the confirmed plan (who, volume, per body: choice, build, reason, rule) and the result
bom.csv, bom.xlsx      every part; failed bodies as FAILED, bought as Bought
findings.csv           every check with its rule id
parts/<no>.step|.stl|.3mf      bodies made as drawn
parts/<no>/...                 sections built by a generator (their own full package)
assembly.step          every made and bought part in place
nomenclature.csv, design_document.md (with the balance section), assembly_instructions.md, wireframe / exploded SVGs
production_plan.*, moulding/, assembly/ (work instructions), quality/, cnc/ ...   added on download like any design
manifest.json          SHA-256 of every file
```

## Determinism and performance

Bodies are processed in file order; part numbers come from the body part numbers; text files carry no timestamps. Two Makes of the
same plan give the same file list, part numbers, BOM and status (STEP headers carry a timestamp, so binary CAD files differ byte-wise).
The plan request is cheap after the first call (cached classes); the lists in the UI are paged (20 rows), so a 92-body airframe stays
usable. Generated sections take the generator's time (for example about 20 s for an EPP wing).

## Limits

- Sections built by a generator use the generator's defaults (no components, control surfaces or quick-release options per body yet);
  change them by making that section as its own design if needed.
- As-drawn parts are checked (DFM), never modified; a needed change goes back to CAD.
- Bought parts have no supplier or price data unless a sourcing directory provides it.
- The bay check refuses an assembly-Make design (`ASSEMBLY_NOT_SUPPORTED`): run it on the upload.
