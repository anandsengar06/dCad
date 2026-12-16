"""DroneCAD desktop launcher: runs the local server and opens the app in the default browser.

Used by the Windows installer (PyInstaller bundles this file), and also works from source:
    python desktop/launcher.py              start the app and open the browser
    python desktop/launcher.py --selftest   start on a free port, check the app answers, exit 0 (used by CI on the frozen build)
                                            add --full to also build a real design from the bundled sample wing (about a minute)
    python desktop/launcher.py --no-browser start without opening a window
    python desktop/launcher.py --version    print the version and exit (use DroneCAD-console.exe in the installed app)
    python desktop/launcher.py --quit       stop a running DroneCAD
Single instance: starting DroneCAD while it already runs (it answers /api/health on its port) just opens the window again.
If the preferred port 8765 is taken by another program, a free port is used and the user is told which.
If the browser process exits within QUICK_EXIT_S seconds (Edge handed the window to an already running Edge) the server is NOT stopped:
the address is opened in the default browser once and DroneCAD keeps running until the window/tab user chooses 'Stop DroneCAD'.
Data lives in %LOCALAPPDATA%\\DroneCAD (Windows) or ~/.local/share/dronecad (elsewhere); nothing is sent anywhere.

Rule files: the shipped rules are copied to <data>/config on first run so rule edits (propose / approve / activate) have a
writable home. When the app version or the shipped rule files change, the user's rule files are backed up to <data>/config-backup-<old version> and the
shipped files are installed, because new versions add rules and schemas that must match each other. Rule-edit history stays in
<data>/state.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable, NamedTuple

APP_VERSION = "0.7.0"
PREFERRED_PORT = 8765
QUICK_EXIT_S = 10.0          # a browser process that ends this soon was handed to an already running browser, it was not "the user closed the window"


def setup_output(data: Path) -> None:
    """The windowed (no console) build has no stdout/stderr: send messages to a log file instead."""
    if sys.stdout is None or sys.stderr is None:
        log = open(data / "launcher.log", "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


def failure_text(code: str, what: str, todo: str) -> str:
    """Every launcher failure: a CODE, what happened, what to do (also written to launcher.log)."""
    return f"DroneCAD problem {code}\n\nWhat happened: {what}\n\nWhat to do: {todo}"


def error_box(msg: str, icon: int = 0x10, block: bool = True) -> None:
    """Print to the log and (Windows) show a message box. icon 0x10 = error, 0x40 = information. block=False shows it without waiting."""
    print(msg)
    if os.name == "nt":
        def show() -> None:
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(None, msg, "DroneCAD", icon)
            except Exception:                                                   # noqa: BLE001
                pass
        if block:
            show()
        else:
            threading.Thread(target=show, daemon=True).start()


def find_app_browser() -> str | None:
    """A Chromium browser that can show the app in its own window (Edge ships with Windows 10/11)."""
    over = os.environ.get("DRONECAD_BROWSER")
    if over:
        return over if Path(over).exists() else None
    if os.name != "nt":
        for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
            p = shutil.which(name)
            if p:
                return p
        return None
    roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    rel = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"]
    for r in rel:
        for root in roots:
            if root and (Path(root) / r).exists():
                return str(Path(root) / r)
    return None


def open_window(url: str, data: Path):
    """Open the app in its own window (no tabs or address bar). Returns the browser process, or None when the default browser was used."""
    import subprocess
    exe = find_app_browser()
    if exe:
        try:
            profile = data / "window-profile"                                    # own profile: the process lives until the window closes
            return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                                     "--no-default-browser-check", "--window-size=1440,900"])
        except OSError as e:
            print(f"Could not open an app window ({e}); using the default browser.")
    webbrowser.open(url)
    return None


def quit_running(data: Path) -> int:
    """Stop a running DroneCAD (used by the Start menu 'Stop DroneCAD' entry)."""
    f = data / "instance.json"
    if not f.exists():
        print("DroneCAD is not running.")
        return 0
    try:
        pid = json.loads(f.read_text())["pid"]
        if os.name == "nt":
            import subprocess
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True)
        else:
            os.kill(pid, 15)
    except Exception as e:                                                      # noqa: BLE001
        error_box(failure_text("DC-LAUNCH-03", f"DroneCAD could not be stopped ({e}).",
                               "Open Task Manager, find 'DroneCAD.exe' on the Details tab and choose End task; then start DroneCAD again."))
        return 1
    try:
        f.unlink()
    except OSError:
        pass
    return 0


def bundle_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def data_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = local or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    d = Path(base) / ("DroneCAD" if local else "dronecad")
    d.mkdir(parents=True, exist_ok=True)
    return d


def free_port(preferred: int = 8765) -> int:
    for p in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no free local port")


def prepare_config(shipped: Path, data: Path, version: str = APP_VERSION) -> Path:
    """Return the writable config directory, installing or upgrading it from the shipped rules."""
    cfg, stamp = data / "config", data / "config.version"
    want = f"{version}+{config_fingerprint(shipped)}"                              # the shipped files can change without a version bump
    have = stamp.read_text().strip() if stamp.exists() else None
    if cfg.exists() and have == want:
        return cfg
    if cfg.exists():
        old = (have or "unknown").split("+")[0]
        backup = data / f"config-backup-{old}"
        n = 1
        while backup.exists():
            n += 1
            backup = data / f"config-backup-{old}-{n}"
        shutil.move(str(cfg), str(backup))
        print(f"Rule files updated for DroneCAD {version}; your previous rule files are in {backup}")
    shutil.copytree(shipped, cfg)
    stamp.write_text(want)
    return cfg


def config_fingerprint(shipped: Path) -> str:
    """Short hash of every shipped rule/schema file (path and bytes)."""
    h = hashlib.sha256()
    for f in sorted(p for p in shipped.rglob("*") if p.is_file()):
        h.update(f.relative_to(shipped).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:12]


class Instance(NamedTuple):
    url: str
    port: int
    pid: int | None


def read_instance(data: Path) -> Instance | None:
    """What instance.json says about a DroneCAD started by this user (it may be stale: the process may be gone)."""
    try:
        d = json.loads((data / "instance.json").read_text())
        url = str(d["url"])
        return Instance(url, int(url.rsplit(":", 1)[1].split("/")[0]), d.get("pid"))
    except Exception:                                                           # noqa: BLE001
        return None


def is_dronecad_health(body: object) -> bool:
    """True when a /api/health reply is DroneCAD's own (and not some other program that happens to answer on the port)."""
    return isinstance(body, dict) and body.get("ok") is True and "ruleset_id" in body and "startup_issues" in body


