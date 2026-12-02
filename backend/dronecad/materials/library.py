"""Material library import: parse a CSV or YAML file of materials and validate every row against the SAME constraints as the
company materials schema (rules/models.py Material) and the unit-suffix naming convention (rules/units.py).

Pure functions, no I/O, no database: deterministic for the same bytes. The result is either a list of validated entries or a
list of ROW-LEVEL errors (code + message + hint); a file with any error imports nothing (all or nothing). No property is ever
invented: a column that is absent stays absent (None), and downstream code says so instead of defaulting.

Imported entries never enter config/rules/materials.yaml. They go to a "material proposals" store (app/materials_service.py)
and stay unverified until a person with the release_materials permission releases them.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from dronecad.rules.models import Ident, Process
from dronecad.rules.units import has_valid_unit_name, unit_suffix

FAMILIES = ("composite", "foam", "polymer", "metal", "wood")
# Grade / class words people write in a "family" column -> the schema family. A fixed, documented classification table (not a
# property): the original word is kept as family_label on the entry so nothing is lost. Anything not listed is refused.
FAMILY_ALIASES: dict[str, str] = {
    **{k: "foam" for k in ("epp", "eps", "xps", "epe", "epo", "pu_foam", "pur", "depron", "foam")},
    **{k: "polymer" for k in ("abs", "asa", "pla", "petg", "pet", "pa", "pa6", "pa12", "nylon", "pp", "pc", "pe", "hdpe", "tpu", "peek",
                              "pei", "pom", "plastic", "polymer")},
    **{k: "composite" for k in ("cfrp", "gfrp", "afrp", "carbon", "glass", "kevlar", "composite", "prepreg")},
    **{k: "metal" for k in ("aluminium", "aluminum", "al", "steel", "stainless", "titanium", "brass", "copper", "magnesium", "metal")},
    **{k: "wood" for k in ("wood", "balsa", "plywood", "birch", "ply", "spruce")},
}
# CSV / YAML column aliases -> canonical rule-file field name (reported back in `aliases_applied`).
COLUMN_ALIASES = {"shrinkage_pct": "shrink_pct", "min_wall_mm": "thickness_min_mm", "max_wall_mm": "thickness_max_mm"}
TEXT_FIELDS = ("name", "grade", "notes", "supplier", "datasheet_ref")
REQUIRED = ("id", "name", "family", "density_kg_m3")
EXAMPLE_CSV = ("id,name,family,density_kg_m3,thickness_min_mm,thickness_max_mm,allowable_tensile_mpa,mass_allowance_pct,shrink_pct,processes,datasheet_ref\n"
               "my_material_id,My material name,polymer,<density from the datasheet>,,,,,,print,<datasheet reference>\n")


class ImportedMaterial(BaseModel):
    """One imported row. Constraints mirror rules/models.py Material (a drift test keeps them equal); strength / thickness
    fields are OPTIONAL here because a datasheet may not give them, and are never filled with a guess."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: Ident
    name: Annotated[str, Field(min_length=1, max_length=120)]
    family: Literal["composite", "foam", "polymer", "metal", "wood"]
    density_kg_m3: Annotated[float, Field(ge=5, le=20000)]
    family_label: Optional[Annotated[str, Field(max_length=40)]] = None
    grade: Optional[Annotated[str, Field(max_length=120)]] = None
    thickness_min_mm: Optional[Annotated[float, Field(gt=0, le=100000)]] = None
    thickness_max_mm: Optional[Annotated[float, Field(gt=0, le=100000)]] = None
    allowable_tensile_mpa: Optional[Annotated[float, Field(gt=0, le=5000)]] = None
    allowable_compressive_mpa: Optional[Annotated[float, Field(gt=0, le=5000)]] = None
    allowable_shear_mpa: Optional[Annotated[float, Field(gt=0, le=5000)]] = None
    mass_allowance_pct: Optional[Annotated[float, Field(ge=0, le=50)]] = None
    shrink_pct: Optional[Annotated[float, Field(ge=0, le=10)]] = None      # moulding.yaml MouldingMaterial.shrink_pct
    requires_hardened_nozzle: Optional[bool] = None
    processes: Optional[Annotated[list[Process], Field(min_length=1)]] = None
    supplier: Optional[Annotated[str, Field(max_length=120)]] = None
    datasheet_ref: Optional[Annotated[str, Field(max_length=300)]] = None
    notes: Optional[Annotated[str, Field(max_length=500)]] = None

    @model_validator(mode="after")
    def _check(self):
        if self.thickness_min_mm is not None and self.thickness_max_mm is not None and self.thickness_min_mm > self.thickness_max_mm:
            raise ValueError("thickness_min_mm must be <= thickness_max_mm")
        if self.processes is not None and len(set(self.processes)) != len(self.processes):
            raise ValueError("processes must be unique")
        return self


