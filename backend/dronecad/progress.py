"""Progress registry for the slow first-call analyses (assembly ingest, production plan, moulding, CNC, quality, work instructions).

Honest by construction: it only records what the analysis really reports - the NAME of the stage it is in, the real item counts
(`step` of `total`, e.g. body 12 of 92) and the elapsed wall-clock seconds. A stage without a known count has `total` None. It never
changes a result: reporting is a side channel (a no-op when no run is being tracked), and the loops it instruments keep their order
and their arithmetic.

Overall percent (`pct`, design builds): a run split into pieces with `part` / `Phases` reports how much of the whole run is done.
Each piece's share is the measured split of the build time (docs/PERFORMANCE.md, "Build progress"); inside a piece the percent moves
only by real counts (`each`: segment 2 of 3, file 12 of 30) or when the piece ends. It never goes down, and `pct_cap` is the end of
the piece running now, so a display may ease towards it while that piece works but never past it. A run without pieces has
`pct` None.

Use:
    @progress.tracked("moulding", kind_arg="kind", id_arg="tid")   # on the function that does the whole analysis
    ...
    progress.stage("Loading the model")                              # inside the analysis, any depth, same thread
    for part in progress.each(parts, "Moulding checks per part"):    # `each` reports "item i of n" before yielding item i

State is in memory, per process, thread-safe, keyed by (kind, id, analysis); a new run of the same key replaces the old record
(a run id tells them apart). With the dramatiq job backend the ingest runs in the worker process, so the API process has no
record for it (status 'idle'); the thread / inline backends report fully.

DRONECAD_PROGRESS=off disables recording altogether (the analyses are unchanged either way).
DRONECAD_PROGRESS_TEST_DELAY_S (default unset = off): sleep this many seconds at every reported step. TEST/DEMO ONLY - it makes a
fast analysis slow enough to watch the progress banner. It does not change any computed value.
"""
from __future__ import annotations

import contextvars
import functools
import inspect
import itertools
import os
import threading
import time
from contextlib import contextmanager
from typing import Callable, Iterable, Iterator, Optional

KINDS = ("upload", "design", "project")
ANALYSES = ("ingest", "production", "moulding", "cnc", "quality", "workinst", "demo", "make")
MAX_RECORDS = 512
STATUSES = ("idle", "running", "done", "failed")


class ProgressError(ValueError):
    """Bad progress query (unknown kind / analysis). Carries code, message and hint like the other module errors."""

    def __init__(self, code: str, message: str, hint: str):
        super().__init__(f"{code}: {message} {hint}")
        self.code, self.message, self.hint = code, message, hint


class _Run:
    __slots__ = ("key", "run_id", "status", "stage", "step", "total", "message", "t0", "t_end", "pct", "pct_cap", "t_pct", "spans")

    def __init__(self, key, run_id, t0):
        self.key, self.run_id, self.status = key, run_id, "running"
        self.stage, self.step, self.total, self.message, self.t0, self.t_end = None, 0, None, None, t0, None
        self.pct, self.pct_cap, self.t_pct = None, None, t0            # overall percent (see `part`); None = this analysis reports none
        self.spans = [[0.0, 100.0, 0.0]]                                # [lo, hi, cursor] of the parts entered; the job's own thread only


