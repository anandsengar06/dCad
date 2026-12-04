"""Validation and normalisation of the harness input a person enters (stored in Design.options['harness']).

The input is plain JSON so it travels with the design version (new versions copy it) and into the package. Nothing is guessed: a missing
number stays null and is reported by the report; a malformed entry is refused with the exact path (HARNESS_INPUT_INVALID, 422).
Lengths mm, currents A, voltages V. Frame: X aft, Y starboard, Z up (same as the design and the point masses).
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

from . import HarnessError
from dronecad.rules.harness_model import LINK_KINDS

NODE_KINDS: tuple[str, ...] = ("battery", "power_module", "esc", "motor", "flight_controller", "payload", "servo", "antenna", "gps", "strobe", "other")
SOURCE_TYPES: tuple[str, ...] = ("user", "component", "point_mass", "payload_interface")
MAX_NODES, MAX_LINKS, MAX_CHANNELS, MAX_CONNECTORS_PER_NODE, MAX_VIA, MAX_POINTS = 200, 500, 100, 16, 20, 50
MAX_COORD_MM = 100_000.0
IDENT = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
TOP_KEYS = {"settings", "nodes", "channels", "links", "pinouts"}


def empty() -> dict:
    return {"settings": {"nominal_voltage_v": None}, "nodes": [], "channels": [], "links": [], "pinouts": {}}


def is_empty(inp: dict | None) -> bool:
    return not inp or not (inp.get("nodes") or inp.get("links") or inp.get("pinouts") or inp.get("channels"))


def _bad(path: str, msg: str, hint: str = "") -> HarnessError:
    return HarnessError("HARNESS_INPUT_INVALID", f"{path}: {msg}", hint, 422)


def _num(v: Any, path: str, lo: float, hi: float, *, strict_lo: bool = False, unit: str = "") -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise _bad(path, f"must be a number, got {v!r}.", f"Enter a plain number{(' in ' + unit) if unit else ''}.")
    v = float(v)
    if v > hi or (v <= lo if strict_lo else v < lo):
        raise _bad(path, f"{v:g} is outside the allowed range ({'>' if strict_lo else '>='} {lo:g} and <= {hi:g}).", "Check the unit: lengths are mm, currents A, voltages V.")
    return v


def _num_or_none(v: Any, path: str, lo: float, hi: float, *, strict_lo: bool = False, unit: str = "") -> Optional[float]:
    return None if v is None else _num(v, path, lo, hi, strict_lo=strict_lo, unit=unit)


def _vec(v: Any, path: str) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise _bad(path, "must be [x, y, z] in mm.", "Frame: X aft, Y starboard, Z up.")
    return [round(_num(c, f"{path}[{i}]", -MAX_COORD_MM, MAX_COORD_MM, unit="mm"), 3) for i, c in enumerate(v)]


def _ident(v: Any, path: str) -> str:
    if not isinstance(v, str) or not IDENT.match(v):
        raise _bad(path, f"{v!r} is not a valid id.", "Ids are lower-case letters, digits and underscores, starting with a letter (max 40), e.g. bat1 or esc_front.")
    return v


def _text(v: Any, path: str, lo: int, hi: int, required: bool = True) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise _bad(path, "must be text.")
    v = " ".join(v.split())
    if (required and len(v) < lo) or len(v) > hi:
        raise _bad(path, f"must be {lo}-{hi} characters.")
    return v


def _only(d: dict, allowed: set, path: str) -> None:
    extra = sorted(set(d) - allowed)
    if extra:
        raise _bad(path, f"unknown field(s) {', '.join(extra)}.", f"Allowed: {', '.join(sorted(allowed))}.")


def parse_input(raw: Any, rs=None) -> dict:
    """Validate and normalise. `rs` (a rule set) lets connector ids, wire classes and the pin limit be checked; without it only the structure is."""
    if raw is None:
        return empty()
    if not isinstance(raw, dict):
        raise _bad("harness", "must be an object with settings, nodes, channels, links and pinouts.")
    _only(raw, TOP_KEYS, "harness")
    har = getattr(rs, "harness", None) if rs is not None else None
    cons = getattr(rs, "connectors", None) if rs is not None else None
    max_pins = har.pinout.max_pins_per_connector_count if har is not None else 1000
    out = empty()
    st = raw.get("settings") or {}
    if not isinstance(st, dict):
        raise _bad("settings", "must be an object.")
    _only(st, {"nominal_voltage_v"}, "settings")
    out["settings"]["nominal_voltage_v"] = _num_or_none(st.get("nominal_voltage_v"), "settings.nominal_voltage_v", 0, 1000, strict_lo=True, unit="V")

    nodes = raw.get("nodes") or []
    if not isinstance(nodes, list) or len(nodes) > MAX_NODES:
        raise _bad("nodes", f"must be a list of at most {MAX_NODES} nodes.")
    ids: set[str] = set()
    conn_ids: dict[str, set[str]] = {}
    for i, n in enumerate(nodes):
        p = f"nodes[{i}]"
        if not isinstance(n, dict):
            raise _bad(p, "must be an object.")
        _only(n, {"id", "name", "kind", "position_mm", "source", "connectors", "note"}, p)
        nid = _ident(n.get("id"), f"{p}.id")
        if nid in ids:
            raise _bad(f"{p}.id", f"node id '{nid}' is used twice.", "Node ids must be unique.")
        ids.add(nid)
        kind = n.get("kind") or "other"
        if kind not in NODE_KINDS:
            raise _bad(f"{p}.kind", f"'{kind}' is not a node kind.", f"Use one of: {', '.join(NODE_KINDS)}.")
        src = n.get("source")
        if src is not None:
            if not isinstance(src, dict):
                raise _bad(f"{p}.source", "must be {type, ref}.")
            _only(src, {"type", "ref"}, f"{p}.source")
            if src.get("type") not in SOURCE_TYPES:
                raise _bad(f"{p}.source.type", f"must be one of {', '.join(SOURCE_TYPES)}.")
            src = {"type": src["type"], "ref": _text(src.get("ref"), f"{p}.source.ref", 0, 120, required=False)}
        conns = n.get("connectors") or []
        if not isinstance(conns, list) or len(conns) > MAX_CONNECTORS_PER_NODE:
            raise _bad(f"{p}.connectors", f"must be a list of at most {MAX_CONNECTORS_PER_NODE} connectors.")
        cl, cids = [], set()
        for j, c in enumerate(conns):
            q = f"{p}.connectors[{j}]"
            if not isinstance(c, dict):
                raise _bad(q, "must be an object.")
            _only(c, {"id", "connector_id", "label", "offset_mm"}, q)
            cid = _ident(c.get("id"), f"{q}.id")
            if cid in cids:
                raise _bad(f"{q}.id", f"connector id '{cid}' is used twice on node '{nid}'.")
            cids.add(cid)
            catalogue_id = c.get("connector_id")
            if catalogue_id is not None:
                catalogue_id = _text(catalogue_id, f"{q}.connector_id", 1, 64)
                if cons is not None and cons.connector(catalogue_id) is None:
                    raise HarnessError("HARNESS_CONNECTOR_UNKNOWN", f"{q}.connector_id: '{catalogue_id}' is not in the connector catalogue (connectors.yaml).",
                                       f"Known: {', '.join(x.id for x in cons.connectors)}. Leave it empty for a connector that is not in the catalogue (it is then reported as unknown).", 422)
            cl.append({"id": cid, "connector_id": catalogue_id, "label": _text(c.get("label"), f"{q}.label", 0, 80, required=False),
                       "offset_mm": None if c.get("offset_mm") is None else _vec(c["offset_mm"], f"{q}.offset_mm")})
        conn_ids[nid] = cids
        out["nodes"].append({"id": nid, "name": _text(n.get("name"), f"{p}.name", 1, 80), "kind": kind,
                             "position_mm": None if n.get("position_mm") is None else _vec(n["position_mm"], f"{p}.position_mm"),
                             "source": src, "connectors": cl, "note": _text(n.get("note"), f"{p}.note", 0, 300, required=False)})

    chans = raw.get("channels") or []
    if not isinstance(chans, list) or len(chans) > MAX_CHANNELS:
        raise _bad("channels", f"must be a list of at most {MAX_CHANNELS} channels.")
    chan_ids: set[str] = set()
    for i, c in enumerate(chans):
        p = f"channels[{i}]"
        if not isinstance(c, dict):
            raise _bad(p, "must be an object.")
        _only(c, {"id", "name", "points_mm", "source"}, p)
        cid = _ident(c.get("id"), f"{p}.id")
        if cid in chan_ids:
            raise _bad(f"{p}.id", f"channel id '{cid}' is used twice.")
        chan_ids.add(cid)
        pts = c.get("points_mm")
        if not isinstance(pts, list) or not 2 <= len(pts) <= MAX_POINTS:
            raise _bad(f"{p}.points_mm", f"must be a list of 2 to {MAX_POINTS} points [x, y, z] along the channel (start to end).")
        out["channels"].append({"id": cid, "name": _text(c.get("name"), f"{p}.name", 1, 80), "points_mm": [_vec(q, f"{p}.points_mm[{k}]") for k, q in enumerate(pts)],
                                "source": _text(c.get("source"), f"{p}.source", 0, 120, required=False)})

    links = raw.get("links") or []
    if not isinstance(links, list) or len(links) > MAX_LINKS:
        raise _bad("links", f"must be a list of at most {MAX_LINKS} links.")
    link_ids: set[str] = set()
    for i, l in enumerate(links):
        p = f"links[{i}]"
        if not isinstance(l, dict):
            raise _bad(p, "must be an object.")
        _only(l, {"id", "name", "kind", "from", "to", "current_a", "voltage_v", "conductors_count", "via", "length_override_mm", "wire_class", "note"}, p)
        lid = _ident(l.get("id"), f"{p}.id")
        if lid in link_ids:
            raise _bad(f"{p}.id", f"link id '{lid}' is used twice.")
        link_ids.add(lid)
        kind = l.get("kind") or "power"
        if kind not in LINK_KINDS:
            raise _bad(f"{p}.kind", f"'{kind}' is not a link kind.", f"Use one of: {', '.join(LINK_KINDS)}.")
        ends = {}
        for side in ("from", "to"):
            e = l.get(side)
            if not isinstance(e, dict):
                raise _bad(f"{p}.{side}", "must be {node, connector}.")
            _only(e, {"node", "connector"}, f"{p}.{side}")
            nid, cid = e.get("node"), e.get("connector")
            if nid not in ids:
                raise _bad(f"{p}.{side}.node", f"node '{nid}' does not exist.", "Add the node first, or fix the id.")
            if cid is not None and cid not in conn_ids[nid]:
                raise _bad(f"{p}.{side}.connector", f"node '{nid}' has no connector '{cid}'.", "Add the connector to the node, or leave it empty for a bare end.")
            ends[side] = {"node": nid, "connector": cid}
        if ends["from"] == ends["to"]:
            raise _bad(p, "both ends are the same node connector.", "A link joins two different ends.")
        via = l.get("via") or []
        if not isinstance(via, list) or len(via) > MAX_VIA:
            raise _bad(f"{p}.via", f"must be a list of at most {MAX_VIA} waypoints or channels.")
        vl = []
        for k, v in enumerate(via):
            q = f"{p}.via[{k}]"
            if not isinstance(v, dict) or len(v) != 1 or next(iter(v)) not in ("channel", "point_mm"):
                raise _bad(q, "must be {\"channel\": id} or {\"point_mm\": [x, y, z]}.")
            if "channel" in v:
                if v["channel"] not in chan_ids:
                    raise _bad(f"{q}.channel", f"channel '{v['channel']}' does not exist.", "Add the channel first, or fix the id.")
                vl.append({"channel": v["channel"]})
            else:
                vl.append({"point_mm": _vec(v["point_mm"], f"{q}.point_mm")})
        wc = l.get("wire_class")
        if wc is not None:
            wc = _ident(wc, f"{p}.wire_class")
            if har is not None and har.wire.get(wc) is None:
                raise HarnessError("HARNESS_WIRE_CLASS_UNKNOWN", f"{p}.wire_class: '{wc}' is not a wire class of {har.wire.rule_id}.",
                                   f"Known: {', '.join(c.id for c in har.wire.classes)}. Leave it empty to let the rules select one.", 422)
        cc = l.get("conductors_count")
        if cc is not None:
            if isinstance(cc, bool) or not isinstance(cc, int) or not 1 <= cc <= 64:
                raise _bad(f"{p}.conductors_count", "must be a whole number from 1 to 64 (or empty for the rule default).")
        out["links"].append({"id": lid, "name": _text(l.get("name"), f"{p}.name", 1, 80), "kind": kind, "from": ends["from"], "to": ends["to"],
                             "current_a": _num_or_none(l.get("current_a"), f"{p}.current_a", 0, 5000, unit="A"),
                             "voltage_v": _num_or_none(l.get("voltage_v"), f"{p}.voltage_v", 0, 1000, strict_lo=True, unit="V"),
                             "conductors_count": cc, "via": vl,
                             "length_override_mm": _num_or_none(l.get("length_override_mm"), f"{p}.length_override_mm", 0, 100000, strict_lo=True, unit="mm"),
                             "wire_class": wc, "note": _text(l.get("note"), f"{p}.note", 0, 300, required=False)})

    pins = raw.get("pinouts") or {}
    if not isinstance(pins, dict):
        raise _bad("pinouts", "must be an object keyed by 'node/connector'.")
    for key in sorted(pins):
        p = f"pinouts['{key}']"
        nid, _, cid = str(key).partition("/")
        if nid not in conn_ids or cid not in conn_ids.get(nid, ()):
            raise _bad(p, f"'{key}' is not a node/connector of this harness.", "Keys look like bat1/main (node id, slash, connector id).")
        rows = pins[key]
        if not isinstance(rows, list) or len(rows) > max_pins:
            raise _bad(p, f"must be a list of at most {max_pins} pin rows (HAR-PIN-001).")
        seen: set[str] = set()
        norm = []
        for j, r in enumerate(rows):
            q = f"{p}[{j}]"
            if not isinstance(r, dict):
                raise _bad(q, "must be {pin, signal, link?, note?}.")
            _only(r, {"pin", "signal", "link", "note"}, q)
            pin = _text(r.get("pin"), f"{q}.pin", 1, 16)
            if pin.lower() in seen:
                raise _bad(f"{q}.pin", f"pin '{pin}' is listed twice for {key}.", "One row per pin.")
            seen.add(pin.lower())
            lk = r.get("link")
            if lk is not None and lk not in link_ids:
                raise _bad(f"{q}.link", f"link '{lk}' does not exist.", "Leave it empty, or use a link id of this harness.")
            norm.append({"pin": pin, "signal": _text(r.get("signal"), f"{q}.signal", 1, 60), "link": lk, "note": _text(r.get("note"), f"{q}.note", 0, 120, required=False)})
        out["pinouts"][key] = norm
    return out


# ------------------------------------------------------------------ pinout import (CSV / XLSX rows)
PIN_COLUMNS = ("node", "connector", "pin", "signal", "link", "note")


def parse_pin_rows(rows: list[list], inp: dict, rs=None, max_errors: int = 200) -> dict:
    """Header row + data rows -> {pinouts, errors, rows_read}. All-or-nothing: any problem means nothing is returned (errors name row and column).
    Nothing is invented: a pin without a signal is an error."""
    errors: list[dict] = []

    def err(row, col, code, msg, hint=""):
        if len(errors) < max_errors:
            errors.append({"row": row, "column": col, "code": code, "message": msg, "hint": hint})

    if not rows:
        err(1, "", "FILE_EMPTY", "The file has no header row.", f"Columns: {', '.join(PIN_COLUMNS)}.")
        return {"pinouts": {}, "errors": errors, "rows_read": 0}
    head = [re.sub(r"[\s-]+", "_", str("" if h is None else h).strip().lower()) for h in rows[0]]
    for c in ("node", "connector", "pin", "signal"):
        if c not in head:
            err(1, c, "COLUMN_MISSING", f"Required column '{c}' is missing.", f"Columns: {', '.join(PIN_COLUMNS)}.")
    for c in head:
        if c and c not in PIN_COLUMNS:
            err(1, c, "COLUMN_UNKNOWN", f"Unknown column '{c}'.", f"Allowed: {', '.join(PIN_COLUMNS)}.")
    if errors:
        return {"pinouts": {}, "errors": errors, "rows_read": 0}
    conn_ids = {n["id"]: {c["id"] for c in n["connectors"]} for n in inp["nodes"]}
    link_ids = {l["id"] for l in inp["links"]}
    har = getattr(rs, "harness", None) if rs is not None else None
    max_pins = har.pinout.max_pins_per_connector_count if har is not None else 1000
    out: dict[str, list] = {}
    n = 0
    for i, raw in enumerate(rows[1:], start=2):
        cells = {c: " ".join(str("" if (j >= len(raw) or raw[j] is None) else (int(raw[j]) if isinstance(raw[j], float) and raw[j].is_integer() else raw[j])).split()) for j, c in enumerate(head) if c}
        if not any(cells.values()):
            continue
        n += 1
        node, conn, pin, sig = cells.get("node", ""), cells.get("connector", ""), cells.get("pin", ""), cells.get("signal", "")
        e0 = len(errors)
        if node not in conn_ids:
            err(i, "node", "NODE_UNKNOWN", f"node '{node}' is not in this harness.", "Add the node on the Harness tab first, or fix the id.")
        elif conn not in conn_ids[node]:
            err(i, "connector", "CONNECTOR_NOT_ON_NODE", f"node '{node}' has no connector '{conn}'.", "Add the connector to the node first, or fix the id.")
        if not pin or len(pin) > 16:
            err(i, "pin", "PIN_INVALID", "pin must be 1-16 characters.", "e.g. 1, 2, A, +, GND.")
        if not sig or len(sig) > 60:
            err(i, "signal", "SIGNAL_MISSING", "signal must be 1-60 characters; DroneCAD never invents a signal name.", "Enter the signal of this pin, e.g. VBAT+.")
        lk = cells.get("link") or None
        if lk is not None and lk not in link_ids:
            err(i, "link", "LINK_UNKNOWN", f"link '{lk}' is not in this harness.", "Leave it empty or use a link id.")
        if len(cells.get("note", "")) > 120:
            err(i, "note", "NOTE_TOO_LONG", "note is longer than 120 characters.", "Shorten it.")
        if len(errors) == e0:
            key = f"{node}/{conn}"
            lst = out.setdefault(key, [])
            if any(r["pin"].lower() == pin.lower() for r in lst):
                err(i, "pin", "PIN_DUPLICATE", f"pin '{pin}' appears twice for {key}.", "One row per pin.")
            elif len(lst) >= max_pins:
                err(i, "pin", "TOO_MANY_PINS", f"{key} has more than {max_pins} pins (HAR-PIN-001).", "Split the connector.")
            else:
                lst.append({"pin": pin, "signal": sig, "link": lk, "note": cells.get("note", "")})
    return {"pinouts": out if not errors else {}, "errors": errors, "rows_read": n}