FIELDS = tuple(ImportedMaterial.model_fields)
NUMERIC = ("density_kg_m3", "thickness_min_mm", "thickness_max_mm", "allowable_tensile_mpa", "allowable_compressive_mpa", "allowable_shear_mpa",
           "mass_allowance_pct", "shrink_pct")


@dataclass
class RowError:
    row: int                      # 1-based data row (CSV: line number of the row in the file; YAML: index in the list + 1); 0 = whole file / header
    code: str
    message: str
    hint: str = ""
    field: str | None = None
    id: str | None = None
    line: int | None = None

    def to_dict(self) -> dict:
        return {"row": self.row, "line": self.line, "id": self.id, "field": self.field, "code": self.code, "message": self.message, "hint": self.hint}


@dataclass
class ParseResult:
    fmt: str
    sha256: str
    entries: list[dict] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    aliases_applied: list[dict] = field(default_factory=list)
    rows_read: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.entries)


def detect_format(filename: str, text: str) -> str | None:
    n = (filename or "").lower()
    if n.endswith(".csv"):
        return "csv"
    if n.endswith((".yaml", ".yml")):
        return "yaml"
    s = text.lstrip("﻿ \t\r\n")
    if s.startswith(("materials:", "- ", "---", "meta:")):
        return "yaml"
    return "csv" if "," in s.split("\n", 1)[0] or ";" in s.split("\n", 1)[0] else None


def _num(raw: Any, fld: str) -> tuple[Any, str | None]:
    """Strict number: '1.25' ok, '1,25' refused (ambiguous decimal comma), '1.25 kg' refused."""
    if isinstance(raw, bool):
        return None, f"'{raw}' is not a number"
    if isinstance(raw, (int, float)):
        return float(raw), None
    s = str(raw).strip()
    try:
        v = float(s)
    except ValueError:
        hint = " (a decimal comma is ambiguous: write 1.25, not 1,25)" if "," in s else (" (give the bare number in the unit of the column name; no unit text)" if any(c.isalpha() for c in s) else "")
        return None, f"'{s}' is not a number{hint}"
    if v != v or v in (float("inf"), float("-inf")):
        return None, f"'{s}' is not a finite number"
    return v, None


def _bool(raw: Any) -> tuple[Any, bool]:
    if isinstance(raw, bool):
        return raw, True
    s = str(raw).strip().lower()
    if s in ("true", "yes", "y", "1"):
        return True, True
    if s in ("false", "no", "n", "0"):
        return False, True
    return None, False


def _norm_family(raw: Any) -> tuple[str | None, str | None]:
    s = str(raw).strip()
    k = s.lower().replace("-", "").replace(" ", "_") if s else ""
    if k in FAMILIES:
        return k, None
    key = k.replace("_", "")
    for cand in (k, key):
        if cand in FAMILY_ALIASES:
            return FAMILY_ALIASES[cand], s
    return None, s


def _check_columns(cols: list[str], res: ParseResult) -> dict[str, str]:
    """header -> canonical field name; unknown / missing columns become errors (row 0)."""
    mapping: dict[str, str] = {}
    for c in cols:
        canon = COLUMN_ALIASES.get(c, c)
        if canon in FIELDS and canon != "family_label":
            if canon != c:
                res.aliases_applied.append({"column": c, "used_as": canon})
            mapping[c] = canon
            continue
        if unit_suffix(c) is None and c not in TEXT_FIELDS and c not in ("id", "family"):
            why = f"'{c}' is not a known column and has no recognised unit suffix (_kg_m3, _mm, _mpa, _pct ...)"
        else:
            why = f"'{c}' is not a known column"
        res.errors.append(RowError(0, "MAT_UNKNOWN_COLUMN", why + ".", f"Known columns: {', '.join(f for f in FIELDS if f != 'family_label')}. "
                                   "Rename the column to the SI unit-suffixed name (e.g. density_kg_m3, not density_g_cm3) or delete it.", c))
    for need in REQUIRED:
        if need not in mapping.values():
            res.errors.append(RowError(0, "MAT_MISSING_COLUMN", f"Required column '{need}' is missing.",
                                       f"Required: {', '.join(REQUIRED)}. Example header and row:\n{EXAMPLE_CSV}", need))
    dup = sorted({v for v in mapping.values() if list(mapping.values()).count(v) > 1})
    for d in dup:
        res.errors.append(RowError(0, "MAT_DUPLICATE_COLUMN", f"Column '{d}' appears more than once (also via an alias).", "Keep one column per field.", d))
    return mapping


