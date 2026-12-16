"""Wingtips and winglets in the app (docs/WINGLETS.md): pick a tip for a wing design, preview it, upload your own winglet STEP, and the
owner's Winglet types library.

* A tip is a GENERATED FEATURE: choosing one (POST /api/designs/{did}/wingtip) makes a NEW design version with options.wingtip; the
  generator builds the tip from the wing's own tip section and merges it per build method (generate/wingtip.py). The upload and the
  version the tip was picked on never change. Switching tips makes another version; 'none' makes a version with the drawn tip.
* An uploaded winglet STEP (POST /api/designs/{did}/wingtip/step) is moved into the wing frame (the same transform the wing upload got,
  or as-is when drawn on DroneCAD's exported wing), checked at once (one valid solid, root face on the tip face and matching the tip
  section within WGL-STP-001, sensible size) and only then stored and used. It is never scaled or reshaped; a mismatch fails loudly.
* Winglet types (GET/POST/PUT /api/rules/values/winglet-types): the owner adds or edits parametric types. One person, the same flow as
  the Rule values page: the new winglets.yaml text is validated exactly like the loader (schema, model, ranges, blend feasibility),
  a source is required, each value is recorded in meta.value_confirmations, meta.file_version is bumped, a history row
  (rule_value_changes, change id RVC-n) and a hash-chained audit entry are written. A type that fails validation is never written, so
  an invalid type is never offered or used.
Rule-checked only: not an aerodynamic or structural analysis and not an airworthiness certification.
"""
from __future__ import annotations

import hashlib
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

import numpy as np

from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from dronecad.rules.diff import diff_data
from dronecad.rules.errors import RuleValidationError
from dronecad.rules.manager import ApprovalError
from dronecad.rules.values import RuleValueError, bump, rewrite, unit_of
from dronecad.rules.winglets_model import OPTIONAL, OWNER_RULE_RE, PARAMS, REQUIRED

from . import audit
from .access import current, who

RULE_FILE = "winglets.yaml"
NOT_ANALYSIS = "Rule-checked only: not an aerodynamic or structural analysis and not an airworthiness certification."
MIN_SOURCE = 5
MAX_STEP_BYTES = 50 * 1024 * 1024
TYPE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
NONE_ID = "none"


def wg_error(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    """Errors of this service as {code, message, hint} (the shape GenerationError.to_dict() gives), so every refusal reads the same."""
    return HTTPException(status, {"code": code, "message": message, "hint": hint})


class TipIn(BaseModel):
    type_id: str = Field(min_length=1, max_length=40, description="a winglet type id from GET /api/winglets/types, or 'none' for the drawn tip")
    created_by: str = Field(min_length=1, max_length=100)
    make: Optional[Literal["print", "same_as_wing"]] = Field(None, description="EPP / composite wings: how the tip itself is made - 'print' (its own "
                                                             "printed part) or 'same_as_wing'; left out: the WGL-MFG-002 default_make (printed wings: always printed)")


class TypeBody(BaseModel):
    id: str = Field(min_length=2, max_length=40, description="short id: lower case letters, digits and _ (e.g. 'tall_blend')")
    label: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=5, max_length=300)
    shape: Literal["rounded_cap", "blended", "raked"]
    params: dict[str, float] = Field(default_factory=dict, description="parameter -> value (see GET /api/rules/values/winglet-types)")


class TypeIn(BaseModel):
    type: TypeBody
    source: str = Field("", max_length=1000, description="where the values come from (test, drawing, calculation, reference)")
    reason: str = Field("", max_length=2000)
    name: str = Field("", max_length=100, description="optional name of the person, recorded when nobody is signed in")


# ------------------------------------------------------------------ helpers shared with tests
MAKE_WORDS = {"print": "3D printed", "same_as_wing": "made the same way as the wing"}
SAME_AS = {"epp_moulded": "moulded in EPP with the wing", "composite": "laid up in composite with the wing", "print": "printed with the wing"}


def tip_make_of(W, d, asked: Optional[str]) -> tuple[str, dict]:
    """(make, the option keys to store) for a tip chosen on design d. Printed wings: always 'print'. EPP / composite: what was asked, else the
    WGL-MFG-002 default_make. The rule id and version are stored with it so the version traces to them."""
    T = W.tip_make
    if d.method == "print":
        return "print", {"make": "print"}
    make = asked or T.default_make
    return make, {"make": make, "make_rule_id": T.rule_id, "make_rule_version": T.version}


def current_make(d) -> Optional[str]:
    cur = (d.options or {}).get("wingtip") or {}
    if not cur:
        return None
    return cur.get("make") or ("print" if d.method == "print" else "same_as_wing")