def probe_dronecad(port: int, timeout: float = 4.0, attempts: int = 2, opener: Callable = urllib.request.urlopen) -> bool:
    """Is DroneCAD itself answering on 127.0.0.1:port? A slow answer (CAD build running) gets a second try."""
    for _ in range(attempts):
        try:
            with opener(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
                if is_dronecad_health(json.loads(r.read().decode("utf-8", "replace"))):
                    return True
                return False                                                   # something else answered: not ours
        except Exception:                                                       # noqa: BLE001
            continue
    return False


def pid_is_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))      # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return bool(ok) and code.value == 259                                # STILL_ACTIVE
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except Exception:                                                           # noqa: BLE001
        return False


def port_is_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


class StartDecision(NamedTuple):
    action: str            # "reuse": DroneCAD already runs at url, just open it.  "start": start a server on port.  "fail": nothing usable (see note)
    port: int
    url: str
    note: str              # shown to the user when not empty (e.g. which other port is used and why)


def decide_start(data: Path, preferred: int = PREFERRED_PORT, *, probe: Callable[[int], bool] | None = None,
                 port_free: Callable[[int], bool] | None = None, pid_alive: Callable[[int | None], bool] | None = None,
                 pick_free: Callable[[], int] | None = None, wait_s: float = 45.0, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, me: int | None = None) -> StartDecision:
    """Pure decision: reuse a running DroneCAD, start on the preferred port, or start on another free port (and say so)."""
    me = os.getpid() if me is None else me
    probe, port_free, pid_alive = probe or probe_dronecad, port_free or port_is_free, pid_alive or pid_is_alive
    pick_free = pick_free or (lambda: free_port(0))
    inst = read_instance(data)
    ports = [preferred] + ([inst.port] if inst and inst.port != preferred else [])
    for p in ports:
        if probe(p):
            return StartDecision("reuse", p, f"http://127.0.0.1:{p}", "")
    if inst and inst.pid and inst.pid != me and pid_alive(inst.pid):
        # a DroneCAD process of ours is alive but not answering yet (first start loads the CAD libraries for up to ~30 s) or is busy
        deadline = clock() + wait_s
        while clock() < deadline:
            if probe(inst.port):
                return StartDecision("reuse", inst.port, inst.url, "")
            sleep(1.0)
        if not port_free(inst.port):
            return StartDecision("reuse", inst.port, inst.url, "")               # alive and holding its port, only slow: do not start a second one
    if port_free(preferred):
        return StartDecision("start", preferred, f"http://127.0.0.1:{preferred}", "")
    try:
        p = pick_free()
    except Exception:                                                           # noqa: BLE001
        return StartDecision("fail", 0, "", failure_text("DC-LAUNCH-02", f"Port {preferred} is used by another program and no other local port could be opened.",
                                                         "Close programs you do not need or restart the PC, then start DroneCAD again."))
    return StartDecision("start", p, f"http://127.0.0.1:{p}",
                         f"Port {preferred} is used by another program (not DroneCAD), so DroneCAD uses port {p} instead. Address: http://127.0.0.1:{p}")


