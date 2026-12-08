"""The confirmed unit scale applied to ingest measurements.

Ingest measures the file at the PROPOSED unit scale (analysis["unit_scale"]); the person may confirm another one (confirm["unit_scale"]).
Every length shown for a confirmed upload must be multiplied by confirm / proposed, like the CAD model itself is. The stored analysis is
left untouched (it is what was detected); views call these helpers.
"""
from __future__ import annotations

import math


def scale_factor(confirm: dict | None, analysis: dict | None) -> float:
    """confirmed unit scale / proposed unit scale; 1.0 when not confirmed yet or when either is missing or not a positive finite number."""
    try:
        c = float((confirm or {}).get("unit_scale"))
        p = float((analysis or {}).get("unit_scale"))
    except (TypeError, ValueError):
        return 1.0
    if not (math.isfinite(c) and math.isfinite(p)) or c <= 0 or p <= 0:
        return 1.0
    return c / p


def scaled_params(confirm: dict | None, analysis: dict | None) -> dict:
    """analysis['params'] with every length (*_mm numbers and lists of numbers) multiplied by the confirmed scale factor. Angles, ratios and
    non-length entries are unchanged."""
    prm = dict((analysis or {}).get("params") or {})
    k = scale_factor(confirm, analysis)
    if k == 1.0:
        return prm
    out = {}
    for key, v in prm.items():
        if key.endswith("_mm") and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = round(v * k, 3)
        elif key.endswith("_mm") and isinstance(v, list) and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            out[key] = [round(x * k, 3) for x in v]
        else:
            out[key] = v
    return out
