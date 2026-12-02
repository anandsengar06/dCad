"""Joint graph: which parts are joined to which, and how.

1. contact pairs: bounding boxes within the WI-JNT-001 gap (a placeholder inference - the real joint list is a design decision);
2. hardware hosts: the structural parts a hardware item (screw, insert, pin, quick-release pin, hinge pin, sleeve) touches,
   plus the hosts of the insert / sleeve a screw sits in;
3. a structural pair joined by retaining hardware takes that hardware's method (rule from WI-CLS-001 + the method rule);
   otherwise the process-family pair rule (WI-PAIR-*) decides (bond with its adhesive, snap fit, insert-moulded ...);
4. hardware with a single host is a 'fit into' joint (insert into its boss, pin into its hole);
5. accepted choices (overrides keyed 'PARTA|PARTB') replace the inferred method, recorded as such.
Every joint carries the rule ids that decided it."""
from __future__ import annotations

from typing import Optional

from dronecad import progress

from .parts import WiPart, receiving_of


def contacts(parts: list[WiPart], gap: float) -> set[tuple[str, str]]:
    out = set()
    boxed = [p for p in parts if p.bbox_mm]
    for i, a in enumerate(boxed):
        A = a.bbox_mm
        for b in boxed[i + 1:]:
            B = b.bbox_mm
            if all(A[k] - gap <= B[k + 3] and B[k] - gap <= A[k + 3] for k in range(3)):
                out.add(tuple(sorted((a.part_no, b.part_no))))
    return out


