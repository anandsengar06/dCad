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

See the bottom of this file, filled in when the item was finished.
