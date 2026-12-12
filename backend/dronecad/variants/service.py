"""Glue between stored uploads / designs and the pure variant modules: creates variant designs with the existing generators
(through the normal job runner), finds each variant's current version, runs the balance and DFM modules per variant, and
writes the propagation record. Never changes the source upload or any stored geometry."""
from __future__ import annotations

import io
import json
import zipfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from . import DISCLAIMER, VariantError, counts, finding
from . import assembly_map, balance_plan, compare as cmpmod, interfaces, propagation as prop

LIFTING = ("wing", "horizontal_tail", "vertical_tail", "control_surface")
PRINTABLE = LIFTING + ("fuselage",)


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def var_rules(rs):
    if getattr(rs, "variants", None) is None:
        raise VariantError("VARIANT_RULES_MISSING", f"Rule set {rs.ruleset_id} has no variants.yaml, so no variant methods, interfaces "
                           "or comparison settings are defined.", "Add config/rules/variants.yaml (shipped with DroneCAD) through the "
                           "rule approval flow.", status=409)
    return rs.variants


def is_assembly(up) -> bool:
    return (up.ingest or {}).get("source_kind") == "assembly"


def availability(up, vdef) -> tuple[bool, str]:
    """Can this variant be made from this upload? (ok, reason-if-not)."""
    if is_assembly(up):
        return True, ""
    if not up.parts:
        return False, "the upload has no confirmed part"
    if up.parts[0].mesh_derived:
        return False, "the upload is mesh-derived (no B-rep); generators need a STEP/IGES solid"
    cls = up.parts[0].part_class
    if vdef.design_method in ("composite", "foam_plastic") and cls not in LIFTING:
        return False, f"the {vdef.design_method} generator builds lifting surfaces (wing, tail); this upload is a {cls.replace('_', ' ')}"
    if vdef.design_method == "print" and cls not in PRINTABLE:
        return False, f"the print generator builds lifting surfaces and fuselage sections; this upload is a {cls.replace('_', ' ')}"
    return True, ""


# ------------------------------------------------------------------ validation of shared inputs
def validate_shared(values: dict, fields: list[str], rs) -> dict:
    """Normalise and validate shared-input values (422 VariantError with the generator's own message on a bad value)."""
    from dronecad.generate.components import DEFAULT_RETENTION, with_default_retention
    from dronecad.generate.model import GenerationError
    from dronecad.mass.balance import BalanceError, parse_point_masses
    out = prop.shared_inputs(values, fields)
    if "default_retention" in out and out["default_retention"] not in ("screws", "snap", "auto"):
        raise VariantError("VARIANT_BAD_INPUT", f"default_retention '{out['default_retention']}' is not a hatch retention.",
                           "Use screws, snap or auto.")
    if "components" in out:
        if not isinstance(out["components"], list):
            raise VariantError("VARIANT_BAD_INPUT", "components must be a list of placements.", "Send [] for no components.")
        for c in out["components"]:
            if not isinstance(c, dict) or c.get("component_id") not in rs.components:
                raise VariantError("VARIANT_BAD_INPUT", f"Unknown component '{c.get('component_id') if isinstance(c, dict) else c}'.",
                                   f"Known: {', '.join(sorted(rs.components))}.")
        try:
            out["components"] = with_default_retention(out["components"], out.get("default_retention") or values.get("default_retention") or DEFAULT_RETENTION)
        except GenerationError as e:
            raise VariantError("VARIANT_BAD_INPUT", e.message, e.hint) from None
    if "control_surfaces" in out and not isinstance(out["control_surfaces"], list):
        raise VariantError("VARIANT_BAD_INPUT", "control_surfaces must be a list.", "Send [] for none; each item {name, polygon_mm} or "
                           "{name, span_from_frac, span_to_frac, hinge_chord_frac}.")
    if "point_masses" in out:
        try:
            out["point_masses"] = [p.to_dict() for p in parse_point_masses(out["point_masses"])]
        except BalanceError as e:
            raise VariantError("VARIANT_BAD_INPUT", f"{e.code}: {e.message}", e.hint) from None
    return out


def check_method_inputs(method: str, values: dict, key: str) -> None:
    if method in ("composite", "foam_plastic"):
        snap = [c.get("label") or c.get("component_id") for c in values.get("components") or [] if c.get("retention") == "snap"]
        if snap:
            raise VariantError("SNAP_FIT_PRINT_ONLY", f"Variant '{key}' ({method}): snap-fit hatch covers are generated for printed wings only "
                               f"({', '.join(map(str, snap))}).", "Use retention 'auto' (snap where printed, laminate retention elsewhere) or 'screws'.")


