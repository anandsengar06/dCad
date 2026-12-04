# Parachute recovery bay and hatch (ROADMAP item 5)

A recovery bay and a hatch as their own printed parts, a deployment-path keep-out cone and the mass in the balance. It is NOT a general canopy generator (that is built separately); the hatch uses the same rule style and the canopy rules, and exposes a clean interface for it. All rule values are PLACEHOLDER. Rule-checked only: descent rate, deployment reliability, attachment loads and regulatory acceptance are NOT analysed.

## Rules

`config/rules/recovery.yaml` (RCV-DEF/BAY/HAT/DEP/INT/FLG, 10 rules). With `hatch.use_canopy_rules` and canopy.yaml present, the rim ledge (CNP-RIM-001), fit clearance (CNP-CAN-001), corner radius (CNP-OPN-001) and latch hardware (CNP-LAT-*) come from the canopy rules; otherwise from RCV-HAT-001. The rule ids used are recorded on the result.

## Geometry (local frame: hatch plane at the origin, +Z the deployment direction)

Bay: closed tube with bore = max(packed diameter + 2 x radial clearance, opening), length = packed length + clearance, wall = max(rule, printed minimum), flange ring. Hatch: opening = packed diameter + margin, disc with a plug lip, thickness = max(rule, printed minimum), latch holes (screws) or magnet pockets (magnet_pin) on the flange ring; other latch types list their hardware only (WARN).

## Deployment cone (RCV-DEP-001)

Apex-less cone from the opening: half angle, length = canopy diameter x factor + line length. Exact distance to each obstacle box (tail, antenna, structure) and propeller disc (the design's applied Mounts, plus typed discs). Design parts that contain the hatch centre are the host, not obstacles. No data at all is a WARN.

## Outputs and API

Mass points (hatch with latch hardware, bay, parachute at the bay centre), CG before / after and a CG-shift warning (RCV-INT-001), BOM (hatch and bay make; parachute buy with the user's mass, no supplier data), DFM per part, five always-WARN flags, and `canopy_variant` (interface_version 1: opening, rim rule ids and values, latch, part, keep-out cone) for a future canopy generator, also written as `canopy_variant.json`. Routes mirror the mounts ones: `/api/recovery/presets`, `POST|PUT|GET|DELETE /api/designs/{id}/recovery[...]`, `GET .../recovery/export`, `POST /api/uploads/{id}/recovery/check`. The design export adds `recovery/`.
