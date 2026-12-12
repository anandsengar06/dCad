# Mould-ready output for EPP and injection moulding (roadmap item 5)

Goal: a person making an EPP-moulded or injection-moulded part gets, from one Make, what a toolmaker needs to quote and cut
the mould, without extra steps. Rule checks and estimates only: **rule-checked is not a structural analysis, not a mould-flow
simulation, not a tool design approval and not an airworthiness certification.** Every rule value is PLACEHOLDER until the
engineers release `moulding.yaml` and `epp.yaml`.

## 1. Audit: what already existed (before this item)

| Piece | What it does | Where it is reached |
|---|---|---|
| `moulding/parting.py` | Pull axis (DFM pull-axis logic), core / cavity half per face, parting line loops (flat plane or stepped), undercuts with a proposed slide / lifter, through-hole shut-offs, **signed draft per triangle** against `MLD-DFT-*` | Moulding report per part |
| `moulding/draftfix.py` | DERIVED draft-corrected copy (planar walls tilted about their parting edge, `MLD-DCR-001`); refuses curved faces; never touches the source | Only when the person ticks / accepts `draft_fix` |
| `moulding/gating.py` | Injection gates by flow length / wall (`MLD-INJ-001`, `MLD-MAT-*`), weld lines, clamp, press; bead-foam wall (p10 / min vs bead layers), fusion thickness, uniformity and fill guns (`MLD-FOAM-001`); a hard-coded steam-vent hint | Moulding report |
| `moulding/ejection.py` | Ejector pins on flat core-side faces (`MLD-EJ-INJ`, `MLD-EJ-FOAM`) | Moulding report, viewer markers |
| `moulding/tooling.py` | Per-part report (findings with `rule_id`), shrink, warpage, cavities, mould size, SPI class, tooling list | All moulding endpoints |
| `moulding/export.py` | Core / cavity inserts (STL, STEP when small), shrink-scaled cavity shape, `tooling_brief.md`, report md / csv / json, manifest | `GET .../moulding/export` and the design export (`package/moulding/`) |
| `app/moulding_service.py` | Part selection (body tag, material family, stored choice), cache, append-only choices (`MouldingChoice`), routes for uploads and designs, viewer payload (4 face classes + markers + parting segments), package hook | API; full design page **Moulding** tab; upload **Moulding** page; design export / production pack (also assembly Make designs, through `as_drawn_tag`) |
| `generate/epp_design.py` | EPP shells split on a parting surface, spar channel, printed PETG root fitting (tube socket), push-fit pockets with a cover per pocket, tape-hinged foam control surfaces; runs `part_report` on every EPP part (`summary.moulding`) | EPP Make (`epp_moulded`), `epp_moulding.csv` in the EPP package |
| `generate/horn.py` | Printed control horn (`JNT-HRN-001`) as its own part | Print and composite / foam control-surface paths only |
| Simple mode | Download production pack button; moulding findings appear only inside the generic issue list | `simple/Workspace.tsx` |

## 2. Gap list (what was missing for the goal)

1. **Draft map.** Draft per face was computed, but the viewer only showed 4 classes (cavity OK, core OK, low draft,
   undercut). No coloured map in degrees against the rule minimum, no toggle.
2. **Parting line display.** The parting segments were always drawn; no toggle, and no toolmaker-readable
   parting / pull data file (only buried inside `moulding_part_report.json`).
3. **Wall-thickness map.** Only aggregate wall numbers (p10 / median / p90). No map, no thin / thick spot locations, and
   **no injection wall check in the moulding report at all** (thin walls: short shot; thick walls: sink) - that existed only in
   the generic DFM plan (`DFM-PRC-INJ`). EPP had bead-layer and fusion checks but no spot locations.
4. **Vents.** Ejector pins had a rule; steam vents were a hard-coded hint, air vents for injection were not mentioned; no
   rule supported either.
5. **Mould pack.** The production pack had `moulding/` (inserts, briefs, reports) but:
   no part STEP next to the tooling data, no per-part parting / pull data file, no HTML or PDF summary sheet listing every
   finding with its rule id and the PLACEHOLDER warning, no single "ready / needs attention" status.
6. **Simple mode.** No mould card: production staff could not see whether the mould pack is ready, or why not, in plain
   words.
7. **EPP control surfaces.** The foam control surface had no horn and no linkage: a WARN said "not generated". The printed
   horn (`JNT-HRN-001`, 16 x 8 mm pad) is meant for a rigid skin; glued to bare foam it peels.
8. **EPP root joint.** The root fitting is a plain printed tube socket: nothing stops it turning in the foam and nothing
   says how it goes into the mould (moulded-in insert vs bonded afterwards).
