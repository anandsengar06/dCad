"""Validation of the keep-out input a person enters (stored in Design.options['keepout']). Lengths mm, frame X aft, Y starboard, Z up."""
from __future__ import annotations

import math
import re
from typing import Any

from . import KeepoutError
from dronecad.rules.keepout_model import SOURCE_KINDS

IDENT = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_ITEMS, MAX_COORD, MAX_SIZE = 100, 100_000.0, 20_000.0


def empty() -> dict:
    return {"antennas": [], "sources": [], "point_mass_kinds": {}, "antenna_kinds": {}}


def is_empty(inp: dict | None) -> bool:
    return not inp or not (inp.get("antennas") or inp.get("sources") or inp.get("point_mass_kinds") or inp.get("antenna_kinds"))


def _bad(path: str, msg: str, hint: str = "") -> KeepoutError:
    return KeepoutError("KEEPOUT_INPUT_INVALID", f"{path}: {msg}", hint, 422)


def _vec(v: Any, path: str, lo: float, hi: float, strict_lo: bool = False) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise _bad(path, "must be [x, y, z] in mm.", "Frame: X aft, Y starboard, Z up.")
    out = []
    for i, c in enumerate(v):
        if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(float(c)):
            raise _bad(f"{path}[{i}]", f"must be a number, got {c!r}.")
        c = float(c)
        if c > hi or (c <= lo if strict_lo else c < lo):
            raise _bad(f"{path}[{i}]", f"{c:g} is outside the allowed range ({'>' if strict_lo else '>='} {lo:g} and <= {hi:g} mm).")
        out.append(round(c, 3))
    return out


def _item(raw: Any, path: str, kinds: tuple, kind_label: str, ids: set) -> dict:
    if not isinstance(raw, dict):
        raise _bad(path, "must be an object.")
    extra = sorted(set(raw) - {"id", "name", "kind", "center_mm", "size_mm", "note"})
    if extra:
        raise _bad(path, f"unknown field(s) {', '.join(extra)}.", "Allowed: id, name, kind, center_mm, size_mm, note.")
    i = raw.get("id")
    if not isinstance(i, str) or not IDENT.match(i):
        raise _bad(f"{path}.id", f"{i!r} is not a valid id.", "Lower-case letters, digits and underscores, starting with a letter (max 40).")
    if i in ids:
        raise _bad(f"{path}.id", f"id '{i}' is used twice.")
    ids.add(i)
    k = raw.get("kind")
    if k not in kinds:
        raise _bad(f"{path}.kind", f"'{k}' is not a {kind_label} kind.", f"Use one of: {', '.join(kinds)}.")
    name = " ".join(str(raw.get("name") or "").split())
    if not 1 <= len(name) <= 80:
        raise _bad(f"{path}.name", "must be 1-80 characters.")
    note = " ".join(str(raw.get("note") or "").split())
    if len(note) > 300:
        raise _bad(f"{path}.note", "must be at most 300 characters.")
    return {"id": i, "name": name, "kind": k, "center_mm": _vec(raw.get("center_mm"), f"{path}.center_mm", -MAX_COORD, MAX_COORD),
            "size_mm": _vec(raw.get("size_mm"), f"{path}.size_mm", 0, MAX_SIZE, strict_lo=True), "note": note}


def parse_input(raw: Any, rs=None) -> dict:
    if raw is None:
        return empty()
    if not isinstance(raw, dict):
        raise _bad("keepout", "must be an object with antennas, sources, point_mass_kinds and antenna_kinds.")
    extra = sorted(set(raw) - {"antennas", "sources", "point_mass_kinds", "antenna_kinds"})
    if extra:
        raise _bad("keepout", f"unknown field(s) {', '.join(extra)}.")
    kf = getattr(rs, "keepout", None) if rs is not None else None
    ant_kinds = tuple(k.id for k in kf.antennas.kinds) if kf is not None else ("gps", "rf_link", "video", "other")
    out = empty()
    for key, kinds, label in (("antennas", ant_kinds, "antenna"), ("sources", SOURCE_KINDS, "source")):
        lst = raw.get(key) or []
        if not isinstance(lst, list) or len(lst) > MAX_ITEMS:
            raise _bad(key, f"must be a list of at most {MAX_ITEMS} items.")
        ids: set[str] = set()
        out[key] = [_item(x, f"{key}[{i}]", kinds, label, ids) for i, x in enumerate(lst)]
    pm = raw.get("point_mass_kinds") or {}
    if not isinstance(pm, dict) or len(pm) > 200:
        raise _bad("point_mass_kinds", "must be an object {point mass name: source kind or 'ignore'}.")
    for k in sorted(pm):
        if pm[k] not in SOURCE_KINDS + ("ignore",):
            raise _bad(f"point_mass_kinds['{k}']", f"'{pm[k]}' is not a source kind.", f"Use one of: {', '.join(SOURCE_KINDS)}, ignore.")
        out["point_mass_kinds"][str(k)] = pm[k]
    ak = raw.get("antenna_kinds") or {}
    if not isinstance(ak, dict) or len(ak) > 200:
        raise _bad("antenna_kinds", "must be an object {part number of an installed antenna: antenna kind}.")
    for k in sorted(ak):
        if ak[k] not in ant_kinds:
            raise _bad(f"antenna_kinds['{k}']", f"'{ak[k]}' is not an antenna kind.", f"Use one of: {', '.join(ant_kinds)}.")
        out["antenna_kinds"][str(k)] = ak[k]
    return out
