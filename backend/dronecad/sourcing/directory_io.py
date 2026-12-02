"""Directory import / export (CSV and XLSX) with row-level validation. All-or-nothing: one invalid row means nothing is imported and
every problem is reported with its file row, column, code, message and hint. Nothing is guessed or defaulted except the status
(the directory rule's default_status) and the rank (file order)."""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Iterable, Optional

from .core import CURRENCY, SourcingError, normalize_item_key

COLUMNS = ("item_key", "rank", "supplier", "supplier_pn", "unit_price", "currency", "lead_time_days", "moq", "preferred", "status",
           "record_note", "supplier_contact")
REQUIRED = ("item_key", "supplier")
MAX_ERRORS = 500
TRUE = {"true", "yes", "y", "1", "x"}
FALSE = {"false", "no", "n", "0", ""}


def _s(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"[ \t]+", " ", str(v)).strip()


def _err(errors: list, row: int, col: str, code: str, msg: str, hint: str = "") -> None:
    errors.append({"row": row, "column": col, "code": code, "message": msg, "hint": hint})


def _num(txt: str):
    """A plain decimal number: digits with an optional dot. Commas, units and currency signs are refused, never guessed."""
    if not re.fullmatch(r"\d+(\.\d+)?", txt):
        return None
    return float(txt)


def parse_table(rows: Iterable[list], rs, rules, *, first_row: int = 1) -> dict:
    """rows: the header row, then the data rows (cell values as read). Returns {records, suppliers, errors, rows_read}."""
    it = iter(rows)
    try:
        head = next(it)
    except StopIteration:
        return {"records": [], "suppliers": {}, "errors": [{"row": first_row, "column": "", "code": "FILE_EMPTY", "message": "The file has no header row.",
                                                           "hint": f"Start from the export: columns {', '.join(COLUMNS)}."}], "rows_read": 0}
    errors: list[dict] = []
    cols = [re.sub(r"[\s-]+", "_", _s(h).lower()) for h in head]
    for c in REQUIRED:
        if c not in cols:
            _err(errors, first_row, c, "COLUMN_MISSING", f"Required column '{c}' is missing in the header row.", f"Columns: {', '.join(COLUMNS)}.")
    for c in cols:
        if c and c not in COLUMNS:
            _err(errors, first_row, c, "COLUMN_UNKNOWN", f"Unknown column '{c}'.", f"Allowed columns: {', '.join(COLUMNS)}. Remove or rename it.")
    if len(set(cols)) != len(cols):
        _err(errors, first_row, "", "COLUMN_DUPLICATE", "A column name appears twice in the header row.", "Each column once.")
    if errors:
        return {"records": [], "suppliers": {}, "errors": errors, "rows_read": 0}
    recs: list[dict] = []
    contacts: dict[str, str] = {}
    seen: dict[tuple, int] = {}
    pref_row: dict[str, int] = {}
    n = 0
    for i, raw in enumerate(it, start=first_row + 1):
        cells = {c: _s(raw[j]) if j < len(raw) else "" for j, c in enumerate(cols) if c}
        if not any(cells.values()):
            continue
        n += 1
        e0 = len(errors)
        key = ""
        try:
            key = normalize_item_key(rs, cells.get("item_key", "")) if cells.get("item_key") else ""
            if not key:
                _err(errors, i, "item_key", "ITEM_KEY_MISSING", "item_key is empty.", "Give the item, e.g. fastener:m2_socket_8 or free:Foam sheet.")
        except SourcingError as ex:
            _err(errors, i, "item_key", ex.code, ex.message, ex.hint)
        sup = cells.get("supplier", "")
        if not sup:
            _err(errors, i, "supplier", "SUPPLIER_MISSING", "supplier is empty.", "Give the supplier name (a supplier is created when it is new).")
        elif len(sup) > 120:
            _err(errors, i, "supplier", "SUPPLIER_TOO_LONG", f"supplier name is {len(sup)} characters; the limit is 120.", "Shorten it.")
        pn = cells.get("supplier_pn", "")
        if len(pn) > 80:
            _err(errors, i, "supplier_pn", "SUPPLIER_PN_TOO_LONG", f"supplier part number is {len(pn)} characters; the limit is 80.", "Shorten it.")
        price = None
        if cells.get("unit_price"):
            price = _num(cells["unit_price"])
            if price is None or price > 1e9:
                _err(errors, i, "unit_price", "PRICE_INVALID", f"unit_price '{cells['unit_price']}' is not a plain number.", "Use digits with a dot, e.g. 12.50; no currency sign, no comma.")
        cur = cells.get("currency", "").upper()
        if cur and not CURRENCY.match(cur):
            _err(errors, i, "currency", "CURRENCY_INVALID", f"currency '{cells['currency']}' is not a three-letter code.", "Use a code such as EUR, USD or GBP; amounts are never converted.")
        if price is not None and not cur and rules.directory.require_currency_with_price and not any(e["row"] == i and e["column"] == "unit_price" for e in errors):
            _err(errors, i, "currency", "PRICE_NEEDS_CURRENCY", "unit_price is given without a currency.", f"Enter the currency code (rule {rules.directory.rule_id}).")
        lt = None
        if cells.get("lead_time_days"):
            v = _num(cells["lead_time_days"])
            if v is None or not float(v).is_integer() or v > 3650:
                _err(errors, i, "lead_time_days", "LEAD_TIME_INVALID", f"lead_time_days '{cells['lead_time_days']}' is not a whole number of days (0 - 3650).", "Enter days as a whole number.")
            else:
                lt = int(v)
        moq = None
        if cells.get("moq"):
            v = _num(cells["moq"])
            if v is None or not float(v).is_integer() or v < 1 or v > 100_000_000:
                _err(errors, i, "moq", "MOQ_INVALID", f"moq '{cells['moq']}' is not a whole number of at least 1.", "Enter the minimum order quantity as a whole number.")
            else:
                moq = int(v)
        rank = None
        if cells.get("rank"):
            v = _num(cells["rank"])
            if v is None or not float(v).is_integer() or v < 1 or v > 1000:
                _err(errors, i, "rank", "RANK_INVALID", f"rank '{cells['rank']}' is not a whole number of at least 1.", "Rank orders the alternates of one item; 1 is first.")
            else:
                rank = int(v)
        pf = cells.get("preferred", "").lower()
        if pf not in TRUE and pf not in FALSE:
            _err(errors, i, "preferred", "PREFERRED_INVALID", f"preferred '{cells['preferred']}' is not yes / no.", "Use yes or no (true / false, 1 / 0).")
        status = cells.get("status", "").lower() or rules.directory.default_status
        if status not in ("approved", "pending", "blocked"):
            _err(errors, i, "status", "STATUS_INVALID", f"status '{cells['status']}' is not approved, pending or blocked.", "Use one of approved, pending, blocked.")
        if key and sup:
            dup = (key, sup.lower(), pn.lower())
            if dup in seen:
                _err(errors, i, "supplier", "DUPLICATE_ROW", f"Same item, supplier and part number as row {seen[dup]}.", "One row per item + supplier + part number; use rank for alternates.")
            seen.setdefault(dup, i)
        if key and pf in TRUE:
            if key in pref_row:
                _err(errors, i, "preferred", "PREFERRED_CONFLICT", f"'{key}' already has a preferred record in row {pref_row[key]}.", "Only one record per item may be preferred.")
            pref_row.setdefault(key, i)
        if sup and cells.get("supplier_contact"):
            c0 = contacts.get(sup.lower())
            if c0 is not None and c0 != cells["supplier_contact"]:
                _err(errors, i, "supplier_contact", "CONTACT_CONFLICT", f"Supplier '{sup}' has a different contact note in an earlier row.", "Give one contact note per supplier.")
            contacts.setdefault(sup.lower(), cells["supplier_contact"])
        if len(errors) == e0:
            recs.append({"row": i, "item_key": key, "supplier": sup, "supplier_pn": pn, "unit_price": price, "currency": cur or None, "lead_time_days": lt,
                         "moq": moq, "preferred": pf in TRUE, "status": status, "rank": rank, "note": cells.get("record_note", "")[:500],
                         "contact": cells.get("supplier_contact", "")[:1000]})
        if len(errors) >= MAX_ERRORS:
            _err(errors, i, "", "TOO_MANY_ERRORS", f"Stopped after {MAX_ERRORS} problems.", "Fix these and import again.")
            break
    return {"records": recs if not errors else [], "suppliers": contacts, "errors": errors, "rows_read": n}


