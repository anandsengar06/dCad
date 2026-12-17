"""Progress feedback for slow analyses (dronecad.progress): registry semantics, the GET endpoint, real instrumented loops, and the
guarantee that progress reporting never changes a computed result (byte-identical with reporting on and off)."""
import json
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient

from dronecad import progress
from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.geometry.assembly import fingerprint, load_assembly
from dronecad.rules import load_ruleset

from conftest import CONFIG
from test_assembly_import import make_step


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("DRONECAD_PROGRESS", raising=False)
    monkeypatch.delenv("DRONECAD_PROGRESS_TEST_DELAY_S", raising=False)
    progress.REGISTRY.clear()
    yield
    progress.REGISTRY.clear()


# ------------------------------------------------------------------ registry
def test_idle_when_never_run():
    r = progress.REGISTRY.get("upload", 7, "moulding")
    assert r["status"] == "idle" and r["stage"] is None and r["total"] is None and r["step"] == 0 and r["elapsed_s"] == 0.0 and r["run_id"] is None


def test_stage_step_elapsed_with_real_counts(monkeypatch):
    clk = FakeClock()
    monkeypatch.setattr(progress.REGISTRY, "clock", clk)
    seen = []
    with progress.track("upload", 3, "production"):
        progress.stage("Loading")
        seen.append(progress.REGISTRY.get("upload", 3, "production"))
        for x in progress.each(["a", "b", "c"], "Measuring"):
            clk.t += 10
            seen.append(progress.REGISTRY.get("upload", 3, "production"))
    assert [(s["stage"], s["step"], s["total"], s["elapsed_s"], s["status"]) for s in seen] == [
        ("Loading", 0, None, 0.0, "running"), ("Measuring", 1, 3, 10.0, "running"), ("Measuring", 2, 3, 20.0, "running"),
        ("Measuring", 3, 3, 30.0, "running")]
    done = progress.REGISTRY.get("upload", 3, "production")
    assert done["status"] == "done" and done["elapsed_s"] == 30.0
    clk.t += 500
    assert progress.REGISTRY.get("upload", 3, "production")["elapsed_s"] == 30.0         # frozen once finished


def test_each_yields_items_unchanged_and_noop_outside_a_run():
    items = [3, 1, 2]
    assert list(progress.each(items, "x")) == items
    assert list(progress.each((i for i in range(4)), "gen")) == [0, 1, 2, 3]
    progress.stage("nothing"), progress.step(5), progress.fail("x")                      # no run: silently nothing
    assert progress.REGISTRY.get("upload", 1, "cnc")["status"] == "idle"


def test_generator_total_unknown_unless_given():
    with progress.track("design", 1, "cnc"):
        g = progress.each((i for i in range(3)), "gen")
        next(g)
        assert progress.REGISTRY.get("design", 1, "cnc")["total"] is None
        g2 = progress.each((i for i in range(3)), "gen2", total=3)
        next(g2)
        assert progress.REGISTRY.get("design", 1, "cnc")["total"] == 3


def test_failure_is_recorded_and_reraised():
    with pytest.raises(RuntimeError):
        with progress.track("upload", 1, "quality"):
            progress.stage("Working")
            raise RuntimeError("boom")
    r = progress.REGISTRY.get("upload", 1, "quality")
    assert r["status"] == "failed" and r["message"] == "boom" and r["stage"] == "Working"


def test_http_exception_detail_is_the_message():
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        with progress.track("upload", 1, "quality"):
            raise HTTPException(409, "PRODUCTION_NOT_READY: x Hint: y")
    assert progress.REGISTRY.get("upload", 1, "quality")["message"].startswith("PRODUCTION_NOT_READY")


def test_nested_track_reports_on_the_outer_run():
    with progress.track("upload", 1, "quality"):
        with progress.track("upload", 1, "production"):
            progress.stage("Inner stage")
        assert progress.REGISTRY.get("upload", 1, "quality")["stage"] == "Inner stage"
        assert progress.REGISTRY.get("upload", 1, "production")["status"] == "idle"
    assert progress.REGISTRY.get("upload", 1, "quality")["status"] == "done"