def _clean_row(raw: dict[str, Any], mapping: dict[str, str], rownum: int, line: int | None, res: ParseResult) -> dict | None:
    """One raw row (header -> value) -> a validated entry dict, or None after recording errors."""
    rid = str(raw.get("id") or "").strip() or None
    n_err0 = len(res.errors)

    def err(code, fld, msg, hint=""):
        res.errors.append(RowError(rownum, code, msg, hint, fld, rid, line))

    data: dict[str, Any] = {}
    for col, val in raw.items():
        f = mapping.get(col)
        if f is None or val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        if f == "family":
            fam, label = _norm_family(val)
            if fam is None:
                err("MAT_FAMILY_UNKNOWN", "family", f"family '{label}' is not recognised.",
                    f"Use one of {', '.join(FAMILIES)} or a grade word such as EPP, ABS, PLA, PETG, nylon, CFRP, aluminium, steel "
                    "(the full list is FAMILY_ALIASES in dronecad/materials/library.py).")
                continue
            data["family"] = fam
            if label and label.lower() != fam:
                data["family_label"] = label[:40]
        elif f in NUMERIC:
            v, e = _num(val, f)
            if e:
                err("MAT_BAD_NUMBER", f, f"{f}: {e}.", "Use SI units exactly as the column name says (e.g. density_kg_m3 in kg/m3, *_mm in mm, *_mpa in MPa, *_pct in percent).")
            else:
                data[f] = v
        elif f == "requires_hardened_nozzle":
            b, ok = _bool(val)
            if not ok:
                err("MAT_BAD_VALUE", f, f"{f}: '{val}' is not true / false.", "Write true or false.")
            else:
                data[f] = b
        elif f == "processes":
            items = val if isinstance(val, list) else [p for p in str(val).replace("|", ";").replace(",", ";").split(";")]
            data[f] = [str(p).strip().lower() for p in items if str(p).strip()]
        elif f == "id":
            data[f] = str(val).strip()
        else:
            data[f] = str(val).strip()
    if len(res.errors) > n_err0:
        return None
    try:
        m = ImportedMaterial.model_validate(data)
    except ValidationError as e:
        for x in e.errors():
            loc = ".".join(str(p) for p in x["loc"]) or None
            t = x["type"]
            if t == "missing":
                err("MAT_MISSING_VALUE", loc, f"{loc}: a value is required for every row.", f"Required: {', '.join(REQUIRED)}.")
            elif loc == "id":
                err("MAT_BAD_ID", "id", f"id '{data.get('id')}' is not a valid identifier.",
                    "Lower-case letters, digits and underscore, starting with a letter, at most 64 characters (e.g. abs_x1, nylon_pa12).")
            elif loc and loc.startswith("processes"):
                err("MAT_BAD_VALUE", "processes", f"processes: {x['msg']}.", "Allowed processes: composite, foam, print, metal, sheet (separate several with ';').")
            elif t in ("greater_than", "greater_than_equal", "less_than", "less_than_equal"):
                err("MAT_OUT_OF_RANGE", loc, f"{loc}: {x['msg']}.", "The same range as the company materials schema applies (config/schemas/materials.schema.yaml).")
            else:
                err("MAT_BAD_VALUE", loc, f"{loc or 'row'}: {x['msg'].removeprefix('Value error, ')}.", "")
        return None
    return {k: v for k, v in m.model_dump().items() if v is not None}


def _csv_rows(text: str, res: ParseResult) -> tuple[list[tuple[int, int | None, dict]], list[str]] | None:
    lines = text.lstrip("﻿").splitlines()
    if not lines or not lines[0].strip():
        res.errors.append(RowError(0, "MAT_FILE_EMPTY", "The file has no header row.", f"Start with a header such as:\n{EXAMPLE_CSV}"))
        return None
    head = lines[0]
    delim = ";" if head.count(";") > head.count(",") else ","
    try:
        rd = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim, strict=True)
        grid = list(rd)
    except csv.Error as e:
        res.errors.append(RowError(0, "MAT_PARSE_ERROR", f"CSV syntax error: {e}.", "Quote fields that contain the delimiter or a line break; use one delimiter."))
        return None
    cols = [c.strip().lower() for c in grid[0]]
    rows = []
    for i, cells in enumerate(grid[1:], start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) > len(cols):
            res.errors.append(RowError(i - 1, "MAT_TOO_MANY_CELLS", f"Row has {len(cells)} cells but the header has {len(cols)} columns.",
                                       "Quote text that contains the delimiter.", None, cells[0].strip() if cells else None, i))
            continue
        cells = cells + [""] * (len(cols) - len(cells))
        rows.append((len(rows) + 1, i, dict(zip(cols, cells))))
    return rows, cols


