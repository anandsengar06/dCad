"""Native CAD formats DroneCAD cannot read, with the exact export steps for each source program.

These formats are closed and need the vendor's own kernel or a commercial converter SDK; guessing at their contents would risk
silently wrong geometry, so DroneCAD refuses them with an actionable message and asks for a neutral exchange file (STEP) instead.
"""
from __future__ import annotations

_STEP = "Save as STEP (.step), AP214 or AP242"

NATIVE: dict[str, tuple[str, str]] = {
    ".sldprt": ("SolidWorks part", "In SolidWorks: File > Save As, set 'Save as type' to 'STEP AP214 (*.step)', then Save."),
    ".sldasm": ("SolidWorks assembly", "In SolidWorks: File > Save As, set 'Save as type' to 'STEP AP214 (*.step)'. Under Options choose 'Export as: Solid/surface geometry' and, to get one file per part, upload each part separately."),
    ".slddrw": ("SolidWorks drawing", "A drawing holds 2D views, not the 3D model. Export the part as STEP, or export the drawing view as DXF (File > Save As > DXF) for a sketch input."),
    ".prt": ("NX / Creo / SolidEdge part", "Export from your CAD program: " + _STEP + " (NX: File > Export > STEP214; Creo: File > Save a Copy > STEP)."),
    ".asm": ("Creo / SolidEdge assembly", "Export from your CAD program: " + _STEP + "."),
    ".ipt": ("Autodesk Inventor part", "In Inventor: File > Save As > Save Copy As, type 'STEP Files (*.stp, *.ste, *.step)'."),
    ".iam": ("Autodesk Inventor assembly", "In Inventor: File > Save As > Save Copy As, type 'STEP Files'."),
    ".catpart": ("CATIA part", "In CATIA: File > Save As, type 'stp'."),
    ".catproduct": ("CATIA assembly", "In CATIA: File > Save As, type 'stp'."),
    ".f3d": ("Fusion 360 design", "In Fusion: File > Export, type 'STEP File (*.step)'."),
    ".3dm": ("Rhino model", "In Rhino: File > Save As, type 'STEP (*.stp; *.step)'."),
    ".x_t": ("Parasolid text", "Open it in the CAD program that made it and save as STEP (.step) or STL (.stl)."),
    ".x_b": ("Parasolid binary", "Open it in the CAD program that made it and save as STEP (.step) or STL (.stl)."),
    ".sat": ("ACIS", "Open it in the CAD program that made it and save as STEP (.step) or STL (.stl)."),
    ".dwg": ("AutoCAD drawing", "Save as DXF (SAVEAS > DXF) for a 2D sketch input, or export the 3D solid as STEP."),
}


def native_format_message(ext: str) -> str | None:
    """Actionable text for a known closed CAD format, or None for any other extension."""
    hit = NATIVE.get(ext.lower())
    if not hit:
        return None
    kind, how = hit
    return (f"{kind} files ('{ext.lower()}') are a closed format that DroneCAD cannot read directly. {how} "
            "Then upload the exported file; the geometry, units and the part are checked the same way as any STEP upload. "
            "Your original file is not touched.")
