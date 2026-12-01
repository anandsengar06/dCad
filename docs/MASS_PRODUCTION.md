# From prototype to volume: producing a small fixed-wing UAV airframe

Status: research guide, written 2026-12 for the "Internal structure" airframe (~92 bodies, ~1.6 m long x 2.9 m span:
fuselage skins about 1220 mm long x 171 mm diameter, wing slabs 370 mm chord x 42 mm thick x 1250 mm per side, 10 and 18 mm
tubes 320-980 mm long, plates ~430 x 25 mm, small hardware, mirrored left/right parts, fin ~260 mm tall, tail at x ~1000-1200 mm).

**How to read this.** Numbers are *ranges* gathered from public sources (mostly supplier and trade literature, which has a commercial
bias). They are good for comparing process families and for the order of magnitude of a cost; they are **not quotes**. Every number
DroneCAD uses for this lives in `config/rules/dfm_processes.yaml`, marked **PLACEHOLDER** until your engineers and buyers replace it
with your own suppliers' figures. Items marked **(unverified)** I could not confirm from a source I could read during this research
(several supplier sites could not be fetched from the research environment; the summaries come from search results).

> DroneCAD's production module performs **rule checks and estimates only**. It is not a structural analysis, not a process
> qualification and not an airworthiness or production approval. Your company needs its own process approval (see section 12).

---

## 0. Customer answer (2026-12): thousands per month, foam + plastic first, some composite

The customer expects **roughly 1,000-5,000 aircraft per month (12,000-60,000+ per year)**, built mainly from **moulded foam (EPP/EPO)
and injection-moulded plastic** for cost and speed, with **a composite variant at lower volume**. The default DroneCAD scenarios are
therefore **1,000 / 3,000 / 5,000 units per month**. At these rates:
* the main path is **EPP/EPO bead-foam moulding** (wings, tail, possibly fuselage) with embedded or bonded-in bought carbon/glass
  spars, plus **injection moulding** (brackets, hatches, servo trays, and the fuselage as two half-shells joined by snaps / bonding /
  welding), plus **bought tubes and hardware**;
* the **composite family** (vacuum infusion -> RTM / prepreg compression) serves the lower-volume composite variant;
* **FDM/SLS print farms are only for prototypes and bridge production** (section 15); at 12k+ aircraft/yr they are not the route.
Section 15 has the monthly capacity plan (cavities, moulds, presses, tool life, stations, headcount) and the bridge-tooling strategy.

## 1. Summary: what the research says for *this* airframe (general, all volumes)

