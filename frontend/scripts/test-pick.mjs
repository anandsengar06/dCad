// Unit tests of viewer picking (src/components/viewerPick.ts): hidden and non-isolated parts are never selected by a click.
// Usage: node scripts/test-pick.mjs   (also: npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "pick-unit-"));
const outfile = join(dir, "pick.mjs");
await build({ entryPoints: ["src/components/viewerPick.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const { pickPart, isShown, partOf } = await import(pathToFileURL(outfile).href);
const THREE = await import(pathToFileURL(join(process.cwd(), "node_modules/three/build/three.module.js")).href);
const t = (name, fn) => { try { fn(); console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

/** Three parts A (front), B (middle), C (back), each a group with one mesh child, plus an edge overlay for A. */
const root = new THREE.Group();
const mk = (n) => { const g = new THREE.Group(); g.name = n; const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1)); m.name = n + "_mesh"; g.add(m); root.add(g); return m; };
const A = mk("A"), B = mk("B"), C = mk("C");
const edge = new THREE.LineSegments(); edge.name = "A__edges"; root.add(edge);
const known = new Set(["A", "B", "C"]);
const hits = [A, B, C].map((object) => ({ object }));

t("partOf maps meshes and edge overlays to their part", () => {
  assert.equal(partOf(A, known), "A"); assert.equal(partOf(edge, known), "A"); assert.equal(partOf(root, known), null);
});
t("nothing hidden: nearest part wins", () => assert.equal(pickPart(hits, known, new Set(), null), "A"));
t("hidden part is skipped, the next shown part is picked", () => assert.equal(pickPart(hits, known, new Set(["A"]), null), "B"));
t("isolation: only the isolated part can be picked, even behind others", () => {
  assert.equal(pickPart(hits, known, new Set(), "C"), "C");
  assert.equal(pickPart([{ object: A }, { object: B }], known, new Set(), "C"), null);
});
t("every hit hidden: nothing is picked", () => assert.equal(pickPart(hits, known, new Set(["A", "B", "C"]), null), null));
t("an invisible object (or ancestor) is never picked", () => {
  B.parent.visible = false;
  assert.equal(pickPart([{ object: B }, { object: C }], known, new Set(), null), "C");
  B.parent.visible = true;
});
t("isShown", () => { assert.ok(isShown("A", new Set(), null)); assert.ok(!isShown("A", new Set(["A"]), null)); assert.ok(!isShown("A", new Set(), "B")); });
