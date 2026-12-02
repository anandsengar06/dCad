# Glossary

You will: find short, plain explanations of the terms used in DroneCAD and in this guide.

| Term | Meaning |
|---|---|
| **AQL** | Acceptable quality limit: the worst average defect rate that a sampling plan still accepts. Used for major and minor characteristics. |
| **Aircraft axes** | DroneCAD's frame: X aft (towards the tail), Y starboard (right wing), Z up, in millimetres. |
| **Approver** | A person with the right to record waivers, approve and release a design version. Never the author. |
| **Assembly (upload)** | A STEP or IGES file with two or more bodies, confirmed body by body. |
| **B-rep** | Exact CAD geometry (faces and edges), as in STEP and IGES. The opposite of a mesh. |
| **Blocker** | A check that stops a release until fixed or waived: FAIL findings, rules changed, placeholder rules. |
| **BOM** | Bill of materials: every part with quantity, material, make or buy. |
| **Break-even** | The volume at which two processes cost the same per part; above it the one with tooling usually wins. |
| **Buy-to-fly** | Stock mass divided by finished part mass for a machined part. 4 means three quarters of the material is cut away. |
| **CG** | Centre of gravity: the point where the aircraft balances. |
| **Clamp force** | The force a moulding press needs to keep the mould closed (tonnes). |
| **Core / cavity** | The two halves of a mould. |
| **Cpk** | Process capability index: how well a process holds a tolerance. Higher is better. |
| **Datum** | A reference feature from which measurements and fixture positions are taken. |
| **Design version** | One generated design (v1, v2...). Every change that alters geometry makes a new version. |
| **DFM** | Design for manufacturing: checking a part against what a process can make (wall thickness, draft, size...). |
| **Draft** | The taper on a moulded wall so the part can come out of the mould, in degrees. Textured surfaces need more. |
| **Ejection** | Pushing the part out of the mould, usually with ejector pins. |
| **EPP / EPO** | Expanded polypropylene / polyolefin bead foam, steam-chest moulded. Light and tough. |
| **Explode** | Pulling parts of an assembly apart in the 3D view to see how they fit. |
| **FAI** | First-article inspection: measuring every characteristic on the first part from a new tool, process or supplier. |
| **Finding** | One result of a rule check: PASS, WARN or FAIL, with the rule id, message and fix. |
| **Fixture / jig** | A device that holds parts in position for assembly, drilling or curing. |
| **Gate** | Where plastic enters the mould cavity. |
| **GR&R** | Gauge repeatability and reproducibility: how much of the tolerance the measuring itself uses up. |
| **Kerf** | The width of material removed by a cutting wire, laser or cutter. |
| **MAC** | Mean aerodynamic chord: the average chord of the wing, used as the yardstick for CG position. |
| **% MAC** | Where the CG is along the MAC, from its leading edge (0 %) to its trailing edge (100 %). |
| **Material proposal** | An imported material that is not yet verified or released. It cannot be assigned to a body until an engineer releases it, and it never changes the company rule file. |
| **Mesh** | Geometry made of triangles (STL, OBJ). Best-effort only in DroneCAD. |
| **Mirror pair** | Left and right parts that are mirror images. One family tool can often make both. |
| **Nesting** | Arranging flat parts on a sheet to use as little material as possible. |
| **Open surface / open shell** | Surfaces that do not fully enclose a volume (a gap or a missing face). |
| **Parting line** | Where the two halves of a mould meet on the part. |
| **PASS / WARN / FAIL** | Meets the rule / allowed but a person should review it / breaks the rule. |
| **Placeholder** | Example rule values shipped with DroneCAD, not approved company data. |
| **Point mass** | An item the CAD does not model (battery, motor, payload), entered with its mass and position. |
| **Process family** | The general way a part is made: foam moulded, injection moulded, composite, purchased, plate cut, 3D printed, foam cut, machined. |
| **Propagate / diverge** | Copy shared inputs to every variant / let one variant keep its own values (with a reason). |
| **Pull direction** | The direction a mould opens. |
| **Release record** | The frozen record of a released version: who reviewed, approved and released it, waivers, the rule set, and the sha256 of every file. |
| **RSS** | Root sum of squares: a statistical way to add tolerances in a stack-up; smaller than worst case. |
| **Rule / rule id** | One engineering value or limit in the rule files, for example `PRC-PRINT-001` version 1. |
| **Rule set** | All rule files in use, with one id (for example `rs-be43350640d4`). Every design records it. |
| **Segment** | One printed piece of a wing that is split to fit the printer. |
| **Setup** | One clamping of a part on a machine. More setups mean more time and more risk. |
| **Shrink** | How much a moulded part shrinks as it cools; the cavity is made larger by this amount. |
| **Side action (slide / lifter)** | A moving mould part needed to release an undercut. |
| **SPC** | Statistical process control: charting measurements (X-bar / R) to catch drift before parts go out of tolerance. |
| **Stack-up** | Adding up the tolerances of several parts that together set a gap or a fit. |
| **Takt** | The time available per aircraft to meet the monthly volume (working time divided by aircraft). |
| **Undercut** | A feature that stops a part from coming straight out of the mould. |
| **Variant** | One build method of the same source design (foam + plastic, composite, printed prototype). |
| **Waiver** | A recorded, reasoned decision by an approver to release despite a blocking check. |
| **Worst case** | Adding every tolerance at its limit in a stack-up. |
