"""Glue between stored uploads/designs and the pure DFM / production-plan module (dronecad.dfm). Reads the part meshes from
the stored model GLB (one node per part, metres -> mm), measures each distinct part once (cached by GLB hash + settings), and
builds the plan. Never changes geometry."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import trimesh

from dronecad.dfm import DfmError
from dronecad.dfm.geometry import GeoConfig, analyse
from dronecad.dfm.plan import PartIn, production_plan

MAX_PARTS = 2000
CACHE_VERSION = "dfm-geo-2"        # 2: + rotational (turned part) measurement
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


def measure(glb: Path, part_nos: list[str], pull: str, draft_limits: list[float], cache_dir: Path | None) -> dict[str, dict | None]:
    data = glb.read_bytes()
    cfg = GeoConfig()
    key = hashlib.sha256(data + repr((CACHE_VERSION, pull, sorted(draft_limits), cfg)).encode()).hexdigest()[:24]
    if key in _MEM:
        cached = _MEM[key]
    else:
        f = cache_dir / f"{key}.json" if cache_dir else None
        cached = json.loads(f.read_text()) if f and f.exists() else None
        if cached is None:
            meshes = load_glb_meshes(glb)
            if len(meshes) > MAX_PARTS:
                raise DfmError("TOO_MANY_PARTS", f"The model has {len(meshes)} parts; the production plan handles up to {MAX_PARTS}.",
                               "Plan sub-assemblies separately.")
            by_sig: dict[str, dict] = {}
            cached = {}
            for no in sorted(meshes):
                m = meshes[no]
                sig = _signature(m)
                if sig not in by_sig:
                    by_sig[sig] = analyse(m, pull, draft_limits, cfg).to_dict()
                cached[no] = _moved(by_sig[sig], m.bounds[0])
            if f:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(cached, sort_keys=True))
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


def upload_parts(up, glb: Path, pull: str, draft_limits, cache_dir) -> list[PartIn]:
    geo = measure(glb, [p.part_no for p in up.parts], pull, draft_limits, cache_dir) if glb.exists() else {}
    out = []
    for p in up.parts:
        g = geo.get(p.part_no)
        notes = [] if g else ["No mesh found for this part in the stored model."]
        out.append(PartIn(p.part_no, p.name, 1, p.material_id, None, g, None if p.volume_m3 is None or not p.volume_trusted else p.volume_m3 * 1e6,
                          p.bbox_mm, p.part_class, notes))
    return out


def design_parts(d, upload, glb: Path, pull: str, draft_limits, cache_dir) -> list[PartIn]:
    from .balance_service import mirrored_fn
    mirrored = mirrored_fn(d.summary, upload.parts[0].part_no if upload and upload.parts else None)
    geo = measure(glb, [p.part_no for p in d.parts], pull, draft_limits, cache_dir) if glb.exists() else {}
    out = []
    for p in d.parts:
        g = geo.get(p.part_no)
        q = int(p.qty or 1) * (2 if mirrored(p.part_no) else 1)
        notes = ["Mirror copy (port side) included in the quantity."] if mirrored(p.part_no) else []
        if not g:
            notes.append("No mesh found for this part in the stored model.")
        out.append(PartIn(p.part_no, p.name, q, p.material_id, bool(p.standard), g, None if p.volume_m3 is None else p.volume_m3 * 1e6,
                          p.bbox_mm, p.kind, notes))
    return out


def plan_for(parts: list[PartIn], rs, *, volume_per_month, prefer, material, assumptions) -> dict:
    return production_plan(parts, rs.dfm, rs, volume_per_month=volume_per_month, prefer=prefer, material=material, assumptions=assumptions)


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
        (pkg / "production_plan.md").write_text(plan_markdown(plan, title, stored))
        (pkg / "production_plan.csv").write_text(plan_csv(plan))
        (pkg / "production_plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True))
    else:
        (pkg / "production_plan.md").write_text(f"# Production plan - {title}\n\n**NOT COMPUTED** - {error['code']}: {error['message']} "
                                                f"{error['hint']}\n\n{DISCLAIMER}\n")
        (pkg / "production_plan.json").write_text(json.dumps({"error": error}, indent=1, sort_keys=True))
        (pkg / "production_plan.csv").unlink(missing_ok=True)
    mf = pkg / "manifest.json"
    if mf.exists():
        man = json.loads(mf.read_text())
        files = man.setdefault("files", {})
        for n in ("production_plan.md", "production_plan.csv", "production_plan.json"):
            if (pkg / n).exists():
                files[n] = hashlib.sha256((pkg / n).read_bytes()).hexdigest()
            else:
                files.pop(n, None)
        mf.write_text(json.dumps(man, indent=1, sort_keys=True))
    return True
