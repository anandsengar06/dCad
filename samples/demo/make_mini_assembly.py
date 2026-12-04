"""Builds samples/demo/mini_uav_assembly.step from the sample parts in samples/cad (run from the repo root; needs cadquery).
Illustrative sample geometry only: a fuselage section, wing, tail, two servos, a strobe and a few ribs / pins / tubes / plates."""
import cadquery as cq
S = "samples/cad/"
imp = lambda f: cq.importers.importStep(S + f).val()
asm = cq.Assembly(name="demo")
asm.add(imp("fuselage_section_rough.step"), name="Fuselage section")
asm.add(imp("wing_rough.step"), name="Wing", loc=cq.Location(cq.Vector(100, 0, 0)))
asm.add(imp("htail_rough.step"), name="H tail", loc=cq.Location(cq.Vector(380, 0, 20)))
asm.add(imp("servo_micro_9g.step"), name="Servo L", loc=cq.Location(cq.Vector(150, -60, -30)))
asm.add(imp("servo_micro_9g.step"), name="Servo R", loc=cq.Location(cq.Vector(150, 60, -30)))
asm.add(imp("strobe_light_led.step"), name="Strobe", loc=cq.Location(cq.Vector(60, 0, 70)))
for i in range(8):
    y = -280 + i * 80
    asm.add(cq.Workplane("XY").box(3, 60 - abs(y) / 12, 8).translate((130 + abs(y) / 20, y, 5)).val(), name=f"Rib {i + 1}")
for i in range(4):
    asm.add(cq.Workplane("XZ").circle(2.5).extrude(12).translate((100, -240 + i * 160, -10)).val(), name=f"Pin {i + 1}")
for i in range(3):
    asm.add(cq.Workplane("YZ").circle(4 + i * 0.3).extrude(25).translate((300 + i * 8, 0, -10)).val(), name=f"Tube {i + 1}")
for i in range(3):
    asm.add(cq.Workplane("XY").box(10, 10, 2 + i).translate((20 + i * 25, 0, -40)).val(), name=f"Plate {i + 1}")
asm.save("samples/demo/mini_uav_assembly.step")
print(len(asm.children), "bodies")
