"""Rule values: list every value of a rule file, which ones a person has confirmed, and write confirmed edits back.

Used by the 'Fill in real rule values' screen (app/rule_values_service.py, docs/USER_GUIDE.md). Pure functions; nothing here
decides who may change a rule (that is the API layer) and nothing here invents a value: every new value and its source
come from a person.

* A *value* is a number, or the literal string PLACEHOLDER in a numeric slot (a key with a unit suffix), inside a rule
  (a mapping with a rule_id). Lists are taken element by element (``housing_mm[2]``). ``rule_id``, ``version`` and
  ``description`` are not values; texts, enums and yes/no flags are not counted (they are not engineering numbers).
* A value is *confirmed* while ``meta.value_confirmations`` holds an entry for its (rule_id, field) whose value equals the
  value in the file. A hand edit of the number therefore un-confirms it.
* Writing is a TARGETED text rewrite: only the edited number tokens, ``meta.file_version``, ``meta.status`` and the
  ``meta.value_confirmations`` block change, so comments, order and layout stay as the engineers wrote them. The result is
  parsed again and compared with the intended data; any difference fails loudly (RULE_WRITE_MISMATCH).
"""
from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .units import unit_suffix
from .yamlio import YamlSyntaxError, parse

PLACEHOLDER = "PLACEHOLDER"
SKIP_KEYS = ("rule_id", "version", "description")

UNIT_LABELS = {
    "_mm": "mm", "_m": "m", "_g": "g", "_kg": "kg", "_kg_m3": "kg/m3", "_mpa": "MPa", "_gpa": "GPa", "_deg": "degrees",
    "_n": "N", "_s": "s", "_h": "hours", "_weeks": "weeks", "_n_m": "N m", "_mm3_per_s": "mm3/s", "_mm2_per_s": "mm2/s",
    "_mm_per_min": "mm/min", "_m_per_min": "m/min", "_eur": "EUR", "_eur_per_h": "EUR/hour", "_eur_per_kg": "EUR/kg",
    "_eur_per_m2": "EUR/m2", "_a": "A", "_v": "V", "_mohm": "milliohm", "_mah": "mAh", "_g_per_m": "g/m",
    "_cm3_per_h": "cm3/hour", "_g_per_h": "g/hour", "_cm3": "cm3", "_mm2": "mm2", "_days": "days",
    "_pct": "%", "_pct_chord": "% of chord", "_pct_mac": "% MAC", "_pct_semispan": "% of semispan",
    "_ratio": "ratio (no unit)", "_factor": "factor (no unit)", "_count": "count", "_diameters": "diameters", "_shore_a": "Shore A",
}
NUMBER_RE = re.compile(r"^[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?$")


