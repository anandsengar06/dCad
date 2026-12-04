# Parachute recovery bay and hatch

You will: type the size of your parachute and get a printed recovery bay and hatch, the deployment-path keep-out cone, a check of that cone against propellers, tail, antennas and structure, and the effect on the balance.

## Why this exists

A recovery system needs a bay for the packed parachute, a hatch that opens, and a clear path for the canopy to leave. DroneCAD holds no parachute data: you type the canopy diameter, the packed bag diameter and length, the mass and the line length from the parachute's own data. The bay and hatch are sized by `recovery.yaml` (RCV-*), and the hatch uses the canopy rim, fit and latch rules of `canopy.yaml` (CNP-RIM-001, CNP-CAN-001, CNP-LAT-*) so a future canopy generator can take it over: the result contains a `canopy_variant` interface for that.

> **Important:** This is a rule check. Descent rate, deployment reliability, attachment and opening-shock loads, hatch retention and regulatory acceptance are NOT analysed: five checklist items (RCV-FLG-001 to 005) are always WARN, so the overall result is never PASS. The rule values are PLACEHOLDER values until your engineers release real ones. Deployment tests are required.

## 1. Open it

Open a READY design and click the **Recovery** tab. **Load illustrative example** fills in made-up numbers.

## 2. Fill in the form

- **Hatch centre and direction**: where the hatch plane is and which way the parachute leaves (up, down, forward, aft, port, starboard).
- **Parachute**: canopy diameter, packed diameter, packed length, mass, and line length (it lengthens the cone).
- **Latch**: screws or magnet and pin generate the latch holes or pockets; the other types list hardware only.
- **Obstacles and propellers**: tail, antennas and structure as boxes, extra propeller discs, and the design's part boxes. Propellers from the **Mounts** tab are used automatically once the mounts are applied. A part that contains the hatch is its host, not an obstacle.

## 3. Read the result

- **Bay and hatch, rule by rule**: opening, bore, length, flange and hatch thickness with the rule of each.
- **Deployment cone** (RCV-DEP-001): its length is the canopy diameter times the rule factor plus the line length; the check measures the exact distance to each obstacle and propeller disc against the minimum paths of the rule.
- **CG before and after**, with a warning when the shift is larger than the rule allows, the mass points and the BOM (hatch and bay are *make*, the parachute is *buy* with your mass and no supplier data).
- Print orientation and DFM for the hatch and the bay.

## 4. Apply it

Same as the Mounts tab: **Apply to the balance** stores the request on this design version and adds the hatch, bay and parachute masses to the balance. The package contains STEP and STL files, `bom.csv`, `keepouts.json` and `canopy_variant.json`.
