"""Model orientation: a RECORDED rotation by multiples of 90 degrees (exact integer matrix, det +1, no mirror).

The original file and the stored geometry are never modified; the saved orientation S is applied at publish time, on top of the
ingest's proposed axis permutation A (only when the person confirmed apply_orientation):

    p_published = S @ (A @ p_file_in_mm + t)            S = saved orientation (this module), A, t = proposal (analysis / assembly axes)

so the composition order is  total = S @ A  and  t_total = S @ t.  S is an integer matrix, so for the integer-valued proposal
matrices the product is exact (no float drift).  Frame: X aft, Y starboard, Z up.
Step notation: "X+90", "Z-180", "Y+270": a right-handed rotation of the MODEL about the fixed axis, applied in the order listed.
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

import numpy as np

AXES = "XYZ"
_STEP = re.compile(r"^\s*([XYZxyz])\s*([+-]?)\s*(\d{1,3})\s*$")


class OrientationError(ValueError):
    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(f"{code}: {message}" + (f" Hint: {hint}" if hint else ""))
        self.code, self.message, self.hint = code, message, hint


def _rot(axis: int, quarter_turns: int) -> np.ndarray:
    """Exact integer matrix of a rotation about X/Y/Z by quarter_turns * 90 degrees (right-handed)."""
    k = quarter_turns % 4
    c, s = (1, 0, -1, 0)[k], (0, 1, 0, -1)[k]          # cos, sin of k*90 degrees, exactly
    i, j = [(1, 2), (2, 0), (0, 1)][axis]
    R = np.eye(3, dtype=np.int64)
    R[i, i], R[i, j], R[j, i], R[j, j] = c, -s, s, c
    return R


IDENTITY = np.eye(3, dtype=np.int64)


def _key(M: np.ndarray) -> tuple:
    return tuple(int(v) for v in np.asarray(M).reshape(-1))


def _bfs() -> dict[tuple, list[tuple[int, int]]]:
    """All 24 proper rotations of the cube with a shortest list of (axis, quarter_turns) generating each; tie-break by fixed order
    (X+90, X-90, Y+90, Y-90, Z+90, Z-90) so the answer is deterministic."""
    gens = [(a, q) for a in range(3) for q in (1, -1)]
    seen: dict[tuple, list[tuple[int, int]]] = {_key(IDENTITY): []}
    frontier = [(IDENTITY, [])]
    while frontier:
        nxt = []
        for M, path in frontier:
            for a, q in gens:
                N = _rot(a, q) @ M
                k = _key(N)
                if k not in seen:
                    seen[k] = path + [(a, q)]
                    nxt.append((N, seen[k]))
        frontier = nxt
    return seen


_TABLE = _bfs()
assert len(_TABLE) == 24


def validate_matrix(m) -> np.ndarray:
    """3x3 integer rotation with entries in {-1,0,1}, orthogonal, det +1. Raises OrientationError with CODE, message and hint."""
    try:
        A = np.asarray(m, dtype=object)
        if A.shape != (3, 3):
            raise ValueError
        for v in A.reshape(-1):
            if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)) or v != v:
                raise ValueError
    except (ValueError, TypeError):
        raise OrientationError("ORIENTATION_SHAPE", "The orientation must be a 3x3 matrix of numbers.", "Send [[r00,r01,r02],[r10,r11,r12],[r20,r21,r22]] or a list of steps like ['X+90','Z-180'].")
    vals = [float(v) for v in A.reshape(-1)]
    if any(v not in (-1.0, 0.0, 1.0) for v in vals):
        raise OrientationError("ORIENTATION_NOT_INTEGER", "Every entry of the orientation matrix must be exactly -1, 0 or 1 (a turn by multiples of 90 degrees).",
                               "Use the 90-degree buttons or presets. A free angle can only be used for looking at the model (view-only).")
    M = np.array(vals, dtype=np.int64).reshape(3, 3)
    if not np.array_equal(M @ M.T, np.eye(3, dtype=np.int64)):
        raise OrientationError("ORIENTATION_NOT_ROTATION", "The matrix is not a rotation: each row and column must contain exactly one non-zero entry.",
                               "Pick one of the 24 orientations of a box (the presets list them).")
    d = int(round(float(np.linalg.det(M.astype(float)))))
    if d != 1:
        raise OrientationError("ORIENTATION_MIRROR", "The matrix has determinant -1: it mirrors the model (changes its handedness), which DroneCAD never does silently.",
                               "Use a proper rotation (determinant +1). To fix a mirrored model, re-export it from CAD.")
    return M


def parse_steps(steps: Sequence[str]) -> np.ndarray:
    """['X+90', 'Z-180'] -> exact matrix (steps applied in order: first step first)."""
    if not isinstance(steps, (list, tuple)):
        raise OrientationError("ORIENTATION_STEPS", "steps must be a list such as ['X+90','Z-180'].", "Each step is an axis X/Y/Z and a multiple of 90 degrees.")
    M = IDENTITY.copy()
    for s in steps:
        m = _STEP.match(str(s))
        if not m:
            raise OrientationError("ORIENTATION_STEPS", f"Cannot read the step {s!r}.", "Write an axis and a signed angle: X+90, Y-90, Z+180.")
        deg = int(m.group(3)) * (-1 if m.group(2) == "-" else 1)
        if deg % 90 != 0:
            raise OrientationError("ORIENTATION_NOT_INTEGER", f"Step {s!r} is not a multiple of 90 degrees.", "Only quarter turns can be saved; free angles are view-only.")
        M = _rot(AXES.index(m.group(1).upper()), deg // 90) @ M
    return M


def to_steps(M) -> list[str]:
    """Shortest, deterministic step list for a valid matrix, consecutive turns about one axis merged: [] for identity, ['X+90','Z-180']."""
    path = _TABLE[_key(validate_matrix(M))]
    out: list[list[int]] = []
    for a, q in path:
        if out and out[-1][0] == a:
            out[-1][1] += q
        else:
            out.append([a, q])
    res = []
    for a, q in out:
        q = ((q + 1) % 4) - 1 if q % 4 != 2 else 2        # fold into -1, 0, 1, 2
        if q == 0:
            continue
        res.append(f"{AXES[a]}{'+' if q > 0 else '-'}{abs(q) * 90}")
    return res


def label(M) -> str:
    st = to_steps(M)
    return "as imported" if not st else "custom (" + ", ".join(st) + ")"


def all_orientations() -> list[np.ndarray]:
    return [np.array(k, dtype=np.int64).reshape(3, 3) for k in sorted(_TABLE)]


def compose(saved, proposal) -> np.ndarray:
    """Total rotation published geometry gets from the file frame: saved @ proposal (the saved orientation is applied last)."""
    S = validate_matrix(saved)
    A = np.asarray(proposal, dtype=float)
    return S.astype(float) @ A


def is_identity(M) -> bool:
    return M is None or np.array_equal(np.asarray(M), np.eye(3))
