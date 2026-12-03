"""Battery and payload bay SIZING AND FIT CHECK (WP-B1, docs/BAY_CHECK.md). No geometry is generated or changed.

Given a battery or payload (a component rule, or a typed size / mass / CG offset / connector) and a wanted position in a fuselage or
wing design or an imported assembly (check-only), the package computes the required bay envelope (PBY rules), whether it fits the
available envelope, CG before / after (dronecad.mass.balance), the tray travel needed to hold the CG in tolerance, the harness
length, the connector clearance, the canopy opening check (CNP rules) and the always-WARN checklist flags (PBY-FLG, CNP-FLG).

RULE CHECKS ONLY: structure, vibration, thermal, EMI, ingress, aerodynamics, hot-swap arcing and fire containment are NOT analysed.
Every finding carries the rule_id it came from. Lengths are millimetres with an `_mm` suffix; masses grams with `_g`; the balance module
is called in SI (it converts at its own boundary). Errors are `BayError` (code, message, hint, HTTP status), never a silent default.
"""
from __future__ import annotations

from dronecad.rules.cr_common import CrRuleError as BayError

DISCLAIMER = ("Rule checks only. This is a sizing and fit check against the configured rule set (PBY, CNP, CON rules, all PLACEHOLDER until "
              "engineers release them); it is NOT a structural, vibration, thermal, EMI, ingress, aerodynamic, hot-swap or battery-fire analysis, "
              "and nothing here is airworthiness approval. No geometry is generated or changed.")

__all__ = ["BayError", "DISCLAIMER"]
