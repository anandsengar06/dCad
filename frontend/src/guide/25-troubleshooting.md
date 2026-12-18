# Troubleshooting

You will: find what an error code means and what to do about it. Every error in DroneCAD shows a **code** (in capitals, such as `OPEN_SHELL`), a **message** with the details and a **hint**. Search this guide for the code with the box at the top.

## Uploading and reading files

| Code or message | Plain-language cause | Fix |
|---|---|---|
| Yellow box "SolidWorks part files (.sldprt) are a closed format..." | You chose a native CAD file | Export it as STEP ([Prepare your CAD file](/guide/prepare-cad)) |
| `UNSUPPORTED_FORMAT` | The file type is not a 3D format DroneCAD reads | Use STEP, IGES, STL or OBJ; sketches go in as PNG, JPG, PDF, SVG or DXF |
| `NOT_STEP` | The file is called .step but is not a STEP file, or the download was cut off | Export again as STEP AP203 / AP214 / AP242 |
| `PARSE_FAILED` | The file is damaged or uses entities the reader does not support | Export again as STEP; for meshes, re-export as binary STL or OBJ |
| `EMPTY_FILE` | No geometry, or an empty file | Check what was selected for export; upload again |
| `NO_SOLID` | Only curves or points (a 2D or wireframe file) | Export the bodies as solids; airfoils as DXF |
| `OPEN_SHELL` | The surfaces do not close: "n free edge(s) remain, so it does not enclose a volume" | Add the missing face, knit into a solid, export again ([how](/guide/prepare-cad#open-surfaces-what-they-are-and-how-to-fix-them)) |
| `SHELL_TO_SOLID_FAILED` | Surfaces were sewn but did not make a valid solid | Check face orientation; export as a solid |
| `ZERO_VOLUME` | A body encloses no volume | Remove the degenerate body in CAD |
| OPEN_SURFACE (assembly body status) | One body of an assembly is not closed | It is excluded from mass; close it in CAD if it matters |
| `BODY_TOO_SMALL` (assembly finding) | A body is only a fraction of a mm across | Probably a stray body; delete it in CAD |
| Overlap finding `AWC-INT-001` (assembly) | Two bodies overlap by more than the rule allows | Check in CAD: real clash, or modelled with overlap |
| Upload stays at INGESTING | Large multi-body files take a minute or more | Wait; the page updates by itself |
| Unit warning on the confirm page | DroneCAD is not sure of the units (mesh files) | Set **Unit scale to mm** and tick the confirmation |

## Generating a design

| Code | Cause | Fix |
|---|---|---|
| `UPLOAD_NOT_CONFIRMED` | The geometry is not confirmed | **Review geometry** and confirm |
| `ASSEMBLY_NOT_SUPPORTED` | A multi-body file cannot be generated as one section design | Use **Make production pack** on the assembly (one pack for every body), or upload one section per STEP file |
| `MAKE_PLAN_STALE` | The assembly changed after the make plan was shown | Check the reloaded plan and press **Make production pack** again |
| `MAKE_CANNOT_GENERATE` | The chosen process has no generator for that body | Choose **As drawn** or another process for the body |
| `SPAR_DOES_NOT_FIT` (one body of an assembly Make) | The section is too thin for the spar tube of that technique | Make that body **As drawn** or choose another process; the other bodies are made anyway |
| `UNSUPPORTED_PART_CLASS` | The part class cannot be generated (for example a component) | Set the right class, or install the component into a wing |
| `SEGMENTS_DO_NOT_FIT` | The chosen number of segments does not fit the printer | Use automatic segments, more segments or a larger printer |
| `SPAR_DOES_NOT_FIT`, `SPAR_TOO_THIN`, `SECTION_TOO_THIN` | The section is too thin for the spar or the structure | Thicker section, or a smaller tube / thinner skin through a rule change |
| `MATERIAL_NOT_ON_PRINTER` | The material is not allowed on that printer | Pick an allowed material |
| `WING_OUTSIDE_FUSELAGE`, `BOLTS_DO_NOT_FIT`, `PINS_DO_NOT_FIT` | The wing-to-fuselage joint does not fit | Change the wing x position or the fuselage |
| `LOFT_FAILED`, `SKIN_FAILED`, `CAVITY_FAILED`, `EPP_BOOLEAN_FAILED`, `EPP_CUT_FAILED` | The CAD kernel could not build a shape | Check the source geometry (twist, very thin tips); try slightly different options |
| `DOWEL_LENGTH_NOT_STOCKED`, `DOWEL_TOO_LONG_FOR_BULKHEAD`, `DOWEL_STOCK_MISSING` | No stocked dowel length (`JNT-DWL-001`) fits the joint | Ask your rule administrator to add the length named in the hint to the dowel stock list |
| `PILOT_HOLE_RULE_MISSING` | A hatch screw's fastener rule has no pilot hole size | Ask your rule administrator to add `pilot_hole_diameter_mm` to that fastener |
| `RULE_MISSING`, `RULE_UNSUPPORTED` | A rule the generator needs is missing or unusable | Tell your rule administrator the rule named in the message |
| `EPP_LIVING_HINGE_NOT_SUPPORTED` | The EPP rule asks for a living hinge, which is not built | Ask your rule administrator to use the tape hinge |
| `LIVING_HINGE_MATERIAL_NOT_RULED` | The printing material has no allowable strain in the living-hinge rule | Use the pin hinge, or print a coupon and have engineers add the material to the rule |
| `LIVING_HINGE_THICKER_THAN_SKIN` | The hinge web would be thicker than the printed skin | Use the pin hinge, or have the rule's web thickness reduced |
| `EPP_HINGE_SECTION_TOO_THIN` | The wing is too thin at a plastic hinge to leave the rule's foam around its pocket | Move the hinge line forward, or pick a shorter or thinner hinge part |
| `EPP_HINGE_NO_LAYOUT` | No hinge spacing fits the surface (length, ends, horn, maximum spacing) | Make the surface longer, pick a narrower hinge, or move the servo / horn |
| `EPP_HINGE_PART_UNKNOWN` | The hinge part is not in the rule's catalogue | Choose a listed part (the message lists them) |
| `COS_HINGE_HITS_SPAR` | A hinge pocket comes too close to the spar channel | Move the hinge line aft or pick a shorter hinge |
| `COS_PLASTIC_HINGE_EPP_ONLY` | Plastic hinges were asked for on a printed wing | Use the pin or living hinge, or make the wing EPP moulded |
| `COS_HINGE_NOT_FOR_METHOD` | The living or plastic hinge was asked for on a composite or foam + plastic wing | Use the pin hinge on that method |
| `COS_LIVING_DISCONNECTED` | The living-hinge cut would split the segment in two | Move the control surface or use the pin hinge |

## Components and control surfaces

| Code | Fix |
|---|---|
| `COMPONENT_DOES_NOT_FIT` | Not enough height inside: move toward the root or the thickest part of the chord, rotate 90°, or use a smaller component |
| `COMPONENT_HITS_SPAR`, `COMPONENT_HATCH_HITS_SPAR`, `COMPONENT_CABLE_HITS_SPAR` | Move fore or aft of the spar (the hint gives a chord % that works) |
| `COMPONENT_ACROSS_JOINT`, `COMPONENT_NEAR_JOINT`, `COMPONENT_HITS_QR_BOSS` | Move it inside one segment, away from the joints |
| `COMPONENTS_COLLIDE`, `COMPONENT_HATCH_FRAMES_COLLIDE` | Move one of the components |
| `COMPONENT_OUTSIDE`, `COMPONENT_CABLE_OUTSIDE` | Use positions nearer the middle of the section |
| `COMPONENT_CUT_FAILED` | Move it slightly and try again |
| `COMPONENT_NOT_FOR_WING`, `COMPONENTS_WING_ONLY` | That component or design type does not take components |
| `SNAP_FIT_STRAIN_EXCEEDED` | The snap beam bends too much for the material; use Screws or change `JNT-SNP-001` |
| `SNAP_FIT_CLAMP_REQUIRED` | The rules require screws for this component type |
| `SNAP_FIT_PRINT_ONLY` | Snap-fit covers only on printed wings; use Screws or Auto |
| Other `SNAP_FIT_*` (`BEAM_TOO_LONG`, `BEAMS_CLASH`, `HITS_MOUNT_HOLE`, `PLATE_TOO_THICK`, `NO_MATERIAL_LIMIT`...) | The snap-fit cannot be made here; use Screws or Auto |
| `QR_NO_ROOM` and other `QR_*` | No room for the quick-release pin; turn quick-release off or change the segment layout |
| `QR_ROOT_NOT_CAPTURED`, `QR_ROOT_NO_ROOM`, `QR_ROOT_ACCESS_NO_ROOM`, `QR_ROOT_HITS_FRAME`, `QR_ROOT_PIN_TOO_SHORT` | The wing-to-fuselage root pin or its access hatch cannot be made; see [Mount a wing on a fuselage](/guide/generate-and-validate) |
| `COS_ACROSS_JOINT` | Keep the control surface inside one segment |
| `COS_HITS_SPAR` | Move the hinge line aft |
| `COS_HITS_COMPONENT`, `COS_CUTS_CABLE` | Move the surface or the component |
| `COS_HITS_QR_BOSS` | Keep clear of the joint, or turn quick-release off |
| `COS_OUTSIDE_WING`, `COS_HINGE_NOT_STRAIGHT`, `COS_TOO_SHORT`, `COS_TOO_THIN`, `COS_OVERLAP`, `COS_BAD_INPUT` | See [Control surfaces](/guide/control-surfaces) |
| `SKETCH_EMPTY`, `SKETCH_UNREADABLE`, `SKETCH_FORMAT` | One closed outline, ASCII DXF or SVG, in mm |
| `DESIGN_FROZEN` | The version is approved or released (or in review, for point masses); **Create new version** |

## Waiting for a big calculation

The first time you open a large assembly (dozens of bodies) the app reads the file or measures every part, which can take from about a minute up to a few minutes. While it works, a **Computing** banner shows what is really happening: the current stage, the step it is on out of the real number of items ("step 12 of 92") and the seconds elapsed. The banner never guesses a percentage or a time left; a stage without a known count shows only the stage name and the elapsed time. Later opens use the stored result and are instant (the banner does not appear). If the banner turns red, read the code, message and hint in it; it is the same text the page shows. Nothing is lost by waiting, and the numbers are identical to what you would get without the banner.

## Plans (production, moulding, CNC, assembly, quality, balance)

| Code | Fix |
|---|---|
| `DFM_RULES_MISSING`, `MOULDING_RULES_MISSING`, `CNC_RULES_MISSING`, `WORKINST_RULES_MISSING`, `QUALITY_RULES_MISSING`, `BALANCE_RULES_MISSING`, `EPP_RULES_MISSING`, `TECHNIQUES_RULES_MISSING`, `VARIANT_RULES_MISSING` | That rule file is not in the active rule set; your rule administrator adds it ([Rules](/guide/rules)) |
| `TOO_MANY_PARTS`, `CNC_MESH_TOO_LARGE` | Too big for one run; use a sub-assembly upload |
| `POINT_MASS_INVALID` | A point mass row has a missing name or a non-number |
| `BAD_VOLUME`, `BAD_TAKT`, `BAD_PULL`, `BAD_EJECT`, `BAD_FINISH`, `BAD_LOT_SIZE` | A value you typed is out of range; correct it |
| `UNKNOWN_STOCK`, `UNKNOWN_MACHINE`, `UNKNOWN_FINISH`, `UNKNOWN_PROCESS`, `UNKNOWN_MATERIAL` | The choice is not in the rules (any more); pick another |
| `WI_TORQUE_RULE_MISSING` (step says STOP) | Add a torque rule before using that step on the line |
| `MOULD_DRAFT_*` | The automatic draft copy cannot handle that face; add draft in CAD |
| `NOT_MACHINED`, `NOT_MOULDED` | That part is not in this analysis (see the "not machined / not moulded" list for the reason) |

## Release and sign-in

| Code | Fix |
|---|---|
| `RELEASE_BLOCKED` | Fix or waive each blocking check ([Release sign-off](/guide/release)) |
| `SEPARATION_OF_DUTIES` | Only with a company policy asking for a second person: another person must do this step |
| `RELEASE_POLICY_NOT_ONE_PERSON` | Your company's policy asks for other people, so use the separate release steps |
| `PERMISSION_DENIED` | Your role does not allow it; ask an administrator |
| `NEWER_RELEASE_EXISTS` | A newer version is released; withdraw it first or release a new version |
| `PACKAGE_INTEGRITY_FAILED` | A package file changed; regenerate and tell your administrator |
| `COMMENT_REQUIRED` | Write a longer comment or reason |
| `ACCOUNT_LOCKED` | Too many wrong passwords; wait or ask for a reset |
| `AUTH_REQUIRED`, `SESSION_ENDED`, `TOKEN_EXPIRED` | Sign in again |
| `CSRF_ORIGIN_MISMATCH` | The page was opened from a different address; open DroneCAD from its normal address |
| "Cannot reach the DroneCAD server" | Press **Try again**. Desktop: start DroneCAD again; server: tell IT. Files and designs are kept. A file that was still "Ingesting" is read again when the app starts; a design that was being made is marked FAILED with `JOB_INTERRUPTED` so you can build it again |

## Results that look wrong

| What you see | Likely cause | What to do |
|---|---|---|
| **rules changed since** on a design | Rules changed after it was generated | Regenerate (new version), or accept and waive at release |
| Rules chip says **placeholder** | Example rule values | Ask when your company's released rules will be installed |
| Mass "unknown" or "lower bound" | Parts without a material or with an untrusted volume | Set materials; for meshes the volume may never be trusted |
| CG far outside the range | Point masses missing, or x entered with the wrong sign | Check point masses in the [Balance](/guide/balance) tab |
| Costs look unrealistic | Placeholder DFM values | Your production engineers set real values in the rules |
| A plan says the design used older rules | Plans always use the active rules | Regenerate the design to match |