# ------------------------------------------------------------------ the service
class VariantService:
    def __init__(self, settings, sm, rules, runner):
        self.st, self.sm, self.rules, self.runner = settings, sm, rules, runner

    # ---- lookups
    def designs_of(self, s, vs) -> dict:
        """variant id -> current Design (newest design version tagged with this set and variant), or None."""
        from dronecad.app.db import Design
        cur: dict = {v["id"]: None for v in vs.variants}
        for d in s.query(Design).filter(Design.project_id == vs.project_id, Design.upload_id == vs.upload_id).order_by(Design.id):
            tag = (d.options or {}).get("variant") or {}
            if tag.get("set_id") == vs.id and tag.get("variant_id") in cur:
                cur[tag["variant_id"]] = d
        return cur

    def history_of(self, s, vs) -> dict:
        from dronecad.app.db import Design
        h: dict = {v["id"]: [] for v in vs.variants}
        for d in s.query(Design).filter(Design.project_id == vs.project_id, Design.upload_id == vs.upload_id).order_by(Design.id):
            tag = (d.options or {}).get("variant") or {}
            if tag.get("set_id") == vs.id and tag.get("variant_id") in h:
                h[tag["variant_id"]].append({"design_id": d.id, "number": d.number, "status": d.status,
                                             "previous_design_id": (d.options or {}).get("previous_design_id")})
        return h

    # ---- create
    def create(self, s, up, body) -> tuple:
        from dronecad.app.db import Design
        from .db import VariantSet
        rs = self.rules.active
        R = var_rules(rs)
        if up.status != "READY":
            raise VariantError("UPLOAD_NOT_CONFIRMED", f"Upload {up.id} is {up.status}; variants are made from a confirmed source.",
                               "Confirm the geometry (or the assembly bodies) first.", status=409)
        ids = [str(v).strip() for v in body.variants]
        if not ids:
            raise VariantError("VARIANTS_EMPTY", "No variants requested.", f"Choose one or more of: {', '.join(v.id for v in R.variants)}.")
        dup = sorted({v for v in ids if ids.count(v) > 1})
        if dup:
            raise VariantError("VARIANT_DUPLICATE", f"Variant(s) {', '.join(dup)} requested more than once.", "List each variant once.")
        unknown = [v for v in ids if R.variant(v) is None]
        if unknown:
            raise VariantError("VARIANT_UNKNOWN", f"Unknown variant(s): {', '.join(unknown)}.",
                               f"Known variants (variants.yaml): {', '.join(v.id for v in R.variants)}.")
        order = [v.id for v in R.variants]
        ids.sort(key=order.index)                                 # rule order: deterministic everywhere
        defs = [R.variant(v) for v in ids]
        bad = [(d.id, why) for d in defs for ok, why in [availability(up, d)] if not ok]
        if bad:
            raise VariantError("VARIANT_METHOD_UNSUPPORTED", "; ".join(f"'{k}': {w}" for k, w in bad) + ".",
                               "Leave those variants out, or upload a source the generator supports (one wing / tail solid as STEP).")
        ref = body.reference_variant or (R.comparison.reference_variant if R.comparison.reference_variant in ids else ids[0])
        if ref not in ids:
            raise VariantError("VARIANT_REFERENCE_UNKNOWN", f"reference_variant '{ref}' is not one of the requested variants ({', '.join(ids)}).",
                               "Choose a requested variant as the reference, or omit it to use the rule default.")
        fields = list(R.propagation.shared_inputs)
        base = None
        if body.base_design_id is not None and body.shared_inputs is not None:
            raise VariantError("VARIANT_BASE_AMBIGUOUS", "Give either base_design_id or shared_inputs, not both.",
                               "base_design_id copies the shared inputs of that design version; shared_inputs sets them explicitly.")
        if body.base_design_id is not None:
            base = s.get(Design, body.base_design_id)
            if base is None or base.upload_id != up.id:
                raise VariantError("VARIANT_BASE_FOREIGN", f"Design {body.base_design_id} is not a design of upload {up.id}.",
                                   "Use a design generated from this upload as the base, or omit base_design_id.")
            raw = prop.shared_inputs(base.options, fields)
        else:
            raw = dict(body.shared_inputs or {})
            extra = sorted(set(raw) - set(fields))
            if extra:
                raise VariantError("VARIANT_BAD_INPUT", f"Unknown shared input(s): {', '.join(extra)}.", f"Shared inputs: {', '.join(fields)}.")
        shared = validate_shared(raw, fields, rs)
        if is_assembly(up):
            if any(shared[f] for f in ("components", "control_surfaces")):
                raise VariantError("VARIANT_BAD_INPUT", "Components and control surfaces cannot be installed in an assembly variant set "
                                   "(no geometry is generated for assembly bodies).", "Send only point_masses for an assembly source.")
        for d in defs:
            if not is_assembly(up):
                check_method_inputs(d.design_method, shared, d.id)
        who = body.created_by.strip()
        name = (body.name or "").strip() or f"{up.filename} variants"
        vs = VariantSet(project_id=up.project_id, upload_id=up.id, name=name[:200], source_kind="assembly" if is_assembly(up) else "design",
                        source={"filename": up.filename, "sha256": up.sha256, "confirmed_at": (up.confirm or {}).get("confirmed_at"),
                                "part_class": up.parts[0].part_class if up.parts and not is_assembly(up) else "assembly",
                                "base_design_id": base.id if base else None},
                        reference_variant=ref, ruleset_id=rs.ruleset_id, created_by=who, shared_inputs=shared,
                        variants=[{"id": d.id, "display_name": d.display_name, "method": d.design_method if not is_assembly(up) else "mapped",
                                   "part_suffix": d.part_suffix, "rule_id": d.rule_id, "rule_version": d.version, "diverged": False,
                                   "diverged_fields": [], "diverge_reason": None, "diverged_by": None, "diverged_at": None} for d in defs],
                        record=[])
        s.add(vs)
        s.flush()
        new = []
        when = utcnow()
        if not is_assembly(up):
            for d in defs:
                dd = self._new_design(s, up, d, shared, who, vs, when)
                new.append(dd)
        vs.record = [prop.record_entry(1, "create", when, who, fields=fields, source=f"design {base.id}" if base else "explicit inputs",
                                       values=shared, note=f"reference {ref}",
                                       results=[{"variant": d.options["variant"]["variant_id"], "action": "new_version", "new_design_id": d.id}
                                                for d in new] or [{"variant": d.id, "action": "mapped"} for d in defs])]
        s.commit()
        for d in new:                                            # after the commit: an inline runner generates right here
            self.runner.enqueue("generate", d.id)
        s.expire_all()
        return vs, new

    def _options(self, up, vdef, shared: dict, rs, vs) -> dict:
        o = vdef.design_options
        opts = {"printer_id": None, "material_id": None, "segments": None, "infill_pct": None, "fuselage_upload_id": None, "wing_x_mm": None,
                "components": shared.get("components", []), "default_retention": shared.get("default_retention", "auto"),
                "control_surfaces": shared.get("control_surfaces", []), "quick_release": bool(shared.get("quick_release"))}
        if vdef.design_method == "print":
            try:
                pr = rs.printer(o.printer_id if o and o.printer_id else None)
            except StopIteration:
                raise VariantError("VARIANT_BAD_PRINTER", f"Printer '{o.printer_id}' (variants.yaml {vdef.rule_id}) is not in printers.yaml.",
                                   "Fix design_options.printer_id through the rule approval flow.") from None
            mat = (o.material_id if o and o.material_id else None) or pr.supported_materials[0]
            if mat not in pr.supported_materials:
                raise VariantError("VARIANT_BAD_PRINTER", f"Printer '{pr.id}' is not configured to print '{mat}' ({vdef.rule_id}).",
                                   f"Allowed: {', '.join(pr.supported_materials)}.")
            opts.update(printer_id=pr.id, material_id=mat, segments=o.segments_count if o else None, infill_pct=o.infill_pct if o else None,
                        quick_release=bool(shared.get("quick_release") or (o.quick_release if o else False)))
        if shared.get("point_masses"):
            opts["point_masses"] = shared["point_masses"]
        opts["variant"] = {"set_id": vs.id, "variant_id": vdef.id, "part_suffix": vdef.part_suffix, "rule_id": vdef.rule_id}
        return opts

    def _new_design(self, s, up, vdef, shared, who, vs, when):
        from dronecad.app.db import Design, next_design_number
        rs = self.rules.active
        opts = self._options(up, vdef, shared, rs, vs)
        if opts.get("point_masses"):
            opts["point_masses_updated"] = {"by": who, "at": when}
        n = next_design_number(s, up.project_id)
        d = Design(project_id=up.project_id, upload_id=up.id, number=n, method=vdef.design_method, created_by=who, options=opts)
        s.add(d)
        s.flush()
        return d

    # ---- per-variant state
    def _variant_infos(self, s, vs, cur: dict, fields) -> list[dict]:
        from dronecad.app.release import effective_state
        out = []
        for v in vs.variants:
            d = cur.get(v["id"])
            out.append({"key": v["id"], "design_id": d.id if d else None, "state": effective_state(d) if d else None,
                        "status": d.status if d else None, "inputs": prop.shared_inputs(d.options, fields) if d else None,
                        "diverged": v.get("diverged"), "diverged_fields": v.get("diverged_fields") or [],
                        "diverge_reason": v.get("diverge_reason"), "diverged_by": v.get("diverged_by")})
        return out

    # ---- propagate / diverge
    def propagate(self, s, vs, body) -> dict:
        from dronecad.app.db import Design, Upload
        rs = self.rules.active
        R = var_rules(rs)
        allowed = list(R.propagation.shared_inputs)
        if vs.source_kind == "assembly":
            allowed = [f for f in allowed if f == "point_masses"]
        if (body.source_variant is None) == (body.changes is None):
            raise VariantError("VARIANT_PROPAGATE_INPUT", "Give exactly one of source_variant (copy that variant's current inputs to the others) "
                               "or changes ({field: value}).", f"Shared inputs: {', '.join(allowed)}.")
        cur = self.designs_of(s, vs)
        if body.source_variant is not None:
            if body.source_variant not in cur:
                raise VariantError("VARIANT_UNKNOWN", f"'{body.source_variant}' is not a variant of set {vs.id}.",
                                   f"Variants: {', '.join(cur)}.")
            src = cur[body.source_variant]
            if src is None:
                raise VariantError("VARIANT_NO_DESIGN", f"Variant '{body.source_variant}' has no design yet.", "Wait for it to be created.")
            src_vals = prop.shared_inputs(src.options, allowed)
            fields = list(body.fields) if body.fields else prop.diff(vs.shared_inputs or {}, src_vals, allowed)
            raw = {f: src_vals[f] for f in fields if f in src_vals}
            source = f"variant {body.source_variant} (design {src.id})"
        else:
            raw = dict(body.changes)
            fields = list(raw)
            source = "explicit change"
        bad = sorted(set(fields) - set(allowed))
        if bad:
            raise VariantError("VARIANT_BAD_INPUT", f"Field(s) {', '.join(bad)} cannot be propagated in this set.", f"Allowed: {', '.join(allowed)}.")
        if not fields:
            raise VariantError("NOTHING_TO_PROPAGATE", f"The source's shared inputs already equal the set's ({vs.id}).",
                               "Edit the source variant first (components, control surfaces, point masses), or send explicit changes.")
        new_vals = validate_shared({**(vs.shared_inputs or {}), **raw}, allowed, rs)
        infos = self._variant_infos(s, vs, cur, allowed)
        if vs.source_kind == "assembly":                          # mapped bodies read the set's point masses directly
            actions = [{"variant": v["id"], "design_id": None, "fields": fields, "skipped_fields": [], "action": "set_updated",
                        "reason": "assembly variants use the set's point masses (no design versions)"} for v in vs.variants]
        else:
            actions = prop.plan_actions(new_vals, fields, infos)
        method = {v["id"]: v["method"] for v in vs.variants}
        for a in actions:
            if a["action"] == "new_version":
                check_method_inputs(method[a["variant"]], new_vals, a["variant"])
        who = body.created_by.strip()
        when = utcnow()
        created = []
        up = s.get(Upload, vs.upload_id)
        for a in actions:
            d = cur.get(a["variant"])
            if a["action"] == "new_version":
                from dronecad.app.db import next_design_number
                n = next_design_number(s, vs.project_id)
                opts = {**d.options, **{f: new_vals[f] for f in a["fields"]}, "previous_design_id": d.id}
                if "point_masses" in a["fields"]:
                    opts["point_masses_updated"] = {"by": who, "at": when}
                nd = Design(project_id=d.project_id, upload_id=d.upload_id, number=n, method=d.method, created_by=who, options=opts)
                s.add(nd)
                s.flush()
                a["new_design_id"] = nd.id
                created.append(nd)
            elif a["action"] == "point_masses":
                log = list((d.options or {}).get("point_masses_log") or [])[-99:]
                pm = new_vals["point_masses"]
                log.append({"by": who, "at": when, "count": len(pm), "total_g": round(sum(float(p["mass_g"]) for p in pm), 3),
                            "source": f"variant set {vs.id} propagation"})
                d.options = {**d.options, "point_masses": pm, "point_masses_updated": {"by": who, "at": when}, "point_masses_log": log}
                a["updated_design_id"] = d.id
        for f in fields:
            vs.shared_inputs = {**(vs.shared_inputs or {}), f: new_vals[f]}
        seq = len(vs.record or []) + 1
        entry = prop.record_entry(seq, "propagate", when, who, fields=fields, source=source, values={f: new_vals[f] for f in fields},
                                  note=(body.note or "").strip()[:500], results=actions)
        vs.record = list(vs.record or []) + [entry]
        vs.version = (vs.version or 1) + 1
        s.commit()
        for a in actions:                                         # package balance sections follow the new point masses
            if a["action"] == "point_masses":
                self._refresh_balance(s, s.get(Design, a["updated_design_id"]), up, rs)
        for nd in created:
            self.runner.enqueue("generate", nd.id)
        s.expire_all()
        return entry

    def _refresh_balance(self, s, d, up, rs) -> None:
        if d is None or d.status != "READY":
            return
        from dronecad.app.balance_service import design_balance, refresh_package
        from dronecad.app.storage import get_store
        from dronecad.mass.balance import BalanceError
        pkg = self.st.state_dir / "designs" / str(d.id) / "package"
        try:
            rep = design_balance(d, up, d.parts, rs)
        except BalanceError as e:
            rep, err = None, e
        else:
            err = None
        if refresh_package(pkg, rep, err):
            get_store().sync_up(pkg.parent, f"designs/{d.id}")

    def diverge(self, s, vs, vid: str, body) -> dict:
        R = var_rules(self.rules.active)
        allowed = list(R.propagation.shared_inputs)
        v = next((x for x in vs.variants if x["id"] == vid), None)
        if v is None:
            raise VariantError("VARIANT_UNKNOWN", f"'{vid}' is not a variant of set {vs.id}.", f"Variants: {', '.join(x['id'] for x in vs.variants)}.",
                               status=404)
        bad = sorted(set(body.fields or []) - set(allowed))
        if bad:
            raise VariantError("VARIANT_BAD_INPUT", f"Unknown shared input(s): {', '.join(bad)}.", f"Shared inputs: {', '.join(allowed)}.")
        reason = (body.reason or "").strip()
        if body.diverged and len(reason) < 3:
            raise VariantError("DIVERGE_REASON_REQUIRED", f"Diverging '{vid}' needs a reason (recorded in the propagation record).",
                               "Say why this variant keeps its own inputs, e.g. 'composite wing uses the larger servo'.")
        who = body.updated_by.strip()
        when = utcnow()
        nv = []
        for x in vs.variants:
            if x["id"] == vid:
                x = {**x, "diverged": bool(body.diverged), "diverged_fields": sorted(body.fields or []) if body.diverged else [],
                     "diverge_reason": reason if body.diverged else None, "diverged_by": who if body.diverged else None,
                     "diverged_at": when if body.diverged else None}
            nv.append(x)
        vs.variants = nv
        entry = prop.record_entry(len(vs.record or []) + 1, "diverge" if body.diverged else "rejoin", when, who,
                                  fields=sorted(body.fields or []) if body.diverged else [], note=reason[:500], variant=vid)
        vs.record = list(vs.record or []) + [entry]
        vs.version = (vs.version or 1) + 1
        s.commit()
        return entry

    # ---- comparison
    def _design_row(self, s, vs, v, d, up, rs, R, *, dfm: bool, volume: float) -> dict:
        from dronecad.app.balance_service import design_balance, mirrored_fn
        from dronecad.app.release import effective_state
        from dronecad.mass.balance import BalanceError
        vdef = R.variant(v["id"])
        row = {"key": v["id"], "display_name": v["display_name"], "method": v["method"], "part_suffix": v["part_suffix"], "rule_id": v["rule_id"],
               "design_id": d.id if d else None, "number": d.number if d else None, "status": d.status if d else "NO_DESIGN",
               "state": effective_state(d) if d else None, "error": d.error if d else None, "diverged": v.get("diverged"),
               "diverged_fields": v.get("diverged_fields") or [], "diverge_reason": v.get("diverge_reason"),
               "mass_g": None, "cg_mm": None, "cg_pct_mac": None, "part_count": None, "parts_per_aircraft": None, "process_families": {},
               "cost": None, "cost_error": None, "findings": None, "balance": None, "balance_error": None, "bom": None, "parts": None,
               "components": [], "summary": None}
        if d is None or d.status != "READY":
            return row
        mir = mirrored_fn(d.summary, up.parts[0].part_no if up.parts else None)
        parts = [{"part_no": p.part_no, "name": p.name, "kind": p.kind, "process": p.process, "material_id": p.material_id,
                  "standard": bool(p.standard), "qty": p.qty, "mass_kg": p.mass_kg, "bbox_mm": p.bbox_mm, "features": p.features or [],
                  "centroid_m": p.centroid_m} for p in d.parts]
        bom = []
        for p in d.parts:
            pe = vdef.for_process(p.process) if vdef else None
            q = int(p.qty or 1) * (2 if mir(p.part_no) else 1)
            bom.append({"part_no": p.part_no, "name": p.name, "kind": p.kind, "material_id": p.material_id, "process": p.process,
                        "process_family": pe.process_family if pe else None, "dfm_process": pe.dfm_process if pe else None, "qty": q,
                        "mass_g": None if p.mass_kg is None else round(p.mass_kg * 1000, 3),
                        "volume_cm3": None if p.volume_m3 is None else round(p.volume_m3 * 1e6, 3),
                        "centroid_mm": [round(c * 1000, 2) for c in p.centroid_m] if p.centroid_m else None, "standard": bool(p.standard)})
        fam: dict[str, int] = {}
        for b in bom:
            k = b["process_family"] or "unmapped"
            fam[k] = fam.get(k, 0) + 1
        # pass / review / fail of the design checks PLUS the balance (CG) checks as the release gate evaluates them (the design's own rule
        # set, no movable battery): the same numbers as the design page, dashboard and project tree. balance = checked | not_checked (+ code).
        from dronecad.app.balance_service import balance_check, check_counts
        row.update(parts=parts, bom=bom, part_count=len(bom), parts_per_aircraft=sum(b["qty"] for b in bom), process_families=fam,
                   findings=check_counts(d.findings, balance_check(s, d, self.rules)), components=(d.summary or {}).get("components") or [], summary=d.summary)
        try:
            pms = (d.options or {}).get("point_masses") or []
            bname = balance_plan.battery_name(pms, R.balance.battery_point_mass_name)
            rep = design_balance(d, up, d.parts, rs, movable=bname)
            row.update(mass_g=rep["total_mass_g"], cg_mm=rep["cg_mm"], cg_pct_mac=rep["cg_pct_mac"],
                       balance={"total_mass_g": rep["total_mass_g"], "structure_mass_g": rep["structure_mass_g"], "cg_mm": rep["cg_mm"],
                                "cg_pct_mac": rep["cg_pct_mac"], "mac": rep["mac"], "envelope": rep["envelope"], "point_masses": rep["point_masses"],
                                "suggestion": rep["suggestion"], "findings": counts(rep["findings"]), "battery": bname,
                                "no_mac_reason": rep.get("no_mac_reason")})
        except BalanceError as e:
            row["balance_error"] = e.to_dict()
            row["mass_g"] = round(sum((b["mass_g"] or 0) * b["qty"] for b in bom), 2)
        if dfm:
            row.update(self._design_cost(d, up, rs, bom, volume))
        return row

    def _cost(self, parts_in, prefer: dict, material: dict, rs, volume: float) -> dict:
        from dronecad.dfm.plan import Volume, _totals, plan_part
        vol = Volume(float(volume))
        rows = [plan_part(replace(p, material_id=material.get(p.part_no) or p.material_id), rs.dfm, rs, vol, prefer.get(p.part_no), None)
                for p in parts_in]
        t = _totals(rows)
        chosen = {r["part_no"]: r.get("chosen_process") for r in rows}
        fails = sum(1 for r in rows for f in r["findings"] if f["status"] == "FAIL" and f.get("process") == r.get("chosen_process"))
        return {"cost": {"volume_per_month": volume, "unit_eur": t["parts_cost_eur_per_aircraft"], "tooling_eur": t["tooling_eur"],
                         "tool_sets": t["tool_sets"], "by_process": t["by_process"], "not_costed": t["not_costed"], "chosen": chosen,
                         "chosen_process_fail_findings": fails, "note": t["note"]}, "cost_error": None}

    def _design_cost(self, d, up, rs, bom, volume) -> dict:
        from dronecad.app import production_service as ps
        from dronecad.dfm import DfmError
        if rs.dfm is None:
            return {"cost": None, "cost_error": "DFM_RULES_MISSING: no dfm_processes.yaml in the active rule set."}
        glb = self.st.state_dir / "designs" / str(d.id) / "model.glb"
        if not glb.exists():
            from dronecad.app.storage import get_store
            get_store().sync_down(f"designs/{d.id}", glb.parent)
        try:
            pin = ps.design_parts(d, up, glb, "auto", ps.draft_limits(rs), self.st.state_dir / "dfm_cache", rs)
            return self._cost(pin, {b["part_no"]: b.get("dfm_process") for b in bom}, {}, rs, volume)
        except DfmError as e:
            return {"cost": None, "cost_error": f"{e.code}: {e.message} {e.hint}".strip()}
        except Exception as e:  # noqa: BLE001 - a DFM measurement bug must not hide the rest of the comparison
            return {"cost": None, "cost_error": f"DFM_INTERNAL: the DFM measurement of design {d.id} failed ({type(e).__name__}: {e}). "
                                                "Hint: this is a bug in the DFM module; the rest of the comparison is unaffected."}

    def _assembly_row(self, s, vs, v, up, rs, R, *, dfm: bool, volume: float) -> dict:
        vdef = R.variant(v["id"])
        row = {"key": v["id"], "display_name": v["display_name"], "method": "mapped", "part_suffix": v["part_suffix"], "rule_id": v["rule_id"],
               "design_id": None, "number": None, "status": "MAPPED" if vdef else "RULE_REMOVED", "state": None, "error": None,
               "diverged": v.get("diverged"), "diverged_fields": v.get("diverged_fields") or [], "diverge_reason": v.get("diverge_reason"),
               "mass_g": None, "cg_mm": None, "cg_pct_mac": None, "part_count": None, "parts_per_aircraft": None, "process_families": {},
               "cost": None, "cost_error": None, "findings": None, "balance": None, "balance_error": None, "bom": None, "parts": None,
               "components": [], "summary": None, "variant_findings": []}
        if vdef is None:
            row["error"] = {"code": "VARIANT_RULE_REMOVED", "message": f"Variant '{v['id']}' is no longer in variants.yaml.",
                            "hint": "Restore the rule or create a new variant set."}
            return row
        A = (up.ingest or {}).get("assembly") or {}
        bodies = A.get("bodies") or []
        areas = {}
        parts = []
        for p in up.parts:
            try:
                idx = int(p.part_no.rsplit("-B", 1)[1]) - 1
                bd = bodies[idx]
                areas[p.part_no] = (float(bd.get("area_mm2") or 0.0), bd.get("kind") or "solid")
            except (IndexError, ValueError):
                pass
            parts.append({"part_no": p.part_no, "name": p.name, "role": p.part_class, "material_id": p.material_id,
                          "process_family": p.process_family, "volume_cm3": None if p.volume_m3 is None or not p.volume_trusted else p.volume_m3 * 1e6,
                          "centroid_mm": [c * 1000 for c in p.centroid_m] if p.centroid_m else None, "bbox_mm": p.bbox_mm})
        mats = {m.id: (m.density_kg_m3, m.mass_allowance_pct, m.rule_id) for m in rs.materials.materials}
        bom = assembly_map.map_parts(parts, areas, vdef, mats)
        mc = assembly_map.mass_cg(bom, (vs.shared_inputs or {}).get("point_masses") or [])
        fam: dict[str, int] = {}
        for b in bom:
            k = b["process_family"] or "unassigned"
            fam[k] = fam.get(k, 0) + 1
        vf = []
        if mc["incomplete"]:
            vf.append(finding("variant.mass.incomplete", "WARN", f"{len(mc['incomplete'])} bod(ies) have no mass estimate in '{v['id']}' (open "
                              f"surfaces without a thickness override, or no trusted volume): {', '.join(mc['incomplete'][:10])}"
                              + (" ..." if len(mc["incomplete"]) > 10 else "") + ". The variant mass is incomplete.", vdef, variant=v["id"],
                              fix="Add thickness_override_mm for that role in variants.yaml, or accept the volume on the assembly page."))
        unm = sorted({b["kind"] for b in bom if not b["mapped"]})
        if unm:
            vf.append(finding("variant.mapping", "WARN", f"Role(s) {', '.join(unm)} are not mapped in '{v['id']}'; those bodies keep their confirmed "
                              "material and process family.", vdef, variant=v["id"], fix="Add the roles to role_map in variants.yaml."))
        row.update(bom=bom, part_count=len(bom), parts_per_aircraft=len(bom), process_families=fam, mass_g=mc["mass_g"], cg_mm=mc["cg_mm"],
                   findings=counts(vf), variant_findings=vf,
                   balance={"no_mac_reason": "assembly variant sets have no wing MAC reference; CG in mm only"})
        if dfm:
            if rs.dfm is None:
                row["cost_error"] = "DFM_RULES_MISSING: no dfm_processes.yaml in the active rule set."
            else:
                from dronecad.app import production_service as ps
                from dronecad.app.pipeline import ensure_upload_files, upload_dir
                from dronecad.dfm import DfmError
                try:
                    ensure_upload_files(self.st.state_dir, up.id)
                    pin = ps.upload_parts(up, upload_dir(self.st.state_dir, up.id) / "model.glb", "auto", ps.draft_limits(rs),
                                          self.st.state_dir / "dfm_cache")
                    pin = [replace(p, purchased=True) if (next((b for b in bom if b["part_no"] == p.part_no), {}).get("process_family") == "purchased")
                           else p for p in pin]
                    row.update(self._cost(pin, {b["part_no"]: b["dfm_process"] for b in bom}, {b["part_no"]: b["material_id"] for b in bom}, rs, volume))
                except DfmError as e:
                    row["cost_error"] = f"{e.code}: {e.message} {e.hint}".strip()
                except Exception as e:  # noqa: BLE001
                    row["cost_error"] = (f"DFM_INTERNAL: the DFM measurement failed ({type(e).__name__}: {e}). Hint: this is a bug in the DFM "
                                         "module; the rest of the comparison is unaffected.")
        return row

    def comparison(self, s, vs, *, volume_per_month: float | None = None, dfm: bool = True) -> dict:
        from dronecad.app.db import Upload
        rs = self.rules.active
        R = var_rules(rs)
        up = s.get(Upload, vs.upload_id)
        vol = float(volume_per_month or R.comparison.default_volume_per_month_count)
        if not (0 < vol <= 10_000_000):
            raise VariantError("BAD_VOLUME", f"volume_per_month {volume_per_month!r} is not usable.", "Give a positive number up to 10,000,000.")
        fields = list(R.propagation.shared_inputs)
        assembly = vs.source_kind == "assembly"
        cur = {} if assembly else self.designs_of(s, vs)
        rows = []
        for v in vs.variants:
            if assembly:
                rows.append(self._assembly_row(s, vs, v, up, rs, R, dfm=dfm, volume=vol))
            else:
                rows.append(self._design_row(s, vs, v, cur.get(v["id"]), up, rs, R, dfm=dfm, volume=vol))
        ref = vs.reference_variant
        keys = [r["key"] for r in rows]
        findings: list[dict] = []
        if assembly:
            findings += interfaces.assembly_findings(keys, ref, R)
        else:
            snaps = [{"key": r["key"], "summary": r["summary"], "parts": r["parts"]} for r in rows if r["parts"] is not None]
            findings += interfaces.compare(snaps, ref, R, all_keys=keys)
            for r in rows:
                if r["parts"] is None:
                    findings.append(finding("variant.design", "WARN", f"'{r['key']}' has no READY design (status {r['status']}"
                                            + (f": {r['error'].get('code')} {r['error'].get('message')}" if r.get("error") else "")
                                            + "), so it is left out of the interface, hardware and balance comparison.", R.variant(r["key"]) or R.comparison,
                                            variant=r["key"], fix="Wait for generation, or fix the reported error and propagate again."))
        findings += cmpmod.hardware_findings(rows, R, ref, assembly)
        if not assembly:
            findings += prop.drift_findings(vs.shared_inputs or {}, fields, self._variant_infos(s, vs, cur, fields), R.propagation)
        for r in rows:
            findings += r.get("variant_findings") or []
        bp_in = []
        for r in rows:
            b = r.get("balance") or {}
            bat = next((p for p in b.get("point_masses") or [] if p["name"] == b.get("battery")), None)
            bp_in.append({"key": r["key"], "total_mass_g": r.get("mass_g"), "cg_x_mm": (r.get("cg_mm") or [None])[0],
                          "mac": b.get("mac"), "battery": bat})
        env = next(((r.get("balance") or {}).get("envelope") for r in rows if (r.get("balance") or {}).get("envelope")), None)
        if env is None and rs.balance is not None:
            env = {"forward_limit_pct_mac": rs.balance.cg_limits.forward_limit_pct_mac, "aft_limit_pct_mac": rs.balance.cg_limits.aft_limit_pct_mac,
                   "warn_margin_pct_mac": rs.balance.cg_limits.warn_margin_pct_mac}
        if env is not None:
            bplan = balance_plan.plan(bp_in, env, R.balance, ref)
            findings.append(bplan.pop("finding"))
        else:
            bplan = {"status": "NOT_RUN", "text": "No balance rules (balance.yaml) in the active rule set.", "rule_id": R.balance.rule_id, "per_variant": []}
        suffix = {r["key"]: r["part_suffix"] for r in rows}
        bom = cmpmod.combined_bom([r for r in rows if r.get("bom") is not None], suffix, R.comparison)
        deltas = cmpmod.delta_table(rows, ref, R.comparison)
        for r in rows:
            r.pop("parts", None)
            r.pop("summary", None)
            r.pop("variant_findings", None)
            r["bom_rows"] = len(r.pop("bom") or [])
        return {"id": vs.id, "name": vs.name, "project_id": vs.project_id, "upload_id": vs.upload_id, "source_kind": vs.source_kind,
                "source": {**(vs.source or {}), "upload_id": vs.upload_id, "label": (vs.source or {}).get("filename") or f"upload {vs.upload_id}",
                           "sha256": (vs.source or {}).get("sha256") or ""},
                "reference": ref, "version": vs.version, "created_by": vs.created_by, "created_at": vs.created_at.isoformat(),
                "ruleset_id": rs.ruleset_id, "set_ruleset_id": vs.ruleset_id, "placeholder_rules": "variants.yaml" in rs.placeholder_files,
                "disclaimer": DISCLAIMER, "volume_per_month": vol, "dfm": dfm, "variants": rows, "deltas": deltas, "findings": findings,
                "findings_summary": counts(findings), "battery_plan": bplan, "bom": bom, "shared_inputs": vs.shared_inputs,
                "shared_fields": fields, "propagation_record": vs.record or [], "history": {} if assembly else self.history_of(s, vs),
                "rules": {"comparison": R.comparison.model_dump(), "balance": R.balance.model_dump(), "propagation": R.propagation.model_dump()}}

    def package(self, cmp: dict) -> bytes:
        """Variant-set package: variant matrix (md, csv), combined BOM, findings, propagation record, comparison JSON. DRAFT."""
        files = {
            "README.txt": (f"Variant set {cmp['id']} - {cmp['name']} - DRAFT (not released)\n\n{DISCLAIMER}\n\nFiles:\n"
                           "  variant_matrix.md     variants side by side, deltas, battery position, interface checks, combined BOM, record\n"
                           "  variant_matrix.csv    one row per variant (mass, CG, parts, cost, findings, deltas)\n"
                           "  combined_bom.csv      every part with its variant part number, quantity per variant and 'used in variants'\n"
                           "  variant_findings.csv  interface identity (VAR-IFC-*), shared hardware (VAR-HW-*), sync and balance findings\n"
                           "  propagation_record.json  append-only record of create / propagate / diverge / rejoin events\n"
                           "  comparison.json       the full comparison as served by GET /api/variant-sets/{id}\n"),
            "variant_matrix.md": cmpmod.matrix_markdown(cmp),
            "variant_matrix.csv": cmpmod.matrix_csv(cmp),
            "combined_bom.csv": cmpmod.bom_csv(cmp),
            "variant_findings.csv": cmpmod.findings_csv(cmp["findings"]),
            "propagation_record.json": json.dumps(cmp["propagation_record"], indent=1, sort_keys=True),
            "comparison.json": json.dumps(cmp, indent=1, sort_keys=True, default=str),
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n in sorted(files):
                zi = zipfile.ZipInfo(n, date_time=(2020, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, files[n])
        return buf.getvalue()


def options_for_upload(up, rs) -> dict:
    """What the UI offers on an upload: variant methods with availability, the shared inputs and the rule ids."""
    R = var_rules(rs)
    out = []
    for v in R.variants:
        ok, why = availability(up, v)
        out.append({"id": v.id, "display_name": v.display_name, "method": v.design_method if not is_assembly(up) else "mapped",
                    "part_suffix": v.part_suffix, "rule_id": v.rule_id, "description": v.description, "available": ok, "reason": why,
                    "default": v.id == R.comparison.reference_variant})
    return {"upload_id": up.id, "source_kind": "assembly" if is_assembly(up) else "design", "status": up.status, "variants": out,
            "reference_variant": R.comparison.reference_variant, "shared_inputs": list(R.propagation.shared_inputs),
            "placeholder_rules": "variants.yaml" in rs.placeholder_files, "disclaimer": DISCLAIMER}


def set_summary(vs) -> dict:
    return {"id": vs.id, "name": vs.name, "upload_id": vs.upload_id, "project_id": vs.project_id, "source_kind": vs.source_kind,
            "reference": vs.reference_variant, "variants": [{"id": v["id"], "display_name": v["display_name"], "method": v["method"],
                                                            "part_suffix": v["part_suffix"], "diverged": v.get("diverged")} for v in vs.variants],
            "created_by": vs.created_by, "created_at": vs.created_at.isoformat(), "version": vs.version, "ruleset_id": vs.ruleset_id,
            "record_entries": len(vs.record or [])}
