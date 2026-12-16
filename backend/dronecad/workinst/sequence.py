"""Station-based assembly sequence: precedence (WI-PREC-*), deterministic topological sort (WI-SEQ-001), steps with torque and
adhesive / cure data, quality checkpoints (WI-QC-001), end-of-line tests (WI-TST-*) and line balance against the takt.

Ordering inside a station = Kahn's algorithm on the precedence graph with a heap keyed by (category rank, root->tip or nose->tail
position, part number), so identical inputs always give the identical order. A cycle is never broken silently: it raises
WorkInstError(PRECEDENCE_CYCLE) naming the parts and rules involved."""
from __future__ import annotations

import heapq
import math
from typing import Optional

from . import WorkInstError
from .parts import WiPart, spatial_key

METHOD_TITLE = {"screw": "Screw", "heat_set_insert": "Heat-set insert", "snap_fit": "Snap fit", "press_fit": "Press fit",
                "alignment_pin": "Alignment pins", "bond": "Bond", "hot_melt_weld": "Hot-melt / weld", "insert_moulded": "Insert-moulded (check)",
                "quick_release_pin": "Quick-release pin", "hinge_pin": "Hinge pin", "place": "Place", "tape_hinge": "Tape hinge", "plastic_hinge": "Plastic hinge"}
SUB_ZONES = ("wing_right", "wing_left", "fuselage", "tail")


def fixtures_in_loop(cure_s: float, takt_s: float) -> int:
    """Fixtures needed so the line never waits for a cure: ceil(time in fixture / takt) (docs/MASS_PRODUCTION.md 15.4).
    24 h at a 4 min takt -> 360. No cure -> 0."""
    if not cure_s or cure_s <= 0:
        return 0
    if not takt_s or takt_s <= 0:
        raise WorkInstError("BAD_TAKT", f"Takt {takt_s!r} s is not usable.", "Give a positive volume per month.")
    return int(math.ceil(cure_s / takt_s - 1e-9))


def takt_seconds(rs, volume_per_month: float) -> Optional[float]:
    if rs.dfm is None:
        return None
    return rs.dfm.plant.line_hours_per_month * 3600.0 / volume_per_month


# ------------------------------------------------------------------ ordering
def order_nodes(nodes: list[WiPart], w, hosts: dict, by_no: dict) -> tuple[list[str], dict]:
    """Topological order of one station's parts. Returns (part_nos in order, {part_no: [(pred, rule_id)]})."""
    rank = {c: i for i, c in enumerate(w.sequencing.category_order)}
    names = {p.part_no for p in nodes}
    # structural parts: (category rank, 0, position, part_no); hardware right after the host it waits for: (host rank, 1, ...)
    key = {p.part_no: (rank.get(p.category, len(rank)), 0, spatial_key(p), p.part_no) for p in nodes if not p.hardware}
    for p in nodes:
        if p.hardware:
            hk = sorted(key[h] for h in hosts.get(p.part_no, []) if h in key)
            hr = (hk[0] if p.method == "alignment_pin" else hk[-1])[0] if hk else rank.get(p.category, len(rank))
            key[p.part_no] = (hr, 1, spatial_key(p), p.part_no)
    edges: dict[str, dict[str, str]] = {n: {} for n in names}          # u -> {v: rule}
    for r in w.precedence:
        if not r.before or not r.after:
            continue
        bef = [p.part_no for p in nodes if p.category in r.before]
        aft = [p.part_no for p in nodes if p.category in r.after]
        for u in bef:
            for v in aft:
                if u != v:
                    edges[u].setdefault(v, r.rule_id)
    hw_rule = w.sequencing.hardware_rule_id
    for p in nodes:
        if not p.hardware:
            continue
        hs = sorted([h for h in hosts.get(p.part_no, []) if h in names], key=lambda h: key[h])
        if not hs:
            continue
        if p.method == "alignment_pin" and len(hs) >= 2:
            for h in hs[:-1]:
                edges[h].setdefault(p.part_no, hw_rule)
            edges[p.part_no].setdefault(hs[-1], hw_rule)
        else:
            for h in hs:
                edges[h].setdefault(p.part_no, hw_rule)
    indeg = {n: 0 for n in names}
    preds: dict[str, list] = {n: [] for n in names}
    for u, vs in edges.items():
        for v, rid in vs.items():
            indeg[v] += 1
            preds[v].append((u, rid))
    heap = [key[n] for n in names if indeg[n] == 0]
    heapq.heapify(heap)
    out = []
    while heap:
        k = heapq.heappop(heap)
        n = k[3]
        out.append(n)
        for v in sorted(edges[n]):
            indeg[v] -= 1
            if indeg[v] == 0:
                heapq.heappush(heap, key[v])
    if len(out) != len(names):
        left = sorted(names - set(out))
        rules = sorted({rid for v in left for u, rid in preds[v] if u in left})
        raise WorkInstError("PRECEDENCE_CYCLE", f"The precedence rules form a cycle between {', '.join(left[:12])}"
                            f"{' ...' if len(left) > 12 else ''} (rules {', '.join(rules)}); no assembly order satisfies them.",
                            "Correct the precedence rules in workinst.yaml or record the joint of the hardware involved as an accepted choice.")
    for v in preds:
        preds[v].sort(key=lambda t: (key[t[0]], t[1]))
    return out, preds


