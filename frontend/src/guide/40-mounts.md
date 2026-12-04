# Motor, propeller and landing-gear mounts

You will: type the dimensions of your motor, propeller and landing gear, and get printed mounts sized by the rules, a propeller clearance check, keep-out volumes, mass and balance, BOM rows, and print orientation and DFM.

## Why this exists

A motor mount is the plate, the screw pockets and the clamp that hold a motor on an arm, a wing or a fuselage. DroneCAD holds no motor, propeller or gear data: you type the dimensions from your own data. The wall, plate, pocket, clamp and socket sizes then come from `mounts.yaml` (MNT-*), the edge distances from `joints.yaml`, and the printed minimums from `processes.yaml`. Every size, feature and finding shows the rule it came from.

> **Important:** This is a rule check, not a structural, vibration, thermal or airworthiness analysis. Thrust and crash loads, motor heat, screw torque and propeller strike are NOT analysed: five checklist items (MNT-FLG-001 to 005) are always WARN, so the overall result is never PASS. The rule values shipped today are PLACEHOLDER values until your engineers release real ones. Your uploaded geometry is never changed.

## 1. Open it

Open a READY design and click the **Mounts** tab. **Load illustrative example** fills in made-up numbers so you can see the screen; replace every value with your own.

## 2. Add the mounts

- **Motor mount**: position of the mount's host face (centre), thrust direction (host toward the propeller), arm direction (motor toward the body), the motor can, shaft, bolt pattern (circle or rectangle), screw size and thread depth, the propeller diameter and mass, and how it attaches: **arm / boom tube** (a split clamp) or **wing / fuselage** (a flat flange with your host bolt pattern).
- **Landing-gear mount**: position of the pad, leg direction, leg tube diameter and mass, wheel radius and mass, the contact point below the pad, the compression at touchdown and the host bolt pattern.
- **Add the mirrored copy** makes the port or starboard twin (id with an R).
- **Obstacles** are boxes you type (fuselage, wing, canopy, tail, antenna) and, if ticked, the bounding boxes of the design's parts. A part box that contains the mount is treated as its host.

## 3. Read the result

- **Findings** with the rule id of each: screw length against the motor thread depth (a screw that would bottom out is a FAIL), host bolts against the motor pockets, and the propeller clearance.
- **Propeller clearance** (MNT-CLR-001): the swept disc of each propeller (tip radius plus the flex allowance) against the structure, antennas, other propellers and the ground. The ground check lowers the aircraft by the gear compression and tilts it by the pitch and roll angles of the rule. Distances are exact, not sampled.
- **Sizing, rule by rule**: every wall, plate thickness, pocket and clamp dimension and the rule behind it.
- **Keep-out volumes**: the propeller disc, the motor, the mount and the wheel sweep, as boxes other items must stay out of.
- **Centre of gravity before and after**, and the **mass points** that will be added.
- **Bill of materials**: printed mounts are *make*, screws and nuts are *buy* from the rule table, motors, propellers, legs and wheels are *buy* with your mass. No supplier or datasheet data is invented: the supplier column stays empty.
- **Print**: build direction, supports, bed fit, and the process ranking from the existing DFM path.

## 4. Apply it

**Check mounts** stores nothing. **Apply to the balance** (needs your name; same permission and freeze rule as point masses) stores the request on this design version and adds the mass points to the balance and the bay check. Applying with FAIL findings needs a tick. After approval the mounts are locked with the design: make a new version to change them. The **package** download gives STEP and STL files, `bom.csv`, `keepouts.json` and a report, and the same folder is added to the design export.

## Limits

Propellers are rigid discs. Boxes taken from design parts are conservative. The clamp assumes the arm tube ends at the motor. The gear contact point is the one you type, and compression is applied straight down. Uploaded models can only be checked through the API, never changed.
