# Canopy options and fit-check prints

You will: choose every latch, opening and sealing option for a printable canopy, print a fast fit-check version of bay and canopy, test it with the real battery, payload and connector, and record PASS, FAIL or a waiver that later gates the EPP bay.

## Why this exists

A printed part that fits is worth little if the EPP or moulded part does not. The fit-check prints are small, fast prints with datum features, GO and NO-GO gauges and labels, so the team finds a wrong connector window or battery pocket in an afternoon, not after tooling. The record keeps who tested what, with the measured value and a photo.

> **Important:** A fit-check print proves printed-part fit only (BGN-FLG-002). It says nothing about EPP or moulded fit, structure, vibration, thermal behaviour, EMI, ingress or airworthiness. The EPP step is not built yet; the record only exposes the gate state it will read.

## 1. The canopy options

Tick **Canopy / hatch** in the generator. All options of `canopy.yaml` are offered; an option switched off in the rules is greyed out.

- **Latch**: magnet and pin, quarter turn, cam, hook, screws, snap. Each shows the rule (CNP-*) and its effect note. The snap latch gets a strain check; the magnet latch warns when the pocket depth is limited by the minimum wall.
- **Opening**: hinged (knuckles, pin bore and a pin row in the BOM) or removable.
- **Hinge side** for hinged canopies.
- **Sealing**: drip lip, or a gasket groove (the frame is thickened to keep the print minimum wall and a gasket row is added to the BOM).
- **Opening size** (optional): the cover follows the outer top profile of your fuselage.

You also get a finger notch and a cut-out template (`CAN-nnn-TPL` and an SVG) to check the opening on the real fuselage.

## 2. The fit-check parts

With **Fit-check prints** ticked you get `FIT-nnn-*` parts: a trimmed coaster of the bay with datum pins, a datum plate, a GO gauge (pack minus tolerance), a NO-GO gauge (pocket plus margin), a connector plug and a keep-out plug for the mating zone, a step gauge for the side gap, and for a canopy an opening plate and a flat cover. All carry engraved labels. They print on separate plates with reduced infill; the time estimate comes from FIT-TIM-001.

Without a connector footprint there is no connector gauge. The two connector items then stay open and cannot be passed: type the measured footprint and generate again, or an approver records a waiver.

## 3. Record the result

Open **Fit-check** in the top bar and pick the set.

1. **Record the print**: who printed it, on which printer and material. The hashes of the printed parts are stored.
2. **Record each item**: pick the item, PASS or FAIL, the measured value, a note (required for FAIL) and optionally a photo or PDF (10 MB). A PASS outside the expected band is refused.
3. **Waiver**: only a person with the approver role (FIT-REC-001) may waive an item with a reason of at least 20 characters. The gate then shows WAIVED, never PASSED.

Entries are append-only: the latest entry of an item counts, the earlier ones stay in the history, and the database refuses to change or delete them.

## 4. The gate

- **PASSED**: every mandatory item passed (applicable optional items too).
- **WAIVED**: nothing failed, but at least one item was waived.
- **BLOCKED_FAILED**: an item failed.
- **BLOCKED_OPEN**: the print is not recorded or a mandatory item is still open.

`GET /api/bay-sets/{id}/fitcheck/gate` returns the gate and whether the EPP step would be allowed (FIT-LNK-001).