class RuleValueError(Exception):
    """A value edit cannot be applied. code + message + hint, like every DroneCAD error."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422, **extra):
        super().__init__(message)
        self.code, self.message, self.hint, self.status, self.extra = code, message, hint, status, extra

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint, **self.extra}


@dataclass(frozen=True)
class RuleValue:
    file: str
    rule_id: str
    rule_version: int
    rule_description: str
    field: str                      # path inside the rule, e.g. "forward_limit_pct_mac" or "housing_mm[2]"
    path: str                       # path inside the file, e.g. "cg_limits.forward_limit_pct_mac"
    value: Any                      # number or "PLACEHOLDER"
    unit: str
    unit_suffix: str
    line: int                       # 1-based line in the file
    col: int                        # 0-based column of the value token

    def to_dict(self) -> dict:
        return asdict(self)


def unit_of(key: str) -> tuple[str, str]:
    """(suffix, words) of a numeric key; ('', 'no unit') when the key has none."""
    s = unit_suffix(key) or ""
    return s, UNIT_LABELS.get(s, s.lstrip("_") or "no unit")


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_value(v, key: str) -> bool:
    return _is_num(v) or (v == PLACEHOLDER and unit_suffix(key) is not None)


def _join(base: str, key) -> str:
    if isinstance(key, int):
        return f"{base}[{key}]"
    return f"{base}.{key}" if base else str(key)


def catalogue(rel: str, text: str) -> list[RuleValue]:
    """Every value of one rule file, in file order."""
    try:
        _, tree = parse(text)
    except YamlSyntaxError as e:
        raise RuleValueError("RULE_FILE_UNREADABLE", f"{rel} cannot be read: {e.message} (line {e.line}).",
                             "Fix the YAML syntax first; the rule set loader names the line.") from None
    out: list[RuleValue] = []

    def fields(rule: CommentedMap, rule_path: str, node, rel_path: str, key_name: str):
        if isinstance(node, CommentedMap):
            for k, v in node.items():
                if node is rule and k in SKIP_KEYS:
                    continue
                if isinstance(v, CommentedMap) and "rule_id" in v:
                    continue                                   # a nested rule: listed as its own rule
                if isinstance(v, (CommentedMap, CommentedSeq)):
                    fields(rule, rule_path, v, _join(rel_path, k), str(k))
                elif _is_value(v, str(k)):
                    line, col = node.lc.value(k)
                    add(rule, rule_path, _join(rel_path, k), str(k), v, line, col)
        elif isinstance(node, CommentedSeq):
            for i, v in enumerate(node):
                if isinstance(v, CommentedMap) and "rule_id" in v:
                    continue
                if isinstance(v, (CommentedMap, CommentedSeq)):
                    fields(rule, rule_path, v, _join(rel_path, i), key_name)
                elif _is_value(v, key_name):
                    line, col = node.lc.item(i)
                    add(rule, rule_path, _join(rel_path, i), key_name, v, line, col)

    def add(rule, rule_path, field, key, v, line, col):
        sfx, words = unit_of(key)
        out.append(RuleValue(rel, str(rule["rule_id"]), int(rule.get("version") or 1), str(rule.get("description") or ""),
                             field, f"{rule_path}.{field}" if rule_path else field, v, words, sfx, line + 1, col))

    def walk(node, path: str):
        if isinstance(node, CommentedMap):
            if "rule_id" in node:
                fields(node, path, node, "", "")
            for k, v in node.items():
                if k != "meta":
                    walk(v, _join(path, k))
        elif isinstance(node, CommentedSeq):
            for i, v in enumerate(node):
                walk(v, _join(path, i))

    walk(tree, "")
    return out


def confirmations(data: dict) -> dict[tuple[str, str], dict]:
    meta = (data or {}).get("meta") or {}
    return {(c["rule"], c["field"]): c for c in (meta.get("value_confirmations") or [])}


def same_value(a, b) -> bool:
    if _is_num(a) and _is_num(b):
        return float(a) == float(b)
    if (isinstance(a, str) and _is_num(b)) or (_is_num(a) and isinstance(b, str)):   # "25" typed or sent as text vs 25 in the file
        try:
            return float(str(a).strip()) == float(str(b).strip())
        except ValueError:
            return False
    return a == b


def is_confirmed(v: RuleValue, conf: dict[tuple[str, str], dict]) -> dict | None:
    c = conf.get((v.rule_id, v.field))
    return c if c is not None and _is_num(v.value) and same_value(c["value"], v.value) else None


def number_token(raw) -> str:
    """The text written to the file for a value a person typed. Integers stay integers; decimals never use exponents."""
    if isinstance(raw, bool) or raw is None:
        raise RuleValueError("RULE_VALUE_NOT_NUMBER", "a value must be a number.", "Type the number only, e.g. 27 or 0.45; put the unit in the source note if it helps.")
    s = str(raw).strip()
    if not NUMBER_RE.match(s):
        raise RuleValueError("RULE_VALUE_NOT_NUMBER", f"'{s}' is not a number.",
                             "Type the number only (digits, one decimal point, optional minus sign), in the unit shown next to the field.")
    if re.match(r"^[-+]?\d+$", s):
        return str(int(s))
    f = float(s)
    if not math.isfinite(f):
        raise RuleValueError("RULE_VALUE_NOT_NUMBER", f"'{s}' is not a finite number.", "Type a real number.")
    t = format(Decimal(s), "f").lstrip("+")
    if "." not in t:
        t += ".0"
    t = t.rstrip("0")
    return t + "0" if t.endswith(".") else t


def token_value(tok: str):
    return int(tok) if re.match(r"^-?\d+$", tok) else float(tok)


def bump(version: str, kind: str) -> str:
    major, minor, patch = (int(x) for x in version.split("."))
    if kind == "release":
        return f"{major + 1}.0.0"
    return f"{major}.{minor}.{patch + 1}"


def _set_path(data, path: str, value):
    toks = [int(t[1:-1]) if t.startswith("[") else t for t in re.findall(r"[^.\[\]]+|\[\d+\]", path)]
    node = data
    for t in toks[:-1]:
        node = node[t]
    node[toks[-1]] = value


def _token_span(line: str, col: int) -> tuple[int, int]:
    if col < len(line) and line[col] in "'\"":
        q = line[col]
        end = line.index(q, col + 1)
        return col, end + 1
    m = re.compile(r"[^\s,\]\}#]+").match(line, col)
    if not m:
        raise RuleValueError("RULE_WRITE_MISMATCH", f"no value token at column {col + 1}.", "Report this: the file layout was not understood.", status=500)
    return m.start(), m.end()


def _replace_tokens(lines: list[str], spots: list[tuple[int, int, str]]):
    """spots: (0-based line, col, new text). Applied right to left per line so columns stay valid."""
    for ln, col, new in sorted(spots, key=lambda s: (s[0], -s[1])):
        a, b = _token_span(lines[ln], col)
        lines[ln] = lines[ln][:a] + new + lines[ln][b:]


def _meta_block(lines: list[str]) -> tuple[int, int, int]:
    """(line of 'meta:', last content line of the meta mapping, child indent). 0-based."""
    start = next((i for i, l in enumerate(lines) if re.match(r"^meta:\s*(#.*)?$", l)), None)
    if start is None:
        raise RuleValueError("RULE_FILE_LAYOUT", "the file has no block-style 'meta:' mapping at the top level.",
                             "Write meta as a block mapping (meta: on its own line, keys indented below it).", status=409)
    indent, last = None, start
    for i in range(start + 1, len(lines)):
        s = lines[i]
        if not s.strip():
            continue
        ind = len(s) - len(s.lstrip(" "))
        if ind == 0:
            break
        indent = ind if indent is None else indent
        last = i
    if indent is None:
        raise RuleValueError("RULE_FILE_LAYOUT", "meta has no keys.", "", status=409)
    return start, last, indent


def _yaml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _conf_block(confs: list[dict], indent: int) -> list[str]:
    pad, ipad = " " * indent, " " * (indent + 2)
    out = [f"{pad}value_confirmations:"]
    keys = ("rule", "field", "value", "unit", "source", "entered_by", "entered_at", "change_id")
    for c in confs:
        for j, k in enumerate(keys):
            out.append(f"{ipad}{'- ' if j == 0 else '  '}{k}: {_yaml_str(str(c[k]))}")
    return out


def rewrite(rel: str, text: str, edits: list[tuple[str, str, str]], new_confs: list[dict], *,
            file_version: str | None = None, status: str | None = None, header_note: str | None = None) -> str:
    """Apply value edits [(rule_id, field, token)] and meta changes to `text`; return the new text (verified)."""
    data, tree = parse(text)
    vals = {(v.rule_id, v.field): v for v in catalogue(rel, text)}
    expected = copy.deepcopy(data)
    lines = text.split("\n")
    spots = []
    for rid, field, tok in edits:
        v = vals.get((rid, field))
        if v is None:
            raise RuleValueError("RULE_VALUE_UNKNOWN", f"{rel} has no value '{field}' in rule {rid}.",
                                 "Reload the page: the rule file may have changed.", status=409)
        spots.append((v.line - 1, v.col, tok))
        _set_path(expected, v.path, token_value(tok))
    meta = tree.get("meta")
    if not isinstance(meta, CommentedMap):
        raise RuleValueError("RULE_FILE_LAYOUT", f"{rel} has no meta mapping.", "", status=409)
    if file_version is not None:
        ln, col = meta.lc.value("file_version")
        spots.append((ln, col, file_version))
        expected["meta"]["file_version"] = file_version
    if status is not None:
        ln, col = meta.lc.value("status")
        spots.append((ln, col, status))
        expected["meta"]["status"] = status
    _replace_tokens(lines, spots)

    if new_confs:
        keep = [c for c in (data["meta"].get("value_confirmations") or [])
                if (c["rule"], c["field"]) not in {(n["rule"], n["field"]) for n in new_confs}]
        confs = keep + list(new_confs)
        expected["meta"]["value_confirmations"] = [{k: str(v) for k, v in c.items()} for c in confs]
        start, last, indent = _meta_block(lines)
        if "value_confirmations" in meta:
            cs = next(i for i in range(start + 1, last + 1) if re.match(rf"^ {{{indent}}}value_confirmations:", lines[i]))
            ce = cs
            for i in range(cs + 1, len(lines)):
                s = lines[i]
                if not s.strip():
                    continue
                ind = len(s) - len(s.lstrip(" "))
                if ind > indent or (ind == indent and s.lstrip().startswith("- ")):
                    ce = i
                    continue
                break
            lines[cs:ce + 1] = _conf_block(confs, indent)
        else:
            lines[last + 1:last + 1] = _conf_block(confs, indent)
    if header_note is not None and lines and lines[0].startswith("# PLACEHOLDER EXAMPLE VALUES"):
        lines[0] = header_note
    new_text = "\n".join(lines)
    try:
        got, _ = parse(new_text)
    except YamlSyntaxError as e:
        raise RuleValueError("RULE_WRITE_MISMATCH", f"the rewritten {rel} is not valid YAML ({e.message}, line {e.line}).",
                             "Nothing was written. Report this with the file.", status=500) from None
    if got != expected:
        raise RuleValueError("RULE_WRITE_MISMATCH", f"the rewritten {rel} does not hold exactly the intended values.",
                             "Nothing was written. Report this with the file.", status=500)
    return new_text