# ------------------------------------------------------------------ steps
def _labels(ps: list[WiPart]) -> str:
    return ", ".join(f"{p.label or p.name} ({p.part_no})" + (f" x{p.qty}" if p.qty > 1 else "") for p in ps)


class StepBuilder:
    def __init__(self, w, rs, by_no: dict, findings: list, takt_s: Optional[float]):
        self.w, self.rs, self.by_no, self.findings, self.takt_s = w, rs, by_no, findings, takt_s
        self.rank = {m.method: i for i, m in enumerate(w.joining_methods)}
        self._torque_warned: set = set()

    def torque(self, j: dict) -> list[dict]:
        out = []
        for no in j["hardware"]:
            s = self.by_no[no]
            if s.category != "fastener":
                continue
            d = s.thread_diameter_mm(self.rs)
            rec = j.get("receiving")
            t = self.w.torque_for(d, rec) if d and rec else None
            if t is None and d and rec == "metal" and getattr(self.rs, "cnc", None) is not None:
                t = self.rs.cnc.torque_for(d)                  # screw into tapped metal (cnc.yaml CNC-TRQ-*)
            row = {"part_no": no, "label": s.label or s.name, "qty": s.qty, "fastener_id": s.fastener_id(), "thread_diameter_mm": d,
                   "receiving": rec, "torque_n_m": t.torque_n_m if t else None, "tolerance_pct": t.tolerance_pct if t else None,
                   "threadlocker": t.threadlocker if t else None, "tool": t.tool if t else None, "rule_id": t.rule_id if t else None,
                   "rule_version": t.version if t else None, "missing": t is None}
            if t is None and no not in self._torque_warned:
                self._torque_warned.add(no)
                why = ("the screw size is unknown" if not d else "the receiving material is unknown" if not rec
                       else f"workinst.yaml has no torque rule for M{d:g} into {rec}")
                self.findings.append({"status": "WARN", "check": "workinst.torque", "code": "WI_TORQUE_RULE_MISSING", "rule_id": None,
                                      "part_no": no, "message": f"No torque value for {s.label or s.name} ({no}): {why}. The step says "
                                      "'STOP - torque not defined' instead of a number.",
                                      "hint": (f"Add a torque rule (thread_diameter_mm: {d:g}, receiving: {rec}) to workinst.yaml through the rule approval flow."
                                               if d and rec else "Name the fastener (joints.yaml fastener id) or confirm the joint as an accepted choice.")})
            out.append(row)
        return out

    def step(self, station: dict, nodes: list[WiPart], joints: list[dict], preds: dict, mirror: bool = False, title: str | None = None) -> dict:
        w = self.w
        methods = sorted({j["method"] for j in joints}, key=lambda m: self.rank.get(m, 99))
        mrules = [w.method(m) for m in methods if w.method(m)]
        tools: list[str] = []
        ppe: list[str] = []
        verify: list[str] = []
        instr: list[str] = []
        rule_ids = {w.labour.rule_id, station["rule_id"]}
        if nodes:
            instr.append(f"Take from the kit: {_labels(nodes)}.")
        for m in mrules:
            tools += [t for t in m.tools if t not in tools]
            ppe += [x for x in m.ppe if x not in ppe]
            verify.append(f"{METHOD_TITLE.get(m.method, m.method)}: {m.verification}")
            instr.append(f"{METHOD_TITLE.get(m.method, m.method)} ({m.rule_id}): {m.instruction}")
        torque, adhesives = [], {}
        labour = 0.0
        counted: set = set()
        plugged: set = set()
        for j in joints:
            a, b = self.by_no[j["a"]], self.by_no[j["b"]]
            hw = [self.by_no[x] for x in j["hardware"]]
            hwt = f" using {_labels(hw)}" if hw else ""
            instr.append(f"Join {a.label or a.name} ({a.part_no}) to {b.label or b.name} ({b.part_no}): {METHOD_TITLE.get(j['method'], j['method'])}{hwt}.")
            lk = j.get("locating_keys")
            if lk:                                          # moulded locating keys on EPP shells (epp.yaml locating_keys)
                instr.append(f"Register {a.part_no} on {b.part_no} on the {lk.get('count')} moulded locating keys ({lk.get('rule_id')}): every key fully seated in "
                             "its socket, shells flush all round the parting line, before the joint is closed.")
                if lk.get("rule_id"):
                    rule_ids.add(lk["rule_id"])
            wt = j.get("wingtip")
            if wt and wt.get("plug") and b.part_no not in plugged:   # printed wingtip on a plug into an EPP / composite wing (WGL-MFG-002):
                # one step per tip, naming every part its plug goes into (upper and lower shell / skin)
                plugged.add(b.part_no)
                hosts = sorted({x["a"] for x in joints if x["b"] == b.part_no and (x.get("wingtip") or {}).get("plug")})
                where = ("the socket moulded into the foam shells" if wt.get("fit") == "socket" else "the open tip end, inside the upper and lower skins")
                instr.append(f"Wingtip ({wt.get('rule_id')}): print {b.part_no} first (see its print notes). Dry-fit its {wt.get('plug_depth_mm'):g} mm plug into "
                             f"{where} ({' and '.join(hosts)}) - it must push fully home with the leading edges in line and no step at the joint "
                             f"({wt.get('gap_mm'):g} mm gap for the glue). Then glue the plug and the joint face with a glue suitable for both materials. "
                             "Left and right tips are mirror images (the left one ends in -P): use the one for this wing side.")
                rule_ids |= {x for x in (wt.get("rule_id"), wt.get("type_rule_id")) if x}
            elif wt and not wt.get("plug"):                 # printed wingtip on its locating key (winglets.yaml WGL-MFG-001)
                instr.append(f"Wingtip ({wt.get('rule_id')}): dry-fit {b.part_no} on the {wt.get('key_length_mm'):g} x {wt.get('key_width_mm'):g} mm locating key "
                             f"on the tip face of {a.part_no} first - it must push fully home with the leading edges in line and no step at the joint. "
                             "Then glue it on the key and the joint face. Left and right tips are mirror images (the left one ends in -P): use the one for this wing side.")
                rule_ids |= {x for x in (wt.get("rule_id"), wt.get("type_rule_id")) if x}
            cj = j.get("cnc_joint")
            if cj:                                          # machined part joint (cnc.yaml CNC-JNT-*)
                instr.append(f"{cj['joint']} ({cj['rule_id']}): {cj['instruction']}")
                cnc = getattr(self.rs, "cnc", None)
                if j["method"] == "screw" and cnc is not None and cnc.joint_torque and not hw:
                    instr.append("Screw torque into tapped metal by thread size: " + "; ".join(
                        f"M{t.thread_diameter_mm:g} {t.torque_n_m:g} N m +/- {t.tolerance_pct:g} % ({t.rule_id}, threadlocker {t.threadlocker})" for t in cnc.joint_torque) + ".")
                    rule_ids |= {t.rule_id for t in cnc.joint_torque}
            t = j.get("tape")
            if j["method"] == "tape_hinge" and t:            # tape data (WI-TAPE-001); never an adhesive
                if t.get("rule_id"):
                    instr.append(f"Hinge tape ({t['rule_id']}): {t['tape_type']}; {t['width_mm']:g} mm wide, at least {t['overlap_each_side_mm']:g} mm on "
                                 f"each part across the{' ' + format(t['gap_mm'], 'g') + ' mm' if t.get('gap_mm') is not None else ''} hinge gap, along the whole hinge line"
                                 + (f" ({t['hinge_length_mm']:g} mm)" if t.get("hinge_length_mm") else "") + (f" on the {t['side']}" if t.get("side") else "") + ".")
                else:
                    instr.append("STOP - hinge tape not defined (no hinge_tape rule in workinst.yaml): ask engineering (see finding WI_TAPE_RULE_MISSING). Do not glue the hinge.")
                if t.get("free_across_gap"):
                    instr.append(f"Do not tape or glue {', '.join(t['free_across_gap'])} to the surface: it stays free across the hinge gap.")
            for cap in (x for x in hw if x.category == "hinge_cap"):     # hinge pin retention: blind bore + snap cap (JNT-HNG-001)
                ft = next((f for f in cap.features if f.get("kind") == "hinge_cap"), None)
                pin = (ft or {}).get("params", {}).get("retains")
                instr.append(f"Check the hinge pin{' ' + pin if pin else ''} is pushed fully home in its blind bore, then push the snap cap {cap.part_no} into the open "
                             f"root end of the bore until its barb clicks past the inner wall face ({(ft or {}).get('rule_id') or 'JNT-HNG-001'}). Pull on the cap: "
                             "it must not come out, and the pin must not slide.")
            m = w.method(j["method"])
            if j["method"] == "screw":                 # per screw, each screw counted once in the step
                new = [x for x in hw if x.category == "fastener" and x.part_no not in counted]
                counted |= {x.part_no for x in new}
                labour += (m.labour_per_joint_s if m else 0.0) * sum(x.qty for x in new)
            else:
                labour += m.labour_per_joint_s if m else 0.0
            rule_ids |= set(j["rule_ids"])
            if j["method"] == "screw":
                torque += [t for t in self.torque(j) if t["part_no"] not in {x["part_no"] for x in torque}]
            if j["method"] == "bond":
                ad = w.adhesive(j.get("adhesive")) or (self.rs.cnc.adhesive(j.get("adhesive")) if getattr(self.rs, "cnc", None) is not None else None)
                if ad is None:
                    self.findings.append({"status": "WARN", "check": "workinst.adhesive", "code": "WI_ADHESIVE_MISSING", "rule_id": None,
                                          "part_no": j["a"], "message": f"Bond {j['a']} / {j['b']} names adhesive '{j.get('adhesive')}', which is not "
                                          "defined in workinst.yaml; no prep, mix or cure times can be given.",
                                          "hint": "Add the adhesive to workinst.yaml or choose a defined one in the accepted choices."})
                elif ad.id not in adhesives:
                    adhesives[ad.id] = ad
        for t in torque:
            rule_ids |= {t["rule_id"]} if t["rule_id"] else set()
            if t["missing"]:
                instr.append(f"STOP - torque not defined for {t['label']} ({t['part_no']}): do not tighten by feel; ask engineering (see finding WI_TORQUE_RULE_MISSING).")
            else:
                instr.append(f"Tighten {t['qty']} x {t['label']} ({t['part_no']}) to {t['torque_n_m']:g} N m +/- {t['tolerance_pct']:g} % "
                             f"({t['rule_id']}, into {t['receiving'].replace('_', ' ')}); threadlocker: {t['threadlocker']}. Tool: {t['tool']}.")
                if t["tool"] not in tools:
                    tools.append(t["tool"])
        ad_rows = []
        for ad in sorted(adhesives.values(), key=lambda a: a.id):
            rule_ids.add(ad.rule_id)
            labour += ad.mix_s + ad.apply_s
            ppe += [x for x in ad.ppe if x not in ppe]
            fx = station.get("fixture_id") or "the station fixture"
            instr += [f"Adhesive {ad.name} ({ad.rule_id}). Surface prep: {ad.surface_prep}", f"Mix: {ad.mix}",
                      f"Apply and close the joint within the open time of {ad.open_time_s / 60:g} min.",
                      f"Clamp in {fx} for {ad.fixture_clamp_s / 60:g} min (do not move); full cure {ad.full_cure_h:g} h before any load or test. "
                      f"Conditions: {ad.conditions}."]
            ad_rows.append({"id": ad.id, "name": ad.name, "rule_id": ad.rule_id, "rule_version": ad.version, "surface_prep": ad.surface_prep,
                            "mix": ad.mix, "mix_s": ad.mix_s, "apply_s": ad.apply_s, "open_time_s": ad.open_time_s,
                            "fixture_clamp_s": ad.fixture_clamp_s, "full_cure_h": ad.full_cure_h, "conditions": ad.conditions,
                            "fixtures_in_loop": fixtures_in_loop(ad.fixture_clamp_s, self.takt_s) if self.takt_s else None,
                            "wip_units": fixtures_in_loop(ad.full_cure_h * 3600, self.takt_s) if self.takt_s else None})
        handling = sum(p.qty for p in nodes) * w.labour.part_handling_s
        for p in nodes:
            rule_ids.add(p.class_rule)
            rule_ids |= {rid for _, rid in preds.get(p.part_no, [])}
        if title is None and len(nodes) == 1 and nodes[0].category == "control_horn":
            # the horn is bonded to the surface's lower skin: name the step after the joint ("Bond the control horn to ...")
            hn = nodes[0].part_no
            other = next((j["b"] if j["a"] == hn else j["a"] for j in joints if hn in (j["a"], j["b"])), None)
            olab = (self.by_no[other].label or self.by_no[other].name) if other in self.by_no else other
            title = f"Bond {nodes[0].label or nodes[0].name} to {olab}" if olab else f"Bond {nodes[0].label or nodes[0].name} to its control surface"
        if title is None:
            verb = "Fit" if nodes and nodes[0].hardware else "Install"
            if len(nodes) == 1:
                title = f"{verb} {nodes[0].label or nodes[0].name}"
            elif nodes:
                title = f"{verb} {len(nodes)} x {nodes[0].category.replace('_', ' ')}: " + ", ".join(p.label or p.part_no for p in nodes[:4]) + (" ..." if len(nodes) > 4 else "")
            else:
                title = "Join"
        if mirror:
            title += " (port side, mirror image)"
        return {"title": title, "parts": [{"part_no": p.part_no, "label": p.label or p.name, "item": p.item, "qty": p.qty, "category": p.category,
                                           "family": p.family, "material_id": p.material_id} for p in nodes],
                "joints": [j["id"] for j in joints], "methods": methods, "tools": tools, "torque": torque, "adhesives": ad_rows,
                "instructions": instr, "verification": verify, "ppe": ppe, "time_s": round(handling + labour, 1),
                "fixture_id": station.get("fixture_id"), "rule_ids": sorted(r for r in rule_ids if r), "qc": [],
                "after": sorted({u for p in nodes for u, _ in preds.get(p.part_no, [])} - {p.part_no for p in nodes})[:12]}


