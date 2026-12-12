"""One part as the work instructions see it, its classification (WI-CLS-001) and its sub-assembly zone (WI-ZONE-001)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

ZONES = ("kitting", "wing_right", "wing_left", "fuselage", "tail", "final", "test")
PREFIX_ZONE = {"WNG": "wing_right", "CSF": "wing_right", "FUS": "fuselage", "HST": "tail", "HTL": "tail", "VST": "tail", "VTL": "tail"}
# receiving material of a screw thread from the family of the part it bites into (conservative: the weakest host wins)
RECEIVING = {"foam_moulded": "foam", "printed": "printed_plastic", "injection_moulded": "moulded_plastic", "composite": "composite",
             "plate_cut": "composite", "purchased": "metal", "machined": "metal"}
# CNC technique tags (docs/CNC.md) -> the joining family: milled / turned parts are 'machined' (metal joints, CNC-JNT-*), routed plates join as plates
TAG_FAMILY = {"cnc_milled_metal_fitting": "machined", "cnc_turned_hardware": "machined", "cnc_routed_plate": "plate_cut"}
RECEIVING_ORDER = ["foam", "printed_plastic", "moulded_plastic", "composite", "metal"]


@dataclass
class WiPart:
    part_no: str
    name: str
    kind: str = ""                         # design part kind (print_segment, fastener ...) or upload role (skin, rib_plate ...)
    source: str = "design"                 # design | upload
    qty: int = 1                           # per side for mirrored wing parts (the port copy is the mirror station)
    material_id: Optional[str] = None
    family: Optional[str] = None           # upload: confirmed process family; design: from the classification rule
    bbox_mm: Optional[list] = None         # [xmin, ymin, zmin, xmax, ymax, zmax] aircraft frame
    features: list = field(default_factory=list)   # [{kind, rule_id, params, location_mm}]
    mirrored: bool = False                 # a port (left) mirror copy exists but is not modelled
    label: str = ""                        # plain name from the naming layer
    item: str = ""                         # nomenclature item number
    standard: bool = False                 # bought standard part (for the handedness rule WI-HAND-001)
    # filled by plan.apply_handedness() for mirrored parts (WI-HAND-001)
    hand: Optional[str] = None             # handed (port copy has its own part number) | identical (same part both sides) | None
    port_part_no: Optional[str] = None     # handed: the port (left) part number
    hand_basis: str = ""
    # filled by classify()
    category: str = "other"
    method: Optional[str] = None           # joining method of a hardware part
    hardware: bool = False
    class_rule: str = ""
    zone: str = ""

    @property
    def centre(self) -> tuple[float, float, float]:
        b = self.bbox_mm
        if not b:
            return (0.0, 0.0, 0.0)
        return ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2)

    def thread_diameter_mm(self, rs) -> Optional[float]:
        """Screw size from the generator's fastener feature (joints.yaml), else from 'M3' in the name; None = unknown."""
        for f in self.features:
            fid = (f.get("params") or {}).get("fastener_id")
            if fid:
                try:
                    return float(rs.fastener(fid).thread_diameter_mm)
                except StopIteration:
                    pass
            d = (f.get("params") or {}).get("thread_diameter_mm")
            if d:
                return float(d)
        m = re.search(r"\bM(\d+(?:\.\d+)?)\b", self.name or "")
        return float(m.group(1)) if m else None

    def fastener_id(self) -> Optional[str]:
        return next(((f.get("params") or {}).get("fastener_id") for f in self.features if (f.get("params") or {}).get("fastener_id")), None)


def classify(parts: list[WiPart], cls) -> None:
    """Category, family and hardware joining method of every part, first matching entry of WI-CLS-001 wins."""
    pats = [(e, re.compile(e.value)) if e.source == "part_no_regex" else (e, None) for e in cls.entries]
    hw = set(cls.hardware_categories)
    for p in parts:
        hit = None
        for e, rx in pats:
            if e.source == "part_no_regex" and rx.search(p.part_no):
                hit = e
            elif e.source == "design_kind" and p.source == "design" and p.kind == e.value:
                hit = e
            elif e.source == "design_feature" and p.source == "design" and any(f.get("kind") == e.value for f in p.features):
                hit = e
            elif e.source == "upload_role" and p.source == "upload" and p.kind == e.value:
                hit = e
            if hit:
                break
        p.class_rule = cls.rule_id
        p.category, p.method = (hit.category, hit.method) if hit else ("other", None)
        if p.source == "upload":                    # the family a person confirmed wins; else the rule's default
            p.family = TAG_FAMILY.get(p.family, p.family) or (hit.family if hit else None) or "unknown"
        else:                                       # design: the rule's family, else the generator's process
            p.family = (hit.family if hit and hit.family else None) or p.family or "unknown"
        p.hardware = p.category in hw


def assign_zones(parts: list[WiPart], zoning) -> None:
    """Design parts: by their assembly prefix (WNG -> wing right, the generated panel; FUS, tail ...). Upload parts: by bounding
    box (WI-ZONE-001): far outboard -> wing L/R (Y starboard), aft -> tail, centreline-crossing long spanwise parts -> final."""
    boxes = [p.bbox_mm for p in parts if p.bbox_mm]
    if boxes:
        lo = [min(b[k] for b in boxes) for k in range(3)]
        hi = [max(b[k + 3] for b in boxes) for k in range(3)]
    else:
        lo, hi = [0.0] * 3, [1.0] * 3
    span = max(hi[1] - lo[1], 1e-9)
    length = max(hi[0] - lo[0], 1e-9)
    half = max(abs(lo[1]), abs(hi[1]), 1e-9)
    for p in parts:
        pre = p.part_no.split("-")[0]
        if p.source == "design" and pre in PREFIX_ZONE:
            p.zone = PREFIX_ZONE[pre]
            continue
        if not p.bbox_mm:
            p.zone = "fuselage"
            continue
        cx, cy, _ = p.centre
        b = p.bbox_mm
        crosses = b[1] < 0 < b[4]
        if crosses and (b[4] - b[1]) > zoning.final_min_span_pct / 100 * span and (b[4] - b[1]) > (b[3] - b[0]):
            p.zone = "final"
        elif abs(cy) > zoning.wing_min_abs_y_pct / 100 * half:
            p.zone = "wing_right" if cy > 0 else "wing_left"
        elif cx > lo[0] + zoning.tail_min_x_pct / 100 * length:
            p.zone = "tail"
        else:
            p.zone = "fuselage"


def spatial_key(p: WiPart) -> float:
    """Tie-breaker position: wings root -> tip (|y|), everything else nose -> tail (x)."""
    cx, cy, _ = p.centre
    return round(abs(cy), 3) if p.zone in ("wing_right", "wing_left") else round(cx, 3)


def receiving_of(families: list[str]) -> Optional[str]:
    rec = sorted({RECEIVING[f] for f in families if f in RECEIVING}, key=RECEIVING_ORDER.index)
    return rec[0] if rec else None
