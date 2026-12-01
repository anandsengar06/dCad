# CNC machining (ribs, metal fittings, joint hardware)

Status: built (rule checks and ESTIMATES). Module `backend/dronecad/cnc/`, rules `config/rules/cnc.yaml` (CNC-* rules, **PLACEHOLDER**
values), API `/api/{uploads|designs}/{id}/cnc`, UI: **CNC** tab on the design page and the `/uploads/{id}/cnc` page (link "CNC" on the
project page).

> Rule checks and estimates only. This is **not** a CAM program, **not** a toolpath or collision verification, **not** a process or
> machine approval (the machinist / CAM programmer remains responsible for toolpaths, feeds and speeds, fixturing and first-off
> inspection), **not** a quote and **not** a structural analysis. **No G-code is generated**: parts are programmed in the customer's
> CAM system from the source model. Every number comes from a PLACEHOLDER rule until engineers release `cnc.yaml`.

## Which parts are machined

| Source | Rule |
|---|---|
| Assembly body tag `machined`, `cnc_milled_metal_fitting`, `cnc_turned_hardware`, `cnc_routed_plate` or `plate_cut` | machined |
| Tag `foam_moulded`, `injection_moulded`, `composite`, `purchased`, `printed` | not machined (reason listed) |
| No tag: material family metal / wood | machined |
| No tag: composite material | machined only when the geometry is a flat plate |
| No tag: polymer / foam material | not machined (moulded or printed) |
| No tag and no material | machined when the geometry is a plate, prismatic or turned part that fits a machine |
| Design standard parts (fasteners, sleeves) | purchased, unless a person chooses `machined` |
| Stored choice (`POST .../cnc/choices` `process: machined / none`) | wins over everything above |

On the assembly confirm table every body gets a **suggested process** (`dronecad/cnc/suggest.py`, CNC-CLS-001 thresholds): flat
`rib_plate` bodies -> CNC routed plate, round bodies with >= 30 % cylinder area that fit the lathe -> CNC turned hardware, compact
prismatic blocks / hardware with plane + cylinder faces -> CNC milled fitting. The role is never changed; one click applies the tag.

## Per part (deterministic, mesh based, mm, part box frame)