| Volume per year | What usually makes sense | Why |
|---|---|---|
| 1-50 (prototype, pre-series) | FDM print farm for fittings/small parts; hand-laid or vacuum-bagged GFRP/CFRP skins in cheap moulds (printed or MDF/tooling-board); bought tubes; laser-cut ply/G10 plates | No tooling to amortise; labour dominates. Most printed production runs stay below ~100 parts ([Fictiv, search summary](https://www.fictiv.com/articles/manufacturing-process-cost-and-lead-time-comparison)). |
| 50-500 | SLS/MJF farm for complex small parts; vacuum infusion of skins in composite moulds; CNC/laser plates; bought tubes and hardware; first fixtures | MJF unit price keeps dropping up to roughly 500 units (Fictiv, search summary); infusion tooling is cheap and suits large parts ([CompositesWorld](https://compositesworld.com/columns/resin-infusion-processes)). |
| 500-5,000 | EPP/EPO moulded wings/fuselage with embedded spars **or** RTM/compression-moulded composite skins; aluminium injection tools for brackets/hatches; dedicated bonding fixtures; a paced assembly line | Steel/aluminium tooling amortises; moulded EPP cut one UAV maker's assembly from 28 h to 4 min (vendor claim, [Engineered Foam Products](https://www.engineeredfoamproducts.com/products/uavs-and-drones/)). |
| 5,000+ | Steel injection/structural-foam or LFT tools, multi-cavity; compression-moulded prepreg/SMC; automated cutting; supplier-kitted hardware | High tooling cost becomes small per unit; cycle time and scrap dominate. |

Key conclusions:
1. **The 1.2 m fuselage skin and the 1.25 m wing panel decide the process family.** Small parts (brackets, hinges, hatches) are
   easy at any volume. Long thin shells are where tooling size, press tonnage, warpage and fixture cost explode.
2. **Buy, don't make, tubes, fasteners, bearings, servos.** Pultruded/roll-wrapped/filament-wound carbon tubes are catalogue
   items with standard lengths up to ~1.5-4.6 m ([Rock West Composites](https://www.rockwestcomposites.com/tubing/round-tubing/round-carbon-fiber-tubing/filament-wound-carbon-tubing/standard_modulus_carbon); [Easy Composites](https://www.easycomposites.co.uk/learning/carbon-fibre-tubes-explained)).
3. **Labour and post-processing, not material, dominate low-volume cost** (print farms: [Formlabs](https://formlabs.com/blog/how-to-calculate-3d-printer-cost/); composites: hand work). Plan labour minutes per part from day one.
4. **Break-even quantities are part-specific.** The method is always: unit cost(process A) + tooling A / N = unit cost(B) + tooling B / N.
   DroneCAD computes it per part from the rule values; do not trust a generic "switch at 1,000" rule.
5. **Bonding is a qualified process, not a glue choice.** Surface prep, bond line thickness and cure must be controlled and verified
   ([FAA/NIAR adhesive bond qualification guidance](https://wichita.edu/industry_and_defense/NIAR/Documents/FAAJAMSJAMS16AdhesiveBondQualificationGuidanceforAircraftDesignandCertification.pdf)).

---

## 2. Process options, economics and DFM rules

Cost figures are in the source currency (mostly USD) and are indicative only.

### 2.1 FDM print farm (low-volume end)
* **Economics:** cheapest hardware; a cost model study gave ~EUR 2.25/part at 100 and ~EUR 2.02 at 1,000 for a small part, with post-processing a larger share than labour ([Slideshare costing model, 2019](https://www.slideshare.net/DiogoQuental/costing-model-for-fdm-3-d-printed-parts-presentation-in-top3d-expo-moscow-20th-sept-2019)); machine depreciation of a consumer-grade printer is cents per hour ([printer-hub guide](https://printer-hub.ru/en/posts/how-to-calculate-3d-printing-cost)); labour (bed clearing, failures, support removal) is the main and most variable cost ([Formlabs](https://formlabs.com/blog/how-to-calculate-roi-with-3d-printing/)). Many cheap printers can match a few expensive ones in output ([All3DP](https://all3dp.com/4/why-bambu-labs-sub3k-printers-are-crushing-industrial-fdms/)).
* **DFM:** wall >= 2-3 extrusion widths (~0.8-1.2 mm); overhangs <= ~45 deg or supports; build volume ~250-350 mm per side (large parts must be segmented: DroneCAD's print method already does this for wings and fuselages); anisotropic strength (weak between layers); tolerance ~+/-0.2-0.5 mm.
* **Fits:** fittings, servo mounts, hatches, jigs and fixtures themselves, pre-series. Not the 1.2 m skins in one piece.

### 2.2 SLS / MJF farm
* **Envelope:** HP MJF max 380 x 284 x 380 mm, recommended 356 x 280 x 356 mm ([Protolabs MJF handbook](https://www.protolabs.com/media/sq1l5it2/hp_mjf_handbook.pdf), via search summary).
* **Min wall:** sources disagree: 0.3-0.5 mm short walls (HP), 0.5 mm (Stratasys Direct), 1.5 mm as a general rule (Fast Radius) ([Stratasys Direct MJF guide](https://www.stratasys.com/siteassets/sdm/content---website-storage/design-guides/dg_mjf_stratasys_direct_03062023.pdf); [Fast Radius](https://www.fastradius.com/wp-content/uploads/2021/10/MultiJet-Fusion-DFM-Design-Guide-Fast-Radius.pdf)). DroneCAD placeholder: 1.0 mm.
* **Economics:** no tooling; cost scales with build volume share, so nesting density matters; unit price keeps falling to ~500 units (Fictiv, search summary, **unverified**).
* **Fits:** complex brackets, hinges, ducts at 10-1,000/yr; PA12/PA11, no supports, good isotropy.

### 2.3 Injection moulding (incl. structural foam and long-fibre thermoplastics)
* **Tooling:** printed polymer inserts < USD 100 (tens of shots), machined aluminium ~USD 2-5k, steel ~USD 10-100k, lead times 1-3 days / 3-4 weeks / 4-8 weeks ([Formlabs low-volume IM guide](https://formlabs.com/blog/low-volume-injection-molding/)); Protolabs aluminium from ~USD 1,500 in about a week for small parts ([Protolabs](https://www.protolabs.com/resources/blog/aluminum-vs-steel-tooling/)). Aluminium life ~1,000-10,000+ shots; steel into the millions. **A 1.2 m fuselage half-shell tool is far above these small-part figures** (large automotive-class tools are typically six figures, **unverified**).
* **DFM rules:** uniform nominal wall; ribs 40-60% of the wall (lower on cosmetic faces), rib height <= ~3x wall, rib spacing >= 2-3x wall; boss walls < 60% of nominal; draft ~1 deg general, 0.5-1.5 deg on ribs, more on deep or textured faces; inside radius >= 0.5x wall ([Protolabs basics](https://www.protolabs.com/resources/design-tips/injection-molding-basics/); [SolidWorks blog](https://blogs.solidworks.com/solidworksblog/2015/02/the-cardinal-rules-of-designing-injection-molded-plastic-parts.html); [Stratasys IM guidelines](https://stratasys.com/siteassets/sdm/resources/design-guidelines/injection-molding/injection_molding_design_guidelines_2017.pdf); [Wikipedia](https://en.wikipedia.org/wiki/Design_of_plastic_components)). Undercuts need slides/lifters (cost and lead time up).
* **Flow length and press size for 1.2 m parts:** clamp force starts from projected area x 2-10 t/in^2 (3 t/in^2 is a common starting point) and must be raised for long flow lengths ([Plastics Technology, RJG](https://www.ptonline.com/columns/clamp-tonnage-more-is-betterright); [PT, tonnage accuracy](https://www.ptonline.com:443/articles/is-there-a-more-accurate-means-to-calculate-tonnage)); flow length / wall below ~150:1 is low risk, typical range 50-400:1 ([MIT 2.008 notes](https://ocw.mit.edu/courses/2-008-design-and-manufacturing-ii-spring-2004/4affb4ea315d9aaf3b38353bede9b660_05polymer_2_6f1.pdf)). Worked example (**estimate**): a 1220 mm half-shell of a 171 mm tube projects ~1220 x 171 mm = 2,086 cm^2 = 323 in^2 -> ~970 t at 3 t/in^2; with a 2 mm wall a single end gate would give L/T ~ 600:1, so multiple gates / sequential valve gating are needed. This is a large-press, large-tool part.
* **Shrinkage and warpage:** PP 1-2.5% (poor for tight tolerance), ABS 0.7-1.6%, PA 0.5-1.5% (moisture changes it), glass-filled 0.1-0.5% but anisotropic; typical tolerance +/-0.1 mm on small parts, scaling with size; ISO 20457 is the tolerance standard ([ISO 20457](https://www.iso.org/standard/20457); [Protolabs tolerances](https://www.protolabs.com/en-gb/resources/blog/injection-moulding-tolerances/)). Long thin parts warp: use flow simulation before cutting steel.
* **Long-fibre thermoplastics (LFT):** typical wall ~3 mm, min 2 mm (thinner breaks fibres); avoid abrupt wall changes; injection-compression keeps fibres longer at lower pressure, tooling ~10-15% dearer ([Plastics Technology, LFT](https://ptonline.com/articles/how-to-mold-long-fiber-reinforced-thermoplastics)). LFT foam (core-back) raises flexural stiffness strongly with thickness ([Fraunhofer ICT](https://www.ict.fraunhofer.de/content/dam/ict/en/documents/media/pe/sf/PE_TP_Langfaserverstaerkter_Schaum_V04_en.pdf)).
* **Fits:** brackets, servo trays, hatches, fairings at >1,000/yr; possibly fuselage shells at several thousand/yr if a large press supplier is available.

### 2.4 EPP / EPO bead-foam moulding with embedded spars
* **DFM:** min wall ~8 mm for good fill; 3-4 mm possible depending on bead size (>= 2 bead layers, typical bead ~4 mm); ~1 deg draft per feature ([Tegrant EPP design guide](https://sonocospecialties.com/UserFiles/sonoco/Documents/Tegrant%20EPP%20Design%20Guide%20April%202012.pdf) and [Xometry](https://xometry.pro/en/articles/foam-injection-molding-technology/), via search summaries; **could not open the PDF**).
* **Embedded spars:** moulding foam around a pre-assembled spar/frame is patented for UAV wings ([US 10933971](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10933971)) - check freedom to operate. Inserts must be located in the tool (pins/magnets) and wetted by the foam or bonded afterwards.
* **Economics:** aluminium tools (steam chests); tool cost and cycle (~1-3 min typical, **unverified**) put this at ~500+/yr; one vendor reports assembly time 28 h -> 4 min after moving from hot-wire to moulded EPP ([Engineered Foam Products](https://www.engineeredfoamproducts.com/products/uavs-and-drones/)). Tolerance ~+/-0.5-1 mm (**unverified**). Rapid (printed) bead-foam tools are an active research topic ([Virginia Tech thesis](https://vtechworks.lib.vt.edu/server/api/core/bitstreams/6f06d975-9164-44e9-9f62-ac6616109f21/content)).
* **Fits:** 42 mm-thick wing slabs are a natural EPP part (thick, light, forgiving); fuselage halves for a 171 mm diameter body too, if surface finish and stiffness suffice.

### 2.5 Composite skins and ribs: vacuum infusion, RTM, prepreg compression
* **Vacuum infusion (VARTM):** cheap one-sided tooling, large parts in one shot, low capital; cycles similar to or slower than open moulding (hours) ([CompositesWorld](https://compositesworld.com/columns/resin-infusion-processes); [CompositesWorld, fabrication methods](https://compositesworld.com/articles/fabrication-methods)). Hard tooling pays off at a few parts per day (CompositesWorld, search summary). Good for 50-1,000/yr skins.
* **RTM:** two-sided rigid tools and injection equipment are expensive; cycles in minutes to hours; mid volumes ([TWI](https://www.twi-global.com/technical-knowledge/faqs/faq-how-are-composites-manufactured)).
* **Prepreg compression moulding:** heated matched metal tools, high investment, medium-high volume; out-of-autoclave can approach autoclave quality ([CompositesWorld](https://www.compositesworld.com:443/articles/autoclave-quality-outside-the-autoclave)).
* **DFM:** draft >= 1-3 deg or split moulds; no undercuts without split tools; inside radii >= ~2-3 mm for fibre drape (**unverified, typical**); ply thickness multiples; fibre orientation per load (0 deg along span for caps, +/-45 for torsion skins); flanges for bonding; trim allowance.
* **Fits:** fuselage skins, fin, tail surfaces at any volume above prototypes; ribs as flat laminate plates cut by CNC/waterjet.

### 2.6 Thermoforming / twin-sheet / blow moulding
* Tooling much cheaper than injection moulds (up to ~75% less for some large parts), lead time 4-6 weeks; crossover to injection moulding quoted at ~3,000-5,000 parts but stays later for large parts; sheet costs more than pellets and every part needs trimming ([Xometry](https://www.xometry.com/resources/injection-molding/injection-molding-vs-thermoforming); [Design News](https://www.designnews.com/automation/thermoforming-emerges-as-a-manufacturing-choice-for-speed-and-flexibility)). Twin-sheet gives hollow stiff parts. Wall thins at deep draws (**typical, unverified** ratio limits).
* **Fits:** fairings, canopies, fuselage covers at 100-5,000/yr. Not yet a separate DroneCAD rule (see "not modelled", section 13).

### 2.7 Purchased tubes
* Pultruded: all-axial fibre, best bending stiffness, splits/crushes more easily, small diameters (~0.5-12 mm at one supplier), good OD/ID tolerance; roll-wrapped: some hoop fibre, better crush resistance; filament-wound: long lengths, OD less tightly controlled unless sanded ([Easy Composites](https://www.easycomposites.co.uk/learning/carbon-fibre-tubes-explained); [Rock West](https://www.rockwestcomposites.com/tubing/round-tubing/round-carbon-fiber-tubing/roll-wrapped-carbon-fiber-tubing/standard_modulus_carbon-standard_modulus_carbon_texalium)). Standard lengths ~1,500-2,000 mm and up to ~4.6 m for some wound tubes.
* The 10 and 18 mm x 320-980 mm tubes are **catalogue + cut-to-length** parts: specify OD/ID tolerance, straightness, end finish, and incoming inspection.

### 2.8 CNC / laser-cut plates (plywood, G10/FR4, CFRP plate, aluminium)
* 2D profiles from sheet; laser kerf ~0.1-0.3 mm; tolerance ~+/-0.1-0.2 mm (**typical**); ply/laser limited to ~6-10 mm thickness, CNC router and waterjet thicker. Plate utilisation ~60-80% after nesting. No tooling; fixture plates only.
* The ~430 x 25 mm plates and any flat ribs are ideal candidates.

### 2.9 Sheet metal and die-cast brackets
* Flange >= ~4x thickness; hole >= 2-3x thickness from an edge and >= 2-2.5x thickness + bend radius from a bend; inside bend radius >= thickness; typical tolerance +/-0.13 mm on holes, +/-1 deg on bends ([Protolabs sheet metal guidelines](https://protolabs.com/services/sheet-metal-fabrication/design-guidelines); [The Fabricator](https://www.thefabricator.com/article/bending/design-tips-for-sheet-metal-bend-relief-small-holes-hole-distortion-near-bends-and-minimum-flange-widths)).
* Die casting (aluminium/zinc) only at many thousands/yr; high tool cost (**not researched in depth**).

---

## 3. Tooling, lead time and break-even (indicative)

| Process | Tooling per part number | Tool lead time | Typical cycle | Natural volume band |
|---|---|---|---|---|
| FDM farm | 0 (fixtures only) | days | 1-20 h per part | 1-500 |
| SLS / MJF | 0 | days | build-sharing; hours per build | 10-1,000 |
| Injection (Al tool) | ~USD 2-15k small parts | 2-4 wk | 20-90 s | 500-10,000 |
| Injection (steel) | ~USD 10-100k+ small; large shells much more | 4-12 wk | 20-120 s | 5,000+ |
| EPP / EPO moulding | ~USD 10-60k (**unverified**) | 6-12 wk (**unverified**) | 1-3 min (**unverified**) | 500+ |
| Vacuum infusion | ~USD 2-20k per mould set | 2-6 wk | 2-8 h per part | 20-1,000 |
| RTM / compression | ~USD 20-150k+ | 8-16 wk | 10-60 min | 500+ |
| Thermoforming | 25-75% of an injection tool | 4-6 wk | 1-5 min | 100-5,000 |
| CNC / laser plates | 0 | days | minutes | any |
| Purchased tube | 0 (cut jig) | supplier lead time | cut 1-2 min | any |

DroneCAD EPP placeholder: min wall 4 mm (8 mm recommended for reliable fill; 3-4 mm possible with small beads, section 2.4).
| Sheet metal | 0-5k (soft tooling) | 1-3 wk | minutes | any |

Break-even between A and B: N* = (Tooling_B - Tooling_A) / (Unit_A - Unit_B). DroneCAD prints this per part and process pair,
from the rule values, with every assumption listed.

---

## 4. DFM checklist DroneCAD checks automatically (and what it cannot)

| Check | Method in DroneCAD | Limits |
|---|---|---|
| Wall thickness min / nominal / thick | inward ray from sampled surface points (deterministic stratified sampling, bounded ray x triangle budget), capped by the inscribed-sphere diameter at the ray midpoint | thin checks use the raw rays (10th percentile = FAIL, a smaller local minimum = "thin feature" WARN with location), thick checks the capped 90th percentile; open meshes unreliable |
| Envelope | oriented bounding box vs process envelope (any orientation) | ignores packing several parts per build |
| Flat plate (2D profile cut) | two parallel face levels carry most of the area | does not recognise pockets on one side |
| Tube / rod (purchased) | side area normals perpendicular to the long axis, vertices on 1-2 radii, volume matches annulus | bends, flats, holes reduce confidence |
| Draft along a pull axis | per triangle, asin(|n.d|), connected regions below the rule limit, with area and location | the mould parting line is not designed for you |
| Undercut along the pull axis | visibility ray from each up/down-facing triangle along its release direction | single pull axis; slides not designed |
| Sharp inside corners | concave mesh edges with dihedral angle > 30 deg | cannot measure the actual radius of small fillets |
| Warpage risk | longest dimension / nominal wall vs a per-process ratio | a warning, not a warpage prediction |
| Wall variation | 90th / 10th percentile thickness vs a per-process ratio | ribs are not recognised individually |

Not checked: rib height/spacing, boss design, gate/vent placement, fibre orientation, flow simulation, knit lines, sink marks, surface finish.

---

## 5. Material choices per process (starting points, confirm with suppliers)

* FDM: PETG, PA-CF, ASA (UV), PLA only for jigs. SLS/MJF: PA12, PA11, PA12-GB.
* Injection: PP (cheap, warps, poor tolerance), ABS/ASA, PA6/PA66-GF (stiff, moisture), PC/ABS, LFT-PP/PA for stiff brackets.
* Bead foam: EPP 20-60 g/l (tough, recoverable), EPO (stiffer, paintable, more brittle), EPS (cheap, brittle).
* Composites: E-glass fabric skins (tolerant, RF transparent for antennas), carbon UD caps, aramid at impact zones, PVC/PET foam cores; infusion epoxy or vinyl ester; prepreg for compression.
* Plates: birch ply (cheap, humidity-sensitive), G10/FR4, CFRP plate, 6061/5052 aluminium.
* Tubes: pultruded CF (spars), roll-wrapped CF (booms that see crush), 6061/7075 aluminium for joiners.

---

## 6. Quality and inspection

* **First-article inspection (FAI)** on the first part from every new tool, material lot or process change: full dimensional report against the drawing, material certs, process parameters recorded (AS9102 is the aerospace format, **reference only**).
* **SPC** on a few critical characteristics per part (spar bore position, wall at the root, hole positions, mass); control charts with limits from the first 25-30 parts.
* **Achievable tolerance (typical)**: FDM +/-0.2-0.5 mm, MJF +/-0.3% (min ~0.3 mm), injection +/-0.1 mm small / size-dependent large, EPP +/-0.5-1 mm, infused laminate thickness +/-10%, profile +/-0.5 mm, laser/CNC plate +/-0.1-0.2 mm, sheet metal +/-0.13 mm holes, +/-1 deg bends. These are the PLACEHOLDER `achievable_tolerance_mm` values in DroneCAD.
* **Tolerance stack:** wing-to-fuselage incidence and dihedral are set by a chain (fuselage bore -> tube -> wing sleeve -> rib). Do a worst-case and an RSS stack; put the tight tolerance in **one** jig-drilled interface, not in every part.
* **Mass** of every part and of every airframe: cheap, fast, and the best indicator of resin/foam process drift.

## 7. Jigs, fixtures and bonding

* Fixtures follow joints: every bonded or fastened joint between two parts needs a datum source. DroneCAD lists one fixture per joint family (wing panel bonding cradle, fuselage half-shell bonding fixture, tail-alignment jig, drill jig for spar-tube holes, servo/hardware install nests).
* Wing/fuselage join: a master jig that holds the fuselage on its datum and sets wing incidence/dihedral; drill the attachment holes in the jig, not in the parts.
* **Adhesive bonding:** peel ply is the most common prep but can leave residue and is not fully reliable; grit blasting after peel ply raised joint strength 15-20% in one study ([Brunel thesis](https://bura.brunel.ac.uk/bitstream/2438/14669/1/FulltextThesis.pdf); [peel-ply patent background](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/9473459)). Control bond line thickness (e.g. ~0.2 mm with shims/beads in one study); treat prep + adhesive + substrate as one qualified bond system ([FAA/NIAR guidance](https://wichita.edu/industry_and_defense/NIAR/Documents/FAAJAMSJAMS16AdhesiveBondQualificationGuidanceforAircraftDesignandCertification.pdf)). Thermoplastics (PP, EPP) need surface activation (flame/plasma/primer) or mechanical joints.
* Design bonds in shear, not peel; overlap typically 15-25x adherend thickness (**typical, unverified**); witness coupons from every batch.

## 8. Assembly-line planning

* **Takt** = available time / demand (e.g. 480 min / 200 units = 2.4 min); keep station cycle at ~85-95% of takt; line efficiency = work content / (stations x bottleneck time) ([firgelliauto takt calculator](https://www.firgelliauto.com/blogs/calculators/takt-time-production-calculator); [The Fabricator](https://www.thefabricator.com/thefabricator/article/shopmanagement/takt-time-brings-objectivity-to-important-lean-manufacturing-decisions); [Advanced Technology Services](https://www.advancedtech.com/blog/what-is-line-balancing/)).
* At tens to hundreds per year, the line is **fixed-position**: the takt is days, and the constraint is **fixtures and adhesive cure**. A 24 h room-temperature cure in a single bonding fixture caps output at ~250/yr per fixture per shift pattern; heated cure or more fixtures is the lever.
* Typical stations: (1) kitting, (2) wing panel bonding/close-out, (3) fuselage join and bulkheads, (4) tail install and alignment, (5) systems install (servos, harness, avionics), (6) control-surface rigging, (7) weigh and CG, (8) end-of-line test (servo direction/throws, RF, power-on self test), (9) pack. DroneCAD derives a placeholder labour model from joint counts (bond and fastener minutes per joint from the rule file).
* Torque: specify per fastener size and record it (torque-limited drivers); threadlocker cure before test.

## 9. Supply chain and purchased parts

* Tubes (section 2.7), fasteners (ISO metric stainless/titanium), inserts (heat-set/brass), bearings and hinges, servos, connectors, harnesses, batteries. Dual-source servos and tubes; agree a first-article and certificate-of-conformity requirement; hold safety stock for long-lead electronics.
* Make/buy rule of thumb: buy anything a catalogue supplier makes at volume (tubes, fasteners, servos); make anything that defines your outer mould line and your interfaces.

## 10. Cost model structure (what DroneCAD computes)

```
unit cost = (material + machine + labour) x (1 + scrap) + tooling / (annual volume x amortisation years)
  material = part mass x price per kg / material utilisation          (density from materials.yaml)
  machine  = cycle time x machine rate / parts per cycle
  cycle    = fixed + k_vol x volume_cm3 + k_area x surface_dm2 + k_wall x wall_mm^2   (cooling ~ wall^2 for moulding)
  labour   = labour time per part x labour rate
```
Every factor is a PLACEHOLDER rule value with a rule id; the report prints a low/high range (tooling low/high, cycle and price as
given) and the full assumption list. Not included: overhead, logistics, quality cost, NRE (design/qualification), inflation, currency.

## 11. Mirrored left/right parts

A mirrored pair is two part numbers and usually two tools (or one tool with two cavities); for printing it is free. For bought tubes
it is identical. DroneCAD counts mirrored bodies as separate parts unless they were uploaded as one body.

## 12. Regulatory / airworthiness caveats

* In the EU, production of products and parts is approved under Part 21 Subpart G (Production Organisation Approval) of Regulation (EU) No 748/2012; UAS are explicitly within the Part 21 production framework and new POAs must also show compliance with Regulation (EU) 2022/201; a Part 21 Light route exists ([EASA POA](https://www.easa.europa.eu/domains/aircraft-products/production-organisations-approvals); [EASA Easy Access Rules 21.A.131](https://www.easa.europa.eu/en/document-library/easy-access-rules/online-publications/easy-access-rules-initial-airworthiness-and?page=13)). Which route applies depends on the UAS category (open/specific/certified) - **ask your authority; not researched in detail**.
* US: FAA production certificate rules for UAS were **not verified** in this research.
* Whatever the category, the company needs its own **process approval**: controlled drawings, qualified processes (bonding, laminating, moulding), traceability, FAI, nonconformance handling. **DroneCAD does not certify anything.** Its outputs are rule checks and estimates against rule files that are PLACEHOLDER until released.

## 13. Not modelled / open

Thermoforming and die casting have no DroneCAD rule yet (listed only in this guide). Gate/vent design, flow simulation, mould parting
line design, nesting/packing, and FEA are out of scope. All cost numbers are placeholders.

## 14. What the customer must decide (updated for 1,000-5,000 per month, foam + plastic first)

1. **Volume plan**: steady-state rate (1,000 / 3,000 / 5,000 per month?), the ramp (months to reach it), and the share built as the
   **composite variant** (e.g. 5-10%?). Tooling count, presses and headcount scale directly with these (section 15).
2. **Shift pattern and plant availability** (1, 2 or 3 shifts; working days; target OEE). DroneCAD placeholder: 2 x 8 h, 21 days/month, OEE 75%.
3. **Per major part, the process**: wing and tail in **EPP vs EPO** (EPP tough and recoverable, EPO stiffer/paintable/more brittle);
   fuselage as **EPP/EPO halves vs injection-moulded half-shells** (solid PP/ABS/PA-GF vs structural foam vs LFT), and the
   **joining method of the halves** (snap fits, adhesive, ultrasonic/hot-plate welding, screws) - this decides fixture count and takt.
4. **Spar concept**: carbon/glass tube or flat strip **moulded in** (insert placement in the tool, cycle time +) vs **bonded in after
   moulding** (a slot + adhesive station); pultruded vs roll-wrapped tubes; supplier and incoming inspection.
5. **Tool strategy and budget**: bridge tools (aluminium / printed inserts) for launch, then production tools (SPI class, cavities,
   family tools for left/right parts); how many years to amortise; who owns the tools.
6. **Materials and grades** (PP vs PA-GF vs ABS; EPP density 20-60 g/l), UV/temperature/RF-transparency needs, repairability.
7. **Tolerances** on the interfaces that matter (wing incidence, spar bores, hinge lines, half-shell joint) and which are free;
   **surface finish** (as-moulded bead texture, painted, in-mould decoration).
8. **Make vs buy** per family (in-house moulding vs moulding suppliers), supplier region, dual sourcing of tubes/servos/hardware.
9. **Composite variant**: infusion now, RTM/compression later? Its volume decides whether matched metal tools pay off.
10. Quality system and approval route (section 12); acceptance criteria and end-of-line test content.
11. Replace the PLACEHOLDER values in `config/rules/dfm_processes.yaml` with supplier quotes and your own rates, through the rule approval flow.

## 15. Monthly-volume plan: 1,000 / 3,000 / 5,000 aircraft per month (ESTIMATES, placeholder assumptions)

### 15.1 Capacity formulas (DroneCAD computes these per part from the rule file)
```
available hours / month   H  = shifts x hours per shift x working days x OEE       (placeholder 2 x 8 x 21 x 0.75 = 252 h)
parts needed / month      P  = aircraft per month x quantity of that part per aircraft
shots needed / month      S  = P / cavities per tool              (a left/right "family" tool makes both mirror parts in one shot)
shots per tool / month    C  = H x 3600 / cycle time (s)
tools (and machines) needed  = ceil(S / C)   (keep loading <= ~85% to absorb downtime: add one when S/C > 0.85 x n)
tool sets over programme life = ceil(total shots / tool life in shots)
```

### 15.2 Worked examples (orders of magnitude, not quotes)

| Part family | Process | Assumed cycle | Cavities | Shots per tool per month (252 h) | 1,000/mo | 3,000/mo | 5,000/mo |
|---|---|---|---|---|---|---|---|
| Wing panel L+R (2 per aircraft) | EPP moulding, family tool | 2-4 min (**unverified**) | 2 (L+R) | 3,780-7,560 | 1 tool, 1 machine | 1 (loaded 40-80%) | 1-2 |
| Tail surfaces (3 per aircraft) | EPP, family tool | 2-3 min (**unverified**) | 3 | 5,040-7,560 | 1 | 1 | 1 |
| Fuselage half-shells (2) | Injection, structural foam or solid, family tool | 60-120 s (large part, **estimate**) | 2 | 7,560-15,120 | 1 tool, 1 large press | 1 | 1 |
| Brackets / servo trays (~20 per aircraft) | Injection, multi-cavity | 20-40 s | 4-8 | 22,680-45,360 | 1-2 tools | 2-4 | 3-6 |
| Tubes (~10 per aircraft) | bought, cut to length | 1-2 min cut | 1 | 7,560-15,120 cuts per saw | 1 saw | 2-4 saws | 4-7 saws |
| Composite variant skins (if 5% = 50-250/mo) | vacuum infusion | 2-8 h | 1 | 30-125 | 1-8 moulds per part | 2-25 | 2-25 |

The EPP and injection rows show why moulding wins at this rate: **one tool per part family covers 1,000-5,000 aircraft per month**
when cycles are minutes or less. The composite row shows why infusion cannot be the main path: at hours per part every 100 parts
per month needs a few more moulds and people; RTM / compression moulding (minutes) is the composite route if that variant grows.

**Tool life** (injection, SPI classes): Class 101 >= 1,000,000 cycles, 102 up to ~1,000,000, 103 < 500,000 (P20 steel, the common
mid-range), 104 < 100,000 (mild steel/aluminium) ([Plastikon SPI summary](https://www.plastikon.com/wp-content/uploads/spi-class-summary.pdf); [Fictiv, tooling life](https://www.fictiv.com/articles/what-to-know-about-injection-molding-tooling-life); [Boyd](https://www.boydcorp.com/blog/classification-plastic-injection-molds.html)).
At 5,000 aircraft/month a 2-cavity half-shell tool runs 60,000 shots/yr: a Class 103 tool lasts ~8 years, a Class 104/aluminium bridge
tool ~1-2 years. EPP steam-chest tools are thick cast aluminium; their life and cycle depend on steam/cooling design
([Springer, AM steam-chest moulds](https://link.springer.com/article/10.1007/s00170-023-10936-x); [Politecnico di Milano](https://re.public.polimi.it/retrieve/86852e81-c3d5-4b78-8b83-403f842a3995/c1f7604e-a432-4f93-ac35-602e736570d7.pdf));
I found **no published EPP tool-life figure** - ask moulders (Kurtz Ersa, Erlenbach-class machine users) for shots-to-refurbish.
An EPS tool-design presentation designs the fill system for a ~60 s cycle ([Slideshare EPS tool](https://www.slideshare.net/DanBridges1/eps-shape-molding-tool-considerations)); EPP cycles are commonly longer (**unverified**).

### 15.3 The 1.2 m fuselage as two injection-moulded half-shells
* **Press:** projected area of a 1220 x 171 mm half-shell ~2,086 cm^2 (323 in^2). At 2-5 t/in^2 that is ~650-1,600 t of clamp
  (sources above); flow length/wall must stay near or below ~150-250:1, so a 2 mm wall over a 610 mm half-length needs **several
  valve gates**; a 3-4 mm structural-foam wall needs far less clamp (low cavity pressure allows aluminium tools and larger parts:
  structural-foam walls ~4.5-12.7 mm, optimum ~6 mm, [VEM Tooling](https://vem-tooling.com/foam-molding); [Mack](https://mack.com/services/injection-molding/structural-foam); [AIM Processing](https://aimprocessing.com/blog/the-many-benefits-of-structural-foam-molding)).
  Mould size for two 1.3 m cavities side by side ~1.5 x 0.8 m of platen at least: a **1,000-2,000 t class press** for solid walls (**estimate**).
* **Joining the halves:** cantilever snap fits sized by root strain (allowable ~70% of yield strain per BASF; halve it for Z-axis
  snaps on printed parts; 1-2 deg draft on snap arms; [BASF snap-fit manual via UL Prospector](https://ulprospector.ul.com/1248/snapfit-3/); [Fictiv snap fits](https://www.fictiv.com/articles/how-to-design-snap-fit-components)); a tongue-and-groove
  seam with adhesive (needs activation for PP); or ultrasonic / hot-plate welding (**not researched**: get a welding supplier's joint design).
  DroneCAD's existing snap-fit rule JNT-SNP-001 implements the same strain check for printed hatches.
* **Ribs and bosses:** ribs 40-60% of the wall, height <= 3x wall, bosses < 60% of wall, draft 0.5-1.5 deg (section 2.3).
* **Warpage:** a 1.2 m thin shell is warp-prone: ribbed, uniform walls, glass-filled or foamed grades, flow simulation before steel.

### 15.4 Assembly line at 1,000-5,000 per month
* Takt (2 shifts, 21 days, 960 min/day): 1,000/mo -> **20 min**, 3,000/mo -> **6.7 min**, 5,000/mo -> **4.0 min** per aircraft.
* Headcount ~ work content / takt / balance efficiency. With a **placeholder 60-120 min of direct labour per aircraft** (kitting,
  spar insertion, half-shell join, tail, servos/harness, rigging, weigh/CG, end-of-line test): at 3,000/mo -> 9-18 operators
  on the line per shift at 100% balance, ~11-21 at 85%; at 5,000/mo ~18-35 per shift. **Labour content is the biggest unknown** -
  time a pilot build before committing.
* **Cure time sets fixture count:** fixtures in the loop = cure time / takt. A 24 h room-temperature adhesive at a 4 min takt needs
  ~360 bonding fixtures - impractical. At this rate prefer snap/weld/mechanical joints, fast-cure (minutes) or heat-assisted adhesives,
  or moulded-in spars, so that cure fits inside a few takts.
* End-of-line test: servo direction/throw, RF link, power-on self test, weight and CG against limits (DroneCAD's balance check
  gives the CG rule logic; the measured values are the plant's).

### 15.5 Bridge-tooling strategy
1. **Prototype / pilot (0-3 months):** FDM/SLS parts, hot-wire or CNC-cut foam, printed or aluminium soft tools; build 20-100 aircraft
   to fix the design and time the assembly.
2. **Bridge (3-9 months, 100-1,000/month):** aluminium / SPI 104 injection tools and single-cavity EPP tools; printed-insert or
   rapid EPP tools are researched options (AM steam-chest tools report shorter cycles, project-reported figures,
   [CORDIS](https://cordis.europa.eu/project/id/836131/reporting)). Use them for first-article inspection, process capability and
   certification samples. Expect design changes: keep steel-safe (add material, do not remove) edits.
3. **Production (from ~month 6-12):** hardened / P20 multi-cavity family tools sized from section 15.1 with ~15-25% spare capacity,
   a second source or a duplicate tool for each critical part family (one tool down = line down), and spare inserts for wear items.
Lead times for the production tools (~2-4+ months for large tools, **typical, unverified**) mean the order must be placed while the
bridge tools are still running.

## Sources

Search-result summaries were used where a page could not be opened from the research environment; such items are marked above.
* Fictiv, manufacturing process cost and lead time comparison: https://www.fictiv.com/articles/manufacturing-process-cost-and-lead-time-comparison (not openable; search summary only)
* Formlabs, low-volume injection moulding: https://formlabs.com/blog/low-volume-injection-molding/
* Formlabs, 3D printer cost / ROI: https://formlabs.com/blog/how-to-calculate-3d-printer-cost/ ; https://formlabs.com/blog/how-to-calculate-roi-with-3d-printing/
* Protolabs, aluminium vs steel tooling: https://www.protolabs.com/resources/blog/aluminum-vs-steel-tooling/
* Protolabs, injection moulding basics: https://www.protolabs.com/resources/design-tips/injection-molding-basics/
* Protolabs, injection moulding tolerances: https://www.protolabs.com/en-gb/resources/blog/injection-moulding-tolerances/
* Protolabs, MJF handbook: https://www.protolabs.com/media/sq1l5it2/hp_mjf_handbook.pdf
* Protolabs, sheet metal design guidelines: https://protolabs.com/services/sheet-metal-fabrication/design-guidelines
* SolidWorks blog, cardinal rules of moulded parts: https://blogs.solidworks.com/solidworksblog/2015/02/the-cardinal-rules-of-designing-injection-molded-plastic-parts.html
* Stratasys, injection moulding design guidelines: https://stratasys.com/siteassets/sdm/resources/design-guidelines/injection-molding/injection_molding_design_guidelines_2017.pdf
* Stratasys Direct, MJF design guide: https://www.stratasys.com/siteassets/sdm/content---website-storage/design-guides/dg_mjf_stratasys_direct_03062023.pdf
* Fast Radius, MJF DFM guide: https://www.fastradius.com/wp-content/uploads/2021/10/MultiJet-Fusion-DFM-Design-Guide-Fast-Radius.pdf
* Wikipedia, design of plastic components: https://en.wikipedia.org/wiki/Design_of_plastic_components
* Plastics Technology / RJG, clamp tonnage: https://www.ptonline.com/columns/clamp-tonnage-more-is-betterright ; https://www.ptonline.com:443/articles/is-there-a-more-accurate-means-to-calculate-tonnage
* MIT 2.008 polymer processing notes: https://ocw.mit.edu/courses/2-008-design-and-manufacturing-ii-spring-2004/4affb4ea315d9aaf3b38353bede9b660_05polymer_2_6f1.pdf
* ISO 20457 moulded part tolerances: https://www.iso.org/standard/20457
* Plastics Technology, moulding long-fibre thermoplastics: https://ptonline.com/articles/how-to-mold-long-fiber-reinforced-thermoplastics
* Fraunhofer ICT, long-fibre reinforced foam: https://www.ict.fraunhofer.de/content/dam/ict/en/documents/media/pe/sf/PE_TP_Langfaserverstaerkter_Schaum_V04_en.pdf
* Tegrant EPP design guide: https://sonocospecialties.com/UserFiles/sonoco/Documents/Tegrant%20EPP%20Design%20Guide%20April%202012.pdf (not openable; search summary only)
* Xometry, foam injection moulding: https://xometry.pro/en/articles/foam-injection-molding-technology/
* Engineered Foam Products, UAVs: https://www.engineeredfoamproducts.com/products/uavs-and-drones/
* Virginia Tech, rapid tooling for bead foam: https://vtechworks.lib.vt.edu/server/api/core/bitstreams/6f06d975-9164-44e9-9f62-ac6616109f21/content
* US patent 10933971, injection moulded wing structure for aerial vehicles: https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10933971
* CompositesWorld, resin infusion; fabrication methods; OOA quality: https://compositesworld.com/columns/resin-infusion-processes ; https://compositesworld.com/articles/fabrication-methods ; https://www.compositesworld.com:443/articles/autoclave-quality-outside-the-autoclave
* TWI, how composites are manufactured: https://www.twi-global.com/technical-knowledge/faqs/faq-how-are-composites-manufactured
* Xometry, injection moulding vs thermoforming: https://www.xometry.com/resources/injection-molding/injection-molding-vs-thermoforming
* Design News, thermoforming: https://www.designnews.com/automation/thermoforming-emerges-as-a-manufacturing-choice-for-speed-and-flexibility
* Easy Composites, carbon tubes explained: https://www.easycomposites.co.uk/learning/carbon-fibre-tubes-explained
* Rock West Composites, tubing catalogue: https://www.rockwestcomposites.com/tubing/round-tubing/round-carbon-fiber-tubing/filament-wound-carbon-tubing/standard_modulus_carbon
* The Fabricator, sheet metal bend design tips: https://www.thefabricator.com/article/bending/design-tips-for-sheet-metal-bend-relief-small-holes-hole-distortion-near-bends-and-minimum-flange-widths
* FAA/NIAR adhesive bond qualification guidance: https://wichita.edu/industry_and_defense/NIAR/Documents/FAAJAMSJAMS16AdhesiveBondQualificationGuidanceforAircraftDesignandCertification.pdf
* Brunel thesis on composite bonding surface prep: https://bura.brunel.ac.uk/bitstream/2438/14669/1/FulltextThesis.pdf
* Peel ply patent (background on reliability): https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/9473459
* FDM costing model (2019): https://www.slideshare.net/DiogoQuental/costing-model-for-fdm-3-d-printed-parts-presentation-in-top3d-expo-moscow-20th-sept-2019
* All3DP on farm economics: https://all3dp.com/4/why-bambu-labs-sub3k-printers-are-crushing-industrial-fdms/
* printer-hub cost guide: https://printer-hub.ru/en/posts/how-to-calculate-3d-printing-cost
* Takt / line balancing: https://www.firgelliauto.com/blogs/calculators/takt-time-production-calculator ; https://www.thefabricator.com/thefabricator/article/shopmanagement/takt-time-brings-objectivity-to-important-lean-manufacturing-decisions ; https://www.advancedtech.com/blog/what-is-line-balancing/
* SPI mould classes: https://www.plastikon.com/wp-content/uploads/spi-class-summary.pdf ; https://www.fictiv.com/articles/what-to-know-about-injection-molding-tooling-life ; https://www.boydcorp.com/blog/classification-plastic-injection-molds.html
* EPP steam-chest tools (AM vs cast aluminium): https://link.springer.com/article/10.1007/s00170-023-10936-x ; https://re.public.polimi.it/retrieve/86852e81-c3d5-4b78-8b83-403f842a3995/c1f7604e-a432-4f93-ac35-602e736570d7.pdf ; https://cordis.europa.eu/project/id/836131/reporting ; https://www.slideshare.net/DanBridges1/eps-shape-molding-tool-considerations
* Structural foam moulding: https://vem-tooling.com/foam-molding ; https://mack.com/services/injection-molding/structural-foam ; https://aimprocessing.com/blog/the-many-benefits-of-structural-foam-molding
* Snap fits: https://ulprospector.ul.com/1248/snapfit-3/ ; https://www.fictiv.com/articles/how-to-design-snap-fit-components
* EASA production organisation approvals: https://www.easa.europa.eu/domains/aircraft-products/production-organisations-approvals ; https://www.easa.europa.eu/en/document-library/easy-access-rules/online-publications/easy-access-rules-initial-airworthiness-and?page=13

## Reference products: EPP foam combined with plastic and carbon (added 2026-12-01)

The customer asked for research on drone makers that combine moulded EPP foam with plastic parts. What the searches could and could not confirm:

**Confirmed examples of moulded or cut EPP airframes with carbon reinforcement**
- senseFly eBee X: wings of EPP foam with carbon-fibre reinforcement and a modular, swappable wing. Sources: [dronelife.com eBee X](https://dronelife.com/tag/ebee-x/), [senseFly eBee X page](https://www.sensefly.com/drone/ebee-x-fixed-wing-drone/). Vendor and retailer pages; the sources do not describe the moulding process or tooling.
- Parrot Disco: EPP foam body reinforced with carbon tubes, about 750 g. Sources: [DroneLife launch article](https://dronelife.com/2016/08/24/parrot-disco-fixed-wing-drone-launch/), [IEEE Spectrum](https://spectrum.ieee.org/disco-adds-fixed-wing-flight-to-parrots-flock-of-drones). One article questions the durability of its thin flexing EPP wing sections.
- Quest UAV Data Hawk: a moulded EPP base framework made by Engineered Foam Products, replacing hot-wire-cut EPP blocks. Claimed benefits: better part consistency, push-fit electronics, lower weight, a more robust and smoother skin, and assembly time reduced from 28 hours to 4 minutes. This 28 h to 4 min figure appears only on the supplier's own pages ([UAVs and drones](https://www.engineeredfoamproducts.com/products/uavs-and-drones/), [Quest UAV case study](https://www.engineeredfoamproducts.com/case-studies/engineered-foam-products-manufactures-expanded-polypropylene-epp-drones-for-quest-uav/)) and is UNVERIFIED. Treat it as a vendor claim.

**Not confirmed**
- Quantum Systems: the searches found no published material specification for the Vector. The Tron / Trinity F90+ is listed as an all-composite airframe (carbon with glass and Kevlar; [Airframer](https://www.airframer.com/program/tron-f90), a database with partly AI-compiled data). Vector fuselage parts are being produced in Ukraine ([Militarnyi](https://militarnyi.com/en/news/quantum-systems-localizes-vector-fuselage-production-in-ukraine/)) but no source names the material. Do NOT assume Quantum Systems uses EPP.
- ideaForge: sources describe composite airframe structures and precision-machined small parts ([Aviation and Defence Universe](https://www.aviation-defence-universe.com/where-innovation-takes-flight-ideaforges-manufacturing-backbone-powering-next-gen-uavs)) and a composite materials partnership with CUMI ([Mobility Outlook](https://www.mobilityoutlook.com/news/cumi-ideaforge-to-develop-nanomaterial-reinforced-products-for-drones/)). Nothing found on EPP or injection moulding. The customer's statement that ideaForge combines EPP and plastics could not be verified.
- Quantum Systems website: could not be read. quantum-systems.com blocks the build environment's network address (Cloudflare 403), so no product page or datasheet was available. Their technical datasheet and system overview PDFs would settle the material question if the customer saves them and uploads them.
- kknag.com/epp (K. K. Nag, India; [page](https://kknag.com/epp/)): an EPP, EPS and rotomoulding supplier. The page lists drones among its industries ('lightweight body components and durable protective packaging') and offers a process from conceptualisation, prototyping and mould manufacturing to mass production and assembly. It mentions a case study on 'a highly complex EPP nose foam for a global drone manufacturer' but the case study itself was not downloaded. The page gives no densities, tooling costs, lead times, minimum orders or design rules.

**What this means for the design of the product (engineering reading, not a sourced fact)**
- The proven pattern for small fixed-wing production is moulded EPP shells with embedded carbon tubes or spars for stiffness, plus plastic parts (fittings, hatches, hinges, mounts) made by injection moulding or printing. The software's foam_plastic variant follows this pattern.
- Push-fit pockets for electronics in the moulded foam reduce assembly time; the Moulding tab's foam checks (wall uniformity, fill-gun layout, minimum wall) are the relevant DFM controls.
- Tooling cost and cycle time for steam-chest EPP moulds have no reliable public numbers; get supplier quotes before relying on the placeholder rule values.
