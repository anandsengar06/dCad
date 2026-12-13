"""Glue between stored uploads/designs and the pure DFM / production-plan module (dronecad.dfm). Reads the part meshes from
the stored model GLB (one node per part, metres -> mm), measures each distinct part once (cached by GLB hash + settings), and
builds the plan. Never changes geometry."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import trimesh

from dronecad import progress
from dronecad.dfm import DfmError
from dronecad.dfm.geometry import GeoConfig, analyse, shape_key
from dronecad.dfm.plan import PartIn, production_plan
from dronecad.parallel import pmap

MAX_PARTS = 2000
CACHE_VERSION = "dfm-geo-4"        # 2: + rotational (turned part) measurement; 3: undercut samples off triangle edges, per-part errors; 4: shape_key
_MEM: dict[str, dict] = {}


def load_glb_meshes(path: Path) -> dict[str, trimesh.Trimesh]:
    """part_no -> mesh in mm (aircraft frame). Edge line primitives are skipped."""
    scene = trimesh.load(str(path), force="scene")
    out: dict[str, trimesh.Trimesh] = {}
    for node in sorted(scene.graph.nodes_geometry):
        T, gname = scene.graph[node]
        g = scene.geometry.get(gname)
        if not isinstance(g, trimesh.Trimesh) or node.endswith("__edges"):
            continue
        m = g.copy()
        m.apply_transform(np.asarray(T, float))
        m.apply_scale(1000.0)
        out[node] = m
    return out


def _signature(m: trimesh.Trimesh) -> str:
    """Identical parts in the same orientation share one measurement (e.g. 40 identical screws)."""
    ext = m.bounds[1] - m.bounds[0]
    key = (round(float(abs(m.volume)) if m.is_watertight else -1.0, 0), *(round(float(e), 1) for e in ext), round(float(m.area), 0),
           len(m.faces))
    return hashlib.sha256(repr(key).encode()).hexdigest()[:16]


def _measure_one(job: tuple) -> dict:
    """One part's DFM measurement (a worker process may run it): the dict, or {'error': ...} for an unmeasurable part."""
    _sig, m, pull, draft_limits, cfg = job
    try:
        return analyse(m, pull, draft_limits, cfg).to_dict()
    except Exception as e:  # noqa: BLE001 - one unmeasurable part must not abort the whole plan; it is reported
        return {"error": f"MEASUREMENT_FAILED: {type(e).__name__}: {e}"}


def measure(glb: Path, part_nos: list[str], pull: str, draft_limits: list[float], cache_dir: Path | None) -> dict[str, dict | None]:
    data = glb.read_bytes()
    cfg = GeoConfig()
    key = hashlib.sha256(data + repr((CACHE_VERSION, pull, sorted(draft_limits), cfg)).encode()).hexdigest()[:24]
    if key in _MEM:
        cached = _MEM[key]
    else:
        f = cache_dir / f"{key}.json" if cache_dir else None
        cached = json.loads(f.read_text(encoding="utf-8")) if f and f.exists() else None
        if cached is None:
            progress.stage("Loading the part meshes from the model")
            meshes = load_glb_meshes(glb)
            if len(meshes) > MAX_PARTS:
                raise DfmError("TOO_MANY_PARTS", f"The model has {len(meshes)} parts; the production plan handles up to {MAX_PARTS}.",
                               "Plan sub-assemblies separately.")
            names = sorted(meshes)
            sigs: dict[str, str] = {}
            todo: list[tuple] = []                        # one measurement per distinct shape, in part-number order
            for no in names:
                m = meshes[no]
                if not len(m.faces) or not float(m.area) > 0:
                    continue
                sigs[no] = sig = _signature(m)
                if sig not in {t[0] for t in todo}:
                    todo.append((sig, m, pull, draft_limits, cfg))
            progress.stage("Measuring parts (draft, undercuts, sharp corners, wall)", len(todo))
            done = pmap(_measure_one, todo, on_done=progress.step)           # several cores; same results, same order (dronecad/parallel.py)
            by_sig = {t[0]: r for t, r in zip(todo, done)}
            cached = {}
            for no in names:
                m = meshes[no]
                if no not in sigs:
                    cached[no] = {"error": "MESH_EMPTY: the stored mesh has no triangles with area; the part cannot be measured."}
                    continue
                g = by_sig[sigs[no]]
                cached[no] = g if "error" in g else {**_moved(g, m.bounds[0]), "shape_key": shape_key(m)}
            if f:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(cached, sort_keys=True), encoding="utf-8")
        if len(_MEM) > 32:
            _MEM.pop(next(iter(_MEM)))
        _MEM[key] = cached
    return {no: cached.get(no) for no in part_nos}


def _moved(g: dict, lo) -> dict:
    """A copy of a shared measurement placed at this part's own position (identical parts differ by a translation)."""
    off = np.asarray(lo, float) - np.asarray(g["bbox_mm"][:3], float)
    if not np.any(np.abs(off) > 1e-6):
        return g
    sh = lambda p: [round(float(v + off[i % 3]), 2) for i, v in enumerate(p)]
    g = json.loads(json.dumps(g))
    g["bbox_mm"] = sh(g["bbox_mm"])
    for key in ("low_draft_regions", "undercut_regions"):
        for r in g["pull"].get(key) or []:
            r["centre_mm"], r["bbox_mm"] = sh(r["centre_mm"]), sh(r["bbox_mm"])
    sc = g.get("sharp_corners") or {}
    sc["locations_mm"] = [sh(x) for x in sc.get("locations_mm") or []]
    return g


def _split_geo(g: dict | None) -> tuple[dict | None, list[str]]:
    """(geometry or None, notes): a part whose measurement failed keeps no geometry and says why."""
    if g and "error" in g:
        return None, [f"Geometry could not be measured ({g['error']})."]
    return g, ([] if g else ["No mesh found for this part in the stored model."])


def _body_index(part_no: str) -> int | None:
    try:
        return int(part_no.rsplit("-B", 1)[1]) - 1
    except (IndexError, ValueError):
        return None


def upload_exclusions(up) -> dict[str, str]:
    """part_no -> reason for parts of a multi-body upload that must NOT be costed: open surfaces (no volume) and invalid bodies
    whose volume the person did not accept. They are listed as 'not costed', never as zero-cost or 'no feasible process' parts."""
    A = (up.ingest or {}).get("assembly") or {}
    bodies = A.get("bodies") or []
    conf = {b["index"]: b for b in ((up.confirm or {}).get("bodies") or [])}
    out = {}
    for p in up.parts:
        i = _body_index(p.part_no)
        bd = bodies[i] if i is not None and 0 <= i < len(bodies) else None
        if bd is None:
            continue
        if bd.get("kind") == "surface" or bd.get("status") == "OPEN_SURFACE":
            out[p.part_no] = (f"not costed: open surface ({bd.get('label')}, {bd.get('n_faces')} face(s), no thickness, encloses no volume); "
                              "close it or give it a thickness in CAD and re-import")
        elif not p.volume_trusted and bd.get("status") == "INVALID" and not (conf.get(i) or {}).get("accept_volume"):
            out[p.part_no] = (f"not costed: invalid body ({bd.get('label')} fails the B-rep validity check, volume not trusted); repair it in CAD "
                              "or accept its volume on the confirm page")
        elif bd.get("kind") == "solid" and not (bd.get("volume_mm3") or 0) > 0:
            out[p.part_no] = f"not costed: zero-volume body ({bd.get('label')})"
    return out


def upload_mirror_pairs(up) -> list[list[str]]:
    """Mirror pairs found by the assembly importer (reflection about any plane normal to X, Y or Z, inertia-checked), as part
    numbers of included parts. The importer's pairs are used because the generic bbox test assumes the plane is at Y = 0."""
    A = (up.ingest or {}).get("assembly") or {}
    by_idx = {_body_index(p.part_no): p.part_no for p in up.parts}
    return [[by_idx[mp["a"]], by_idx[mp["b"]]] for mp in A.get("mirror_pairs") or [] if mp["a"] in by_idx and mp["b"] in by_idx]


def upload_parts(up, glb: Path, pull: str, draft_limits, cache_dir) -> list[PartIn]:
    geo = measure(glb, [p.part_no for p in up.parts], pull, draft_limits, cache_dir) if glb.exists() else {}
    excl = upload_exclusions(up)
    out = []
    for p in up.parts:
        g, notes = _split_geo(geo.get(p.part_no))
        pf = getattr(p, "process_family", None)                 # a confirmed make process (e.g. 'machined') means the part is made
        out.append(PartIn(p.part_no, p.name, 1, p.material_id, False if pf and pf != "purchased" else None, g,
                          None if p.volume_m3 is None or not p.volume_trusted else p.volume_m3 * 1e6,
                          p.bbox_mm, p.part_class, notes, not_costed=excl.get(p.part_no)))
    return out


