"""Server-side rules that keep the demo project from ever being mistaken for real work."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

from fastapi import HTTPException

from . import DEMO_KEY, DEMO_LINE, NOT_RELEASABLE


def is_demo_project(p) -> bool:
    return bool(p is not None and getattr(p, "demo_key", None))


def is_demo_design(s, d) -> bool:
    from dronecad.app.db import Project
    return d is not None and is_demo_project(s.get(Project, d.project_id))


def not_releasable_error() -> HTTPException:
    return HTTPException(409, {"code": NOT_RELEASABLE, "message": "This design belongs to the built-in demo project (sample data from illustrative inputs). "
                                 "Demo designs stay DRAFT/READY forever: they cannot be submitted, reviewed, approved or released.",
                               "hint": "Open your own project to release real work, or Reset the demo project to rebuild it."})


def refuse_if_demo(s, d) -> None:
    if is_demo_design(s, d):
        raise not_releasable_error()


def demo_reason() -> str:
    return f"{NOT_RELEASABLE}: Demo project: cannot be released."


def mark_package(src: Path, label: str) -> None:
    """Put the DEMO line on every human-readable file of a package directory and record it in manifest.json (hashes refreshed).
    Idempotent. Geometry files are untouched; the package is named DEMO by the caller."""
    (src / "DEMO_NOTICE.txt").write_text(f"{DEMO_LINE}\n\nPackage: {label}\nRule values are PLACEHOLDER; checks are rule checks, not structural analysis or airworthiness.\n", encoding="utf-8")
    touched = []
    for f in sorted(src.rglob("*")):
        if not f.is_file() or f.name in ("DEMO_NOTICE.txt", "manifest.json"):
            continue
        suf = f.suffix.lower()
        try:
            if suf in (".md", ".txt"):
                t = f.read_text(encoding="utf-8")
                if not t.startswith("DEMO"):
                    f.write_text(f"DEMO - NOT A PRODUCTION FILE (sample data)\n\n{t}", encoding="utf-8")
                    touched.append(f)
            elif suf == ".csv":
                t = f.read_text(encoding="utf-8")
                if not t.startswith("# DEMO"):
                    f.write_text(f"# DEMO - NOT A PRODUCTION FILE (sample data)\n{t}", encoding="utf-8")
                    touched.append(f)
            elif suf == ".svg":
                t = f.read_text(encoding="utf-8")
                if "<!-- DEMO" not in t:
                    f.write_text(t + "\n<!-- DEMO - NOT A PRODUCTION FILE (sample data) -->\n", encoding="utf-8")
                    touched.append(f)
            elif suf == ".xlsx":
                from openpyxl import load_workbook
                wb = load_workbook(f)
                if "DEMO" not in wb.sheetnames:
                    ws = wb.create_sheet("DEMO", 0)
                    ws["A1"] = "DEMO - NOT A PRODUCTION FILE (sample data)"
                    ws["A2"] = DEMO_LINE
                    wb.save(f)
                    touched.append(f)
        except (UnicodeDecodeError, OSError, KeyError, ValueError):
            continue
    man = src / "manifest.json"
    if man.exists():
        m = json.loads(man.read_text(encoding="utf-8"))
        m["demo"] = {"key": DEMO_KEY, "notice": DEMO_LINE}
        files = m.get("files")
        if isinstance(files, dict):
            for rel in list(files):
                p = src / rel
                if p.is_file():
                    files[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        man.write_text(json.dumps(m, indent=1), encoding="utf-8")


def demo_csv(text: str) -> str:
    return text if text.startswith("# DEMO") else f"# DEMO - NOT A PRODUCTION FILE (sample data)\n{text}"
