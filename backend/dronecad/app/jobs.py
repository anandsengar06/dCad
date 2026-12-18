"""Job runner abstraction: inline (tests), thread pool, process pool (default: desktop and dev), dramatiq (Compose/production).
Every backend runs the same functions from pipeline.py.

`process` (docs/PERFORMANCE.md, "Designs in their own processes"): design generation runs in up to two worker processes, so two
designs build at the same time on separate cores and the app's own process stays responsive while they build. Each job gets the
rule set that was active when it was queued, opens its own database connection and writes the same records and files as the
thread backend: the same code computes the same result. Stage/step progress of the job is forwarded to this process (progress.py),
so the progress banner works as before. Reading and publishing an upload (seconds) stay on threads.
Each design builds in a fresh process that ends when the design is done, so the memory a big build used goes back to the PC,
and every worker ends on its own if the app ends (even if it was killed). If the worker processes cannot start, jobs run on
threads instead (logged); if a worker dies mid-job (out of memory, killed),
the design is marked FAILED with WORKER_STOPPED and the pool is started again for the next job."""
from __future__ import annotations

import logging
import multiprocessing as mp
import threading
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Callable, Optional

from . import pipeline

log = logging.getLogger(__name__)
_JOBS = {"ingest": pipeline.ingest_job, "publish": pipeline.publish_job, "generate": pipeline.generate_job}
PROCESS_JOBS = ("generate",)
PROCESS_WORKERS = 2


# ------------------------------------------------------------------ worker process side
_W: dict = {}


class _ForwardingRegistry:
    """Stands in for progress.REGISTRY inside a job process: keeps its own record (the job's code reads nothing back) and sends every
    write to the app process, which applies it to the real registry."""

    def __init__(self, q):
        from dronecad import progress
        self._local = progress.Registry()
        self._q = q

    def _send(self, *msg):
        try:
            self._q.put_nowait(msg)
        except Exception:  # noqa: BLE001 - progress must never break a job
            pass

    def start(self, kind, tid, analysis):
        run = self._local.start(kind, tid, analysis)
        self._send("start", run.key)
        return run

    def finish(self, run, status, message=None):
        self._local.finish(run, status, message)
        self._send("finish", run.key, status, message)

    def set_stage(self, run, stage, total=None, message=None):
        self._local.set_stage(run, stage, total, message)
        self._send("stage", run.key, stage, total, message)

    def set_step(self, run, step, total=None, message=None):
        self._local.set_step(run, step, total, message)
        self._send("step", run.key, step, total, message)

    def set_pct(self, run, pct, cap=None):
        self._local.set_pct(run, pct, cap)
        self._send("pct", run.key, run.pct, run.pct_cap)

    def get(self, kind, tid, analysis):
        return self._local.get(kind, tid, analysis)