def make_out(rs, d) -> Optional[dict]:
    """The 'Make the tip by' choice for design d: options, the rule default (WGL-MFG-002) and the current version's make."""
    W = getattr(rs, "winglets", None)
    if W is None:
        return None
    T = W.tip_make
    choosable = d.method in ("epp_moulded", "composite")
    opts = [{"id": "print", "words": MAKE_WORDS["print"]}]
    if choosable:
        opts.append({"id": "same_as_wing", "words": f"same as the wing ({SAME_AS[d.method]})"})
    return {"choosable": choosable, "options": opts, "default": T.default_make if choosable else "print", "current": current_make(d),
            "rule_id": T.rule_id, "version": T.version, "printer_id": T.printer_id, "material_id": T.material_id,
            "status": rs.data[RULE_FILE]["meta"]["status"]}


def types_out(rs) -> dict:
    """Every usable tip (built-in first, then the owner's), with the recommended one marked. Only types of the loaded, validated
    winglets.yaml are listed, so an invalid type can never be offered."""
    W = getattr(rs, "winglets", None)
    if W is None:
        return {"available": False, "code": "WINGLET_RULES_MISSING", "types": [], "recommended": None, "disclaimer": NOT_ANALYSIS,
                "message": f"Rule set {rs.ruleset_id} has no winglets.yaml, so no tip can be generated.",
                "hint": "Add config/rules/winglets.yaml through the rule approval flow."}
    owners = {t.id for t in W.owner_types}
    out = []
    for t in W.all_types():
        out.append({"id": t.id, "label": t.label, "description": t.description, "shape": t.shape, "rule_id": t.rule_id, "version": t.version,
                    "params": t.params(), "param_words": {p: PARAMS[p] for p in t.params()}, "owner_type": t.id in owners,
                    "recommended": t.id == W.selection.recommended_type, "source": t.source, "added_by": t.added_by, "added_at": t.added_at,
                    "change_id": t.change_id})
    return {"available": True, "types": out, "recommended": W.selection.recommended_type, "methods": list(W.selection.methods),
            "part_classes": list(W.selection.part_classes), "file_version": rs.data[RULE_FILE]["meta"]["file_version"],
            "status": rs.data[RULE_FILE]["meta"]["status"], "ruleset_id": rs.ruleset_id, "disclaimer": NOT_ANALYSIS}


def form_out(rs) -> dict:
    """What the Winglet types form needs: the parameters per shape with their words, unit and allowed range (WGL-RNG-001)."""
    W = rs.winglets
    R = W.ranges
    params = {p: {"words": w, "unit": unit_of(p)[1], "min": R.bounds(p)[0], "max": R.bounds(p)[1]} for p, w in PARAMS.items()}
    return {"shapes": {s: {"required": list(REQUIRED[s]), "optional": list(OPTIONAL.get(s, ()))} for s in REQUIRED}, "params": params,
            "ranges_rule_id": R.rule_id}


def _q(s: str) -> str:
    import json
    return json.dumps(s, ensure_ascii=False)


def _num(v: float) -> str:
    v = float(v)
    return str(int(v)) if v == int(v) and abs(v) < 1e12 else repr(round(v, 6))


def owner_block(types: list[dict]) -> list[str]:
    """YAML lines of owner_types (deterministic: fixed key order, quoted strings, plain numbers)."""
    if not types:
        return ["owner_types: []"]
    out = ["owner_types:"]
    for t in types:
        rows = [("rule_id", t["rule_id"]), ("version", t["version"]), ("description", _q(t["description"])), ("id", t["id"]),
                ("label", _q(t["label"])), ("shape", t["shape"])]
        rows += [(p, _num(t["params"][p])) for p in PARAMS if p in t["params"]]
        rows += [(k, _q(t[k])) for k in ("source", "added_by", "added_at", "change_id") if t.get(k)]
        for j, (k, v) in enumerate(rows):
            out.append(f"  {'- ' if j == 0 else '  '}{k}: {v}")
    return out


def replace_owner_block(text: str, types: list[dict]) -> str:
    """winglets.yaml text with its top-level owner_types block replaced (everything else, comments included, untouched)."""
    lines = text.split("\n")
    try:
        a = next(i for i, ln in enumerate(lines) if re.match(r"^owner_types:", ln))
    except StopIteration:
        raise RuleValueError("RULE_FILE_LAYOUT", f"{RULE_FILE} has no top-level owner_types block.",
                             "Restore owner_types: [] in winglets.yaml (see the shipped file).", status=409)
    b = a + 1
    while b < len(lines) and (not lines[b].strip() or lines[b].startswith((" ", "\t", "#"))):
        b += 1
    while b > a + 1 and not lines[b - 1].strip():                  # keep the blank line(s) before the next block
        b -= 1
    return "\n".join(lines[:a] + owner_block(types) + lines[b:])


def owner_dicts(W) -> list[dict]:
    return [{"rule_id": t.rule_id, "version": t.version, "description": t.description, "id": t.id, "label": t.label, "shape": t.shape,
             "params": t.params(), "source": t.source, "added_by": t.added_by, "added_at": t.added_at, "change_id": t.change_id}
            for t in W.owner_types]