9. **Standard EPP covers** (one cover per pocket, every cover a different size) and **moulded-in locating keys** between the
   upper and lower EPP shells: not done (roadmap items folded into #5 where natural).

## 3. What was built (see section 5 for limits)

| Gap | Built | Where |
|---|---|---|
| 1 draft map | Per-triangle signed draft and required draft sent to the viewer; **Draft map** view bands faces against the rule (undercut / below rule / at rule +1° / above) with the rule id in the legend | `moulding_service.viewer_payload`, `MouldingViewer.tsx`, `mouldBands.ts` |
| 2 parting display + parting/pull file | **parting line** toggle in the viewer; `<part>/parting_pull.json` (pull, ejection and cavity halves, parting plane or stepped line, undercuts, shut-offs, draft, ejection, vents, shrink) | `moulding/pack.py` |
| 3 wall map | Inward-ray wall map (thin side raw ray, thick side sphere-capped), min / max / p10 / median / p90 / uniformity against `MLD-WALL-INJ` (short shot, sink) or `MLD-WALL-FOAM` (EPP bead fill), up to 5 thin and 5 thick spots; **Wall map** view; `wall_map.json` | `moulding/wallmap.py`, `tooling.py` |
| 4 vents | `MLD-VNT-INJ` air vents along the parting line and at weld lines; `MLD-VNT-FOAM` steam vents per tool half; notes only | `wallmap.vents` |
| 5 mould pack | `mould_pack/` in the design package (manifest hashed) and the tooling export ZIP: per part STEP (byte copy of the package STEP, else STEP from the mesh, else STL with a note), `parting_pull.json`, `wall_map.json`, draft-corrected STL + change record **only after a person accepted it**, `mould_pack.json`, `mould_pack_summary.html` (every finding with rule id, PLACEHOLDER box, rule-checked wording, light / dark, printable to PDF). Deterministic (STEP header pinned). `GET .../moulding/pack` | `moulding/pack.py`, `moulding_service.py` (`MLD-PACK-001`) |
| 6 Simple card | "Mould pack ready / needs attention (N)", top issues in plain words, rule id under **Why?**; hidden when no part is moulded. Advanced: same card with all issues and the `mould_pack/` file list | `MouldPackCard.tsx`, `simple/Workspace.tsx`, `MouldingTab.tsx` |
| 7 EPP horn / linkage | Insert horn `...-CSnn-HRN`: printed arm of `JNT-HRN-001` on a larger bond plate glued into a recess moulded into the surface; recess-depth check (`EPP_HORN_RECESS_TOO_DEEP`); "needs part data" WARN while `insert_part_number` is empty; pushrod + guide-tube note when a servo is near | `generate/epp_design.py` (`EPP-LNK-001`) |
| 8 EPP root joint | Root fitting as a moulded-in insert with anti-rotation keys and matching key slots in both shells (fit checked against the minimum foam wall, else WARN and no keys) | `generate/epp_design.py` (`EPP-RJT-001`) |

New rule ids (all values PLACEHOLDER): `MLD-WALL-INJ`, `MLD-WALL-FOAM`, `MLD-VNT-INJ`, `MLD-VNT-FOAM`, `MLD-PACK-001` (moulding.yaml), `EPP-LNK-001`, `EPP-RJT-001` (epp.yaml). Each has a JSON schema, a strict pydantic model and loader cross-checks (wall max > min; foam min wall >= bead layers x bead diameter and <= foam max thickness; steam vent narrower than a bead; one wall / vent rule per family; vent kind matches the family; horn material is a polymer; insert bond plate not smaller than the printed horn plate; key height below the minimum foam wall). Invalid values refuse to load with the rule id.

## 4. Remaining work

- Standard EPP covers (`epp_design.py`, servo / battery bay covers) and moulded-in locating keys between the shells: not done.
- Pushrod guide-tube channel geometry in the foam and the servo-arm slot: notes only.
- The horn insert is a generic shape until a supplier part number is entered (`EPP-LNK-001 insert_part_number`).
- The two thin-foam checks (`MLD-FOAM-001` p10 wall and `MLD-WALL-FOAM` thin area) can report the same thin area twice; both are kept because they are separate rules.
- PDF output is via the browser's print of `mould_pack_summary.html`; no server-side PDF.

## 5. Limits

Rule-checked is not a structural analysis, not a mould-flow simulation, not a tool design approval and not an airworthiness certification. The wall map is a sampled estimate (rays and sphere caps on the mesh); vents are counts and notes, not a vent design; straight X / Y / Z pulls only; every rule value is PLACEHOLDER until engineers release `moulding.yaml` and `epp.yaml`.