class Registry:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._lock = threading.RLock()
        self._runs: dict[tuple, _Run] = {}
        self._ids = itertools.count(1)
        self.clock = clock

    # -- writing (called by the tracked analysis' own thread)
    def start(self, kind: str, tid: int, analysis: str) -> _Run:
        with self._lock:
            key = (kind, int(tid), analysis)
            run = _Run(key, next(self._ids), self.clock())
            self._runs.pop(key, None)
            self._runs[key] = run
            while len(self._runs) > MAX_RECORDS:                    # oldest record first; running ones are kept while others exist
                old = next((k for k, r in self._runs.items() if r.status != "running" and k != key), None)
                if old is None:
                    break
                del self._runs[old]
            return run

    def finish(self, run: _Run, status: str, message: Optional[str] = None) -> None:
        with self._lock:
            if run.status == "running":
                run.status, run.t_end = status, self.clock()
                if message is not None:
                    run.message = message

    def set_stage(self, run: _Run, stage: str, total: Optional[int] = None, message: Optional[str] = None) -> None:
        with self._lock:
            run.stage, run.step, run.total, run.message = stage, 0, (int(total) if total is not None else None), message

    def set_step(self, run: _Run, step: int, total: Optional[int] = None, message: Optional[str] = None) -> None:
        with self._lock:
            run.step = int(step)
            if total is not None:
                run.total = int(total)
            if message is not None:
                run.message = message

    def set_pct(self, run: _Run, pct: float, cap: Optional[float] = None) -> None:
        """Overall percent done (never goes down) and the end of the work now running (`cap`): a display may move towards `cap`
        while it waits, never past it."""
        with self._lock:
            pct = max(0.0, min(100.0, float(pct)))
            if run.pct is None or pct > run.pct:
                run.pct, run.t_pct = pct, self.clock()
            run.pct_cap = max(run.pct, min(100.0, float(cap))) if cap is not None else run.pct

    # -- reading
    def get(self, kind: str, tid: int, analysis: str) -> dict:
        if kind not in KINDS:
            raise ProgressError("BAD_PROGRESS_KIND", f"'{kind}' is not a progress kind.", f"Use one of: {', '.join(KINDS)}.")
        if analysis not in ANALYSES:
            raise ProgressError("BAD_PROGRESS_ANALYSIS", f"'{analysis}' is not an analysis that reports progress.", f"Use one of: {', '.join(ANALYSES)}.")
        with self._lock:
            r = self._runs.get((kind, int(tid), analysis))
            base = {"kind": kind, "id": int(tid), "analysis": analysis}
            if r is None:
                return {**base, "run_id": None, "status": "idle", "stage": None, "step": 0, "total": None, "elapsed_s": 0.0, "message": None,
                        "pct": None, "pct_cap": None, "pct_age_s": None}
            now = self.clock()
            end = r.t_end if r.t_end is not None else now
            pct = 100.0 if (r.status == "done" and r.pct is not None) else r.pct
            return {**base, "run_id": r.run_id, "status": r.status, "stage": r.stage, "step": r.step, "total": r.total,
                    "elapsed_s": round(max(0.0, end - r.t0), 1), "message": r.message,
                    "pct": None if pct is None else round(pct, 1), "pct_cap": None if pct is None else round(max(pct, r.pct_cap or pct), 1),
                    "pct_age_s": None if pct is None else round(max(0.0, end - r.t_pct), 1)}

    def clear(self) -> None:
        with self._lock:
            self._runs.clear()


REGISTRY = Registry()
_CURRENT: contextvars.ContextVar[Optional[_Run]] = contextvars.ContextVar("dronecad_progress_run", default=None)


def _delay() -> None:
    v = os.environ.get("DRONECAD_PROGRESS_TEST_DELAY_S")
    if v:
        try:
            time.sleep(max(0.0, min(float(v), 30.0)))
        except ValueError:
            pass


# ------------------------------------------------------------------ reporting from inside an analysis (no-ops outside a tracked run)
def stage(name: str, total: Optional[int] = None, message: Optional[str] = None) -> None:
    r = _CURRENT.get()
    if r is not None:
        REGISTRY.set_stage(r, name, total, message)
        _delay()


def step(i: int, total: Optional[int] = None, message: Optional[str] = None) -> None:
    r = _CURRENT.get()
    if r is not None:
        REGISTRY.set_step(r, i, total, message)
        _delay()


def _fraction(done: float, total: Optional[int]) -> None:
    """Inside a `part`: `done` of `total` items of the innermost part are finished (moves the overall percent; no-op otherwise)."""
    r = _CURRENT.get()
    if r is None or r.pct is None or not total:
        return
    lo, hi, cur = r.spans[-1]
    f = max(0.0, min(1.0, done / total))
    REGISTRY.set_pct(r, cur + (hi - cur) * f, cur + (hi - cur) * min(1.0, (done + 1) / total))


def tick(done: int, total: int) -> None:
    """Inside a `part`, for a loop whose items are not all worth counting (e.g. only the printed parts take time): `done` of `total`
    counted items are finished. No-op outside a part."""
    _fraction(done, total)


@contextmanager
def part(share: float, name: Optional[str] = None):
    """A piece of the tracked run that takes `share` (0-1) of the part it is in (the whole run at the top). Used to report an overall
    percent: entering sets the percent to where this piece starts, leaving to where it ends, and `each` inside it moves the percent
    by its real item count. The shares are the measured split of the run time (docs/PERFORMANCE.md); a piece without a loop moves
    the percent only when it ends. No-op outside a tracked run; it never changes what the code inside it computes."""
    r = _CURRENT.get()
    if r is None:
        yield
        return
    plo, phi, pcur = r.spans[-1]
    lo = pcur
    hi = min(phi, lo + (phi - plo) * max(0.0, float(share)))
    depth = len(r.spans)
    r.spans.append([lo, hi, lo])
    if name:
        stage(name)
    REGISTRY.set_pct(r, lo, hi)
    try:
        yield
    finally:
        del r.spans[depth:]                     # also drops a piece inside this one that was never ended
        r.spans[-1][2] = max(r.spans[-1][2], hi)
        REGISTRY.set_pct(r, hi, hi)