def next_owner_rule_id(W) -> str:
    used = {int(t.rule_id[-3:]) for t in W.owner_types if OWNER_RULE_RE.match(t.rule_id)}
    n = next((k for k in range(1, 1000) if k not in used), None)
    if n is None:
        raise wg_error(409, "WINGLET_TYPES_FULL", "All 999 owner winglet rule ids are used.", "Edit an existing type instead of adding one.")
    return f"WGL-OWN-{n:03d}"


def body_issues(b: TypeBody) -> list[dict]:
    """Quick, plain-words checks before the loader validation (the loader stays the authority)."""
    out = []
    if not TYPE_ID_RE.match(b.id):
        out.append({"code": "WINGLET_TYPE_ID_INVALID", "message": f"Type id '{b.id}': use 2-40 lower case letters, digits or _ starting with a letter.",
                    "hint": "For example 'tall_blend'."})
    if b.id in ("step", NONE_ID):
        out.append({"code": "WINGLET_TYPE_ID_RESERVED", "message": f"Type id '{b.id}' is reserved.", "hint": "Pick another id."})
    unknown = [p for p in b.params if p not in PARAMS]
    if unknown:
        out.append({"code": "WINGLET_PARAM_UNKNOWN", "message": f"Unknown parameter(s): {', '.join(sorted(unknown))}.",
                    "hint": "Use the parameters listed for the shape on the Winglet types page."})
    return out


