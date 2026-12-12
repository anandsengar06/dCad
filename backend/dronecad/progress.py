"""Progress registry for the slow first-call analyses (assembly ingest, production plan, moulding, CNC, quality, work instructions).

Honest by construction: it only records what the analysis really reports - the NAME of the stage it is in, the real item counts
(`step` of `total`, e.g. body 12 of 92) and the elapsed wall-clock seconds. No percentages are ever invented, and a stage without
a known count has `total` None. It never changes a result: reporting is a side channel (a no-op when no run is being tracked),
and the loops it instruments keep their order and their arithmetic.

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
    __slots__ = ("key", "run_id", "status", "stage", "step", "total", "message", "t0", "t_end")

    def __init__(self, key, run_id, t0):
        self.key, self.run_id, self.status = key, run_id, "running"
        self.stage, self.step, self.total, self.message, self.t0, self.t_end = None, 0, None, None, t0, None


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
                return {**base, "run_id": None, "status": "idle", "stage": None, "step": 0, "total": None, "elapsed_s": 0.0, "message": None}
            end = r.t_end if r.t_end is not None else self.clock()
            return {**base, "run_id": r.run_id, "status": r.status, "stage": r.stage, "step": r.step, "total": r.total,
                    "elapsed_s": round(max(0.0, end - r.t0), 1), "message": r.message}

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
        yield x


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