def each(items: Iterable, name: str, total: Optional[int] = None) -> Iterator:
    """Yield the items unchanged and in order, reporting stage `name` with 'item i of n' (1-based, before item i is processed).
    A generator or other sized-less iterable needs `total`, else the count is unknown (None)."""
    if _CURRENT.get() is None:
        yield from items
        return
    if total is None:
        try:
            total = len(items)                          # type: ignore[arg-type]
        except TypeError:
            total = None
    stage(name, total)
    for i, x in enumerate(items, 1):
        step(i)
        _fraction(i - 1, total)
        yield x


class Phases:
    """Consecutive pieces of the current part, each with its measured share; `next(name)` ends the piece before and starts the next,
    `done()` ends the last. Same effect as nesting `part` blocks one after another, without re-indenting the code they cover.
    Shares are normalised over the pieces given, so a piece that is left out (no tip, no components) leaves no gap.
    No-op outside a tracked run."""

    def __init__(self, pieces: dict):
        tot = sum(max(0.0, float(v)) for v in pieces.values()) or 1.0
        self._share = {k: max(0.0, float(v)) / tot for k, v in pieces.items()}
        self._cm = None

    def next(self, key: str, name: Optional[str] = None) -> None:
        self.done()
        self._cm = part(self._share.get(key, 0.0), name)
        self._cm.__enter__()

    def done(self) -> None:
        if self._cm is not None:
            cm, self._cm = self._cm, None
            cm.__exit__(None, None, None)


def fail(message: str) -> None:
    """Mark the current run failed without raising (for jobs that catch their own errors and store them on the record)."""
    r = _CURRENT.get()
    if r is not None:
        REGISTRY.finish(r, "failed", message)


def _msg(e: BaseException) -> str:
    d = getattr(e, "detail", None)
    return str(d if d is not None else e)[:500]


@contextmanager
def track(kind: str, tid: int, analysis: str):
    """Track one run. Nested inside another tracked run (e.g. the quality plan calling the production plan) it adds no record of its
    own: its stages are reported on the outer run, which is what the person is waiting for."""
    if _CURRENT.get() is not None:
        yield _CURRENT.get()
        return
    if os.environ.get("DRONECAD_PROGRESS", "on").lower() == "off":      # kill switch: analyses run exactly as before, nothing recorded
        yield None
        return
    run = REGISTRY.start(kind, tid, analysis)
    tok = _CURRENT.set(run)
    try:
        yield run
    except BaseException as e:
        REGISTRY.finish(run, "failed", _msg(e))
        raise
    else:
        REGISTRY.finish(run, "done")
    finally:
        _CURRENT.reset(tok)


def tracked(analysis: str, *, id_arg: str, kind: Optional[str] = None, kind_arg: Optional[str] = None, obj_arg: bool = False):
    """Decorator: run the function inside `track`. The id is the argument `id_arg` (or, with obj_arg=True, its `.id`); the kind is
    the fixed `kind` or the value of argument `kind_arg`. The function's own signature, result and exceptions are untouched."""
    def deco(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*a, **kw):
            try:
                b = sig.bind(*a, **kw)
                b.apply_defaults()
                k = kind or b.arguments[kind_arg]
                v = b.arguments[id_arg]
                tid = v.id if obj_arg else v
            except Exception:                           # noqa: BLE001 - progress must never break the analysis
                return fn(*a, **kw)
            with track(k, tid, analysis):
                return fn(*a, **kw)
        return wrapper
    return deco


def install(app) -> None:
    """GET /api/progress/{kind}/{tid}/{analysis}: current progress of the latest run (status idle|running|done|failed)."""
    from fastapi import HTTPException

    @app.get("/api/progress/{kind}/{tid}/{analysis}")
    def progress_ep(kind: str, tid: int, analysis: str):
        """Progress of a long analysis: stage name, step i of n (real counts only; total is null when unknown) and elapsed seconds.
        Poll while the analysis request is in flight. Never starts or changes an analysis."""
        try:
            return REGISTRY.get(kind, tid, analysis)
        except ProgressError as e:
            raise HTTPException(422, f"{e.code}: {e.message} Hint: {e.hint}")