| Step | Method | Rule ids |
|---|---|---|
| Class | **plate**: every face along / across the thinnest axis, >= 90 % of the caps at the two extreme levels, profile / thickness >= ratio; **turned**: >= `turned_min_rotational_area_pct` of the area has normals in the plane through one axis, round cross-section, >= 20 % curved area (so square bars are not turned); **prismatic**: free-form (compound-angle) area <= `prismatic_max_free_form_area_pct`; else **needs 5-axis / not machinable** (FAIL). | CNC-CLS-001 |
| Holes | concave wall patches perpendicular to an axis whose vertices fit one circle (rms / r below the rule), cover >= 300 deg and face the centre; floors (flat or drill point) belong to the hole; through / blind from axis rays at mid depth. Tap-drill match -> thread proposal (M3 = 2.5 mm, M4 = 3.3 mm ...) with the go / no-go thread gauge; clearance-hole match; library drill; > max drilled -> bore; else non-standard WARN. Deep holes (depth / d > rule) WARN; blind threads shorter than the engagement WARN; enclosed cavities FAIL. | CNC-TOOL-001, CNC-THR-* |
| Inside corners | concave edges parallel to an access axis; turn > `sharp_corner_min_turn_deg` = sharp (radius 0); smaller turns are facets of a tessellated fillet, radius = chord / (2 sin(turn / 2)). Corners where one face is a floor reachable perpendicular to the edge are floor corners (a flat end mill leaves them) and are not flagged. Radius < smallest end-mill radius (router: cutter radius) FAIL with the location; < preferred tool radius WARN. | CNC-TOOL-001, CNC-PLT-001 |
| Access and setups | recessed face regions are reachable as a **floor** from their own direction (visible: axis rays from the largest triangles) or as a **wall** by the side of a tool along a perpendicular axis (rays from just off the face run free); holes from their open ends. One-option regions fix a direction; the rest are covered greedily (most open elements, then area, then +Z -Z +X -X +Y -Y). Setups = primary (most feature area) + the facing flip (oversize stock) + the other feature directions, each with a flip-over / re-location strategy. No option = undercut WARN (T-slot cutter, extra setup or 5-axis); more than `max_setups_3axis_count` setups WARN. Plates: only +/- thickness; turned: along the axis (cross holes = secondary operation). | CNC-SET-001 |
| Walls / webs | DFM wall thickness (inward rays, bounded); 10th percentile < material min wall FAIL, local thin feature WARN. Plates: hole-to-edge distance >= ratio x thickness, web between cut-outs >= max(ratio x thickness, min wall). Pockets: depth / largest fitting end mill > ratio WARN. | CNC-STK-*, CNC-PLT-001, CNC-TOOL-001 |
| Stock | plate: smallest standard thickness >= part thickness (+ allowance; equal within 0.02 mm = no facing), blank = profile bounding rectangle; block: thinnest side + 2 x allowance rounded up to a standard plate, other sides + 2 x allowance; bar: smallest standard diameter >= max diameter + allowance, length + allowance. Removal = stock volume - part volume (exact for a closed mesh); buy-to-fly = stock / part. Stock material: choice, else the cnc stock mapped to the part material, else the first aluminium (milled / turned) or wood (plate) stock. Blank larger than the machine envelope FAIL; no standard size FAIL. | CNC-ALW-001, CNC-STK-*, CNC-MCH-* |
| Cycle time | mill / lathe: `((removal - drilled volume) / removal rate + finished area / finishing rate + drill depth / drill feed + 2 x tapped depth / drill feed) x (1 + rapid overhead) + (tools + 2 x (setups - 1)) x tool change + setups x load/unload`; router: `(contour x passes / contour feed + drilled depth / feed + (pockets + facing) / roughing rate + pierces) x (1 + rapid) + (sheet load + load/unload + tool changes) / parts per sheet`. | CNC-CUT-*, CNC-MCH-*, CNC-PLT-001 |
| Cost | `(material + machine x cycle + setups x setup time / batch + labour + finish) x (1 + scrap) x [low, high]`; plates pay the sheet share (sheet mass / parts per sheet); batch = parts per month / batches per month. Machine hours / month = `(cycle x parts + setups x setup x batches) / 3600`, machines = `ceil(hours / (available hours x max loading))` with DFM-PLANT-001 hours when present. Per scenario (1,000 / 3,000 / 5,000 aircraft per month). | CNC-COST-001, CNC-FIN-*, DFM-PLANT-001 |
| Inspection hooks | hole diameter and position, bore (critical), thread (go / no-go thread plug gauge), datum flatness, turned diameter - tolerance of the machine class. | CNC-QC-* |

## Nesting (plate parts)

Bounding-box shelf packing (first-fit decreasing height), deterministic: profiles turned to their minimum rotated rectangle (long side
along X), mirror pairs side by side as one unit, `part_spacing_mm` between parts (must be >= the router cutter, rule check) and
`sheet_margin_mm` to the edges, a part turned 90 deg only when it does not fit otherwise. Per (stock, thickness) group: the one-aircraft
kit layout, **kits per sheet** (largest K with K complete kits on one sheet) and sheets for 1 / 10 / 100 / 1,000 / the monthly volume
(`ceil(N / K)`; a kit needing several sheets is an upper bound). Utilisation = true part area / sheet area. DXF per sheet (layers
**CUT** outer profile and non-drilled loops, **HOLES** drilled round loops, **ENGRAVE** part number, **TABS** bridge segments evenly spaced
by arc length, **SHEET** outline; nominal geometry - the CAM system applies tool-radius / kerf compensation; byte-identical for identical
input) and an SVG preview.

Sample (tests/test_cnc.py `rib_set()`, three 3 mm plywood NACA 0012 ribs 180 / 160 / 140 mm): 110 kits per 1250 x 1250 mm sheet,
38 % utilisation (thin airfoils pack poorly in bounding boxes), 10 sheets per 1,000 aircraft.

## Integration

* **Production plan** (`dfm_processes.yaml`): DFM-PRC-MILL `cnc_milling_3axis`, DFM-PRC-TURN `cnc_turning` (new shape requirement
  `rotational`, measured by `dfm.geometry.rotational_shape`), DFM-PRC-ROUTER `cnc_router_plate`. For machined parts the CNC estimate
  (stock, removal, setups, finish) replaces the generic cycle / material model of their machine's process (`estimate_source: cnc`);
  machined parts are made, not catalogue hardware; machine hours per month per process in the totals.
