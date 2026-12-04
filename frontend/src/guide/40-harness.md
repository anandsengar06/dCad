# Wiring harness planning

You will: describe the wiring of a design (battery, ESC, flight controller, payload), let the rules pick a wire class from the current and the length, and read the estimated length, voltage drop, pinout gaps and the harness bill of materials. This is planning with estimates, not a wiring drawing and not an electrical analysis.

## What it does and does not do

DroneCAD adds up a routed length, selects a **wire class** from the current, estimates the **voltage drop**, compares the current with the catalogue **rating** of each connector and lists what to buy. All numbers come from placeholder rules (`harness.yaml`) until your engineers release real ones. Heat, EMI, vibration, fusing, polarity and connector mating are **not** analysed; the checklist at the bottom of the tab always asks for an engineer's sign-off, so the result is never PASS.

## Enter the harness

Open a design, then the **Harness** tab.

1. **Nodes**: add the parts that are wired (battery, ESC, flight controller, payload). Give each a position in millimetres (X aft, Y starboard, Z up), or pick a source (an installed component's part number or a point mass name) to take the position from. List its connectors as `main=xt60, aux`: the name of the connector on the node, then optionally the catalogue connector.
2. **Links**: add a link between two node connectors, set the **current per conductor** and, for power, the voltage (or set the nominal voltage once above). Leave the wire class on **auto** to let the rules select one, or choose one yourself.
3. **Cable channels** (optional): type points along a channel through a bay, the fuselage or the wing, then put `ch:channel_id` in the link's **Via** column. A link enters the channel at its nearer end. Plain waypoints are `x/y/z`.
4. **Pinouts**: pick a connector and type its pins and signals, or **import a CSV or XLSX** with the columns node, connector, pin, signal, link, note. The file is checked first; one bad row stops the whole import and the message names the row and column. DroneCAD never invents a pinout: a connector without one is a warning.
5. **Save harness**. The page then shows the report for what you saved.

The harness belongs to the design version. It is locked once the version is in review, approved or released; create a new version to change it (the harness is carried over).

## Read the report

- **Links**: length, wire class, drop in per cent and volts, mass, status.
- **Findings**: each names its rule (`HAR-...`) and what to do. A FAIL (for example a voltage drop above the limit) must be fixed or waived by a person who may.
- **Harness bill of materials**: wire in metres per class (with the cut waste), connectors, terminals, sleeving and the harness assembly as a make row. No supplier, part number or price is invented; match the rows on the Sourcing page.
- **CSV, XLSX, SVG table** buttons export the same tables.

## In the package and the release record

When a harness was entered, the downloaded package contains the harness tables and a "Wiring harness" section in the design document, and the release record lists a summary with who entered it and a fingerprint of the input. Without a harness nothing changes in the package.

## Limits to remember

The path is an axis-aligned estimate through the points you give; the wire table is a placeholder example; the voltage drop is a DC estimate. Treat everything as a first plan for engineers to review.
