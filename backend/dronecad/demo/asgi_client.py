"""Tiny synchronous client that calls the app's OWN routes in-process (no network, no extra dependency).

The demo project is built by calling the real API (the same routes the web page uses), with the credentials of the person who
clicked 'Create the demo project'. So every step is permission-checked, audited and rule-checked exactly like a manual action, and
nothing is written to the database behind the API's back. Runs in a worker thread (it starts its own event loop)."""
from __future__ import annotations

import asyncio
import json as _json
import uuid
from typing import Any, Optional
from urllib.parse import urlencode

FORWARD = ("authorization", "cookie", "origin", "host", "x-forwarded-proto")


class ApiResult:
    def __init__(self, status: int, headers: dict, body: bytes):
        self.status, self.headers, self.body = status, headers, body

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self) -> Any:
        return _json.loads(self.body.decode("utf-8")) if self.body else None

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def detail(self) -> str:
        """CODE: message Hint: ... of an error answer, for the demo job's own error message."""
        try:
            d = self.json().get("detail")
        except Exception:                                   # noqa: BLE001
            return self.text[:300]
        if isinstance(d, dict):
            return f"{d.get('code', '')}: {d.get('message', '')} {('Hint: ' + d['hint']) if d.get('hint') else ''}".strip()
        return str(d)[:600]


def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    b = "----dronecad" + uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, (fn, data, ctype) in files.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + data + b"\r\n")
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={b}"


class InProcessClient:
    def __init__(self, app, forward_headers: Optional[dict] = None, client_host: str = "127.0.0.1"):
        self.app, self.client_host = app, client_host
        self.headers = {k.lower(): v for k, v in (forward_headers or {}).items() if k.lower() in FORWARD}
        self.headers.setdefault("host", "127.0.0.1")

    def request(self, method: str, path: str, *, json: Any = None, fields: Optional[dict] = None, files: Optional[dict] = None,
                query: Optional[dict] = None) -> ApiResult:
        headers = dict(self.headers)
        body = b""
        if files is not None:
            body, ctype = _multipart(fields or {}, files)
            headers["content-type"] = ctype
        elif json is not None:
            body = _json.dumps(json).encode()
            headers["content-type"] = "application/json"
        qs = urlencode(query or {})
        return asyncio.run(self._call(method.upper(), path, qs, headers, body))

    def get(self, path, **kw): return self.request("GET", path, **kw)
    def post(self, path, **kw): return self.request("POST", path, **kw)
    def patch(self, path, **kw): return self.request("PATCH", path, **kw)
    def put(self, path, **kw): return self.request("PUT", path, **kw)
    def delete(self, path, **kw): return self.request("DELETE", path, **kw)

    async def _call(self, method, path, qs, headers, body) -> ApiResult:
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
                 "raw_path": path.encode(), "query_string": qs.encode(), "root_path": "",
                 "headers": [(k.encode("latin-1"), str(v).encode("latin-1")) for k, v in headers.items()] + [(b"content-length", str(len(body)).encode())],
                 "client": (self.client_host, 50000), "server": ("127.0.0.1", 80), "state": {}}
        sent = {"done": False}
        status, rheaders, chunks = {"s": 500}, {}, []

        async def receive():
            if not sent["done"]:
                sent["done"] = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(3600)                      # no disconnect

        async def send(msg):
            if msg["type"] == "http.response.start":
                status["s"] = msg["status"]
                rheaders.update({k.decode().lower(): v.decode() for k, v in msg.get("headers", [])})
            elif msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b""))

        await self.app(scope, receive, send)
        return ApiResult(status["s"], rheaders, b"".join(chunks))
