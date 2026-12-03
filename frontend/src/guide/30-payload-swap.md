# Payload swap check (swappable payloads)

You will: describe the payload mount you use (your own definition), list the payloads you swap, and see what each swap does to the centre of gravity (CG) and the all-up mass, before anything is built or flown.

## Where

Design page, **Payload swap** button (top right, next to **Open in 3D**). The page is `/designs/<id>/payload`. The definition is saved per **project**, so every version of the design can use it.

## What the check does, and does not

- It reads the **Balance** result of the design (mass, CG, MAC, CG envelope `BAL-CG-001`, all-up mass limit `BAL-MASS-001`, and the design CG target `BAL-TGT-001` when you set one).
- It adds a payload of a given mass at the **mount position** you enter, and reports the new CG and mass. The CG moves in one direction as the payload gets heavier, so the **lightest** and the **heaviest** payload bound every payload in between. Each named option is reported as well.
- It **never moves anything**: no geometry, no point mass, no stored mass is changed. Battery moves and ballast are suggestions only.
- It is **not** a structural, thermal, EMI, vibration or airworthiness analysis. The checklist at the bottom of the result lists those topics as WARN flags (`PBY-FLG-*`); they are never PASS.

## Define the interface

1. Click **Fill with an example** to see a complete (fake) example, or start from a **Template** (a rule example from `payload_interfaces.yaml`), or fill in your own.
2. **Mounting pattern**: the kind of mount (bolted plate, dovetail, bayonet, cam-lock, latch plate). Which kinds are offered is a company rule (`PIF-DEF-001`).
3. **Mount position**: where the mount sits in the aircraft frame (X aft, Y starboard, Z up, mm), the same frame as the point masses on the Balance tab. **Payload CG offset** is the payload's own CG relative to the mount.
4. **Payload mass min / max**: the starting values are 0.2 and 5 kg. **UAV class**: 5 to 35 kg. Both are **editable defaults of this form**, not rules; nothing enforces them.
5. **Payload keep-out envelope** and **Bay envelope**: length, width, height in mm. With both, the check tells you whether the payload (and each option) fits.
6. **Connector slots**: pick connectors from the catalogue (XT60, XT90-S, spring-loaded pogo block, Molex Micro-Fit and so on) for the payload side, and list what the aircraft side offers. Give the payload current if you know it.
7. **Protocol tag** and **Bus tag**: free labels for your own records. Nothing in DroneCAD implements a protocol.
8. **Replace point mass**: if the current payload is already a point mass on the Balance tab, choose it here so the check swaps it out instead of adding a second payload on top.
9. **Battery point mass**, **Tray travel limit**, **Ballast arm**: used for the battery-movement and ballast suggestions.

Add each payload you swap as an **option** (for example "EO camera 0.3 kg", "LiDAR 1.8 kg", "parachute 4.5 kg"): name, mass, optional CG offset and envelope, optional current.

Click **Save definition** to store it for the project. **Run swap check** checks what is on the page even if you did not save.

## Read the result

- **Verdict banner**: PASS, WARN or FAIL, and whether the CG stays inside the envelope over the whole swap range.
- **CG across the swap range**: the CG envelope (green band), the target tolerance band when set, the CG without the swap payload (dotted), the range from lightest to heaviest (bar) and each option (ticks). Nose on the left.
- **Options and verdicts**: one row per case with CG, % MAC, mass, and a verdict per check. Hover a chip, or read the **Rules** column, for the rule id.
- **Allowed payload mass at the mount**: the heaviest payload that keeps the CG inside the envelope, inside the warn margin and inside the target band, and the cap from the all-up mass limit.
- **Battery tray and ballast**: how far the battery would have to move, and how much ballast would be needed at the ballast arm. Suggestions only.
- **Connectors**: each payload slot matched to an aircraft slot, with the current compared to the catalogue rating. Ratings marked unverified, in conflict or missing are WARN. A connector whose housing size is not measured is flagged WARN, because the clearance around it cannot be checked.
- **Findings** and the **Engineer checklist**: every line shows its rule id. The checklist topics need an engineer sign-off.

The **input hash** at the bottom changes when any input changes, so two results with the same hash came from the same inputs.

> **Note:** All rule values are PLACEHOLDER examples until your engineers release real ones. The payload interface is your own definition and DroneCAD does not invent payload datasheets.

## Refusals

If something cannot be checked, the page shows a code, a message and a hint, for example `PAYLOAD_MASS_RANGE_INVALID`, `CONNECTOR_UNKNOWN` or `PAYLOAD_INTERFACE_MISSING`. Nothing is saved on a refusal.