def _near(a, b, gap: float, cap: int = 1500) -> bool:
    """True when the surfaces of meshes a and b come within `gap` (vertices and face centres of each against the other's
    triangles near it), or a sample of one lies inside the other (embedded part). Deterministic: no random sampling."""
    import numpy as np
    import trimesh
    for m, o in ((a, b), (b, a)):                                # embedded: a sample of m lies inside the closed mesh o
        if o.is_watertight:
            olo, ohi = o.bounds[0] - gap, o.bounds[1] + gap
            pts = np.concatenate([m.vertices, m.triangles_center]) if len(m.faces) else m.vertices
            pts = pts[np.all((pts >= olo) & (pts <= ohi), axis=1)]
            if len(pts) and bool(np.any(o.contains(pts[:: max(1, len(pts) // 100)][:100]))):
                return True
    for m, o in ((a, b), (b, a)):
        lo, hi = m.bounds[0] - gap, m.bounds[1] + gap
        tri = o.triangles
        near = np.all((tri.max(1) >= lo) & (tri.min(1) <= hi), axis=1)
        if not near.any():
            continue
        sub = trimesh.Trimesh(o.vertices, o.faces[near], process=False)
        slo, shi = sub.bounds[0] - gap, sub.bounds[1] + gap
        pts = np.concatenate([m.vertices, m.triangles_center]) if len(m.faces) else m.vertices
        pts = pts[np.all((pts >= slo) & (pts <= shi), axis=1)]
        if not len(pts):
            continue
        if len(pts) > cap:
            pts = pts[:: int(np.ceil(len(pts) / cap))]
        for i in range(0, len(pts), 250):                     # early exit on the first touching chunk
            _, d, _ = trimesh.proximity.closest_point(sub, pts[i:i + 250])
            if float(np.min(d)) <= gap + 1e-6:
                return True
    return False


def refine_contacts(pairs: set, meshes: dict, gap: float) -> tuple[set, int]:
    """Keep the bounding-box contacts whose meshes really touch; pairs without a mesh on either side are kept (bbox only).
    Returns (pairs, number dropped)."""
    out, dropped = set(), 0
    for a, b in progress.each(sorted(pairs), "Checking which parts really touch (mesh distance)"):
        ma, mb = meshes.get(a), meshes.get(b)
        if ma is None or mb is None or _near(ma, mb, gap):
            out.add((a, b))
        else:
            dropped += 1
    return out, dropped


def pair_rule(w, fa: str, fb: str):
    """Most specific matching WI-PAIR rule (both families named > one 'any' > both 'any'); file order breaks ties."""
    best = None
    for i, r in enumerate(w.pair_methods):
        for x, y in ((r.family_a, r.family_b), (r.family_b, r.family_a)):
            if (x == fa or x == "any") and (y == fb or y == "any"):
                spec = (x != "any") + (y != "any")
                if best is None or spec > best[0]:
                    best = (spec, i, r)
                break
    return best[2] if best else None


def key_of(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def build_joints(parts: list[WiPart], w, overrides: Optional[dict] = None, meshes: Optional[dict] = None,
                 contact_cache: Optional[dict] = None, cnc=None) -> tuple[list[dict], list[dict], dict]:
    """Returns (joints, findings, hosts) - hosts: hardware part_no -> sorted structural host part_nos. With meshes, every
    bounding-box contact is confirmed by the surface distance (a long spar's box overlaps parts it never touches)."""
    overrides = overrides or {}
    by_no = {p.part_no: p for p in parts}
    ji = w.joint_inference
    touch = contacts(parts, ji.contact_gap_mm)
    if meshes:
        ck = (ji.contact_gap_mm, tuple(sorted(touch)))
        if contact_cache is not None and ck in contact_cache:
            touch = set(contact_cache[ck])
        else:
            touch, _dropped = refine_contacts(touch, meshes, ji.contact_gap_mm)
            if contact_cache is not None:
                contact_cache[ck] = sorted(touch)
    nbr: dict[str, set] = {p.part_no: set() for p in parts}
    for a, b in touch:
        nbr[a].add(b)
        nbr[b].add(a)
    hw = [p for p in parts if p.hardware]
    hosts: dict[str, list] = {}
    via: dict[str, set] = {}
    for h in hw:
        direct = {n for n in nbr[h.part_no] if not by_no[n].hardware}
        seats = {n for n in nbr[h.part_no] if by_no[n].hardware and by_no[n].category in ("insert", "sleeve")}
        extra = set()
        for s in seats:
            extra |= {n for n in nbr[s] if not by_no[n].hardware}
        hosts[h.part_no] = sorted(direct | extra)
        via[h.part_no] = seats
    method_rank = {m.method: i for i, m in enumerate(w.joining_methods)}
    findings: list[dict] = []
    pairs = {(a, b) for a, b in touch if not by_no[a].hardware and not by_no[b].hardware}
    for h in hw:
        m = w.method(h.method or "")
        if m and m.retains:
            hs = hosts[h.part_no]
            pairs |= {(hs[i], hs[j]) for i in range(len(hs)) for j in range(i + 1, len(hs))}
    joints: list[dict] = []
    used_hw: set = set()
    for a, b in sorted(pairs):
        A, B = by_no[a], by_no[b]
        hws = sorted([h for h in hw if a in hosts[h.part_no] and b in hosts[h.part_no]], key=lambda h: h.part_no)
        ret = [h for h in hws if (w.method(h.method or "") or None) and w.method(h.method).retains]
        j = {"a": a, "b": b, "hardware": [h.part_no for h in hws], "adhesive": None, "basis": "", "rule_ids": [], "receiving": None}
        if ret:
            h = sorted(ret, key=lambda h: (method_rank.get(h.method, 99), h.part_no))[0]
            j["method"] = h.method
            j["basis"] = f"joined by {h.part_no} ({h.category}, {w.classification.rule_id})"
            j["rule_ids"] = [w.classification.rule_id]
            used_hw |= {x.part_no for x in ret}
        elif cnc is not None and "machined" in (A.family, B.family):     # metal-to-plastic / foam joint of a machined part (CNC-JNT-*)
            other = B.family if A.family == "machined" else A.family
            jr = cnc.joint_rule(other)
            j["method"], j["adhesive"] = jr.method, jr.adhesive
            j["basis"] = f"machined + {other}: {jr.joint} ({jr.rule_id})"
            j["rule_ids"] = [jr.rule_id]
            j["cnc_joint"] = {"rule_id": jr.rule_id, "joint": jr.joint, "instruction": jr.instruction}
        else:
            r = pair_rule(w, A.family, B.family)
            if r is None:
                findings.append({"status": "WARN", "check": "workinst.joint_method", "code": "WI_NO_PAIR_RULE", "rule_id": None,
                                 "part_no": a, "message": f"No pair rule for {A.family} + {B.family} ({a} / {b}); the joint method is unknown.",
                                 "hint": "Add a WI-PAIR rule (or a catch-all any/any rule) to workinst.yaml, or record the method as an accepted choice."})
                j["method"], j["basis"] = "bond", "no pair rule (fallback)"
            else:
                j["method"], j["adhesive"] = r.method, r.adhesive
                j["basis"] = f"{A.family} + {B.family} ({r.rule_id})"
                j["rule_ids"] = [r.rule_id]
        used_hw |= {h.part_no for h in hws}
        joints.append(j)
    for h in hw:                                             # hardware with one host (or none): fit into its host
        if h.part_no in used_hw:
            continue
        hs = hosts[h.part_no]
        if not hs:
            findings.append({"status": "WARN", "check": "workinst.loose_hardware", "code": "WI_HARDWARE_NOT_LOCATED", "rule_id": w.joint_inference.rule_id,
                             "part_no": h.part_no, "message": f"{h.part_no} ({h.label or h.name}) touches no structural part (bounding boxes "
                             f"within {ji.contact_gap_mm:g} mm), so its joint cannot be inferred; it is listed as a loose kit item.",
                             "hint": "Check the part position in the model, or record its joint as an accepted choice."})
            continue
        j = {"a": hs[0], "b": h.part_no, "hardware": [h.part_no], "method": h.method or "press_fit", "adhesive": None,
             "basis": f"{h.category} fitted into {hs[0]} ({w.classification.rule_id})", "rule_ids": [w.classification.rule_id], "receiving": None}
        joints.append(j)
    # method rule ids, receiving material for screws, accepted overrides
    for j in joints:
        k = key_of(j["a"], j["b"])
        if k in overrides:
            o = overrides[k]
            j["inferred_method"] = j["method"]
            j["method"] = o["method"]
            j["adhesive"] = o.get("adhesive") or (j["adhesive"] if o["method"] == "bond" else None)
            if j["method"] == "bond" and not j["adhesive"]:
                j["adhesive"] = (pair_rule(w, "any", "any").adhesive if pair_rule(w, "any", "any") else None)
            j["basis"] = f"accepted choice by {o.get('by', '?')} (inferred: {j['inferred_method']})"
            j["override"] = True
        m = w.method(j["method"])
        if m is not None:
            j["rule_ids"] = sorted(set(j["rule_ids"]) | {m.rule_id})
        ad = w.adhesive(j["adhesive"]) or (cnc.adhesive(j["adhesive"]) if cnc is not None else None)
        if ad is not None:
            j["rule_ids"] = sorted(set(j["rule_ids"]) | {ad.rule_id})
        if j["method"] == "screw":
            screws = [by_no[x] for x in j["hardware"] if by_no[x].category == "fastener"]
            seats = set()
            for s in screws:
                seats |= via.get(s.part_no, set())
            if any(by_no[s].category == "insert" for s in seats):
                j["receiving"] = "heat_set_insert"
            elif j.get("cnc_joint"):                               # screw into the tapped machined part
                j["receiving"] = "metal"
            else:
                fams = [by_no[x].family for x in (j["a"], j["b"]) if not by_no[x].hardware]
                j["receiving"] = receiving_of(fams)
    joints.sort(key=lambda j: (j["a"], j["b"]))
    return joints, findings, hosts
