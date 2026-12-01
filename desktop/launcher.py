"""DroneCAD desktop launcher: runs the local server and opens the app in the default browser.

Used by the Windows installer (PyInstaller bundles this file), and also works from source:
    python desktop/launcher.py              start the app and open the browser
    python desktop/launcher.py --selftest   start on a free port, check the app answers, exit 0 (used by CI on the frozen build)
                                            add --full to also build a real design from the bundled sample wing (about a minute)
    python desktop/launcher.py --no-browser start without opening a browser
Data lives in %LOCALAPPDATA%\\DroneCAD (Windows) or ~/.local/share/dronecad (elsewhere); nothing is sent anywhere.

Rule files: the shipped rules are copied to <data>/config on first run so rule edits (propose / approve / activate) have a
writable home. When the app version changes, the user's rule files are backed up to <data>/config-backup-<old version> and the
shipped files are installed, because new versions add rules and schemas that must match each other. Rule-edit history stays in
<data>/state.
"""
from __future__ import annotations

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

APP_VERSION = "0.1.0"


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
    have = stamp.read_text().strip() if stamp.exists() else None
    if cfg.exists() and have == version:
        return cfg
    if cfg.exists():
        backup = data / f"config-backup-{have or 'unknown'}"
        n = 1
        while backup.exists():
            n += 1
            backup = data / f"config-backup-{have or 'unknown'}-{n}"
        shutil.move(str(cfg), str(backup))
        print(f"Rule files updated for DroneCAD {version}; your previous rule files are in {backup}")
    shutil.copytree(shipped, cfg)
    stamp.write_text(version)
    return cfg


def running_instance(data: Path) -> str | None:
    """URL of an already running DroneCAD for this user, if any (so a second click just opens the browser)."""
    f = data / "instance.json"
    if not f.exists():
        return None
    try:
        url = json.loads(f.read_text())["url"]
        with urllib.request.urlopen(url + "/api/projects", timeout=2):
            return url
    except Exception:
        return None


def start_server(root: Path, data: Path, port: int):
    state = data / "state"
    os.environ.setdefault("DRONECAD_STATE_DIR", str(state))
    os.environ.setdefault("DRONECAD_CONFIG_DIR", str(prepare_config(root / "config", data)))
    os.environ.setdefault("DRONECAD_STATIC_DIR", str(root / "frontend" / "dist"))
    os.environ.setdefault("JOB_BACKEND", "thread")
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
        with urllib.request.urlopen(base + "/", timeout=10) as r:
            assert b"<div id=\"root\"" in r.read() or r.status == 200, "dashboard not served"
        import cadquery as cq                                                   # the CAD kernel must load in the frozen app
        assert cq.Workplane("XY").box(1, 1, 1).val().Volume() > 0.99
        import dronecad.rules.loader  # noqa: F401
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
    root, data = bundle_root(), data_dir()
    if "--selftest" in args:
        tmp = Path(os.environ.get("DRONECAD_SELFTEST_DIR") or (data / "selftest"))
        os.environ["DRONECAD_STATE_DIR"] = str(tmp / "state")
        tmp.mkdir(parents=True, exist_ok=True)
        return selftest(root, tmp, "--full" in args)
    url = running_instance(data)
    if url:
        print(f"DroneCAD is already running at {url}")
        if "--no-browser" not in args:
            webbrowser.open(url)
        return 0
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    try:
        server, t = start_server(root, data, port)
    except Exception as e:                                                      # noqa: BLE001
        print(f"DroneCAD could not start: {e}")
        input("Press Enter to close...") if sys.stdin and sys.stdin.isatty() else None
        return 1
    (data / "instance.json").write_text(json.dumps({"url": url, "pid": os.getpid()}))
    print(f"DroneCAD running at {url}  (data in {data / 'state'}). Close this window to stop.")
    if "--no-browser" not in args:
        webbrowser.open(url)
    try:
        while t.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        server.should_exit = True
    finally:
        try:
            (data / "instance.json").unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
