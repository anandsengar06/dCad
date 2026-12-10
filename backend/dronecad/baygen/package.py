"""Write a generated bay set to disk: STEP / STL per part, print-orientation STL, 3MF plates (aircraft parts and fit-check parts separately), BOM with Make / Buy rows,
print sheet, findings, fit-check checklist, cut-out template SVG, manifest with sha256. Everything is labelled UNRELEASED: no release path exists for bay sets."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import cadquery as cq
import numpy as np

from dronecad.export.threemf import write_3mf

from . import DISCLAIMER
from .generate import SetResult

STATE_LABEL = "DRAFT / UNRELEASED (not approved; nothing here is flight-ready)"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_set(out: Path, sr: SetResult, meta: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for d in ("parts", "print", "plates"):
        (out / d).mkdir(exist_ok=True)
    by = {p.part_no: p for p in sr.parts}
    meshes = sr.extras["meshes"]
    part_hashes: dict[str, str] = {}
    for p in sr.parts:
        cq.exporters.export(cq.Workplane(obj=p.shape), str(out / "parts" / f"{p.part_no}.step"), exportType="STEP")
        m = meshes[p.part_no]
        m.export(out / "parts" / f"{p.part_no}.stl")
        part_hashes[p.part_no] = _sha(out / "parts" / f"{p.part_no}.stl")
        o = m.copy()
        o.apply_transform(np.array(p.orientation["matrix"]))
        o.export(out / "print" / f"{p.part_no}__print.stl")
    plate_of: dict[str, str] = {}
    for scope, plates in (("plate", sr.plates), ("fitcheck_plate", sr.fit_plates)):
        for pl in plates:
            objs = []
            for pc in pl["placements"]:
                m = meshes[pc["part_no"]].copy()
                m.apply_transform(np.array(by[pc["part_no"]].orientation["matrix"]))
                m.apply_translation([pc["x"], pc["y"], 0.0])
                objs.append((pc["part_no"], np.asarray(m.vertices), np.asarray(m.faces)))
                plate_of[pc["part_no"]] = f"{scope}_{pl['index']:02d}"
            write_3mf(out / "plates" / f"{scope}_{pl['index']:02d}.3mf", objs, title=f"{meta['label']} {scope} {pl['index']}")
    with (out / "bom.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "name", "qty", "make_buy", "kind", "material", "process", "mass_each_g", "mass_total_g", "in_aircraft", "rule_id", "mass_basis"])
        tot = 0.0
        for r in sr.bom:
            each = r["mass_each_g"]
            inair = r.get("in_aircraft", True)
            w.writerow([r["part_no"], r["name"], r["qty"], r["make_buy"], r["kind"], r["material"], r["process"], "" if each is None else each,
                        "" if each is None else round(each * r["qty"], 2), "yes" if inair else "no (fit-check tool)", r.get("rule_id", ""), r.get("mass_basis", "") if each is not None else (r.get("mass_basis", "") + " MASS UNKNOWN")])
            if each is not None and inair and r["make_buy"] == "Make":
                tot += each * r["qty"]
        w.writerow(["TOTAL printed parts fitted to the aircraft", "", "", "", "", "", "", "", round(tot, 2), "", "", "hardware with unknown mass is not included"])
    rows = []
    printer_id, material_id = meta["printer_id"], meta["material_id"]
    for p in sr.parts:
        o = p.orientation
        rows.append({"part_no": p.part_no, "plate": plate_of.get(p.part_no, ""), "material": material_id, "printer": printer_id, "build_direction": o["build_direction"],
                     "size_mm": "x".join(f"{v:.0f}" for v in o["size_mm"]), "supports": "yes" if o["supports_needed"] else "no", "est_mass_g": round(p.mass_kg * 1000, 1), "orientation_notes": o["reason"]})
    with (out / "print_sheet.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    md = [f"# Print sheet - {meta['label']}", "", f"Printer {printer_id}, material {material_id}, rule set `{meta['ruleset_id']}`, state **{STATE_LABEL}**.", "",
          "Aircraft parts are in `plates/plate_NN.3mf`; the fit-check parts (print these FIRST, reduced infill) are in `plates/fitcheck_plate_NN.3mf`. Slice with your own printer profile; sizes and masses are estimates.", ""]
    for r in rows:
        md += [f"## {r['part_no']} ({r['plate'] or 'no plate: does not fit the bed'})", f"- {r['size_mm']} mm, {r['build_direction']}, supports: {r['supports']}, about {r['est_mass_g']} g", f"- {r['orientation_notes']}", ""]
    te = (sr.summary["info"].get("fitcheck") or {}).get("time_estimate")
    if te:
        md += ["## Fit-check print time (estimate)", f"- about {te['hours']} h in total. {te['basis']} ({te['rule_id']}).", ""]
    md += [DISCLAIMER]
    (out / "print_sheet.md").write_text("\n".join(md), encoding="utf-8")
    with (out / "findings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["status", "check", "rule_id", "rule_version", "part_no", "message", "suggested_fix"])
        for x in sr.findings:
            w.writerow([x.status, x.check, x.rule_id or "", x.rule_version or "", x.part_no or "", x.message, x.suggested_fix])
        for fl in sr.extras["flags"]:
            w.writerow([fl["status"], f"flag.{fl['topic']}", fl["rule_id"], fl["rule_version"], "", fl["text"], f"Sign-off role: {fl['required_signoff_role']}"])
    if sr.fit_items:
        cl = [f"# Fit-check checklist - {meta['label']}", "", "Print the fit-check parts, then verify each item with the REAL battery / payload / connector and record PASS, FAIL or a WAIVER (approver) on the Fit-check page. "
              "A PASSED record is what the later EPP step will require.", ""]
        for it in sr.fit_items:
            cl += [f"- [ ] **{it['id']}**{' (mandatory)' if it['mandatory'] else ''}: {it['label']}. {it['how']}" + ("" if it["testable"] else f" NOT TESTABLE: {it['blocked_reason']}")]
        cl += ["", "Gauges:"] + [f"- {g['part_no']}: {g['label']} (outline {g['outline_mm'][0]} x {g['outline_mm'][1]} mm, height {g['height_mm']} mm)" for g in (sr.summary["info"]["fitcheck"] or {}).get("gauges", [])]
        cl += ["", DISCLAIMER]
        (out / "fitcheck_checklist.md").write_text("\n".join(cl), encoding="utf-8")
    if sr.extras.get("canopy_svg"):
        (out / "cutout_template.svg").write_text(sr.extras["canopy_svg"], encoding="utf-8")
    (out / "README.txt").write_text(f"{meta['label']}\nSTATE: {STATE_LABEL}\nRule set: {meta['ruleset_id']}  (placeholder files: {meta['placeholder_files']})\nInput hash: {meta['input_hash']}\n\n{DISCLAIMER}\n\n"
                                    "parts/ STEP + STL per part (aircraft frame, mm)   print/ STL in print orientation   plates/ 3MF plates\nbom.csv (Make / Buy), print_sheet.csv/.md, findings.csv, fitcheck_checklist.md, cutout_template.svg (when a canopy was generated)\n", encoding="utf-8")
    manifest = {"set": meta, "files": {p.relative_to(out).as_posix(): _sha(p) for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json"}, "part_hashes": part_hashes}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest
