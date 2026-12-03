# Battery and payload bay check (WP-B1)

Sizing and fit check for a battery or payload bay. It generates no geometry and never changes yours.

**Rule-checked, not analysed.** This is not structural, thermal, EMI or airworthiness analysis. The checklist flags (PBY-FLG-*, CNP-FLG-*) are always WARN or INFO, so the overall result is never PASS. All rule values are PLACEHOLDER until released by engineers.

## API
- `GET /api/bay/presets`: battery/payload presets, connectors (with `footprint_known`), retention choices, processes, wire classes, canopy directions and the editable payload mass range default (0.2 to 5 kg).
- `POST /api/designs/{id}/bay/check`, `POST /api/uploads/{id}/bay/check` (assemblies: check only). Permission `view`.
- `GET /api/{designs|uploads}/{id}/bay/check/{hash}`: cached result by input hash.
- Errors: HTTP detail `{code, message, hint}` (BayError = CrRuleError), e.g. CONNECTOR_FOOTPRINT_MISSING, EPP_POCKET_CLEARANCE_UNMEASURED, HOST_WALL_UNKNOWN.

Request keys: component_id or custom, position_mm, rotate_90, swappable, retention, process, mass_range_g, connector_footprint_mm, connector_check (require|skip), available_mm, wall_mm, harness, canopy, swap_candidates, replace_point_mass.

## Method
- Frame: X aft, Y starboard, Z up. mm and g at the edges, SI inside the balance module.
- Envelope (`bay/sizing.py`): pack plus swell (PBY-SWL-001), clearance (PBY-CLR-001), retention (PBY-RET-001), vent, cable and bend, tray (PBY-TRY-001), orientation key, connector access zone (depth = max(access zone if swappable, housing + mate path)). Every contribution lists its rule id.
- Fit (`bay/clearance.py`): per-face margins in a box host or a mesh section (X stations, ray distances); what no longer fits lists overlaps with other items by bounding box.
- CG (`bay/check.py`, reusing balance): before and after for min and max payload mass; band from BAL-TGT-001 else BAL-CG-001 shrunk by the warn margin.
- Tray (`bay/tray.py`): in-tolerance X window per mass case; travel is the span of nearest in-window positions plus the wanted one, against max travel and detent pitch.
- Harness (`bay/harness.py`): axis-aligned routing, U-bend if behind the exit, (route + tray travel) x (1 + slack). Wire mass is not in the CG.
- Canopy (`bay/canopy.py`): required opening = item + 2 x battery clearance + 2 x finger tool, at least the minimum opening. Check only.
- Double count: reports a component and a point mass that may describe the same pack (WARN, BAL-MASS-001). Nothing is excluded.

## Decisions and limits
Placeholder connector footprints refuse unless a measured size or an explicit skip is given. EPP is refused until a trial part measures pocket clearance. Design hosts use shell part boxes minus the wall; mesh slicing is used for assemblies. Latch and screw hardware add no envelope (a WARN says so). Payload swappable defaults to false.
