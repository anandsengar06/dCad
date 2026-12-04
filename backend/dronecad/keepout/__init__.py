"""Antenna / GPS keep-out zones (roadmap item 3, docs/KEEPOUT.md). GEOMETRY ONLY: no RF analysis (no propagation, pattern, gain, ground plane,
detuning, shielding, interference or link budget). An antenna or GPS item gets a box; a zone around it is that box grown by a PLACEHOLDER distance per
source kind (KOZ-DST-001); carbon parts, metal parts, batteries, motors and ESCs whose boxes come inside the zone are flagged. Flags are WARN / INFO, never PASS.
Nothing is changed in the design geometry."""
from __future__ import annotations

from dronecad.rules.cr_common import CrRuleError as KeepoutError

DISCLAIMER = ("Geometry check only. There is NO RF analysis: no propagation, antenna pattern, gain, ground plane, detuning, shielding, interference or link budget. "
              "The zone distances are PLACEHOLDER rules (KOZ-* in keepout.yaml) until engineers release real ones; a clear result is not a statement that the link or the GPS works. "
              "Engineer sign-off is required. No geometry is changed.")

__all__ = ["KeepoutError", "DISCLAIMER"]
