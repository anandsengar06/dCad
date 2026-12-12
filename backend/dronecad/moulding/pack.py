"""The mould pack: what a toolmaker needs to quote and cut the mould, per moulded part, from one Make (rule MLD-PACK-001).

mould_pack/
  mould_pack_summary.html   every finding of every moulded part with its rule id, the status, the PLACEHOLDER warning and the
                            disclaimer (prints to PDF from any browser)
  mould_pack.json           status ("ready" / "needs_attention"), the issues in plain words, file list, rule ids used
  <part_no>/<part_no>.step  the part as designed (copied from the design package; else converted from the mesh when it is small;
                            else <part_no>.stl, said so in the notes)
  <part_no>/parting_pull.json  pull direction, ejection (core) side, parting plane / line, undercuts with side actions, shut-offs,
                            draft summary, vents and ejector notes, with their rule ids
  <part_no>/wall_map.json   wall-thickness samples [x, y, z, wall mm] and the min / max / uniformity summary against the rule
  <part_no>/<part_no>_draft_corrected.stl (+ draft_correction_change.json)  ONLY when the person accepted the derived
                            draft-corrected copy (moulding choice draft_fix); the original part is never changed
Deterministic: sorted keys, fixed order, no timestamps except the stored acceptance (who / when) of the choices.
"""
from __future__ import annotations

import hashlib
import html
import json
import shutil
from pathlib import Path

from . import DISCLAIMER

WORDING = ("Rule-checked is not a structural analysis, not a mould-flow simulation, not a tool design approval and not an "
           "airworthiness certification.")

# plain words per check (the numbers and places stay in the finding's own message, shown under "Why?")
PLAIN = {
    "mould.mesh": "The part's surface is not closed, so the mould checks are unreliable.",
    "mould.parting": "The mould split line is not flat: the tool needs a stepped split.",
    "mould.undercut": "Part of the shape is locked in the mould and needs a sliding core (extra tool cost).",
    "mould.shut_off": "A hole or step where the mould halves meet needs more taper, or it wears and leaves flash.",
    "mould.draft": "Some faces have too little taper (draft) to come out of the mould.",
    "mould.draft_correction": "The automatic taper copy could not be made for this shape; add the taper in CAD.",
    "mould.material": "The material has no moulding rule (shrink, flow), so the mould cannot be sized.",
    "mould.flow": "The plastic has to flow too far for the wall thickness: more gates or a thicker wall.",
    "mould.weld_line": "Flow fronts meet here and leave a weaker weld line.",
    "mould.foam_wall": "The foam wall is too thin for the beads to fill.",
    "mould.foam_fusion": "The foam section is too thick to fuse and cool well.",
    "mould.foam_uniformity": "The foam wall thickness varies a lot, so density and shrink vary.",
    "mould.wall_thin": "Thin wall: the material may not fill it.",
    "mould.wall_thick": "Thick wall: sink marks, voids or poor fusion.",
    "mould.wall_uniformity": "The wall thickness varies too much (sink or warp).",
    "mould.wall_map": "The wall thickness could not be measured.",
    "mould.ejection": "Not enough flat spots to push the part out of the mould.",
    "mould.warpage": "Long thin part: it may warp after moulding.",
    "mould.tooling": "No press or steam chest in the plant list fits this mould.",
}


PLAIN_FAMILY = {      # where the plain words differ by moulding family
    ("mould.wall_thin", "injection"): "Thin wall: the plastic may not fill it (short shot).",
    ("mould.wall_thin", "foam"): "Thin wall: the foam beads may not fill it.",
    ("mould.wall_thick", "injection"): "Thick wall: sink marks and voids.",
    ("mould.wall_thick", "foam"): "Thick wall: poor bead fusion and long cooling.",
    ("mould.wall_uniformity", "foam"): "The wall thickness varies too much (uneven density and shrink).",
}


def plain(check: str, message: str, family: str | None = None) -> str:
    return PLAIN_FAMILY.get((check, family)) or PLAIN.get(check) or message