# ------------------------------------------------------------------ the service
def install_winglets(app, st, sm, rules, db, get_design, get_upload, runner) -> None:
    from dronecad.generate import wingtip as wt
    from dronecad.generate.model import GenerationError

    from .db import Design, next_design_number
    from .rule_values_service import _LOCK, RuleValueChange, issue_out
    from .pipeline import ensure_upload_files, upload_dir

    def gen_http(e: GenerationError, status: int = 422) -> HTTPException:
        return HTTPException(status, e.to_dict())

    def W_or_http():
        rs = rules.active
        if getattr(rs, "winglets", None) is None:
            raise wg_error(409, "WINGLET_RULES_MISSING", f"Rule set {rs.ruleset_id} has no winglets.yaml, so no tip can be generated.",
                             "Add config/rules/winglets.yaml through the rule approval flow.")
        return rs, rs.winglets

    def eligibility(s, d) -> tuple[bool, str, str]:
        """(can get a tip, code, words) for design d."""
        rs = rules.active
        W = getattr(rs, "winglets", None)
        if W is None:
            return False, "WINGLET_RULES_MISSING", f"Rule set {rs.ruleset_id} has no winglets.yaml."
        if d.method not in W.selection.methods:
            return False, "WINGLET_METHOD_NOT_SUPPORTED", (f"A tip is generated for the {', '.join(W.selection.methods)} methods ({W.selection.rule_id}); "
                                                           f"this design is '{d.method}'.")
        if (d.options or {}).get("fuselage_upload_id"):
            return False, "WINGLET_METHOD_NOT_SUPPORTED", "A tip is not added to a joined wing + fuselage design yet; pick it on the wing's own design."
        up = get_upload(s, d.upload_id)
        pc = up.parts[0].part_class if up.parts else None
        if pc not in W.selection.part_classes:
            return False, "WINGLET_PART_CLASS_NOT_SUPPORTED", (f"A tip is added to {', '.join(W.selection.part_classes)} uploads ({W.selection.rule_id}); "
                                                               f"this upload is a {str(pc).replace('_', ' ')}.")
        return True, "", ""

    def eligible_or_http(s, d):
        ok, code, words = eligibility(s, d)
        if not ok:
            raise wg_error(422, code, words, "Pick a tip on a printed, EPP moulded or composite wing design.")

    def wing_geometry(up):
        """(solid, mesh) of the confirmed wing (normalised, design frame)."""
        import cadquery as cq

        from dronecad.generate.orientation import tessellate
        if up.status != "READY" or not up.parts:
            raise wg_error(409, "UPLOAD_NOT_CONFIRMED", "The wing geometry is not confirmed yet.", "Confirm the geometry first.")
        ensure_upload_files(st.state_dir, up.id)
        stp = upload_dir(st.state_dir, up.id) / "normalized.step"
        if not stp.exists():
            raise wg_error(422, "NO_B_REP", "This upload has no B-rep to build a tip on.", "Upload the wing as STEP.")
        solid = cq.importers.importStep(str(stp)).val().Solids()[0]
        return solid, tessellate(solid, 0.05)

    def new_version(s, d, wingtip: Optional[dict], by: str, p, detail: dict):
        n = next_design_number(s, d.project_id)
        opts = {k: v for k, v in (d.options or {}).items() if k not in ("wingtip", "corrected_copy")}
        if wingtip is not None:
            opts["wingtip"] = wingtip
        nd = Design(project_id=d.project_id, upload_id=d.upload_id, number=n, method=d.method, created_by=by,
                    options={**opts, "previous_design_id": d.id})
        s.add(nd)
        s.flush()
        audit.append(s, actor=by, actor_role=p.role if p is not None else "", action="design.wingtip", entity_type="design", entity_id=nd.id,
                     to_state="DRAFT", detail={"from_design_id": d.id, "from_version": d.number, "version": n, **detail}, commit=False)
        s.commit()
        runner.enqueue("generate", nd.id)
        s.refresh(nd)
        return {"design": {"id": nd.id, "number": nd.number, "status": nd.status, "previous_design_id": d.id}, "wingtip": wingtip,
                "disclaimer": NOT_ANALYSIS}

    # ---------------------------------------------------------------- reading
    @app.get("/api/winglets/types")
    def list_types():
        """Every tip that can be chosen (built-in and the owner's), the recommended one marked."""
        return types_out(rules.active)

    @app.get("/api/designs/{did}/wingtip")
    def design_tip(did: int, s=Depends(db)):
        """The tip of this design version and the tips that can be chosen for it."""
        d = get_design(s, did)
        ok, code, words = eligibility(s, d)
        cur = (d.options or {}).get("wingtip")
        return {"design_id": d.id, "number": d.number, "method": d.method, "current": cur, "summary": (d.summary or {}).get("wingtip"),
                "eligible": ok, "code": code or None, "reason": words or None, "make": make_out(rules.active, d), **types_out(rules.active)}

    @app.get("/api/designs/{did}/wingtip/preview/{type_id}")
    def preview_tip(did: int, type_id: str, s=Depends(db)):
        """A small 3D model (GLB) of the outer end of this wing with the chosen tip, for the tip chooser. Cached per wing, rule set and type."""
        from dronecad.geometry.gltf import PartGeo, export_glb
        from dronecad.generate import geom
        from dronecad.generate.orientation import tessellate
        d = get_design(s, did)
        rs, W = W_or_http()
        if W.type(type_id) is None:
            raise wg_error(404, "WINGLET_TYPE_UNKNOWN", f"Winglet type '{type_id}' is not in winglets.yaml.", "Pick a tip from the list.")
        up = get_upload(s, d.upload_id)
        cache = Path(st.state_dir) / "winglet_previews" / f"u{up.id}-{rs.ruleset_id}-{type_id}-{wt.GEOMETRY_TAG}.glb"
        if not cache.exists():
            solid, mesh = wing_geometry(up)
            try:
                spec = wt.resolve_spec(rs, {"type_id": type_id})
                tg = wt.build_tip(mesh, spec, W)
                F = wt.tip_frame(mesh, W)
            except GenerationError as e:
                raise gen_http(e)
            stub = solid.intersect(geom.box_at(-1e4, 1e4, F.y1 - 0.6 * F.chord, F.y1, -1e4, 1e4))
            geos = [PartGeo("wing", tessellate(stub, 0.1), stub, {"kind": "wing"}),
                    PartGeo("tip", wt.tessellate_tip(tg.solid), tg.solid, {"kind": "wingtip"})]
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp.glb")
            export_glb(geos, tmp)
            tmp.replace(cache)
        return Response(cache.read_bytes(), media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=3600"})

    # ---------------------------------------------------------------- cruise estimate per tip (WGL-AERO-001)
    def _json_cache(path: Path, make):
        import json
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        data = make()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
        return data

    def _made_mass_kg(d) -> float:
        return sum((p.mass_kg or 0.0) * (p.qty or 1) for p in d.parts if p.process != "purchased" and not p.standard and p.mass_kg)

    def _aircraft_mass(s, d, up, rs) -> tuple[Optional[float], str]:
        """The design's balance total (structure + point masses) when point masses are entered; else None (the rule default is used)."""
        from .balance_service import derived_point_masses, design_balance, mass_rows
        n = len((d.options or {}).get("point_masses") or []) + len(derived_point_masses(d))
        if not n:
            return None, ""
        try:
            rep = design_balance(d, up, mass_rows(s, d), rs)
        except Exception:  # noqa: BLE001 - no balance: the rule default is used and said so
            return None, ""
        return rep["total_mass_g"] / 1000.0, f"design balance (structure + {n} point masses)"

    @app.get("/api/designs/{did}/wingtip/aero")
    def tip_aero(did: int, mass_kg: Optional[str] = None, speed_mps: Optional[str] = None, altitude_m: Optional[str] = None,
                 density_kg_m3: Optional[str] = None, make: Optional[Literal["print", "same_as_wing"]] = None, s=Depends(db)):
        """Cruise estimate of every tip against the wing as drawn (vortex lattice + skin friction, WGL-AERO-001): induced and total
        drag, L/D, range / endurance, root bending and added mass. Geometry and lattice solutions are cached per wing, rule set and type;
        the cruise point is applied per request. An estimate only: not CFD or flight test."""
        from dronecad.analysis import wingtip_aero as wa
        d = get_design(s, did)
        eligible_or_http(s, d)
        rs, W = W_or_http()
        A = W.aero
        up = get_upload(s, d.upload_id)
        base_d = d
        prev_id = (d.options or {}).get("previous_design_id")
        if (d.options or {}).get("wingtip") and prev_id:
            try:
                base_d = get_design(s, prev_id)
            except HTTPException:
                base_d = d
        dm, dsrc = _aircraft_mass(s, d, up, rs)
        try:
            inp = wa.resolve_inputs(A, mass_kg, speed_mps, altitude_m, density_kg_m3, dm, dsrc)
        except GenerationError as e:
            raise gen_http(e)
        cdir = Path(st.state_dir) / "winglet_aero"
        key = f"u{up.id}-{rs.ruleset_id}-{wt.GEOMETRY_TAG}-{wa.MODEL_TAG}"
        geo = {}

        def mesh_solid():
            if "m" not in geo:
                geo["s"], geo["m"] = wing_geometry(up)
            return geo["s"], geo["m"]

        def make_wing():
            solid, mesh = mesh_solid()
            surf, wet, tipface = wa.wing_surface(mesh, W)
            fine, coarse = wa.unit_solutions(surf, A)
            return {"le": surf.le.tolist(), "te": surf.te.tolist(), "wet_half_m2": wet, "tip_face_m2": tipface,
                    "volume_m3": solid.Volume() / 1e9, "sols": [wa.sol_to_json(fine), wa.sol_to_json(coarse)]}

        try:
            wing = _json_cache(cdir / f"{key}-wing.json", make_wing)
            wsurf = wa.Surface(np.array(wing["le"]), np.array(wing["te"]))
            base = wa.TipAero("none", "No tip (as drawn)", "", 0, wsurf, sols=tuple(wa.sol_from_json(x) for x in wing["sols"]))
            made = _made_mass_kg(base_d)
            kg_m3 = made / wing["volume_m3"] if wing["volume_m3"] > 0 else 0.0
            tip_make = "print" if d.method == "print" else (make or current_make(d) or W.tip_make.default_make)
            Rp = None
            if tip_make == "print":                              # a printed tip: the printed-part mass estimate of its print rules
                from dronecad.generate.print_wing import PrintOptions, pick_rules
                o = d.options or {}
                Rp = (pick_rules(rs, PrintOptions(o.get("printer_id"), o.get("material_id")), need_spar=False) if d.method == "print"
                      else wt.tip_print_rules(rs, W.tip_make))
            tips, notes = [], []
            for t in W.all_types():
                spec = wt.resolve_spec(rs, {"type_id": t.id})

                def make_tip(spec=spec):
                    _, mesh = mesh_solid()
                    g = wa.tip_geometry(mesh, spec, W, wing["tip_face_m2"])
                    fine, coarse = wa.unit_solutions(wa.join(wsurf, g), A, base.sols[0]["root"])
                    return {**g, "sols": [wa.sol_to_json(fine), wa.sol_to_json(coarse)]}
                g = _json_cache(cdir / f"{key}-{t.id}.json", make_tip)
                if g.get("lower_fin_left_out"):
                    notes.append(f"{t.label}: the lower fin is not modelled in the estimate.")
                m_tip = (wa.printed_mass_kg(g["volume_m3"], g["surface_m2"], Rp.material, Rp.proc) if Rp is not None else g["volume_m3"] * kg_m3)
                tips.append(wa.TipAero(t.id, t.label, t.rule_id, t.version, wa.join(wsurf, g), g["added_wetted_m2"], m_tip,
                                       sols=tuple(wa.sol_from_json(x) for x in g["sols"])))
            out = wa.compare(base, tips, inp, A, wing["wet_half_m2"])
        except GenerationError as e:
            raise gen_http(e)
        bom_added = None
        if base_d is not d:
            bom_added = round(((d.summary or {}).get("panel_mass_kg", 0.0) - (base_d.summary or {}).get("panel_mass_kg", 0.0)) * 1000.0, 1)
        cur = (d.options or {}).get("wingtip") or {}
        out.update({"design_id": d.id, "current_type_id": cur.get("type_id"), "bom_added_mass_per_tip_g": bom_added,
                    "mass_estimate": ({"kg_per_m3": round(kg_m3, 2), "made_mass_g": round(made * 1000.0, 1), "from_design_id": base_d.id, "make": tip_make,
                                       "words": (f"tip volume x {kg_m3:.0f} kg/m3 (this design's made-part mass {made * 1000.0:.0f} g / "
                                                 f"the wing volume, BOM of design v{base_d.number})")} if Rp is None else
                                      {"make": "print", "printer_id": Rp.printer.id, "material_id": Rp.material.id, "from_design_id": base_d.id,
                                       "rule_id": W.tip_make.rule_id if d.method != "print" else Rp.printer.rule_id,
                                       "words": (f"printed in {Rp.material.id} on the {Rp.printer.id}: {Rp.proc.wall_line_count} walls x "
                                                 f"{Rp.proc.line_width_mm:g} mm, {Rp.proc.default_infill_pct:g}% infill, {Rp.material.density_kg_m3:g} kg/m3 "
                                                 f"(+{Rp.material.mass_allowance_pct:g}%), the tip without its plug"
                                                 + (f" ({W.tip_make.rule_id})" if d.method != "print" else ""))}),
                    "notes": notes, "status": rs.data[RULE_FILE]["meta"]["status"], "ruleset_id": rs.ruleset_id})
        return out

    # ---------------------------------------------------------------- choosing a tip (new design version)
    @app.post("/api/designs/{did}/wingtip")
    def choose_tip(did: int, body: TipIn, request: Request, s=Depends(db)):
        """Choose a tip: makes a NEW design version with the tip generated and merged; this version stays as it is."""
        d = get_design(s, did)
        p = current(request)
        by = body.created_by.strip()
        cur = (d.options or {}).get("wingtip") or {}
        if body.type_id == NONE_ID:
            if not cur:
                raise wg_error(409, "WINGLET_ALREADY_CHOSEN", f"Design v{d.number} already has the drawn tip (no generated tip).", "Pick a tip to add one.")
            return new_version(s, d, None, by, p, {"wingtip": None, "was": cur})
        eligible_or_http(s, d)
        rs, W = W_or_http()
        t = W.type(body.type_id)
        if t is None:
            known = ", ".join(x.id for x in W.all_types())
            raise wg_error(422, "WINGLET_TYPE_UNKNOWN", f"Winglet type '{body.type_id}' is not in winglets.yaml (known: {known}).",
                             "Pick a tip from the list; a type that failed validation is never offered.")
        make, mk = tip_make_of(W, d, body.make)
        if cur.get("type_id") == t.id and cur.get("rule_version") == t.version and current_make(d) == make:
            raise wg_error(409, "WINGLET_ALREADY_CHOSEN", f"Design v{d.number} already has the {t.label.lower()}, {MAKE_WORDS[make]}.",
                           "Pick another tip or another way to make it, or open this version.")
        tip = {"type_id": t.id, "label": t.label, "rule_id": t.rule_id, "rule_version": t.version, **mk}
        return new_version(s, d, tip, by, p, {"wingtip": tip, "was": cur or None})

    @app.post("/api/designs/{did}/wingtip/step")
    async def upload_step_tip(did: int, request: Request, file: UploadFile = File(...), created_by: str = Form(..., min_length=1, max_length=100),
                              frame: Literal["wing_file", "dronecad"] = Form("wing_file"),
                              make: Optional[Literal["print", "same_as_wing"]] = Form(None)):
        """Use your own winglet STEP. frame 'wing_file': drawn in the coordinates of the wing file you uploaded (the same move into
        DroneCAD's frame is applied); 'dronecad': drawn on the wing STEP DroneCAD exports. Checked now; never scaled or reshaped."""
        data = await file.read()
        if not data:
            raise wg_error(422, "WINGLET_STEP_INVALID", "The file is empty.", "Choose the winglet STEP file again.")
        if len(data) > MAX_STEP_BYTES:
            raise wg_error(413, "WINGLET_STEP_TOO_LARGE", f"The file is {len(data) / 1e6:.1f} MB; at most {MAX_STEP_BYTES / 1e6:.0f} MB.",
                             "Export the winglet alone, without other bodies.")
        name = Path(file.filename or "winglet.step").name[:120]
        if not name.lower().endswith((".step", ".stp")):
            raise wg_error(422, "WINGLET_STEP_INVALID", f"'{name}' is not a STEP file (.step / .stp).", "Export the winglet as STEP.")
        p = current(request)
        with sm() as s:
            d = get_design(s, did)
            eligible_or_http(s, d)
            rs, W = W_or_http()
            up = get_upload(s, d.upload_id)
            solid, mesh = wing_geometry(up)
            try:
                shp = _read_step(data)
                if frame == "wing_file":
                    shp = _to_design_frame(s, st.state_dir, up, shp)
                tip, rep = wt.check_step_tip(shp, mesh, W)
            except GenerationError as e:
                raise gen_http(e)
            sha = hashlib.sha256(data).hexdigest()
            sid = hashlib.sha256(f"{sha}|{up.id}|{frame}".encode()).hexdigest()[:24]
            import cadquery as cq
            out = wt.step_dir(st.state_dir) / f"{sid}.step"
            out.parent.mkdir(parents=True, exist_ok=True)
            cq.exporters.export(cq.Workplane(obj=tip), str(out), exportType="STEP")
            mk_, mk = tip_make_of(W, d, make)
            tipd = {"type_id": wt.STEP_TYPE_ID, "label": f"Uploaded winglet ({name})", "rule_id": W.step_upload.rule_id,
                    "rule_version": W.step_upload.version, "step_id": sid, "step_sha256": sha, "step_name": name, "frame": frame, **mk, "check": rep}
            cur = (d.options or {}).get("wingtip") or {}
            if cur.get("step_id") == sid and current_make(d) == mk_:
                raise wg_error(409, "WINGLET_ALREADY_CHOSEN", f"Design v{d.number} already uses this winglet file.", "Open this version.")
            return new_version(s, d, tipd, created_by.strip(), p, {"wingtip": {k: v for k, v in tipd.items() if k != "check"}, "check": rep})

    # ---------------------------------------------------------------- the owner's winglet types (one person, rule-value flow)
    def candidate(rs, W, body: TypeBody, editing: Optional[str], by: str, when: str, change_id: str, source: str) -> tuple[str, dict, list[dict]]:
        """(new winglets.yaml text, the type as written, its value confirmations)."""
        types = owner_dicts(W)
        if editing is None:
            if W.type(body.id) is not None:
                raise wg_error(409, "WINGLET_TYPE_EXISTS", f"A winglet type with id '{body.id}' already exists.", "Pick another id, or edit that type.")
            rid, ver = next_owner_rule_id(W), 1
        else:
            old = next((t for t in types if t["id"] == editing), None)
            if old is None:
                if W.type(editing) is not None:
                    raise wg_error(409, "WINGLET_TYPE_BUILTIN", f"'{editing}' is a built-in type; its values are changed on the Rule values page "
                                     f"({RULE_FILE}, {W.type(editing).rule_id}).", "Open Rule values, winglets.yaml.")
                raise wg_error(404, "WINGLET_TYPE_UNKNOWN", f"No owner winglet type '{editing}'.", "Reload the Winglet types page.")
            if body.id != editing and W.type(body.id) is not None:
                raise wg_error(409, "WINGLET_TYPE_EXISTS", f"A winglet type with id '{body.id}' already exists.", "Keep the id or pick another.")
            rid, ver = old["rule_id"], int(old["version"]) + 1
        t = {"rule_id": rid, "version": ver, "description": body.description.strip(), "id": body.id, "label": body.label.strip(), "shape": body.shape,
             "params": {k: float(v) for k, v in body.params.items()}, "source": source, "added_by": by, "added_at": when, "change_id": change_id}
        types = [t if (editing is not None and x["id"] == editing) else x for x in types] + ([t] if editing is None else [])
        text = replace_owner_block(rs.texts[RULE_FILE], types)
        confs = [{"rule": rid, "field": p_, "value": _num(v), "unit": unit_of(p_)[1], "source": source, "entered_by": by, "entered_at": when,
                  "change_id": change_id} for p_, v in sorted(t["params"].items())]
        text = rewrite(RULE_FILE, text, [], confs, file_version=bump(rs.data[RULE_FILE]["meta"]["file_version"], "values"))
        return text, t, confs

    def pre_issues(body: TypeIn) -> list[dict]:
        out = body_issues(body.type)
        if len(body.source.strip()) < MIN_SOURCE:
            out.append({"code": "RULE_VALUE_SOURCE_MISSING", "message": f"A source or justification is required (at least {MIN_SOURCE} characters).",
                        "hint": "Name the test, drawing, calculation or reference the values come from, with its date or revision."})
        return out

    def preview(body: TypeIn, editing: Optional[str], by: str) -> dict:
        rs, W = W_or_http()
        issues = pre_issues(body)
        if issues:
            return {"valid": False, "issues": issues, "type": None, "rule_changes": [], "text_diff": ""}
        try:
            text, t, _ = candidate(rs, W, body.type, editing, by, datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "RVC-new",
                                   body.source.strip())
        except RuleValueError as e:
            return {"valid": False, "issues": [e.to_dict()], "type": None, "rule_changes": [], "text_diff": ""}
        r = rules.preview_edit(RULE_FILE, text)
        iss = [issue_out(i) for i in r["issues"] if i["severity"] == "ERROR"]
        return {"valid": r["valid"], "issues": iss, "type": t, "rule_changes": r["rule_changes"], "text_diff": r["text_diff"],
                "base_ruleset_id": rs.ruleset_id, "candidate_ruleset_id": r["candidate_ruleset_id"], "disclaimer": NOT_ANALYSIS}

    def apply(body: TypeIn, editing: Optional[str], request: Request) -> dict:
        p = current(request)
        by, role = who(p, body.name)
        with _LOCK, sm() as s:
            rs, W = W_or_http()
            issues = pre_issues(body)
            if issues:
                raise HTTPException(422, {"code": "WINGLET_TYPE_INVALID", "message": f"{len(issues)} problem(s): nothing was written.",
                                          "hint": "Correct the values listed below and try again.", "issues": issues})
            old_id, old_ver = rs.ruleset_id, rs.data[RULE_FILE]["meta"]["file_version"]
            ch = RuleValueChange(kind="values", file=RULE_FILE, edits=[], reason=body.reason.strip() or f"winglet type {body.type.id}",
                                 author=by, author_role=role, base_ruleset_id=old_id, base_file_version=old_ver, status="APPLIED")
            s.add(ch)
            s.flush()
            when = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            try:
                text, t, confs = candidate(rs, W, body.type, editing, by, when, ch.change_id, body.source.strip())
                new_rs = rules.apply_direct(RULE_FILE, text, by, note=f"{ch.change_id}: {ch.reason}", expected_ruleset_id=old_id)
            except RuleValueError as e:
                s.rollback()
                raise HTTPException(e.status, e.to_dict())
            except RuleValidationError as e:
                s.rollback()
                errs = [issue_out(i.to_dict()) for i in e.issues if i.severity == "ERROR"]
                audit.append(s, actor=by, actor_role=role, action="rule_values.rejected_invalid", entity_type="rule_file", entity_id=RULE_FILE,
                             detail={"issues": errs[:20], "kind": "winglet_type", "type_id": body.type.id})
                raise HTTPException(422, {"code": "WINGLET_TYPE_INVALID", "message": f"{len(errs)} problem(s): nothing was written; the type is not offered.",
                                          "hint": "Correct the values listed below and try again.", "issues": errs})
            except ApprovalError:
                s.rollback()
                raise wg_error(409, "RULE_VALUES_STALE", "the rule set changed while this type was being saved; nothing was written.",
                                 "Reload the page and save again.")
            except HTTPException:
                s.rollback()
                raise
            ch.edits = [{"rule_id": t["rule_id"], "field": c["field"], "old": None, "new": c["value"], "unit": c["unit"], "source": c["source"]}
                        for c in confs]
            ch.applied_ruleset_id, ch.applied_file_version = new_rs.ruleset_id, new_rs.file_versions.get(RULE_FILE)
            ch.preview = {"rule_changes": [c.to_dict() for c in diff_data(rs.data, new_rs.data)], "winglet_type": t}
            audit.append(s, actor=by, actor_role=role, action="rule_values.winglet_type_" + ("edited" if editing else "added"), entity_type="rule_file",
                         entity_id=RULE_FILE, detail={"change_id": ch.change_id, "type": t, "from_ruleset_id": old_id, "to_ruleset_id": new_rs.ruleset_id,
                                                      "from_file_version": old_ver, "to_file_version": ch.applied_file_version}, commit=False)
            s.commit()
            return {"change_id": ch.change_id, "type": t, "ruleset_id": new_rs.ruleset_id, "file_version": ch.applied_file_version,
                    "from_ruleset_id": old_id, "disclaimer": NOT_ANALYSIS}

    @app.get("/api/rules/values/winglet-types")
    def owner_types_page():
        """The Winglet types page: every type, the form (parameters per shape, words, units, allowed ranges)."""
        rs, _ = W_or_http()
        return {**types_out(rs), "form": form_out(rs), "file": RULE_FILE}

    @app.post("/api/rules/values/winglet-types/preview")
    def owner_type_preview(body: TypeIn, request: Request, edit: Optional[str] = None):
        """Validate a new or edited type exactly as the loader would. Stores nothing."""
        return preview(body, edit, who(current(request), body.name)[0])

    @app.post("/api/rules/values/winglet-types")
    def owner_type_add(body: TypeIn, request: Request):
        """Add a winglet type now (one person). Validated like the loader first; an invalid type is never written."""
        return apply(body, None, request)

    @app.put("/api/rules/values/winglet-types/{type_id}")
    def owner_type_edit(type_id: str, body: TypeIn, request: Request):
        """Edit one of the owner's winglet types (its version goes up; designs keep the version they were made with)."""
        return apply(body, type_id, request)


# ------------------------------------------------------------------ STEP helpers
def _read_step(data: bytes):
    import cadquery as cq

    from dronecad.generate.model import GenerationError
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "winglet.step"
        f.write_bytes(data)
        try:
            shp = cq.importers.importStep(str(f)).val()
        except Exception as e:  # noqa: BLE001
            raise GenerationError("WINGLET_STEP_INVALID", f"The winglet STEP could not be read ({str(e)[:200]}).", "Export it again as STEP AP214 / AP242.")
    if shp is None or not hasattr(shp, "Solids"):
        raise GenerationError("WINGLET_STEP_INVALID", "The winglet STEP holds no solid.", "Export the winglet as one closed solid.")
    return shp


def _to_design_frame(s, state_dir, up, shp):
    """Apply the move the wing upload got (unit scale, proposed orientation, saved 90-degree turns) to the winglet, so a winglet drawn in
    the coordinates of the wing file lands on the wing in DroneCAD's frame (same math as publish_job)."""
    import numpy as np

    from dronecad.geometry.analysis import analyse
    from dronecad.geometry.ingest import load_cad

    from .orientation_service import apply_to_rt
    from .pipeline import _transform_shape
    from .pipeline import ensure_upload_files, original_path
    c = up.confirm or {}
    ensure_upload_files(state_dir, up.id)
    L = load_cad(original_path(state_dir, up))
    a = analyse(L.mesh, c["part_class"], unit_scale=c["unit_scale"])
    if c.get("apply_orientation", True):
        R, t = np.array(a.rotation), np.array(a.translation_mm)
    else:
        R, t = np.eye(3), np.zeros(3)
    R, t = apply_to_rt(s, up, R, t)
    return _transform_shape(shp, c["unit_scale"], R, t)
