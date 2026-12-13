"""Unit handling. Rule files carry units in field names; internally everything is canonical SI.

Suffix -> (SI suffix, multiplier). Lengths -> m, mass -> kg, stress -> Pa, angle -> rad.
"""
from __future__ import annotations

import math

# suffix -> (si_suffix, factor to multiply the file value by)
_SI: dict[str, tuple[str, float]] = {
    "_mm": ("_m", 1e-3),
    "_m": ("_m", 1.0),
    "_g": ("_kg", 1e-3),
    "_kg": ("_kg", 1.0),
    "_kg_m3": ("_kg_m3", 1.0),
    "_mpa": ("_pa", 1e6),
    "_gpa": ("_pa", 1e9),
    "_deg": ("_rad", math.pi / 180.0),
    "_n": ("_n", 1.0),
    "_s": ("_s", 1.0),
    "_h": ("_s", 3600.0),
    "_weeks": ("_s", 604800.0),
    "_n_m": ("_n_m", 1.0),          # torque, newton metres (work instructions)
    "_mm3_per_s": ("_m3_per_s", 1e-9),          # material removal rate (CNC cutting data)
    "_mm2_per_s": ("_m2_per_s", 1e-6),          # finishing area rate (CNC cutting data)
    "_mm_per_min": ("_m_per_s", 1e-3 / 60.0),   # feed (CNC cutting data)
    "_m_per_min": ("_m_per_s", 1.0 / 60.0),     # cutting speed (CNC cutting data)
    "_m_per_s": ("_m_per_s", 1.0),              # air speed (wingtip cruise estimate)
}
# Legal suffixes that are explicit but not converted to SI (money; DFM cost rules). The currency is EUR by convention.
_NON_SI = ("_eur", "_eur_per_h", "_eur_per_kg", "_eur_per_m2",
           # electrical / flow quantities of the connector, battery and fit-check rules (kept in the file unit, not converted)
           "_a", "_v", "_mohm", "_mah", "_g_per_m", "_cm3_per_h", "_g_per_h",
           # vacuum casting: mixing-cup volume and minimum cut cross-section (kept in the file unit)
           "_cm3", "_mm2")
# Dimensionless suffixes that are legal on numeric field names.
_UNITLESS = ("_pct", "_pct_chord", "_pct_mac", "_pct_semispan", "_ratio", "_factor", "_count",
             "_diameters", "_shore_a")
# Numeric fields that legitimately carry no unit.
_UNITLESS_NAMES = {"version", "schema_version", "minimum", "maximum"}

# Longest suffix first so "_kg_m3" wins over "_m3"/"_kg".
_NON_SI = _NON_SI + ("_days",)          # lead times (sourcing.yaml), kept in days

UNIT_SUFFIXES: tuple[str, ...] = tuple(sorted([*_SI, *_UNITLESS, *_NON_SI], key=len, reverse=True))


def unit_suffix(name: str) -> str | None:
    for s in UNIT_SUFFIXES:
        if name.endswith(s):
            return s
    return None


def has_valid_unit_name(name: str) -> bool:
    return name in _UNITLESS_NAMES or unit_suffix(name) is not None


def to_si(name: str, value):
    """Convert a rule-file value to SI. Returns (si_name, si_value). Lists are converted element-wise."""
    s = unit_suffix(name)
    if s is None or s not in _SI:
        return name, value
    si_suffix, k = _SI[s]
    new_name = name[: -len(s)] + si_suffix
    if isinstance(value, (list, tuple)):
        return new_name, [v * k for v in value]
    return new_name, value * k