def issues(report: dict) -> list[dict]:
    """WARN / FAIL findings grouped per (part, check, rule id), FAIL first then WARN, parts in report order. Deterministic."""
    out = []
    for p in report["parts"]:
        seen: dict[tuple, dict] = {}
        for f in p["findings"]:
            if f["status"] == "PASS":
                continue
            k = (f["check"], f["rule_id"])
            g = seen.get(k)
            if g is None:
                seen[k] = {"part_no": p["part_no"], "name": p["name"], "check": f["check"], "rule_id": f["rule_id"], "rule_version": f.get("rule_version"),
                           "status": f["status"], "plain": plain(f["check"], f["message"], p.get("family")), "message": f["message"],
                           "suggested_fix": f.get("suggested_fix") or "", "location_mm": f.get("location_mm"), "count": 1}
            else:
                g["count"] += 1
                if f["status"] == "FAIL" and g["status"] != "FAIL":
                    g.update({"status": "FAIL", "message": f["message"], "location_mm": f.get("location_mm"), "suggested_fix": f.get("suggested_fix") or ""})
        out += list(seen.values())
    order = {p["part_no"]: i for i, p in enumerate(report["parts"])}
    return sorted(out, key=lambda g: (0 if g["status"] == "FAIL" else 1, order[g["part_no"]], g["check"], g["rule_id"] or ""))


# Two rules can report the same problem on one part (e.g. MLD-FOAM-001 foam wall and MLD-WALL-FOAM wall map both say "too thin").
# The full issue list keeps both (each traceable to its rule id); the Simple card shows the problem once and names every rule.
TOPIC = {"mould.foam_wall": "thin_wall", "mould.wall_thin": "thin_wall",
         "mould.foam_uniformity": "uniformity", "mould.wall_uniformity": "uniformity"}


def top_issues(iss: list[dict], n: int) -> list[dict]:
    """One line per (part, problem): issues already sorted FAIL first, so the first of a topic is the worst; the others' rule ids are
    listed under also_rule_ids. Deterministic."""
    out: list[dict] = []
    by: dict[tuple, dict] = {}
    for g in iss:
        k = (g["part_no"], TOPIC.get(g["check"], g["check"] + "|" + (g["rule_id"] or "")))
        if k in by:
            if g["rule_id"] and g["rule_id"] != by[k]["rule_id"] and g["rule_id"] not in by[k]["also_rule_ids"]:
                by[k]["also_rule_ids"].append(g["rule_id"])
            continue
        by[k] = dict(g, also_rule_ids=[])
        out.append(by[k])
    return out[:n]


def part_files(rep: dict, choices: dict | None) -> list[str]:
    no = rep["part_no"]
    files = [f"{no}/{no}.step", f"{no}/parting_pull.json"]
    if rep.get("wall_map"):
        files.append(f"{no}/wall_map.json")
    if accepted_draft_fix(rep, choices):
        files += [f"{no}/{no}_draft_corrected.stl", f"{no}/draft_correction_change.json"]
    return files


def accepted_draft_fix(rep: dict, choices: dict | None) -> bool:
    """The derived draft-corrected copy goes into the pack only when a person ACCEPTED it (stored choice) and it was made."""
    ch = (choices or {}).get(rep["part_no"]) or {}
    return bool(ch.get("draft_fix")) and (rep.get("draft_correction") or {}).get("status") == "derived"


def summary(report: dict, rules, choices: dict | None = None) -> dict:
    """The mould pack status the Simple card and the pack itself show."""
    P = rules.mould_pack
    iss = issues(report)
    files = ["mould_pack_summary.html", "mould_pack.json"] + [f for p in report["parts"] for f in part_files(p, choices)]
    parts = []
    for p in report["parts"]:
        n = sum(1 for g in iss if g["part_no"] == p["part_no"])
        parts.append({"part_no": p["part_no"], "name": p["name"], "family": p["family"], "status": "ready" if n == 0 else "needs_attention",
                      "attention_count": n, "pull_axis": p["parting"]["axis"], "eject": p["eject"], "parting_planar": p["parting"].get("planar"),
                      "draft_accepted": accepted_draft_fix(p, choices)})
    status = "no_moulded_parts" if not report["parts"] else ("ready" if not iss else "needs_attention")
    return {"status": status, "attention_count": len(iss), "fail_count": sum(1 for g in iss if g["status"] == "FAIL"),
            "top_issues": top_issues(iss, P.top_issues_count), "problem_count": len(top_issues(iss, 10**6)), "issues": iss, "parts": parts, "files": files, "folder": "mould_pack",
            "placeholder_rules": report["placeholder_rules"], "placeholder_note": "Every rule value is PLACEHOLDER until the engineers release moulding.yaml."
            if report["placeholder_rules"] else "", "disclaimer": DISCLAIMER, "wording": WORDING, "rule_id": P.rule_id, "rule_version": P.version,
            "summary_format": P.summary_format, "not_moulded": report["not_moulded"],
            "rule_ids_used": sorted(set(report["rule_ids_used"]) | {P.rule_id} | {g["rule_id"] for g in iss if g["rule_id"]})}


