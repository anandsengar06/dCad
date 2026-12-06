"""Builds samples/demo/skip_assembly_8.step: an 8-body assembly of eight DIFFERENT bodies (no duplicate shapes), used by frontend/e2e/skip.cjs.
Run from the repo root; needs cadquery:  python samples/demo/make_skip_assembly.py
Illustrative sample geometry only (fuselage section, wing, tail, servo, strobe, a rib, a pin and a plate)."""
import cadquery as cq
S = "samples/cad/"
imp = lambda f: cq.importers.importStep(S + f).val()
asm = cq.Assembly(name="skip8")
asm.add(imp("fuselage_section_rough.step"), name="Fuselage section")
asm.add(imp("wing_rough.step"), name="Wing", loc=cq.Location(cq.Vector(100, 0, 0)))
asm.add(imp("htail_rough.step"), name="H tail", loc=cq.Location(cq.Vector(380, 0, 20)))
asm.add(imp("servo_micro_9g.step"), name="Servo", loc=cq.Location(cq.Vector(150, 60, -30)))
asm.add(imp("strobe_light_led.step"), name="Strobe", loc=cq.Location(cq.Vector(60, 0, 70)))
asm.add(cq.Workplane("XY").box(3, 52, 8).translate((135, -120, 5)).val(), name="Rib")
asm.add(cq.Workplane("XZ").circle(2.5).extrude(12).translate((100, -240, -10)).val(), name="Pin")
asm.add(cq.Workplane("XY").box(10, 10, 3).translate((45, 0, -40)).val(), name="Plate")
asm.save("samples/demo/skip_assembly_8.step")
print(len(asm.children), "bodies")