def read_csv(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise SourcingError("FILE_UNREADABLE", f"The CSV is not UTF-8 text ({e.reason} at byte {e.start}).", "Save it as CSV UTF-8 and import again.")
    sample = text[:4096]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    return [r for r in csv.reader(io.StringIO(text), delimiter=delim)]


def read_xlsx(data: bytes) -> tuple[list[list], list[list]]:
    """(directory rows, supplier rows) from the 'Sourcing' sheet (else the first) and the optional 'Suppliers' sheet."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001 - any parse failure is the same message to the user
        raise SourcingError("FILE_UNREADABLE", f"The workbook cannot be read ({type(e).__name__}).", "Upload an .xlsx file saved from Excel or from the export.")
    ws = wb["Sourcing"] if "Sourcing" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    sup = [list(r) for r in wb["Suppliers"].iter_rows(values_only=True)] if "Suppliers" in wb.sheetnames else []
    return rows, sup


def _fmt_price(v) -> str:
    if v is None:
        return ""
    from decimal import Decimal
    return format(Decimal(repr(float(v))).normalize(), "f")


def directory_rows(records: list[dict], contacts: dict[str, str]) -> list[list]:
    """Export rows (deterministic order: item key, position). Prices are written as given, never reformatted."""
    out = []
    for r in sorted(records, key=lambda x: (x["item_key"], x["position"], x["id"])):
        out.append([r["item_key"], r["position"], r["supplier"], r.get("supplier_pn") or "", _fmt_price(r.get("unit_price")), r.get("currency") or "", "" if r.get("lead_time_days") is None else r["lead_time_days"], "" if r.get("moq") is None else r["moq"],
                    "yes" if r["preferred"] else "no", r["status"], r.get("note") or "", contacts.get(r["supplier"], "")])
    return out


def directory_csv(records: list[dict], contacts: dict[str, str]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    w.writerows(directory_rows(records, contacts))
    return buf.getvalue()


def directory_xlsx(records: list[dict], suppliers: list[dict]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Sourcing"
    ws.append(list(COLUMNS))
    contacts = {s["name"]: s.get("contact_note", "") for s in suppliers}
    for r in directory_rows(records, contacts):
        ws.append([float(c) if i == 4 and c != "" else c for i, c in enumerate(r)])
    ss = wb.create_sheet("Suppliers")
    ss.append(["supplier", "contact_note"])
    for s in sorted(suppliers, key=lambda x: x["name"].lower()):
        ss.append([s["name"], s.get("contact_note", "")])
    for sh in (ws, ss):
        for c in sh[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937")
        sh.freeze_panes = "A2"
    for col, w in zip("ABCDEFGHIJKL", (30, 6, 28, 22, 11, 9, 14, 9, 10, 10, 34, 40)):
        ws.column_dimensions[col].width = w
    ss.column_dimensions["A"].width, ss.column_dimensions["B"].width = 34, 60
    wb.properties.creator = "DroneCAD"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
