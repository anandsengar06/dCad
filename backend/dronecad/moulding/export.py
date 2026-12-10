"""Tooling export: core / cavity insert solids, the shrink-scaled cavity shape, tooling_brief.md and the report files.

Inserts (only for a FLAT parting line made of simple loops): the shrink-scaled part is cut by the parting plane into the two
mould halves. Each insert is a closed mesh = a block (part box + insert margin) on its side of the plane, minus the part:
its parting face is the block rectangle minus the part's silhouette at the plane (constrained Delaunay triangulation that keeps
the parting-loop vertices, so it stitches exactly to the part surface). Written as STL; also as STEP (sewn triangles -> solid)
when the insert is at most max_step_triangles_count triangles. A stepped parting line gets no solids (refused with a code):
only the two half SURFACES are written, clearly named. These are geometry starting points for the toolmaker, not a tool design.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

import numpy as np
import trimesh

from . import DISCLAIMER, MouldingError
from .parting import perp_axes


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def scaled_copy(mesh: trimesh.Trimesh, factor: float, about) -> trimesh.Trimesh:
    m = mesh.copy()
    c = np.asarray(about, float)
    m.vertices = (np.asarray(m.vertices, float) - c) * factor + c
    return m


def half_surface(mesh, h: np.ndarray, sign: int) -> trimesh.Trimesh:
    sel = np.nonzero(h == sign)[0]
    m = mesh.submesh([sel], append=True, repair=False)
    return m


def inserts(mesh: trimesh.Trimesh, part: dict, margin: float) -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    """(core insert, cavity insert) closed meshes for a flat parting line. `mesh` may be a scaled copy of the analysed part (same
    topology, so the half per triangle and the loops still apply)."""
    import shapely
    from shapely.geometry import Polygon, box
    pl = part["_pl"]
    axis = part["axis"]
    if not pl["edges"]:
        raise MouldingError("MOULD_NO_PARTING_LINE", "No parting line, so the part cannot be split into core and cavity.", "Check the pull axis.")
    if not pl["planar"]:
        raise MouldingError("MOULD_PARTING_NOT_PLANAR", f"The parting line is stepped ({pl['level_range_mm']} mm along {axis.upper()}); core and "
                            "cavity solids need a designed parting surface.", "Only the two half surfaces are exported; the toolmaker designs "
                            "the stepped parting surface (or move features so the parting line is flat).")
    loops = pl["loops"]
    if any(L["_order"] is None for L in loops):
        raise MouldingError("MOULD_PARTING_NOT_SIMPLE", "The parting line has branching edges (not simple closed loops).",
                            "Only the half surfaces are exported; check the mesh for non-manifold edges.")
    k = "xyz".index(axis)
    iu, iv = perp_axes(axis)
    V = np.asarray(mesh.vertices, float)
    lvl = float(np.median(V[np.unique(pl["edge_vertices"]), k]))
    h, e = part["_h"], part["_e"]
    # map loop vertices by (u, v) for re-attaching the triangulated parting face to the exact 3-D vertices
    key = lambda u, v: (round(float(u), 6), round(float(v), 6))
    lookup = {}
    polys = []
    for L in loops:
        o = L["_order"]
        for vid in o:
            lookup[key(V[vid, iu], V[vid, iv])] = V[vid]
        polys.append((L["role"], Polygon(V[o][:, [iu, iv]])))
    sil = shapely.union_all([p for r, p in polys if r == "outer"])
    holes = [p for r, p in polys if r != "outer"]
    if holes:
        sil = sil.difference(shapely.union_all(holes))
    lo, hi = V.min(0), V.max(0)
    rect = box(lo[iu] - margin, lo[iv] - margin, hi[iu] + margin, hi[iv] + margin)
    face = rect.difference(sil)
    tris = shapely.constrained_delaunay_triangles(face)
    pts, fcs = [], []
    for t in getattr(tris, "geoms", []):
        c = np.asarray(t.exterior.coords)[:3]
        p3 = []
        for u, v in c:
            q = lookup.get(key(u, v))
            if q is None:
                q = np.zeros(3)
                q[iu], q[iv], q[k] = u, v, lvl
            p3.append(q)
        tri = np.array(p3)
        # keep only triangles inside the face (CDT of a polygon with holes returns only interior triangles)
        fcs.append(len(pts) + np.arange(3))
        pts.extend(tri)
    plane = trimesh.Trimesh(np.array(pts), np.array(fcs), process=False)
    out = []
    for side in (e, -e):                                # core (ejection side) first, then cavity
        top = (hi[k] + margin) if side > 0 else (lo[k] - margin)
        blk_lo, blk_hi = np.array([lo[iu] - margin, lo[iv] - margin]), np.array([hi[iu] + margin, hi[iv] + margin])
        corners = []
        for lev in (lvl, top):
            for (u, v) in ((blk_lo[0], blk_lo[1]), (blk_hi[0], blk_lo[1]), (blk_hi[0], blk_hi[1]), (blk_lo[0], blk_hi[1])):
                q = np.zeros(3)
                q[iu], q[iv], q[k] = u, v, lev
                corners.append(q)
        C = np.array(corners)
        bf = [[4, 5, 6], [4, 6, 7]] + [[i, (i + 1) % 4, 4 + (i + 1) % 4] for i in range(4)] + [[i, 4 + (i + 1) % 4, 4 + i] for i in range(4)]
        block_sides = trimesh.Trimesh(C, np.array(bf), process=False)
        half = half_surface(mesh, h, side)
        m = trimesh.util.concatenate([plane, block_sides, half])
        m.merge_vertices(digits_vertex=6)
        m.update_faces(m.nondegenerate_faces())
        m.remove_unreferenced_vertices()
        trimesh.repair.fix_winding(m)
        trimesh.repair.fix_normals(m)
        if not m.is_watertight or m.volume <= 0:
            raise MouldingError("MOULD_INSERT_NOT_CLOSED", "The core / cavity insert could not be closed exactly (parting face and part surface "
                                "do not stitch).", "Only the half surfaces are exported; repair the mesh (duplicate / non-manifold edges).")
        out.append(m)
    return out[0], out[1]


def mesh_to_step(m: trimesh.Trimesh, path: Path) -> None:
    """Sew the triangles into a solid and write STEP (OCC)."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
    from OCP.gp import gp_Pnt
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    sew = BRepBuilderAPI_Sewing(1e-4)
    for f in m.faces:
        p = [gp_Pnt(*map(float, m.vertices[i])) for i in f]
        poly = BRepBuilderAPI_MakePolygon(p[0], p[1], p[2], True)
        sew.Add(BRepBuilderAPI_MakeFace(poly.Wire(), True).Face())
    sew.Perform()
    shp = sew.SewedShape()
    ex = TopExp_Explorer(shp, TopAbs_SHELL)
    if not ex.More():
        raise MouldingError("MOULD_STEP_FAILED", "Sewing the insert triangles did not give a closed shell.", "Use the STL file.")
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(ex.Current())).Solid()
    w = STEPControl_Writer()
    w.Transfer(solid, STEPControl_AsIs)
    if w.Write(str(path)) != IFSelect_RetDone:
        raise MouldingError("MOULD_STEP_FAILED", f"Writing {path.name} failed.", "Use the STL file.")


def _stl(m: trimesh.Trimesh, path: Path) -> None:
    path.write_bytes(m.export(file_type="stl"))


# ------------------------------------------------------------------ text outputs
def brief_markdown(rep: dict, files: dict) -> str:
    p, d = rep["parting"], rep["draft"]
    L = [f"# Tooling brief - {rep['part_no']} {rep['name']}", "", f"> **{DISCLAIMER}**", "",
         f"Process family **{rep['family']}**, material `{rep['material_id']}` ({rep.get('material_rule_id') or 'no moulding material rule'}), "
         f"quantity per aircraft {rep['qty']}.", "", "## Pull direction and parting line", "",
         f"- Pull axis **{p['axis'].upper()}** (chosen by {rep['pull']['chosen_by']}: {rep['pull']['rule']}). Ejection (core, moving) half: "
         f"**{p['core_half']}{p['axis']}** ({rep['eject_info'].get('chosen_by')}); cavity (fixed) half {p['cavity_half']}{p['axis']}.",
         f"- Parting line {p['length_mm']} mm in {len(p['loops'])} loop(s); "
         + (f"flat parting plane at {p['axis'].upper()} = {p['level_mm']} mm." if p["planar"] else f"STEPPED, level range {p['level_range_mm']} mm.")
         + f" (`{p['rule_id']}`)"]
    for lp in p["loops"]:
        L.append(f"  - {lp['id']} {lp['role']}: {lp['length_mm']} mm, centre {lp['centre_mm']} mm")
    L += ["", "## Undercuts and side actions", ""]
    L += [f"- {s['id']}: {s['area_mm2']} mm2 at {s['centre_mm']} mm -> **{s['action']}** moving {s['direction']}" for s in rep["side_actions"]] or ["- none found"]
    L += ["", "## Shut-offs", ""]
    L += [f"- {s['id']} {s['kind']} (risk {s['risk']}), wall draft {s['wall_min_draft_deg']} deg, at {s['centre_mm']}" for s in rep["shut_offs"]] or ["- none"]
    L += ["", "## Draft", "", f"- Rule `{d['rule_id']}`: polished {d['required_deg']['polished']} deg, textured {d['required_deg']['textured']} deg "
          f"(cosmetic side: {d['cosmetic_side']}, finish {rep['finish']}). Minimum found {d['min_draft_deg']} deg; deficient area {d['deficient_area_mm2']} mm2 "
          f"in {d['deficiency_count']} region(s)."]
    L += [f"  - {r['id']}: {r['area_mm2']} mm2, {r['min_draft_deg']} deg < {r['required_deg']} deg, {r['half']} side, at {r['centre_mm']}" for r in d["deficiencies"][:20]]
    dc = rep.get("draft_correction")
    if dc:
        L.append(f"- Derived draft-corrected variant: **{dc['status']}**" + (f" {dc.get('code')}: {dc.get('message')} {dc.get('hint')}" if dc["status"] == "refused" else
                 f" ({dc.get('change_id', '')}, volume {dc.get('volume_before_mm3')} -> {dc.get('volume_after_mm3')} mm3; source unchanged)" if dc["status"] == "derived" else ""))
    if "gating" in rep:
        g = rep["gating"]
        L += ["", "## Gates and flow (injection)", "", f"- {g['gate_count']} gate(s) on the {g['gate_side']} side, nominal wall {g['nominal_wall_mm']} mm, "
              f"limit {g['max_flow_length_ratio']}:1 (`{g['material_rule_id']}`); {g['flow_method']}."]
        L += [f"  - {x['id']} at {x['location_mm']} mm: flow {x['flow_length_mm']} mm, ratio {x['flow_ratio']}:1 ({x['placement']})" for x in g["gates"]]
        L += [f"  - weld line {w['id']} at {w['location_mm']} mm ({w['kind']})" for w in g["weld_lines"]]
        L.append(f"- Fill volume {g['fill_volume_cm3']} cm3, part mass {g['part_mass_g']} g, projected area {g['projected_area_mm2']} mm2.")
    if "foam" in rep:
        f = rep["foam"]
        L += ["", "## Bead-foam moulding", "", f"- Min wall {f['min_wall_mm']} mm, max section {f['max_thickness_mm']} mm (`{f['rule_id']}`); measured "
              f"{f['wall_p10_mm']} / {f['wall_p90_mm']} mm (10th / 90th percentile), variation {f['wall_variation_ratio']}:1."]
        L += [f"- {h}" for h in f["orientation_hints"]]
        L += [f"  - fill gun {x['id']} at {x['location_mm']} mm, direction {x['direction']}" for x in f["fill_guns"][:40]]
    if "ejection" in rep:
        ej = rep["ejection"]
        L += ["", "## Ejection", "", f"- {ej['message']} (`{ej['rule_id']}`), push direction {ej['push_direction']}."]
        L += [f"  - {x['id']} at {x['location_mm']} mm, D{x['diameter_mm']}" for x in ej["pins"][:60]]
    if "shrink" in rep:
        s = rep["shrink"]
        L += ["", "## Shrinkage", "", f"- {s['shrink_pct']} % (`{s['rule_id']}`), {s['convention']}, scaled about {s['scale_about_mm']} mm."]
        L += [f"  - {x['dimension']}: part {x['part_mm']} mm -> cavity {x['cavity_mm']} mm (+{x['change_mm']} mm)" for x in s["key_dimensions"]]
    t = rep["tooling"]
    L += ["", "## Tool", "", f"- {t['cavities_total']} cavit{'y' if t['cavities_total'] == 1 else 'ies'} ({t['layout']}), {t['tools']} tool(s), mould about "
          f"{t['mould_mm'][0]:g} x {t['mould_mm'][1]:g} x {t['mould_mm'][2]:g} mm, {t['mould_weight_kg']} kg, SPI class {t['spi_class']} "
          f"({t['cycles_per_tool_over_amortisation']:,.0f} cycles per tool over {t['amortisation_months']} months), cycle {t['cycle_s']} s."]
    if t.get("press") is not None or "clamp_force_t" in t:
        L.append(f"- Clamp {t.get('clamp_force_t')} t, shot {t.get('shot_weight_g')} g, press {t.get('press') or 'NONE FITS'}.")
    L += ["", "## Cooling", "", "- PLACEHOLDER: cooling channel layout, baffles / bubblers and mould temperature are the toolmaker's design; "
          "not computed here.", "", "## Files", ""]
    L += [f"- `{n}` sha256 {hsh}" for n, hsh in sorted(files.items())]
    L += ["", "## Findings", ""]
    L += [f"- **{f['status']}** `{f['rule_id']}` {f['check']}: {f['message']}" + (f" Fix: {f['suggested_fix']}" if f["suggested_fix"] else "") for f in rep["findings"]]
    L += ["", f"Rules used: {', '.join('`' + x + '`' for x in rep['rule_ids_used'])}", "", DISCLAIMER, ""]
    return "\n".join(L)


TL_HEADER = ["mould_id", "parts", "kind", "family", "material_id", "pull_axis", "cavities_total", "cavities_per_part", "tools", "slides", "lifters",
             "mould_l_mm", "mould_w_mm", "mould_h_mm", "mould_weight_kg", "spi_class", "press", "clamp_force_t", "shot_weight_g", "cycle_s",
             "tooling_eur_low", "tooling_eur_high", "lead_time_weeks", "status", "rule_ids"]


def tooling_csv(rep: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(TL_HEADER)
    for r in rep["tooling_list"]:
        te = r["tooling_eur_estimate"] or ["", ""]
        w.writerow([r["mould_id"], " ".join(r["parts"]), r["kind"], r["family"], r["material_id"] or "", r["pull_axis"], r["cavities_total"],
                    r["cavities_per_part"], r["tools"], r["slides"], r["lifters"], *r["mould_mm"], r["mould_weight_kg"], r["spi_class"],
                    r["press"] or "", r["clamp_force_t"] if r["clamp_force_t"] is not None else "", r["shot_weight_g"] if r["shot_weight_g"] is not None else "",
                    r["cycle_s"] if r["cycle_s"] is not None else "", te[0], te[1], r["lead_time_weeks"] if r["lead_time_weeks"] is not None else "",
                    r["status"], " ".join(r["rule_ids"])])
    w.writerow([])
    w.writerow(["# " + rep["disclaimer"]])
    return buf.getvalue()


def report_markdown(rep: dict, title: str, choices: dict | None = None) -> str:
    L = [f"# Moulding report and tooling list - {title}", "", f"> **{rep['disclaimer']}**", ""]
    if rep["placeholder_rules"]:
        L += ["> moulding.yaml is **PLACEHOLDER**: every limit, pressure, shrink and press below is an example value.", ""]
    L += [f"Rule set `{rep['ruleset_id']}`, {rep['volume']['aircraft_per_month']:,.0f} aircraft/month.", ""]
    t = rep["totals"]
    L += ["## Tooling list", "", f"{t['moulds']} mould(s), {t['tools']} tool(s), {t['slides']} slide(s), {t['lifters']} lifter(s), about "
          f"{t['mould_weight_kg']:,.0f} kg of tooling; tooling estimate {t['tooling_eur_estimate'][0]:,.0f} - {t['tooling_eur_estimate'][1]:,.0f} EUR.", "",
          "| Mould | Parts | Kind | Family | Cav. | Tools | Slides/lifters | Mould L x W x H mm | kg | SPI | Press | Clamp t | Cycle s | Status |",
          "|---|---|---|---|---:|---:|---:|---|---:|---|---|---:|---:|---|"]
    for r in rep["tooling_list"]:
        L.append(f"| {r['mould_id']} | {', '.join(r['parts'])} | {r['kind']} | {r['family']} | {r['cavities_total']} | {r['tools']} | {r['slides']}/{r['lifters']} | "
                 f"{' x '.join(f'{v:g}' for v in r['mould_mm'])} | {r['mould_weight_kg']} | {r['spi_class']} | {r['press'] or '-'} | "
                 f"{r['clamp_force_t'] if r['clamp_force_t'] is not None else '-'} | {r['cycle_s']} | {r['status']} |")
    if rep["not_moulded"]:
        L += ["", "Not moulded (purchased, plate-cut, printed or not tagged): " + ", ".join(f"{x['part_no']} ({x['reason']})" for x in rep["not_moulded"])]
    L += ["", "## Parts", ""]
    for p in rep["parts"]:
        s = p["summary"]
        ch = (choices or {}).get(p["part_no"])
        L.append(f"### {p['part_no']} {p['name']} - {p['family']}, pull {p['parting']['axis'].upper()}, {s['FAIL']} FAIL / {s['WARN']} WARN"
                 + (f" (choices accepted by {ch['by']} at {ch['at']})" if ch else ""))
        L.append("")
        for f in p["findings"]:
            if f["status"] != "PASS":
                L.append(f"- **{f['status']}** `{f['rule_id']}` {f['check']}: {f['message']}" + (f" (at {f['location_mm']} mm)" if f.get("location_mm") else ""))
        L.append("")
    L += ["## Rules used", "", ", ".join(f"`{x}`" for x in rep["rule_ids_used"]), "", rep["disclaimer"], ""]
    return "\n".join(L)


# ------------------------------------------------------------------ write a tooling folder
def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_part_files(out_dir: Path, rep: dict, internals: dict, rules) -> dict:
    """Write one part's tooling files into out_dir/<part_no>/; returns {relative name: sha256}. Never modifies the source mesh."""
    d = out_dir / rep["part_no"]
    d.mkdir(parents=True, exist_ok=True)
    for old in d.iterdir():
        old.unlink()
    mesh = internals["mesh"]
    part = internals["part"]
    files: dict[str, str] = {}
    notes = []
    _stl(mesh, d / "part_source.stl")
    sh = rep.get("shrink")
    f = sh["scale_factor"] if sh else 1.0
    about = sh["scale_about_mm"] if sh else mesh.bounds.mean(0)
    scaled = scaled_copy(mesh, f, about)
    _stl(scaled, d / "cavity_shape_shrink_scaled.stl")
    try:
        core, cav = inserts(scaled, part, rules.parting.insert_margin_mm)
        _stl(core, d / "core_insert.stl")
        _stl(cav, d / "cavity_insert.stl")
        if len(core.faces) <= rules.parting.max_step_triangles_count and len(cav.faces) <= rules.parting.max_step_triangles_count:
            try:
                mesh_to_step(core, d / "core_insert.step")
                mesh_to_step(cav, d / "cavity_insert.step")
            except MouldingError as e:
                notes.append(f"{e.code}: {e.message} {e.hint}")
            except Exception as e:  # noqa: BLE001 - OCC failure: STL stays the deliverable, said so
                notes.append(f"MOULD_STEP_FAILED: STEP export failed ({type(e).__name__}); STL files are complete.")
        else:
            notes.append(f"Inserts have more than {rules.parting.max_step_triangles_count} triangles: STL only (rule {rules.parting.rule_id}).")
    except MouldingError as e:
        notes.append(f"{e.code}: {e.message} {e.hint}")
        _stl(half_surface(scaled, part["_h"], part["_e"]), d / "core_half_SURFACE.stl")
        _stl(half_surface(scaled, part["_h"], -part["_e"]), d / "cavity_half_SURFACE.stl")
    if internals.get("derived") is not None:
        _stl(internals["derived"], d / "derived_draft_corrected.stl")
        (d / "draft_correction_change.json").write_text(json.dumps(rep.get("draft_correction"), indent=1, sort_keys=True), encoding="utf-8")
    (d / "moulding_part_report.json").write_text(json.dumps({**rep, "export_notes": notes}, indent=1, sort_keys=True, default=str), encoding="utf-8")
    for p in sorted(d.iterdir()):
        files[f"{rep['part_no']}/{p.name}"] = sha(p)
    (d / "tooling_brief.md").write_text(brief_markdown({**rep}, files) + ("\n## Export notes\n\n" + "\n".join(f"- {n}" for n in notes) + "\n" if notes else ""), encoding="utf-8")
    files[f"{rep['part_no']}/tooling_brief.md"] = sha(d / "tooling_brief.md")
    return files


def write_package(out_dir: Path, report: dict, part_files: dict, title: str, choices: dict | None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "moulding_report.md").write_text(report_markdown(report, title, choices), encoding="utf-8")
    (out_dir / "tooling_list.csv").write_text(tooling_csv(report), encoding="utf-8")
    (out_dir / "moulding_report.json").write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    files = dict(part_files)
    for n in ("moulding_report.md", "tooling_list.csv", "moulding_report.json"):
        files[n] = sha(out_dir / n)
    man = {"disclaimer": DISCLAIMER, "ruleset_id": report["ruleset_id"], "files": dict(sorted(files.items()))}
    (out_dir / "moulding_manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    return files
