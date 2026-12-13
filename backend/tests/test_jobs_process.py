"""JOB_BACKEND=process (app/jobs.py): a design generated in a worker process is the same design as one generated inline (same parts,
masses, findings, notes, package files); progress written in the worker reaches the app's registry; a worker that dies leaves the
design FAILED with WORKER_STOPPED, never stuck in GENERATING.

Heavy: two real generations of the sample fuselage section (about 20 s each)."""
import hashlib
import queue
import shutil
import threading
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from dronecad import progress
from dronecad.app import jobs
from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
IGNORE = {"id", "upload_id", "project_id", "created_at", "updated_at", "generated_at", "started_at", "finished_at"}


def _app(tmp: Path, backend: str):
    cfg = tmp / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp / "state", config_dir=cfg, job_backend=backend, database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    c.st = st
    return c


def _wait(c, url, want, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = c.get(url).json()
        if d["status"] in want:
            return d
        time.sleep(0.5)
    raise AssertionError(f"{url} still {d['status']}")


def _design(c):
    pid = c.post("/api/projects", json={"name": "P"}).json()["id"]
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("fuselage_section_rough.step", f)}, data={"part_hint": "auto"}).json()
    u = _wait(c, f"/api/uploads/{u['id']}", ("AWAITING_CONFIRMATION", "FAILED"))
    a = u["ingest"]["analysis"]
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"], "accept_unit_scale": True,
                                                   "confirmed_by": "t", "material_id": "pla"})
    _wait(c, f"/api/uploads/{u['id']}", ("READY", "FAILED"))
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"created_by": "t", "method": "print", "technique_id": "3d_printed",
                                                        "printer_id": "bambu_a1", "material_id": "pla"})
    assert r.status_code in (200, 201), r.text
    return _wait(c, f"/api/designs/{r.json()['id']}", ("READY", "FAILED"))


def _clean(x):
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items() if k not in IGNORE}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


def _package(c, d):
    pkg = c.st.state_dir / "designs" / str(d["id"]) / "package"
    out = {}
    for f in sorted(pkg.rglob("*")):
        if f.is_file() and f.suffix.lower() == ".3mf":                    # a zip: compare what is inside (entries carry the time of writing)
            with zipfile.ZipFile(f) as z:
                out[str(f.relative_to(pkg))] = {n: hashlib.sha256(z.read(n)).hexdigest() for n in sorted(z.namelist())}
        elif f.is_file() and f.suffix.lower() in (".stl", ".csv", ".svg"):
            out[str(f.relative_to(pkg))] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def test_process_backend_builds_the_same_design(tmp_path):
    a = _app(tmp_path / "inline", "inline")
    b = _app(tmp_path / "proc", "process")
    da, db = _design(a), _design(b)
    assert da["status"] == db["status"] == "READY", (da.get("error"), db.get("error"))
    for k in ("summary", "findings", "notes", "plates", "parts"):
        assert _clean(da.get(k)) == _clean(db.get(k)), k
    pa, pb = _package(a, da), _package(b, db)
    assert pa and pa == pb


def test_progress_from_a_worker_reaches_the_registry(monkeypatch, tmp_path):
    reg = progress.Registry()
    monkeypatch.setattr(progress, "REGISTRY", reg)
    r = jobs.JobRunner("thread", None, tmp_path, lambda: None)
    r._q = queue.Queue()
    threading.Thread(target=r._drain, daemon=True).start()
    fwd = jobs._ForwardingRegistry(r._q)
    run = fwd.start("design", 7, "make")
    fwd.set_stage(run, "Making the parts", 24)
    fwd.set_step(run, 5)
    deadline = time.time() + 5
    while time.time() < deadline and reg.get("design", 7, "make")["step"] != 5:
        time.sleep(0.02)
    g = reg.get("design", 7, "make")
    assert (g["status"], g["stage"], g["step"], g["total"]) == ("running", "Making the parts", 5, 24)
    fwd.finish(run, "done")
    deadline = time.time() + 5
    while time.time() < deadline and reg.get("design", 7, "make")["status"] != "done":
        time.sleep(0.02)
    assert reg.get("design", 7, "make")["status"] == "done"


def test_a_stopped_worker_fails_the_design(tmp_path):
    c = _app(tmp_path, "inline")
    from dronecad.app.db import Design, Project, Upload
    sm = c.app.state.sm
    with sm() as s:
        p = Project(name="P")
        s.add(p)
        s.flush()
        u = Upload(project_id=p.id, filename="x.step", ext=".step", sha256="0" * 64, status="READY")
        s.add(u)
        s.flush()
        d = Design(project_id=p.id, upload_id=u.id, number=1, method="print", created_by="t", status="GENERATING", options={})
        s.add(d)
        s.commit()
        did = d.id
    r = jobs.JobRunner("process", sm, tmp_path, lambda: None, database_url=c.st.database_url)
    from concurrent.futures.process import BrokenProcessPool
    r._worker_stopped("generate", did, BrokenProcessPool("killed"))
    d = c.get(f"/api/designs/{did}").json()
    assert d["status"] == "FAILED" and d["error"]["code"] == "WORKER_STOPPED" and d["error"]["hint"]
