"""Joint graph: which parts are joined to which, and how.

1. contact pairs: bounding boxes within the WI-JNT-001 gap (a placeholder inference - the real joint list is a design decision);
2. hardware hosts: the structural parts a hardware item (screw, insert, pin, quick-release pin, hinge pin, sleeve) touches,
   plus the hosts of the insert / sleeve a screw sits in; hardware whose generator feature names the part it is seated in
   (params.seated_in, e.g. a hinge pin snap cap in its wing segment) has only that host;
3. a structural pair joined by retaining hardware takes that hardware's method (rule from WI-CLS-001 + the method rule);
   otherwise the process-family pair rule (WI-PAIR-*) decides (bond with its adhesive, snap fit, insert-moulded ...);
   A TAPE-HINGED control surface (generator feature named by WI-TAPE-001, e.g. an EPP surface) is taped, never glued, to the
   part it was cut from on the tape side (its 'hinge_cut' host); the other hinge-cut host is free across the hinge gap (no joint,
   noted on the tape joint);
   A spar tube in a part whose spar-channel feature records the retention chosen in the design (EPP-SPR-001: bond / snap /
   friction fit) is joined by the method WI-SPR-001 maps that retention to, not by the family pair rule;
4. hardware with a single host is a 'fit into' joint (insert into its boss, pin into its hole);
5. accepted choices (overrides keyed 'PARTA|PARTB') replace the inferred method, recorded as such;
6. generator joints (the explicit joint list a generator emits, generate/model.py joint_list, stored as design summary 'joints'):
   a pair of structural parts the generator joined is a joint even where the contact inference missed it; hardware the
   inference could not place takes the parts its generator joint names; every joint the generator made carries its id
   (generator_joints), joint type and sizing rule ids (sized_by), and source 'generator' (else 'inferred'). The method stays the
   rule-decided one, so the output is unchanged where the inference was already right.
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


def _feature(p: WiPart, kind: str) -> Optional[dict]:
    return next((f for f in p.features if f.get("kind") == kind), None)


def tape_hinges(parts: list[WiPart], pairs: set, w, findings: list) -> tuple[dict, set]:
    """Tape-hinged control surfaces: {(a, b): tape info} for the surface and the host it is taped to, and the set of pairs that
    are free across the hinge gap (the other host the surface was cut from). The host = a touching part with a 'hinge_cut'
    feature for this surface (params.for = the surface name); the tape side ('upper surface') picks the shell half."""
    rule = getattr(w, "hinge_tape", None)
    feat_kind = rule.feature if rule is not None else "tape_hinge"
    by_no = {p.part_no: p for p in parts}
    taped, free = {}, set()
    for x in sorted((p for p in parts if not p.hardware and _feature(p, feat_kind)), key=lambda p: p.part_no):
        tf = _feature(x, feat_kind)
        tp = tf.get("params") or {}
        name = next(((f.get("params") or {}).get("name") for f in x.features if (f.get("params") or {}).get("name")), None)
        nbrs = sorted(b if a == x.part_no else a for a, b in pairs if x.part_no in (a, b))
        hosts = [n for n in nbrs if any(f.get("kind") == "hinge_cut" and (name is None or (f.get("params") or {}).get("for") == name)
                                        for f in by_no[n].features)]
        if not hosts:
            continue
        side = str(tp.get("side") or "")
        half = side.split()[0] if side else ""
        chosen = [h for h in hosts if ((_feature(by_no[h], "epp_shell") or {}).get("params") or {}).get("half") == half] or hosts
        others = [h for h in hosts if h not in chosen]
        hl = tp.get("hinge_line_mm")
        length = None
        if hl and len(hl) == 2:
            length = round(sum((float(hl[1][k]) - float(hl[0][k])) ** 2 for k in range(3)) ** 0.5, 1)
        gap = next(((f.get("params") or {}).get("gap_mm") for f in x.features if (f.get("params") or {}).get("gap_mm") is not None), None)
        info = {"surface": x.part_no, "side": side or None, "hinge_length_mm": length, "gap_mm": gap, "feature_rule_id": tf.get("rule_id"),
                "generated_width_mm": tp.get("tape_width_mm"), "free_across_gap": others,
                "rule_id": rule.rule_id if rule else None, "tape_type": rule.tape_type if rule else None,
                "width_mm": rule.width_mm if rule else None, "overlap_each_side_mm": rule.overlap_each_side_mm if rule else None}
        if rule is None:
            findings.append({"status": "WARN", "check": "workinst.tape_hinge", "code": "WI_TAPE_RULE_MISSING", "rule_id": None, "part_no": x.part_no,
                             "message": f"{x.part_no} ({x.label or x.name}) is tape-hinged but workinst.yaml has no hinge_tape rule: the step gives no tape type, width or overlap.",
                             "hint": "Add the hinge_tape rule (WI-TAPE-001) to workinst.yaml through the rule approval flow."})
        elif tp.get("tape_width_mm") is not None and abs(float(tp["tape_width_mm"]) - rule.width_mm) > 1e-6:
            findings.append({"status": "WARN", "check": "workinst.tape_hinge", "code": "WI_TAPE_WIDTH_MISMATCH", "rule_id": rule.rule_id, "part_no": x.part_no,
                             "message": f"{x.part_no}: the surface was generated for a {float(tp['tape_width_mm']):g} mm tape ({tf.get('rule_id')}) but "
                                        f"{rule.rule_id} lists a {rule.width_mm:g} mm tape; the step uses {rule.rule_id}.",
                             "hint": f"Make {tf.get('rule_id')} tape_width_mm and {rule.rule_id} width_mm the same value."})
        for h in chosen:
            taped[tuple(sorted((x.part_no, h)))] = dict(info, host=h)
        for h in others:
            free.add(tuple(sorted((x.part_no, h))))
    for x in sorted((p for p in parts if not p.hardware and _feature(p, "plastic_hinge")), key=lambda p: p.part_no):
        name = next(((f.get("params") or {}).get("name") for f in x.features if (f.get("params") or {}).get("name")), None)
        nbrs = sorted(b if a == x.part_no else a for a, b in pairs if x.part_no in (a, b))
        for n in nbrs:                                     # plastic hinges join the surface to the wing: the foam parts are free across the hinge gap
            if any(f.get("kind") == "hinge_cut" and (name is None or (f.get("params") or {}).get("for") == name) for f in by_no[n].features):
                free.add(tuple(sorted((x.part_no, n))))
    return taped, free


def spar_retention(w, A: WiPart, B: WiPart, findings: list, warned: set):
    """(mapping row, retention value, feature) when A/B is a spar in a part whose spar-channel feature records its retention; the
    row is None (WARN once per part) when WI-SPR-001 has no row for that value. None when the rule or the feature is absent."""
    rule = getattr(w, "spar_retention", None)
    if rule is None:
        return None
    for host, spar in ((A, B), (B, A)):
        if spar.category != "spar" or host.hardware:
            continue
        f = _feature(host, rule.feature)
        if f is None or (f.get("params") or {}).get(rule.param) is None:
            continue
        v = f["params"][rule.param]
        row = rule.for_value(v)
        if row is None and host.part_no not in warned:
            warned.add(host.part_no)
            findings.append({"status": "WARN", "check": "workinst.spar_retention", "code": "WI_SPAR_RETENTION_UNMAPPED", "rule_id": rule.rule_id,
                             "part_no": host.part_no, "message": f"{host.part_no}: the spar retention '{v}' ({f.get('rule_id')}) has no method in "
                             f"{rule.rule_id}; the tube joint falls back to the process-family pair rule.",
                             "hint": f"Add a row for retention '{v}' to spar_retention in workinst.yaml."})
        return row, v, f
    return None


def key_of(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def _gen_matches(j: dict, g: dict) -> bool:
    """True when WI joint j is (part of) generator joint g: both parts of g are among j's parts + hardware, one of them a joined part."""
    members = {j["a"], j["b"]} | set(j["hardware"])
    return {g["part_a"], g["part_b"]} <= members and bool({g["part_a"], g["part_b"]} & {j["a"], j["b"]})


