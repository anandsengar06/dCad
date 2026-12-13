// Unit tests of the edge-overlay simplification used by the 3D viewer (src/components/viewerGeometry.ts). Bundled with esbuild, run with node:assert.
// Usage: node scripts/test-edges.mjs   (also: npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "edges-unit-"));
const outfile = join(dir, "edges.mjs");
await build({ entryPoints: ["src/components/viewerGeometry.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const { simplifyEdges, creasedNormals } = await import(pathToFileURL(outfile).href);
const THREE = await import(pathToFileURL(join(process.cwd(), "node_modules/three/build/three.module.js")).href);
const { toCreasedNormals } = await import(pathToFileURL(join(process.cwd(), "node_modules/three/examples/jsm/utils/BufferGeometryUtils.js")).href);
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

/** LINES geometry from polylines (each a list of [x,y,z]); every polyline is written as consecutive segments, like the server's GLB. */
const lines = (polys) => {
  const a = [];
  for (const p of polys) for (let i = 0; i + 1 < p.length; i++) a.push(...p[i], ...p[i + 1]);
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(a, 3)); return g;
};
const segs = (g) => { const p = g.getAttribute("position"); const o = []; for (let i = 0; i < p.count; i += 2) o.push([[p.getX(i), p.getY(i), p.getZ(i)], [p.getX(i + 1), p.getY(i + 1), p.getZ(i + 1)]]); return o; };
const arc = (r, a0, a1, k, z = 0) => Array.from({ length: k }, (_, i) => { const a = a0 + ((a1 - a0) * i) / (k - 1); return [r * Math.cos(a), r * Math.sin(a), z]; });
const near = (a, b, tol = 1e-6) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) < tol;

await t("small overlays are left alone", () => {
  assert.equal(simplifyEdges(lines([arc(1, 0, 1, 40)]), 0.001), null);
});
await t("straight runs and sub-millimetre steps collapse, every chain keeps its two ends", () => {
  const polys = [];
  for (let k = 0; k < 60; k++) polys.push(Array.from({ length: 40 }, (_, i) => [k, i * 0.0001, 0]));     // 60 short straight edges of 40 points
  const g = simplifyEdges(lines(polys), 0.001);
  assert.ok(g);
  const s = segs(g);
  assert.equal(s.length, 60, "one segment per straight chain");
  for (let k = 0; k < 60; k++) { assert.ok(near(s[k][0], [k, 0, 0])); assert.ok(near(s[k][1], [k, 39 * 0.0001, 0], 1e-7)); }
});
await t("a curve keeps its shape: every dropped point stays within a small distance of the drawn lines", () => {
  const polys = []; for (let k = 0; k < 60; k++) polys.push(arc(1, 0, 0.3, 40, k * 0.01));          // gentle 1 m radius arcs (a long wing skin edge)
  const g = simplifyEdges(lines(polys), 0.001);
  assert.ok(g);
  const s = segs(g);
  assert.ok(s.length < 60 * 39 && s.length >= 60 * 6, "fewer segments but still a curve: " + s.length);
  const dist = (p, a, b) => { const ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], ap = [p[0] - a[0], p[1] - a[1], p[2] - a[2]]; const L = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2; const u = Math.max(0, Math.min(1, (ap[0] * ab[0] + ap[1] * ab[1] + ap[2] * ab[2]) / L)); return Math.hypot(ap[0] - u * ab[0], ap[1] - u * ab[1], ap[2] - u * ab[2]); };
  for (const p of polys.flat()) { const d = Math.min(...s.map(([a, b]) => dist(p, a, b))); assert.ok(d < 0.0005, "deviation " + d); }
});
await t("separate chains are never joined", () => {
  const polys = []; for (let k = 0; k < 100; k++) polys.push([[k, 0, 0], [k, 1, 0], [k + 0.5, 1, 0]]);  // corners: nothing to drop
  const g = simplifyEdges(lines(polys), 0.001);
  assert.equal(g, null, "nothing to gain: the original geometry is kept");
});
await t("creasedNormals gives exactly the normals of three's toCreasedNormals", () => {
  // shapes with sharp and smooth regions, indexed and not, small cells shared by many corners, and a degenerate triangle
  const shapes = [new THREE.BoxGeometry(0.2, 0.1, 0.04, 6, 3, 2), new THREE.SphereGeometry(0.05, 40, 24), new THREE.TorusKnotGeometry(0.3, 0.05, 200, 16),
    new THREE.CylinderGeometry(0.01, 0.02, 0.3, 64, 10), new THREE.BoxGeometry(1, 1, 1).toNonIndexed()];
  const deg = new THREE.BufferGeometry(); deg.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0, 0.001, 0, 0, 0.002, 0, 0, 0, 0, 0, 0, 0.003, 0, 0.003, 0, 0], 3)); shapes.push(deg);
  for (const g of shapes) for (const ang of [Math.PI / 180 * 32, Math.PI / 3]) {
    const want = toCreasedNormals(g.clone(), ang).getAttribute("normal").array;
    const got = creasedNormals(g.clone(), ang).getAttribute("normal").array;
    assert.equal(got.length, want.length);
    for (let i = 0; i < got.length; i++) if (!Object.is(got[i], want[i])) assert.fail(`normal ${i} differs: ${got[i]} vs ${want[i]}`);
  }
});
await t("creasedNormals with a fine cell keeps a smooth fine mesh smooth (no 1 cm blotches) and still keeps creases", () => {
  // a 5 cm sphere meshed finely (like a wingtip in metres): with the 1 cm default, corners 1 cm apart share one averaged normal
  const g = new THREE.SphereGeometry(0.025, 160, 120);
  const fine = creasedNormals(g.clone(), Math.PI / 180 * 32, 1e-4), coarse = creasedNormals(g.clone(), Math.PI / 180 * 32);
  const worst = (geo) => {   // largest angle between a corner normal and the true sphere normal there (deg)
    const p = geo.getAttribute("position"), nn = geo.getAttribute("normal"); let w = 0;
    for (let i = 0; i < p.count; i++) {
      const r = Math.hypot(p.getX(i), p.getY(i), p.getZ(i));
      const c = (p.getX(i) * nn.getX(i) + p.getY(i) * nn.getY(i) + p.getZ(i) * nn.getZ(i)) / r;
      w = Math.max(w, Math.acos(Math.min(1, c)) * 180 / Math.PI);
    }
    return w;
  };
  assert.ok(worst(fine) < 2, `fine cell: ${worst(fine)} deg`);
  assert.ok(worst(coarse) > 5, `the 1 cm cell blurs it: ${worst(coarse)} deg`);
  const box = creasedNormals(new THREE.BoxGeometry(0.01, 0.01, 0.01, 4, 4, 4), Math.PI / 180 * 32, 1e-4).getAttribute("normal");
  for (let i = 0; i < box.count; i++) {
    const m = Math.max(Math.abs(box.getX(i)), Math.abs(box.getY(i)), Math.abs(box.getZ(i)));
    assert.ok(Math.abs(m - 1) < 1e-6, "a box keeps flat faces with sharp creases");
  }
});
rmSync(dir, { recursive: true, force: true });
console.log(`${n} edge tests passed`);
