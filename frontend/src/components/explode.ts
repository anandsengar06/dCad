import * as THREE from "three";

export interface PartBox { center: THREE.Vector3; size: THREE.Vector3 }
export interface ExplodeStep { label: string; deltas: Map<string, THREE.Vector3> }


/**
 * CAD-style exploded view (as in SolidWorks "explode steps"): each step moves a group of parts along ONE axis, the way they are assembled.
 * Spacing is automatic from part extents so parts never overlap, and parts that are collinear (spar through its channel, dowel pins in their
 * holes, hinge pins) stay on their own axis, so the trace lines are straight and every part visibly lines up with where it goes.
 */
export function buildSteps(boxes: Map<string, PartBox>, centre: THREE.Vector3, total: number, main: number, kindOf: (p: string) => string): ExplodeStep[] {
  const ax = new THREE.Vector3(); ax.setComponent(main, 1);
  const get = (n: string) => boxes.get(n)!;
  const names = [...boxes.keys()];
  const isCS = (n: string) => /-CS\d+/.test(n);
  const isHatch = (n: string) => /-HCH/.test(n);
  const isQR = (n: string) => /-QR\d+$/.test(n);
  const used = new Set<string>();
  const steps: ExplodeStep[] = [];
  const add = (label: string, deltas: Map<string, THREE.Vector3>) => { if (deltas.size) { steps.push({ label, deltas }); deltas.forEach((_, k) => used.add(k)); } };

  // in-line body parts: printed segments, ribs, foam cores. They are threaded on the spar, so they must move along the SPAN only.
  // Parts at the same span station (a rib's front and aft halves) form one station and move together, so nothing leaves the spar line.
  const inline = names.filter((n) => ["print_segment", "rib", "foam_core"].includes(kindOf(n)) && !isCS(n) && !isHatch(n)).sort((a, b) => get(a).center.getComponent(main) - get(b).center.getComponent(main));
  const len = (n: string) => get(n).size.getComponent(main);
  type Station = { parts: string[]; c: number; len: number };
  const stations: Station[] = [];
  inline.forEach((n) => {
    const c = get(n).center.getComponent(main), l = len(n), last = stations[stations.length - 1];
    if (last && Math.abs(c - last.c) < 0.6 * Math.max(l, last.len) + 1.0) { last.parts.push(n); last.len = Math.max(last.len, l); last.c = (last.c * (last.parts.length - 1) + c) / last.parts.length; }
    else stations.push({ parts: [n], c, len: l });
  });
  const meanLen = stations.length ? stations.reduce((s_, st) => s_ + st.len, 0) / stations.length : total * 0.2;
  const gap = Math.max(meanLen * 0.28, total * 0.03);
  const totalLen = stations.reduce((s_, st) => s_ + st.len, 0) + Math.max(stations.length - 1, 0) * gap;
  const start0 = centre.getComponent(main) - totalLen / 2;
  const newC: number[] = []; const newEnd: number[] = []; const newStart: number[] = [];
  let cur = start0;
  stations.forEach((st) => { newC.push(cur + st.len / 2); newStart.push(cur); cur += st.len; newEnd.push(cur); cur += gap; });
  const segStation = new Map<string, number>(); stations.forEach((st, i) => st.parts.forEach((n) => segStation.set(n, i)));

  // 1. spar tube: pull out along the span, fully clear of the segments
  const spars = names.filter((n) => kindOf(n) === "spar_tube" && !isCS(n));
  add("Pull the spar tube out along the span", new Map(spars.map((n) => {
    const b = get(n); const shift = centre.getComponent(main) + totalLen / 2 + len(n) / 2 + gap - b.center.getComponent(main);
    return [n, ax.clone().multiplyScalar(shift)];
  })));
  // 2. segments: slide apart along the span with automatic spacing
  add(stations.length > 0 && inline.every((n) => kindOf(n) === "print_segment") ? "Separate the wing segments (auto-spaced)" : "Space the ribs and core pieces along the span",
    new Map(inline.map((n) => [n, ax.clone().multiplyScalar(newC[segStation.get(n)!] - get(n).center.getComponent(main))])));
  // 3. dowel pins stay in line with their holes, in the middle of the opened gap
  const pins = names.filter((n) => kindOf(n) === "dowel_pin" && !isCS(n));
  if (stations.length >= 2) {
    const asmEnd = stations.map((st) => Math.max(...st.parts.map((n) => get(n).center.getComponent(main) + len(n) / 2)));
    add("Release the alignment dowel pins", new Map(pins.map((n) => {
      const c = get(n).center.getComponent(main);
      let bi = 0, bd = Infinity;
      for (let i = 0; i < stations.length - 1; i++) { const dd = Math.abs(c - asmEnd[i]); if (dd < bd) { bd = dd; bi = i; } }
      return [n, ax.clone().multiplyScalar((newEnd[bi] + newStart[bi + 1]) / 2 - c)];
    })));
  }
  // 4. things that mount vertically: hatch covers down, components and cross pins up, screws further out
  const down = new Map<string, THREE.Vector3>(), up = new Map<string, THREE.Vector3>();
  names.forEach((n) => {
    if (used.has(n)) return;
    const b = get(n);
    if (/-SCR$|-RSC$/.test(n)) down.set(n, new THREE.Vector3(0, 0, -(total * 0.32)));
    else if (isHatch(n)) down.set(n, new THREE.Vector3(0, 0, -(total * 0.16 + b.size.z / 2)));
    else if (isQR(n)) up.set(n, new THREE.Vector3(0, 0, total * 0.24));
    else if (kindOf(n) === "component") up.set(n, new THREE.Vector3(0, 0, total * 0.16));
  });
  add("Lift off hatch covers and remove their screws", down);
  add("Pull components and quick-release pins out", up);
  // 5. control surfaces: swing off aft, pull the hinge pin out along its own axis
  // the control horn (own part ...-CSnn-HRN, bonded to the surface's lower skin) travels aft with its surface, then drops off its bond pad
  const isHorn = (n: string) => /-CS\d+-HRN$/.test(n);
  const cs = names.filter((n) => isCS(n) && !/-PIN$/.test(n) && !isHorn(n) && !used.has(n));
  const csPins = names.filter((n) => isCS(n) && /-PIN$/.test(n));
  add("Pull the hinge pins out along the hinge line", new Map(csPins.map((n) => [n, ax.clone().multiplyScalar(get(n).size.getComponent(main) * 0.5 + gap)])));
  const csShift = new Map(cs.map((n) => [n, new THREE.Vector3(get(n).size.x * 0.9 + gap, 0, 0)]));
  add("Slide the control surfaces aft off their hinge lugs", csShift);
  const horns = names.filter((n) => isHorn(n) && !used.has(n));
  add("Lower the control horns off their bond pads", new Map(horns.map((n) => {
    const host = n.replace(/-HRN$/, "");
    const base = csShift.get(host) ?? csShift.get([...csShift.keys()].find((k) => k.startsWith(host + "-SKL")) ?? "") ?? new THREE.Vector3();
    return [n, base.clone().add(new THREE.Vector3(0, 0, -(get(n).size.z * 1.6 + gap * 0.5)))];
  })));
  // skins wrap the structure: upper lifts up, lower drops down; the rear spar web and caps lift/drop/aft away from the structure
  const wrap = new Map<string, THREE.Vector3>();
  names.forEach((n) => {
    if (used.has(n)) return;
    const k = kindOf(n), d = get(n).center.clone().sub(centre);
    if (k === "skin") wrap.set(n, new THREE.Vector3(0, 0, (d.z >= 0 ? 1 : -1) * total * 0.2));
    else if (k === "spar_cap") wrap.set(n, new THREE.Vector3(0, 0, (d.z >= 0 ? 1 : -1) * total * 0.12));
    else if (k === "spar_web") wrap.set(n, new THREE.Vector3(total * 0.12, 0, 0));
  });
  add("Lift off the skins and the rear spar parts", wrap);
  // 6. anything else moves along the single axis it is displaced on most
  const rest = new Map<string, THREE.Vector3>();
  names.forEach((n) => {
    if (used.has(n)) return;
    const d = get(n).center.clone().sub(centre);
    const a = Math.abs(d.x) >= Math.abs(d.y) && Math.abs(d.x) >= Math.abs(d.z) ? "x" : Math.abs(d.y) >= Math.abs(d.z) ? "y" : "z";
    const v = new THREE.Vector3(); v[a as "x" | "y" | "z"] = d[a as "x" | "y" | "z"] * 1.9;
    if (v.length() > 1e-6) rest.set(n, v);
  });
  add("Move remaining parts along their own axis", rest);
  return steps;
}
