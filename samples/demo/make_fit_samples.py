"""Builds the two ROUGH sample parts that, unlike samples/cad, are thick enough for the real generators to accept a servo pocket
(wing) and a printed spar (tail): samples/demo/wing_servo_rough.step and samples/demo/htail_thick_rough.step.
Run from the repo root (needs cadquery). Illustrative sample geometry only: nothing here is a design recommendation.
Same helper as samples/generate.py (dronecad.geometry.airfoil.wing_panel); the numbers are deterministic."""
from pathlib import Path

import cadquery as cq

from dronecad.geometry.airfoil import wing_panel

OUT = Path(__file__).resolve().parent
WING = dict(semispan_mm=600.0, root_chord_mm=320.0, tip_chord_mm=250.0, le_sweep_deg=6.0, dihedral_deg=3.0, tip_twist_deg=-1.0,
            root_airfoil="2418", tip_airfoil="2418")
HTAIL = dict(semispan_mm=250.0, root_chord_mm=200.0, tip_chord_mm=140.0, le_sweep_deg=8.0, dihedral_deg=0.0, tip_twist_deg=0.0,
             root_airfoil="0012", tip_airfoil="0012")

if __name__ == "__main__":
    for name, p in (("wing_servo_rough.step", WING), ("htail_thick_rough.step", HTAIL)):
        shape = wing_panel(**p)
        cq.exporters.export(cq.Workplane(obj=shape), str(OUT / name), exportType="STEP")
        bb = shape.BoundingBox()
        print(name, round(shape.Volume(), 1), [round(v, 1) for v in (bb.xmin, bb.xmax, bb.ymin, bb.ymax, bb.zmin, bb.zmax)])
