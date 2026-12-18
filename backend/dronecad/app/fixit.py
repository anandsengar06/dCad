"""Fix-it: which findings DroneCAD can fix itself, and what exactly would change (docs/FIX_IT.md).

A fix is ONE change to a parameter that DroneCAD's own generator, or the design record, already takes. Applying fixes never edits the
user's upload or the current version: it makes a corrected copy (version N+1) through the normal generation job, so the same rules check
it again. This module is pure and deterministic: the same design view (options, findings, balance report, parts) always gives the same
fixes, in the same order, with the same ids and values. Values come from the rule or the computed suggestion, never invented:

  print.supports (PRC-PRINT-001, WARN)      supports_accepted: + the part   (design-record choice: print that part with tree supports)
  SEGMENTS_DO_NOT_FIT (failed version)      segments: N -> automatic       (the generator then picks the fewest segments that fit the printer)
  balance.cg_envelope (BAL-CG-001)          point_masses: + 'Ballast (suggested)' with the mass and x of the balance suggestion

Everything else is listed as not fixable here, with the reason (as-drawn geometry is never edited; a rule that gives no value is not
guessed). Rule-checked only: not a structural analysis or an airworthiness certification.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Iterable, Optional

BALLAST_NAME = "Ballast (suggested)"
THICKEN_CLASSES = ("wing", "horizontal_tail")        # span along y, thickness along z in the normalised frame
THICKEN_MARGIN = 1.05                                 # 5 % over the rule minimum, so rounding and the 10th-percentile wall still clear it
THICKEN_MAX = 2.0                                     # beyond this the aerofoil is no longer the same wing: change the method or the CAD instead
_WALL_RE = re.compile(r"Wall ([0-9.]+) mm \(10th percentile\) is below the bead-foam minimum ([0-9.]+) mm")
FIXABLE_ERRORS = ("SEGMENTS_DO_NOT_FIT",)          # a FAILED version with one of these errors can be fixed by a parameter
FIXABLE_METHODS_PRINT = ("print",)
NOT_ANALYSIS = "Rule checks against the configured rule set only; not a structural analysis or airworthiness certification."
SKIP_OPTION_KEYS = ("point_masses_log", "point_masses_updated", "corrected_copy", "previous_design_id", "change_request_id")


class FixError(Exception):
    """Fail loudly: CODE + message + hint, with an HTTP status for the API."""

    def __init__(self, status: int, code: str, message: str, hint: str = "", **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.hint, self.extra = status, code, message, hint, extra

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint, **self.extra}


def _r(v: float, n: int = 2) -> float:
    v = round(float(v), n)
    return 0.0 if v == 0 else v


def basis_of(design_id: int, options: dict, findings: list, balance_findings: list, ruleset_id: Optional[str], error: Optional[dict] = None) -> str:
    """Fingerprint of everything a fix is computed from. A preview's basis that no longer matches the design means the version changed
    after the preview (point masses edited, regenerated, rules changed): applying it is refused as FIX_STALE."""
    opts = {k: v for k, v in (options or {}).items() if k not in ("point_masses_log", "point_masses_updated")}
    blob = json.dumps({"d": design_id, "o": opts, "f": findings or [], "b": balance_findings or [], "r": ruleset_id, "e": error or None},
                      sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def _reason(check: str, part_no: Optional[str], as_drawn: set, method: str) -> tuple[str, str]:
    """(code, plain reason) for a finding DroneCAD does not fix itself."""
    if part_no and part_no in as_drawn:
        return ("AS_DRAWN", "This part is made as drawn from your file. DroneCAD never changes drawn geometry: change it in your CAD and upload again.")
    if method == "assembly" and part_no:
        return ("ASSEMBLY_PART", "This part was made by the whole-airframe Make. Change its process or build in the Make plan, or the body in your CAD.")
    t = check.split(".", 1)[1] if "." in check else check
    if check.startswith(("mould.", "dfm.")) and t in ("foam_wall", "wall", "foam_uniformity", "undercut", "parting", "shut_off", "sharp_corner", "draft"):
        if t == "draft":
            return ("NO_PARAMETER", "The draft-corrected copy the moulding module offers is recorded only and does not change the shells, so it would "
                                    "not clear this. Add draft in your CAD.")
        return ("AS_DRAWN_SHAPE", "This comes from the outer shape you drew. DroneCAD does not change the drawn shape (that would change the "
                                  "aerofoil), so there is no setting to change here. Follow 'What to do' in your CAD.")
    if check == "balance.point_masses":
        return ("NEEDS_YOU", "Only you know the battery, motor and payload masses and where they sit. Enter them on the Balance tab.")
    if check == "analysis.structural":
        return ("ALWAYS_SHOWN", "This reminder is always shown: DroneCAD checks rules, it does not analyse strength.")
    if check == "print.layer_direction":
        return ("NO_PARAMETER", "The generator already picks the best print orientation; no setting changes it.")
    if check.startswith("mass."):
        return ("NO_RULE_VALUE", "The rules give no target infill or skin for this, so DroneCAD would have to invent a value.")
    if check == "balance.cg_envelope":
        return ("NO_SUGGESTION", "The balance suggestion has no ballast amount for this design (see the Balance tab), so there is nothing to add.")
    if check == "print.build_volume":
        return ("NO_PARAMETER", "Generated segments already fit the printer, so this part does not fit in any orientation: use a larger printer "
                                "(printers.yaml) or split the part in CAD.")
    return ("NO_PARAMETER", "No DroneCAD setting changes this. Follow 'What to do'.")


def _part_title(part_no: Optional[str], labels: dict) -> str:
    if not part_no:
        return "the whole design"
    lab = labels.get(part_no)
    return f"{lab} ({part_no})" if lab and lab != part_no else part_no


def _rounding_text(bal: dict) -> str:
    ex = bal.get("exact_mass_g")
    if bal.get("rounding") == "ceil" and ex is not None:
        return (f" The suggestion rounds the exact {ex:g} g up to {bal.get('mass_g'):g} g (whole grams) so the CG lands clear of the warn margin, "
                "not on its edge.")
    if bal.get("rounding") == "not_clear" and ex is not None:
        return (f" The exact {ex:g} g is rounded up to {bal.get('mass_g'):g} g, but at this arm no whole-gram ballast lands the CG clear of the "
                "warn margin: the copy will likely still show a warning.")
    return ""


def propose(*, method: str, options: dict, findings: list, balance: Optional[dict], parts: Iterable[dict], as_drawn: Iterable[str] = (),
            printer: Optional[dict] = None, error: Optional[dict] = None, part_class: Optional[str] = None,
            control_surfaces: Optional[list] = None) -> dict:
    """The fixes available for this design view and the findings that are not fixable here (with reasons).

    findings: the design's stored findings (dicts). balance: the balance report exactly as the release gate evaluates it (or None when it
    could not be computed); its findings are included. parts: [{part_no, label?, process?}]. printer: {id, build_volume_mm} for wording."""
    opts = options or {}
    labels = {p["part_no"]: (p.get("label") or p.get("name") or p["part_no"]) for p in parts}
    as_drawn = set(as_drawn)
    allf = list(findings or []) + list((balance or {}).get("findings") or [])
    fixes: list[dict] = []
    unavailable: list[dict] = []
    seen: set[str] = set()
    accepted = sorted(set(opts.get("supports_accepted") or []))
    err = error or {}
    if err.get("code") == "SEGMENTS_DO_NOT_FIT" and method in FIXABLE_METHODS_PRINT and isinstance(opts.get("segments"), int):
        pr = printer or {}
        bv = " x ".join(f"{v:g}" for v in (pr.get("build_volume_mm") or [])) or "?"
        fixes.append({"fix_id": "segments:auto", "kind": "segments_auto", "title": "Split into as many segments as the printer needs",
                      "changes": [{"option": "segments", "label": "Wing segments", "old": opts["segments"], "new": None, "unit": "segments",
                                   "text": f"{opts['segments']} -> automatic (the fewest that fit {pr.get('id') or 'the printer'}, {bv} mm)"}],
                      "why": f"This version could not be made: {err.get('message', '')} The generator's own hint: {err.get('hint', '')}",
                      "value_source": "The printer's build volume (printers.yaml, " + (pr.get("rule_id") or "printer rule") + "): the generator picks "
                                      "the fewest segments that fit, exactly as when no segment count is given.",
                      "changes_geometry": True, "clears": {"check": "error.SEGMENTS_DO_NOT_FIT", "part_no": None},
                      "rule_id": pr.get("rule_id"), "rule_version": pr.get("rule_version"), "check": "error.SEGMENTS_DO_NOT_FIT", "part_no": None,
                      "status": "FAIL", "finding": err.get("message", "")})
        seen.add("segments:auto")
    for f in allf:
        if f.get("status") not in ("FAIL", "WARN"):
            continue
        chk, pno, rid = f.get("check") or "", f.get("part_no"), f.get("rule_id")
        fx = None
        on_drawn = bool(pno and pno in as_drawn)
        printed_tip = bool(pno) and method in ("epp_moulded", "composite") and str(pno).endswith("-TIP")   # printed tip on an EPP / composite wing (WGL-MFG-002)
        if chk == "print.supports" and (method in FIXABLE_METHODS_PRINT or printed_tip) and pno and not on_drawn and pno not in accepted:
            new = sorted(set(accepted) | {pno})
            fx = {"fix_id": f"supports:{pno}", "kind": "accept_supports", "title": f"Accept supports on {_part_title(pno, labels)}",
                  "changes": [{"option": "supports_accepted", "label": "Parts printed with supports", "old": accepted, "new": new, "unit": None,
                               "text": f"{', '.join(accepted) or 'none'} -> {', '.join(new)}"}],
                  "why": f"{rid or 'The print rule'} says this part needs supports in its best orientation and suggests accepting them.",
                  "value_source": "The rule's own suggestion ('Accept supports, tree supports recommended'). No geometry changes; the print notes "
                                  "and this check record that supports are accepted.",
                  "changes_geometry": False, "clears": {"check": chk, "part_no": pno}}
        elif chk == "balance.cg_envelope" and balance:
            sug = balance.get("suggestion") or {}
            bal = sug.get("ballast") or {}
            names = [str(p.get("name", "")).strip().lower() for p in (opts.get("point_masses") or [])]
            mg, ax = bal.get("mass_g"), bal.get("arm_x_mm")
            if sug.get("needed") and isinstance(mg, (int, float)) and mg > 0 and isinstance(ax, (int, float)) and BALLAST_NAME.lower() not in names:
                cg = balance.get("cg_mm") or [0.0, 0.0, 0.0]
                pm = {"name": BALLAST_NAME, "mass_g": _r(mg, 2), "x_mm": _r(ax, 2), "y_mm": 0.0, "z_mm": _r(cg[2], 2)}
                old = opts.get("point_masses") or []
                old_g = sum(float(p.get("mass_g", 0)) for p in old)
                warn = ""
                if bal.get("exceeds_mass_limit"):
                    env = balance.get("envelope") or {}
                    warn = (f" This takes the all-up mass to {bal.get('new_total_mass_g')} g, over the {env.get('max_total_mass_g')} g limit "
                            f"({env.get('mass_rule_id')}); the copy will show that.")
                fx = {"fix_id": "ballast:BAL-CG-001", "kind": "ballast", "title": f"Add {pm['mass_g']:g} g ballast at x {pm['x_mm']:g} mm",
                      "changes": [{"option": "point_masses", "label": "Point masses", "old": f"{len(old)} ({_r(old_g, 2):g} g)" if old else "none",
                                   "new": pm, "unit": "g, mm",
                                   "text": f"+ '{BALLAST_NAME}' {pm['mass_g']:g} g at x {pm['x_mm']:g}, y 0, z {pm['z_mm']:g} mm"}],
                      "why": f"{rid}: the CG is outside the allowed range (or inside the warn margin). The balance suggestion computes this ballast "
                             f"to bring it to {sug.get('target_pct_mac')}% MAC.",
                      "value_source": f"Mass and x exactly as the balance suggestion computed them ({bal.get('arm_source')}); y on the centre plane "
                                      "and z at the current CG height so the ballast does not move the CG sideways or up and down."
                                      + _rounding_text(bal) + warn,
                      "note": "Suggestion only: check that the ballast physically fits there and can be fixed in place before you build it.",
                      "changes_geometry": False, "clears": {"check": chk, "part_no": None}}
        if fx is not None:
            if fx["fix_id"] not in seen:
                seen.add(fx["fix_id"])
                fx.update({"rule_id": rid, "rule_version": f.get("rule_version"), "check": chk, "part_no": pno, "status": f.get("status"),
                           "finding": f.get("message", "")})
                fixes.append(fx)
            continue
        code, why = _reason(chk, pno, as_drawn, method)
        unavailable.append({"check": chk, "part_no": pno, "rule_id": rid, "status": f.get("status"), "code": code, "reason": why})
    for nz in _round_nose(method, opts, control_surfaces):
        fixes.append(nz)
        seen.add(nz["fix_id"])
    th = _thicken(method, opts, allf, part_class)
    if th is not None:
        fixes.append(th)
        seen.add(th["fix_id"])
        unavailable = [u for u in unavailable if not (u["check"] == "mould.foam_wall" and u["status"] == "FAIL")]
    fixes.sort(key=lambda x: (x["kind"] != "segments_auto", x["kind"] != "accept_supports", x["fix_id"]))
    return {"fixes": fixes, "unavailable": unavailable, "fix_all": fix_all(fixes)}


def _round_nose(method: str, opts: dict, control_surfaces: Optional[list]) -> list:
    """ONE opt-in fix for an EPP wing whose control surfaces turn on plastic hinges but have a flat, square front face: a corrected copy with
    a rounded nose (half-cylinder about the hinge axis, clipped to the wing outline) and a matching smaller cove in the wing. The corners
    stay where they are, so the aerofoil is not made thicker; the surface just gets a round front. Offered once per version."""
    if method != "epp_moulded" or opts.get("round_nose"):
        return []
    todo = [c for c in (control_surfaces or []) if c.get("hinge_type") == "plastic" and (c.get("hinges") or 0) > 0 and not c.get("nose_radius_mm")]
    if not todo:
        return []
    names = ", ".join(str(c.get("name")) for c in todo)
    return [{"fix_id": "nose:round", "kind": "round_nose", "title": f"Round the front of {names}",
             "changes": [{"option": "round_nose", "label": "Control surface front", "old": "flat", "new": True, "unit": None,
                          "text": "flat square front -> rounded nose about the hinge pin (the wing gets a matching cove)"}],
             "why": "The surface's front face is flat and square. A rounded nose turns smoothly about the hinge pin and the wing cove can be smaller.",
             "value_source": "Radius = the distance of the flat face's farthest corner from the hinge pin, so the corners stay where they are; nothing "
                             "is invented. The new shape is checked by the same swing test (+/- the AWC-CSC-001 throw).",
             "note": "Adds a little foam in front of the surface (inside the wing outline) and takes a matching cove out of the wing. Check it in the viewer.",
             "changes_geometry": True, "clears": {"check": "epp.control_surface", "part_no": None}, "rule_id": "EPP-HNG-001", "rule_version": None,
             "check": "epp.control_surface", "part_no": None, "status": "WARN", "finding": ""}]


def _thicken(method: str, opts: dict, findings: list, part_class: Optional[str]) -> Optional[dict]:
    """ONE opt-in fix for 'foam wall too thin': a corrected copy whose wing is thicker (thickness scaled about its mid-plane, span and
    chord unchanged). It changes the aerofoil thickness, so it is only a preview-and-confirm copy, never silent. The factor is computed from
    the failing finding's own numbers (rule minimum / thinnest measured wall, +5 %), not invented; beyond THICKEN_MAX it is not offered."""
    if method != "epp_moulded" or part_class not in THICKEN_CLASSES or opts.get("thickness_scale"):
        return None
    worst, rid, ver, pno = 0.0, None, None, None
    for f in findings:
        if f.get("status") == "FAIL" and f.get("check") == "mould.foam_wall":
            m = _WALL_RE.search(f.get("message") or "")
            if m and float(m.group(1)) > 0:
                k = float(m.group(2)) / float(m.group(1))
                if k > worst:
                    worst, rid, ver, pno = k, f.get("rule_id"), f.get("rule_version"), f.get("part_no")
    if worst <= 1.0:
        return None
    k = math.ceil(round(worst * THICKEN_MARGIN * 100, 6)) / 100
    if k > THICKEN_MAX:
        return None
    return {"fix_id": "thicken:wing", "kind": "thicken_wall", "title": f"Make the wing {k:g}x thicker",
            "changes": [{"option": "thickness_scale", "label": "Wing thickness", "old": 1.0, "new": k, "unit": "x",
                         "text": f"1.0x -> {k:g}x (thickness only; span and chord stay the same)"}],
            "why": f"{rid or 'The foam rule'}: the thinnest foam wall is below the minimum. Scaling the wing's thickness by {k:g}x (the rule minimum "
                   "divided by the thinnest measured wall, plus 5 %) is the change that raises it. It makes the aerofoil thicker.",
            "value_source": "Factor = the rule's minimum wall / the thinnest wall in the failing finding, +5 %, rounded up. Both numbers are from the "
                            "finding; nothing is invented.",
            "note": "This changes your aerofoil: lift, drag and stall behaviour change. Check the new shape in the viewer and decide if you can fly it. "
                    "Your upload and this version stay unchanged.",
            "changes_geometry": True, "clears": {"check": "mould.foam_wall", "part_no": None}, "rule_id": rid, "rule_version": ver,
            "check": "mould.foam_wall", "part_no": pno, "status": "FAIL", "finding": ""}