def parting_pull(rep: dict) -> dict:
    """The toolmaker-readable pull / parting / undercut data of one part."""
    pa = rep["parting"]
    ej = rep.get("ejection") or {}
    return {"part_no": rep["part_no"], "name": rep["name"], "family": rep["family"], "material_id": rep["material_id"], "units": "mm, degrees",
            "pull": {"axis": pa["axis"], "chosen_by": rep["pull"]["chosen_by"], "rule": rep["pull"]["rule"],
                     "ejection_half": f"{pa['core_half']}{pa['axis']}", "cavity_half": f"{pa['cavity_half']}{pa['axis']}",
                     "convention": "the core (ejection, moving) half withdraws along ejection_half; the cavity half along cavity_half"},
            "parting": {k: pa.get(k) for k in ("planar", "level_mm", "level_range_mm", "length_mm", "edges", "loops", "rule_id")},
            "undercuts": [{k: s.get(k) for k in ("id", "action", "direction", "area_mm2", "centre_mm", "bbox_mm", "free_pct")} for s in rep["side_actions"]],
            "shut_offs": rep["shut_offs"],
            "draft": {k: rep["draft"].get(k) for k in ("rule_id", "required_deg", "cosmetic_side", "min_draft_deg", "deficient_area_mm2", "deficiency_count")}
            | {"deficiencies": [{k: d.get(k) for k in ("id", "half", "surface", "min_draft_deg", "required_deg", "area_mm2", "centre_mm")} for d in rep["draft"]["deficiencies"]]},
            "ejection": {k: ej.get(k) for k in ("rule_id", "status", "message", "pin_diameter_mm", "push_direction", "pins")} if ej else None,
            "vents": rep.get("vents"), "shrink": rep.get("shrink"), "disclaimer": DISCLAIMER}


def _fixed_step_header(path: Path) -> None:
    """OCC writes the wall-clock time and a per-process product counter into the STEP file: pin both so the same part always gives the same file (deterministic pack)."""
    import re
    t = path.read_text(errors="replace", encoding="utf-8")
    t = re.sub(r"(FILE_NAME\('[^']*',')[^']*(')", r"\g<1>2000-01-01T00:00:00\g<2>", t, count=1)
    path.write_text(re.sub(r"(STEP translator [\d.]+) \d+'", r"\g<1> 1'", t), encoding="utf-8")      # per-process product counter


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str), encoding="utf-8")