def window_outcome(elapsed_s: float, quick_s: float = QUICK_EXIT_S) -> str:
    """'closed' = the user used and closed the window; 'handed_off' = the browser process ended at once (its window lives in another, already running browser process)."""
    return "closed" if elapsed_s >= quick_s else "handed_off"


def open_default_browser(url: str, browser_open: Callable[[str], bool] = webbrowser.open) -> bool:
    try:
        ok = bool(browser_open(url))
    except Exception:                                                           # noqa: BLE001
        ok = False
    if not ok:
        error_box(failure_text("DC-LAUNCH-04", f"DroneCAD is running but no browser window could be opened automatically.",
                               f"Open your web browser and type this address: {url}"), 0x40, block=False)
    return ok


def open_existing(url: str, data: Path, opener: Callable = None, browser_open: Callable[[str], bool] = webbrowser.open, quick_s: float = QUICK_EXIT_S) -> None:
    """DroneCAD already runs: open the window for it. If the browser process ends at once, use the default browser. Never touches the server."""
    import subprocess
    proc = (opener or open_window)(url, data)
    if proc is None:
        return
    try:
        proc.wait(timeout=quick_s)
    except subprocess.TimeoutExpired:
        return                                                                  # the window stays open: done
    open_default_browser(url, browser_open)


def run_session(url: str, data: Path, server, thread, show: bool = True, *, opener: Callable = None,
                browser_open: Callable[[str], bool] = webbrowser.open, clock: Callable[[], float] = time.monotonic,
                sleep: Callable[[float], None] = time.sleep) -> int:
    """Serve until the app window is closed after real use, or (no window process to watch / handed off) until 'Stop DroneCAD'."""
    proc = (opener or open_window)(url, data) if show else None
    if proc is not None:
        t0 = clock()
        proc.wait()                                                             # returns when the window is closed (or the browser handed it off)
        if window_outcome(clock() - t0) == "closed":
            server.should_exit = True
            return 0
        print(f"The browser ended after {clock() - t0:.1f} s (handed the window to a running browser). Opening the default browser; "
              "DroneCAD keeps running until you choose 'Stop DroneCAD' in the Start menu.")
        open_default_browser(url, browser_open)
    while thread.is_alive():
        sleep(0.5)
    return 0


def start_server(root: Path, data: Path, port: int):
    state = data / "state"
    os.environ.setdefault("DRONECAD_STATE_DIR", str(state))
    os.environ.setdefault("DRONECAD_CONFIG_DIR", str(prepare_config(root / "config", data)))
    os.environ.setdefault("DRONECAD_STATIC_DIR", str(root / "frontend" / "dist"))
    os.environ.setdefault("DRONECAD_SAMPLES_DIR", str(root / "samples" / "demo"))      # demo project inputs (docs/DEMO_PROJECT.md)
    os.environ.setdefault("JOB_BACKEND", "process")                        # designs build in their own processes (backend/dronecad/app/jobs.py)
    # Desktop: single-user "local" mode. The owner works without a password (only this computer's DroneCAD window is trusted);
    # the name recorded on designs/audit entries is DRONECAD_LOCAL_USER or the Windows user name. Release sign-off still needs
    # a second named person: the owner adds them on the Users page and they "Sign in as another person" (docs/RELEASE_WORKFLOW.md).
    os.environ.setdefault("DRONECAD_AUTH", "local")
    sys.path.insert(0, str(root / "backend"))
    import uvicorn
    from dronecad.app.main import create_app

    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(300):                                                      # up to ~30 s: first start loads CAD libraries
        if server.started or not t.is_alive():
            break
        time.sleep(0.1)
    if not server.started:
        raise RuntimeError("the local server did not start; see the messages above")
    return server, t


def selftest(root: Path, data: Path, full: bool = False) -> int:
    server, _t = start_server(root, data, free_port(0))
    port = server.servers[0].sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(base + "/api/projects", timeout=10) as r:
            assert r.status == 200, "API did not answer"
        if (root / "frontend" / "dist" / "index.html").exists():                  # a source checkout without a frontend build has no dashboard to serve
            with urllib.request.urlopen(base + "/", timeout=10) as r:
                assert b"<div id=\"root\"" in r.read() or r.status == 200, "dashboard not served"
        import cadquery as cq                                                   # the CAD kernel must load in the frozen app
        assert cq.Workplane("XY").box(1, 1, 1).val().Volume() > 0.99
        import dronecad.rules.loader  # noqa: F401
        from dronecad.parallel import self_check                                # worker processes must start in the frozen app (freeze_support)
        print(self_check())
        if full:
            full_build_check(base, root)
        print("selftest OK")
        return 0
    except Exception as e:                                                      # noqa: BLE001
        print(f"selftest FAILED: {e}")
        return 1
    finally:
        server.should_exit = True


