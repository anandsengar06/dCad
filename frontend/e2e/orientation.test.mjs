// Run: node e2e/orientation.test.mjs   (bundles src/orientation.ts with esbuild, then asserts hand-computed values)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const out = join(mkdtempSync(join(tmpdir(), "orient-")), "o.mjs");
await build({ entryPoints: ["src/orientation.ts"], bundle: true, format: "esm", platform: "node", outfile: out, logLevel: "silent" });
const o = await import(pathToFileURL(out).href);

assert.equal(o.ALL24.length, 24);
for (const m of o.ALL24) { assert.equal(o.det(m), 1); assert.ok(m.flat().every((v) => [-1, 0, 1].includes(v))); assert.ok(o.equal(o.fromSteps(o.toSteps(m)), m)); }
assert.deepEqual(o.rot90(0, 1), [[1, 0, 0], [0, 0, -1], [0, 1, 0]]);           // same hand-computed matrices as tests/test_orientation.py
assert.deepEqual(o.rot90(1, 1), [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]);
assert.deepEqual(o.rot90(2, 1), [[0, -1, 0], [1, 0, 0], [0, 0, 1]]);
assert.deepEqual(o.fromSteps(["X+90", "X+90", "X+90", "X+90"]), o.IDENTITY);
assert.deepEqual(o.apply(o.rot90(0, 1), [50, 20, 5]), [50, -5, 20]);
assert.deepEqual(o.apply(o.rot90(1, 1), [50, 20, 5]), [5, 20, -50]);
assert.deepEqual(o.apply(o.rot90(2, 1), [50, 20, 5]), [-20, 50, 5]);
assert.equal(o.label(o.IDENTITY), "as imported");
assert.equal(o.label(o.fromSteps(["X+90", "Z+180"])), "custom (X+90, Z+180)");
assert.deepEqual(o.fromSteps(["X+90", "Z+90"]), o.mul(o.rot90(2, 1), o.rot90(0, 1)));          // steps apply in order
// presets: nose -> -X, up -> +Z
for (const n of o.DIRS) for (const u of o.DIRS) {
  const R = o.presetMatrix(n, u);
  if (n[1] === u[1]) { assert.equal(R, null); continue; }
  assert.equal(o.det(R), 1);
  assert.deepEqual(o.apply(R, o.dirVec(n)), [-1, 0, 0]);
  assert.deepEqual(o.apply(R, o.dirVec(u)), [0, 0, 1]);
}
assert.deepEqual(o.presetMatrix("-X", "+Z"), o.IDENTITY);                                       // already in aircraft axes
// legend
assert.deepEqual(o.legend(o.IDENTITY).map((l) => l.world), ["+X", "+Y", "+Z"]);
assert.deepEqual(o.legend(o.rot90(2, 1)).map((l) => l.world), ["+Y", "-X", "+Z"]);              // Rz(90): aircraft X now points world +Y
// view = base + fine
let v = o.VIEW_IDENTITY;
v = o.turnView(v, 0, 1);
assert.ok(o.isFineZero(v) && o.equal(o.viewMatrix(v), o.rot90(0, 1)));                          // exact integer matrix, no float drift
assert.ok(o.isQuarterTurnMatrix(o.viewMatrix(o.turnView(o.turnView(v, 2, 1), 2, -1))));
const f = o.fineMatrix([0, 0, 90]);
assert.ok(Math.abs(f[0][1] + 1) < 1e-12 && Math.abs(f[1][0] - 1) < 1e-12);
assert.ok(!o.isFineZero({ ...v, fine: [0, 0, 10] }));
// storage is optional (node has no localStorage): load falls back to identity, save never throws
assert.ok(o.isIdentityView(o.loadView("x")));
o.saveView("x", v);
console.log("orientation.ts: all assertions passed");
