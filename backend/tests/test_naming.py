"""Plain-language names and numbered hierarchy (fast, no CAD)."""
from types import SimpleNamespace as P

from dronecad.generate.naming import describe

PRINT = [
    P(part_no="WNG-001-S01", kind="print_segment", name="Printed wing segment 1/2"), P(part_no="WNG-001-S02", kind="print_segment", name="x"),
    P(part_no="WNG-001-SPAR", kind="spar_tube", name="Spar tube 10 x 1 x 604 mm"), P(part_no="WNG-001-PIN01", kind="dowel_pin", name="Dowel pin"),
    P(part_no="WNG-001-QR01", kind="fastener", name="Quick-release pin qr_pin_3 (joint 1)"), P(part_no="WNG-001-QR00", kind="fastener", name="root"),
    P(part_no="WNG-001-STR01", kind="component", name="Wing strobe (LED strobe light)"), P(part_no="WNG-001-HCHSTR01", kind="print_segment", name="Access hatch cover for Wing strobe"),
    P(part_no="WNG-001-STR01-RSC", kind="fastener", name="Hatch retention screw"), P(part_no="WNG-001-STR01-SCR", kind="fastener", name="Screw"),
    P(part_no="WNG-001-CS01", kind="print_segment", name="Control surface 'Aileron'"), P(part_no="WNG-001-CS01-PIN", kind="dowel_pin", name="Hinge pin"),
    P(part_no="WNG-001-CS01-CAP", kind="hinge_cap", name="Hinge pin snap cap"),
    P(part_no="WNG-001-CS01-PRD", kind="dowel_pin", name="Pushrod"), P(part_no="WNG-001-CS01-PGT", kind="guide_tube", name="Pushrod guide tube"), P(part_no="FUS-001-S01", kind="print_segment", name="Printed fuselage segment 1/1"),
    P(part_no="FUS-001-ACC01", kind="print_segment", name="Access"), P(part_no="FUS-001-ACC01-SCR", kind="fastener", name="Access screws"),
]
CF = [P(part_no="WNG-001-R03F", kind="rib", name="Rib 3 (fore)"), P(part_no="WNG-001-R03A", kind="rib", name="Rib 3 (aft)"), P(part_no="WNG-001-R10F", kind="rib", name="Rib 10 (fore)"),
      P(part_no="WNG-001-SKL", kind="skin", name="Lower skin"), P(part_no="WNG-001-SKU", kind="skin", name="Upper skin"), P(part_no="WNG-001-CPU", kind="spar_cap", name="cap"),
      P(part_no="WNG-001-F02", kind="foam_core", name="Foam core piece 2"), P(part_no="WNG-001-R01", kind="rib", name="Plywood rib 1")]


def test_labels_are_plain_words_not_codes():
    n = describe(PRINT)
    lab = {k: v.label for k, v in n.items()}
    assert lab["WNG-001-S01"] == "Wing segment 1" and lab["FUS-001-S01"] == "Fuselage segment 1"
    assert lab["WNG-001-SPAR"] == "Spar tube" and lab["WNG-001-PIN01"] == "Alignment pin 1"
    assert lab["WNG-001-QR01"] == "Quick-release pin, joint 1" and lab["WNG-001-QR00"] == "Root quick-release pin"
    assert lab["WNG-001-STR01"] == "Wing strobe" and lab["WNG-001-HCHSTR01"] == "Wing strobe: hatch cover"
    assert lab["WNG-001-STR01-RSC"] == "Wing strobe: hatch screws" and lab["WNG-001-STR01-SCR"] == "Wing strobe: mounting screws"
    assert lab["WNG-001-CS01"] == "Aileron" and lab["WNG-001-CS01-PIN"] == "Aileron: hinge pin" and lab["WNG-001-CS01-CAP"] == "Aileron: hinge pin snap cap" and lab["WNG-001-CS01-PRD"] == "Aileron: pushrod" and lab["WNG-001-CS01-PGT"] == "Aileron: pushrod guide tube"
    assert lab["FUS-001-ACC01"] == "Access hatch cover" and lab["FUS-001-ACC01-SCR"] == "Access hatch screws"
    assert not any("WNG-" in v or "-001" in v for v in lab.values())


def test_numbering_is_hierarchical_unique_and_follows_assembly_order():
    n = describe(PRINT)
    assert len({v.item for v in n.values()}) == len(PRINT)
    assert n["WNG-001-S01"].item == "1.1.1" and n["WNG-001-S02"].item == "1.1.2" and n["WNG-001-SPAR"].item == "1.1.3"
    assert n["FUS-001-S01"].item.startswith("2.") and n["WNG-001-S01"].assembly == "Wing" and n["FUS-001-S01"].assembly == "Fuselage"
    assert n["WNG-001-PIN01"].subgroup == "Joints and hardware" and n["WNG-001-STR01"].subgroup == "Wing strobe" and n["WNG-001-CS01-PIN"].subgroup == "Aileron"
    for v in n.values():
        assert v.item.startswith(v.sub_item + ".") and v.sub_item.startswith(v.asm_item + ".")


def test_composite_and_foam_names():
    n = describe(CF)
    lab = {k: v.label for k, v in n.items()}
    assert lab["WNG-001-R03F"] == "Rib 3, front half" and lab["WNG-001-R03A"] == "Rib 3, aft half" and lab["WNG-001-SKL"] == "Lower skin"
    assert lab["WNG-001-CPU"] == "Rear spar cap, upper" and lab["WNG-001-F02"] == "Foam core 2" and lab["WNG-001-R01"] == "Plywood rib 1"
    assert n["WNG-001-R03F"].item < n["WNG-001-R10F"].item or int(n["WNG-001-R03F"].item.split(".")[-1]) < int(n["WNG-001-R10F"].item.split(".")[-1])   # natural order: rib 3 before rib 10


def test_unknown_parts_fall_back_to_their_own_name():
    n = describe([P(part_no="XYZ-001-Q9", kind="other", name="Odd bracket")])
    assert n["XYZ-001-Q9"].label == "Odd bracket" and n["XYZ-001-Q9"].item == "1.1.1"


def test_handed_port_parts_are_named_and_numbered_after_their_starboard_twin():
    parts = PRINT + [P(part_no="WNG-001-S01-P", kind="print_segment", name="x"), P(part_no="WNG-001-CS01-P", kind="print_segment", name="x")]
    n = describe(parts, {"WNG-001-S01-P": "WNG-001-S01", "WNG-001-CS01-P": "WNG-001-CS01"})
    assert n["WNG-001-S01"].label == "Wing segment 1, starboard (right)" and n["WNG-001-S01-P"].label == "Wing segment 1, port (left)"
    assert n["WNG-001-CS01-P"].label == "Aileron, port (left)" and n["WNG-001-CS01-P"].subgroup == "Aileron"
    a, b = n["WNG-001-S01"].order, n["WNG-001-S01-P"].order
    assert a[:2] == b[:2] and b[2] == a[2] + 1                       # numbered right after the starboard twin, same sub-group
    assert len({v.item for v in n.values()}) == len(parts)
    assert describe(PRINT)["WNG-001-S01"].label == "Wing segment 1"   # without port parts nothing changes