def complete(j: dict, installed: set) -> bool:
    return j["a"] in installed and j["b"] in installed and all(h in installed for h in j["hardware"])


def station_steps(sb: StepBuilder, station: dict, order: list[str], preds: dict, zone_joints: list[dict], installed0: set,
                  max_parts: int, mirror: bool = False) -> list[dict]:
    by_no = sb.by_no
    installed = set(installed0)
    pending = list(zone_joints)
    steps: list[dict] = []
    first = [j for j in pending if complete(j, installed)]            # sub-assemblies joined at the start (final assembly)
    if first:
        pending = [j for j in pending if j not in first]
        zones = sorted({(by_no[j['a']].zone, by_no[j['b']].zone) for j in first})
        t = "Join the sub-assemblies: " + "; ".join(f"{a.replace('_', ' ')} to {b.replace('_', ' ')}" for a, b in zones)
        steps.append(sb.step(station, [], first, preds, mirror, title=t))
    groups: list[tuple[list[WiPart], list[dict]]] = []
    for n in order:
        installed.add(n)
        done = [j for j in pending if complete(j, installed)]
        pending = [j for j in pending if j not in done]
        p = by_no[n]
        sig = (p.category, tuple(sorted({j["method"] for j in done})))
        if groups and len(groups[-1][0]) < max_parts and (groups[-1][0][-1].category, tuple(sorted({j["method"] for j in groups[-1][1]}))) == sig:
            groups[-1][0].append(p)
            groups[-1][1].extend(done)
        else:
            groups.append(([p], done))
    for nodes, js in groups:
        steps.append(sb.step(station, nodes, js, preds, mirror))
    if pending:
        sb.findings.append({"status": "WARN", "check": "workinst.joint_open", "code": "WI_JOINT_NOT_CLOSED", "rule_id": None,
                            "part_no": pending[0]["a"], "message": f"{len(pending)} joint(s) in {station['name']} could not be closed in this "
                            f"station (a member is installed elsewhere): {', '.join(j['id'] for j in pending[:10])}.",
                            "hint": "Check the zone of the parts involved; record the joint as an accepted choice if the inference is wrong."})
    return steps
