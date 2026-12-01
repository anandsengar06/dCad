"""Deterministic generator for the golden sample CAD set.

    python samples/generate.py [--out samples/cad]

Writes STEP/STL/OBJ/DXF/PNG/PDF files plus manifest.yaml that records, for each file, what the
ingest pipeline should conclude (ground truth is derived from the generation parameters, not
measured from the output). Output geometry is deterministic; STEP headers contain a timestamp,
so tests compare geometry (volume / bounding box), never bytes.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import cadquery as cq
import ezdxf
import trimesh
import yaml
from PIL import Image, ImageDraw

from dronecad.geometry.airfoil import fuselage_section, naca4, wing_panel

WING = dict(semispan_mm=600.0, root_chord_mm=220.0, tip_chord_mm=140.0, le_sweep_deg=8.0,
            dihedral_deg=3.0, tip_twist_deg=-2.0, root_airfoil="2412", tip_airfoil="2412")
HTAIL = dict(semispan_mm=250.0, root_chord_mm=120.0, tip_chord_mm=80.0, le_sweep_deg=10.0,
             dihedral_deg=0.0, tip_twist_deg=0.0, root_airfoil="0009", tip_airfoil="0009")
FUSE = dict(length_mm=300.0, w0=110.0, h0=130.0, w1=90.0, h1=100.0)
SKETCH_PX_PER_MM = 1.0


def step(shape, path: Path):
    cq.exporters.export(cq.Workplane(obj=shape), str(path), exportType="STEP")


def stl(shape, path: Path, tol=0.05):
    cq.exporters.export(cq.Workplane(obj=shape), str(path), exportType="STL", tolerance=tol, angularTolerance=0.1)


def info(shape) -> dict:
    bb = shape.BoundingBox()
    return {"volume_mm3": round(shape.Volume(), 1),
            "bbox_mm": [round(v, 2) for v in (bb.xmin, bb.xmax, bb.ymin, bb.ymax, bb.zmin, bb.zmax)]}


def component_servo() -> cq.Workplane:
    body = cq.Workplane("XY").box(23.0, 12.2, 22.5)
    ears = cq.Workplane("XY").box(32.0, 12.2, 2.5).translate((0, 0, 4.0))
    return body.union(ears)


def component_strobe() -> cq.Workplane:
    base = cq.Workplane("XY").box(30.0, 20.0, 6.0)
    dome = cq.Workplane("XY").sphere(7.0).translate((0, 0, 3.0)).intersect(
        cq.Workplane("XY").box(30, 20, 10).translate((0, 0, 2.0)))
    return base.union(dome)


def write_airfoil_dxf(path: Path, code="2412", chord=220.0):
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4                      # millimetres
    msp = doc.modelspace()
    pts = [(x * chord, z * chord) for x, z in naca4(code)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "AIRFOIL"})
    doc.layers.add("CHORD")
    msp.add_line((0, 0), (chord, 0), dxfattribs={"layer": "CHORD"})
    doc.saveas(path)


def write_planform_sketch(png: Path, pdf: Path):
    """Top-view planform sketch with a 100 mm scale bar; px/mm is recorded in the manifest."""
    w = WING
    s = SKETCH_PX_PER_MM
    sweep = w["semispan_mm"] * math.tan(math.radians(w["le_sweep_deg"]))
    pad = 60
    W, H = int((sweep + w["root_chord_mm"] + 2 * pad) * s) + 40, int((w["semispan_mm"] + 2 * pad) * s) + 80
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    ox, oy = pad * s, pad * s                         # image x = aft, image y = span (down)
    poly = [(0, 0), (w["root_chord_mm"], 0),
            (sweep + w["tip_chord_mm"], w["semispan_mm"]), (sweep, w["semispan_mm"])]
    d.polygon([(ox + x * s, oy + y * s) for x, y in poly], outline="black", width=3)
    d.line([(ox - 20, oy), (ox + w["root_chord_mm"] * s + 20, oy)], fill="gray", width=1)   # root centreline
    bx, by = ox, H - 40
    d.line([(bx, by), (bx + 100 * s, by)], fill="black", width=3)                             # 100 mm scale bar
    d.line([(bx, by - 6), (bx, by + 6)], fill="black", width=3)
    d.line([(bx + 100 * s, by - 6), (bx + 100 * s, by + 6)], fill="black", width=3)
    d.text((bx + 30 * s, by - 20), "100 mm", fill="black")
    img.save(png)
    img.save(pdf, resolution=72.0)


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"generator_version": 1, "frame": "X aft, Y starboard, Z up, mm", "files": {}}
    add = lambda name, **kw: manifest["files"].__setitem__(name, kw)           # noqa: E731

    wing = wing_panel(**WING)
    wing_truth = {
        "classification": "wing", "semispan_mm": WING["semispan_mm"],
        "root_chord_mm": WING["root_chord_mm"], "tip_chord_mm": WING["tip_chord_mm"],
        "taper_ratio": round(WING["tip_chord_mm"] / WING["root_chord_mm"], 4),
        "le_sweep_deg": WING["le_sweep_deg"], "dihedral_deg": WING["dihedral_deg"],
        "tip_twist_deg": WING["tip_twist_deg"], "root_airfoil": "NACA " + WING["root_airfoil"],
    }
    step(wing, out / "wing_rough.step")
    add("wing_rough.step", kind="step", expect="load_ok", is_solid=True, truth=wing_truth, **info(wing))

    stl(wing, out / "wing_rough.stl")
    add("wing_rough.stl", kind="stl", expect="load_ok_mesh", truth=wing_truth,
        note="Mesh input: best-effort reconstruction; volume matches the STEP within tessellation error.",
        volume_mm3=round(wing.Volume(), 1), bbox_mm=info(wing)["bbox_mm"])
    trimesh.load(out / "wing_rough.stl").export(out / "wing_rough.obj")
    add("wing_rough.obj", kind="obj", expect="load_ok_mesh", truth=wing_truth,
        volume_mm3=round(wing.Volume(), 1), bbox_mm=info(wing)["bbox_mm"])

    # Same wing, but span along +Z and chord along +Y (typical wrong-orientation export).
    mis = wing.rotate((0, 0, 0), (1, 0, 0), 90)
    step(mis, out / "wing_rough_misoriented.step")
    add("wing_rough_misoriented.step", kind="step", expect="load_ok_needs_reorientation", is_solid=True,
        truth=wing_truth, normalization="rotate +90 deg about X to reach aircraft axes", **info(mis))

    # Same wing authored in metres (scale error): ingest must detect/confirm units, never guess silently.
    small = wing.scale(0.001) if hasattr(wing, "scale") else wing
    step(small, out / "wing_rough_in_metres.step")
    add("wing_rough_in_metres.step", kind="step", expect="load_ok_needs_unit_confirmation", is_solid=True,
        truth=wing_truth, normalization="scale x1000 (file values are metres)", **info(small))

    htail = wing_panel(**HTAIL)
    step(htail, out / "htail_rough.step")
    add("htail_rough.step", kind="step", expect="load_ok", is_solid=True,
        truth={"classification": "horizontal_tail", "semispan_mm": HTAIL["semispan_mm"],
               "root_chord_mm": HTAIL["root_chord_mm"], "tip_chord_mm": HTAIL["tip_chord_mm"],
               "root_airfoil": "NACA 0009"}, **info(htail))

    fuse = fuselage_section(**FUSE)
    step(fuse, out / "fuselage_section_rough.step")
    add("fuselage_section_rough.step", kind="step", expect="load_ok", is_solid=True,
        truth={"classification": "fuselage", "length_mm": FUSE["length_mm"],
               "max_width_mm": FUSE["w0"], "max_height_mm": FUSE["h0"]}, **info(fuse))

    # Components
    servo, strobe = component_servo(), component_strobe()
    step(servo.val(), out / "servo_micro_9g.step")
    add("servo_micro_9g.step", kind="step", expect="load_ok", is_solid=True, truth={"classification": "component"},
        **info(servo.val()))
    step(strobe.val(), out / "strobe_light_led.step")
    add("strobe_light_led.step", kind="step", expect="load_ok", is_solid=True, truth={"classification": "component"},
        **info(strobe.val()))

    # 2D inputs
    write_airfoil_dxf(out / "airfoil_naca2412.dxf")
    add("airfoil_naca2412.dxf", kind="dxf", expect="load_ok_profile",
        truth={"airfoil": "NACA 2412", "chord_mm": 220.0, "units": "mm", "max_thickness_pct": 12.0})
    write_planform_sketch(out / "wing_planform_sketch.png", out / "wing_planform_sketch.pdf")
    for n in ("wing_planform_sketch.png", "wing_planform_sketch.pdf"):
        add(n, kind="sketch", expect="needs_user_confirmation", scale_px_per_mm=SKETCH_PX_PER_MM,
            scale_bar_mm=100.0, truth=wing_truth)

    # Deliberately bad inputs: the pipeline must FAIL LOUDLY with an actionable message.
    faces = wing.Faces()
    shell = cq.Shell.makeShell(faces[:-1])                         # one face missing -> open shell
    step(shell, out / "bad_open_shell.step")
    add("bad_open_shell.step", kind="step", expect="unrepairable_or_repair_reported", is_solid=False,
        note="Wing with one face removed; healing must either close it and report it, or reject.")
    (out / "bad_garbage.step").write_text("this is not a STEP file\n")
    add("bad_garbage.step", kind="step", expect="reject_unparseable",
        note="Message must say the file is not valid STEP and where parsing failed.")
    m = trimesh.load(out / "wing_rough.stl")
    holed = trimesh.Trimesh(vertices=m.vertices, faces=m.faces[:-40], process=False)
    holed.export(out / "bad_mesh_holes.stl")
    add("bad_mesh_holes.stl", kind="stl", expect="mesh_not_watertight_reported",
        note="40 triangles removed; must be reported as non-watertight, volume not trusted.")

    (out / "manifest.yaml").write_text(
        "# GENERATED by samples/generate.py - ground truth for ingest/classification tests\n"
        + yaml.safe_dump(manifest, sort_keys=True, default_flow_style=None))
    print(f"wrote {len(manifest['files'])} samples to {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "cad")
    main(ap.parse_args().out)
