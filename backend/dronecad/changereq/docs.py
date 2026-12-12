"""Document staleness (CHG-DOC-001). A document is OUT OF DATE when any input it depends on changed between version N and N+1.

Inputs: geometry, mass, cg, materials, point_masses, components, rules, process_choices (the DocInput literal of changereq_model).
Released documents are frozen: they are never altered; the report lists which of them must be reissued from N+1.
"""
from __future__ import annotations

import re

from .diff import CG_NOISE_MM, MASS_NOISE_G

# design options that are not geometry: where each lands. Any option not listed here is treated as a GEOMETRY input (conservative:
# an unknown option is reported as a change that makes documents stale, never silently as "no effect").
OPTION_INPUT = {"point_masses": "point_masses", "components": "components", "material_id": "materials", "technique_id": "process_choices",
                "printer_id": "process_choices", "default_retention": "process_choices", "volume_per_month": "process_choices",
                "draft_fix": "process_choices"}

# package file path -> CHG-DOC-001 document id (first match wins; unmatched files are listed as unmapped, never guessed)
FILE_DOC = [
    (r"(^|/)release_record\.", "release_record"), (r"(^|/)design_document", "design_document"), (r"(^|/)bom[._/]", "bom"),
    (r"(^|/)findings", "findings"), (r"(^|/)balance", "balance"), (r"(^|/)assembly_instructions", "assembly_instructions"),
    (r"(^|/)production_plan", "production_plan"), (r"(^|/)tooling_list", "tooling_list"), (r"(^|/)moulding/", "moulding_report"), (r"(^|/)mould_pack/", "moulding_report"),
    (r"(^|/)moulding_report", "moulding_report"), (r"(^|/)cnc/", "cnc_report"), (r"(^|/)cnc_report", "cnc_report"),
    (r"(^|/)work_?inst", "work_instructions"), (r"(^|/)quality", "quality_plan"), (r"(^|/)inspection", "quality_plan"),
    (r"(^|/)variant", "variant_matrix"),
]


def doc_of_file(path: str) -> str | None:
    p = path.lower()
    for rx, doc in FILE_DOC:
        if re.search(rx, p):
            return doc
    return None


def changed_inputs(cmp: dict) -> dict[str, list[str]]:
    """{input: [human reason]} for every input that differs between the versions."""
    out: dict[str, list[str]] = {}
    add = lambda k, msg: out.setdefault(k, []).append(msg)
    for r in cmp["parts"]["rows"]:
        no, st, ch = r["part_no"], r["status"], r["changes"]
        if st in ("added", "removed"):
            add("geometry", f"part {no} {st}")
        elif r.get("geometry_changed"):
            add("geometry", f"part {no}: " + ", ".join(k for k in ("volume_cm3", "bbox_mm", "centroid_mm") if k in ch))
        if "material_id" in ch:
            add("materials", f"part {no}: material {ch['material_id']['a']} -> {ch['material_id']['b']}")
        if "process" in ch:
            add("process_choices", f"part {no}: process {ch['process']['a']} -> {ch['process']['b']}")
        if "features" in ch:
            add("geometry", f"part {no}: features {ch['features']}")
        if r.get("part_no") and (ch.get("kind") or (st in ("added", "removed") and (r.get("kind") == "component"))):
            add("components", f"part {no}: kind changed")
        if "mass_g" in ch and "volume_cm3" not in ch and "material_id" not in ch:
            add("mass", f"part {no}: mass {ch['mass_g']['a']} g -> {ch['mass_g']['b']} g")
    for r in cmp["parts"]["rows"]:
        if r["status"] in ("added", "removed"):
            m = r.get("mass_g_a") if r["status"] == "removed" else r.get("mass_g_b")
            if m is not None and abs(m) > MASS_NOISE_G:
                add("mass", f"part {r['part_no']} {r['status']} ({m} g)")
    mc = cmp["mass_cg"]
    if mc.get("available"):
        d = (mc["total_mass_g"] or {}).get("delta")
        if d is not None and abs(d) > MASS_NOISE_G:
            add("mass", f"total mass {mc['total_mass_g']['a']} g -> {mc['total_mass_g']['b']} g")
        for ax in ("x", "y", "z"):
            dd = mc[f"cg_{ax}_mm"]["delta"]
            if dd is not None and abs(dd) > CG_NOISE_MM:
                add("cg", f"CG {ax} {mc[f'cg_{ax}_mm']['a']} mm -> {mc[f'cg_{ax}_mm']['b']} mm")
    for o in cmp["options"]:
        k = OPTION_INPUT.get(o["option"], "geometry")
        add(k, f"option '{o['option']}' differs" + ("" if o["option"] in OPTION_INPUT else " (unclassified option, treated as a geometry input)"))
    if cmp.get("ruleset_changed"):
        add("rules", f"rule set {cmp['a']['ruleset_id']} -> {cmp['b']['ruleset_id']}")
    for store, parts in (cmp.get("choice_changes") or {}).items():
        add("process_choices", f"accepted {store} choices differ: {', '.join(parts)}")
    return {k: out[k] for k in sorted(out)}


def staleness(cmp: dict, rules, releases: list[dict]) -> dict:
    """The CHG-DOC-001 verdict per document plus, for each released package of the compared base, the files that must be reissued.

    releases: [{design_id, number, state, record_sha256, files: [{path, sha256}]}] of released-like versions to report on."""
    D = rules.documents
    ins = changed_inputs(cmp)
    docs = []
    for d in D.documents:
        hit = [i for i in d.depends_on if i in ins]
        docs.append({"id": d.id, "label": d.label, "depends_on": list(d.depends_on), "status": "OUT_OF_DATE" if hit else "UP_TO_DATE",
                     "changed_inputs": hit, "reasons": [{"input": i, "detail": m} for i in hit for m in ins[i]], "rule_id": D.rule_id})
    stale = {d["id"] for d in docs if d["status"] == "OUT_OF_DATE"}
    pk = []
    for r in releases:
        reissue, keep, unmapped = [], [], []
        for f in r.get("files") or []:
            doc = doc_of_file(f["path"])
            if doc is None:
                unmapped.append(f["path"])
            elif doc in stale:
                reissue.append({"path": f["path"], "sha256": f.get("sha256"), "document_id": doc})
            else:
                keep.append({"path": f["path"], "document_id": doc})
        pk.append({"design_id": r["design_id"], "number": r["number"], "state": r["state"], "record_sha256": r.get("record_sha256"),
                   "frozen": True, "superseded_by_new_version": bool(stale), "files_to_reissue": reissue, "files_still_valid": keep,
                   "unmapped_files": unmapped, "rule_id": D.rule_id,
                   "note": "This released package is frozen and is never altered; reissue means: release the new version and ship its documents."})
    return {"rule_id": D.rule_id, "out_of_date_when": D.out_of_date_when, "changed_inputs": ins, "documents": docs,
            "out_of_date_count": len(stale), "released_packages": pk}
