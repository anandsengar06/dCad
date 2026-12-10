"""DEMO marking of EVERY file that leaves a demo project through a download route.

One response middleware instead of a patch per route: any successful GET whose answer is an attachment (Content-Disposition) or a file
(model / zip / dxf ...) and whose URL names a design, upload, project, bay set, change request or variant set of the demo project is
re-written with the DEMO line before it is sent: zip (every member, manifest hashes refreshed), xlsx (DEMO sheet), csv / md / txt / svg / html /
json / dxf / step / stl text. The stored files are never changed, only the copy that is sent; geometry (glb, binary stl, step shapes) is not
altered. The file name gets '-DEMO'. Uploads of the user's own files (original) are not touched. Idempotent."""
from __future__ import annotations

import hashlib
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

from starlette.requests import Request
from starlette.responses import Response

from . import DEMO_KEY, DEMO_LINE

SHORT = "DEMO - NOT A PRODUCTION FILE (sample data)"
_PATH = re.compile(r"^/api/(designs|uploads|projects|bay-sets|change-requests|variant-sets)/(\d+)(?:/|$)")
STAMPED = {".zip", ".xlsx", ".md", ".txt", ".csv", ".svg", ".html", ".json", ".dxf", ".step", ".stp", ".stl"}
_CMP = re.compile(r"^/api/designs/(\d+)/compare/(\d+)")


def project_id_of(s, path: str):
    """Project id behind a download URL, or None when the URL is not about one project."""
    from dronecad.app.db import Design, Upload
    m = _PATH.match(path)
    if not m:
        return None
    kind, ident = m.group(1), int(m.group(2))
    if kind == "projects":
        return ident
    if kind == "designs":
        d = s.get(Design, ident)
        return d.project_id if d else None
    if kind == "uploads":
        if path.endswith("/original"):
            return None                               # the person's own file comes back as it was sent
        u = s.get(Upload, ident)
        return u.project_id if u else None
    if kind == "bay-sets":
        from dronecad.app.baygen_service import BaySet
        b = s.get(BaySet, ident)
        return b.project_id if b else None
    if kind == "change-requests":
        from dronecad.app.changereq_service import ChangeRequest
        r = s.get(ChangeRequest, ident)
        return r.project_id if r else None
    from dronecad.variants.db import VariantSet
    v = s.get(VariantSet, ident)
    return v.project_id if v else None


def _xlsx(data: bytes) -> bytes:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data))
    if "DEMO" not in wb.sheetnames:
        ws = wb.create_sheet("DEMO", 0)
        ws["A1"], ws["A2"] = SHORT, DEMO_LINE
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _step(t: str) -> str:
    if SHORT in t[:600]:
        return t
    return re.sub(r"FILE_DESCRIPTION\s*\(\s*\(\s*'", f"FILE_DESCRIPTION(('{SHORT}','", t, count=1) if "FILE_DESCRIPTION" in t[:2000] else t


def stamp_bytes(name: str, data: bytes) -> bytes:
    """The DEMO line added to one file's bytes; unknown or binary-geometry formats are returned unchanged."""
    suf = Path(name).suffix.lower()
    try:
        if suf == ".zip":
            return _zip(data)
        if suf == ".xlsx":
            return _xlsx(data)
        if suf in (".md", ".txt"):
            t = data.decode("utf-8")
            return data if t.startswith("DEMO") else f"{SHORT}\n\n{t}".encode()
        if suf == ".csv":
            t = data.decode("utf-8")
            return data if t.startswith("# DEMO") else f"# {SHORT}\n{t}".encode()
        if suf in (".svg", ".html"):
            t = data.decode("utf-8")
            return data if "DEMO - NOT A PRODUCTION" in t else (t + f"\n<!-- {SHORT} -->\n").encode()
        if suf == ".json":
            j = json.loads(data)
            if isinstance(j, dict) and "demo" not in j:
                j["demo"] = {"key": DEMO_KEY, "notice": DEMO_LINE}
                return json.dumps(j, indent=1).encode()
            return data
        if suf == ".dxf":
            t = data.decode("utf-8", "replace")
            return data if t.startswith("999\nDEMO") else f"999\n{SHORT}\n{t}".encode()
        if suf in (".step", ".stp"):
            return _step(data.decode("utf-8")).encode()
        if suf == ".stl" and data[:5] == b"solid" and b"facet" in data[:400]:
            t = data.decode("utf-8")
            return data if t.startswith("solid DEMO") else re.sub(r"^solid\s*", "solid DEMO_NOT_PRODUCTION ", t, count=1).encode()
    except (UnicodeDecodeError, ValueError, KeyError, OSError, zipfile.BadZipFile):
        return data
    return data


def _zip(data: bytes) -> bytes:
    from .guard import mark_package
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "p"
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            z.extractall(root)
        mark_package(root, "download")
        for f in sorted(root.rglob("*")):                          # members that mark_package does not know (dxf, step, json ...)
            if f.is_file() and f.suffix.lower() in (".dxf", ".step", ".stp", ".json", ".html") and f.name not in ("manifest.json",):
                f.write_bytes(stamp_bytes(f.name, f.read_bytes()))
        man = root / "manifest.json"
        if man.exists():                                           # hashes follow the stamped members
            m = json.loads(man.read_text(encoding="utf-8"))
            if isinstance(m.get("files"), dict):
                for rel in list(m["files"]):
                    p = root / rel
                    if p.is_file():
                        m["files"][rel] = hashlib.sha256(p.read_bytes()).hexdigest()
                man.write_text(json.dumps(m, indent=1), encoding="utf-8")
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for n in dict.fromkeys(names + ["DEMO_NOTICE.txt"]):
                p = root / n
                if p.is_file():
                    z.write(p, n)
        return out.getvalue()


def _filename(cd: str) -> str | None:
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd or "")
    return m.group(1) if m else None


def install_stamp(app, sm) -> None:
    from starlette.middleware.base import BaseHTTPMiddleware

    class DemoStamp(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            resp = await call_next(request)
            if request.method != "GET" or resp.status_code != 200 or not request.url.path.startswith("/api/"):
                return resp
            name = _filename(resp.headers.get("content-disposition", ""))
            if not name or Path(name).suffix.lower() not in STAMPED:
                return resp
            try:
                with sm() as s:
                    pid = project_id_of(s, request.url.path)
                    from dronecad.app.db import Project
                    p = s.get(Project, pid) if pid else None
                    demo = bool(p is not None and p.demo_key)
            except Exception:                                       # a lookup problem must never break a download of real work
                return resp
            if not demo:
                return resp
            body = b"".join([chunk async for chunk in resp.body_iterator])
            new = stamp_bytes(name, body)
            stem, dot, ext = name.rpartition(".")
            newname = name if "-DEMO" in name else (f"{stem}-DEMO.{ext}" if dot else f"{name}-DEMO")
            headers = {k: v for k, v in resp.headers.items() if k.lower() not in ("content-length", "content-disposition", "etag", "last-modified")}
            headers["Content-Disposition"] = f'attachment; filename="{newname}"'
            headers["X-Demo-Stamped"] = "1"
            return Response(new, status_code=200, headers=headers)

    app.add_middleware(DemoStamp)
