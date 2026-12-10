/** Help text for native CAD formats DroneCAD cannot read (shared by the Simple home page and the Advanced dashboard). */
const NATIVE_CAD: Record<string, string> = {
  ".sldprt": "SolidWorks part files (.sldprt) are a closed format DroneCAD cannot read directly. In SolidWorks: File > Save As, set 'Save as type' to 'STEP AP214 (*.step)', then upload that file.",
  ".sldasm": "SolidWorks assembly files (.sldasm) cannot be read directly. In SolidWorks: File > Save As > 'STEP AP214 (*.step)'; for best results upload each part as its own STEP file.",
  ".slddrw": "SolidWorks drawings (.slddrw) hold 2D views. Export the part as STEP, or save the drawing as DXF for a sketch input.",
  ".ipt": "Inventor files cannot be read directly. File > Save As > Save Copy As > STEP, then upload that file.",
  ".iam": "Inventor files cannot be read directly. File > Save As > Save Copy As > STEP, then upload that file.",
  ".catpart": "CATIA files cannot be read directly. File > Save As > stp, then upload that file.",
  ".catproduct": "CATIA files cannot be read directly. File > Save As > stp, then upload that file.",
  ".f3d": "Fusion 360 files cannot be read directly. File > Export > STEP, then upload that file.",
  ".prt": "NX / Creo part files cannot be read directly. Export as STEP from your CAD program, then upload that file.",
  ".3dm": "Rhino files cannot be read directly. File > Save As > STEP, then upload that file.",
  ".x_t": "Parasolid files cannot be read directly. Save as STEP or STL from the CAD program that made it.",
  ".x_b": "Parasolid files cannot be read directly. Save as STEP or STL from the CAD program that made it.",
  ".sat": "ACIS files cannot be read directly. Save as STEP or STL from the CAD program that made it.",
};
export function nativeFormatHelp(filename: string): string {
  const ext = filename.toLowerCase().match(/\.[^.]+$/)?.[0] ?? "";
  return NATIVE_CAD[ext] ?? "";
}
