"""Glue between stored designs / assembly uploads and the pure bay check (dronecad.bay), plus its API routes (WP-B1, docs/BAY_CHECK.md).

    POST /api/designs/{id}/bay/check        check a battery / payload at a wanted position in a fuselage or wing design
    POST /api/uploads/{id}/bay/check        the same against an imported assembly (CHECK-ONLY: nothing is stored or generated)
    GET  /api/designs/{id}/bay/check/{hash} and /api/uploads/{id}/bay/check/{hash}   a cached result by its input hash
    GET  /api/bay/presets                   battery / payload presets, connector catalogue flags, editable form defaults

Results are cached by the hash of (normalised request, rule set, the geometry / masses / CG target the answer was computed from), in memory
and in <state>/bay_cache/. Nothing in the design or the upload is changed. Errors are {"code", "message", "hint"} with the HTTP status
of the code (422 bad input, 404 not found, 409 not ready / rule file or footprint missing).
install_bay(app, st, sm, rules) is the single line main.py needs.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi import Body, Depends, HTTPException

from dronecad.bay import BayError
from dronecad.bay.check import Context, input_hash, parse_request, run_check
from dronecad.bay.clearance import BoxHost, MeshHost, OtherItem, box_dict
from dronecad.mass.balance import BalanceError, BalanceInput, PointMass, balance_report, parse_point_masses
from dronecad.rules.cr_common import CrRuleError, require_payload_bays

from .db import Design, Project, Upload

CACHE_MAX = 200
_MEM: dict[str, dict] = {}
BAY_KINDS = ("battery", "payload")


def _err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "hint": hint})


def _http(e) -> HTTPException:
    return HTTPException(getattr(e, "status", 409), detail={"code": e.code, "message": getattr(e, "message", str(e)), "hint": getattr(e, "hint", "")})


def _box_of(bb) -> dict | None:
    if not bb or len(bb) != 6:
        return None
    return box_dict(bb[:3], bb[3:])


def _pm_boxes(pms: list[PointMass], skip: set[str]) -> list[OtherItem]:
    out = []
    for p in pms:
        if p.name in skip:
            continue
        half = [(v * 1000.0) / 2.0 for v in p.box_m] if p.box_m else [0.5, 0.5, 0.5]
        c = [v * 1000.0 for v in p.pos_m]
        out.append(OtherItem(p.name, "point_mass", box_dict([c[k] - half[k] for k in range(3)], [c[k] + half[k] for k in range(3)]), p.name))
    return out


def _installed(rs, options: dict) -> list[dict]:
    out = []
    for c in (options or {}).get("components") or []:
        cf = rs.components.get(c.get("component_id"))
        if cf is not None and cf.component.component_type in BAY_KINDS:
            out.append({"component_id": cf.component.id, "type": cf.component.component_type, "display_name": cf.component.display_name,
                        "label": c.get("label") or "", "rule_id": cf.component.rule_id})
    return out


def presets(rs) -> dict:
    """Everything the form needs: components of type battery / payload, the connector menu (with whether the footprint is known),
    the editable defaults (NOT rules) and the allowed choices, all from the rule files."""
    pb = require_payload_bays(rs)
    comps = []
    for cid, cf in sorted(rs.components.items()):
        c = cf.component
        if c.component_type in BAY_KINDS:
            comps.append({"id": cid, "kind": c.component_type, "name": c.display_name, "rule_id": c.rule_id, "mass_g": c.mass_g,
                          "dimensions_mm": [c.dimensions.length_mm, c.dimensions.width_mm, c.dimensions.height_mm], "cg_offset_mm": list(c.cg_offset_mm),
                          "cell_format": c.battery.cell_format if c.battery else None, "connectors": [k.id for k in (c.connectors or [])],
                          "sections": list(c.installable_in_sections),
                          "mass_range_g": [c.payload.mass_min_g, c.payload.mass_max_g] if c.payload and isinstance(c.payload.mass_min_g, (int, float)) and isinstance(c.payload.mass_max_g, (int, float)) else None})
    conns = []
    if rs.connectors is not None:
        for k in rs.connectors.connectors:
            conns.append({"id": k.id, "rule_id": k.rule_id, "use": k.use, "name": k.part_family_name, "footprint_known": k.footprint_known, "verified": k.verified})
    cn = rs.canopy
    return {
        "ruleset_id": rs.ruleset_id, "placeholder_rules": "payload_bays.yaml" in rs.placeholder_files, "components": comps, "connectors": conns,
        "defaults": {"is_rule": False, "payload_mass_range_g": [pb.ui_defaults.payload_mass_range_kg[0] * 1000, pb.ui_defaults.payload_mass_range_kg[1] * 1000],
                     "batteries_swappable": pb.ui_defaults.batteries_swappable, "note": pb.ui_defaults.note},
        "retention": {"rule_id": pb.retention.rule_id, "choices": list(pb.retention.retention_choices), "default": pb.retention.default_retention},
        "wire_classes": [{"id": w.id, "label": w.label} for w in pb.cable.wire_classes],
        "processes": ["none", "print", "epp"], "epp_clearance_status": pb.clearance.epp_pocket_clearance_status,
        "canopy": None if cn is None else {"rule_id": cn.opening.rule_id, "directions": list(cn.opening.swap_directions_allowed)},
        "tray": {"rule_id": pb.tray.rule_id, "max_tray_travel_mm": pb.tray.max_tray_travel_mm},
        "disclaimer": "Placeholder rule values; rule checks only.",
    }


def install_bay(app, st, sm, rules) -> None:
    from .assembly_service import MESH_CACHE, is_assembly_upload
    from .balance_service import cg_check, mirrored_fn, project_design_target, wing_plan
    from .pipeline import upload_dir

    def db():
        with sm() as s:
            yield s

    cache_dir = Path(st.state_dir) / "bay_cache"

    def cache_get(h: str) -> dict | None:
        if h in _MEM:
            return _MEM[h]
        f = cache_dir / f"{h}.json"
        if f.exists():
            try:
                _MEM[h] = json.loads(f.read_text(encoding="utf-8"))
                return _MEM[h]
            except (OSError, ValueError):
                return None
        return None

    def cache_put(h: str, res: dict) -> None:
        if len(_MEM) >= CACHE_MAX:
            _MEM.pop(next(iter(_MEM)))
        _MEM[h] = res
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / f"{h}.json").write_text(json.dumps(res, sort_keys=True), encoding="utf-8")
        except OSError:
            pass                                                   # the cache is an optimisation; the answer is already computed

    def need_balance(rs):
        if rs.balance is None:
            raise _err(409, "BALANCE_RULES_MISSING", f"Rule set {rs.ruleset_id} has no balance.yaml, so the CG before / after cannot be computed.",
                       "Add config/rules/balance.yaml (shipped with DroneCAD) through the rule approval flow.")

    # ------------------------------------------------------------ contexts
    def design_context(s, d: Design, req: dict) -> Context:
        rs = rules.active
        if d.status != "READY":
            raise _err(409, "BAY_NOT_READY", f"Design {d.id} is {d.status}; the bay check needs the generated parts.", "Wait for READY or regenerate the design.")
        up = s.get(Upload, d.upload_id)
        if is_assembly_upload(up):
            raise _err(409, "ASSEMBLY_NOT_SUPPORTED", "The bay check of an airframe production pack (assembly Make) is run on its upload.", "Use POST /api/uploads/{id}/bay/check on the assembly upload.")
        need_balance(rs)
        summary = d.summary or {}
        confirm = up.confirm or {}
        cls = confirm.get("part_class") or ((up.ingest or {}).get("analysis") or {}).get("part_class")
        host_kind = "fuselage" if cls == "fuselage" else "wing"
        from .balance_service import derived_point_masses
        pms = parse_point_masses((d.options or {}).get("point_masses") or []) + derived_point_masses(d)      # incl. the applied mounts / recovery masses
        plan, why, plan_notes = wing_plan(up, summary)
        wing_no = up.parts[0].part_no if up.parts else None
        target = project_design_target(d)
        notes = list(plan_notes)
        if d.ruleset_id and d.ruleset_id != rs.ruleset_id:
            notes.append(f"The design was generated with rule set {d.ruleset_id}; the bay check uses the active rule set {rs.ruleset_id}.")

        def bal(all_pms):
            return balance_report(BalanceInput(parts=list(d.parts), mirrored=mirrored_fn(summary, wing_no), point_masses=list(all_pms), plan=plan, balance_rules=rs.balance,
                                               check=cg_check(rs), no_mac_reason=why, notes=list(notes), design_target=target))
        # host: typed box, else the outer box of the printed shell parts shrunk by the wall on every side
        host, hnote = None, ""
        if req["available_mm"] is not None:
            host = BoxHost(req["available_mm"]["min"], req["available_mm"]["max"], "user_box", None, "interior box typed by the user")
        else:
            shell = [_box_of(p.bbox_mm) for p in d.parts if p.kind not in ("component", "fastener", "spar_tube", "dowel_pin", "purchased") and _box_of(p.bbox_mm)]
            if shell:
                wall = req["wall_mm"]
                if wall is None:
                    try:
                        wall = rs.process("print" if d.method == "print" else d.method).min_wall_thickness_mm
                        hnote = f"wall {wall:g} mm = minimum wall of the '{d.method}' process rule"
                    except StopIteration:
                        raise _err(422, "HOST_WALL_UNKNOWN", f"No wall thickness for method '{d.method}'.", "Give wall_mm or type the available interior box (available_mm).")
                else:
                    hnote = f"wall {wall:g} mm given by the user"
                lo = [min(b["min"][k] for b in shell) + wall for k in range(3)]
                hi = [max(b["max"][k] for b in shell) - wall for k in range(3)]
                try:
                    host = BoxHost(lo, hi, "design_part_boxes", wall, f"outer box of the {len(shell)} shell part(s) of design {d.id} shrunk by {hnote}; one wing panel only for a wing")
                except ValueError:
                    raise _err(422, "HOST_TOO_SMALL", "The design's outer box is smaller than twice the wall.", "Give a smaller wall_mm or type the available interior box (available_mm).")
        skip = {req["replace_point_mass"]} if req.get("replace_point_mass") else set()
        others = [OtherItem(p.name, "component", _box_of(p.bbox_mm), p.part_no) for p in d.parts if p.kind == "component" and _box_of(p.bbox_mm)] + _pm_boxes(pms, skip)
        fp = {"design": d.id, "parts": [[p.part_no, p.mass_kg, p.centroid_m, p.bbox_mm] for p in d.parts], "options": {k: (d.options or {}).get(k) for k in ("point_masses", "components", "mounts", "recovery")},
              "cg_target": target, "method": d.method, "wall": req["wall_mm"], "plan": None if plan is None else [plan.semispan_m, plan.root_chord_m, plan.tip_chord_m, plan.le_sweep_deg]}
        return Context(rs, host_kind, host, others, pms, bal, _installed(rs, d.options), d.method, False, notes, fp)

    def assembly_context(s, up: Upload, req: dict) -> Context:
        rs = rules.active
        if not is_assembly_upload(up):
            raise _err(409, "NOT_AN_ASSEMBLY", f"Upload {up.id} is not an imported assembly.", "Use POST /api/designs/{id}/bay/check on a generated design.")
        if up.status != "READY":
            raise _err(409, "BAY_NOT_READY", f"Upload {up.id} is {up.status}; confirm the assembly bodies first.", "Confirm the bodies, then check again.")
        need_balance(rs)
        from dronecad.mass.rollup import PartMassInput, part_mass
        from . import materials_service
        eff = materials_service.effective_rules(s, rs)
        parts, bodies = [], []
        for p in up.parts:
            mn = part_mass(PartMassInput(p.part_no, p.name, p.volume_m3, tuple(p.centroid_m) if p.centroid_m else None, p.material_id, p.volume_trusted, parent=up.filename), eff)
            parts.append(SimpleNamespace(part_no=p.part_no, name=p.name, mass_kg=mn.mass_kg, qty=1, centroid_m=p.centroid_m, bbox_mm=p.bbox_mm))
            if _box_of(p.bbox_mm):
                bodies.append((p, _box_of(p.bbox_mm)))
        plan, why, plan_notes = wing_plan(up, None)
        target = None
        pr = s.get(Project, up.project_id)
        if pr is not None and pr.cg_target:
            target = pr.cg_target
        notes = [*plan_notes, "Imported assembly: CHECK-ONLY. Nothing is stored or generated. The CG before is the confirmed bodies' mass (lower bound where a body has no material) and "
                 "no point masses are stored on an assembly.", "Assembly bounding boxes are conservative: a box overlap is a WARN to review in CAD."]
        if why:
            notes.append(f"No wing MAC: {why}.")

        def bal(all_pms):
            return balance_report(BalanceInput(parts=parts, mirrored=lambda n: False, point_masses=list(all_pms), plan=plan, balance_rules=rs.balance, check=cg_check(rs),
                                               no_mac_reason=why, notes=list(notes), design_target=target))
        pos = req["position_mm"]
        host = None
        if req["available_mm"] is not None:
            host = BoxHost(req["available_mm"]["min"], req["available_mm"]["max"], "user_box", None, "interior box typed by the user")
        else:
            cands = [(p, b) for p, b in bodies if p.part_class == "skin" and all(b["min"][k] <= pos[k] <= b["max"][k] for k in range(3))]
            if cands:
                p, b = min(cands, key=lambda pb_: (pb_[1]["max"][0] - pb_[1]["min"][0]) * (pb_[1]["max"][1] - pb_[1]["min"][1]) * (pb_[1]["max"][2] - pb_[1]["min"][2]))
                wall = req["wall_mm"]
                mesh = None
                try:
                    import numpy as np
                    from dronecad.geometry import assembly as asm
                    cache = asm.load_meshes(upload_dir(st.state_dir, up.id) / MESH_CACHE, up.sha256)
                    idx = int(p.part_no.rsplit("-B", 1)[1]) - 1
                    if cache and idx in cache:
                        mesh = cache[idx].copy()
                        R = np.array(up.ingest["assembly"]["axes"]["rotation_to_aircraft"], float) if (up.confirm or {}).get("apply_orientation") else np.eye(3)
                        so = ((up.confirm or {}).get("orientation_applied") or {}).get("matrix")        # saved orientation, as published: S @ R
                        if so is not None:
                            R = np.array(so, float) @ R
                        mesh.vertices = mesh.vertices @ R.T
                except (OSError, ValueError, KeyError, IndexError):
                    mesh = None
                if mesh is not None and len(mesh.faces):
                    host = MeshHost(mesh, wall, "assembly_skin_mesh", f"outer surface of body {p.part_no} sliced along X; a hollow body's cavity is used as is, a solid silhouette is shrunk by wall_mm")
                else:
                    if wall is None:
                        raise _err(422, "HOST_WALL_UNKNOWN", f"Body {p.part_no} has no stored mesh and no wall thickness is known.", "Give wall_mm or type the available interior box (available_mm).")
                    try:
                        host = BoxHost([b["min"][k] + wall for k in range(3)], [b["max"][k] - wall for k in range(3)], "assembly_body_box", wall,
                                       f"bounding box of body {p.part_no} shrunk by wall {wall:g} mm")
                    except ValueError:
                        raise _err(422, "HOST_TOO_SMALL", f"Body {p.part_no} is smaller than twice the wall.", "Give a smaller wall_mm.")
        others = []
        for p, b in bodies:
            if p.part_class == "skin":
                continue                                    # shells are the host or the aircraft skin, not obstacles
            others.append(OtherItem(p.name, "body", b, p.part_no))
        fp = {"upload": up.id, "sha": up.sha256, "parts": [[p.part_no, p.material_id, p.volume_m3, p.centroid_m, p.bbox_mm, p.part_class] for p in up.parts],
              "confirm": up.confirm, "cg_target": target, "wall": req["wall_mm"]}
        return Context(rs, "assembly" if host is not None and host.source != "user_box" else "box", host, others, [], bal, [], None, True, notes, fp)

    # ------------------------------------------------------------ routes
    def run(s, ctx: Context, raw: dict, scope: dict) -> dict:
        try:
            pb = require_payload_bays(ctx.rs)
            req = parse_request(raw, pb)
            h = input_hash(req, ctx)
            hit = cache_get(h)
            if hit is not None:
                return {**hit, "cached": True}
            res = run_check(ctx, raw)
        except (BayError, CrRuleError) as e:
            raise _http(e)
        except BalanceError as e:
            raise _http(BayError(e.code, e.message, e.hint, 409))
        res = {**res, "input_hash": h, **scope}
        cache_put(h, res)
        return {**res, "cached": False}

    def raw_ctx(build, s, obj, raw):
        try:
            req = parse_request(raw, require_payload_bays(rules.active))
            return build(s, obj, req)
        except (BayError, CrRuleError) as e:
            raise _http(e)
        except BalanceError as e:
            raise _http(BayError(e.code, e.message, e.hint, 409))

    @app.get("/api/bay/presets")
    def bay_presets():
        try:
            return presets(rules.active)
        except CrRuleError as e:
            raise _http(e)

    @app.post("/api/designs/{did}/bay/check")
    def design_bay_check(did: int, body: dict = Body(...), s=Depends(db)):
        d = s.get(Design, did)
        if not d:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {did} not found", "")
        s.expire_all()
        ctx = raw_ctx(design_context, s, d, body)
        return run(s, ctx, body, {"design_id": did, "scope": "design"})

    @app.post("/api/uploads/{uid}/bay/check")
    def upload_bay_check(uid: int, body: dict = Body(...), s=Depends(db)):
        up = s.get(Upload, uid)
        if not up:
            raise _err(404, "UPLOAD_NOT_FOUND", f"upload {uid} not found", "")
        ctx = raw_ctx(assembly_context, s, up, body)
        return run(s, ctx, body, {"upload_id": uid, "scope": "assembly"})

    def cached(kind: str, oid: int, h: str):
        r = cache_get(h) if len(h) == 64 and all(c in "0123456789abcdef" for c in h) else None
        if r is None or r.get("scope") != kind or r.get(f"{kind}_id" if kind != "assembly" else "upload_id") != oid:
            raise _err(404, "BAY_RESULT_NOT_FOUND", f"No cached bay check {h[:12]} for this {'upload' if kind == 'assembly' else kind}.", "Run the check again (POST).")
        return {**r, "cached": True}

    @app.get("/api/designs/{did}/bay/check/{h}")
    def design_bay_cached(did: int, h: str):
        return cached("design", did, h)

    @app.get("/api/uploads/{uid}/bay/check/{h}")
    def upload_bay_cached(uid: int, h: str):
        return cached("assembly", uid, h)
    app.state.bay_design_context = design_context           # read by baygen_service.py (the printable bay generator builds the same host / balance context)
