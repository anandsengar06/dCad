"""Write the manufacturing package for a design: STEP/STL per part, oriented STL, 3MF plates, BOM, print sheet,
findings, manifest. The package is labelled DRAFT / UNRELEASED: release needs a human approval (Phase 5)."""
from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh

from dronecad import progress
from dronecad.generate.orientation import tessellate
from .threemf import write_3mf

DISCLAIMER = ("These results are RULE CHECKS against the configured rule set. They are not a structural analysis and not an "
              "airworthiness certification. Rule values marked PLACEHOLDER are examples, not approved engineering data.")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_bom_xlsx(path: Path, result, rs, meta: dict) -> None:
    """BOM workbook: BOM (with live total formulas), Fasteners (grouped by library id, with the assembly tool), Summary."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937")
    ws = wb.active
    ws.title = "BOM"
    cols = ["Part no", "Name", "Qty", "Type", "Material", "Material rule", "Process", "Mass each [g]", "Mass total [g]", "Mass basis"]
    ws.append(cols)
    for i, p in enumerate(result.parts, start=2):
        ws.append([p.part_no, p.name, p.qty, "purchased" if p.standard else p.process, p.material_id, p.material_rule_id, p.process,
                   None if p.mass_kg is None else round(p.mass_kg * 1000, 3), f"=C{i}*H{i}", p.mass_note])
    last = len(result.parts) + 1
    ws.append([])
    ws.append(["TOTAL (as modelled)", "", f"=SUM(C2:C{last})", "", "", "", "", "", f"=SUM(I2:I{last})", "Wings are modelled as one panel; see the Summary sheet."])
    for c in ws[1]:
        c.font, c.fill = head_font, head_fill
    for col, w in zip("ABCDEFGHIJ", (22, 38, 6, 11, 16, 15, 11, 14, 14, 70)):
        ws.column_dimensions[col].width = w
    for r in ws.iter_rows(min_row=2, min_col=8, max_col=9):
        for c in r:
            c.number_format = "0.00"
    ws.freeze_panes = "A2"

    # per aircraft: the port panel's parts added, handed parts with their own port part number (WI-HAND-001, generate/handed.py)
    from dronecad.generate.handed import AIRCRAFT_BOM_COLUMNS, aircraft_bom
    arows = aircraft_bom(result, rs, meta)
    with (path.parent / "bom_aircraft.csv").open("w", newline="", encoding="utf-8") as f:
        cw = csv.writer(f)
        cw.writerow(AIRCRAFT_BOM_COLUMNS)
        cw.writerows(arows)
    pa = wb.create_sheet("Per aircraft")
    pa.append(AIRCRAFT_BOM_COLUMNS)
    for r in arows:
        pa.append(r)
    for c in pa[1]:
        c.font, c.fill = head_font, head_fill
    pa.freeze_panes = "A2"

    fs = wb.create_sheet("Fasteners")
    fs.append(["Fastener id", "Standard", "Thread [mm]", "Length [mm]", "Qty", "Assembly tool", "Mass each [g]", "Rule"])
    grouped: dict[str, int] = {}
    for p in result.parts:
        for f in p.features:
            fid = f.params.get("fastener_id")
            if fid:
                grouped[fid] = grouped.get(fid, 0) + p.qty
    lib = {f.id: f for f in rs.joints.fastener_library}
    for fid in sorted(grouped):
        f = lib[fid]
        fs.append([fid, f.standard, f.thread_diameter_mm, f.length_mm, grouped[fid], f.tool, f.mass_g, f.rule_id])
    for c in fs[1]:
        c.font, c.fill = head_font, head_fill
    for col, w in zip("ABCDEFGH", (20, 16, 12, 12, 6, 34, 13, 12)):
        fs.column_dimensions[col].width = w

    # the generator's explicit joint list (generate/model.py joint_list): which parts it joined, how, sized by which rule, with what hardware
    from dronecad.generate.model import joint_list
    jrows = [[j["id"], j["joint_type"], j["part_a"], j["part_b"], j["rule_id"] or "", " ".join(j["hardware"]), j["method"] or "",
              json.dumps(j["params"], sort_keys=True)] for j in joint_list(result.parts)]
    jcols = ["joint_id", "joint_type", "part_a", "part_b", "sized_by_rule_id", "hardware", "method", "params"]
    with (path.parent / "joints.csv").open("w", newline="", encoding="utf-8") as f:
        cw = csv.writer(f)
        cw.writerow(jcols)
        cw.writerows(jrows)
    js = wb.create_sheet("Joints")
    js.append(jcols)
    for r in jrows:
        js.append(r)
    for c in js[1]:
        c.font, c.fill = head_font, head_fill
    js.freeze_panes = "A2"

    sm = wb.create_sheet("Summary")
    rows = [("Design", meta["design_label"]), ("State", "DRAFT - UNRELEASED (not approved)"), ("Rule set", meta["ruleset_id"]),
            ("Placeholder rule files", ", ".join(meta["placeholder_files"]) or "none"), ("Method", meta.get("method", "")),
            ("Printed mass [g]", round(result.summary["printed_mass_kg"] * 1000, 2)), ("Purchased mass [g]", round(result.summary["purchased_mass_kg"] * 1000, 2)),
            ("Findings PASS / WARN / FAIL", " / ".join(str(result.summary["findings"][k]) for k in ("PASS", "WARN", "FAIL"))), ("", ""), ("Disclaimer", DISCLAIMER)]
    for r in rows:
        sm.append(list(r))
    for r in sm.iter_rows(min_col=1, max_col=1):
        r[0].font = Font(bold=True)
    sm.column_dimensions["A"].width = 30
    sm.column_dimensions["B"].width = 110
    sm["B10"].alignment = Alignment(wrap_text=True)
    wb.save(path)


def write_package(out: Path, result, rs, R, meta: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for d in ("parts", "print", "plates"):
        (out / d).mkdir(exist_ok=True)
    by = {p.part_no: p for p in result.parts}
    meshes: dict[str, trimesh.Trimesh] = {}
    ph = progress.Phases({"parts": 5, "plates": 3, "docs": 13, "manifest": 3})   # measured on the demo wing (seconds)
    ph.next("parts", "Writing the part files")
    for p in progress.each(result.parts, "Writing the part files"):
        cq.exporters.export(cq.Workplane(obj=p.shape), str(out / "parts" / f"{p.part_no}.step"), exportType="STEP")
        m = tessellate(p.shape, 0.02)
        m.export(out / "parts" / f"{p.part_no}.stl")
        meshes[p.part_no] = m
        if p.orientation:
            o = m.copy()
            o.apply_transform(np.array(p.orientation["matrix"]))
            o.export(out / "print" / f"{p.part_no}__print.stl")
    comp = cq.Compound.makeCompound([p.shape for p in result.parts])
    cq.exporters.export(cq.Workplane(obj=comp), str(out / "assembly.step"), exportType="STEP")

    # --- 3MF plates (parts oriented and placed on the bed)
    ph.next("plates", "Writing the print plates and BOM")
    plate_of: dict[str, int] = {}
    for pl in result.plates:
        objs = []
        for pc in pl["placements"]:
            p = by[pc["part_no"]]
            o = meshes[pc["part_no"]].copy()
            o.apply_transform(np.array(p.orientation["matrix"]))
            o.apply_translation([pc["x"], pc["y"], 0.0])
            objs.append((pc["part_no"], np.asarray(o.vertices), np.asarray(o.faces)))
            plate_of[pc["part_no"]] = pl["index"]
        write_3mf(out / "plates" / f"plate_{pl['index']:02d}.3mf", objs, title=f"{meta['design_label']} plate {pl['index']}")

    # --- BOM
    with (out / "bom.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "name", "qty", "kind", "material", "material_rule_id", "process", "mass_each_g", "mass_total_g", "mass_basis"])
        tot = 0.0
        for p in result.parts:
            w.writerow([p.part_no, p.name, p.qty, p.kind, p.material_id, p.material_rule_id, p.process,
                        f"{p.mass_kg * 1000:.2f}", f"{p.mass_kg * p.qty * 1000:.2f}", p.mass_note])
            tot += p.mass_kg * p.qty
        w.writerow(["TOTAL (one panel)", "", "", "", "", "", "", "", f"{tot * 1000:.2f}", ""])

    write_bom_xlsx(out / "bom.xlsx", result, rs, meta)

    # --- print sheet
    printer, proc, mat = R.printer, R.proc, R.material
    rows = []
    for p in result.parts:
        if p.orientation:
            o = p.orientation
            rows.append({"part_no": p.part_no, "plate": plate_of.get(p.part_no, ""), "material": mat.id, "nozzle_mm": printer.nozzle_diameter_mm,
                         "layer_height_mm": proc.layer_height_mm, "wall_loops": proc.wall_line_count, "infill_pct": result.summary["infill_pct"],
                         "build_direction": o["build_direction"], "size_mm": "x".join(f"{v:.0f}" for v in o["size_mm"]),
                         "supports": ("yes (accepted, tree supports)" if o.get("supports_accepted") else "yes") if o["supports_needed"] else "no", "est_mass_g": round(p.mass_kg * 1000, 1), "orientation_notes": o["reason"]})
    with (out / "print_sheet.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["part_no"])
        w.writeheader(); w.writerows(rows)
    md = [f"# Print sheet - {meta['design_label']}", "", f"Printer: **{printer.vendor} {printer.model}** ({printer.id}), nozzle {printer.nozzle_diameter_mm:g} mm {printer.nozzle_material}",
          f"Material: **{mat.id}**  |  Rule set: `{meta['ruleset_id']}`  |  State: **DRAFT / UNRELEASED**", "",
          "Open each `plates/plate_NN.3mf` in Bambu Studio (or OrcaSlicer), choose your filament and printer presets, and slice. "
          "Parts are already oriented and laid out; the infill/support values below are guidance and estimates.", ""]
    for r in rows:
        md += [f"## {r['part_no']} (plate {r['plate']})", f"- {r['size_mm']} mm, {r['build_direction']}, supports: {r['supports']}",
               f"- layer {r['layer_height_mm']} mm, {r['wall_loops']} wall loops, infill {r['infill_pct']}%, ~{r['est_mass_g']} g", f"- {r['orientation_notes']}", ""]
    md += ["## Purchased parts", ""] + [f"- {p.part_no}: {p.name} x{p.qty}" for p in result.parts if p.standard] + ["", DISCLAIMER]
    (out / "print_sheet.md").write_text("\n".join(md), encoding="utf-8")

    with (out / "findings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["status", "check", "rule_id", "rule_version", "part_no", "location_mm", "message", "suggested_fix"])
        for x in result.findings:
            w.writerow([x.status, x.check, x.rule_id or "", x.rule_version or "", x.part_no or "", x.location_mm or "", x.message, x.suggested_fix])
    (out / "README.txt").write_text(
        f"{meta['design_label']}\nSTATE: DRAFT - UNRELEASED (not approved)\nRule set: {meta['ruleset_id']}  (placeholder files: {meta['placeholder_files']})\n"
        f"Generated by DroneCAD; deterministic for this rule set and these inputs.\n\n{DISCLAIMER}\n\n"
        "parts/    per-part STEP and STL (aircraft frame, mm)\nprint/    per-part STL in print orientation\nplates/   3MF per plate for Bambu Studio / OrcaSlicer\n"
        "assembly.step  all parts in assembled position\nbom.csv, print_sheet.csv/.md, findings.csv\n", encoding="utf-8")
    from .documents import write_documents
    ph.next("docs", "Writing the drawings and documents")
    write_documents(out, result, rs, meta, DISCLAIMER)
    ph.next("manifest", "Checksums of the package files")
    manifest = {"design": meta, "files": _hashes(out)}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    ph.done()
    return manifest


def _hashes(out: Path, skip: tuple = ()) -> dict:
    """SHA-256 of every file in the package (relative POSIX path -> hash), counted as progress."""
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.name not in skip]
    return {p.relative_to(out).as_posix(): _sha(p) for p in progress.each(files, "Checksums of the package files")}


def zip_package(src: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(src).as_posix())


def write_composite_package(out: Path, result, rs, meta: dict) -> dict:
    """Composite package: STEP/STL per part, assembly, BOM (CSV + XLSX), ply schedule, mould split lines, findings."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "parts").mkdir(exist_ok=True)
    for p in result.parts:
        cq.exporters.export(cq.Workplane(obj=p.shape), str(out / "parts" / f"{p.part_no}.step"), exportType="STEP")
        tessellate(p.shape, 0.02).export(out / "parts" / f"{p.part_no}.stl")
    cq.exporters.export(cq.Workplane(obj=cq.Compound.makeCompound([p.shape for p in result.parts])), str(out / "assembly.step"), exportType="STEP")
    with (out / "bom.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "name", "qty", "kind", "material", "material_rule_id", "process", "mass_each_g", "mass_total_g", "mass_basis"])
        tot = 0.0
        for p in result.parts:
            w.writerow([p.part_no, p.name, p.qty, p.kind, p.material_id, p.material_rule_id, p.process, f"{p.mass_kg * 1000:.2f}", f"{p.mass_kg * p.qty * 1000:.2f}", p.mass_note])
            tot += p.mass_kg * p.qty
        w.writerow(["TOTAL (one panel)", "", "", "", "", "", "", "", f"{tot * 1000:.2f}", ""])
    write_bom_xlsx(out / "bom.xlsx", result, rs, meta)
    with (out / "ply_schedule.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "ply_no", "material", "angle_deg", "ply_thickness_mm", "area_mm2_per_ply", "material_rule", "process_rule", "note"])
        for e in result.summary["layup"]:
            for i, ang in enumerate(e["angles_deg"], 1):
                w.writerow([e["part_no"], i, e["material"], ang, e["ply_thickness_mm"], e["area_mm2_per_ply"], e["material_rule_id"], e["process_rule_id"],
                            "0 deg = along the span (+Y); ply 1 is against the mould" if i == 1 else ""])
    with (out / "mould_split.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["y_mm", "le_x_mm", "le_z_mm", "te_x_mm", "te_z_mm", "pull_upper", "pull_lower"])
        for s_ in result.summary["mould_split"]:
            w.writerow([s_["y_mm"], *s_["le_xz_mm"], *s_["te_xz_mm"], "+Z", "-Z"])
    with (out / "findings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["status", "check", "rule_id", "rule_version", "part_no", "location_mm", "message", "suggested_fix"])
        for x in result.findings:
            w.writerow([x.status, x.check, x.rule_id or "", x.rule_version or "", x.part_no or "", x.location_mm or "", x.message, x.suggested_fix])
    (out / "README.txt").write_text(
        f"{meta['design_label']}\nSTATE: DRAFT - UNRELEASED (not approved)\nRule set: {meta['ruleset_id']}  (placeholder files: {meta['placeholder_files']})\n"
        f"Method: {meta.get('method', 'composite')}. Skins are split at the chord line (upper mould pulls +Z, lower -Z).\n\n{DISCLAIMER}\n\n"
        "parts/ STEP+STL per part, assembly.step, bom.csv/.xlsx, ply_schedule.csv (0 deg = along the span), mould_split.csv, findings.csv\n", encoding="utf-8")
    from .documents import write_documents
    write_documents(out, result, rs, meta, DISCLAIMER)
    manifest = {"design": meta, "files": _hashes(out)}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest


def write_foam_package(out: Path, result, rs, meta: dict) -> dict:
    """Foam+plastic package: everything in the composite package plus hot-wire paths (CSV/G-code/JSON) and laser DXF flat patterns."""
    from .dxf import write_flat_pattern, write_laser_sheet
    from .hotwire import write_hotwire
    write_composite_package(out, result, rs, meta)
    (out / "hotwire").mkdir(exist_ok=True)
    (out / "laser").mkdir(exist_ok=True)
    for h in result.extra["hotwire"]:
        write_hotwire(out / "hotwire", h, meta)
    sizes = {}
    for fp in result.extra["flat_patterns"]:
        sizes[fp["part_no"]] = write_flat_pattern(out / "laser" / f"{fp['part_no']}.dxf", fp)
    sheet = write_laser_sheet(out / "laser" / "laser_sheet.dxf", result.extra["flat_patterns"])
    (out / "laser" / "laser_sheet.json").write_text(json.dumps({"sizes_mm": sizes, **sheet}, indent=1, sort_keys=True), encoding="utf-8")
    with (out / "README.txt").open("a", encoding="utf-8") as f:
        f.write("hotwire/ kerf-compensated paths per foam piece (.csv points, .gcode template, .json metadata)\nlaser/ DXF per rib (CUT/ENGRAVE/REF layers) and laser_sheet.dxf (shelf-packed, not nested)\n")
    manifest = {"design": meta, "files": _hashes(out, ("manifest.json",))}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest
