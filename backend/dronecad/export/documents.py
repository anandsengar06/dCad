"""Generated documents for a design: hierarchical nomenclature, three-view wireframe, exploded view,
design document and assembly instructions. Everything here is derived from the same GenPart list the
CAD comes from, so when a design is regenerated (new component, new rule set) every document follows.
No value in these documents is invented: numbers come from parts, features and rules; steps come from part kinds."""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path

import numpy as np
import trimesh

from dronecad import progress
from dronecad.generate.orientation import tessellate

KIND_COLOR = {"print_segment": "#3b6fd9", "spar_tube": "#666", "dowel_pin": "#e0702a", "fastener": "#777", "spar_sleeve": "#b59a1e",
              "foam_core": "#bda980", "skin": "#4a85e0", "spar_cap": "#222", "spar_web": "#44557a", "rib": "#2a9d68", "component": "#d33"}
# assembly order: structure first, then what is threaded or pinned onto it, then hardware
KIND_ORDER = ["spar_tube", "spar_sleeve", "spar_web", "spar_cap", "foam_core", "rib", "skin", "print_segment", "component", "dowel_pin", "insert", "fastener",
              "root_fitting", "foam_shell", "hatch_cover", "control_surface"]          # EPP moulded: tube, fitting, shells, covers, control surfaces
SMOOTH_KINDS = {"spar_tube", "dowel_pin", "fastener", "spar_sleeve", "insert", "root_fitting"}      # smooth round parts have no sharp edges; draw their tessellation lines
ASSEMBLY_NAME = {"ASM": "Airframe", "WNG": "Wing", "FUS": "Fuselage", "HST": "Horizontal tail", "VST": "Vertical tail", "CSF": "Control surface"}


def group_of(part_no: str) -> str:
    return part_no.split("-")[0]


def _feature_edges(mesh: trimesh.Trimesh, angle_deg: float = 28.0) -> np.ndarray:
    """Sharp-edge segments (N,2,3). Falls back to silhouette-ish boundary if the mesh has no sharp edges."""
    if len(mesh.faces) == 0:
        return np.zeros((0, 2, 3))
    adj = mesh.face_adjacency
    ang = mesh.face_adjacency_angles
    e = mesh.face_adjacency_edges[ang > math.radians(angle_deg)]
    return mesh.vertices[e] if len(e) else np.zeros((0, 2, 3))


def _project(P: np.ndarray, view: str) -> np.ndarray:
    x, y, z = P[..., 0], P[..., 1], P[..., 2]
    if view == "top":      # nose up, starboard right
        return np.stack([y, x], -1)
    if view == "front":    # looking at the nose: starboard is on the viewer's left
        return np.stack([-y, -z], -1)
    if view == "side":     # nose to the left
        return np.stack([x, -z], -1)
    az, el = math.radians(35), math.radians(25)      # iso
    xr = x * math.cos(az) - y * math.sin(az)
    yr = x * math.sin(az) + y * math.cos(az)
    return np.stack([xr, -(z * math.cos(el) - yr * math.sin(el))], -1)


def _svg_view(edges_by_part: dict, kinds: dict, view: str, w: float, h: float, label: str, labels: bool = False, offsets: dict | None = None):
    segs = {}
    allp = []
    for no, E in edges_by_part.items():
        if not len(E):
            continue
        P = E + (offsets or {}).get(no, 0.0)
        q = _project(P, view)
        segs[no] = q
        allp.append(q.reshape(-1, 2))
    if not allp:
        return f'<g><text x="10" y="20">{label}: no geometry</text></g>', (0, 0)
    A = np.concatenate(allp)
    lo, hi = A.min(0), A.max(0)
    span = np.maximum(hi - lo, 1e-6)
    pad = 28
    k = min((w - 2 * pad) / span[0], (h - 2 * pad - 14) / span[1])
    ox = pad + (w - 2 * pad - span[0] * k) / 2
    oy = pad + 14 + (h - 2 * pad - 14 - span[1] * k) / 2
    out = [f'<text x="{pad}" y="{pad - 6}" class="t">{label}</text>']
    for no, q in segs.items():
        d = "".join(f"M{ox + (a[0] - lo[0]) * k:.1f} {oy + (a[1] - lo[1]) * k:.1f}L{ox + (b[0] - lo[0]) * k:.1f} {oy + (b[1] - lo[1]) * k:.1f}" for a, b in q)
        out.append(f'<path d="{d}" stroke="{KIND_COLOR.get(kinds.get(no), "#555")}" fill="none" stroke-width="0.7" stroke-linecap="round"/>')
        if labels:
            c = q.reshape(-1, 2).mean(0)
            out.append(f'<text x="{ox + (c[0] - lo[0]) * k:.1f}" y="{oy + (c[1] - lo[1]) * k:.1f}" class="l">{no.split("-", 1)[-1]}</text>')
    return "\n".join(out), (float(span[0]), float(span[1]))


_CSS = "<style>text{font:11px monospace;fill:#222}.t{font-weight:700;font-size:12px}.l{font-size:9px;fill:#333}</style>"


def write_wireframe(out: Path, edges: dict, kinds: dict, bbox: np.ndarray, title: str) -> None:
    W, H = 640, 420
    views = [("top", "TOP (nose up)"), ("front", "FRONT (looking at the nose)"), ("side", "SIDE (nose left)")]
    body, dims = [], {}
    for i, (v, lab) in enumerate(views):
        g, span = _svg_view(edges, kinds, v, W, H, lab)
        body.append(f'<g transform="translate({(i % 2) * W},{(i // 2) * H})">{g}</g>')
        dims[v] = span
    size = bbox[1] - bbox[0]
    note = (f"Overall (aircraft frame, mm): X {size[0]:.1f}  Y {size[1]:.1f}  Z {size[2]:.1f}.  Sharp-edge wireframe from the design geometry; "
            "not a dimensioned manufacturing drawing.")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {2 * W} {2 * H + 30}" width="{2 * W}" height="{2 * H + 30}"><rect width="100%" height="100%" fill="#fff"/>{_CSS}'
           f'<text x="14" y="16" class="t">{title} - wireframe</text>{"".join(body)}<text x="14" y="{2 * H + 16}">{note}</text></svg>')
    (out / "wireframe_3view.svg").write_text(svg, encoding="utf-8")


def explode_offsets(centres: dict, centre: np.ndarray, kinds: dict | None = None, factor: float = 1.0, k: float = 1.9) -> dict:
    """Parts move only along their own mating axis, never sideways, so the spar, pins and holes stay collinear:
    in-line parts along the assembly's long axis; hatch covers, control horns, components and cross pins vertically."""
    allc = np.array(list(centres.values())) if centres else np.zeros((1, 3))
    span = allc.max(0) - allc.min(0)
    main = int(np.argmax(span))
    size = float(np.linalg.norm(span)) or 1.0
    out = {}
    for no, c in centres.items():
        off = np.zeros(3)
        d = c - centre
        horn = bool(re.search(r"-CS\d+-HRN$", no)) or (kinds or {}).get(no) == "control_horn"      # bonded to the lower skin: drops off it
        vertical = horn or bool(re.search(r"-HCH|-QR\d|-SCR$|-RSC$", no)) or (kinds or {}).get(no) == "component"
        if vertical:
            sign = -1.0 if ("-HCH" in no or horn) else (1.0 if d[2] >= 0 else -1.0)
            off[2] = sign * max(abs(d[2]) * k, size * 0.22) * factor
        else:
            off[main] = d[main] * k * factor
        out[no] = off
    return out


def write_exploded(out: Path, edges: dict, kinds: dict, centres: dict, centre: np.ndarray, title: str) -> None:
    W, H = 1100, 640
    off = explode_offsets(centres, centre, kinds, 0.6)
    g, _ = _svg_view(edges, kinds, "iso", W, H, "EXPLODED VIEW (isometric, each part moved only along its own mating axis)", labels=True, offsets=off)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}"><rect width="100%" height="100%" fill="#fff"/>{_CSS}{g}'
           f'<text x="14" y="{H - 10}">{title} - part numbers shown without the design prefix. Offsets are for visualisation only.</text></svg>')
    (out / "exploded_view.svg").write_text(svg, encoding="utf-8")


def nomenclature_rows(result) -> list[dict]:
    """Numbered hierarchy in plain words: 1 Wing / 1.1 Structure / 1.1.1 Wing segment 1. Items are Make (we manufacture) or Buy (purchased/standard).
    level 0 = assembly, 1 = sub-group, 2 = part; part_no is the stable engineering id."""
    from dronecad.generate.naming import describe
    names = describe(result.parts)
    by_asm: dict[str, dict[str, list]] = {}
    for p in result.parts:
        n = names[p.part_no]
        by_asm.setdefault(n.asm_item + "|" + n.assembly, {}).setdefault(n.sub_item + "|" + n.subgroup, []).append((n, p))
    mass = lambda ps: round(sum(x.mass_kg * x.qty for _, x in ps if x.mass_kg is not None) * 1000, 2)     # unknown masses (assembly Make: no material) are left out
    rows = []
    for ak in sorted(by_asm, key=lambda k: int(k.split("|")[0])):
        asm_parts = [t for sub in by_asm[ak].values() for t in sub]
        rows.append({"item": ak.split("|")[0], "level": 0, "part_no": "", "name": ak.split("|")[1], "qty": 1, "kind": "assembly", "make_buy": "", "material": "",
                     "process": "", "mass_g_each": "", "mass_g_total": mass(asm_parts), "rules": ""})
        for sk in sorted(by_asm[ak], key=lambda k: tuple(int(x) for x in k.split("|")[0].split("."))):
            ps = sorted(by_asm[ak][sk], key=lambda t: t[0].order)
            rows.append({"item": sk.split("|")[0], "level": 1, "part_no": "", "name": sk.split("|")[1], "qty": 1, "kind": "group", "make_buy": "", "material": "",
                         "process": "", "mass_g_each": "", "mass_g_total": mass(ps), "rules": ""})
            for n, p in ps:
                rows.append({"item": n.item, "level": 2, "part_no": p.part_no, "name": n.label, "qty": p.qty, "kind": p.kind,
                             "make_buy": "Buy" if p.standard or p.process == "purchased" else "Make", "material": p.material_id, "process": p.process,
                             "mass_g_each": "" if p.mass_kg is None else round(p.mass_kg * 1000, 2), "mass_g_total": "" if p.mass_kg is None else round(p.mass_kg * p.qty * 1000, 2),
                             "rules": " ".join(sorted({f.rule_id for f in p.features}))})
    return rows


def write_nomenclature(out: Path, result) -> list[dict]:
    rows = nomenclature_rows(result)
    with (out / "nomenclature.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    return rows


# First-principles reasons, one per generated feature kind: what physical need it serves, so each feature can be challenged rather than trusted.
RATIONALE = {
    "epp_shell": "Two moulded EPP shells give the outer shape in one steam-chest cycle each; foam is light, crash tolerant and needs no skin or rib assembly.",
    "parting_plane": "The shells split on one rule-defined surface so each shell can be pulled from its tool half; mid-thickness shares the spar channel evenly.",
    "push_fit_pocket": "Components press into pockets moulded to their size plus the rule's fit allowance, so they are held without screws and fitted in seconds.",
    "pocket_cover": "A plastic cover closes the access opening flush with the outer surface, restoring the airflow and keeping the component in its pocket.",
    "root_fitting": "A plastic socket moulded in at the root spreads the joint load from the spar tube into the soft foam.",
    "tape_hinge": "A tape hinge on the surface lets the foam control surface rotate without hinge hardware; the rule gap keeps it free to move.",
    "plastic_hinge": "Plastic leaf hinges in pockets across the hinge gap let the foam control surface swing on a real pivot; the rule fixes their size, spacing and the foam left around them.",
    "fitting_pocket": "The shells leave a pocket for the root fitting so it can be moulded in or bonded at the right position.",
    "shell":"A thin skin gives the aerodynamic shape for the least mass; its thickness comes from the rule so it prints reliably and resists local dents.",
    "rib": "Ribs hold the skin to the airfoil shape and stop it buckling inward; their spacing is a rule, not a guess.",
    "bulkhead": "Where loads enter or leave a segment (joints) the section must be solid, so the bulkhead is thicker than a rib.",
    "spar_hole": "Bending is carried by the carbon spar tube, so every segment is located on the tube and the channel is sized to it plus the process clearance.",
    "lightening_hole": "Material that carries no load is removed from ribs to save mass; the web left between holes keeps the rib stiff.",
    "tongue": "The tongue and groove locate neighbouring segments in chord and thickness so the airfoil lines up without tools.",
    "pin_hole": "Dowel pins stop the segments rotating or sliding sideways relative to each other; they are the 'keys' of the joint.",
    "quick_release_boss": "Pulling the segment off the tube is the only motion left free; a solid boss around the tube lets a cross pin resist it without tearing out of thin print.",
    "quick_release_hole": "One hand-removable cross pin retains the segment, so the wing can be dismantled in minutes without tools.",
    "component_pocket": "The component sits in a pocket sized from its datasheet-style rule plus keep-out and margin, so it fits, moves freely and can be serviced.",
    "hatch_cover": "Service access from below keeps the upper surface clean; the cover carries the component mounting holes.",
    "cable_channel": "Cables are routed along a straight channel toward the root, away from moving parts, with the bend radius from the component rule.",
    "control_surface_cut": "The surface is separated from the wing by a rule gap so it can move without rubbing; a closing web seals the hollow wing.",
    "hinge_nose": "A round nose centred on the hinge line keeps the gap constant as the surface rotates.",
    "hinge_lug": "Lugs carry the hinge pin load into the wing; they are solid because a hollow lug cannot hold a pin.",
    "hinge_slot": "Slots in the nose clear the wing lugs so the surface rotates about the pin.",
    "hinge_cap": "The pin bore is blind at the tip end and a printed snap cap closes it at the root end wall, so the pin cannot walk out in service; the cap barb snaps past the inner face of the wall and stays inside the hinge gap.",
    "snap_beam": "A service cover only needs a positive latch, not a clamp, so it can spring in place with no loose parts. The spring beams lie in the plane of the flat-printed plate so they bend along the layers (FDM is weakest between layers); the root strain 1.5 t y / L^2 for the barb deflection y must stay below the printed material's allowable strain from the rule, or the beam cracks on the first fitting.",
    "snap_barb": "The barb overlaps the frame wall by the rule's undercut depth: a shallow lead-in face turns the push into beam deflection, the steeper retention face holds the cover; below the rule's self-locking angle the cover can still be pried open for service.",
    "snap_groove": "The catch is a groove in the solid printed frame around the opening, with at least the process minimum wall left below it (catch) and behind it, so the barb load goes into solid print, not the thin skin.",
}


def write_design_document(out: Path, result, rs, meta: dict, disclaimer: str, rows: list[dict], dims: np.ndarray) -> None:
    s = result.summary
    fcount = {k: sum(1 for f in result.findings if f.status == k) for k in ("PASS", "WARN", "FAIL")}
    tot = sum(p.mass_kg * p.qty for p in result.parts if p.mass_kg is not None) * 1000
    md = [f"# Design document - {meta['design_label']}", "", f"State: **DRAFT / UNRELEASED**  |  Rule set: `{meta['ruleset_id']}` (placeholder files: {meta['placeholder_files']})", "",
          f"> {disclaimer}", "", "## 1. Summary", "",
          f"- Method: {meta.get('method', s.get('method', 'print'))}", f"- Parts: {sum(p.qty for p in result.parts)} ({len(result.parts)} distinct)",
          f"- Estimated mass: {tot:.1f} g (from rule densities; estimate only)",
          f"- Overall size (aircraft frame, mm): X {dims[0]:.1f} x Y {dims[1]:.1f} x Z {dims[2]:.1f}",
          f"- Checks: {fcount['PASS']} pass, {fcount['WARN']} to review, {fcount['FAIL']} failing", "", "## 2. Parts", "",
          "| Item | Name | Part no. | Qty | Make/Buy | Material | Mass each (g) |", "|---|---|---|---|---|---|---|"]
    md += [f"| {r['item']} | {r['name']} | {r['part_no']} | {r['qty']} | {r['make_buy']} | {r['material']} | {r['mass_g_each']} |" for r in rows if r["level"] == 2]
    md += ["", "## 3. Rules applied", "", "Every generated feature carries the rule that produced it:", ""]
    used: dict[str, set] = {}
    for p in result.parts:
        for f in p.features:
            used.setdefault(f.rule_id, set()).add(p.part_no)
    for rid in sorted(used):
        try:
            r = rs.rule_index[rid]
            desc = getattr(r, "title", "") or getattr(r, "description", "") or ""
        except Exception:
            desc = ""
        md.append(f"- `{rid}` {desc} - {len(used[rid])} part(s): {', '.join(sorted(used[rid]))}")
    kinds_present = sorted({f.kind for p in result.parts for f in p.features if f.kind in RATIONALE})
    if kinds_present:
        md += ["", "## 3b. Design rationale (first principles)", "", "Each feature exists because of a physical need. If the need changes, the rule changes and the design regenerates.", ""]
        for kd in kinds_present:
            rids = sorted({f.rule_id for p in result.parts for f in p.features if f.kind == kd})
            md.append(f"- **{kd.replace('_', ' ')}** ({', '.join(rids)}): {RATIONALE[kd]}")
    md += ["", "## 4. Checks", ""]
    for st in ("FAIL", "WARN", "PASS"):
        items = [f for f in result.findings if f.status == st]
        if items:
            md += [f"### {st} ({len(items)})", ""] + [f"- `{f.check}` {f.rule_id or ''} {('['+f.part_no+']') if f.part_no else ''}: {f.message}" + (f" Fix: {f.suggested_fix}" if f.suggested_fix else "") for f in items] + [""]
    if result.notes:
        md += ["## 5. Notes", ""] + [f"- {n}" for n in result.notes] + [""]
    md += ["## 6. Not covered", "", "No structural analysis, flutter, aerodynamic or airworthiness assessment has been performed. "
           "Rule values marked PLACEHOLDER are examples until your engineers replace them.", ""]
    (out / "design_document.md").write_text("\n".join(md), encoding="utf-8")


def write_assembly_instructions(out: Path, result, meta: dict, disclaimer: str) -> None:
    from dronecad.generate.naming import describe
    _NAMES = describe(result.parts)
    by_group: dict[str, list] = {}
    for p in result.parts:
        by_group.setdefault(group_of(p.part_no), []).append(p)
    md = [f"# Assembly instructions - {meta['design_label']}", "", f"State: **DRAFT / UNRELEASED**. {disclaimer}", "",
          "Follow the steps in order. Names and item numbers match `nomenclature.csv` (the part number in brackets is the stable engineering id); `exploded_view.svg` shows how the parts fit together. "
          "Fastener sizes, counts and positions are exactly those in the design; torque and adhesive values are not specified by the current rules, "
          "so use the values from your own process documents.", ""]
    n = 0
    for g, ps in sorted(by_group.items()):
        md += [f"## {ASSEMBLY_NAME.get(g, g)} ({g})", ""]
        ordered = sorted(ps, key=lambda x: (KIND_ORDER.index(x.kind) if x.kind in KIND_ORDER else 99, x.part_no))
        kinds = {}
        for p in ordered:
            kinds.setdefault(p.kind, []).append(p)
        for kind, items in kinds.items():
            n += 1
            lst = ", ".join(f"{_NAMES[p.part_no].label} ({p.part_no})" + (f" x{p.qty}" if p.qty > 1 else "") for p in items)
            verb = {"spar_tube": "Check the purchased spar tube is straight and free of damage, then lay it out as the reference for all other parts",
                    "spar_sleeve": "Slide the sleeve over the spar at the joint position shown in the exploded view",
                    "print_segment": "Check each printed segment for build defects and dry-fit it on the spar in numerical order before any adhesive",
                    "dowel_pin": "Fit the dowel pins into the alignment holes between neighbouring segments (dry-fit first)",
                    "insert": "Install the heat-set inserts into their bosses",
                    "fastener": "Fit the fasteners; stop when seated, do not over-tighten printed material",
                    "foam_core": "Place the foam core pieces in order on the spar", "rib": "Place the ribs into their slots",
                    "skin": "Fit the skins around the core", "spar_web": "Bond the spar web", "spar_cap": "Bond the spar caps",
                    "component": "Install the component in its pocket and secure it with the listed mount hardware",
                    "root_fitting": "Slide the root fitting over the spar tube at the root",
                    "foam_shell": "Lay the spar tube and root fitting in the lower EPP shell channel, then close it with the upper shell (bond or snap per the spar rule)",
                    "hatch_cover": "Press each component into its push-fit pocket and close the opening with its cover (retention per the pocket rule)",
                    "control_surface": "Hinge the foam control surface to the shell with the hinge tape along the hinge line"}.get(kind, f"Install the {kind.replace('_', ' ')} parts")
            md += [f"{n}. **{verb}.** Parts: {lst}."]
            for p in items:
                for nt in p.notes[:2]:
                    md.append(f"   - {_NAMES[p.part_no].label}: {nt}")
        md.append("")
    md += ["## Final checks", "", "- Compare the finished assembly to `exploded_view.svg` and the nomenclature quantities.",
           "- Weigh it and compare with the estimated mass in `design_document.md`.", "- Review every item marked WARN or FAIL in the design document before use.", ""]
    (out / "assembly_instructions.md").write_text("\n".join(md), encoding="utf-8")


BAL_BEGIN = "<!-- BALANCE:BEGIN regenerated from the stored point masses on every change; do not edit by hand -->"
BAL_END = "<!-- BALANCE:END -->"
FINDINGS_HEADER = ["status", "check", "rule_id", "rule_version", "part_no", "location_mm", "message", "suggested_fix"]


def balance_markdown(report: dict | None, disclaimer: str, error: dict | None = None) -> list[str]:
    md = [BAL_BEGIN, "## 7. Centre of gravity and balance", "", f"> {disclaimer}", ""]
    if report is None:
        e = error or {"code": "BALANCE_NOT_RUN", "message": "The balance check did not run.", "hint": ""}
        return md + [f"**Not computed** - {e['code']}: {e['message']} {e.get('hint', '')}".rstrip(), "", BAL_END]
    r = report
    md += [f"> {r['disclaimer']}", "",
           f"- Frame: {r['frame']['axes']}. {r['frame']['note']}",
           f"- Total mass: **{r['total_mass_g']:.1f} g** = structure and installed components {r['structure_mass_g']:.1f} g "
           f"({r['frame']['parts_modelled']} modelled parts + {r['frame']['mirror_copies_added']} mirror copies) + point masses {r['point_mass_total_g']:.1f} g",
           f"- CG: [{', '.join(f'{v:.1f}' for v in r['cg_mm'])}] mm"
           + (f", **{r['cg_pct_mac']:.1f}% MAC**" if r["cg_pct_mac"] is not None else f" (no % MAC: {r['no_mac_reason']})")]
    e = r["envelope"]
    md.append(f"- Allowed: {e['forward_limit_pct_mac']:g}-{e['aft_limit_pct_mac']:g}% MAC, warn margin {e['warn_margin_pct_mac']:g}% MAC "
              f"(`{e['rule_id']}` v{e['rule_version']}); max all-up mass {e['max_total_mass_g']:g} g (`{e['mass_rule_id']}` v{e['mass_rule_version']})"
              + (f"; max lateral CG offset {e['max_lateral_offset_mm']:g} mm" if e["max_lateral_offset_mm"] is not None else ""))
    dt = r.get("design_target")
    if dt and dt.get("evaluable"):
        md.append(f"- Design CG target (optional, project setting): x {dt['target_x_mm']:.1f} mm"
                  + (f" = {dt['target_pct_mac']:.1f}% MAC" if dt.get("target_pct_mac") is not None else "")
                  + f", tolerance +/- {dt['tolerance']['mm']:.1f} mm; CG error {dt['error_mm']:+.1f} mm (positive = aft), **{dt['verdict']}** (`{dt['rule_id']}` v{dt['rule_version']})"
                  + (f"; source: {dt['source']}" if dt.get("source") else ""))
    elif dt:
        md.append(f"- Design CG target (optional, project setting) could not be evaluated: {dt['error']['code']}: {dt['error']['message']}")
    if r["mac"]:
        m = r["mac"]
        md.append(f"- MAC: {m['length_mm']:.1f} mm, leading edge at x {m['le_x_mm']:.1f} mm, station y {m['station_y_mm']:.1f} mm "
                  f"(trapezoid: semispan {m['semispan_mm']:g}, root {m['root_chord_mm']:g}, tip {m['tip_chord_mm']:g} mm, LE sweep {m['le_sweep_deg']:g} deg)")
    i = r["inertia_kg_m2"]
    md += [f"- Moments of inertia about the CG [kg m^2]: Ixx {i['ixx']:.5f}, Iyy {i['iyy']:.5f}, Izz {i['izz']:.5f}; "
           f"products Ixy {i['ixy']:.5f}, Ixz {i['ixz']:.5f}, Iyz {i['iyz']:.5f}. {i['convention']}", ""]
    if r["point_masses"]:
        md += ["| Point mass | Mass (g) | x (mm) | y (mm) | z (mm) | Box (mm) |", "|---|---|---|---|---|---|"]
        md += [f"| {p['name']} | {p['mass_g']:g} | {p['x_mm']:g} | {p['y_mm']:g} | {p['z_mm']:g} | {' x '.join(f'{v:g}' for v in p['box_mm']) if p.get('box_mm') else '-'} |"
               for p in r["point_masses"]]
        u = r.get("point_masses_updated") or {}
        md += ["", f"Point masses last changed by {u.get('by', '?')} at {u.get('at', '?')}." if u else "", ""]
    else:
        md += ["No point masses entered (battery, motor, payload ...): the CG above is the modelled structure and installed components only.", ""]
    md += ["Checks:", ""] + [f"- **{f['status']}** `{f['check']}` {f['rule_id'] or ''}: {f['message']}" + (f" Fix: {f['suggested_fix']}" if f["suggested_fix"] and f["status"] != "PASS" else "")
                             for f in r["findings"]]
    s = r["suggestion"]
    md += ["", f"Suggestion: {s['text']}" if s.get("text") else "", ""] + [f"- {n}" for n in r.get("notes") or []] + ["", BAL_END]
    return md


def write_balance_section(out: Path, report: dict | None, disclaimer: str, error: dict | None = None) -> None:
    """Replace the balance part of an existing package in place (idempotent): the 'Centre of gravity and balance' section of
    design_document.md, the balance.* rows of findings.csv, balance.json, and the manifest hashes of those files."""
    import hashlib
    import json
    dd = out / "design_document.md"
    text = dd.read_text(encoding="utf-8")
    if BAL_BEGIN in text:
        a, b = text.index(BAL_BEGIN), text.index(BAL_END, text.index(BAL_BEGIN)) + len(BAL_END)
        text = text[:a].rstrip("\n") + text[b:]
    dd.write_text(text.rstrip("\n") + "\n\n" + "\n".join(balance_markdown(report, disclaimer, error)) + "\n", encoding="utf-8")
    fc = out / "findings.csv"
    rows = []
    if fc.exists():
        with fc.open(newline="", encoding="utf-8") as f:
            rows = [r for r in csv.reader(f)][1:]
    rows = [r for r in rows if not (len(r) > 1 and r[1].startswith("balance."))]
    for x in (report or {}).get("findings", []):
        rows.append([x["status"], x["check"], x["rule_id"] or "", x["rule_version"] or "", x["part_no"] or "", x["location_mm"] or "", x["message"], x["suggested_fix"]])
    with fc.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FINDINGS_HEADER)
        w.writerows(rows)
    (out / "balance.json").write_text(json.dumps(report if report is not None else {"error": error}, indent=1, sort_keys=True), encoding="utf-8")
    mf = out / "manifest.json"
    if mf.exists():
        man = json.loads(mf.read_text(encoding="utf-8"))
        for n in ("design_document.md", "findings.csv", "balance.json"):
            man.setdefault("files", {})[n] = hashlib.sha256((out / n).read_bytes()).hexdigest()
        mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")


def write_documents(out: Path, result, rs, meta: dict, disclaimer: str) -> None:
    """Called by every package writer just before the manifest is written."""
    p_kind = {p.part_no: p.kind for p in result.parts}
    meshes = {p.part_no: tessellate(p.shape, 0.1) for p in progress.each(result.parts, "Drawing views of each part")}
    edges = {no: _feature_edges(m, 0.3 if p_kind[no] in SMOOTH_KINDS else 28.0) for no, m in meshes.items()}
    kinds = {p.part_no: p.kind for p in result.parts}
    allv = np.concatenate([m.vertices for m in meshes.values()]) if meshes else np.zeros((1, 3))
    bbox = np.stack([allv.min(0), allv.max(0)])
    centres = {no: m.bounds.mean(0) for no, m in meshes.items()}
    title = meta["design_label"]
    rows = write_nomenclature(out, result)
    write_wireframe(out, edges, kinds, bbox, title)
    write_exploded(out, edges, kinds, centres, bbox.mean(0), title)
    write_design_document(out, result, rs, meta, disclaimer, rows, bbox[1] - bbox[0])
    write_assembly_instructions(out, result, meta, disclaimer)
