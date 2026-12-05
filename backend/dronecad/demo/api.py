"""Routes of the demo project (docs/DEMO_PROJECT.md):

  GET  /api/demo-project         state of the demo (none | building | ready | failed | incomplete) + the progress of the build
  POST /api/demo-project         build it (202) or return the existing one (200, never a duplicate); resumes an unfinished build
  POST /api/demo-project/reset   move the demo to the trash (like any project) and build a fresh one
  GET  /api/demo-project/tour    the guided tour: steps, why, where to look, deep links, rule ids (needs a finished demo)

The build is a background thread that calls the app's own routes with the caller's credentials (asgi_client.py)."""
from __future__ import annotations

import threading
import time

from fastapi import Depends, HTTPException, Request

from dronecad import progress
from . import DEMO_CODE, DEMO_KEY, DEMO_LINE, DEMO_NAME, ILLUSTRATIVE, DemoError
from .asgi_client import InProcessClient
from .steps import STEPS, Ctx
from .tour import build_tour

NEEDS = ("upload", "generate_design", "edit_point_masses")
SENT = 'DEMO - sample project built from illustrative inputs ("illustrative, not datasheet data"). Never released. Reset or delete it at any time.'


def install_demo(app, st, sm, rules) -> None:
    from .stamp import install_stamp
    install_stamp(app, sm)                            # DEMO line on every file that leaves the demo project
    lock = threading.Lock()
    job = {"running": False, "error": None, "started": None, "reset": False}

    def db():
        with sm() as s:
            yield s

    def find(s):
        from dronecad.app.db import Project
        return s.query(Project).filter(Project.demo_key == DEMO_KEY).order_by(Project.id.desc()).first()

    def status(s) -> dict:
        p = find(s)
        prog = progress.REGISTRY.get("project", 0, "demo")
        stt = (p.demo_state or {}) if p else {}
        if job["running"]:
            state = "building"
        elif p is not None and stt.get("complete"):
            state = "ready"
        elif job["error"]:
            state = "failed"
        elif p is not None:
            state = "incomplete"
        else:
            state = "none"
        return {"state": state, "exists": p is not None, "project_id": p.id if p else None, "name": DEMO_NAME, "complete": bool(stt.get("complete")),
                "steps_total": len(STEPS), "progress": prog, "error": job["error"], "notice": DEMO_LINE,
                "rule_set_id": stt.get("ruleset_id")}

    @app.get("/api/demo-project")
    def get_demo(s=Depends(db)):
        s.expire_all()
        return status(s)

    def start(request: Request, reset: bool):
        p = getattr(request.state, "principal", None)
        if p is not None and not p.anonymous:
            missing = [m for m in NEEDS + (("trash",) if reset else ()) if m not in p.permissions]
            if missing:
                raise HTTPException(403, {"code": "PERMISSION_DENIED", "message": f"Building the demo project needs the permissions {', '.join(missing)}, which '{p.username}' (role '{p.role}') lacks.",
                                          "hint": "Ask an administrator for a role that can upload, generate designs and edit point masses (e.g. designer)."})
        fwd = {k: v for k, v in request.headers.items()}
        client = (request.client.host if request.client else "127.0.0.1")
        with lock:
            if job["running"]:
                return False
            job.update(running=True, error=None, started=time.time(), reset=reset)
        threading.Thread(target=run_job, args=(fwd, client, reset), name="demo-build", daemon=True).start()
        return True

    def save_ids(pid):
        def save(ids):
            from dronecad.app.db import Project
            with sm() as s:
                p = s.get(Project, pid)
                p.demo_state = {**(p.demo_state or {}), "ids": dict(ids)}
                s.commit()
        return save

    def run_job(fwd, client_host, reset):
        reg = progress.REGISTRY
        run = reg.start("project", 0, "demo")
        try:
            c = InProcessClient(app, fwd, client_host)
            n = len(STEPS) + (1 if reset else 0)
            i = 0
            if reset:
                i += 1
                reg.set_stage(run, f"Step {i}/{n}: moving the old demo project to the trash", n)
                reg.set_step(run, i, n)
                with sm() as s:
                    old = find(s)
                    oid = old.id if old else None
                if oid is not None:
                    r = c.delete(f"/api/projects/{oid}", query={"reason": "Reset the demo project"})
                    if not r.ok:
                        raise DemoError("DEMO_RESET_FAILED", f"moving the old demo to the trash failed: {r.detail()}", "Delete it from the project page, then create it again.", r.status)
            with sm() as s:
                p = find(s)
                ids = dict((p.demo_state or {}).get("ids", {})) if p else {}
                pid = p.id if p else None
            if pid is None:
                r = c.post("/api/projects", json={"name": DEMO_NAME, "code": DEMO_CODE, "description": SENT})
                if not r.ok:
                    raise DemoError("DEMO_STEP_FAILED", f"creating the project: {r.detail()}", "", r.status)
                pid = r.json()["id"]
                from dronecad.app.db import Project
                with sm() as s:
                    p = s.get(Project, pid)
                    p.demo_key, p.demo_state = DEMO_KEY, {"ids": {"project": pid}, "complete": False}
                    s.commit()
                ids = {"project": pid}
            ids["project"] = pid
            x = Ctx(c, ids, save_ids(pid))
            for k, (label, fn) in enumerate(STEPS, 1):
                i += 1
                reg.set_stage(run, f"Step {i}/{n}: {label}", n)
                reg.set_step(run, i, n)
                fn(x)
            from dronecad.app.db import Project
            with sm() as s:
                p = s.get(Project, pid)
                p.demo_state = {"ids": dict(x.ids), "complete": True, "ruleset_id": rules.active.ruleset_id, "built_at": time.time()}
                s.commit()
            reg.finish(run, "done", "The demo project is ready.")
        except DemoError as e:
            job["error"] = e.to_dict()
            reg.finish(run, "failed", f"{e.code}: {e.message}")
        except Exception as e:                              # noqa: BLE001 - fail loudly with the cause
            job["error"] = {"code": "DEMO_INTERNAL", "message": f"{type(e).__name__}: {e}", "hint": "Press 'Create the demo project' again to resume, or Reset the demo."}
            reg.finish(run, "failed", job["error"]["message"])
        finally:
            job["running"] = False

    @app.post("/api/demo-project", status_code=202)
    def create_demo(request: Request, s=Depends(db)):
        s.expire_all()
        cur = status(s)
        if cur["state"] == "ready":
            from fastapi.responses import JSONResponse
            return JSONResponse(cur, status_code=200)       # idempotent: open the existing demo, never a second one
        start(request, False)
        s.expire_all()
        return status(s)

    @app.post("/api/demo-project/reset", status_code=202)
    def reset_demo(request: Request, s=Depends(db)):
        start(request, True)
        s.expire_all()
        return status(s)

    @app.get("/api/demo-project/tour")
    def tour(s=Depends(db)):
        s.expire_all()
        p = find(s)
        if p is None or not (p.demo_state or {}).get("complete"):
            raise HTTPException(404, {"code": "DEMO_NOT_BUILT", "message": "The demo project has not been built yet.", "hint": "Press 'Create the demo project' on the Projects page."})
        return build_tour(p.id, p.demo_state["ids"], rules.active)
