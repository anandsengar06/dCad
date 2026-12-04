# Antenna and GPS keep-out zones

You will: mark where the GPS and radio antennas are, see which carbon parts, metal parts, batteries, motors and ESCs come too close, and see the zones in the 3D viewer. This is a geometry check. **There is no RF analysis.**

## What it does and does not do

An antenna gets a box. A **zone** is that box grown by a distance for each kind of neighbour (carbon, metal, battery, motor, ESC). Anything whose box comes inside the zone is flagged with the rule that set the distance (`KOZ-...`). The distances are placeholders until your engineers release real ones. DroneCAD does **not** compute propagation, antenna pattern, gain, ground plane, detuning or interference, so a design with no flag is not proven to have a good link or a clean GPS. The checklist always asks for engineer sign-off and the result is never PASS.

## Enter the items

Open a design, then the **Keep-out** tab.

1. **Antenna and GPS items**: add each antenna with its **kind** (GPS, radio link, video, other), the **centre** and the **size** of its box in millimetres (X aft, Y starboard, Z up). An antenna component you installed on the design appears automatically; set its kind in the list below the table.
2. **Extra sources**: add motors, ESCs or anything else that is not in the design geometry, with a centre and a size.
3. **Point masses as sources**: a point mass from the Balance tab is only checked when you choose a kind for it. DroneCAD shows a proposal from keywords in its name (for example "LiPo pack" suggests battery) but never applies it for you.
4. **Save keep-out items**.

Carbon parts and metal parts of the design are found by their material, and batteries by their component type. A wing modelled as one panel is mirrored to the other side and checked there too.

## Read the result

- **Top view**: antennas (cyan), dashed zones and the sources; a red outline marks an overlap. X aft is drawn to the left, Y starboard downwards.
- **Overlaps**: the antenna, the source, the distance the rule asks for, the actual gap and the intrusion in millimetres.
- **Findings** also include two antennas that are closer than the minimum gap and a warning when no antenna is entered at all.
- **Show zones in 3D** opens the viewer with the **Keep-out** button on; the boxes are drawn over the model.

## In the package and the release record

With antennas present, the package gets `keepout_report.csv` and a keep-out section in the design document, and the release record gets a summary. The design version locks like the rest of the design inputs once it is in review, approved or released.
