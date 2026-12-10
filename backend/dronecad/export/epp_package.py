"""Manufacturing package for an EPP moulded design: STEP/STL per part, assembly STEP, BOM (CSV + XLSX) with make/buy, process family
and DFM process, the moulding summary per EPP part, the parting stations, findings, the shared documents (nomenclature, views,
design document with an 'EPP moulded' section, assembly notes) and a manifest with sha256 of every file. DRAFT / UNRELEASED."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import cadquery as cq

from dronecad.generate.orientation import tessellate

from .package import DISCLAIMER, _sha, write_bom_xlsx

EPP_NOTE = ("EPP moulded design: rule checks only. Not a structural analysis, not a mould / steam-chest tool design and not an airworthiness "
            "certification. Bead fusion quality, steam-chest design, cooling and real tooling are not modelled.")


def epp_section(result, rs) -> list[str]:
    """'EPP moulded' section of the design document (also used by the API for display)."""
    s = result.summary
    by = {p.part_no: p for p in result.parts}
    md = ["## 7. EPP moulded (technique epp_moulded)", "", f"> {EPP_NOTE}", "",
          f"- Parting: {s['parting']['kind'].replace('_', ' ')} ({s['parting']['rule_id']}); shells {', '.join(s['shells'])}."]
    sp = s.get("spar")
    if sp:
        md.append(f"- Spar: {sp['tube_diameter_mm']:g} mm tube ({sp['tube_rule']}) in a {sp['channel_diameter_mm']:g} mm channel "
                  f"({sp['radial_clearance_mm']:g} mm radial clearance, {sp['rule_id']}); channel closed at y={sp['channel_end_y_mm']:g} mm, "
                  f"tube {sp['tube_length_mm']:g} mm long, retention {sp['retention']}.")
    for c in s.get("components") or []:
        md.append(f"- Push-fit pocket for '{c['label']}' ({c['component_id']}): fit {c['fit_allowance_mm']:g} mm per side, cover {c['cover']} ({c['retention']}).")
    for c in s.get("control_surfaces") or []:
        md.append(f"- Control surface '{c['name']}' ({c['part_no']}): {c['hinge_type']} hinge, gap {c['gap_mm']:g} mm.")
    md += ["", "### Moulding checks per EPP part", "", "| Part | Pull | Min draft (deg) | Draft below rule (mm2) | Undercut (mm2) | Fill guns | PASS / WARN / FAIL |",
           "|---|---|---|---|---|---|---|"]
    for no, m in sorted((s.get("moulding") or {}).items()):
        f = m["findings"]
        md.append(f"| {no} | {m['pull']} | {m['min_draft_deg']} | {m['deficient_area_mm2']} | {m['undercut_area_mm2']} | {m['fill_guns']} | "
                  f"{f['PASS']} / {f['WARN']} / {f['FAIL']} |")
        dc = m.get("draft_correction")
        if dc:
            md.append(f"|  | draft correction: {dc.get('status', 'derived')} {dc.get('code') or ''} (derived copy only, design unchanged) | | | | | |")
    md += ["", "### Bill of materials by process family", "", "| Part | Make / buy | Process family | DFM process | Mass each (g) |", "|---|---|---|---|---|"]
    for b in s.get("bom") or []:
        p = by[b["part_no"]]
        md.append(f"| {b['part_no']} | {b['make_buy']} | {b['process_family']} | {b['dfm_process'] or '-'} | {p.mass_kg * 1000:.2f} |")
    md.append("")
    return md


def write_epp_package(out: Path, result, rs, meta: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    (out / "parts").mkdir(exist_ok=True)
    for p in result.parts:
        cq.exporters.export(cq.Workplane(obj=p.shape), str(out / "parts" / f"{p.part_no}.step"), exportType="STEP")
        tessellate(p.shape, 0.02).export(out / "parts" / f"{p.part_no}.stl")
    cq.exporters.export(cq.Workplane(obj=cq.Compound.makeCompound([p.shape for p in result.parts])), str(out / "assembly.step"), exportType="STEP")
    bom = {b["part_no"]: b for b in result.summary.get("bom") or []}
    with (out / "bom.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "name", "qty", "kind", "material", "material_rule_id", "process", "make_buy", "process_family", "dfm_process",
                    "mass_each_g", "mass_total_g", "mass_basis"])
        tot = 0.0
        for p in result.parts:
            b = bom.get(p.part_no, {})
            w.writerow([p.part_no, p.name, p.qty, p.kind, p.material_id, p.material_rule_id, p.process, b.get("make_buy", ""), b.get("process_family", ""),
                        b.get("dfm_process") or "", f"{p.mass_kg * 1000:.2f}", f"{p.mass_kg * p.qty * 1000:.2f}", p.mass_note])
            tot += p.mass_kg * p.qty
        w.writerow(["TOTAL (one panel)" if result.summary.get("mirror_factor", 2) == 2 else "TOTAL", "", "", "", "", "", "", "", "", "", "", f"{tot * 1000:.2f}", ""])
    write_bom_xlsx(out / "bom.xlsx", result, rs, meta)
    with (out / "epp_moulding.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "pull", "parting_planar", "parting_length_mm", "min_draft_deg", "required_draft_deg", "draft_rule", "deficient_area_mm2",
                    "undercut_area_mm2", "fill_guns", "pass", "warn", "fail", "draft_correction"])
        for no, m in sorted((result.summary.get("moulding") or {}).items()):
            w.writerow([no, m["pull"], m["parting_planar"], m["parting_length_mm"], m["min_draft_deg"], m["required_draft_deg"], m["draft_rule"],
                        m["deficient_area_mm2"], m["undercut_area_mm2"], m["fill_guns"], m["findings"]["PASS"], m["findings"]["WARN"], m["findings"]["FAIL"],
                        (m.get("draft_correction") or {}).get("status", "")])
    part = result.summary["parting"]
    with (out / "parting.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if part.get("split"):
            w.writerow(["y_mm", "point", "x_mm", "z_mm", "kind", "rule_id"])
            for s_ in part["split"]:
                for i, (x, z) in enumerate(s_.get("parting_xz_mm") or [s_["le_xz_mm"], s_["te_xz_mm"]]):
                    w.writerow([s_["y_mm"], i, x, z, part["kind"], part["rule_id"]])
        else:
            w.writerow(["kind", "y_mm", "rule_id"])
            w.writerow([part["kind"], part.get("y_mm"), part["rule_id"]])
    with (out / "findings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["status", "check", "rule_id", "rule_version", "part_no", "location_mm", "message", "suggested_fix"])
        for x in result.findings:
            w.writerow([x.status, x.check, x.rule_id or "", x.rule_version or "", x.part_no or "", x.location_mm or "", x.message, x.suggested_fix])
    (out / "README.txt").write_text(
        f"{meta['design_label']}\nSTATE: DRAFT - UNRELEASED (not approved)\nRule set: {meta['ruleset_id']}  (placeholder files: {meta['placeholder_files']})\n"
        f"Method: epp_moulded (technique EPP moulded). {EPP_NOTE}\n\n{DISCLAIMER}\n\n"
        "parts/ STEP+STL per part (aircraft frame, mm), assembly.step, bom.csv/.xlsx (make/buy, process family, DFM process), epp_moulding.csv "
        "(moulding checks per EPP part), parting.csv (parting line per station), findings.csv, nomenclature, views, design_document.md, "
        "assembly_instructions.md\n", encoding="utf-8")
    from .documents import write_documents
    write_documents(out, result, rs, meta, DISCLAIMER)
    dd = out / "design_document.md"
    if dd.exists():
        dd.write_text(dd.read_text(encoding="utf-8") + "\n" + "\n".join(epp_section(result, rs)), encoding="utf-8")
    with (out / "assembly_instructions.md").open("a", encoding="utf-8") as f:
        f.write("\n## EPP moulded notes\n\n- Components are push-fit: press them into their pockets; no screws are used in foam.\n"
                "- Close each access opening with its cover; retention as in the pocket rule (tape or push-fit).\n"
                "- Bond or snap the two shells around the spar tube as the spar rule says; check the tube cannot slide (the channel is closed at the tip).\n")
    manifest = {"design": meta, "files": {p.relative_to(out).as_posix(): _sha(p) for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json"}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest
