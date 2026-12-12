"""One Make for a whole airframe (multi-body assembly upload) -> one production pack (docs/ASSEMBLY_MAKE.md).

GET  /api/uploads/{uid}/make-plan?volume_per_month=   proposed process per body (technique, bought, build by generator or as drawn), why,
                                                      and the rule behind it; skipped / deleted bodies listed; no heavy geometry per request
POST /api/uploads/{uid}/make                          the person's confirmation (once) -> a new design version (method 'assembly') queued
                                                      as a background job; progress at /api/progress/design/{id}/make

The job (run_make, called by pipeline.generate_job) walks the bodies in file order. Per body:
  bought      BOM line only (standard part); no files are made for it
  generate    the body goes through the section generator of its technique exactly as a single design would (EPP moulded, print,
              composite, foam), placed back in the aircraft frame; the section's own package is kept under parts/<part no>/
  as drawn    the body as modelled: STEP + STL (+ 3MF for printed parts), DFM feasibility for the technique's processes. The
              geometry is never changed.
A body that fails is reported (code, message, hint) as a FAIL finding and a FAILED line in the BOM; the other bodies are still made.
Nothing here decides structure: rule checks only, not a structural analysis or an airworthiness certification.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import traceback
from pathlib import Path
from typing import Optional

import numpy as np
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field

from dronecad import progress
from dronecad.generate.model import joint_list

BOUGHT = "bought"
BUILDS = ("generate", "as_drawn")
CLASS_CACHE = "make_classes.json"
CLASS_CACHE_VERSION = 1
LIFTING_OR_BODY = ("wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage")
DISCLAIMER = ("Rule-checked against the configured rule set only; this is not a structural analysis or an airworthiness certification. "
              "State is DRAFT until a person approves a release.")
STATUS_WORDS = {"ready": "Ready", "needs_attention": "Needs attention", "failed": "Failed", "bought": "Bought", "skipped": "Skipped"}


class MakeError(Exception):
    def __init__(self, status: int, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.status, self.code, self.message, self.hint = status, code, message, hint

    def http(self) -> HTTPException:
        return HTTPException(self.status, {"code": self.code, "message": self.message, "hint": self.hint})


# ------------------------------------------------------------------ proposal
def _body_index(part_no: str) -> Optional[int]:
    try:
        return int(part_no.rsplit("-B", 1)[1].split("-")[0]) - 1
    except (IndexError, ValueError):
        return None


def body_classes(state_dir: Path, up, rs) -> dict[int, dict]:
    """Single-part classification (wing / tail / fuselage / component) of every closed body, from the cached ingest meshes. Cached in
    the upload folder by file hash, so a plan request does no geometry work after the first one."""
    from dronecad.geometry.analysis import analyse
    from .assembly_service import _meshes
    from .pipeline import ensure_upload_files, upload_dir
    d = upload_dir(state_dir, up.id)
    cf = d / CLASS_CACHE
    try:
        c = json.loads(cf.read_text(encoding="utf-8"))
        if c.get("sha256") == up.sha256 and c.get("version") == CLASS_CACHE_VERSION:
            return {int(k): v for k, v in c["classes"].items()}
    except (OSError, ValueError, KeyError):
        pass
    ensure_upload_files(state_dir, up.id)
    meshes = _meshes(state_dir, up, d, rs)
    out = {}
    for bd in up.ingest["assembly"]["bodies"]:
        m = meshes.get(bd["index"])
        if bd.get("kind") != "solid" or m is None or not len(m.faces) or bd["role"]["role"] in ("hardware", "spar_tube"):
            continue
        try:
            a = analyse(m, None, unit_scale=1.0)
            out[bd["index"]] = {"class": a.part_class, "confidence": a.confidence}
        except Exception as e:  # noqa: BLE001 - a body the analysis cannot read is simply not classified
            out[bd["index"]] = {"class": None, "confidence": "low", "error": str(e)[:200]}
    try:
        cf.write_text(json.dumps({"version": CLASS_CACHE_VERSION, "sha256": up.sha256, "classes": out}, sort_keys=True), encoding="utf-8")
    except OSError:
        pass
    return out


def _class_for(role: str, single: Optional[dict]) -> tuple[Optional[str], str, str]:
    """(technique part class, the single-part class it came from or '', source) for one body."""
    from dronecad.techniques.catalogue import ROLE_CLASS, UPLOAD_CLASS
    sc = (single or {}).get("class")
    if sc in LIFTING_OR_BODY:
        return UPLOAD_CLASS[sc], sc, "shape"
    if role in ROLE_CLASS:
        return ROLE_CLASS[role], "", "role"
    return "fittings", sc or "", "default"


def _extents(bd: dict) -> list[float]:
    e = bd.get("extents_mm")
    if not e and bd.get("bbox_mm"):
        b = bd["bbox_mm"]
        e = [abs(b[i + 3] - b[i]) for i in range(3)]
    return sorted((float(x) for x in (e or [0, 0, 0])), reverse=True)


def _mat_family(rs_eff, mid: Optional[str]) -> Optional[str]:
    if not mid:
        return None
    try:
        return str(rs_eff.material(mid).family).lower()
    except (StopIteration, AttributeError):
        return None


def _tech_families(rs, t) -> set[str]:
    fams = set()
    for mid in t.materials:
        try:
            fams.add(str(rs.material(mid).family).lower())
        except StopIteration:
            pass
    return fams


def _can_generate(t, cls: Optional[str], single: Optional[dict], bd: dict) -> tuple[bool, str]:
    if t is None:
        return False, "bought parts are not made"
    if t.generator_method == "definition_only":
        return False, f"DroneCAD has no generator for {t.label} yet"
    if cls not in t.generator_part_classes:
        return False, f"the {t.label} generator does not build {(cls or 'this').replace('_', ' ')} parts"
    if bd.get("kind") != "solid" or bd.get("status") not in ("OK", "REPAIRED"):
        return False, f"body is {bd.get('status')}, not a closed solid"
    if (single or {}).get("confidence") == "low" or (single or {}).get("class") not in LIFTING_OR_BODY:
        return False, "its shape was not recognised as a wing, tail or fuselage with enough confidence"
    return True, ""


def _inputs_hash(up, vpm: float, rows: list[dict], skipped: list, deleted: list) -> str:
    key = {"upload": up.id, "sha": up.sha256, "vpm": vpm, "rows": [(r["part_no"], r["role"], r["material_id"]) for r in rows],
           "skipped": [s["index"] for s in skipped], "deleted": [s["index"] for s in deleted],
           "confirmed_at": (up.confirm or {}).get("confirmed_at")}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]


LIFTING = ("wing", "horizontal_tail", "vertical_tail", "control_surface")


def pair_control_surfaces(rows: list[dict], bodies: list[dict], rule) -> dict[int, int]:
    """{control surface body index: host body index} by rule ING-CLS-CSB (ingest_classification.yaml control_surface_body), from the
    bounding boxes only (cheap: also used by the plan). Candidates are lifting bodies built by a generator; a body is the control surface
    of the LARGEST touching lifting body made with the same technique that is longer and wider by the rule's ratios. The final check
    (the two solids fuse into one: a shared hinge face) is made by the Make itself. Deterministic: bodies are taken largest first."""
    if rule is None:
        return {}
    by_i = {b["index"]: b for b in bodies}
    cand = [r for r in rows if r.get("build") == "generate" and (r.get("shape_class") or "") in LIFTING and by_i.get(r["index"], {}).get("bbox_mm")]
    cand.sort(key=lambda r: (-(_extents(by_i[r["index"]]) or [0])[0], r["index"]))
    tol = float(rule.contact_tolerance_mm)
    out: dict[int, int] = {}
    for k, r in enumerate(cand):
        e = _extents(by_i[r["index"]])
        b = by_i[r["index"]]["bbox_mm"]
        for h in cand[:k]:
            if h["index"] in out or h.get("choice") != r.get("choice") or (h.get("shape_class") == "control_surface"):
                continue
            eh, bh = _extents(by_i[h["index"]]), by_i[h["index"]]["bbox_mm"]
            if not (e[0] <= rule.max_span_ratio * eh[0] + 1e-9 and e[1] <= rule.max_chord_ratio * eh[1] + 1e-9):
                continue
            if all(b[a] <= bh[a + 3] + tol and bh[a] <= b[a + 3] + tol for a in range(3)):
                out[r["index"]] = h["index"]
                break
    return out


def _cs_rule(rs):
    ic = getattr(rs, "ingest_classification", None)
    return getattr(ic, "control_surface_body", None) if ic is not None else None


def propose(s, state_dir: Path, up, rs, volume_per_month: Optional[float] = None) -> dict:
    """The proposal for every body. Order of the reasons (first that applies wins):
    1. the person already tagged a process family for the body (techniques choice / confirm page)
    2. the confirmed role is one the in-house rule lists (TEC-MAKE-001, e.g. rib / plate) and the general rules below would buy it
       (no larger than the hardware size rule, or no technique in or near its volume window) -> made in-house with the nearest
       technique for its class that makes parts (never a purchased one)
    3. the confirmed role is hardware, or the body is no larger than the hardware size rule (DFM-ASM-001) -> bought
    4. the confirmed role is a spar tube -> bought (catalogue tube)
    5. the technique catalogue for the body's class and the volume, preferring a technique that uses the body's material family."""
    from dronecad.techniques.catalogue import evaluate
    from dronecad.geometry.assembly import ROLE_LABEL
    from . import body_skip
    from .materials_service import effective_rules
    if (up.ingest or {}).get("source_kind") != "assembly":
        raise MakeError(409, "NOT_AN_ASSEMBLY", f"'{up.filename}' is not a multi-body assembly.", "Use a build method for single sections.")
    if up.status != "READY" or not up.parts:
        raise MakeError(409, "ASSEMBLY_NOT_READY", f"upload {up.id} is {up.status}; the plan needs the confirmed bodies.", "Confirm the bodies first (Looks right).")
    tf = rs.techniques
    if tf is None:
        raise MakeError(409, "TECHNIQUES_RULES_MISSING", f"Rule set {rs.ruleset_id} has no techniques.yaml.", "Add config/rules/techniques.yaml through the rule approval flow.")
    vpm = float(volume_per_month) if volume_per_month is not None else float(tf.selection.default_volume_per_month_count)
    if not (0 < vpm <= 10_000_000) or vpm != vpm:
        raise MakeError(422, "BAD_VOLUME", f"volume_per_month must be between 0 and 10,000,000 (got {volume_per_month}).", "Give the expected aircraft per month, e.g. 1000.")
    rs_eff = effective_rules(s, rs)
    asm_rule = rs.dfm.assembly if rs.dfm else None
    hw_max = asm_rule.hardware_max_dimension_mm if asm_rule else 25.0
    mk_rule = getattr(tf, "make_defaults", None)
    in_house = set(mk_rule.in_house_roles) if mk_rule is not None else set()
    A = up.ingest["assembly"]
    st = body_skip.states(up)
    by_index = {_body_index(p.part_no): p for p in up.parts}
    singles = body_classes(state_dir, up, rs)
    evals: dict[str, list[dict]] = {}
    tech = {t.id: t for t in tf.techniques}
    rows, skipped, deleted = [], [], []
    from .remember_service import RULE_ID as REM_RULE, carried_make
    carried, rev_link = carried_make(s, up)              # choices confirmed to carry over from an earlier revision (docs/REMEMBER_DECISIONS.md)
    for bd in A["bodies"]:
        i = bd["index"]
        conf = ((up.confirm or {}).get("bodies") or [{}] * (i + 1))[i] if (up.confirm or {}).get("bodies") else {}
        name = conf.get("name") or bd["name"]
        if st[i]["deleted"]:
            deleted.append({"index": i, "label": bd["label"], "name": name})
            continue
        p = by_index.get(i)
        if not st[i]["include"] or p is None:
            skipped.append({"index": i, "label": bd["label"], "name": name, "role": conf.get("role") or bd["role"]["role"]})
            continue
        role = p.part_class
        single = singles.get(i)
        cls, scls, csrc = _class_for(role, single)
        if cls not in evals:
            evals[cls] = evaluate(rs, volume_per_month=vpm, part_class=cls)["techniques"]
        ev = evals[cls]
        mfam = _mat_family(rs_eff, p.material_id)
        ext = _extents(bd)
        options = [{"id": r["id"], "verdict": r["verdict"], "generator": _can_generate(tech[r["id"]], cls, single, bd)[0]}
                   for r in ev if r["verdict"] != "not_suitable" or cls in tech[r["id"]].applies_to]
        options = [o for o in options if cls in tech[o["id"]].applies_to]
        choice, reason, rule_id = None, "", None
        carry, carry_note = carried.get(i), ""
        if carry is not None:
            cc = carry.get("choice")
            if cc == BOUGHT or cc in [o["id"] for o in options]:
                choice, rule_id = cc, REM_RULE
                reason = (f"Same as revision {rev_link['source_rev']} ({carry.get('from_label')}): {carry.get('choice_label') or cc}, "
                          f"carried over and confirmed by {rev_link['confirmed_by']}.")
            else:
                carry_note = f"Revision {rev_link['source_rev']} used '{cc}', which is not possible for this body now; proposed again."
                carry = None
        pf = getattr(p, "process_family", None)
        if choice is not None:
            pass
        elif pf == "purchased":
            choice, reason, rule_id = BOUGHT, "Tagged as purchased by a person.", None
        elif pf:
            t = next((tech[o["id"]] for o in options if tech[o["id"]].process_family == pf), None) or next((t for t in tf.techniques if t.process_family == pf), None)
            if t is not None:
                choice, reason, rule_id = t.id, f"Process family '{pf}' chosen by a person for this body.", t.rule_id
        if choice is None and role in in_house:
            made = [r for r in ev if cls in tech[r["id"]].applies_to and tech[r["id"]].process_family != "purchased"]
            ok = [r for r in made if r["verdict"] != "not_suitable"]
            small = bool(ext) and ext[0] <= hw_max
            if made and (small or not ok):
                fit = [r for r in (ok or made) if mfam and mfam in _tech_families(rs, tech[r["id"]])]
                pick = (fit or ok or made)[0]
                t = tech[pick["id"]]
                choice, rule_id = t.id, mk_rule.rule_id
                why = (f"largest size {ext[0]:.0f} mm is within the hardware size rule ({asm_rule.rule_id if asm_rule else 'DFM-ASM-001'}, "
                       f"{hw_max:g} mm), which does not apply to this role" if small else
                       f"no technique is in or near its volume window at {vpm:g} per month, so the nearest one is proposed")
                reason = (f"{ROLE_LABEL.get(role, role)} is made in-house by default ({mk_rule.rule_id}): {why}. {t.label} ({t.rule_id}): "
                          f"{pick['verdict'].replace('_', ' ')} for {cls.replace('_', ' ')} parts at {vpm:g} aircraft per month"
                          + (f", and it uses {mfam} like the body's material" if pick in fit else "") + ".")
        if choice is None and (role == "hardware" or (ext and ext[0] <= hw_max)):
            choice = BOUGHT
            reason = (f"Confirmed role is rod / pin / hardware: a catalogue part." if role == "hardware" else
                      f"Largest size {ext[0]:.0f} mm is within the hardware size rule ({hw_max:g} mm): a catalogue part.")
            rule_id = asm_rule.rule_id if asm_rule else None
        if choice is None and role == "spar_tube":
            t = tech.get("purchased_tube_spar")
            choice, reason, rule_id = BOUGHT, "Confirmed role is a spar tube: bought as a catalogue tube.", (t.rule_id if t else None)
        if choice is None:
            ok = [r for r in ev if r["verdict"] != "not_suitable"]
            fit = [r for r in ok if mfam and mfam in _tech_families(rs, tech[r["id"]])]
            pick = (fit or ok or [None])[0]
            if pick is None:
                choice, reason = BOUGHT, f"No technique in the catalogue makes {cls.replace('_', ' ')} parts at {vpm:g} per month; listed as bought until you choose."
            else:
                t = tech[pick["id"]]
                choice, rule_id = t.id, t.rule_id
                reason = (f"{t.label}: {pick['verdict'].replace('_', ' ')} for {cls.replace('_', ' ')} parts at {vpm:g} aircraft per month"
                          + (f", and it uses {mfam} like the body's material" if pick in fit else "") + ".")
        t = tech.get(choice)
        can, why_not = _can_generate(t, cls, single, bd)
        if t is not None and t.process_family == "purchased":
            choice, can = BOUGHT, False
        build = None if choice == BOUGHT else ("generate" if can else "as_drawn")
        if carry is not None and choice != BOUGHT:
            if carry.get("build") == "as_drawn":
                build = "as_drawn"
            elif carry.get("build") == "generate" and not can:
                carry_note = f"Revision {rev_link['source_rev']} built it with DroneCAD; that is not possible now ({why_not}), so it is made as drawn."
        rows.append({"index": i, "label": bd["label"], "name": name, "part_no": p.part_no, "role": role, "role_label": ROLE_LABEL.get(role, role),
                     "part_class": cls, "shape_class": scls, "class_source": csrc, "material_id": p.material_id, "material_family": mfam,
                     "body_status": bd["status"], "extents_mm": [round(x, 1) for x in ext], "volume_cm3": bd.get("volume_cm3"),
                     "choice": choice, "process_family": "purchased" if choice == BOUGHT else t.process_family,
                     "choice_label": "Bought" if choice == BOUGHT else t.label, "build": build, "can_generate": can,
                     "generate_note": why_not if choice != BOUGHT and not can else "", "reason": reason, "rule_id": rule_id,
                     "options": [o["id"] for o in options], "generator_options": [o["id"] for o in options if o["generator"]],
                     "carried_from": None if carry is None else {"rev": rev_link["source_rev"], "upload_id": rev_link["source_upload_id"], "label": carry.get("from_label")},
                     "carry_note": carry_note})
    csr = _cs_rule(rs)
    pairs = pair_control_surfaces(rows, A["bodies"], csr)
    by_idx = {r["index"]: r for r in rows}
    for r in rows:
        h = by_idx.get(pairs.get(r["index"], -1))
        r["control_surface_of"] = None if h is None else {
            "index": h["index"], "label": h["label"], "part_no": h["part_no"], "rule_id": csr.rule_id, "rule_version": csr.version,
            "text": f"Control surface of {h['label']} ({h['name']}): made with it in the same Make (hinge and horn from the joint rules) if the two "
                    f"bodies share the hinge face ({csr.rule_id})."}
    counts = {"bodies": len(A["bodies"]), "parts": len(rows), "generate": sum(r["build"] == "generate" for r in rows),
              "as_drawn": sum(r["build"] == "as_drawn" for r in rows), "bought": sum(r["choice"] == BOUGHT for r in rows),
              "skipped": len(skipped), "deleted": len(deleted)}
    return {"upload_id": up.id, "filename": up.filename, "ruleset_id": rs.ruleset_id, "volume_per_month": vpm,
            "techniques": [{"id": t.id, "label": t.label, "process_family": t.process_family, "rule_id": t.rule_id,
                            "generator_method": t.generator_method} for t in tf.techniques],
            "parts": rows, "skipped": skipped, "deleted": deleted, "counts": counts,
            "revision": rev_link and {**rev_link, "carried": sum(1 for r in rows if r["carried_from"])},
            "plan_hash": _inputs_hash(up, vpm, rows, skipped, deleted), "disclaimer": DISCLAIMER}


class MakePartIn(BaseModel):
    part_no: str = Field(min_length=1, max_length=60)
    choice: str = Field(min_length=1, max_length=64, description="technique id or 'bought'")
    build: Optional[str] = Field(None, description="generate | as_drawn (made parts only); default: the proposal for that choice")


class MakeIn(BaseModel):
    confirmed_by: str = Field(min_length=1, max_length=100)
    volume_per_month: Optional[float] = None
    parts: list[MakePartIn] = Field(default_factory=list, description="changes to the proposal; parts not listed keep the proposal")
    plan_hash: Optional[str] = Field(None, description="the plan_hash of the proposal that was shown; a different current plan is refused (409)")


def confirmed_plan(plan: dict, body: MakeIn, rs) -> list[dict]:
    """The proposal with the person's changes applied and checked. Raises MakeError."""
    if body.plan_hash and body.plan_hash != plan["plan_hash"]:
        raise MakeError(409, "MAKE_PLAN_STALE", "The bodies, materials or skips changed since this plan was shown.", "Reload the plan and confirm again.")
    rows = {r["part_no"]: r for r in plan["parts"]}
    tech = {t.id: t for t in rs.techniques.techniques}
    seen = set()
    out = {k: dict(v) for k, v in rows.items()}
    for c in body.parts:
        if c.part_no in seen:
            raise MakeError(422, "PART_LISTED_TWICE", f"Part {c.part_no} is listed twice.", "List each part once.")
        seen.add(c.part_no)
        r = out.get(c.part_no)
        if r is None:
            raise MakeError(422, "PART_NOT_FOUND", f"Part {c.part_no} is not a part of this plan (skipped, deleted or unknown).",
                            "Use part numbers from GET /api/uploads/{id}/make-plan.")
        if c.choice != BOUGHT and c.choice not in r["options"]:
            raise MakeError(422, "UNKNOWN_CHOICE", f"'{c.choice}' is not a process for {r['label']} ({r['part_class'].replace('_', ' ')} part).",
                            f"Use one of: {', '.join(r['options'] + [BOUGHT])}.")
        if c.build is not None and c.build not in BUILDS:
            raise MakeError(422, "UNKNOWN_BUILD", f"build '{c.build}' is not known.", "Use generate or as_drawn.")
        t = tech.get(c.choice)
        if c.choice == BOUGHT or (t is not None and t.process_family == "purchased"):
            r.update({"choice": BOUGHT, "process_family": "purchased", "choice_label": "Bought", "build": None})
        else:
            gen_ok = c.choice in r["generator_options"]
            build = c.build or ("generate" if gen_ok else "as_drawn")
            if build == "generate" and not gen_ok:
                raise MakeError(422, "MAKE_CANNOT_GENERATE", f"{t.label} cannot generate {r['label']} ({r['part_class'].replace('_', ' ')}).",
                                "Choose 'as drawn' to make the body as modelled, or another process.")
            r.update({"choice": c.choice, "process_family": t.process_family, "choice_label": t.label, "build": build, "rule_id": t.rule_id})
        r["changed_by_person"] = True
    return [out[k] for k in sorted(out, key=lambda k: out[k]["index"])]


# ------------------------------------------------------------------ the job
def _M(R_asm, an) -> tuple[np.ndarray, np.ndarray]:
    """Rigid transform from a section's normalised frame back to the published assembly frame: p = R_asm Rn^T (q - tn)."""
    Rn, tn = np.asarray(an.rotation, float), np.asarray(an.translation_mm, float)
    M = R_asm @ Rn.T
    return M, -(M @ tn)


def _loc(M, v, loc):
    if not loc or len(loc) != 3:
        return loc
    return [round(float(x), 3) for x in (M @ np.asarray(loc, float) + v)]


def _finding(check, status, message, part_no=None, rule_id=None, rule_version=None, fix="", loc=None) -> dict:
    return {"check": check, "status": status, "message": message, "rule_id": rule_id, "rule_version": rule_version,
            "part_no": part_no, "location_mm": loc, "suggested_fix": fix}


def _section_options(rs, method: str, vpm: float) -> dict:
    o = {"components": None, "control_surfaces": None, "volume_per_month": vpm, "draft_fix": False, "quick_release": False,
         "printer_id": None, "material_id": None, "segments": None, "infill_pct": None}
    if method == "print":
        pr = rs.printer()
        o.update({"printer_id": pr.id, "material_id": pr.supported_materials[0]})
    return o


def as_drawn_tag(p) -> Optional[str]:
    """Process family of an as-drawn / bought part of an assembly Make (feature 'assembly_make'), else None (moulding / CNC adapters)."""
    for f in p.features or []:
        if (f.get("kind") if isinstance(f, dict) else getattr(f, "kind", None)) == "assembly_make":
            prm = f.get("params") if isinstance(f, dict) else f.params
            if prm.get("build") in ("as_drawn", "bought"):
                return prm.get("process_family")
    return None


def make_params(p) -> Optional[dict]:
    for f in p.features or []:
        if (f.get("kind") if isinstance(f, dict) else getattr(f, "kind", None)) == "assembly_make":
            return f.get("params") if isinstance(f, dict) else f.params
    return None


def run_make(s, state_dir: Path, d, up, rs) -> None:
    with progress.track("design", d.id, "make"):
        _run_make(s, state_dir, d, up, rs)


def _run_make(s, state_dir: Path, d, up, rs) -> None:
    import cadquery as cq
    from dronecad.generate.model import DesignResult, Feature, GenerationError, GenPart
    from dronecad.generate.orientation import tessellate
    from dronecad.geometry import assembly as asm
    from dronecad.geometry.analysis import analyse
    from dronecad.geometry.gltf import PartGeo, export_glb
    from dronecad.mass.rollup import PartMassInput, part_mass
    from .assembly_service import _meshes
    from .db import DesignPart
    from .materials_service import effective_rules
    from .orientation_service import apply_to_rt
    from .pipeline import _balance_into_package, _transform_shape, build_section, ensure_upload_files, original_path, upload_dir, write_section_package
    from .storage import get_store

    plan = (d.options or {}).get("assembly_make") or {}
    entries = sorted(plan.get("parts") or [], key=lambda e: e["index"])
    vpm = float(plan.get("volume_per_month") or 0) or None
    rs_eff = effective_rules(s, rs)
    tf = rs.techniques
    tech = {t.id: t for t in tf.techniques} if tf else {}
    procs = {p.id: p for p in rs.dfm.processes} if rs.dfm else {}
    ensure_upload_files(state_dir, up.id)
    ud = upload_dir(state_dir, up.id)
    A = up.ingest["assembly"]
    progress.stage("Loading the bodies")
    meshes = _meshes(state_dir, up, ud, rs)
    c = up.confirm or {}
    R = np.array(A["axes"]["rotation_to_aircraft"], float) if c.get("apply_orientation") else np.eye(3)
    R, _ = apply_to_rt(s, up, R)
    zero = np.zeros(3)
    parts_by_no = {p.part_no: p for p in up.parts}
    raw = None

    def raw_body(i: int):
        nonlocal raw
        if raw is None:
            src = original_path(state_dir, up)
            _, raw, _ = asm.read_with_names(src, src.suffix.lower())
        return raw[i]

    out = ud.parent.parent / "designs" / str(d.id)
    pkg = out / "package"
    if pkg.exists():
        shutil.rmtree(pkg)
    (pkg / "parts").mkdir(parents=True)
    meta = {"design_label": f"{up.project.name} / design v{d.number} (airframe {up.filename})", "ruleset_id": rs.ruleset_id,
            "placeholder_files": list(rs.placeholder_files), "method": "assembly", "design_id": d.id}

    gen_parts: list = []           # GenPart in the published frame (documents, BOM workbook, assembly.step)
    stored: list = []
    findings: list[dict] = []
    status_rows: list[dict] = []
    geos: list = []
    as_drawn_dfm: list[tuple] = []  # (part_no, technique, status row)
    notes: list[str] = []

    def add_part(gp, extra_params: dict, shape_pub, mesh_pub):
        vol_fb, cen_fb = extra_params.pop("_volume_m3", None), extra_params.pop("_centroid_m", None)
        bb = mesh_pub.bounds if mesh_pub is not None and len(mesh_pub.vertices) else None
        vol = shape_pub.Volume() if shape_pub is not None else None
        cen = shape_pub.Center() if shape_pub is not None else None
        feats = [f.to_dict() if hasattr(f, "to_dict") else f for f in gp.features]
        feats.append({"kind": "assembly_make", "rule_id": extra_params.get("rule_id") or "", "rule_version": extra_params.get("rule_version") or 0,
                      "params": {k: v for k, v in extra_params.items() if k not in ("rule_id", "rule_version")}, "location_mm": None})
        dp = DesignPart(design_id=d.id, part_no=gp.part_no, name=gp.name[:300], kind=gp.kind[:30], material_id=gp.material_id or "",
                        material_rule_id=gp.material_rule_id, process=gp.process[:20], standard=gp.standard, qty=gp.qty, mass_kg=gp.mass_kg,
                        mass_note=(gp.mass_note or "")[:500], volume_m3=(vol * 1e-9 if vol and vol > 0 else vol_fb),
                        centroid_m=[cen.x * 1e-3, cen.y * 1e-3, cen.z * 1e-3] if cen is not None else cen_fb,
                        bbox_mm=[round(float(x), 3) for x in bb.flatten()] if bb is not None else None, features=feats, orientation=gp.orientation)
        s.add(dp)
        stored.append(dp)
        gen_parts.append(gp)
        if mesh_pub is not None and len(mesh_pub.faces):
            geos.append(PartGeo(gp.part_no, mesh_pub, None, {"kind": gp.kind, "process": gp.process, "material": gp.material_id,
                                                              "body": extra_params.get("label"), "build": extra_params.get("build")}))

    def mass_of(p):
        mi = PartMassInput(p.part_no, p.name, p.volume_m3, tuple(p.centroid_m) if p.centroid_m else None, p.material_id, p.volume_trusted)
        n = part_mass(mi, rs_eff)
        return n.mass_kg, n.note, n.material_rule_id

    # control surfaces modelled as their own bodies are made WITH their wing / tail (ING-CLS-CSB): hosts first, their control surfaces after
    csr = _cs_rule(rs)
    cs_of = pair_control_surfaces(entries, A["bodies"], csr)
    host_cs: dict[int, list[dict]] = {}
    for e_ in entries:
        if e_["index"] in cs_of:
            host_cs.setdefault(cs_of[e_["index"]], []).append(e_)
    made_cs: dict[int, dict] = {}       # control surface body index -> {"host": host entry, "parts": [...], "error": ...}
    order = sorted(entries, key=lambda e_: (e_["index"] in cs_of, e_["index"]))

    def one_solid(i: int, label: str):
        rb = raw_body(i)
        sh = cq.Shape.cast(rb.shape)
        sols = sh.Solids() if rb.source_type == "SOLID" else []
        if not sols:
            b = asm.analyse_body(i, rb, asm.thresholds(rs))
            sols = cq.Shape.cast(b.shape).Solids() if getattr(b, "shape", None) is not None else []
        if len(sols) != 1:
            raise GenerationError("MAKE_NOT_ONE_SOLID", f"{label} is not one closed solid ({len(sols)} solids).",
                                  "Make it as drawn, or fix the body in CAD.")
        return sols[0]

    def cs_spec(cs_n, name: str) -> dict:
        """Control surface outline (span y, aft x) in the host's generator frame, from the body as drawn: its front edge is the hinge line."""
        from dronecad.generate import geom as _g
        m = tessellate(cs_n, 0.05)
        y0, y1 = float(m.bounds[0][1]), float(m.bounds[1][1])
        dy = min(1.0, 0.01 * (y1 - y0))                               # slice just inside each end (a slice exactly on the end face can miss)
        a, b = _g.slice_polygon(m, y0 + dy).bounds, _g.slice_polygon(m, y1 - dy).bounds
        return {"name": name, "polygon_mm": [[round(y0, 3), round(a[0], 3)], [round(y1, 3), round(b[0], 3)], [round(y1, 3), round(b[2], 3)], [round(y0, 3), round(a[2], 3)]]}

    for k, e in enumerate(progress.each(order, "Making the parts"), 1):
        i, label, pno = e["index"], e["label"], e["part_no"]
        build = e.get("build") or ("bought" if e["choice"] == BOUGHT else "as_drawn")
        if e["choice"] == BOUGHT:
            build = "bought"
        t = tech.get(e["choice"])
        base = {"index": i, "label": label, "name": e["name"], "part_no": pno, "choice": e["choice"], "choice_label": e.get("choice_label"),
                "build": build, "process_family": e.get("process_family"), "material_id": e.get("material_id"), "parts": [], "error": None}
        try:
            if i in cs_of and i in made_cs:                           # made with its wing / tail in the host's generator pass
                mc = made_cs[i]
                base["made_with"] = {"label": mc["host"]["label"], "part_no": mc["host"]["part_no"], "rule_id": csr.rule_id}
                if mc.get("error"):
                    raise GenerationError("MAKE_HOST_FAILED", f"{label} is the control surface of {mc['host']['label']} and is made with it, which failed "
                                          f"({mc['error']['code']}).", "Fix the wing / tail first; see its line.")
                base["parts"] = list(mc["parts"])
                base["files"] = [f"parts/{mc['host']['part_no']}/"]
                findings.append(_finding("asm.control_surface", "PASS", f"{label} ({e['name']}) is the control surface of {mc['host']['label']} and was made "
                                         f"with it in the same Make as {', '.join(mc['parts'][:1]) or '-'}: hinge line at its front edge as drawn, hinge gap, "
                                         f"hinge and horn from the joint rules ({csr.rule_id}).", pno, csr.rule_id, csr.version))
                status_rows.append(base)
                continue
            p = parts_by_no.get(pno)
            if p is None:
                raise GenerationError("PART_GONE", f"{label} is no longer a part of the upload (skipped, deleted or re-published).",
                                      "Open the plan again and Make a new version.")
            bd = A["bodies"][i]
            params = {"label": label, "body_index": i, "build": build, "process_family": base["process_family"], "technique_id": t.id if t else None,
                      "dfm_processes": list(t.dfm_processes) if t else [], "role": p.part_class,
                      "rule_id": (t.rule_id if t else (rs.dfm.assembly.rule_id if rs.dfm else "")), "rule_version": (t.version if t else (rs.dfm.assembly.version if rs.dfm else 0))}
            if build in ("bought", "as_drawn"):
                mesh = meshes[i].copy()
                if len(mesh.vertices):
                    mesh.vertices = mesh.vertices @ R.T
                shape = _transform_shape(cq.Shape.cast(raw_body(i).shape), 1.0, R, zero)
                kg, note, mrule = mass_of(p)
                gp = GenPart(pno, f"{label} {e['name']}", ("spar_tube" if p.part_class == "spar_tube" else "hardware") if build == "bought" else p.part_class,
                             shape, p.material_id or "", "purchased" if build == "bought" else (t.process_family if t else "as_drawn"),
                             standard=build == "bought", mass_kg=kg, mass_note=note if kg is None else f"as drawn: {note}", material_rule_id=mrule)
                trusted = bd["kind"] == "solid" and p.volume_trusted
                add_part(gp, {**params, "_volume_m3": p.volume_m3 if trusted else None, "_centroid_m": p.centroid_m}, shape if trusted else None, mesh)
                base["parts"] = [pno]
                if kg is None:
                    findings.append(_finding("asm.mass", "WARN", f"{label}: mass unknown ({note}) - left out of the mass total.", pno,
                                             fix="Assign a material on the Materials step; close open surfaces in CAD."))
                if build == "as_drawn":
                    files = []
                    cq.exporters.export(cq.Workplane(obj=shape), str(pkg / "parts" / f"{pno}.step"), exportType="STEP")
                    files.append(f"parts/{pno}.step")
                    m = tessellate(shape, 0.02)
                    m.export(pkg / "parts" / f"{pno}.stl")
                    files.append(f"parts/{pno}.stl")
                    if t is not None and t.process_family == "printed":
                        from dronecad.export.threemf import write_3mf
                        write_3mf(pkg / "parts" / f"{pno}.3mf", [(pno, np.asarray(m.vertices), np.asarray(m.faces))], title=f"{label} {e['name']} (as drawn)")
                        files.append(f"parts/{pno}.3mf")
                    base["files"] = files
                    if bd.get("kind") != "solid" or bd.get("status") == "OPEN_SURFACE":
                        findings.append(_finding("asm.not_makeable", "FAIL", f"{label} is an open surface: it has no thickness and cannot be made as drawn.",
                                                 pno, fix="Close it or give it a thickness in CAD and import again, or skip the body."))
                    elif bd.get("status") == "INVALID":
                        findings.append(_finding("asm.not_makeable", "FAIL", f"{label} fails the B-rep validity check; its geometry is carried as drawn but cannot be trusted.",
                                                 pno, fix="Repair it in CAD and import again."))
                    as_drawn_dfm.append((pno, t, base))
            else:   # generate
                sol = one_solid(i, label)
                single_cls = e.get("shape_class") or None
                an = analyse(tessellate(sol, 0.05), single_cls, unit_scale=1.0)
                nsol = _transform_shape(sol, 1.0, np.array(an.rotation), np.array(an.translation_mm))
                o = _section_options(rs, t.generator_method, vpm or 0)
                specs, joined = [], []
                for ce in host_cs.get(i, []):                         # its control surface bodies: fused into the section, cut again by the generator
                    try:
                        cs_n = _transform_shape(one_solid(ce["index"], ce["label"]), 1.0, np.array(an.rotation), np.array(an.translation_mm))
                        fused = nsol.fuse(cs_n).clean()
                        fs = fused.Solids()
                        if len(fs) != 1:
                            raise GenerationError("CS_BODY_NOT_JOINED", f"{ce['label']} touches {label} but the two bodies do not share a hinge face "
                                                  f"(they fuse into {len(fs)} solids).", "Model the control surface touching the wing along its hinge line, or make it on its own.")
                        spec = cs_spec(cs_n, f"{ce['label']} {ce['name']}")
                        nsol = fs[0]
                        specs.append(spec)
                        joined.append(ce)
                    except GenerationError as cx:                     # made on its own instead (as before), with the reason
                        cs_of.pop(ce["index"], None)
                        findings.append(_finding("asm.control_surface", "WARN", f"{ce['label']} ({ce['name']}) looks like a control surface of {label} but is made on its "
                                                 f"own: {cx.code}: {cx.message}", ce["part_no"], csr.rule_id if csr else None, csr.version if csr else None, cx.hint))
                if specs:
                    o["control_surfaces"] = specs
                try:
                    res = build_section(t.generator_method, nsol, tessellate(nsol, 0.05), rs, pno, single_cls or "wing", o)
                except GenerationError as gx:
                    for n_, ce in enumerate(joined, 1):
                        made_cs[ce["index"]] = {"host": e, "parts": [], "error": gx.to_dict()}
                    raise
                cs_parts: set[str] = set()
                for n_, ce in enumerate(joined, 1):
                    cno = f"{pno}-CS{n_:02d}"
                    own = sorted(gp.part_no for gp in res.parts if gp.part_no == cno or gp.part_no.startswith(cno + "-"))
                    made_cs[ce["index"]] = {"host": e, "parts": own}
                    cs_parts |= set(own)
                if joined:
                    notes.append(f"{label}: {len(joined)} control surface bod{'y' if len(joined) == 1 else 'ies'} ({', '.join(c['label'] for c in joined)}) made with it "
                                 f"in the same Make ({csr.rule_id}).")
                sub = pkg / "parts" / pno
                write_section_package(t.generator_method, sub, res, rs, {**meta, "design_label": f"{meta['design_label']} - {label} {e['name']}",
                                                                          "method": t.generator_method}, o, need_spar=single_cls != "fuselage")
                M, v = _M(R, an)
                for gp in res.parts:
                    gp.shape = _transform_shape(gp.shape, 1.0, M, v)
                    for f in gp.features:
                        f.location_mm = _loc(M, v, f.location_mm)
                    gp.name = f"{label} {gp.name}"
                    gp.orientation = None
                    add_part(gp, dict(params), gp.shape, tessellate(gp.shape, 0.05))
                for f in res.findings:
                    fd = f.to_dict()
                    fd["location_mm"] = _loc(M, v, fd.get("location_mm"))
                    fd["part_no"] = fd.get("part_no") or pno
                    fd["message"] = f"{label}: {fd['message']}"
                    findings.append(fd)
                notes += [f"{label}: {n}" for n in res.notes]
                base["parts"] = [gp.part_no for gp in res.parts if gp.part_no not in cs_parts]   # the control surface parts are listed on their own body
                base["files"] = [f"parts/{pno}/"]
        except GenerationError as ex:
            base["error"] = ex.to_dict()
        except Exception as ex:  # noqa: BLE001 - one body must never stop the others; the reason is reported
            import logging
            logging.getLogger(__name__).error("assembly make %s crashed: %s", label, traceback.format_exc())
            base["error"] = {"code": "INTERNAL", "message": f"Unexpected error while making {label}: {ex}", "hint": "This is a bug; please report it with the file."}
        if base["error"]:
            # the body is still shown in the model so the gap is visible
            if i in meshes and len(meshes[i].faces):
                m = meshes[i].copy()
                m.vertices = m.vertices @ R.T
                geos.append(PartGeo(pno, m, None, {"kind": "failed", "process": "", "material": "", "body": label, "build": "failed"}))
            er = base["error"]
            findings.append(_finding("assembly.make_failed", "FAIL", f"{label} ({e['name']}) was not made - {er['code']}: {er['message']}", pno,
                                     t.rule_id if t else None, t.version if t else None, er.get("hint", "")))
        status_rows.append(base)

    status_rows.sort(key=lambda r: r["index"])                       # file order, whatever order the bodies were made in

    # ---- DFM of the as-drawn parts against their technique's processes (measured from the model, cached by mesh)
    progress.stage("Checking the as-drawn parts")
    glb = out / "model.glb"
    out.mkdir(parents=True, exist_ok=True)
    geos.sort(key=lambda g: g.part_no)
    export_glb(geos, glb)
    if as_drawn_dfm and rs.dfm:
        from dronecad.dfm.plan import PartIn, feasibility
        from .production_service import _split_geo, draft_limits, measure
        geo = measure(glb, [x[0] for x in as_drawn_dfm], "auto", draft_limits(rs), state_dir / "dfm_cache")
        dp_by = {dp.part_no: dp for dp in stored}
        for pno, t, base in as_drawn_dfm:
            dp = dp_by[pno]
            g, _ = _split_geo(geo.get(pno))
            pin = PartIn(pno, dp.name, 1, dp.material_id or None, False, g, None if dp.volume_m3 is None else dp.volume_m3 * 1e6, dp.bbox_mm, dp.kind)
            pids = [x for x in (t.dfm_processes if t else []) if x in procs]
            if not pids or g is None:
                findings.append(_finding("asm.process_not_checked", "WARN", f"{base['label']}: {('no measurable model' if g is None else 'no DFM process rule for ' + (t.label if t else 'this process'))}; "
                                         "the part is carried as drawn without a process check.", pno, t.rule_id if t else None, t.version if t else None,
                                         "Review the part with the supplier, or choose a process that has DFM rules."))
                base["dfm"] = None
                continue
            best = None
            for pid in pids:
                stt, fnd, _facts = feasibility(pin, procs[pid])
                rank = {"feasible": 0, "feasible_with_changes": 1, "infeasible": 2}[stt]
                if best is None or rank < best[0]:
                    best = (rank, pid, stt, fnd)
            _, pid, stt, fnd = best
            base["dfm"] = {"process": pid, "status": stt}
            for f in fnd:
                f = dict(f)
                f["message"] = f"{base['label']} (as drawn, {pid}): {f['message']}"
                findings.append({k: f.get(k) for k in ("check", "status", "message", "rule_id", "rule_version", "part_no", "location_mm", "suggested_fix")})
            if stt == "feasible":
                findings.append(_finding("dfm.process", "PASS", f"{base['label']}: feasible as drawn for {pid}.", pno, procs[pid].rule_id, procs[pid].version))
    elif as_drawn_dfm:
        for pno, t, base in as_drawn_dfm:
            findings.append(_finding("asm.process_not_checked", "WARN", f"{base['label']}: rule set has no dfm_processes.yaml; carried as drawn without a process check.", pno))

    # ---- assembly-level checks
    progress.stage("Assembly checks")
    made_labels = {r["label"] for r in status_rows}
    by_label = {r["label"]: r["part_no"] for r in status_rows}
    for f in A.get("findings") or []:
        if f.get("check") != "assembly.interference" or f.get("status") != "FAIL":
            continue
        labels = set(re.findall(r"\bB\d{3}\b", f.get("message", "")))
        if labels and labels <= made_labels:
            ff = _finding(f["check"], f["status"], f["message"], by_label.get(sorted(labels)[0]), f.get("rule_id"), f.get("rule_version"),
                          f.get("suggested_fix", ""), f.get("location_mm"))
            if ff["location_mm"] is not None:
                ff["location_mm"] = _loc(R, zero, ff["location_mm"])
            findings.append(ff)
    known = [dp.mass_kg * dp.qty for dp in stored if dp.mass_kg is not None]
    made_kg = sum(dp.mass_kg * dp.qty for dp in stored if dp.mass_kg is not None and not dp.standard)
    bought_kg = sum(dp.mass_kg * dp.qty for dp in stored if dp.mass_kg is not None and dp.standard)
    unknown = [dp.part_no for dp in stored if dp.mass_kg is None]
    tb = rs.mass_budget.total_budget if getattr(rs, "mass_budget", None) else None
    if tb is not None:
        tot_g = sum(known) * 1000
        lim = tb.max_empty_mass_g * (1 + tb.tolerance_pct / 100.0)
        stt = "FAIL" if tot_g > lim else ("WARN" if unknown or tot_g > tb.max_empty_mass_g else "PASS")
        findings.append(_finding("mass.total_budget", stt, f"Made parts total {tot_g:.0f} g against the budget {tb.max_empty_mass_g:g} g (+{tb.tolerance_pct:g}% tolerance)"
                                 + (f"; {len(unknown)} part(s) without a mass are not counted, so this is a lower bound" if unknown else "") + ".",
                                 None, tb.rule_id, tb.version, "Reduce mass or review the budget with engineering." if stt != "PASS" else ""))
    sk = plan.get("skipped") or []
    if sk:
        findings.append(_finding("assembly.skipped", "WARN", f"{len(sk)} bod{'y' if len(sk) == 1 else 'ies'} skipped, not in the pack: "
                                 f"{', '.join(x['label'] for x in sk[:30])}{' ...' if len(sk) > 30 else ''}.", fix="Include them again on the Bodies step if they are needed."))
    findings.append(_finding("analysis.structural", "WARN", "No structural, flutter or airworthiness analysis has been performed; the pack is rule-checked only.",
                             fix="Engineering must assess structure and airworthiness separately."))
    findings.sort(key=lambda f: ({"FAIL": 0, "WARN": 1, "PASS": 2}.get(f["status"], 3), f.get("part_no") or "", f["check"], f["message"]))

    # ---- per-part status
    fails = {}
    warns = {}
    for f in findings:
        if f.get("part_no"):
            pn = f["part_no"]
            if f["status"] == "FAIL":
                fails[pn] = fails.get(pn, 0) + 1
            elif f["status"] == "WARN":
                warns[pn] = warns.get(pn, 0) + 1
    for r in status_rows:
        own = set(r["parts"]) | {r["part_no"]}
        nf, nw = sum(fails.get(x, 0) for x in own), sum(warns.get(x, 0) for x in own)
        r["fail"], r["warn"] = nf, nw
        r["status"] = "failed" if r["error"] else ("bought" if r["build"] == "bought" else ("needs_attention" if nf else "ready"))
    counts = {k: sum(r["status"] == k for r in status_rows) for k in ("ready", "needs_attention", "failed", "bought")}
    counts["skipped"] = len(sk)
    counts["deleted"] = len(plan.get("deleted") or [])
    fcount = {k: sum(1 for f in findings if f["status"] == k) for k in ("PASS", "WARN", "FAIL")}
    summary = {"method": "assembly", "parts_count": len(stored), "bodies_made": len(status_rows) - counts["failed"],
               "printed_mass_kg": made_kg, "made_mass_kg": made_kg, "purchased_mass_kg": bought_kg, "panel_mass_kg": made_kg + bought_kg,
               "mass_unknown_parts": len(unknown), "plates": 0, "findings": fcount, "infill_pct": None, "segments": None, "cuts_y_mm": [],
               "printer_id": None, "material_id": None,
               "assembly_make": {"counts": counts, "volume_per_month": vpm,
                                 "parts": [{k: r.get(k) for k in ("index", "label", "name", "part_no", "choice", "choice_label", "build", "process_family",
                                                                  "material_id", "status", "fail", "warn", "parts", "error", "dfm", "files", "made_with")} for r in status_rows],
                                 "skipped": sk, "deleted": plan.get("deleted") or []},
               "joints": joint_list(gen_parts)}       # joints the generators of the made bodies created (generate/model.py)
    d.summary, d.findings, d.notes, d.plates = summary, findings, notes, []
    s.flush()

    # ---- the pack
    progress.stage("Writing the production pack")
    _write_pack(pkg, d, up, rs, meta, gen_parts, findings, notes, summary, status_rows, sk, plan)
    _balance_into_package(pkg, d, up, stored, rs)
    _manifest(pkg, meta)
    get_store().sync_up(out, f"designs/{d.id}")


