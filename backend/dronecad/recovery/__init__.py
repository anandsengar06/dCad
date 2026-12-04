"""Parachute recovery bay and hatch (roadmap item 5, docs/RECOVERY.md).

The parachute is described by dimensions the USER enters (canopy diameter, packed bag diameter and length, mass). The hatch is its own printed
part in the rule style of the canopy rules (canopy.yaml CNP-*), with a clean interface (`canopy_variant`) for a future canopy generator. The
deployment-path keep-out cone is checked against propellers, tail, antennas and structure. Rule-checked only: descent rate, deployment
reliability and attachment loads are NOT analysed.
"""
from dronecad.mounts import MountError as RecoveryError          # same CODE + message + hint contract (default HTTP 422)

DISCLAIMER = ("Recovery bay and hatch: rule checks against the recovery.yaml rules (PLACEHOLDER values) on the parachute dimensions you entered. "
              "Not an analysis of descent rate, deployment reliability, attachment or opening-shock loads, or of regulatory acceptance. "
              "The deployment cone is a geometric keep-out only; deployment tests are required.")