def _init_worker(database_url: str, state_dir: str, q) -> None:
    import os

    from dronecad import progress

    from .db import make_engine, make_sessionmaker
    os.environ.setdefault("DRONECAD_JOB_WORKER", "1")
    from dronecad.parallel import exit_with_parent, workers
    exit_with_parent()                                                 # never left running after the app ends
    os.environ.setdefault("DRONECAD_WORKERS", str(max(1, workers() // PROCESS_WORKERS)))   # two designs share the cores
    _W.update(sm=make_sessionmaker(make_engine(database_url)), state=Path(state_dir))
    progress.REGISTRY = _ForwardingRegistry(q)


def _run_in_worker(name: str, rs, obj_id: int) -> None:
    _JOBS[name](_W["sm"], _W["state"], lambda: rs, obj_id)


# ------------------------------------------------------------------ app process side
class JobRunner:
    def __init__(self, backend: str, sm, state_dir: Path, rules_getter: Callable, redis_url: str = "", database_url: str = ""):
        self.backend, self.sm, self.state_dir, self.rules_getter = backend, sm, state_dir, rules_getter
        self.database_url = database_url
        self._pool = ThreadPoolExecutor(max_workers=2) if backend in ("thread", "process") else None
        self._procs: Optional[ProcessPoolExecutor] = None
        self._proc_lock = threading.Lock()
        self._q = None
        self._proc_failed: Optional[str] = None
        if backend == "process" and not database_url:
            self._proc_failed = "no database URL given"
        if backend == "dramatiq":
            from . import worker
            self._actors = {"ingest": worker.ingest_actor, "publish": worker.publish_actor, "generate": worker.generate_actor}

    # -- the process pool and its progress channel
    def _process_pool(self) -> Optional[ProcessPoolExecutor]:
        with self._proc_lock:
            if self._proc_failed:
                return None
            if self._procs is None:
                try:
                    ctx = mp.get_context("spawn")
                    if self._q is None:
                        self._q = ctx.Queue()
                        threading.Thread(target=self._drain, name="job-progress", daemon=True).start()
                    self._procs = ProcessPoolExecutor(max_workers=PROCESS_WORKERS, mp_context=ctx, initializer=_init_worker,
                                                      initargs=(self.database_url, str(self.state_dir), self._q),
                                                      max_tasks_per_child=1)   # a fresh process per design: its memory goes back after it
                except Exception as e:  # noqa: BLE001 - no worker processes: the jobs run on threads instead
                    self._proc_failed = f"{type(e).__name__}: {e}"
                    log.warning("job worker processes unavailable, using threads: %s", self._proc_failed)
                    return None
            return self._procs

    def _drain(self) -> None:
        from dronecad import progress
        runs: dict = {}
        while True:
            try:
                msg = self._q.get()
            except (EOFError, OSError):
                return
            try:
                kind, key = msg[0], msg[1]
                if kind == "start":
                    runs[key] = progress.REGISTRY.start(*key)
                    continue
                run = runs.get(key)
                if run is None:
                    continue
                if kind == "stage":
                    progress.REGISTRY.set_stage(run, *msg[2:])
                elif kind == "step":
                    progress.REGISTRY.set_step(run, *msg[2:])
                elif kind == "pct":
                    progress.REGISTRY.set_pct(run, *msg[2:])
                elif kind == "finish":
                    progress.REGISTRY.finish(run, *msg[2:])
            except Exception:  # noqa: BLE001 - a bad progress message is dropped, never fatal
                log.debug("progress message dropped: %r", msg)

    def _worker_stopped(self, name: str, obj_id: int, err: BaseException) -> None:
        """A worker process died mid-job: the record must not stay GENERATING forever."""
        log.error("job %s %s: worker process stopped: %s", name, obj_id, err)
        with self._proc_lock:
            if self._procs is not None:
                self._procs.shutdown(wait=False, cancel_futures=False)
                self._procs = None
        if name != "generate":
            return
        from .db import Design
        with self.sm() as s:
            d = s.get(Design, obj_id)
            if d is not None and d.status in ("QUEUED", "GENERATING", "PENDING"):
                d.status, d.error = "FAILED", {"code": "WORKER_STOPPED", "message": "The process building this design stopped before it finished "
                                                f"({type(err).__name__}).", "hint": "Build it again. If it keeps stopping, the PC may be out of memory: "
                                                "close other programs, or start DroneCAD with JOB_BACKEND=thread."}
                s.commit()

    def recover_interrupted(self) -> dict:
        """At start-up: work that was running when the app was closed or crashed must not stay 'Ingesting' / 'Making' for ever.
        Files waiting to be read (UPLOADED / INGESTING) are read again (reading is repeatable and never changes the file);
        a design that was being built or published is marked FAILED with the coded reason JOB_INTERRUPTED, so the person sees it and builds it again
        (nothing is silently re-run or invented). Queue backends (dramatiq) keep their own jobs, so they are left alone."""
        out = {"reingested": [], "failed_designs": [], "failed_uploads": []}
        if self.backend == "dramatiq":
            return out
        from .db import Design, Upload
        hint = "The app was closed or stopped while this was running. Nothing was lost; start it again."
        with self.sm() as s:
            for u in s.query(Upload).filter(Upload.status.in_(("UPLOADED", "INGESTING"))).all():
                out["reingested"].append(u.id)
            for u in s.query(Upload).filter(Upload.status == "PUBLISHING").all():
                u.status, u.error = "FAILED", {"code": "JOB_INTERRUPTED", "message": "The app stopped while this file was being published.", "hint": hint}
                out["failed_uploads"].append(u.id)
            for d in s.query(Design).filter(Design.status.in_(("QUEUED", "GENERATING", "PENDING"))).all():
                d.status, d.error = "FAILED", {"code": "JOB_INTERRUPTED", "message": "The app stopped while this design was being made.", "hint": hint}
                out["failed_designs"].append(d.id)
            s.commit()
        for uid in out["reingested"]:
            log.warning("upload %s was left reading when the app stopped: reading it again", uid)
            self.enqueue("ingest", uid)
        return out

    def enqueue(self, name: str, upload_id: int):
        if self.backend == "inline":
            _JOBS[name](self.sm, self.state_dir, self.rules_getter, upload_id)
        elif self.backend == "process" and name in PROCESS_JOBS and (pool := self._process_pool()) is not None:
            rs = self.rules_getter()                  # the rule set active now goes with the job
            try:
                fut = pool.submit(_run_in_worker, name, rs, upload_id)
            except (BrokenProcessPool, RuntimeError) as e:
                self._worker_stopped("pool", upload_id, e)
                self._pool.submit(_JOBS[name], self.sm, self.state_dir, self.rules_getter, upload_id)
                return

            def done(f, name=name, i=upload_id):
                e = f.exception()
                if isinstance(e, BrokenProcessPool):
                    self._worker_stopped(name, i, e)
                elif e is not None:
                    log.error("job %s %s crashed outside its own error handling: %r", name, i, e)
            fut.add_done_callback(done)
        elif self.backend in ("thread", "process"):
            self._pool.submit(_JOBS[name], self.sm, self.state_dir, self.rules_getter, upload_id)
        else:
            self._actors[name].send(upload_id)
