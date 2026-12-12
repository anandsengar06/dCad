"""Master projects: a hierarchy of sub-projects with rolled-up numbers and one organised file vault.

Every file the system produces for a sub-project is classified into a fixed set of categories so a
complete UAV (hundreds of parts) keeps CAD, manufacturing files, exploded views, wireframes, nomenclature
and documents in one predictable place.
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from dronecad.app.db import Design, Project, Upload

CATEGORIES = [
    ("cad", "CAD models"), ("assembly", "Assembly"), ("exploded", "Exploded views"), ("wireframe", "Wireframe drawings"),
    ("nomenclature", "Nomenclature / BOM"), ("design_doc", "Design documents"), ("assembly_doc", "Assembly documents"),
    ("reference", "Sketches & reference images"), ("manufacturing", "Manufacturing files"), ("reports", "Checks & reports"), ("other", "Other"),
]
CAT_LABEL = dict(CATEGORIES)


def classify(rel: str) -> str:
    """Category of a file inside a design package, by path and name."""
    r = rel.lower().replace("\\", "/")
    name = r.rsplit("/", 1)[-1]
    if "exploded" in name:
        return "exploded"
    if "wireframe" in name or "3view" in name:
        return "wireframe"
    if name.startswith("nomenclature") or name.startswith("bom"):
        return "nomenclature"
    if name.startswith("design_document"):
        return "design_doc"
    if name.startswith("assembly_instructions") or name.startswith("assembly_document"):
        return "assembly_doc"
    if name.startswith("assembly") and name.endswith((".step", ".glb")):
        return "assembly"
    if r.startswith("parts/") and name.endswith((".step", ".stp")):
        return "cad"
    if r.startswith(("plates/", "print/", "cut/", "flat/", "hotwire/", "laser/", "layup/", "moulds/")) or name.endswith((".3mf", ".dxf", ".gcode", ".nc")) or r.startswith("parts/"):
        return "manufacturing"
    if name.startswith(("findings", "manifest", "readme", "print_sheet")) or name.endswith(".txt"):
        return "reports"
    return "other"


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "x"


def children(s, pid: int | None) -> list[Project]:
    q = s.query(Project).filter(Project.parent_id == pid) if pid is not None else s.query(Project).filter(Project.parent_id.is_(None))
    return q.order_by(Project.id).all()


def descendants(s, pid: int) -> list[Project]:
    out: list[Project] = []
    for c in children(s, pid):
        out.append(c)
        out.extend(descendants(s, c.id))
    return out


def would_cycle(s, pid: int, new_parent: int) -> bool:
    cur = new_parent
    seen = set()
    while cur is not None and cur not in seen:
        if cur == pid:
            return True
        seen.add(cur)
        p = s.get(Project, cur)
        cur = p.parent_id if p else None
    return False


def latest_design(s, pid: int) -> Design | None:
    return s.query(Design).filter(Design.project_id == pid, Design.status == "READY").order_by(Design.id.desc()).first()


def node(s, p: Project, rules) -> dict:
    """One tree node with own numbers and rolled-up numbers of the whole subtree. `rules` is the RuleManager.
    warn / fail are the review / fail counts of the latest READY design's checks PLUS its balance (CG) checks (the release gate's set,
    balance_service.check_counts). When the balance check could not be run the node says so (own.balance_not_checked = the error code)
    and total.balance_not_checked counts those designs in the subtree: they are never silently counted as zero findings."""
    from .balance_service import balance_check, check_counts
    active_ruleset = rules.active.ruleset_id
    kids = [node(s, c, rules) for c in children(s, p.id)]
    d = latest_design(s, p.id)
    own_mass = sum((x.mass_kg or 0) * x.qty for x in d.parts) if d else 0.0
    own_parts = sum(x.qty for x in d.parts) if d else 0
    cc = check_counts(d.findings, balance_check(s, d, rules)) if d else None
    n = {"id": p.id, "name": p.name, "code": p.code, "kind": p.kind, "description": p.description, "parent_id": p.parent_id,
         "uploads": len(p.uploads), "design": None if not d else {"id": d.id, "number": d.number, "method": d.method, "state": d.state,
                                                                "stale": bool(d.ruleset_id and d.ruleset_id != active_ruleset), "checks": cc},
         "own": {"parts": own_parts, "mass_kg": own_mass, "pass": cc["PASS"] if cc else 0, "warn": cc["WARN"] if cc else 0, "fail": cc["FAIL"] if cc else 0,
                 "balance_not_checked": cc["balance_code"] if cc and cc["balance"] == "not_checked" else None},
         "children": kids}
    n["total"] = {"subprojects": sum(1 + k["total"]["subprojects"] for k in kids),
                  "designs": (1 if d else 0) + sum(k["total"]["designs"] for k in kids),
                  "parts": own_parts + sum(k["total"]["parts"] for k in kids),
                  "mass_kg": own_mass + sum(k["total"]["mass_kg"] for k in kids),
                  "warn": n["own"]["warn"] + sum(k["total"]["warn"] for k in kids),
                  "fail": n["own"]["fail"] + sum(k["total"]["fail"] for k in kids),
                  "pass": n["own"]["pass"] + sum(k["total"]["pass"] for k in kids),
                  "balance_not_checked": int(n["own"]["balance_not_checked"] is not None) + sum(k["total"]["balance_not_checked"] for k in kids),
                  "checks_scope": "design + balance",
                  "stale": int(bool(n["design"] and n["design"]["stale"])) + sum(k["total"]["stale"] for k in kids)}
    return n


def vault_files(state_dir: Path, s, p: Project) -> list[dict]:
    """Every file of one project (not its children), classified. Paths are relative to the project's vault folder."""
    files: list[dict] = []
    for u in p.uploads:
        d = state_dir / "uploads" / str(u.id)
        if d.exists():
            for f in sorted(d.iterdir()):
                if f.is_file() and f.name.startswith("original"):
                    files.append({"category": "reference" if u.ext in (".png", ".jpg", ".jpeg", ".webp", ".pdf", ".svg", ".dxf") else "cad", "path": f"source/{u.filename}", "src": f, "size": f.stat().st_size, "design_id": None})
    d = latest_design(s, p.id)
    if d:
        base = state_dir / "designs" / str(d.id)
        pk = base / "package"
        if pk.exists():
            for f in sorted(pk.rglob("*")):
                if f.is_file():
                    rel = f.relative_to(pk).as_posix()
                    files.append({"category": classify(rel), "path": rel, "src": f, "size": f.stat().st_size, "design_id": d.id})
        if (base / "model.glb").exists():
            files.append({"category": "assembly", "path": "model.glb", "src": base / "model.glb", "size": (base / "model.glb").stat().st_size, "design_id": d.id})
    return files


