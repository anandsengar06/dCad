# Printable bay generator

You will: turn a bay check into a printable part set (shell, tray and latch, connector window, cable channel, optional payload plate) with its own part numbers, mass in the CG, a BOM and print orientation, without changing your fuselage geometry.

## Why this exists

The bay check tells you whether a battery or payload fits. This page goes one step further: it builds the printed bay around the item, so the first aircraft and the fit-check prints can come off an in-house printer before anyone cuts EPP foam or an injection mould. Every dimension (wall, rib, rail, clearance, latch beam) comes from `bay_generator.yaml` (BGN-*), the swap rules (PBY-*), the canopy rules (CNP-*) and the connector footprints, and every finding names its rule.

> **Important:** This is a rule check, not structural, thermal, EMI or airworthiness analysis. The rule values shipped today are PLACEHOLDER values until your engineers release real ones. The generated set is labelled DRAFT / UNRELEASED: there is no release path for it, and the load path of the shell into the fuselage is an always-WARN checklist item (BGN-FLG-001).

## 1. Generate a set

1. Open **Bay**, pick a READY design (fuselage or wing) and run the bay check as usual.
2. Below the result, in **Generate the printable bay set**, choose the mounting (flange with screw holes or none), outer ribs, the cable channel and the printer.
3. Press **Generate bay set**. It takes about ten seconds. Nothing is generated when the check does not fit: you get the numbers and what to change instead.

The same input always gives the same set: an identical request returns the stored set (marked "identical set reused").

## 2. What you get

- **Shell** (`BAY-nnn-SHL`): open-top cradle around the pack with walls, floor, corner radius and ribs. Fixed bays get strap slots, snap clip hooks (with a snap-strain check against JNT-SNP-001) or screw bosses with hold-down bars (`BAA`, `BAB`).
- **Tray** (`BAY-nnn-TRY`) for swappable batteries and payloads: rails with a sliding clearance, an orientation key so the pack cannot be inserted the wrong way round, a pull handle and a position latch with a notch for every detent of the tray travel.
- **Connector window**, sized from the connector footprint plus a margin. With the connector check skipped you get a cable hole and a WARN. A window that would leave less than the minimum web is refused.
- **Cable channel** with tie-wrap slots beside the window (horizontal exits).
- Optional **payload interface plate** (bolt plate); other interface kinds are not generated and say so.
- **Part numbers** `BAY-<set>-<code>` from BGN-NUM-001, a **BOM** with Make rows for the printed parts and Buy rows for straps, screws, inserts and gaskets, and the **mass** of every printed part.

The set is checked against your host before anything is made: if the shell outer box (walls, flange, ribs, handle) does not fit the fuselage section you get BAY_SHELL_DOES_NOT_FIT with the shortfall. The shell is never shrunk silently.

## 3. Balance

The result shows the CG before and after adding the printed parts. Nothing is added to the design until you press **Add printed masses to the design**: that adds one point mass per part, named by its part number, and is refused for an approved or released design. Hardware with unknown mass (screws, straps) is listed in the BOM with "unknown" and is not in the CG.

## 4. Downloads

The zip holds STEP and STL for each part, the print-orientation STL, 3MF plates (aircraft parts and fit-check parts separately), `bom.csv`, the print sheet, `findings.csv`, the fit-check checklist, the canopy cut-out template and a manifest with a SHA-256 of every file.

## 5. Limits you should know

- Only the bolt plate payload interface and the top swap direction are generated.
- Hardware masses are not invented: where a rule has no mass the BOM says so.
- The flush step between canopy and fuselage (0.4 mm) is above the canopy rule limit (0.2 mm) for printed parts: you get a WARN, not a silent change.