def _yaml_rows(text: str, res: ParseResult) -> tuple[list[tuple[int, int | None, dict]], list[str]] | None:
    from dronecad.rules.yamlio import YamlSyntaxError, line_of, parse
    try:
        data, tree = parse(text)
    except YamlSyntaxError as e:
        res.errors.append(RowError(0, "MAT_PARSE_ERROR", f"YAML syntax error{f' at line {e.line}' if e.line else ''}: {e.message}.", "Fix the YAML syntax.", None, None, e.line))
        return None
    items = data.get("materials") if isinstance(data, dict) else data
    if isinstance(data, dict):
        extra = sorted(set(data) - {"materials", "meta", "source_note"})
        for k in extra:
            res.errors.append(RowError(0, "MAT_UNKNOWN_COLUMN", f"Top-level key '{k}' is not allowed.", "Use a 'materials:' list (optional 'meta:' / 'source_note:')."))
    if not isinstance(items, list) or not items:
        res.errors.append(RowError(0, "MAT_FILE_EMPTY", "No materials list found.", "Provide 'materials:' as a non-empty list of mappings, or a bare list."))
        return None
    rows, cols = [], []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            res.errors.append(RowError(i + 1, "MAT_BAD_VALUE", f"Entry {i + 1} is not a mapping.", "Each material is a mapping of field: value."))
            continue
        for k in it:
            if k not in cols:
                cols.append(str(k).lower())
        rows.append((i + 1, line_of(tree, (["materials"] if isinstance(data, dict) else []) + [i]), {str(k).lower(): v for k, v in it.items()}))
    return rows, cols


def parse_library(filename: str, content: bytes, *, max_rows: int, max_chars: int, existing_rule_ids: set[str]) -> ParseResult:
    """Parse + validate a whole file. `existing_rule_ids` = ids in materials.yaml: an imported id may never shadow one."""
    sha = hashlib.sha256(content).hexdigest()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        res = ParseResult("?", sha)
        res.errors.append(RowError(0, "MAT_PARSE_ERROR", "The file is not UTF-8 text.", "Save the CSV / YAML as UTF-8."))
        return res
    fmt = detect_format(filename, text)
    res = ParseResult(fmt or "?", sha)
    if fmt is None:
        res.errors.append(RowError(0, "MAT_FORMAT_UNKNOWN", f"Cannot tell whether '{filename}' is CSV or YAML.", "Name the file .csv, .yaml or .yml."))
        return res
    if len(text) > max_chars:
        res.errors.append(RowError(0, "MAT_FILE_TOO_LARGE", f"The file has {len(text):,} characters; the limit is {max_chars:,} (rule MAT-IMP-003).",
                                   "Split the library into several files."))
        return res
    got = _csv_rows(text, res) if fmt == "csv" else _yaml_rows(text, res)
    if got is None:
        return res
    rows, cols = got
    res.rows_read = len(rows)
    if len(rows) > max_rows:
        res.errors.append(RowError(0, "MAT_TOO_MANY_ROWS", f"The file has {len(rows)} materials; the limit is {max_rows} (rule MAT-IMP-003).", "Split the library into several files."))
        return res
    mapping = _check_columns(cols, res)
    if any(e.code in ("MAT_MISSING_COLUMN", "MAT_DUPLICATE_COLUMN") for e in res.errors):
        return res                                                         # header is wrong: row errors would only repeat it
    seen: dict[str, int] = {}
    for rownum, line, raw in rows:
        e = _clean_row(raw, mapping, rownum, line, res)
        if e is None:
            continue
        if e["id"] in seen:
            res.errors.append(RowError(rownum, "MAT_DUPLICATE_ID", f"id '{e['id']}' is already used by row {seen[e['id']]} of this file.", "Every material needs its own id.", "id", e["id"], line))
            continue
        seen[e["id"]] = rownum
        if e["id"] in existing_rule_ids:
            res.errors.append(RowError(rownum, "MAT_ID_CLASH_RULES", f"id '{e['id']}' is already a material of the company rule file (materials.yaml).",
                                       "An import never replaces or shadows a released rule: choose a different id (e.g. add the grade or supplier).", "id", e["id"], line))
            continue
        res.entries.append(e)
    if res.errors:
        res.entries = []
    return res


def entry_fingerprint(e: dict) -> str:
    """Content hash of one entry (identifies the exact numbers a release applied to)."""
    return hashlib.sha256(json.dumps(e, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