def vault(state_dir: Path, s, p: Project) -> dict:
    """Vault of a master: for each project in the subtree, files grouped by category."""
    out = []
    for q in [p] + descendants(s, p.id):
        fl = vault_files(state_dir, s, q)
        cats = []
        for key, label in CATEGORIES:
            items = [{"path": f["path"], "size": f["size"], "design_id": f["design_id"], "project_id": q.id} for f in fl if f["category"] == key]
            if items:
                cats.append({"key": key, "label": label, "files": items})
        out.append({"project_id": q.id, "name": q.name, "code": q.code, "categories": cats, "files": len(fl)})
    return {"project_id": p.id, "projects": out, "files": sum(x["files"] for x in out)}


def master_zip(state_dir: Path, s, p: Project, rules) -> bytes:
    """<master>/<code-name>/<category>/<file> plus a combined nomenclature. Marked DRAFT: nothing here is released."""
    root = f"{slug(p.code or p.name)}-DRAFT"
    buf = io.BytesIO()
    rows = [["project", "code", "part_no", "name", "kind", "material", "qty", "mass_g_each", "mass_g_total"]]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for q in [p] + descendants(s, p.id):
            folder = f"{root}/{slug((q.code + '-' if q.code else '') + q.name)}"
            for f in vault_files(state_dir, s, q):
                z.write(f["src"], f"{folder}/{slug(f['category'])}/{f['path']}")
            d = latest_design(s, q.id)
            if d:
                for x in d.parts:
                    m = (x.mass_kg or 0) * 1000
                    rows.append([q.name, q.code, x.part_no, x.name, x.kind, x.material_id, x.qty, f"{m:.2f}", f"{m * x.qty:.2f}"])
        import csv
        sio = io.StringIO()
        csv.writer(sio).writerows(rows)
        z.writestr(f"{root}/MASTER_NOMENCLATURE.csv", sio.getvalue())
        tree = node(s, p, rules)
        z.writestr(f"{root}/README.txt",
                   "DRAFT / UNRELEASED master package. Generated from placeholder-rule designs unless every design shows a released rule set.\n"
                   "Rule-checked is not structurally analysed. This is not an airworthiness certification.\n"
                   f"Sub-projects: {tree['total']['subprojects']}  Designs: {tree['total']['designs']}  Parts: {tree['total']['parts']}  "
                   f"Mass estimate: {tree['total']['mass_kg'] * 1000:.0f} g  Out-of-date designs: {tree['total']['stale']}\n"
                   f"Checks (design + balance): {tree['total']['fail']} FAIL / {tree['total']['warn']} REVIEW"
                   + (f"  Balance not checked: {tree['total']['balance_not_checked']} design(s)" if tree['total']['balance_not_checked'] else "") + "\n")
    return buf.getvalue()