def write(out_dir: Path, report: dict, internals: dict, rules, choices: dict | None, step_sources: dict[str, Path], title: str) -> dict:
    """Write mould_pack/ into out_dir; returns {relative path: sha256}. `internals[part_no]` from part_report; `step_sources` maps a
    part number to the design package STEP of that part (when one exists). Never modifies a source file or mesh."""
    from .export import _stl, mesh_to_step
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    P = rules.mould_pack
    sm = summary(report, rules, choices)
    notes: dict[str, list[str]] = {}
    for p in report["parts"]:
        no = p["part_no"]
        d = out_dir / no
        d.mkdir()
        n: list[str] = []
        i = internals.get(no) or {}
        step = d / f"{no}.step"
        src = step_sources.get(no)
        if src is not None and src.exists():
            shutil.copyfile(src, step)
        elif i.get("mesh") is not None and len(i["mesh"].faces) <= P.part_step_max_triangles_count:
            try:
                mesh_to_step(i["mesh"], step)
                _fixed_step_header(step)
                n.append(f"{no}.step converted from the triangle mesh (no exact STEP in the package).")
            except Exception as e:  # noqa: BLE001 - OCC failure: the STL is the deliverable, said so
                step.unlink(missing_ok=True)
                _stl(i["mesh"], d / f"{no}.stl")
                n.append(f"MOULD_PACK_STEP_FAILED: STEP conversion failed ({type(e).__name__}); {no}.stl given instead.")
        elif i.get("mesh") is not None:
            _stl(i["mesh"], d / f"{no}.stl")
            n.append(f"MOULD_PACK_STEP_TOO_LARGE: {len(i['mesh'].faces)} triangles, above {P.part_step_max_triangles_count} ({P.rule_id}); "
                     f"{no}.stl given instead.")
        _dump(d / "parting_pull.json", parting_pull(p))
        if p.get("wall_map"):
            _dump(d / "wall_map.json", {**p["wall_map"], "part_no": no, "samples_mm": i.get("wall_samples") or [],
                                        "samples_format": "[x, y, z, wall_mm] per area-stratified surface sample"})
        if accepted_draft_fix(p, choices) and i.get("derived") is not None:
            _stl(i["derived"], d / f"{no}_draft_corrected.stl")
            _dump(d / "draft_correction_change.json", {**p["draft_correction"], "accepted": (choices or {}).get(no),
                                                       "note": "DERIVED copy; the original part and its STEP are unchanged"})
        if n:
            notes[no] = n
    actual = sorted(str(f.relative_to(out_dir).as_posix()) for f in out_dir.rglob("*") if f.is_file())
    sm = {**sm, "files": ["mould_pack_summary.html", "mould_pack.json"] + actual, "notes": notes, "title": title}
    _dump(out_dir / "mould_pack.json", sm)
    (out_dir / "mould_pack_summary.html").write_text(summary_html(report, sm, title, choices), encoding="utf-8")
    return {f.relative_to(out_dir).as_posix(): _sha(f) for f in sorted(out_dir.rglob("*")) if f.is_file()}


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def summary_html(report: dict, sm: dict, title: str, choices: dict | None) -> str:
    """One printable sheet: status, PLACEHOLDER warning, disclaimer, per part pull / parting / wall / vents and EVERY finding with
    its rule id. Self-contained (no scripts, no external files); works in light and dark print."""
    st = {"ready": "Mould pack ready", "needs_attention": f"Mould pack needs attention ({sm['attention_count']})",
          "no_moulded_parts": "No moulded parts"}[sm["status"]]
    H = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>",
         f"<title>Mould pack - {_e(title)}</title><style>",
         ":root{color-scheme:light dark;--fg:#1d232b;--bg:#fff;--mut:#5d6773;--line:#d7dde4;--warn:#a15c00;--fail:#b3261e;--pass:#1e7a46}",
         "@media (prefers-color-scheme:dark){:root{--fg:#e6eaef;--bg:#14181d;--mut:#9aa5b1;--line:#2e3640;--warn:#f0b35a;--fail:#ff8a80;--pass:#6fd39a}}",
         "body{font:14px/1.45 system-ui,sans-serif;color:var(--fg);background:var(--bg);max-width:1100px;margin:0 auto;padding:16px}",
         "table{border-collapse:collapse;width:100%;margin:8px 0 16px}td,th{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left;vertical-align:top}",
         ".wrap{overflow-x:auto}.FAIL{color:var(--fail);font-weight:600}.WARN{color:var(--warn);font-weight:600}.PASS{color:var(--pass)}",
         ".box{border:2px solid var(--warn);padding:8px 12px;border-radius:8px;margin:10px 0}code{font-size:12px}.mut{color:var(--mut)}",
         "</style></head><body>",
         f"<h1>Mould pack - {_e(title)}</h1>",
         f"<p data-status='{_e(sm['status'])}'><b>{_e(st)}</b>. {len(report['parts'])} moulded part(s), {report['volume']['aircraft_per_month']:,.0f} aircraft/month, "
         f"rule set <code>{_e(report['ruleset_id'])}</code>, pack rule <code>{_e(sm['rule_id'])}</code>.</p>"]
    if sm["placeholder_rules"]:
        H.append("<div class='box'><b>PLACEHOLDER:</b> every limit, draft angle, wall, shrink, vent and press value in this pack is a PLACEHOLDER "
                 "example from moulding.yaml, not approved engineering data. Do not cut steel from these numbers.</div>")
    H.append(f"<p class='box'><b>{_e(sm['wording'])}</b><br>{_e(report['disclaimer'])}</p>")
    if sm["top_issues"]:
        H.append("<h2>What needs attention</h2><div class='wrap'><table><tr><th>Status</th><th>Part</th><th>Issue</th><th>Rule</th><th>Detail</th></tr>")
        for g in sm["issues"]:
            H.append(f"<tr><td class='{g['status']}'>{g['status']}</td><td>{_e(g['part_no'])}</td><td>{_e(g['plain'])}</td><td><code>{_e(g['rule_id'])}</code></td>"
                     f"<td>{_e(g['message'])}{' (+' + str(g['count'] - 1) + ' more)' if g['count'] > 1 else ''}</td></tr>")
        H.append("</table></div>")
    for p in report["parts"]:
        pa = p["parting"]
        w = p.get("wall_map") or {}
        v = p.get("vents") or {}
        ch = (choices or {}).get(p["part_no"])
        H.append(f"<h2>{_e(p['part_no'])} {_e(p['name'])}</h2><p>{_e(p['family'])}, material <code>{_e(p['material_id'])}</code>, "
                 f"pull <b>{_e(pa['axis'].upper())}</b> (ejection side {_e(pa['core_half'])}{_e(pa['axis'])}, {_e(p['pull']['chosen_by'])}), "
                 f"parting {'flat plane at ' + _e(pa.get('level_mm')) + ' mm' if pa.get('planar') else 'STEPPED (' + _e(pa.get('level_range_mm')) + ' mm)'}, "
                 f"parting line {_e(pa.get('length_mm'))} mm, {len(p['side_actions'])} undercut region(s)."
                 + (f" Choices accepted by {_e(ch.get('by'))} at {_e(ch.get('at'))}." if ch else "") + "</p>")
        H.append(f"<p>Draft: minimum {_e(p['draft']['min_draft_deg'])} deg, required {_e(p['draft']['required_deg'])} (<code>{_e(p['draft']['rule_id'])}</code>), "
                 f"{p['draft']['deficiency_count']} region(s) below the rule."
                 + (f" Wall: {_e(w.get('min_mm'))} to {_e(w.get('max_mm'))} mm, 10th-90th percentile {_e(w.get('p10_mm'))}-{_e(w.get('p90_mm'))} mm, "
                    f"rule {_e(w.get('min_wall_mm'))}-{_e(w.get('max_wall_mm'))} mm (<code>{_e(w.get('rule_id'))}</code>)." if w else "")
                 + (f" Vents: {_e(v.get('note'))} (<code>{_e(v.get('rule_id'))}</code>)" if v else "") + "</p>")
        if accepted_draft_fix(p, choices):
            H.append("<p>Includes the ACCEPTED derived draft-corrected copy; the original part is unchanged.</p>")
        H.append("<div class='wrap'><table><tr><th>Status</th><th>Check</th><th>Rule</th><th>Finding</th><th>Where (mm)</th></tr>")
        for f in sorted(p["findings"], key=lambda f: {"FAIL": 0, "WARN": 1, "PASS": 2}[f["status"]]):
            H.append(f"<tr><td class='{f['status']}'>{f['status']}</td><td>{_e(f['check'])}</td><td><code>{_e(f['rule_id'])}</code></td>"
                     f"<td>{_e(f['message'])}{('<br><span class=mut>Fix: ' + _e(f['suggested_fix']) + '</span>') if f.get('suggested_fix') else ''}</td>"
                     f"<td>{_e(f.get('location_mm') or '')}</td></tr>")
        H.append("</table></div>")
        if sm["notes"].get(p["part_no"]):
            H.append("<p class='mut'>" + "<br>".join(_e(x) for x in sm["notes"][p["part_no"]]) + "</p>")
    if report["not_moulded"]:
        H.append("<h2>Not moulded</h2><p class='mut'>" + "; ".join(f"{_e(x['part_no'])} ({_e(x['reason'])})" for x in report["not_moulded"]) + "</p>")
    H.append("<h2>Files</h2><ul>" + "".join(f"<li><code>{_e(f)}</code></li>" for f in sm["files"]) + "</ul>")
    H.append("<h2>Rules used</h2><p>" + ", ".join(f"<code>{_e(x)}</code>" for x in sm["rule_ids_used"]) + "</p>")
    H.append(f"<p class='mut'>{_e(sm['wording'])}</p></body></html>")
    return "\n".join(H) + "\n"
