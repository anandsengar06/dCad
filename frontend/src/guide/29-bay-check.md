# Battery and payload bay check

You will: type or pick a battery or payload, say where you want it, and get a sizing and fit check: what fits, what no longer fits, the centre of gravity before and after, the tray travel, the harness length and the canopy opening you need.

## Why this exists

A bay is the space a pack sits in plus everything around it: swell room, retention hardware, the connector and your fingers. This check adds those up from the rule files (`payload_bays.yaml`, `canopy.yaml`, `connectors.yaml`) and compares the result with the space you have. Every number and every finding carries the rule it came from (PBY-*, CNP-*, CON-*).

> **Important:** This is a rule check, not structural, thermal, EMI or airworthiness analysis. The checklist flags at the bottom are always WARN or INFO, so the overall result is never PASS. The rule values shipped today are PLACEHOLDER values until your engineers release real ones. Nothing is generated and your geometry is never changed.

## 1. Open it

Click **Bay** in the top bar and pick a READY design, or an imported assembly. Designs get a check against the design shell; imported assemblies are **check only**.

## 2. Fill in the form

- **Item**: a catalogue preset, or **Custom size** with your own length, width, height (mm), mass (g) and CG offset. Custom numbers are your inputs, not datasheet values.
- **Wanted position**: the centre of the pack in the aircraft frame (X aft, Y starboard, Z up, mm).
- **Swappable**: adds the tray and latch. A swappable payload also has a mass range (default 0.2 to 5 kg, editable: it is a starting value, not a rule).
- **Connector footprint**: a catalogue connector whose housing size is not known is refused with `CONNECTOR_FOOTPRINT_MISSING`. Type the size you measured, or skip the connector check (it is then reported as not checked).
- **Available interior box**: only when you want to override the geometry.
- Optional: a harness destination, a canopy opening, and a point mass to replace in the CG after (never automatic).

## 3. Read the result

- **Fits / Does not fit** and a per-face margin table in mm. A negative red number is how far that face sticks out.
- **What no longer fits**: other components or bodies the new envelope overlaps, with the overlap in mm.
- **Required bay envelope** with every contribution and its rule.
- **CG before and after** (% MAC and mm) and the shift, against the design target if one is set.
- **Tray travel**: how far the pack must slide to keep the CG in tolerance for the lightest and heaviest payload, against the 60 mm limit and the detent pitch.
- **Harness**: routed length including slack and tray travel, bend radius and wire mass. Wire mass is not included in the CG.
- **Canopy opening**: the opening needed for the largest swap item. Check only, no opening is cut.

## Messages you may see

- `CONNECTOR_FOOTPRINT_MISSING`: the housing size of that connector is not known. Enter the measured size or skip the check.
- `EPP_POCKET_CLEARANCE_UNMEASURED`: the foam pocket clearance has not been measured on a trial part yet, so a size is refused rather than guessed.
- `HOST_WALL_UNKNOWN`: an imported assembly has no wall thickness. Type the wall in mm.
- Double count (WARN): a component and a point mass may both describe the same pack. Nothing is excluded; look at the list and decide.