def full_build_check(base: str, root: Path) -> None:
    """Upload the bundled sample wing, confirm it and generate a printed design: exercises every CAD dependency of the frozen app."""
    import uuid

    def req(method, url, body=None, file=None):
        headers, data = {}, None
        if file:
            bd = uuid.uuid4().hex
            data = (f'--{bd}\r\nContent-Disposition: form-data; name="part_hint"\r\n\r\nauto\r\n'
                    f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="{file[0]}"\r\n'
                    f'Content-Type: application/octet-stream\r\n\r\n').encode() + file[1] + f"\r\n--{bd}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={bd}"
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        with urllib.request.urlopen(urllib.request.Request(base + url, data=data, method=method, headers=headers), timeout=900) as r:
            return json.load(r)

    def settle(url, done):
        for _ in range(400):
            x = req("GET", url)
            if x["status"] in done:
                return x
            time.sleep(3)
        raise RuntimeError(f"timed out waiting on {url}")

    sample = root / "samples" / "cad" / "wing_rough.step"
    pid = req("POST", "/api/projects", {"name": "selftest"})["id"]
    u = req("POST", f"/api/projects/{pid}/uploads", file=(sample.name, sample.read_bytes()))
    u = settle(f"/api/uploads/{u['id']}", ("AWAITING_CONFIRMATION", "FAILED"))
    a = u["ingest"]["analysis"]
    req("POST", f"/api/uploads/{u['id']}/confirm", {"part_class": a["part_class"], "unit_scale": a["unit_scale"],
        "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "selftest", "material_id": "epp_30"})
    settle(f"/api/uploads/{u['id']}", ("READY", "FAILED"))
    d = req("POST", f"/api/uploads/{u['id']}/designs", {"method": "print", "printer_id": "bambu_h2s", "material_id": "petg", "created_by": "selftest"})
    d = settle(f"/api/designs/{d['id']}", ("READY", "FAILED"))
    assert d["status"] == "READY" and d["parts"], f"design did not build: {d.get('error')}"
    fails = d["summary"]["findings"]["FAIL"]
    assert fails == 0, f"{fails} FAIL findings in the self-test design"
    print(f"full build check OK: {len(d['parts'])} parts")


def main(argv: list[str] | None = None) -> int:
    args = set(argv if argv is not None else sys.argv[1:])
    if "--version" in args:                                                     # used by the auto-update; touches no data and starts nothing
        print(APP_VERSION)
        return 0
    root, data = bundle_root(), data_dir()
    setup_output(data)
    if "--selftest" in args:
        tmp = Path(os.environ.get("DRONECAD_SELFTEST_DIR") or (data / "selftest"))
        os.environ["DRONECAD_STATE_DIR"] = str(tmp / "state")
        tmp.mkdir(parents=True, exist_ok=True)
        return selftest(root, tmp, "--full" in args)
    if "--quit" in args:
        return quit_running(data)
    show = "--no-browser" not in args
    d = decide_start(data)
    if d.action == "fail":
        error_box(d.note)
        return 1
    if d.action == "reuse":
        print(f"DroneCAD is already running at {d.url}; opening it.")
        if show:
            open_existing(d.url, data)
        return 0
    port, url = d.port, d.url
    if d.note:
        error_box(d.note, 0x40, block=False)
    inst = data / "instance.json"
    inst.write_text(json.dumps({"url": url, "pid": os.getpid()}))              # written before the (slow) start so a second click waits for this one
    try:
        server, t = start_server(root, data, port)
    except Exception as e:                                                      # noqa: BLE001
        import traceback
        traceback.print_exc()
        try:
            inst.unlink()
        except OSError:
            pass
        error_box(failure_text("DC-LAUNCH-01", f"the local DroneCAD server did not start ({e}).",
                               f"Start DroneCAD again. If it keeps failing, restart the PC and send the file {data / 'launcher.log'} to support."))
        return 1
    print(f"DroneCAD running at {url}  (data in {data / 'state'}).")
    try:
        return run_session(url, data, server, t, show)
    except KeyboardInterrupt:
        server.should_exit = True
        return 0
    finally:
        try:
            inst.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()             # a worker process of the packaged app (dronecad/parallel.py) starts here, not the launcher
    raise SystemExit(main())