def build_joints(parts: list[WiPart], w, overrides: Optional[dict] = None, meshes: Optional[dict] = None,
                 contact_cache: Optional[dict] = None, cnc=None, gen_joints: Optional[list] = None) -> tuple[list[dict], list[dict], dict]:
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
        seat = next((f.get("params", {}).get("seated_in") for f in h.features if f.get("params", {}).get("seated_in") in by_no), None)
        if seat is not None:                                  # the generator says where it sits (e.g. a hinge pin snap cap in its wing segment)
            hosts[h.part_no], via[h.part_no] = [seat], set()
    gj = [g for g in (gen_joints or []) if g.get("part_a") in by_no and g.get("part_b") in by_no and g.get("part_a") != g.get("part_b")]
    gen_hosted: set = set()
    for g in gj:                                              # hardware the inference could not place: the parts its generator joint names
        for hno in g.get("hardware") or []:
            if hno in by_no and by_no[hno].hardware and (not hosts.get(hno) or hno in gen_hosted):
                hosts[hno] = sorted(set(hosts.get(hno) or []) | {x for x in (g["part_a"], g["part_b"]) if not by_no[x].hardware})
                via[hno] = set()
                gen_hosted.add(hno)
    method_rank = {m.method: i for i, m in enumerate(w.joining_methods)}
    findings: list[dict] = []
    pairs = {(a, b) for a, b in touch if not by_no[a].hardware and not by_no[b].hardware}
    gen_pairs = {tuple(sorted((g["part_a"], g["part_b"]))) for g in gj if not by_no[g["part_a"]].hardware and not by_no[g["part_b"]].hardware}
    inferred_pairs = set(pairs)
    for h in hw:
        m = w.method(h.method or "")
        if m and m.retains:
            hs = hosts[h.part_no]
            hp = {(hs[i], hs[j]) for i in range(len(hs)) for j in range(i + 1, len(hs))}
            pairs |= hp
            if h.part_no not in gen_hosted:
                inferred_pairs |= hp
    pairs |= gen_pairs
    gen_only = pairs - inferred_pairs                         # joined by the generator, missed by the contact inference
    taped, free = tape_hinges(parts, pairs, w, findings)
    spr_warned: set = set()
    joints: list[dict] = []
    used_hw: set = set()
    for a, b in sorted(pairs):
        if (a, b) in free:                                   # tape-hinged surface vs the other shell: free across the hinge gap
            continue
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
        elif (a, b) in taped:                                # tape hinge (WI-TAPE-001), never glued
            t = taped[(a, b)]
            j["method"], j["tape"] = "tape_hinge", t
            j["basis"] = (f"tape-hinged surface {t['surface']} taped to {t['host']}" + (f" on the {t['side']}" if t["side"] else "")
                          + (f" ({t['rule_id']})" if t["rule_id"] else "")
                          + (f"; free across the hinge gap from {', '.join(t['free_across_gap'])} (no joint)" if t["free_across_gap"] else ""))
            j["rule_ids"] = sorted({r for r in (t["rule_id"], t["feature_rule_id"]) if r})
        elif (sr := spar_retention(w, A, B, findings, spr_warned)) is not None and sr[0] is not None:   # retention chosen in the design
            row, v, f = sr
            j["method"], j["adhesive"] = row.method, row.adhesive
            j["basis"] = f"spar retention '{v}' chosen in the design ({f.get('rule_id')}) -> {row.method} ({w.spar_retention.rule_id})"
            j["rule_ids"] = sorted({r for r in (w.spar_retention.rule_id, f.get("rule_id")) if r})
            j["spar_retention"] = v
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
    # generator joints: id, type, sizing rule ids on the joint they made
    for j in joints:
        gs = [g for g in gj if _gen_matches(j, g)]
        j["source"] = "generator" if gs else "inferred"
        j["generator_joints"] = sorted({g["id"] for g in gs})
        j["joint_type"] = gs[0]["joint_type"] if gs else None
        j["sized_by"] = sorted({g["rule_id"] for g in gs if g.get("rule_id")})
        keys = next(((g.get("params") or {}).get("locating_keys") for g in gs if (g.get("params") or {}).get("locating_keys")), None)
        if keys:
            j["locating_keys"] = keys
        tip = next(((g.get("params") or {}).get("wingtip") for g in gs if (g.get("params") or {}).get("wingtip")), None)
        if tip:                                                    # printed wingtip on its locating key (winglets.yaml WGL-MFG-001)
            j["wingtip"] = tip
        if (j["a"], j["b"]) in gen_only:
            j["basis"] = (f"joined by the generator ({', '.join(f'{g['id']} {g['joint_type']}' for g in gs)}); " + j["basis"]).rstrip("; ")
            j["rule_ids"] = sorted(set(j["rule_ids"]) | set(j["sized_by"]))
    for g in gj:
        if not any(g["id"] in j["generator_joints"] for j in joints):
            findings.append({"status": "WARN", "check": "workinst.generator_joint", "code": "WI_GENERATOR_JOINT_UNUSED", "rule_id": g.get("rule_id"),
                             "part_no": g["part_a"], "message": f"The generator joined {g['part_a']} to {g['part_b']} ({g['id']}, {g['joint_type']}) but no "
                             "assembly step makes that joint (the parts are not joined in this assembly model).",
                             "hint": "Check the part positions in the model, or record the joint as an accepted choice."})
    joints.sort(key=lambda j: (j["a"], j["b"]))
    return joints, findings, hosts
