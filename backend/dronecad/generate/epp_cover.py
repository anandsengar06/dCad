"""Standard EPP access covers (rule EPP-CVR-001, epp.yaml cover_family).

A plant moulding thousands of EPP aircraft wants a few cover tools, not one per pocket. The pocket's own cover is the push-fit pocket
footprint; with this rule the smallest standard opening (by area, then size; turned 90 degrees when the rule allows) that
  1. exposes the whole pocket (both sides at least the pocket footprint), and
  2. keeps the foam rules for the larger opening (inside the section, the root / tip wall, the spar channel wall, other pockets, and a lower
     surface no higher than under the pocket so the cover keeps its thickness),
is used: the access opening is enlarged to it and the cover made at that size. This is reported as a finding (which standard and why);
when no standard fits, the pocket keeps its own cover and a WARN lists why each candidate was refused. Never silent.
"""
from __future__ import annotations


def cover_family_rule(rs):
    e = getattr(rs, "epp", None)
    return getattr(e, "cover_family", None) if e is not None else None


def candidates(rule) -> list[tuple[float, float, bool]]:
    """(chordwise, spanwise, turned) candidates, smallest first, deterministic."""
    out = []
    for a, b in rule.sizes_mm:
        out.append((float(a), float(b), False))
        if rule.allow_rotation and a != b:
            out.append((float(b), float(a), True))
    return sorted(set(out), key=lambda c: (c[0] * c[1], c[0], c[1], c[2]))


def pick_standard_cover(rule, need_x: float, need_y: float, check) -> tuple[dict | None, list[str]]:
    """check(size_x, size_y) -> None when that opening keeps the foam rules, else the reason. Returns (choice, reasons for refused sizes)."""
    reasons = []
    for sx, sy, turned in candidates(rule):
        name = f"{sx:g} x {sy:g} mm" + (" (turned 90 deg)" if turned else "")
        if sx < need_x - 1e-9 or sy < need_y - 1e-9:
            continue
        why = check(sx, sy)
        if why is None:
            return {"size_mm": [sx, sy], "turned": turned, "name": name}, reasons
        reasons.append(f"{name}: {why}")
    if not reasons:
        biggest = max(rule.sizes_mm, key=lambda s: s[0] * s[1])
        reasons.append(f"the pocket opening {need_x:.1f} x {need_y:.1f} mm is larger than every standard cover (largest {biggest[0]:g} x {biggest[1]:g} mm)")
    return None, reasons
