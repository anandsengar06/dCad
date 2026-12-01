"""FastAPI routes for variant sets (installed by create_app via install_variants).

POST /api/uploads/{uid}/variants                     create a variant set (one design per variant, or mapped assembly bodies)
GET  /api/uploads/{uid}/variant-options              which variants this upload supports, shared inputs, rule ids
GET  /api/uploads/{uid}/variant-sets                 sets made from this upload
GET  /api/projects/{pid}/variant-sets                sets in this project
GET  /api/variant-sets/{sid}?volume_per_month=&dfm=&format=json|md|csv   comparison (md / csv = the variant matrix)
GET  /api/variant-sets/{sid}/bom.csv                 combined BOM with 'used in variants'
GET  /api/variant-sets/{sid}/package                 DRAFT zip: matrix, combined BOM, findings, propagation record
POST /api/variant-sets/{sid}/propagate               copy shared inputs to every variant (new versions), record it
POST /api/variant-sets/{sid}/variants/{vid}/diverge  keep a variant diverged (or rejoin) with a recorded reason
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import VariantError
from .db import VariantSet
from .service import VariantService, options_for_upload, set_summary


class VariantsIn(BaseModel):
    variants: list[str] = Field(description="variant ids from variants.yaml, e.g. ['foam_plastic', 'composite']")
    created_by: str = Field(min_length=1, max_length=100)
    name: str = Field("", max_length=200)
    reference_variant: Optional[str] = Field(None, description="variant the others are compared with (default: the rule's reference)")
    base_design_id: Optional[int] = Field(None, description="copy the shared inputs (components, control surfaces, quick-release, "
                                                            "retention, point masses) from this design of the same upload")
    shared_inputs: Optional[dict] = Field(None, description="explicit shared inputs instead of a base design")


class PropagateIn(BaseModel):
    source_variant: Optional[str] = Field(None, description="copy this variant's current shared inputs to the set and the other variants")
    changes: Optional[dict] = Field(None, description="explicit {field: value} for shared inputs")
    fields: Optional[list[str]] = Field(None, description="source_variant only: limit to these fields (default: every field that differs)")
    note: str = Field("", max_length=500)
    created_by: str = Field(min_length=1, max_length=100)


class DivergeIn(BaseModel):
    diverged: bool = True
    fields: list[str] = Field(default_factory=list, description="shared inputs this variant keeps its own values for ([] = all)")
    reason: str = Field("", max_length=500)
    updated_by: str = Field(min_length=1, max_length=100)


ROUTES = {
    ("POST", "/api/uploads/{uid}/variants"): "generate_design",
    ("POST", "/api/variant-sets/{sid}/propagate"): "generate_design",
    ("POST", "/api/variant-sets/{sid}/variants/{vid}/diverge"): "generate_design",
    ("GET", "/api/variant-sets/{sid}/package"): "export",
    ("GET", "/api/variant-sets/{sid}/bom.csv"): "export",
}


def install_variants(app, settings, sm, rules, runner) -> VariantService:
    from dronecad.app import access
    access.ROUTE_PERMISSIONS.update(ROUTES)
    if not any(p == "/api/variant-sets/" for _, p, _ in access.PREFIX_PERMISSIONS):
        access.PREFIX_PERMISSIONS.append(("*", "/api/variant-sets/", "generate_design"))
    engine = sm.kw["bind"]
    VariantSet.__table__.create(bind=engine, checkfirst=True)
    svc = VariantService(settings, sm, rules, runner)
    app.state.variants = svc
    r = APIRouter()

    def db():
        with sm() as s:
            yield s

    def http(e: VariantError):
        return HTTPException(e.status, e.detail())

    def upload_or_404(s, uid):
        from dronecad.app.db import Upload
        up = s.get(Upload, uid)
        if not up:
            raise HTTPException(404, f"upload {uid} not found")
        return up

    def set_or_404(s, sid) -> VariantSet:
        vs = s.get(VariantSet, sid)
        if not vs:
            raise HTTPException(404, f"VARIANT_SET_NOT_FOUND: variant set {sid} does not exist. List them with GET /api/uploads/{{id}}/variant-sets.")
        return vs

    @r.get("/api/uploads/{uid}/variant-options")
    def variant_options(uid: int, s=Depends(db)):
        try:
            return options_for_upload(upload_or_404(s, uid), rules.active)
        except VariantError as e:
            raise http(e)

    @r.post("/api/uploads/{uid}/variants", status_code=201)
    def create_variants(uid: int, body: VariantsIn, s=Depends(db)):
        """One design version per requested variant, generated with the existing generators from the SAME confirmed upload and the
        SAME shared inputs (copied from base_design_id or given explicitly). Assemblies: bodies mapped per variant, no generation."""
        up = upload_or_404(s, uid)
        try:
            vs, new = svc.create(s, up, body)
        except VariantError as e:
            s.rollback()
            raise http(e)
        return {**set_summary(vs), "designs": [{"variant": d.options["variant"]["variant_id"], "design_id": d.id, "number": d.number,
                                                "method": d.method} for d in new]}

    @r.get("/api/uploads/{uid}/variant-sets")
    def upload_sets(uid: int, s=Depends(db)):
        upload_or_404(s, uid)
        return [set_summary(v) for v in s.query(VariantSet).filter(VariantSet.upload_id == uid).order_by(VariantSet.id.desc())]

    @r.get("/api/projects/{pid}/variant-sets")
    def project_sets(pid: int, s=Depends(db)):
        return [set_summary(v) for v in s.query(VariantSet).filter(VariantSet.project_id == pid).order_by(VariantSet.id.desc())]

    def _cmp(s, sid, volume_per_month, dfm):
        s.expire_all()
        vs = set_or_404(s, sid)
        try:
            return svc.comparison(s, vs, volume_per_month=volume_per_month, dfm=dfm)
        except VariantError as e:
            raise http(e)

    @r.get("/api/variant-sets/{sid}")
    def get_set(sid: int, volume_per_month: Optional[float] = None, dfm: bool = True,
                format: Literal["json", "md", "csv"] = "json", s=Depends(db)):
        """Side-by-side comparison: mass, CG % MAC, parts, BOM, process families, DFM cost range at the volume, findings,
        interface identity (VAR-IFC-*), shared hardware, sync / divergence, one battery position, deltas vs the reference."""
        from .compare import matrix_csv, matrix_markdown
        c = _cmp(s, sid, volume_per_month, dfm)
        if format == "md":
            return Response(matrix_markdown(c), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="variant_matrix-set-{sid}.md"'})
        if format == "csv":
            return Response(matrix_csv(c), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="variant_matrix-set-{sid}.csv"'})
        return c

    @r.get("/api/variant-sets/{sid}/bom.csv")
    def get_bom(sid: int, s=Depends(db)):
        from .compare import bom_csv
        c = _cmp(s, sid, None, False)
        return Response(bom_csv(c), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="combined_bom-set-{sid}.csv"'})

    @r.get("/api/variant-sets/{sid}/package")
    def get_package(sid: int, volume_per_month: Optional[float] = None, dfm: bool = True, s=Depends(db)):
        c = _cmp(s, sid, volume_per_month, dfm)
        return Response(svc.package(c), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="variant-set-{sid}-DRAFT.zip"'})

    @r.post("/api/variant-sets/{sid}/propagate", status_code=201)
    def propagate(sid: int, body: PropagateIn, s=Depends(db)):
        """Copy shared inputs to every variant: new design versions (point masses: stored on the current version), diverged and frozen
        variants skipped with the reason; appended to the propagation record."""
        vs = set_or_404(s, sid)
        try:
            entry = svc.propagate(s, vs, body)
        except VariantError as e:
            s.rollback()
            raise http(e)
        return {"entry": entry, "set": set_summary(set_or_404(s, sid))}

    @r.post("/api/variant-sets/{sid}/variants/{vid}/diverge")
    def diverge(sid: int, vid: str, body: DivergeIn, s=Depends(db)):
        vs = set_or_404(s, sid)
        try:
            entry = svc.diverge(s, vs, vid, body)
        except VariantError as e:
            s.rollback()
            raise http(e)
        return {"entry": entry, "set": set_summary(set_or_404(s, sid))}

    app.include_router(r)
    return svc