def design_parts(d, upload, glb: Path, pull: str, draft_limits, cache_dir, rs=None) -> list[PartIn]:
    """Every part of one aircraft for the production plan: a handed port part (WI-HAND-001, generate/handed.py) is its own row with its
    own part number; an identical mirrored part is one row with quantity x 2."""
    from .assembly_make import make_params
    from .balance_service import mirrored_fn
    from dronecad.generate.handed import aircraft_rows, mirror_bbox, port_name, rule_of
    mirrored = mirrored_fn(d.summary, upload.parts[0].part_no if upload and upload.parts else None)
    geo = measure(glb, [p.part_no for p in d.parts], pull, draft_limits, cache_dir) if glb.exists() else {}
    by_no = {p.part_no: p for p in d.parts}
    out = []
    for r in aircraft_rows(d.parts, mirrored, rule_of(rs)):
        p = by_no[r["model_part_no"]]
        g, gnotes = _split_geo(geo.get(p.part_no))            # a port part is measured on its starboard twin (mirror image: same geometry)
        if r["side"] == "both":
            notes = ["Mirror copy (port side) included in the quantity" + (f" (identical part, {r['rule_id']})." if r["rule_id"] else ".")]
        elif r["side"] == "starboard":
            notes = [f"Starboard (right) part; its handed port copy is {r['port_part_no']} ({r['rule_id']})."]
        elif r["side"] == "port":
            notes = [f"Port (left) handed part: mirror image of {r['mirror_of']}, own part number ({r['rule_id']}); measured on {r['mirror_of']}."]
        else:
            notes = []
        notes += gnotes
        mk = make_params(p)                                     # assembly Make: the person's confirmed technique for this body
        out.append(PartIn(r["part_no"], port_name(p.name) if r["side"] == "port" else p.name, r["qty"], p.material_id or None, bool(p.standard), g,
                          None if p.volume_m3 is None else p.volume_m3 * 1e6, mirror_bbox(p.bbox_mm) if r["side"] == "port" else p.bbox_mm, p.kind, notes,
                          prefer=tuple(mk.get("dfm_processes") or ()) if mk and mk.get("build") == "as_drawn" else ()))
    return out



def plan_for(parts: list[PartIn], rs, *, volume_per_month, prefer, material, assumptions, mirror_pairs=None) -> dict:
    progress.stage("Choosing processes and costing parts")
    return production_plan(parts, rs.dfm, rs, volume_per_month=volume_per_month, prefer=prefer, material=material, assumptions=assumptions,
                           mirror_pairs=mirror_pairs, family_mould_processes=family_mould_processes(rs))


def family_mould_processes(rs) -> set[str]:
    """DFM process ids whose moulding family rule (moulding.yaml family_mould_allowed) lets a mirror pair share one family mould."""
    M = getattr(rs, "moulding", None)
    out = set()
    for fam in ("injection", "foam", "composite"):
        T = getattr(M, fam, None) if M is not None else None
        if T is not None and getattr(T, "family_mould_allowed", False) and getattr(T, "dfm_process", None):
            out.add(T.dfm_process)
    return out


def draft_limits(rs) -> list[float]:
    return sorted({p.min_draft_deg for p in rs.dfm.processes if p.min_draft_deg > 0}) if rs.dfm else []


def write_package_files(pkg: Path, plan: dict | None, title: str, stored: dict | None = None, error: dict | None = None) -> bool:
    """production_plan.md / .csv / .json in a design package (idempotent) and their manifest hashes. A plan that cannot be
    computed is written as such (code, message, hint), never hidden. Returns False when there is no package."""
    from dronecad.dfm import DISCLAIMER
    from dronecad.dfm.report import plan_csv, plan_markdown
    if not pkg.exists():
        return False
    if plan is not None:
        (pkg / "production_plan.md").write_text(plan_markdown(plan, title, stored), encoding="utf-8")
        (pkg / "production_plan.csv").write_text(plan_csv(plan), encoding="utf-8")
        (pkg / "production_plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True), encoding="utf-8")
    else:
        (pkg / "production_plan.md").write_text(f"# Production plan - {title}\n\n**NOT COMPUTED** - {error['code']}: {error['message']} "
                                                f"{error['hint']}\n\n{DISCLAIMER}\n", encoding="utf-8")
        (pkg / "production_plan.json").write_text(json.dumps({"error": error}, indent=1, sort_keys=True), encoding="utf-8")
        (pkg / "production_plan.csv").unlink(missing_ok=True)
    mf = pkg / "manifest.json"
    if mf.exists():
        man = json.loads(mf.read_text(encoding="utf-8"))
        files = man.setdefault("files", {})
        for n in ("production_plan.md", "production_plan.csv", "production_plan.json"):
            if (pkg / n).exists():
                files[n] = hashlib.sha256((pkg / n).read_bytes()).hexdigest()
            else:
                files.pop(n, None)
        mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    return True
