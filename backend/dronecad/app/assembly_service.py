"""Multi-body (assembly) uploads: ingest record, confirmation, publish (parts + GLB) and the bodies view.

Flow: upload -> ingest (geometry.assembly: per-body repair/diagnosis/role PROPOSAL, meshes cached next to the original)
      -> AWAITING_CONFIRMATION -> person confirms roles/materials/process family per body (confirmed_by recorded)
      -> publish: each included body becomes a Part (part_no ASM-001-B012 = assembly 001, body 12 in file order) with
         mass from the confirmed material's density, one GLB node per part_no.
Nothing here re-decides geometry: volumes, centroids and diagnoses come from the ingest record; publish only applies what
the person confirmed (and the axis permutation if they chose it).
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from dronecad.geometry import assembly as asm
from dronecad.geometry.errors import IngestError
from dronecad.geometry.gltf import PartGeo, export_glb
from dronecad.mass.rollup import PartMassInput, part_mass, rollup

ASM_CODE = "ASM"
MESH_CACHE = "assembly_meshes.npz"
PREVIEW_GLB = "preview.glb"


def is_assembly_upload(up) -> bool:
    return bool(up.ingest and up.ingest.get("source_kind") == "assembly")


def ingest_record(L, up, d: Path) -> dict:
    """Write the mesh cache + preview GLB and return the JSON stored on Upload.ingest."""
    from dronecad import progress
    progress.stage("Saving the mesh cache and the preview model")
    A = L.assembly
    asm.save_meshes(A, d / MESH_CACHE, up.sha256)
    export_glb([PartGeo(b.label, b.mesh, None, {"label": b.label, "name": b.name, "role": b.role.get("role"), "status": b.status,
                                                  "body_index": b.index}) for b in A.bodies if len(b.mesh.faces)], d / PREVIEW_GLB)
    ad = A.to_dict()
    ax = ad["axes"]
    return {
        "source_kind": "assembly", "mesh_derived": False, "volume_trusted": L.volume_trusted,
        "n_solids": ad["summary"]["closed"], "changes": [c.to_dict() for c in L.changes], "warnings": L.warnings,
        "analysis": {"part_class": "assembly", "confidence": ax.get("confidence", "low"), "unit_scale": 1.0, "unit_needs_confirmation": False,
                     "rotation": ax.get("rotation_to_aircraft", np.eye(3).tolist()), "translation_mm": [0.0, 0.0, 0.0],
                     "params": {"extents_mm": ax.get("extents_mm"), "length_mm": ax.get("length_mm"), "span_mm": ax.get("span_mm"),
                                "height_mm": ax.get("height_mm"), "bodies": ad["summary"]["bodies"]},
                     "flags": [], "notes": ["Units: millimetres as declared in the file (converted by the STEP/IGES reader)."] + ax.get("notes", [])},
        "assembly": ad,
        "timing_s": A.timing_s,
    }


# ------------------------------------------------------------------ confirmation
def build_confirm(up, body, rs) -> dict:
    """Validate the person's choices; raise ValueError(message) on anything unknown. Bodies not listed keep the PROPOSED
    role (the person confirms the proposal by submitting), no material, included."""
    A = up.ingest["assembly"]
    bodies = A["bodies"]
    n = len(bodies)
    given = {}
    for b in body.bodies:
        if not 0 <= b.index < n:
            raise ValueError(f"Body index {b.index} does not exist (this upload has bodies 0..{n - 1}).")
        if b.index in given:
            raise ValueError(f"Body index {b.index} is listed twice.")
        given[b.index] = b
    mats = {m.id for m in rs.materials.materials}
    for mid in [body.default_material_id] + [b.material_id for b in given.values()]:
        if mid and mid not in mats:
            raise ValueError(f"Unknown material '{mid}' in rule set {rs.ruleset_id}. Known: {', '.join(sorted(mats))}.")
    out = []
    for i, bd in enumerate(bodies):
        g = given.get(i)
        prop = bd["role"]["role"]
        role = (g.role if g and g.role else None) or prop
        if g and g.accept_volume and bd["status"] != "INVALID":
            raise ValueError(f"Body {bd['label']} is {bd['status']}; accept_volume is only for INVALID bodies.")
        out.append({"index": i, "label": bd["label"], "role": role, "proposed_role": prop,
                    "role_source": "override" if role != prop else "proposal_confirmed",
                    "material_id": (g.material_id if g and g.material_id else None) or body.default_material_id,
                    "include": True if g is None else bool(g.include), "accept_volume": bool(g and g.accept_volume),
                    "process_family": g.process_family if g else None,
                    "name": (g.name.strip() if g and g.name else None) or bd["name"]})
    return {"kind": "assembly", "confirmed_by": body.confirmed_by.strip(), "confirmed_at": datetime.now(timezone.utc).isoformat(),
            "apply_orientation": bool(body.apply_orientation), "part_class": "assembly", "unit_scale": 1.0,
            "proposed_axes": A["axes"], "bodies": out}


# ------------------------------------------------------------------ publish
def _meshes(state_dir: Path, up, d: Path, rs):
    m = asm.load_meshes(d / MESH_CACHE, up.sha256)
    if m is not None:
        return m
    # cache lost (e.g. another host): rebuild from the untouched original, same deterministic code path
    from dronecad.geometry.ingest import load_cad
    from .pipeline import original_path
    L = load_cad(original_path(state_dir, up), rs=rs, allow_assembly=True)
    if L.source_kind != "assembly":
        raise IngestError("ASSEMBLY_CACHE_MISMATCH", "The stored file no longer reads as a multi-body assembly.", "Upload the file again.")
    asm.save_meshes(L.assembly, d / MESH_CACHE, up.sha256)
    return asm.load_meshes(d / MESH_CACHE, up.sha256)


def publish(s, state_dir: Path, up, rs, Part) -> None:
    from .pipeline import upload_dir
    c = up.confirm
    A = up.ingest["assembly"]
    d = upload_dir(state_dir, up.id)
    meshes = _meshes(state_dir, up, d, rs)
    from .materials_service import assignments_for        # per-body material assignments override the confirmation's material (none = unchanged)
    assigned = {i: a.material_id for i, a in assignments_for(s, up.id).items()}
    R = np.array(A["axes"]["rotation_to_aircraft"], float) if c.get("apply_orientation") else np.eye(3)
    from .orientation_service import apply_to_rt, stamp
    R, _ = apply_to_rt(s, up, R)                      # saved orientation (90-degree steps) applied after the proposal: S @ R
    stamp(up, s)
    for old in list(up.parts):
        s.delete(old)
    s.flush()
    taken = {p.part_no.split("-")[1] for q in up.project.uploads if q.id != up.id for p in q.parts if p.part_no.startswith(ASM_CODE + "-")}
    k = 1
    while f"{k:03d}" in taken:
        k += 1
    base = f"{ASM_CODE}-{k:03d}"
    geos = []
    for cb in c["bodies"]:
        if not cb["include"]:
            continue
        bd = A["bodies"][cb["index"]]
        mesh = meshes[cb["index"]].copy()
        if len(mesh.vertices):
            mesh.vertices = mesh.vertices @ R.T
        trusted = bd["kind"] == "solid" and (bd["volume_trusted"] or cb["accept_volume"]) and bd["volume_mm3"] is not None
        cen = (R @ np.array(bd["centroid_mm"], float)).tolist()
        bb = mesh.bounds.flatten().tolist() if len(mesh.vertices) else bd["bbox_mm"]
        no = f"{base}-B{cb['index'] + 1:03d}"
        p = Part(upload_id=up.id, part_no=no, name=f"{bd['label']} {cb['name']}", part_class=cb["role"], material_id=assigned.get(cb["index"], cb["material_id"]),
                 volume_m3=bd["volume_mm3"] * 1e-9 if trusted else None, centroid_m=[x * 1e-3 for x in cen],
                 bbox_mm=[round(float(x), 3) for x in bb], volume_trusted=bool(trusted), mesh_derived=False,
                 process_family=cb.get("process_family"))
        s.add(p)
        if len(mesh.faces):
            geos.append(PartGeo(no, mesh, None, {"part_class": cb["role"], "label": bd["label"], "status": bd["status"],
                                                 "body_index": cb["index"], "process_family": cb.get("process_family")}))
    export_glb(geos, d / "model.glb")


# ------------------------------------------------------------------ view
def bodies_view(up, rs, extra_findings: list | None = None) -> dict:
    from dronecad.cnc.suggest import suggest_process
    A = up.ingest["assembly"]
    c = up.confirm if (up.confirm or {}).get("kind") == "assembly" else None
    by_index = {}
    for p in up.parts:
        try:
            by_index[int(p.part_no.rsplit("-B", 1)[1]) - 1] = p
        except (IndexError, ValueError):
            pass
    rows, inputs = [], []
    for bd in A["bodies"]:
        row = dict(bd)
        cb = c["bodies"][bd["index"]] if c else None
        p = by_index.get(bd["index"]) if up.status == "READY" else None
        row["confirmed"] = cb
        row["suggested_process"] = suggest_process(bd, rs)          # CNC machining proposal (dronecad.cnc.suggest); roles unchanged
        row["part_no"] = p.part_no if p else None
        if p is not None:
            mi = PartMassInput(p.part_no, p.name, p.volume_m3, tuple(p.centroid_m) if p.centroid_m else None, p.material_id,
                               p.volume_trusted, parent=up.filename)
            inputs.append(mi)
            row["mass"] = part_mass(mi, rs).to_dict()
            row["process_family"] = p.process_family
        else:
            row["mass"] = None
        rows.append(row)
    findings = list(A["findings"])
    mass = None
    if inputs:
        tree = rollup(inputs, rs, up.filename).to_dict()
        mass = tree["children"][0] if tree.get("children") else tree
        missing = [r for r in rows if r["part_no"] and r["mass"] and not r["mass"]["complete"]]
        no_mat = [r["label"] for r in missing if r["mass"]["material_id"] is None]
        untrusted = [r["label"] for r in missing if r["mass"]["material_id"] is not None]
        if missing:
            findings.append({"check": "assembly.mass", "status": "WARN", "rule_id": None,
                             "rule_version": None, "body": None, "part_no": None, "location_mm": None,
                             "message": f"Mass is a lower bound: {len(missing)} bod{'y' if len(missing) == 1 else 'ies'} excluded"
                                        + (f"; no material: {', '.join(no_mat[:20])}{' ...' if len(no_mat) > 20 else ''}" if no_mat else "")
                                        + (f"; volume not trusted (open surface or invalid): {', '.join(untrusted[:20])}" if untrusted else "") + ".",
                             "suggested_fix": "Assign a material to every body; close open surfaces in CAD or accept invalid volumes on the confirm page."})
        else:
            findings.append({"check": "assembly.mass", "status": "PASS", "rule_id": None, "rule_version": None, "body": None, "part_no": None,
                             "location_mm": None, "message": f"Every included body has a material and a trusted volume; total {mass['mass_g']} g.",
                             "suggested_fix": ""})
    findings.extend(extra_findings or [])                      # MAT-IMP-001 / 002 for library materials in use (empty otherwise)
    excluded = [cb["label"] for cb in (c["bodies"] if c else []) if not cb["include"]]
    if excluded:
        findings.append({"check": "assembly.excluded", "status": "WARN", "rule_id": None, "rule_version": None, "body": None, "part_no": None,
                         "location_mm": None, "message": f"{len(excluded)} bod{'y' if len(excluded) == 1 else 'ies'} excluded by "
                         f"{c['confirmed_by']}: {', '.join(excluded[:30])}{' ...' if len(excluded) > 30 else ''} (not parts, not in mass).",
                         "suggested_fix": ""})
    for f in findings:
        if f.get("body") is not None and f["body"] in by_index:
            f["part_no"] = by_index[f["body"]].part_no
    return {"upload_id": up.id, "filename": up.filename, "status": up.status, "summary": A["summary"], "axes": A["axes"],
            "counts": A["counts"], "mirror_pairs": A["mirror_pairs"], "duplicates": A["duplicates"], "interference": A["interference"],
            "changes": A["changes"], "warnings": A["warnings"], "rules_from_file": A["rules_from_file"], "findings": findings,
            "confirm": {k: v for k, v in c.items() if k != "bodies"} if c else None, "mass": mass, "bodies": rows,
            "roles": [{"id": r, "label": asm.ROLE_LABEL[r]} for r in asm.ROLES], "process_families": list(asm.PROCESS_FAMILIES),
            "timing_s": up.ingest.get("timing_s"), "units": A["units"],
            "disclaimer": "Roles are geometric proposals until confirmed. Rule checks only; not a structural analysis."}
