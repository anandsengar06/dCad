// Model orientation maths (no React, no three.js: plain numbers so it can be tested under node).
// Frame: X aft, Y starboard, Z up. A 90-degree orientation is an exact integer 3x3 matrix (det +1, never a mirror).
// "Step" notation matches the backend (geometry/orientation.py): "X+90", "Z-180": right-handed turn of the MODEL about the fixed axis, in order.

export type Mat = number[][];                       // row-major 3x3
export type Vec = [number, number, number];
export const IDENTITY: Mat = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
export const AXES = ["X", "Y", "Z"] as const;

const zero = (v: number) => (v === 0 ? 0 : v);        // never -0
export const mul = (a: Mat, b: Mat): Mat => a.map((_, i) => [0, 1, 2].map((j) => zero(a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j])));
export const apply = (m: Mat, p: Vec): Vec => [0, 1, 2].map((i) => zero(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2])) as Vec;
export const transpose = (m: Mat): Mat => [0, 1, 2].map((i) => [0, 1, 2].map((j) => m[j][i]));
export const det = (m: Mat) => m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
export const equal = (a: Mat, b: Mat) => a.every((r, i) => r.every((v, j) => v === b[i][j]));
export const key = (m: Mat) => m.flat().join(",");

/** Exact integer matrix of a right-handed turn about axis (0=X,1=Y,2=Z) by quarterTurns * 90 degrees. */
export function rot90(axis: number, quarterTurns: number): Mat {
  const k = ((quarterTurns % 4) + 4) % 4;
  const c = [1, 0, -1, 0][k], s = [0, 1, 0, -1][k];
  const [i, j] = [[1, 2], [2, 0], [0, 1]][axis];
  const R = IDENTITY.map((r) => [...r]);
  R[i][i] = c; R[i][j] = zero(-s); R[j][i] = s; R[j][j] = c;
  return R;
}

const GENS: [number, number][] = [[0, 1], [0, -1], [1, 1], [1, -1], [2, 1], [2, -1]];
const TABLE = new Map<string, [number, number][]>();
(() => {
  TABLE.set(key(IDENTITY), []);
  let frontier: { m: Mat; path: [number, number][] }[] = [{ m: IDENTITY, path: [] }];
  while (frontier.length) {
    const next: typeof frontier = [];
    for (const { m, path } of frontier) for (const [a, q] of GENS) {
      const n = mul(rot90(a, q), m), k = key(n);
      if (!TABLE.has(k)) { const p: [number, number][] = [...path, [a, q]]; TABLE.set(k, p); next.push({ m: n, path: p }); }
    }
    frontier = next;
  }
})();
export const ALL24: Mat[] = [...TABLE.keys()].sort().map((k) => { const v = k.split(",").map(Number); return [v.slice(0, 3), v.slice(3, 6), v.slice(6, 9)]; });

export const isQuarterTurnMatrix = (m: Mat) => TABLE.has(key(m));

export function toSteps(m: Mat): string[] {
  const path = TABLE.get(key(m));
  if (!path) throw new Error("not a proper 90-degree rotation");
  const out: [number, number][] = [];
  for (const [a, q] of path) { if (out.length && out[out.length - 1][0] === a) out[out.length - 1][1] += q; else out.push([a, q]); }
  const res: string[] = [];
  for (const [a, q0] of out) {
    let q = ((q0 % 4) + 4) % 4; if (q === 3) q = -1;
    if (q !== 0) res.push(`${AXES[a]}${q > 0 ? "+" : "-"}${Math.abs(q) * 90}`);
  }
  return res;
}
export function fromSteps(steps: string[]): Mat {
  let M = IDENTITY;
  for (const s of steps) {
    const m = /^\s*([XYZxyz])\s*([+-]?)\s*(\d{1,3})\s*$/.exec(s);
    if (!m) throw new Error(`cannot read step ${s}`);
    const deg = Number(m[3]) * (m[2] === "-" ? -1 : 1);
    if (deg % 90 !== 0) throw new Error(`step ${s} is not a multiple of 90 degrees`);
    M = mul(rot90(AXES.indexOf(m[1].toUpperCase() as "X"), deg / 90), M);
  }
  return M;
}
export const label = (m: Mat) => { const s = toSteps(m); return s.length ? `custom (${s.join(", ")})` : "as imported"; };

// ---- view orientation = exact quarter-turn base B plus fine angles F (degrees, applied about fixed X then Y then Z): V = Rz Ry Rx B
export interface ViewOrient { base: Mat; fine: Vec }
export const VIEW_IDENTITY: ViewOrient = { base: IDENTITY, fine: [0, 0, 0] };
export const isFineZero = (v: ViewOrient) => v.fine.every((a) => a === 0);
export const isIdentityView = (v: ViewOrient) => isFineZero(v) && equal(v.base, IDENTITY);

