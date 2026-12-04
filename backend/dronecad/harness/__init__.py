"""Wiring harness PLANNING (roadmap item 1, docs/HARNESS.md). No geometry is generated or changed.

A harness is entered by people (nodes with connectors, links with a current, optional waypoints and channels, pinout tables) and
checked against the HAR-* rules of harness.yaml: wire class selection from current, margin and length; a routed length estimate through the
waypoints and cable channels; a resistive voltage drop; the catalogue current rating of each connector; pinout completeness; and the harness BOM
(wire, connectors, terminals, sleeving as make / buy rows). Everything is an ESTIMATE with its assumptions listed. Pinouts, supplier data and wire
standards are never invented: an empty pinout is a loud WARN.

RULE CHECKS ONLY: heat, EMI, vibration, protection (fuses), polarity and connector mating are NOT analysed (HAR-FLG-* flags, never PASS).
All rule values are PLACEHOLDER until engineers release them. Errors are `HarnessError` (code, message, hint, HTTP status), never a silent default.
"""
from __future__ import annotations

from dronecad.rules.cr_common import CrRuleError as HarnessError

DISCLAIMER = ("Rule checks and estimates only. The wire class, routed length and voltage drop are estimates from placeholder rules (HAR-* in harness.yaml, "
              "all PLACEHOLDER until engineers release them); heat, EMI, vibration, fusing, polarity and connector mating are NOT analysed, pinouts are "
              "only what a person entered, and nothing here is an airworthiness approval or a wiring drawing released for build. No geometry is changed.")

__all__ = ["HarnessError", "DISCLAIMER"]