def _bom_rows(stored_by: dict, status_rows: list[dict]) -> list[list]:
    rows = []
    for r in status_rows:
        if r["error"]:
            rows.append([r["part_no"], f"{r['label']} {r['name']}", 1, "", "FAILED", r["build"], r.get("choice_label") or "", r.get("process_family") or "",
                         r.get("material_id") or "", "", "", "", f"{r['error']['code']}: {r['error']['message']}"])
            continue
        for pn in r["parts"]:
            dp = stored_by[pn]
            st = "bought" if dp.standard else r["status"]
            rows.append([dp.part_no, dp.name, dp.qty, dp.kind, STATUS_WORDS.get(st, st), r["build"], r.get("choice_label") or "", dp.process,
                         dp.material_id, dp.material_rule_id or "", "" if dp.mass_kg is None else f"{dp.mass_kg * 1000:.2f}",
                         "" if dp.mass_kg is None else f"{dp.mass_kg * dp.qty * 1000:.2f}", dp.mass_note])
    return rows


def _write_pack(pkg: Path, d, up, rs, meta, gen_parts, findings, notes, summary, status_rows, skipped, plan) -> None:
    import cadquery as cq
    from dronecad.export.documents import write_documents
    from dronecad.export.package import write_bom_xlsx
    from dronecad.generate.model import DesignResult, Finding
    stored_by = {dp.part_no: dp for dp in d.parts}
    with (pkg / "bom.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_no", "name", "qty", "kind", "status", "build", "process_choice", "process", "material", "material_rule_id",
                    "mass_each_g", "mass_total_g", "mass_basis"])
        for row in _bom_rows(stored_by, status_rows):
            w.writerow(row)
        known = [dp for dp in d.parts if dp.mass_kg is not None]
        w.writerow(["TOTAL (parts with a known mass)", "", "", "", "", "", "", "", "", "", "", f"{sum(x.mass_kg * x.qty for x in known) * 1000:.2f}", ""])
    with (pkg / "parts_status.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["body", "part_no", "name", "status", "build", "process_choice", "process_family", "material", "fail", "warn", "parts", "files", "error_code", "error_message", "hint"])
        for r in status_rows:
            er = r["error"] or {}
            w.writerow([r["label"], r["part_no"], r["name"], STATUS_WORDS.get(r["status"], r["status"]), r["build"], r.get("choice_label") or "",
                        r.get("process_family") or "", r.get("material_id") or "", r.get("fail", 0), r.get("warn", 0), " ".join(r["parts"]),
                        " ".join(r.get("files") or []), er.get("code", ""), er.get("message", ""), er.get("hint", "")])
        for x in skipped:
            w.writerow([x["label"], "", x["name"], "Skipped", "", "", "", "", 0, 0, "", "", "", "skipped by a person; not in the pack", ""])
    with (pkg / "findings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["status", "check", "rule_id", "rule_version", "part_no", "location_mm", "message", "suggested_fix"])
        for x in findings:
            w.writerow([x["status"], x["check"], x.get("rule_id") or "", x.get("rule_version") or "", x.get("part_no") or "", x.get("location_mm") or "",
                        x["message"], x.get("suggested_fix") or ""])
    (pkg / "assembly_make.json").write_text(json.dumps({"design": {k: meta[k] for k in ("design_label", "ruleset_id", "design_id")},
                                                        "confirmed_by": plan.get("confirmed_by"), "volume_per_month": plan.get("volume_per_month"),
                                                        "plan": [{k: e.get(k) for k in ("index", "label", "part_no", "choice", "build", "process_family", "rule_id",
                                                                                         "reason", "changed_by_person")} for e in sorted(plan.get("parts") or [], key=lambda e: e["index"])],
                                                        "result": summary["assembly_make"]}, indent=1, sort_keys=True), encoding="utf-8")
    ok = [gp for gp in gen_parts]
    if ok:
        comp = cq.Compound.makeCompound([gp.shape for gp in ok])
        cq.exporters.export(cq.Workplane(obj=comp), str(pkg / "assembly.step"), exportType="STEP")
    res = DesignResult(parts=ok, findings=[Finding(f["check"], f["status"], f["message"], f.get("rule_id"), f.get("rule_version"), f.get("part_no"),
                                                    f.get("location_mm"), f.get("suggested_fix") or "") for f in findings], notes=notes, summary=summary)
    if ok:
        write_bom_xlsx(pkg / "bom.xlsx", res, rs, meta)
        write_documents(pkg, res, rs, meta, DISCLAIMER)
    else:
        (pkg / "design_document.md").write_text(f"# Design document - {meta['design_label']}\n\nState: **DRAFT / UNRELEASED**\n\n> {DISCLAIMER}\n\n"
                                                 "No part could be made; see parts_status.csv and findings.csv.\n", encoding="utf-8")
    c = summary["assembly_make"]["counts"]
    md = [f"# Production pack - {meta['design_label']}", "", "State: **DRAFT / UNRELEASED** (not approved)", "", f"> {DISCLAIMER}", "",
          f"Rule set: `{meta['ruleset_id']}` (placeholder files: {', '.join(meta['placeholder_files']) or 'none'})  ",
          f"Volume assumed: {plan.get('volume_per_month') or 'rule default'} aircraft per month  ",
          f"Process plan confirmed by: {plan.get('confirmed_by') or '-'}", "",
          f"**{c['ready']} ready, {c['needs_attention']} need attention, {c['failed']} failed, {c['bought']} bought, {c['skipped']} skipped.**", ""]
    failed = [r for r in status_rows if r["error"]]
    if failed:
        md += ["## Parts that FAILED (not in this pack)", ""]
        md += [f"- **{r['label']} {r['name']}** ({r['part_no']}, {r.get('choice_label')}, {r['build']}): `{r['error']['code']}` {r['error']['message']}"
               + (f" Fix: {r['error']['hint']}" if r['error'].get('hint') else "") for r in failed] + [""]
    md += ["## Parts", "", "| Body | Part no | Name | Status | Process | Build | Files |", "|---|---|---|---|---|---|---|"]
    for r in status_rows:
        md.append(f"| {r['label']} | {r['part_no']} | {r['name']} | {STATUS_WORDS.get(r['status'], r['status'])} | {r.get('choice_label') or ''} | "
                  f"{r['build']} | {' '.join(r.get('files') or []) or ('BOM only' if r['build'] == 'bought' else '-')} |")
    for x in skipped:
        md.append(f"| {x['label']} | - | {x['name']} | Skipped | - | - | not in the pack |")
    md += ["", "## What is in this pack", "",
           "- `parts/<part no>.step|.stl|.3mf` bodies made as drawn (aircraft frame, mm, geometry unchanged)",
           "- `parts/<part no>/` sections built by a generator: that section's full package (its own frame, as a single design would give)",
           "- `assembly.step` every made and bought part in its assembled position; `model.glb` is in the app",
           "- `bom.csv`, `bom.xlsx` parts list (failed parts are listed as FAILED); `parts_status.csv` one line per body",
           "- `nomenclature.csv`, `design_document.md`, `assembly_instructions.md`, `wireframe*.svg`, `exploded_view.svg`",
           "- `findings.csv` every check with its rule id; `assembly/` work instructions and the production plan files are added on download",
           ""]
    (pkg / "README.md").write_text("\n".join(md), encoding="utf-8")


def _manifest(pkg: Path, meta: dict) -> None:
    from dronecad.export.package import _sha
    mf = pkg / "manifest.json"
    if mf.exists():
        mf.unlink()
    manifest = {"design": meta, "files": {p.relative_to(pkg).as_posix(): _sha(p) for p in sorted(pkg.rglob("*")) if p.is_file()}}
    mf.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")


# ------------------------------------------------------------------ routes
def install_assembly_make(app, st, sm, rules, db, get_upload, runner) -> None:
    from . import audit
    from .access import current
    from .db import Design, next_design_number
    from dronecad.techniques.db import TechniqueChoice

    def who(request: Request, claimed: str) -> tuple[str, str]:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username, p.role
        return (claimed.strip() or "anonymous"), (p.role if p is not None else "")

    @app.get("/api/uploads/{uid}/make-plan")
    def make_plan(uid: int, volume_per_month: Optional[float] = None, s=Depends(db)):
        """Proposed process per body for one Make of the whole airframe (no geometry is changed)."""
        up = get_upload(s, uid)
        try:
            return propose(s, st.state_dir, up, rules.active, volume_per_month)
        except MakeError as e:
            raise e.http()

    @app.post("/api/uploads/{uid}/make", status_code=201)
    def make(uid: int, body: MakeIn, request: Request, s=Depends(db)):
        """Confirm the plan once and make the production pack: a new design version (method 'assembly') generated in the background."""
        up = get_upload(s, uid)
        rs = rules.active
        try:
            plan = propose(s, st.state_dir, up, rs, body.volume_per_month)
            entries = confirmed_plan(plan, body, rs)
        except MakeError as e:
            raise e.http()
        if not entries:
            raise MakeError(422, "NOTHING_TO_MAKE", "Every body is skipped or deleted.", "Include at least one body.").http()
        actor, role = who(request, body.confirmed_by)
        n = next_design_number(s, up.project_id)
        keep = ("index", "label", "name", "part_no", "role", "part_class", "shape_class", "material_id", "choice", "choice_label", "process_family",
                "build", "reason", "rule_id", "changed_by_person", "carried_from")
        opts = {"components": [], "control_surfaces": [], "technique_id": None, "volume_per_month": plan["volume_per_month"],
                "assembly_make": {"confirmed_by": actor, "volume_per_month": plan["volume_per_month"], "plan_hash": plan["plan_hash"],
                                  "parts": [{k: e.get(k) for k in keep} for e in entries], "skipped": plan["skipped"], "deleted": plan["deleted"]}}
        d = Design(project_id=up.project_id, upload_id=up.id, number=n, method="assembly", created_by=actor, options=opts)
        s.add(d)
        s.commit()
        tech = {t.id: t for t in rs.techniques.techniques}
        for e in entries:
            t = tech.get(e["choice"])
            s.add(TechniqueChoice(target_kind="design", target_id=d.id, part_no=e["part_no"], technique_id=e["choice"],
                                  process_family=e["process_family"], data={"rule_id": t.rule_id if t else e.get("rule_id"), "rule_version": t.version if t else None,
                                                                            "build": e["build"], "reason": e["reason"], "changed_by_person": bool(e.get("changed_by_person"))},
                                  created_by=actor))
        audit.append(s, actor=actor, actor_role=role, action="design.assembly_make", entity_type="design", entity_id=str(d.id), from_state="", to_state="DRAFT",
                     detail={"upload_id": up.id, "filename": up.filename, "design_number": n, "counts": plan["counts"],
                             "changed": [e["part_no"] for e in entries if e.get("changed_by_person")], "plan_hash": plan["plan_hash"]})
        runner.enqueue("generate", d.id)
        s.refresh(d)
        return {"id": d.id, "project_id": d.project_id, "upload_id": d.upload_id, "number": d.number, "method": d.method, "status": d.status,
                "counts": plan["counts"]}
