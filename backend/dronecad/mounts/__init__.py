"""Motor / propeller / landing-gear mounts (roadmap item 4, docs/MOUNTS.md).

Generates printed mounts from DIMENSIONS THE USER ENTERS (no motor, propeller or gear database), sized by the MNT-* rules
(config/rules/mounts.yaml, all PLACEHOLDER), checks the propeller disc against structure, antennas, other propellers and the ground at
gear compression, lists keep-out volumes, mass points for the balance, BOM rows (make / buy, no supplier data) and runs the printed parts
through the existing print-orientation and DFM path. It never changes an uploaded model. Rule-checked only: not a structural, thermal or
airworthiness analysis.
"""
from dronecad.rules.cr_common import CrRuleError


class MountError(CrRuleError):
    """A mount feature cannot run or an input is unusable. Always actionable: code + message + hint (+ HTTP status, default 422)."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(code, message, hint, status)


DISCLAIMER = ("Mounts and propeller clearance: rule checks against the mounts.yaml rules (PLACEHOLDER values) on the dimensions you entered. "
              "Not a structural, vibration, thermal or airworthiness analysis; thrust and crash loads, motor heat, screw torque and "
              "propeller strike are NOT analysed. Mass, CG and clearances are only as good as the entered dimensions.")