export function fineMatrix(fine: Vec): Mat {
  const [x, y, z] = fine.map((a) => (a * Math.PI) / 180);
  const Rx: Mat = [[1, 0, 0], [0, Math.cos(x), -Math.sin(x)], [0, Math.sin(x), Math.cos(x)]];
  const Ry: Mat = [[Math.cos(y), 0, Math.sin(y)], [0, 1, 0], [-Math.sin(y), 0, Math.cos(y)]];
  const Rz: Mat = [[Math.cos(z), -Math.sin(z), 0], [Math.sin(z), Math.cos(z), 0], [0, 0, 1]];
  return mul(Rz, mul(Ry, Rx));
}
/** The 3x3 rotation drawn on screen. Exactly the integer base when there is no fine rotation. */
export const viewMatrix = (v: ViewOrient): Mat => (isFineZero(v) ? v.base : mul(fineMatrix(v.fine), v.base));
/** Turn the view by a quarter turn about a FIXED (aircraft / world) axis. */
export const turnView = (v: ViewOrient, axis: number, q: number): ViewOrient => ({ ...v, base: mul(rot90(axis, q), v.base) });

/** Direction presets. 'nose' = the file direction that currently points to the nose; 'up' = the file direction that points up.
 *  Result R maps nose -> -X (the aircraft's nose points forward = -X because X is aft) and up -> +Z, right-handed: rows (-n, u x (-n), u). */
export type Dir = "+X" | "-X" | "+Y" | "-Y" | "+Z" | "-Z";
export const DIRS: Dir[] = ["+X", "-X", "+Y", "-Y", "+Z", "-Z"];
export const dirVec = (d: Dir): Vec => { const v: Vec = [0, 0, 0]; v[AXES.indexOf(d[1] as "X")] = d[0] === "+" ? 1 : -1; return v; };
const cross = (a: Vec, b: Vec): Vec => [zero(a[1] * b[2] - a[2] * b[1]), zero(a[2] * b[0] - a[0] * b[2]), zero(a[0] * b[1] - a[1] * b[0])];
export function presetMatrix(nose: Dir, up: Dir): Mat | null {
  const n = dirVec(nose), u = dirVec(up);
  if (n.some((v, i) => v !== 0 && u[i] !== 0)) return null;           // same axis: not a frame
  const rx: Vec = [zero(-n[0]), zero(-n[1]), zero(-n[2])];
  return [rx, cross(u, rx), u];
}

/** Where each aircraft axis (X aft, Y starboard, Z up) points in the world once the view is applied: the legend. */
export function legend(m: Mat): { axis: string; world: Dir }[] {
  return AXES.map((a, i) => {
    const col = [m[0][i], m[1][i], m[2][i]].map((v) => Math.round(v));
    const k = col.findIndex((v) => v !== 0);
    return { axis: a, world: (col[k] > 0 ? "+" : "-") + AXES[k] as Dir };
  });
}
export const fmtAngles = (v: ViewOrient) => {
  const s = toSteps(v.base);
  const f = v.fine.map((a, i) => (a ? `${AXES[i]}${a > 0 ? "+" : ""}${a.toFixed(1)}°` : "")).filter(Boolean);
  return [...s.map((x) => x + "°"), ...f.map((x) => "fine " + x)].join(", ") || "none";
};

// ---- remembering the view per upload / design (convenience only: browser storage may be empty or blocked)
const sk = (k: string) => `orient:${k}`;
export function loadView(k: string): ViewOrient {
  try {
    const v = JSON.parse(localStorage.getItem(sk(k)) ?? "null");
    if (v && isQuarterTurnMatrix(v.base) && Array.isArray(v.fine) && v.fine.length === 3 && v.fine.every((a: unknown) => typeof a === "number" && isFinite(a))) return { base: v.base, fine: v.fine };
  } catch { /* none saved, or storage blocked */ }
  return VIEW_IDENTITY;
}
export function saveView(k: string, v: ViewOrient) {
  try { if (isIdentityView(v)) localStorage.removeItem(sk(k)); else localStorage.setItem(sk(k), JSON.stringify(v)); } catch { /* private mode */ }
}

/** Human text for a proposed axis permutation A (file -> aircraft): "aircraft X = file +Y, Y = file +X, Z = file -Z". */
export function describePermutation(a: Mat): string {
  return AXES.map((n, i) => {
    const k = a[i].findIndex((v) => Math.round(v) !== 0);
    return `${n} = file ${Math.round(a[i][k]) > 0 ? "+" : "-"}${AXES[k]}`;
  }).join(", ");
}
export const roundMat = (a: Mat): Mat => a.map((r) => r.map((v) => zero(Math.round(v))));
