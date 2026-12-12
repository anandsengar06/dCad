"""Supplier directory (per workspace = this database), the BOM with sourcing columns, directory import / export and the package and
production-plan hooks. Pure logic is in dronecad.sourcing; this module holds the tables, the routes and the glue. Never changes geometry
and never invents a supplier, part number, price or lead time.

Routes (installed by install_sourcing):
  GET  /api/sourcing/summary                       rules available?, counts, policy
  GET  /api/sourcing/catalogue                     known bought-in items (components, connectors, fasteners, materials) + record counts
  GET/POST /api/sourcing/suppliers   PUT/DELETE /api/sourcing/suppliers/{id}
  GET/POST /api/sourcing/records     PUT/DELETE /api/sourcing/records/{id}     PUT /api/sourcing/items/order
  GET  /api/sourcing/export?format=csv|xlsx        POST /api/sourcing/import (multipart: file, mode, dry_run)
  GET  /api/designs/{did}/bom?format=json|csv|xlsx&volume_per_month=
Tables: sourcing_suppliers, sourcing_records (new tables, created by create_all; no ALTER needed). Writes are audited by the access layer
(who, when); each row also stores created_by / updated_by."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Literal, Optional

from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.rules.cr_common import CrRuleError, require_sourcing
from dronecad.sourcing import SourcingError, bom_items, bom_view, catalogue, normalize_item_key
from dronecad.sourcing.core import CURRENCY, DISCLAIMER, SOURCING_COLUMNS, bom_item_key, purchased_cost
from dronecad.sourcing.directory_io import COLUMNS, directory_csv, directory_xlsx, parse_table, read_csv, read_xlsx

from .db import Base, Upload, now

BOM_CSV_COLUMNS = ("part_no", "name", "qty", "kind", "make_buy", "item_key", *SOURCING_COLUMNS)
MAX_IMPORT_BYTES = 5_000_000


class SourcingSupplier(Base):
    __tablename__ = "sourcing_suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    name_key: Mapped[str] = mapped_column(String(120), unique=True, index=True)          # lower-case name: one supplier per name
    contact_note: Mapped[str] = mapped_column(String(1000), default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SourcingRecord(Base):
    """One way to buy one bought-in item. Several records per item_key, ordered by position (1 = first choice)."""
    __tablename__ = "sourcing_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_key: Mapped[str] = mapped_column(String(140), index=True)                      # component:CMP-.. | connector:CON-.. | fastener:<id> | material:<id> | free:<text>
    supplier_id: Mapped[int] = mapped_column(ForeignKey("sourcing_suppliers.id"), index=True)
    supplier_pn: Mapped[str] = mapped_column(String(80), default="")
    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)               # text code, never converted
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preferred: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(10), default="pending")                   # approved | pending | blocked
    position: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    contact_note: str = Field("", max_length=1000)
    updated_by: str = Field(min_length=1, max_length=100)


class RecordIn(BaseModel):
    item_key: str = Field(min_length=3, max_length=140)
    supplier_id: int
    supplier_pn: str = Field("", max_length=80)
    unit_price: Optional[float] = Field(None, ge=0, le=1_000_000_000)
    currency: Optional[str] = Field(None, max_length=3)
    lead_time_days: Optional[int] = Field(None, ge=0, le=3650)
    moq: Optional[int] = Field(None, ge=1, le=100_000_000)
    preferred: bool = False
    status: Optional[Literal["approved", "pending", "blocked"]] = Field(None, description="None = the directory rule's default_status")
    note: str = Field("", max_length=500)
    updated_by: str = Field(min_length=1, max_length=100)


class OrderIn(BaseModel):
    item_key: str
    record_ids: list[int]
    updated_by: str = Field(min_length=1, max_length=100)


def http(e: SourcingError | CrRuleError) -> HTTPException:
    return HTTPException(e.status, detail={"code": e.code, "message": e.message, "hint": e.hint})


def _err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "hint": hint})


def rec_dict(r: SourcingRecord, sup: SourcingSupplier | None) -> dict:
    return {"id": r.id, "item_key": r.item_key, "supplier_id": r.supplier_id, "supplier": sup.name if sup else "", "supplier_pn": r.supplier_pn,
            "unit_price": r.unit_price, "currency": r.currency, "lead_time_days": r.lead_time_days, "moq": r.moq, "preferred": bool(r.preferred),
            "status": r.status, "position": r.position, "note": r.note, "updated_by": r.updated_by, "updated_at": r.updated_at.isoformat()}


def sup_dict(x: SourcingSupplier, n_records: int = 0) -> dict:
    return {"id": x.id, "name": x.name, "contact_note": x.contact_note, "records": n_records, "updated_by": x.updated_by, "updated_at": x.updated_at.isoformat()}


def all_records(s) -> list[dict]:
    sups = {x.id: x for x in s.query(SourcingSupplier)}
    return [rec_dict(r, sups.get(r.supplier_id)) for r in s.query(SourcingRecord).order_by(SourcingRecord.item_key, SourcingRecord.position, SourcingRecord.id)]


def by_item(recs: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in recs:
        out.setdefault(r["item_key"], []).append(r)
    return out


def _renumber(s, key: str) -> None:
    for i, r in enumerate(s.query(SourcingRecord).filter(SourcingRecord.item_key == key).order_by(SourcingRecord.position, SourcingRecord.id), 1):
        r.position = i


def design_part_dicts(d, rs=None, upload=None) -> list[dict]:
    """The design's parts for ONE aircraft. With the rule set: a handed mirrored part (WI-HAND-001, generate/handed.py) is two rows,
    the starboard part and its port part (own part number, mirror image), and an identical mirrored part is one row with qty x 2.
    Without it (rs None): the stored parts with their stored qty (one modelled panel), as before."""
    from dronecad.generate.handed import aircraft_rows, port_map, port_name, rule_of
    from dronecad.generate.naming import describe
    from .balance_service import mirrored_fn
    if rs is not None:
        rows = aircraft_rows(d.parts, mirrored_fn(d.summary, upload.parts[0].part_no if upload is not None and upload.parts else None), rule_of(rs))
    else:
        rows = [{"part_no": p.part_no, "model_part_no": p.part_no, "side": None, "qty": int(p.qty or 1), "hand": None, "mirror_of": None,
                 "port_part_no": None, "rule_id": None} for p in d.parts]
    by_no = {p.part_no: p for p in d.parts}
    proxies = [SimpleNamespace(part_no=r["part_no"], kind=by_no[r["model_part_no"]].kind, name=by_no[r["model_part_no"]].name) for r in rows]
    try:
        nm = describe(proxies, port_map(rows))
    except Exception:  # noqa: BLE001 - nomenclature labels are cosmetic here; the part number is always present
        nm = {}
    out = []
    for r in rows:
        p = by_no[r["model_part_no"]]
        n = nm.get(r["part_no"])
        port = r["side"] == "port"
        out.append({"part_no": r["part_no"], "name": port_name(p.name) if port else p.name, "kind": p.kind, "standard": bool(p.standard), "process": p.process,
                    "material_id": p.material_id, "qty": r["qty"], "features": p.features or [], "mass_g": None if p.mass_kg is None else round(p.mass_kg * 1000, 2),
                    "label": n.label if n else p.name, "item": n.item if n else "", "side": r["side"], "mirror_of": r["mirror_of"],
                    "hand": r["hand"], "hand_rule_id": r["rule_id"]})
    return out


def bom_csv(view: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(BOM_CSV_COLUMNS)
    for r in view["rows"]:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in BOM_CSV_COLUMNS])
    return buf.getvalue()


def bom_xlsx_bytes(view: dict, title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "BOM"
    ws.append(list(BOM_CSV_COLUMNS))
    for r in view["rows"]:
        ws.append(["" if r.get(c) is None else r.get(c) for c in BOM_CSV_COLUMNS])
    _sourcing_sheet(wb, view)
    for sh in wb.worksheets:
        for c in sh[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937")
        sh.freeze_panes = "A2"
    wb.properties.title = title
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _sourcing_sheet(wb, view: dict) -> None:
    """Findings (rule id + message) and the recorded-price cost on one sheet; used by both the API workbook and the package workbook."""
    sh = wb.create_sheet("Sourcing")
    sh.append(["status", "check", "rule_id", "item_key", "part_nos", "message", "suggested_fix"])
    for f in view["findings"]:
        sh.append([f["status"], f["check"], f["rule_id"], f["item_key"], " ".join(f["part_nos"]), f["message"], f["suggested_fix"]])
    for n in view["notes"]:
        sh.append(["NOTE", "", "", "", "", n, ""])
    pc = view.get("purchased_cost")
    if pc:
        sh.append([])
        sh.append(["PURCHASED COST", "", pc["rule_id"], "", "", pc["note"], ""])
        for cur, v in pc["by_currency"].items():
            sh.append(["", "recorded prices only", "", "", "", f"{v:g} {cur}", ""])
        for u in pc["unpriced"]:
            sh.append(["", pc["unpriced_label"], "", u["item_key"], "", f"{u['name']} x{u['qty']}", ""])
    for col, w in zip("ABCDEFG", (10, 22, 14, 34, 24, 90, 70)):
        sh.column_dimensions[col].width = w


def findings_csv(view: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["status", "check", "rule_id", "rule_version", "item_key", "part_nos", "message", "suggested_fix"])
    for f in view["findings"]:
        w.writerow([f["status"], f["check"], f["rule_id"], f["rule_version"], f["item_key"], " ".join(f["part_nos"]), f["message"], f["suggested_fix"]])
    for n in view["notes"]:
        w.writerow(["NOTE", "", "", "", "", "", n, ""])
    return buf.getvalue()


def install_sourcing(app, st, sm, rules) -> None:
    from .access import current
    from .db import Design, ProductionAssumption

    def db():
        with sm() as s:
            yield s

    def need_rules():
        try:
            return require_sourcing(rules.active)
        except CrRuleError as e:
            raise http(e)

    def who(request: Request, given: Optional[str]) -> str:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username
        if given and given.strip():
            return given.strip()[:100]
        raise _err(422, "ACTOR_MISSING", "Say who makes this change.", "Pass updated_by (the signed-in user is used automatically when authentication is on).")

    # ------------------------------------------------------------ summary / catalogue
    @app.get("/api/sourcing/summary")
    def summary(s=Depends(db)):
        rs = rules.active
        n_rec, n_sup = s.query(SourcingRecord).count(), s.query(SourcingSupplier).count()
        out = {"disclaimer": DISCLAIMER, "available": rs.sourcing is not None, "suppliers": n_sup, "records": n_rec,
               "items": len({k for (k,) in s.query(SourcingRecord.item_key).distinct()}), "active": n_rec > 0, "ruleset_id": rs.ruleset_id,
               "columns": list(COLUMNS), "error": None, "policy": None}
        if rs.sourcing is None:
            try:
                require_sourcing(rs)
            except CrRuleError as e:
                out["error"] = e.to_dict()
        else:
            f = rs.sourcing
            out["policy"] = {"default_status": f.directory.default_status, "max_records_per_item": f.directory.max_records_per_item_count,
                             "require_currency_with_price": f.directory.require_currency_with_price, "lead_time_warn_days": f.lead_time.lead_time_warn_days,
                             "single_source": f.single_source.enabled, "moq_ratio": f.moq.moq_to_monthly_need_ratio, "unpriced_label": f.pricing.unpriced_label,
                             "placeholder": "sourcing.yaml" in rs.placeholder_files, "rule_ids": [f.directory.rule_id, f.no_supplier.rule_id, f.single_source.rule_id,
                                                                                                  f.lead_time.rule_id, f.approval.rule_id, f.moq.rule_id, f.pricing.rule_id]}
        return out

    @app.get("/api/sourcing/catalogue")
    def cat(s=Depends(db)):
        need_rules()
        counts = {k: len(v) for k, v in by_item(all_records(s)).items()}
        items = [{**it, "records": counts.pop(it["key"], 0)} for it in catalogue(rules.active)]
        free = [{"key": k, "kind": "free", "ident": k.split(":", 1)[1], "label": k.split(":", 1)[1], "rule_id": None, "records": n} for k, n in sorted(counts.items())]
        return {"items": items + free}

    # ------------------------------------------------------------ suppliers
    def supplier_or_404(s, sid: int) -> SourcingSupplier:
        x = s.get(SourcingSupplier, sid)
        if x is None:
            raise _err(404, "SUPPLIER_NOT_FOUND", f"Supplier {sid} is not in the directory.", "Reload the Sourcing page.")
        return x

    @app.get("/api/sourcing/suppliers")
    def suppliers(s=Depends(db)):
        n = {}
        for r in s.query(SourcingRecord.supplier_id):
            n[r[0]] = n.get(r[0], 0) + 1
        return [sup_dict(x, n.get(x.id, 0)) for x in s.query(SourcingSupplier).order_by(SourcingSupplier.name_key)]

    @app.post("/api/sourcing/suppliers", status_code=201)
    def add_supplier(body: SupplierIn, request: Request, s=Depends(db)):
        need_rules()
        name, by = " ".join(body.name.split()), who(request, body.updated_by)
        if s.query(SourcingSupplier).filter(SourcingSupplier.name_key == name.lower()).first():
            raise _err(409, "SUPPLIER_EXISTS", f"A supplier named '{name}' is already in the directory.", "Use the existing supplier or give this one a different name.")
        x = SourcingSupplier(name=name, name_key=name.lower(), contact_note=body.contact_note.strip(), created_by=by, updated_by=by)
        s.add(x)
        s.commit()
        return sup_dict(x)

    @app.put("/api/sourcing/suppliers/{sid}")
    def edit_supplier(sid: int, body: SupplierIn, request: Request, s=Depends(db)):
        need_rules()
        x, name, by = supplier_or_404(s, sid), " ".join(body.name.split()), who(request, body.updated_by)
        other = s.query(SourcingSupplier).filter(SourcingSupplier.name_key == name.lower(), SourcingSupplier.id != sid).first()
        if other:
            raise _err(409, "SUPPLIER_EXISTS", f"A supplier named '{name}' is already in the directory.", "Merge by moving its records to the existing supplier first.")
        x.name, x.name_key, x.contact_note, x.updated_by, x.updated_at = name, name.lower(), body.contact_note.strip(), by, now()
        s.commit()
        return sup_dict(x, s.query(SourcingRecord).filter(SourcingRecord.supplier_id == sid).count())

    @app.delete("/api/sourcing/suppliers/{sid}")
    def del_supplier(sid: int, request: Request, updated_by: Optional[str] = None, s=Depends(db)):
        need_rules()
        x = supplier_or_404(s, sid)
        who(request, updated_by)
        n = s.query(SourcingRecord).filter(SourcingRecord.supplier_id == sid).count()
        if n:
            raise _err(409, "SUPPLIER_IN_USE", f"Supplier '{x.name}' still has {n} sourcing record(s).", "Delete or move those records first.")
        s.delete(x)
        s.commit()
        return {"deleted": sid}

    # ------------------------------------------------------------ records
    def record_or_404(s, rid: int) -> SourcingRecord:
        r = s.get(SourcingRecord, rid)
        if r is None:
            raise _err(404, "RECORD_NOT_FOUND", f"Sourcing record {rid} does not exist.", "Reload the Sourcing page.")
        return r

    def apply_fields(s, r: SourcingRecord, body: RecordIn, by: str, creating: bool) -> None:
        f = need_rules()
        try:
            key = normalize_item_key(rules.active, body.item_key)
        except SourcingError as e:
            raise http(e)
        sup = supplier_or_404(s, body.supplier_id)
        cur = body.currency.strip().upper() if body.currency and body.currency.strip() else None
        if cur and not CURRENCY.match(cur):
            raise _err(422, "CURRENCY_INVALID", f"currency '{body.currency}' is not a three-letter code.", "Use a code such as EUR, USD or GBP; amounts are never converted.")
        if body.unit_price is not None and not cur and f.directory.require_currency_with_price:
            raise _err(422, "PRICE_NEEDS_CURRENCY", "A unit price needs a currency code.", f"Enter the currency (rule {f.directory.rule_id}).")
        pn = body.supplier_pn.strip()
        same = [x for x in s.query(SourcingRecord).filter(SourcingRecord.item_key == key, SourcingRecord.supplier_id == sup.id) if x.id != r.id and x.supplier_pn.lower() == pn.lower()]
        if same:
            raise _err(409, "DUPLICATE_RECORD", f"'{key}' already has a record for {sup.name} with part number '{pn}'.", "Edit that record instead.")
        n_item = s.query(SourcingRecord).filter(SourcingRecord.item_key == key, SourcingRecord.id != r.id).count()
        if n_item + 1 > f.directory.max_records_per_item_count:
            raise _err(409, "TOO_MANY_RECORDS", f"'{key}' would have {n_item + 1} records; the limit is {f.directory.max_records_per_item_count} ({f.directory.rule_id}).",
                       "Remove an old alternate first.")
        old_key = r.item_key if not creating else None
        r.item_key, r.supplier_id, r.supplier_pn, r.unit_price, r.currency = key, sup.id, pn, body.unit_price, cur
        r.lead_time_days, r.moq, r.note = body.lead_time_days, body.moq, body.note.strip()
        r.status = body.status or (r.status if not creating else f.directory.default_status)
        r.preferred = body.preferred
        r.updated_by, r.updated_at = by, now()
        if creating:
            r.created_by, r.position = by, n_item + 1
            s.add(r)
        s.flush()
        if body.preferred:
            for x in s.query(SourcingRecord).filter(SourcingRecord.item_key == key, SourcingRecord.id != r.id, SourcingRecord.preferred.is_(True)):
                x.preferred = False
        if old_key and old_key != key:
            r.position = n_item + 1
            _renumber(s, old_key)

    @app.get("/api/sourcing/records")
    def records(item_key: Optional[str] = None, s=Depends(db)):
        recs = all_records(s)
        if item_key:
            recs = [r for r in recs if r["item_key"] == item_key]
        return recs

    @app.post("/api/sourcing/records", status_code=201)
    def add_record(body: RecordIn, request: Request, s=Depends(db)):
        r = SourcingRecord()
        apply_fields(s, r, body, who(request, body.updated_by), True)
        s.commit()
        return rec_dict(r, s.get(SourcingSupplier, r.supplier_id))

    @app.put("/api/sourcing/records/{rid}")
    def edit_record(rid: int, body: RecordIn, request: Request, s=Depends(db)):
        r = record_or_404(s, rid)
        apply_fields(s, r, body, who(request, body.updated_by), False)
        s.commit()
        return rec_dict(r, s.get(SourcingSupplier, r.supplier_id))

    @app.delete("/api/sourcing/records/{rid}")
    def del_record(rid: int, request: Request, updated_by: Optional[str] = None, s=Depends(db)):
        need_rules()
        r = record_or_404(s, rid)
        who(request, updated_by)
        key = r.item_key
        s.delete(r)
        s.flush()
        _renumber(s, key)
        s.commit()
        return {"deleted": rid}

    @app.put("/api/sourcing/items/order")
    def reorder(body: OrderIn, request: Request, s=Depends(db)):
        need_rules()
        who(request, body.updated_by)
        have = {r.id: r for r in s.query(SourcingRecord).filter(SourcingRecord.item_key == body.item_key)}
        if sorted(body.record_ids) != sorted(have) or len(set(body.record_ids)) != len(body.record_ids):
            raise _err(422, "ORDER_MISMATCH", f"record_ids must list every record of '{body.item_key}' exactly once (has {sorted(have)}).", "Reload the item and try again.")
        for i, rid in enumerate(body.record_ids, 1):
            have[rid].position = i
        s.commit()
        return [r for r in all_records(s) if r["item_key"] == body.item_key]

    # ------------------------------------------------------------ export / import
    def contacts_of(s) -> dict[str, str]:
        return {x.name: x.contact_note for x in s.query(SourcingSupplier)}

    @app.get("/api/sourcing/export")
    def export(format: Literal["csv", "xlsx"] = "csv", s=Depends(db)):
        """The whole directory (or an empty template with the header row). The same file imports back."""
        need_rules()
        recs = all_records(s)
        if format == "csv":
            return Response(directory_csv(recs, contacts_of(s)), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="sourcing-directory.csv"'})
        sups = [{"name": x.name, "contact_note": x.contact_note} for x in s.query(SourcingSupplier)]
        return Response(directory_xlsx(recs, sups), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="sourcing-directory.xlsx"'})

    @app.post("/api/sourcing/import")
    async def import_directory(request: Request, file: UploadFile = File(...), mode: Literal["merge", "replace_all"] = Form("merge"),
                               dry_run: bool = Form(False), updated_by: str = Form(""), s=Depends(db)):
        """Import a CSV or XLSX directory. All-or-nothing: any invalid row means nothing is changed (422 with every problem: row, column,
        code, message, hint). merge = update records with the same item + supplier + part number and add the rest; replace_all = delete every
        record first (suppliers stay). dry_run = validate and count, change nothing."""
        f = need_rules()
        by = who(request, updated_by)
        data = await file.read()
        if len(data) > MAX_IMPORT_BYTES:
            raise _err(413, "FILE_TOO_LARGE", f"The file is {len(data)} bytes; the limit is {MAX_IMPORT_BYTES}.", "Split the directory into several files.")
        name = (file.filename or "").lower()
        sup_rows: list = []
        try:
            if name.endswith(".xlsx"):
                rows, sup_rows = read_xlsx(data)
            elif name.endswith(".csv") or name.endswith(".txt"):
                rows = read_csv(data)
            else:
                raise SourcingError("FILE_TYPE_UNSUPPORTED", f"'{file.filename}' is not a .csv or .xlsx file.", "Export the directory from this page and edit that file.")
        except SourcingError as e:
            raise http(e)
        res = parse_table(rows, rules.active, f)
        errs = res["errors"]
        sup_contacts = dict(res["suppliers"])
        for j, sr in enumerate(sup_rows[1:], start=2):                 # Suppliers sheet: name, contact_note
            nm = " ".join(str(sr[0]).split()) if sr and sr[0] is not None else ""
            if nm:
                if len(nm) > 120:
                    errs.append({"row": j, "column": "supplier", "code": "SUPPLIER_TOO_LONG", "message": f"supplier name is {len(nm)} characters; the limit is 120.", "hint": "Shorten it.", "sheet": "Suppliers"})
                else:
                    sup_contacts.setdefault(nm.lower(), " ".join(str(sr[1]).split())[:1000] if len(sr) > 1 and sr[1] is not None else "")
        if errs:
            raise HTTPException(422, detail={"code": "SOURCING_IMPORT_INVALID", "message": f"{len(errs)} problem(s) in '{file.filename}'; nothing was imported.",
                                             "hint": "Fix the listed rows and import again (all-or-nothing).", "errors": errs})
        stats = apply_import(s, res["records"], sup_contacts, f, mode, by)
        if dry_run or stats.get("errors"):
            s.rollback()
        if stats.get("errors"):
            raise HTTPException(422, detail={"code": "SOURCING_IMPORT_INVALID", "message": f"{len(stats['errors'])} problem(s) after merging with the directory; nothing was imported.",
                                             "hint": "Fix the listed rows and import again.", "errors": stats["errors"]})
        if not dry_run:
            s.commit()
        return {"dry_run": dry_run, "mode": mode, "file": file.filename, "rows_read": res["rows_read"], **{k: v for k, v in stats.items() if k != "errors"}}

    def apply_import(s, parsed: list[dict], contacts: dict[str, str], f, mode: str, by: str) -> dict:
        created_s = updated_s = created_r = updated_r = 0
        sups = {x.name_key: x for x in s.query(SourcingSupplier)}
        names: dict[str, str] = {}
        for rec in parsed:
            names.setdefault(rec["supplier"].lower(), rec["supplier"])
        for k, c in contacts.items():
            names.setdefault(k, k)
        for k in sorted(names):
            x = sups.get(k)
            c = contacts.get(k, "")
            if x is None:
                x = SourcingSupplier(name=names[k], name_key=k, contact_note=c, created_by=by, updated_by=by)
                s.add(x)
                sups[k] = x
                created_s += 1
            elif c and c != x.contact_note:
                x.contact_note, x.updated_by, x.updated_at = c, by, now()
                updated_s += 1
        s.flush()
        if mode == "replace_all":
            s.query(SourcingRecord).delete()
            s.flush()
        existing: dict[tuple, SourcingRecord] = {}
        for r in s.query(SourcingRecord):
            existing[(r.item_key, r.supplier_id, r.supplier_pn.lower())] = r
        errors: list[dict] = []
        order: dict[str, list[tuple]] = {}
        pref_set: set[str] = set()
        for rec in parsed:
            sup = sups[rec["supplier"].lower()]
            k = (rec["item_key"], sup.id, rec["supplier_pn"].lower())
            r = existing.get(k)
            if r is None:
                r = SourcingRecord(item_key=rec["item_key"], supplier_id=sup.id, supplier_pn=rec["supplier_pn"], created_by=by, position=10_000 + rec["row"])
                s.add(r)
                existing[k] = r
                created_r += 1
            else:
                updated_r += 1
            r.unit_price, r.currency, r.lead_time_days, r.moq = rec["unit_price"], rec["currency"], rec["lead_time_days"], rec["moq"]
            r.preferred, r.status, r.note, r.updated_by, r.updated_at = rec["preferred"], rec["status"], rec["note"], by, now()
            if rec["rank"] is not None:
                r.position = rec["rank"]
            if rec["preferred"]:
                pref_set.add(rec["item_key"])
            order.setdefault(rec["item_key"], []).append((rec["row"], r))
        s.flush()
        for key in sorted(order):
            allr = sorted(s.query(SourcingRecord).filter(SourcingRecord.item_key == key), key=lambda r: (r.position, r.id))
            if len(allr) > f.directory.max_records_per_item_count:
                last = max(row for row, _ in order[key])
                errors.append({"row": last, "column": "item_key", "code": "TOO_MANY_RECORDS", "hint": "Remove alternates in the file or the directory.",
                               "message": f"'{key}' would have {len(allr)} records; the limit is {f.directory.max_records_per_item_count} ({f.directory.rule_id})."})
            for i, r in enumerate(allr, 1):
                r.position = i
                if key in pref_set and r.preferred and not any(r is x for _, x in order[key] if x.preferred):
                    r.preferred = False                                   # a preferred record in the file replaces an older preferred one
        return {"suppliers_created": created_s, "suppliers_updated": updated_s, "records_created": created_r, "records_updated": updated_r, "errors": errors}

    # ------------------------------------------------------------ BOM with sourcing columns
    def design_or_404(s, did: int):
        d = s.get(Design, did)
        if d is None:
            raise HTTPException(404, f"design {did} not found")
        if d.status != "READY":
            raise _err(409, "BOM_NOT_READY", f"Design {did} is {d.status}; the BOM needs the generated parts.", "Wait for READY or regenerate the design.")
        return d

    def planned_volume(s, d, override: Optional[float]) -> tuple[Optional[float], str]:
        if override:
            return override, "query"
        a = (s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == "design", ProductionAssumption.target_id == d.id)
             .order_by(ProductionAssumption.id.desc()).first())
        if a is not None and a.data.get("volume_per_month"):
            return float(a.data["volume_per_month"]), f"stored production assumption set by {a.created_by}"
        return None, ""

    def compute_bom(s, d, volume: Optional[float]) -> dict:
        rs = rules.active
        parts = design_part_dicts(d, rs, s.get(Upload, d.upload_id))
        vpm, src = planned_volume(s, d, volume)
        recs = all_records(s)
        if rs.sourcing is None:
            try:
                require_sourcing(rs)
            except CrRuleError as e:
                return {"design_id": d.id, "available": False, "active": False, "error": e.to_dict(), "disclaimer": DISCLAIMER,
                        "rows": [_plain(p) for p in parts], "findings": [], "notes": [], "items": [], "volume_per_month": vpm, "volume_source": src}
        if not recs:                                    # empty directory: no columns filled, no findings, nothing about sourcing changes
            return {"design_id": d.id, "available": True, "active": False, "error": None, "disclaimer": DISCLAIMER, "rows": [_plain(p) for p in parts],
                    "findings": [], "notes": ["The supplier directory is empty: sourcing columns are blank and sourcing findings are not evaluated."],
                    "items": [], "volume_per_month": vpm, "volume_source": src}
        v = bom_view(parts, by_item(recs), rs.sourcing, vpm, src)
        extra = {p["part_no"]: p for p in parts}
        for r in v["rows"]:
            e = extra[r["part_no"]]
            r.update({"label": e["label"], "item": e["item"], "material": e["material_id"], "process": e["process"], "mass_g_each": e["mass_g"],
                      "side": e["side"], "mirror_of": e["mirror_of"], "hand_rule_id": e["hand_rule_id"]})
        return {"design_id": d.id, "available": True, "active": True, "error": None, "ruleset_id": rs.ruleset_id,
                "placeholder_rules": "sourcing.yaml" in rs.placeholder_files, **v}

    def _plain(p: dict) -> dict:
        k = bom_item_key(p)
        return {"part_no": p["part_no"], "name": p["name"], "label": p["label"], "item": p["item"], "qty": p["qty"], "kind": p["kind"], "make_buy": "Buy" if k else "Make",
                "item_key": k[0] if k else "", "material": p["material_id"], "process": p["process"], "mass_g_each": p["mass_g"],
                "side": p["side"], "mirror_of": p["mirror_of"], "hand_rule_id": p["hand_rule_id"],
                **{c: ("" if c in ("supplier", "supplier_pn", "currency", "sourcing_status") else None) for c in SOURCING_COLUMNS}}

    @app.get("/api/designs/{did}/bom")
    def design_bom(did: int, format: Literal["json", "csv", "xlsx"] = "json", volume_per_month: Optional[float] = None, s=Depends(db)):
        """The design's BOM with supplier, supplier P/N, price, lead time, MOQ and alternates count from the directory, plus the sourcing findings
        (each with its rule id) and the purchased-parts cost from recorded prices only. csv / xlsx are downloads of the same rows."""
        s.expire_all()
        d = design_or_404(s, did)
        v = compute_bom(s, d, volume_per_month)
        from dronecad.demo.guard import is_demo_design
        if is_demo_design(s, d):
            v = {**v, "demo": True, "demo_notice": "DEMO - sample data, NOT a production file."}
        if format == "json":
            return v
        if v.get("error"):
            raise _err(409, v["error"]["code"], v["error"]["message"], v["error"]["hint"])
        from dronecad.demo.guard import demo_csv, is_demo_design
        if is_demo_design(s, d):
            v = {**v, "demo": True}
        if format == "csv":
            return Response(demo_csv(bom_csv(v)) if v.get("demo") else bom_csv(v), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="bom-design-{did}.csv"'})
        return Response(bom_xlsx_bytes(v, f"BOM design {did}"), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="bom-design-{did}.xlsx"'})

    # ------------------------------------------------------------ hooks
    def package_hook(s, d, pkg: Path) -> None:
        """Called by the design export. With sourcing in use the package BOM (bom.csv / bom.xlsx) gets the sourcing columns and a Sourcing
        sheet, and sourcing_findings.csv is written. With an empty directory the original BOM files are restored byte for byte (a copy of
        the original is kept next to the package in bom_original/), so a workspace without sourcing data exports exactly as before."""
        keep = pkg.parent / "bom_original"
        try:
            v = compute_bom(s, d, None)
            use = v.get("active") and not v.get("error")
            mf0 = pkg / "manifest.json"
            recorded = (json.loads(mf0.read_text(encoding="utf-8")).get("files") or {}) if mf0.exists() else {}
            for fn in ("bom.csv", "bom.xlsx"):
                f = pkg / fn
                if f.exists() and not (keep / fn).exists():
                    if fn in recorded and hashlib.sha256(f.read_bytes()).hexdigest() != recorded[fn]:
                        return          # edited since the package was written: never adopt it as 'the original' or re-hash it into the manifest; the release integrity check then refuses it (PACKAGE_INTEGRITY_FAILED)
                    keep.mkdir(exist_ok=True)
                    shutil.copy2(f, keep / fn)
            hashes: dict[str, Optional[str]] = {}
            if use:
                if (keep / "bom.csv").exists():
                    (pkg / "bom.csv").write_text(_extend_csv((keep / "bom.csv").read_text(encoding="utf-8"), v, "csv"), newline="", encoding="utf-8")
                if (keep / "bom.xlsx").exists():
                    (pkg / "bom.xlsx").write_bytes(_extend_xlsx((keep / "bom.xlsx").read_bytes(), v))
                (pkg / "sourcing_findings.csv").write_text(findings_csv(v), newline="", encoding="utf-8")
            else:
                for fn in ("bom.csv", "bom.xlsx"):
                    if (keep / fn).exists():
                        shutil.copy2(keep / fn, pkg / fn)
                (pkg / "sourcing_findings.csv").unlink(missing_ok=True)
                if v.get("error") and s.query(SourcingRecord).count():
                    (pkg / "sourcing_findings.csv").write_text(f"NOT COMPUTED,{v['error']['code']},{v['error']['message']} {v['error']['hint']}\n", encoding="utf-8")
            for fn in ("bom.csv", "bom.xlsx", "sourcing_findings.csv"):
                hashes[fn] = hashlib.sha256((pkg / fn).read_bytes()).hexdigest() if (pkg / fn).exists() else None
            _manifest(pkg, hashes)
        except Exception as e:  # noqa: BLE001 - the package is still built; the reason is written into it, never hidden
            (pkg / "sourcing_findings.csv").write_text(f"NOT COMPUTED,SOURCING_EXPORT_FAILED,{type(e).__name__}: {e}\n", encoding="utf-8")
            _manifest(pkg, {"sourcing_findings.csv": hashlib.sha256((pkg / "sourcing_findings.csv").read_bytes()).hexdigest()})

    def _manifest(pkg: Path, hashes: dict) -> None:
        mf = pkg / "manifest.json"
        if not mf.exists():
            return
        man = json.loads(mf.read_text(encoding="utf-8"))
        files = man.setdefault("files", {})
        for k, h in hashes.items():
            if h is None:
                files.pop(k, None)
            else:
                files[k] = h
        mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")

    def _extend_csv(text: str, v: dict, _kind: str) -> str:
        rows = list(csv.reader(io.StringIO(text)))
        by_no = {r["part_no"]: r for r in v["rows"]}
        out = io.StringIO()
        w = csv.writer(out)
        for i, r in enumerate(rows):
            if i == 0:
                w.writerow(r + list(SOURCING_COLUMNS))
            else:
                x = by_no.get(r[0]) if r else None
                w.writerow(r + ([("" if x.get(c) is None else x.get(c)) for c in SOURCING_COLUMNS] if x else [""] * len(SOURCING_COLUMNS)))
        return out.getvalue()

    def _extend_xlsx(data: bytes, v: dict) -> bytes:
        from openpyxl import load_workbook
        from openpyxl.styles import Font, PatternFill
        wb = load_workbook(io.BytesIO(data))
        ws = wb["BOM"]
        by_no = {r["part_no"]: r for r in v["rows"]}
        c0 = ws.max_column + 1
        for j, c in enumerate(SOURCING_COLUMNS):
            cell = ws.cell(row=1, column=c0 + j, value=c)
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937")
            ws.column_dimensions[cell.column_letter].width = 16 if c != "supplier" else 24
        for i in range(2, ws.max_row + 1):
            x = by_no.get(ws.cell(row=i, column=1).value)
            if x:
                for j, c in enumerate(SOURCING_COLUMNS):
                    val = x.get(c)
                    ws.cell(row=i, column=c0 + j, value=None if val in (None, "") else val)
        _sourcing_sheet(wb, v)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def plan_hook(s, d, plan: dict) -> None:
        """Adds `purchased_parts_cost` to a design production plan ONLY when at least one purchased item has a recorded price. No existing
        number of the plan changes. Quantities are the plan's own (mirrored parts counted twice)."""
        rs = rules.active
        if rs.sourcing is None or not rs.sourcing.pricing.show_purchased_cost or not s.query(SourcingRecord).filter(SourcingRecord.unit_price.isnot(None)).count():
            return
        try:
            q = {r["part_no"]: r["qty"] for r in plan.get("parts", [])}
            parts = design_part_dicts(d, rs, s.get(Upload, d.upload_id))
            for p in parts:
                p["qty"] = q.get(p["part_no"], p["qty"])
            items = bom_items(parts)
            cost = purchased_cost(items, by_item(all_records(s)), rs.sourcing)
            if cost["priced"]:
                plan["purchased_parts_cost"] = cost
        except Exception as e:  # noqa: BLE001 - never hide: the plan says the purchased cost could not be computed
            plan["purchased_parts_cost"] = {"error": {"code": "SOURCING_COST_FAILED", "message": f"{type(e).__name__}: {e}", "hint": "Check the supplier directory."}}

    app.state.sourcing_package = package_hook
    app.state.sourcing_plan_hook = plan_hook