def fix_all(fixes: list[dict]) -> dict:
    """Every available fix that can go into ONE corrected copy. The ballast is computed from this version's masses, so it is left out when
    another fix changes the geometry (apply it on the next copy, where it is recomputed)."""
    geo = [f for f in fixes if f["changes_geometry"]]
    ids, left = [], []
    for f in fixes:
        if f["kind"] == "ballast" and geo:
            left.append({"fix_id": f["fix_id"], "reason": "The ballast is computed from this version's masses; another fix changes the parts, so "
                                                          "apply the ballast on the corrected copy, where it is computed again."})
        else:
            ids.append(f["fix_id"])
    return {"fix_ids": ids, "left_out": left}


def apply_options(options: dict, chosen: list[dict]) -> dict:
    """The corrected copy's options: the old options with exactly the chosen changes. Deterministic; nothing else changes."""
    out = {k: v for k, v in (options or {}).items() if k not in SKIP_OPTION_KEYS}
    sup = set(out.get("supports_accepted") or [])
    for f in chosen:
        if f["kind"] == "accept_supports":
            sup |= set(f["changes"][0]["new"])
        elif f["kind"] == "segments_auto":
            out["segments"] = None
        elif f["kind"] == "round_nose":
            out["round_nose"] = True
        elif f["kind"] == "thicken_wall":
            out["thickness_scale"] = float(f["changes"][0]["new"])
        elif f["kind"] == "ballast":
            out["point_masses"] = list(out.get("point_masses") or []) + [dict(f["changes"][0]["new"])]
    if sup:
        out["supports_accepted"] = sorted(sup)
    return out


def note_of(number: int, chosen: list[dict]) -> str:
    rids = sorted({f["rule_id"] for f in chosen if f.get("rule_id")})
    return f"Corrected copy of v{number}: " + "; ".join(f["title"] for f in chosen) + (f" ({', '.join(rids)})" if rids else "")


def still_open(fx: dict, findings: list, status: str = "READY", error: Optional[dict] = None) -> list[dict]:
    """Non-PASS findings in a (new) design view that the fix was meant to clear (for an error fix: the same error again)."""
    c = fx["clears"]
    if c["check"].startswith("error."):
        code = c["check"][len("error."):]
        return [{"check": c["check"], "status": "FAIL", "message": (error or {}).get("message", "")}] if status == "FAILED" and (error or {}).get("code") == code else []
    return [f for f in findings if f.get("status") in ("FAIL", "WARN") and f.get("check") == c["check"]
            and (c["part_no"] is None or f.get("part_no") == c["part_no"])]


def counts(findings: list) -> dict:
    return {k: sum(1 for f in findings if f.get("status") == k) for k in ("PASS", "WARN", "FAIL")}
