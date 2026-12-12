"""Field joints versus factory joints (rule JNT-FLD-001, joints.yaml joint_classification).

A FIELD joint is taken apart in the field (wing off the fuselage, tail boom off, a wing transport split); a FACTORY joint is closed
once at the factory (most printed section splits exist only because of the printer's build volume). Tool-free quick-release pins
are generated only on field joints: every quick-release generator asks this module first and reports, per joint, its class and why.

transport_split (wing_segment / fuselage_section): the field splits are the fewest section joints that keep every panel within the
rule's max_transport_length_mm, chosen greedily from the root end (the furthest joint that still fits, then again from there). The
choice is deterministic and depends only on the cut positions and the rule. Rule-checked only: no strength or handling claim.
"""
from __future__ import annotations

from .model import Finding, GenerationError


def classification_rule(rs, where: str):
    jc = getattr(rs.joints, "joint_classification", None) if getattr(rs, "joints", None) is not None else None
    if jc is None:
        raise GenerationError("FIELD_JOINT_RULE_MISSING", f"{where}: quick-release was requested but rule set {getattr(rs, 'ruleset_id', '?')} has no joint_classification "
                              "rule (JNT-FLD-001), so field joints (quick-release) cannot be told from factory joints.",
                              "Add joint_classification to config/rules/joints.yaml through the rule approval flow (a placeholder copy is shipped), or turn quick-release off.")
    return jc


def location_class(rs, location: str, where: str):
    """(entry, rule) for one joint location. Fails loudly when the location is not classified."""
    jc = classification_rule(rs, where)
    e = jc.entry(location)
    if e is None:
        raise GenerationError("FIELD_JOINT_LOCATION_MISSING", f"{where}: {jc.rule_id} does not classify '{location}' joints as field or factory.",
                              f"Add a '{location}' entry to joint_classification in config/rules/joints.yaml through the rule approval flow.")
    return e, jc


def is_field(rs, location: str, where: str) -> tuple[bool, str, object]:
    """For a single joint at `location` (e.g. wing_fuselage): (is field joint, reason, rule)."""
    e, jc = location_class(rs, location, where)
    return e.joint_class == "field", e.reason, jc


def classify_section_joints(rs, location: str, cuts: list[float], where: str, required: dict[int, str] | None = None) -> tuple[list[dict], list[Finding]]:
    """Classify the section joints at cuts[1:-1] (joint i at cuts[i]). `required` forces joint i to field with the given reason (a
    joint another field joint relies on). Returns (one dict per joint, findings)."""
    e, jc = location_class(rs, location, where)
    required = dict(required or {})
    n = len(cuts) - 2
    cls: dict[int, tuple[str, str]] = {}
    findings: list[Finding] = []
    if e.joint_class in ("field", "factory"):
        for i in range(1, n + 1):
            cls[i] = (e.joint_class, e.reason)
    else:                                                            # transport_split: fewest splits keeping every panel within the length
        L = float(e.max_transport_length_mm)
        start, i_start = float(cuts[0]), 0
        for i in range(1, n + 1):
            cls[i] = ("factory", f"joined at the factory: not needed to keep a panel within the {L:g} mm transport length")
        while float(cuts[-1]) - start > L + 1e-6:
            fits = [i for i in range(i_start + 1, n + 1) if float(cuts[i]) - start <= L + 1e-6]
            if fits:
                k = fits[-1]
            else:                                                    # even the next section is longer than the transport length
                k = i_start + 1 if i_start + 1 <= n else None
                seg_end = float(cuts[k]) if k is not None else float(cuts[-1])
                findings.append(Finding("joint.field_classification", "FAIL", f"{where}: the panel from {start:.0f} mm to {seg_end:.0f} mm is {seg_end - start:.0f} mm long, more than the "
                                        f"{L:g} mm transport length of {jc.rule_id}, and there is no section joint inside it to split it.", jc.rule_id, jc.version, None, None,
                                        "Use more sections (a smaller printer or more segments) or raise max_transport_length_mm through the rule approval flow."))
                if k is None:
                    break
            cls[k] = ("field", f"transport split: keeps the panel from {start:.0f} to {float(cuts[k]):.0f} mm within the {L:g} mm transport length")
            start, i_start = float(cuts[k]), k
    for i, why in required.items():
        if 1 <= i <= n and cls[i][0] != "field":
            cls[i] = ("field", why)
    out = [{"joint": i, "y_mm": round(float(cuts[i]), 1), "location": location, "joint_class": cls[i][0], "reason": cls[i][1], "rule_id": jc.rule_id, "rule_version": jc.version}
           for i in range(1, n + 1)]
    if out:
        words = "; ".join(f"joint {d['joint']} ({d['y_mm']:.0f} mm) {d['joint_class']}: {d['reason']}" for d in out)
        nf = sum(d["joint_class"] == "field" for d in out)
        findings.append(Finding("joint.field_classification", "PASS", f"{where}: {nf} of {len(out)} section joint(s) are field joints and get quick-release; "
                                f"the others are factory joints (no quick-release). {words}.", jc.rule_id, jc.version))
    return out, findings
