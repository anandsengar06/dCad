"""Input validation helpers shared by the mounts and recovery requests. Every refusal names the exact field (CODE + message + hint)."""
from __future__ import annotations

import math

import numpy as np

from . import MountError

CODE = "MOUNT_INPUT_INVALID"


def err(path: str, msg: str, hint: str = "", code: str = CODE) -> MountError:
    return MountError(code, f"{path}: {msg}", hint or "Check the value and its unit: lengths in millimetres, masses in grams, angles in degrees.")


def num(raw: dict, key: str, path: str, lo: float, hi: float, *, required: bool = True, default=None, strict_lo: bool = False):
    v = raw.get(key, default)
    if v is None:
        if required:
            raise err(f"{path}.{key}", "is required.", f"Enter {key}.")
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise err(f"{path}.{key}", f"must be a number, got {v!r}.")
    v = float(v)
    if v > hi or (v <= lo if strict_lo else v < lo):
        raise err(f"{path}.{key}", f"is {v:g}; it must be {'>' if strict_lo else '>='} {lo:g} and <= {hi:g}.")
    return v


def integer(raw: dict, key: str, path: str, lo: int, hi: int, *, required: bool = True, default=None):
    v = raw.get(key, default)
    if v is None:
        if required:
            raise err(f"{path}.{key}", "is required.")
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v):
        raise err(f"{path}.{key}", f"must be a whole number, got {v!r}.")
    v = int(v)
    if not lo <= v <= hi:
        raise err(f"{path}.{key}", f"is {v}; it must be between {lo} and {hi}.")
    return v


def vec3(v, path: str, *, unit: bool = False, required: bool = True):
    if v is None:
        if required:
            raise err(path, "is required.", "Enter [x, y, z].")
        return None
    if not isinstance(v, (list, tuple)) or len(v) != 3 or any(isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(float(c)) for c in v):
        raise err(path, f"must be [x, y, z] numbers, got {v!r}.", "Aircraft frame: X aft, Y starboard, Z up.")
    a = [float(c) for c in v]
    if max(abs(c) for c in a) > 100000:
        raise err(path, "has a coordinate beyond 100000 mm.")
    if unit:
        n = float(np.linalg.norm(a))
        if n < 1e-9:
            raise err(path, "must not be the zero vector.", "Give a direction such as [0, 0, 1].")
        a = [c / n for c in a]
    return a


def text(raw: dict, key: str, path: str, *, required: bool = False, default: str = "", maxlen: int = 80) -> str:
    v = raw.get(key, default)
    if v is None or v == "":
        if required:
            raise err(f"{path}.{key}", "is required.")
        return default
    if not isinstance(v, str) or len(v.strip()) > maxlen:
        raise err(f"{path}.{key}", f"must be text of at most {maxlen} characters.")
    return v.strip()


def only_keys(raw, allowed: set, path: str) -> None:
    if not isinstance(raw, dict):
        raise err(path, "must be an object.")
    extra = sorted(set(raw) - allowed)
    if extra:
        raise err(path, f"has unknown field(s) {', '.join(extra)}.", f"Allowed: {', '.join(sorted(allowed))}.")


def box(raw, path: str) -> dict:
    """{'min': [x,y,z], 'max': [x,y,z]} or [x0,y0,z0,x1,y1,z1] -> {'min','max'} (mm)."""
    if isinstance(raw, (list, tuple)) and len(raw) == 6:
        lo, hi = vec3(list(raw[:3]), path + "[0:3]"), vec3(list(raw[3:]), path + "[3:6]")
    elif isinstance(raw, dict) and set(raw) <= {"min", "max"} and "min" in raw and "max" in raw:
        lo, hi = vec3(raw["min"], path + ".min"), vec3(raw["max"], path + ".max")
    else:
        raise err(path, "must be {min: [x,y,z], max: [x,y,z]} or [x0, y0, z0, x1, y1, z1].")
    lo2 = [min(a, b) for a, b in zip(lo, hi)]
    hi2 = [max(a, b) for a, b in zip(lo, hi)]
    return {"min": lo2, "max": hi2}


def r1(v, n: int = 2):
    v = round(float(v), n)
    return 0.0 if v == 0 else v


def rl(a, n: int = 2) -> list:
    return [r1(x, n) for x in a]
