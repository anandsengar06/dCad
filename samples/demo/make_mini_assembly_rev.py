"""Revisions of the demo mini UAV assembly for 'remember decisions across revisions' (docs/REMEMBER_DECISIONS.md). Nothing is committed:
tests and frontend/e2e/remember.cjs write the files at run time.

    python samples/demo/make_mini_assembly_rev.py <out.step> [a|b|inch]       (run from the repo root; needs cadquery)

a     the same bodies as make_mini_assembly.py (revision A)
b     revision B: rib 3 is thicker (same name, changed geometry), plate 3 is gone (removed), tube 1 is renamed 'Tube A' (new; the
      old name is listed as removed), and a new 'Bracket 1' body is added. Every other body is unchanged.
inch  revision A drawn 25.4 times larger (a file exported in inches but read as millimetres): the units are asked again.
"""
import sys
from pathlib import Path

import cadquery as cq

ROOT = Path(__file__).resolve().parents[2]
S = ROOT / "samples" / "cad"


def build(out: str, variant: str = "a") -> int:
    k = 25.4 if variant == "inch" else 1.0
    imp = lambda f: cq.importers.importStep(str(S / f)).val()
    sc = lambda sh: sh.scale(k) if k != 1.0 else sh
    asm = cq.Assembly(name="demo")

    def add(shape, name, loc=(0, 0, 0)):
        asm.add(sc(shape.translate(cq.Vector(*loc))), name=name)

    add(imp("fuselage_section_rough.step"), "Fuselage section")
    add(imp("wing_rough.step"), "Wing", (100, 0, 0))
    add(imp("htail_rough.step"), "H tail", (380, 0, 20))
    add(imp("servo_micro_9g.step"), "Servo L", (150, -60, -30))
    add(imp("servo_micro_9g.step"), "Servo R", (150, 60, -30))
    add(imp("strobe_light_led.step"), "Strobe", (60, 0, 70))
    for i in range(8):
        y = -280 + i * 80
        w = 5 if (variant == "b" and i == 2) else 3                  # revision B: rib 3 is thicker
        add(cq.Workplane("XY").box(w, 60 - abs(y) / 12, 8).translate((130 + abs(y) / 20, y, 5)).val(), f"Rib {i + 1}")
    for i in range(4):
        add(cq.Workplane("XZ").circle(2.5).extrude(12).translate((100, -240 + i * 160, -10)).val(), f"Pin {i + 1}")
    for i in range(3):
        name = "Tube A" if (variant == "b" and i == 0) else f"Tube {i + 1}"     # revision B: tube 1 renamed
        add(cq.Workplane("YZ").circle(4 + i * 0.3).extrude(25).translate((300 + i * 8, 0, -10)).val(), name)
    for i in range(3):
        if variant == "b" and i == 2:                                   # revision B: plate 3 removed
            continue
        add(cq.Workplane("XY").box(10, 10, 2 + i).translate((20 + i * 25, 0, -40)).val(), f"Plate {i + 1}")
    if variant == "b":                                                  # revision B: a new bracket
        add(cq.Workplane("XY").box(14, 8, 6).translate((200, 0, -35)).val(), "Bracket 1")
    asm.save(out)
    return len(asm.children)


if __name__ == "__main__":
    n = build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "a")
    print(n, "bodies")
