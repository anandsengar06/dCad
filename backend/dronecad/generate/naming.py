"""Plain-language names and a numbered hierarchy for every part.

part_no (WNG-001-R03F) stays the stable engineering identifier: it is stored, traced to rules and used in files.
This module adds what a person reads: a label ("Rib 3, front half"), the assembly it belongs to ("Wing"), a sub-group
("Structure", "Joints and hardware", "Wing strobe") and an item number (1.1.3) that follows the order the parts go together.
It only reads part_no, kind and name, so it works for every build method without touching the generators.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

ASSEMBLY = {"ASM": "Airframe", "WNG": "Wing", "FUS": "Fuselage", "HTL": "Horizontal tail", "HST": "Horizontal tail", "VTL": "Vertical tail", "VST": "Vertical tail", "CSF": "Control surface"}
ASSEMBLY_ORDER = ["ASM", "WNG", "FUS", "HTL", "HST", "VTL", "VST", "CSF"]
STRUCT, HARDWARE = "Structure", "Joints and hardware"


@dataclass(frozen=True)
class Named:
    part_no: str
    label: str
    assembly: str
    subgroup: str
    item: str          # "1.2.3"
    sub_item: str      # "1.2"
    asm_item: str      # "1"
    order: tuple


def _split(part_no: str):
    m = re.match(r"^([A-Z]+)-(\d+)-(.*)$", part_no)
    return (m.group(1), m.group(2), m.group(3)) if m else (part_no.split("-")[0], "", part_no)


def _nat(s: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s))


def describe(parts, port_of: dict | None = None) -> dict[str, Named]:
    """parts: iterable of objects with .part_no, .kind, .name. Returns {part_no: Named}.
    port_of: {port part no: starboard part no} for handed port parts (generate/handed.py, WI-HAND-001) listed among `parts`: a port
    part is named like its starboard twin + ", port (left)", numbered right after it, and the twin gets ", starboard (right)"."""
    parts = list(parts)
    port_of = {k: v for k, v in (port_of or {}).items() if k != v}
    by_no = {p.part_no: p for p in parts}
    twins = {v for k, v in port_of.items() if k in by_no and v in by_no}
    comp_label: dict[tuple, str] = {}                  # (prefix, tag) -> "Wing strobe"
    cs_label: dict[tuple, str] = {}                    # (prefix, "01") -> "Aileron"
    for p in parts:
        if p.part_no in port_of:
            continue
        pre, _n, rest = _split(p.part_no)
        if p.kind == "component" and re.fullmatch(r"[A-Z]{3}\d+", rest):
            comp_label[(pre, rest)] = re.sub(r"\s*\(.*\)\s*$", "", p.name).strip() or rest
        m = re.fullmatch(r"CS(\d+)(?:-[A-Z0-9]+)?", rest) or re.fullmatch(r"HF(\d+)", rest)
        if m:
            q = re.search(r"'([^']+)'", p.name)
            if q or (pre, m.group(1)) not in cs_label:
                cs_label[(pre, m.group(1))] = q.group(1) if q else f"Control surface {int(m.group(1))}"

    raw = []      # (part, assembly_code, assembly_name, subgroup, subgroup_rank, label, sort_key)
    for p0 in parts:
        side = 1 if p0.part_no in port_of and port_of[p0.part_no] in by_no else 0
        p = by_no[port_of[p0.part_no]] if side else p0         # a handed port part is classified as its starboard twin
        pre, _n, rest = _split(p.part_no)
        asm = ASSEMBLY.get(pre, pre)
        sub, rank, label, key = STRUCT, 0, None, (9, _nat(rest))
        if (m := re.fullmatch(r"S(\d+)", rest)):
            label, key = f"{asm} segment {int(m.group(1))}", (0, int(m.group(1)))
        elif rest == "TIP":                                              # generated wingtip printed as its own part (winglets.yaml WGL-MFG-001)
            label, key = "Wingtip", (0, 10 ** 6)
        elif rest == "SPAR":
            label, key = "Spar tube", (1, 0)
        elif rest == "SLV":
            label, key = "Spar sleeve", (1, 1)
        elif rest in ("SKU", "SKL"):
            label, key = ("Upper skin" if rest == "SKU" else "Lower skin"), (2, rest)
        elif rest in ("SHU", "SHL", "SHP", "SHS"):                      # EPP moulded shells (epp_moulded method)
            label = {"SHU": "Upper foam shell", "SHL": "Lower foam shell", "SHP": "Left foam shell", "SHS": "Right foam shell"}[rest]
            key = (2, {"SHL": 0, "SHU": 1, "SHP": 0, "SHS": 1}[rest])
        elif rest == "RFT":
            sub, rank, label, key = HARDWARE, 1, "Root fitting", (5, 0)
        elif rest in ("CPU", "CPL"):
            label, key = ("Rear spar cap, upper" if rest == "CPU" else "Rear spar cap, lower"), (3, rest)
        elif rest == "WEB":
            label, key = "Rear spar web", (3, "WEB")
        elif (m := re.fullmatch(r"R(\d+)([FA]?)", rest)):
            n, half = int(m.group(1)), m.group(2)
            plywood = p.name.lower().startswith("plywood")
            label = ("Plywood rib " if plywood else "Rib ") + str(n) + {"F": ", front half", "A": ", aft half", "": ""}[half]
            key = (4, n, half)
        elif (m := re.fullmatch(r"F(\d+)", rest)):
            label, key = f"Foam core {int(m.group(1))}", (5, int(m.group(1)))
        elif (m := re.fullmatch(r"PIN(\d+)", rest)):
            sub, rank, label, key = HARDWARE, 1, f"Alignment pin {int(m.group(1))}", (0, int(m.group(1)))
        elif (m := re.fullmatch(r"DWL(\d+)", rest)):
            sub, rank, label, key = HARDWARE, 1, f"Dowel pin {int(m.group(1))}", (1, int(m.group(1)))
        elif (m := re.fullmatch(r"BLT(\d+)", rest)):
            sub, rank, label, key = HARDWARE, 1, f"{asm} bolt {int(m.group(1))}", (2, int(m.group(1)))
        elif (m := re.fullmatch(r"INS(\d+)", rest)):
            sub, rank, label, key = HARDWARE, 1, f"Thread insert {int(m.group(1))}", (3, int(m.group(1)))
        elif (m := re.fullmatch(r"QR(\d+)", rest)):
            n = int(m.group(1))
            sub, rank, label, key = HARDWARE, 1, ("Root quick-release pin" if n == 0 else f"Quick-release pin, joint {n}"), (4, n)
        elif (m := re.fullmatch(r"ACC(\d+)(-SCR)?", rest)):
            sub, rank = "Access hatch", 90
            label, key = ("Access hatch screws" if m.group(2) else "Access hatch cover"), (0 if not m.group(2) else 1,)
        elif (m := re.fullmatch(r"CS(\d+)(?:-(PIN|CAP|PRD|HRN|NOS|HF\d+|SKU|SKL|RE\d+|[A-Z0-9]+))?|HF(\d+)", rest)):
            idx = m.group(1) or m.group(3)
            nm = cs_label.get((pre, idx), f"Control surface {int(idx)}")
            sub, rank = nm, 70 + int(idx)
            sx = m.group(2) or ("HF" if m.group(3) else None)
            names = {"PIN": "hinge pin", "CAP": "hinge pin snap cap", "PRD": "pushrod", "PGT": "pushrod guide tube", "HRN": "control horn", "NOS": "round nose", "SKU": "upper skin", "SKL": "lower skin"}
            if sx is None:
                label = nm
            elif sx in names:
                label = f"{nm}: {names[sx]}"
            elif sx.startswith("HF"):
                label = f"{nm}: hinge fitting"
            elif re.fullmatch(r"R\d+", sx):
                label = f"{nm}: rib {int(sx[1:])}"
            elif sx.startswith("RE"):
                label = f"{nm}: end rib {int(sx[2:] or 0)}"
            else:
                label = f"{nm}: {sx.lower()}"
            key = ({None: 0, "SKU": 1, "SKL": 2, "NOS": 3, "HF": 4, "PIN": 5, "CAP": 6, "HRN": 7, "PRD": 8, "PGT": 8.5}.get(sx, 4 if (sx or "").startswith("HF") else 9), sx or ""),
        elif (m := re.fullmatch(r"(?:HCH|HDB)?([A-Z]{3}\d+)(?:-(SCR|RSC))?", rest)) and (pre, m.group(1)) in comp_label:
            tag, nm = m.group(1), comp_label[(pre, m.group(1))]
            sub, rank = nm, 20 + sum(ord(c) for c in tag) % 40
            if rest.startswith("HCH"):
                label, key = f"{nm}: {'pocket cover' if p.name.startswith('Access cover for') else 'hatch cover'}", (1,)
            elif rest.startswith("HDB"):
                label, key = f"{nm}: hatch reinforcing ring", (2,)
            elif m.group(2) == "RSC":
                label, key = f"{nm}: hatch screws", (3,)
            elif m.group(2) == "SCR":
                label, key = f"{nm}: mounting screws", (4,)
            else:
                label, key = nm, (0,)
        else:
            label = re.sub(r"\s+", " ", p.name).strip() or p.part_no
        if side:
            label += ", port (left)"
        elif p.part_no in twins:
            label += ", starboard (right)"
        raw.append((p0, pre, asm, sub, rank, label, (key, side)))

    # numbering: assemblies in a fixed order, sub-groups by rank then name, parts by key
    asm_codes = sorted({r[1] for r in raw}, key=lambda c: (ASSEMBLY_ORDER.index(c) if c in ASSEMBLY_ORDER else 99, c))
    out: dict[str, Named] = {}
    for ai, code in enumerate(asm_codes, 1):
        rows = [r for r in raw if r[1] == code]
        subs = sorted({(r[4], r[3]) for r in rows})
        for si, (rank, sub) in enumerate(subs, 1):
            items = sorted([r for r in rows if r[3] == sub], key=lambda r: (r[6], r[0].part_no))
            for ii, r in enumerate(items, 1):
                out[r[0].part_no] = Named(r[0].part_no, r[5], r[2], sub, f"{ai}.{si}.{ii}", f"{ai}.{si}", str(ai), (ai, si, ii))
    return out