* **Techniques** (`techniques.yaml`): TEC-CNC-MILL `cnc_milled_metal_fitting` (1-500 / month), TEC-CNC-TURN `cnc_turned_hardware`
  (1-20,000), TEC-CNC-PLATE `cnc_routed_plate` (1-100,000); process family `machined`; definition-only (analysis, no generator).
* **Work instructions**: kitting gets "Prepare machined parts" (receive with material certificate, deburr, inspect critical
  dimensions, check finish, prepare for joining; CNC-WI-001). Joints with a machined part use CNC-JNT-* (press-fit bushing in a moulded
  boss, bonded insert in foam, screw into a tapped metal block, retained insert in a printed part, screwed metal-to-metal, pinned
  catch-all) with the CNC-ADH-* cure data and CNC-TRQ-* torque into tapped metal (placeholders).
* **Quality plan**: machined characteristics with the machine-class tolerance and the CNC gauge (thread plug gauges are named; the
  measured band of a thread is the tap-drill diameter).
* **Variants**: bodies tagged machined keep their tag, material and process in every variant unless the variant rule sets
  `machined_parts: remap`.
* **Package**: `cnc/` in the design package (per part `machining_brief.md`, `cnc_part.json`, `stock_blank.step` derived; nested sheet
  DXF / SVG; `cnc_plan.csv`, `cnc_plan.md`, `cnc_plan.json`, `cnc_manifest.json`), hashes in the package manifest.

## API

* `GET /api/{uploads|designs}/{id}/cnc?volume_per_month=&part=&machine=&stock=&process=&format=json|md|csv` (`md` with `part` = that
  part's machining brief)
* `GET .../cnc/nesting?volume_per_month=` layouts with SVG previews and DXF links
* `GET .../cnc/nesting/{group}/{sheet}.dxf?layout=production|kit`
* `GET .../cnc/export` ZIP of the `cnc/` folder
* `POST .../cnc/choices` `{part_no, process, machine, stock, finishes, note, accepted_by}` append-only with who / when (`cnc_choices`)

Errors: `CNC_NOT_READY`, `CNC_RULES_MISSING`, `CNC_NO_MODEL` (409), `PART_NOT_FOUND`, `NEST_GROUP_NOT_FOUND`, `SHEET_NOT_FOUND` (404),
`BAD_VOLUME`, `UNKNOWN_MACHINE`, `UNKNOWN_STOCK`, `UNKNOWN_FINISH`, `MACHINE_NOT_SUITABLE` (422); per part `CNC_MESH_TOO_LARGE` /
`CNC_EMPTY_MESH` are listed under not machined.

## Limitations (be explicit)

* No CAM: no toolpaths, no collision / gouge check, no fixture or soft-jaw design, no G-code. Cycle times are removal-rate estimates.
* 3-axis setups along the part's box axes only: angled holes, compound-angle faces and 4th / 5th-axis strategies are not planned
  (they show as free-form area / undercuts).
* Mesh based: holes need a tessellated circle; radii come from facet chords; very coarse tessellation can report a small fillet as sharp
  (conservative).
* Threads are **proposals** from tap-drill sizes; the drawing decides. Fits (H7, press fits) are not derived from the geometry.
* Nesting is bounding-box shelf packing, not true-shape nesting; tabs are evenly spaced, not load-optimised.
* All cutting data, rates, prices, tolerances, torques and cure times are PLACEHOLDER values.

## Decisions the customer must make

1. Machine park: which mills, routers, lasers and lathes (envelopes, rates, OEE) and whether parts are made in-house or bought.
2. Materials per part (6061 vs 7075, stainless 304 / 316, titanium, which plate laminate) and standard stock sizes actually stocked.
3. Real cutting data from the tool supplier / CAM programmer, and the tool library (smallest cutter sets the minimum inside radius).
4. Threads, fits and tolerances on the drawings (the analysis only proposes threads), finishes (anodise class, masking, passivation).
5. Joint methods between metal and plastic / foam parts (press-fit vs bonded vs screwed) with qualified torque and cure values.
6. Whether high-volume metal parts stay machined or move to casting, extrusion, moulded-in inserts or MIM (machining hours grow
   linearly with volume - see the machine-hours table).