def test_new_run_replaces_old_and_old_run_cannot_overwrite_it():
    a = progress.REGISTRY.start("upload", 1, "cnc")
    b = progress.REGISTRY.start("upload", 1, "cnc")
    progress.REGISTRY.finish(a, "done")
    r = progress.REGISTRY.get("upload", 1, "cnc")
    assert r["run_id"] == b.run_id and r["status"] == "running"
    progress.REGISTRY.finish(b, "done")
    assert progress.REGISTRY.get("upload", 1, "cnc")["status"] == "done"


def test_record_cap_keeps_running_and_drops_oldest_finished(monkeypatch):
    monkeypatch.setattr(progress, "MAX_RECORDS", 5)
    run = progress.REGISTRY.start("upload", 0, "cnc")
    for i in range(1, 12):
        progress.REGISTRY.finish(progress.REGISTRY.start("upload", i, "cnc"), "done")
    assert progress.REGISTRY.get("upload", 0, "cnc")["status"] == "running" and run.status == "running"
    assert progress.REGISTRY.get("upload", 11, "cnc")["status"] == "done"
    assert progress.REGISTRY.get("upload", 1, "cnc")["status"] == "idle"
    assert len(progress.REGISTRY._runs) <= 5


def test_threads_do_not_see_each_others_runs():
    out = {}

    def work(i):
        with progress.track("upload", i, "moulding"):
            for _ in progress.each(range(i + 2), f"stage {i}"):
                time.sleep(0.001)
        out[i] = progress.REGISTRY.get("upload", i, "moulding")
    ts = [threading.Thread(target=work, args=(i,)) for i in range(16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for i in range(16):
        assert (out[i]["stage"], out[i]["step"], out[i]["total"], out[i]["status"]) == (f"stage {i}", i + 2, i + 2, "done")


def test_bad_kind_and_analysis_say_code_message_hint():
    for k, a in (("wing", "cnc"), ("upload", "bogus")):
        with pytest.raises(progress.ProgressError) as e:
            progress.REGISTRY.get(k, 1, a)
        assert e.value.code.startswith("BAD_PROGRESS") and e.value.hint


def test_tracked_decorator_keeps_signature_behaviour_and_errors():
    @progress.tracked("cnc", kind_arg="kind", id_arg="tid")
    def run(s, kind, tid, q, only=None):
        progress.stage("S")
        return (s, kind, tid, q, only)
    assert run(1, "design", 9, {"a": 1}) == (1, "design", 9, {"a": 1}, None)
    assert progress.REGISTRY.get("design", 9, "cnc")["stage"] == "S"
    with pytest.raises(TypeError):
        run(1)                                            # the wrapped function's own error, untouched

    class O:
        id = 4

    @progress.tracked("quality", kind_arg="kind", id_arg="obj", obj_arg=True)
    def comp(s, kind, obj):
        return obj.id
    assert comp(None, "upload", O()) == 4 and progress.REGISTRY.get("upload", 4, "quality")["status"] == "done"
    assert comp.__name__ == "comp"


def test_kill_switch_records_nothing(monkeypatch):
    monkeypatch.setenv("DRONECAD_PROGRESS", "off")
    with progress.track("upload", 1, "cnc"):
        progress.stage("x")
    assert progress.REGISTRY.get("upload", 1, "cnc")["status"] == "idle"


def test_test_delay_env_is_off_by_default_and_applies_per_step(monkeypatch):
    t = time.monotonic()
    with progress.track("upload", 1, "cnc"):
        list(progress.each(range(5), "x"))
    assert time.monotonic() - t < 0.2
    monkeypatch.setenv("DRONECAD_PROGRESS_TEST_DELAY_S", "0.05")
    t = time.monotonic()
    with progress.track("upload", 1, "cnc"):
        list(progress.each(range(5), "x"))
    assert time.monotonic() - t >= 0.25


# ------------------------------------------------------------------ endpoint
def make_client(tmp_path, name="a"):
    cfg = tmp_path / name / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / name / "state", config_dir=cfg, job_backend="inline",
                           database_url=f"sqlite:///{tmp_path}/{name}.db")
    c = TestClient(create_app(st))
    c.pid = c.post("/api/projects", json={"name": "UAV"}).json()["id"]
    return c


def test_endpoint_reports_a_fake_slow_analysis_while_it_runs(tmp_path):
    c = make_client(tmp_path)
    assert c.get("/api/progress/upload/5/moulding").json()["status"] == "idle"
    go, at2, finish = threading.Event(), threading.Event(), threading.Event()

    def slow():
        with progress.track("upload", 5, "moulding"):
            for i in progress.each(range(4), "Moulding checks per part"):
                if i == 2:
                    at2.set()
                    go.wait(5)
            finish.wait(5)

    t = threading.Thread(target=slow)
    t.start()
    assert at2.wait(5)
    r = c.get("/api/progress/upload/5/moulding")
    assert r.status_code == 200
    j = r.json()
    assert (j["status"], j["stage"], j["step"], j["total"]) == ("running", "Moulding checks per part", 3, 4) and j["elapsed_s"] >= 0
    assert set(j) == {"kind", "id", "analysis", "run_id", "status", "stage", "step", "total", "elapsed_s", "message", "pct", "pct_cap", "pct_age_s"}
    assert j["pct"] is None                                                       # this analysis reports no overall percent
    go.set(); finish.set(); t.join()
    assert c.get("/api/progress/upload/5/moulding").json()["status"] == "done"
    assert c.get("/api/progress/upload/6/moulding").json()["status"] == "idle"          # other target unaffected


def test_endpoint_errors_have_code_message_hint(tmp_path):
    c = make_client(tmp_path)
    for url in ("/api/progress/upload/1/bogus", "/api/progress/wing/1/cnc"):
        r = c.get(url)
        assert r.status_code == 422 and r.json()["detail"].startswith("BAD_PROGRESS") and "Hint:" in r.json()["detail"]


def test_endpoint_is_view_permission_not_open():
    from dronecad.app.access import permission_for
    assert permission_for("GET", "/api/progress/{kind}/{tid}/{analysis}") == "view"


# ------------------------------------------------------------------ real analyses: reporting, and identical results
BODIES = {"confirmed_by": "alice", "default_material_id": "epp_30", "bodies": [
    {"index": 0, "material_id": "birch_ply", "process_family": "plate_cut"},
    {"index": 1, "material_id": "birch_ply", "process_family": "plate_cut"},
    {"index": 2, "material_id": "cf_tube_pultruded", "process_family": "purchased"},
    {"index": 3, "role": "core", "process_family": "foam_moulded"},
    {"index": 4, "material_id": "abs", "process_family": "injection_moulded"},
    {"index": 5, "include": False}]}
ENDPOINTS = ("production", "moulding", "cnc", "quality", "work-instructions")


def clear_caches():
    from dronecad.app import cnc_service, moulding_service, production_service, workinst_service
    for m in (production_service, moulding_service, cnc_service):
        m._MEM.clear()
    workinst_service._MESHES.clear()
    workinst_service._CONTACTS.clear()


def ready_upload(c, step):
    up = c.post(f"/api/projects/{c.pid}/uploads", files={"file": ("asm.step", step.read_bytes())}).json()
    assert up["status"] == "AWAITING_CONFIRMATION"
    assert c.put(f"/api/uploads/{up['id']}/bodies", json=BODIES).status_code == 200
    return up


def run_all(c, uid):
    out = {}
    for e in ENDPOINTS:
        r = c.get(f"/api/uploads/{uid}/{e}")
        out[e] = (r.status_code, r.content)
    return out


def test_results_are_byte_identical_with_and_without_progress_and_progress_is_real(tmp_path, monkeypatch):
    step = make_step(tmp_path / "multi.step")
    # run 1: progress ON (default); a watcher thread samples the registry while the analyses run (slow-down demo switch on)
    clear_caches()
    c1 = make_client(tmp_path, "on")
    up1 = ready_upload(c1, step)
    ing = progress.REGISTRY.get("upload", up1["id"], "ingest")
    assert ing["status"] == "done" and ing["stage"] and ing["elapsed_s"] >= 0
    monkeypatch.setenv("DRONECAD_PROGRESS_TEST_DELAY_S", "0.01")
    seen: dict[str, list] = {e: [] for e in ENDPOINTS}
    stop = threading.Event()
    key = {"production": "production", "moulding": "moulding", "cnc": "cnc", "quality": "quality", "work-instructions": "workinst"}

    def watch():
        while not stop.is_set():
            for e in ENDPOINTS:
                j = progress.REGISTRY.get("upload", up1["id"], key[e])
                if j["status"] == "running":
                    seen[e].append((j["stage"], j["step"], j["total"]))
            time.sleep(0.002)
    w = threading.Thread(target=watch)
    w.start()
    on = run_all(c1, up1["id"])
    stop.set(); w.join()
    monkeypatch.delenv("DRONECAD_PROGRESS_TEST_DELAY_S")
    for e in ENDPOINTS:
        assert progress.REGISTRY.get("upload", up1["id"], key[e])["status"] in ("done", "failed"), e
    # real counts were observed mid-run for the per-part loops (step never above total, total = a real item count)
    for e in ("production", "moulding"):          # cnc is already cached by the production plan (no progress needed then)
        counted = [s for s in seen[e] if s[2]]
        assert counted, (e, seen[e])
        assert all(0 <= s[1] <= s[2] for s in counted)
    assert any(s[0] and s[0].startswith("Measuring parts") for s in seen["production"])
    # run 2: progress OFF, cold caches, fresh state: every response is byte-identical
    monkeypatch.setenv("DRONECAD_PROGRESS", "off")
    progress.REGISTRY.clear()
    clear_caches()
    c2 = make_client(tmp_path, "off")
    up2 = ready_upload(c2, step)
    off = run_all(c2, up2["id"])
    assert progress.REGISTRY.get("upload", up2["id"], "production")["status"] == "idle"
    assert up1["id"] == up2["id"]
    for e in ENDPOINTS:
        assert on[e][0] == off[e][0], e
        if e in ("production", "moulding", "cnc", "quality", "work-instructions"):
            assert on[e][1] == off[e][1], f"{e} differs with progress on/off"
    assert on["production"][0] == 200


def test_assembly_ingest_result_identical_inside_and_outside_a_tracked_run(tmp_path):
    step = make_step(tmp_path / "multi.step")
    rs = load_ruleset(CONFIG / "rules", CONFIG / "schemas")
    plain = load_assembly(step, rs)
    with progress.track("upload", 1, "ingest"):
        tracked = load_assembly(step, rs)
    assert fingerprint(plain.to_dict()) == fingerprint(tracked.to_dict())
    r = progress.REGISTRY.get("upload", 1, "ingest")
    assert r["status"] == "done"


def test_ingest_stages_have_real_body_counts(tmp_path, monkeypatch):
    step = make_step(tmp_path / "multi.step")
    rs = load_ruleset(CONFIG / "rules", CONFIG / "schemas")
    stages = []
    orig = progress.REGISTRY.set_stage

    def spy(run, stage, total=None, message=None):
        stages.append((stage, total))
        return orig(run, stage, total, message)
    monkeypatch.setattr(progress.REGISTRY, "set_stage", spy)
    with progress.track("upload", 1, "ingest"):
        load_assembly(step, rs)
    d = dict(stages)
    assert d["Analysing bodies (validity, volume, free edges)"] == 8 and d["Meshing bodies"] == 8 and d["Classifying bodies (roles)"] == 8
    assert [s for s, _ in stages][0].startswith("Reading the STEP")


def test_failed_ingest_is_reported_failed_with_code(tmp_path):
    c = make_client(tmp_path)
    r = c.post(f"/api/projects/{c.pid}/uploads", files={"file": ("bad.step", b"not a step file")})
    uid = r.json()["id"]
    j = c.get(f"/api/progress/upload/{uid}/ingest").json()
    assert r.json()["status"] == "FAILED" and j["status"] == "failed" and j["message"]


# ------------------------------------------------------------------ overall percent of a design build (part / Phases)
def test_parts_give_an_overall_percent_filled_by_real_counts(monkeypatch):
    seen = []
    real = progress.REGISTRY.set_pct
    monkeypatch.setattr(progress.REGISTRY, "set_pct", lambda run, p, c=None: (real(run, p, c), seen.append((run.pct, run.pct_cap))))
    with progress.track("design", 5, "make"):
        assert progress.REGISTRY.get("design", 5, "make")["pct"] is None          # no part yet: this run reports no percent
        ph = progress.Phases({"a": 1, "b": 3})
        ph.next("a", "First")
        for _ in progress.each(range(4), "Items of a"):
            pass
        ph.next("b", "Second")
        with progress.part(0.5, "Half of b"):
            pass
        ph.done()
        r = progress.REGISTRY.get("design", 5, "make")
        assert r["pct"] == 100.0 and r["stage"] == "Half of b"
    pcts = [p for p, _ in seen]
    assert pcts == sorted(pcts)                                                    # never goes down
    assert pcts[:6] == [0.0, 0.0, 6.25, 12.5, 18.75, 25.0]                         # piece a = 25 %, its 4 items 6.25 % each
    assert 62.5 in pcts                                                            # half of piece b (25 + 75 / 2)
    assert all(c >= p for p, c in seen)                                            # the cap is the end of the work now running
    assert progress.REGISTRY.get("design", 5, "make")["pct"] == 100.0


def test_phases_left_out_leave_no_gap_and_an_unended_piece_heals():
    with progress.track("design", 6, "make"):
        ph = progress.Phases({"a": 1, "skipped": 0, "b": 1})
        ph.next("a")
        inner = progress.Phases({"x": 1, "y": 1})
        inner.next("x")
        inner.next("y")                                                            # never ended: the outer next() must still be right
        ph.next("b")
        assert progress.REGISTRY.get("design", 6, "make")["pct"] == 50.0
        for _ in progress.each([1, 2], "b items"):
            pass
        ph.done()
        assert progress.REGISTRY.get("design", 6, "make")["pct"] == 100.0


def test_percent_age_cap_and_done(monkeypatch):
    clk = FakeClock()
    monkeypatch.setattr(progress.REGISTRY, "clock", clk)
    with progress.track("design", 7, "make"):
        with progress.part(0.4, "Building"):
            clk.t += 3
            r = progress.REGISTRY.get("design", 7, "make")
            assert (r["pct"], r["pct_cap"], r["pct_age_s"]) == (0.0, 40.0, 3.0)
        r = progress.REGISTRY.get("design", 7, "make")
        assert (r["pct"], r["pct_cap"], r["pct_age_s"]) == (40.0, 40.0, 0.0)
    assert progress.REGISTRY.get("design", 7, "make")["pct"] == 100.0             # a finished run that reported a percent is 100 %


def test_parts_are_noops_outside_a_run_and_other_analyses_report_no_percent():
    with progress.part(0.5, "x"):
        ph = progress.Phases({"a": 1})
        ph.next("a")
        ph.done()
    with progress.track("upload", 8, "production"):
        for _ in progress.each([1, 2, 3], "Measuring"):
            pass
    assert progress.REGISTRY.get("upload", 8, "production")["pct"] is None


def test_worker_process_forwards_the_percent_to_the_app():
    import queue

    from dronecad.app import jobs
    q = queue.Queue()
    fw = jobs._ForwardingRegistry(q)
    run = fw.start("design", 9, "make")
    fw.set_pct(run, 30.0, 45.0)
    fw.set_pct(run, 20.0, 25.0)                                                    # lower: the percent stays, the cap tightens
    msgs = [q.get_nowait() for _ in range(3)]
    assert msgs[1] == ("pct", ("design", 9, "make"), 30.0, 45.0) and msgs[2] == ("pct", ("design", 9, "make"), 30.0, 30.0)
    app_run = progress.REGISTRY.start("design", 9, "make")
    for m in msgs[1:]:
        progress.REGISTRY.set_pct(app_run, *m[2:])
    r = progress.REGISTRY.get("design", 9, "make")
    assert (r["pct"], r["pct_cap"]) == (30.0, 30.0)


def test_a_real_printed_wing_build_reports_a_steady_percent(tmp_path, monkeypatch):
    """The design job (pipeline.generate_job) reports an overall percent from 0 to 100 that never goes down and moves in small steps."""
    from dronecad.app.settings import Settings as S
    seen = []
    real = progress.REGISTRY.set_pct
    monkeypatch.setattr(progress.REGISTRY, "set_pct", lambda run, p, c=None: (real(run, p, c), seen.append(run.pct)))
    st = S.from_env(state_dir=tmp_path / "state", config_dir=CONFIG, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "P"}).json()["id"]
    from conftest import ROOT
    with open(ROOT / "samples" / "cad" / "wing_rough.step", "rb") as fh:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", fh)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
    seen.clear()
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "a"}).json()
    assert c.get(f"/api/designs/{d['id']}").json()["status"] == "READY"
    r = c.get(f"/api/progress/design/{d['id']}/make").json()
    assert r["status"] == "done" and r["pct"] == 100.0
    assert seen == sorted(seen) and seen[0] < 5 and seen[-1] == 100.0
    jumps = [b - a for a, b in zip(seen, seen[1:])]
    assert len(set(seen)) >= 15 and max(jumps) <= 25, (len(set(seen)), max(jumps))   # many small steps, no big leap
