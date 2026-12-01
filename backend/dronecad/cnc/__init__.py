"""CNC machining: machinability classification, DFM checks, stock, cycle time / cost estimates, plate nesting and outputs.

geometry : per-part mesh analysis in the part's box frame (plate / prismatic / turned / needs 5-axis), holes and threads, inside
           corner radii, pockets, walls, access directions and setups (bounded, deterministic)
stock    : smallest standard plate / block / bar with the machining allowance, removal volume, buy-to-fly
estimate : cycle time and cost per part and per batch from the cnc.yaml cutting data; machine hours and machines per scenario
nesting  : deterministic shelf nesting of plate profiles on standard sheets (kerf / spacing / margin, mirror pairs together),
           utilisation, sheets per N aircraft, DXF per sheet (CUT / HOLES / ENGRAVE / TABS), SVG preview
report   : part report, assembly report, machining brief (Markdown), cnc_plan.csv, export files with manifest hashes

RULE CHECKS AND ESTIMATES ONLY: not a CAM program, not a toolpath verification, not a process or machine approval (the machinist /
CAM programmer remains responsible), not a structural analysis. Rule values are PLACEHOLDER until released. No G-code is produced.
"""

DISCLAIMER = ("CNC machining analysis: rule checks and ESTIMATES against the configured CNC rules (cnc.yaml). Not a CAM program, not a "
              "toolpath or collision verification, not a process or machine approval - the machinist / CAM programmer remains responsible "
              "for feeds, speeds, toolpaths, fixturing and first-off inspection. Not a quote, not a structural analysis and not an airworthiness "
              "approval. No G-code is generated: programs are made in the customer's CAM system from the source model. Rule values marked "
              "PLACEHOLDER are examples, not approved engineering or commercial data.")


class CncError(Exception):
    """The CNC analysis cannot be computed. Always actionable: code + message + hint."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


MACHINED_TAGS = ("machined", "cnc_milled_metal_fitting", "cnc_turned_hardware", "cnc_routed_plate")
TAG_CLASS = {"cnc_milled_metal_fitting": "prismatic", "cnc_turned_hardware": "turned", "cnc_routed_plate": "plate", "plate_cut": "plate"}
