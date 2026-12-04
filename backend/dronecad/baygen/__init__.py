"""Printable battery / payload bay, canopy and fit-check print generator (WAVE 3, docs/BAY_GENERATOR.md, rules BGN-* in bay_generator.yaml).

Extends the merged bay check (dronecad.bay) with real geometry: a printed bay shell (and a swappable tray with rails and a position latch),
a printed canopy / hatch with every latch / opening / sealing option of canopy.yaml, and reduced fast-print FIT-CHECK parts (datum features, go / no-go
gauges, a clearance step gauge, labels) that the team prints first to verify the fit with the REAL battery / payload / connector before any EPP step.

Never changes the user's geometry: everything is a NEW part set with its own part numbers (BAY-nnn-*, CAN-nnn-*, FIT-nnn-*) in the aircraft frame
(X aft, Y starboard, Z up, mm). Rule checks only: this is NOT structural analysis and NOT airworthiness. Errors are BayError (code, message, hint, status).
"""
from __future__ import annotations

from dronecad.bay import BayError

DISCLAIMER = ("Rule checks only. The printed bay, canopy and fit-check parts are generated from PLACEHOLDER rule values (bay_generator.yaml, payload_bays.yaml, "
              "canopy.yaml, fitcheck.yaml) and are NOT structurally analysed: load path, crash loads, vibration, latch retention in flight, thermal, ingress and "
              "battery-fire behaviour are engineer-owned. Nothing here is airworthiness approval. The fit-check print verifies SIZE and FIT only.")

__all__ = ["BayError", "DISCLAIMER"]
