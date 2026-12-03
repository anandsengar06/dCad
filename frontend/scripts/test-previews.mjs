// Unit tests of the pure part-preview helpers (src/previews/helpers.ts). No test runner is configured in this project, so the file is bundled
// with esbuild (shipped with vite) and run with node:assert.  Usage: node scripts/test-previews.mjs   (also: npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "pv-unit-"));
const outfile = join(dir, "helpers.mjs");
await build({ entryPoints: ["src/previews/helpers.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("pxBucket quantises to the next bucket and caps dpr at 2", () => {
  assert.equal(h.pxBucket(28, 1), 64); assert.equal(h.pxBucket(44, 1), 64); assert.equal(h.pxBucket(44, 2), 96); assert.equal(h.pxBucket(320, 2), 640);
  assert.equal(h.pxBucket(320, 1), 384); assert.equal(h.pxBucket(2000, 3), 640); assert.equal(h.pxBucket(40, 0), 64);
});
await t("thumbKey separates url, part, size, class and theme", () => {
  const k = h.thumbKey("/a?s=READY", "P1", 96, "wing", "dark");
  assert.equal(k, "/a?s=READY|P1|96|wing|dark");
  for (const o of [["/b", "P1", 96, "wing", "dark"], ["/a?s=READY", "P2", 96, "wing", "dark"], ["/a?s=READY", "P1", 192, "wing", "dark"], ["/a?s=READY", "P1", 96, "rib", "dark"], ["/a?s=READY", "P1", 96, "wing", "light"]])
    assert.notEqual(h.thumbKey(...o), k);
  assert.equal(h.thumbKey("u", "p", 64, "", "dark"), "u|p|64|unknown|dark");
});
await t("nodeNameOf: label before confirmation, part number after", () => {
  assert.equal(h.nodeNameOf("AWAITING_CONFIRMATION", "B001", "ASM-001-B001"), "B001");
  assert.equal(h.nodeNameOf("READY", "B001", "ASM-001-B001"), "ASM-001-B001");
  assert.equal(h.nodeNameOf("READY", "B001", null), "B001");
});
await t("sizeFromBbox and formatting", () => {
  assert.deepEqual(h.sizeFromBbox([0, 0, 0, 10, 20, 30]), [10, 20, 30]);
  assert.equal(h.sizeFromBbox([1, 2]), null); assert.equal(h.sizeFromBbox(null), null); assert.equal(h.sizeFromBbox([0, 0, 0, NaN, 1, 1]), null);
  assert.equal(h.formatSizeMm([224, 600, 52.2]), "224 x 600 x 52.2 mm"); assert.equal(h.formatSizeMm([3, 4.5, 120]), "3.00 x 4.50 x 120 mm"); assert.equal(h.formatSizeMm(null), "size unknown");
  assert.equal(h.formatMassG(null), "mass unknown"); assert.equal(h.formatMassG(48.7), "49 g"); assert.equal(h.formatMassG(2.345), "2.3 g"); assert.equal(h.formatMassG(1500), "1.50 kg");
});
await t("placePopover prefers right, flips left / below / above, always stays inside", () => {
  const vp = { w: 1000, h: 800 }, card = { w: 300, h: 400 };
  let r = h.placePopover({ left: 100, top: 100, right: 140, bottom: 140 }, card, vp);
  assert.equal(r.side, "right"); assert.equal(r.left, 150);
  r = h.placePopover({ left: 900, top: 100, right: 940, bottom: 140 }, card, vp);
  assert.equal(r.side, "left"); assert.equal(r.left, 900 - 10 - 300);
  r = h.placePopover({ left: 100, top: 780, right: 140, bottom: 799 }, card, vp);
  assert(r.top + card.h <= 800 - 8 && r.top >= 8, "clamped vertically near the bottom edge");
  r = h.placePopover({ left: 350, top: 20, right: 650, bottom: 60 }, { w: 400, h: 300 }, { w: 1000, h: 800 }); // wide anchor: right fits (650+10+400=1060>1000), left fits? 350-10-400<0 -> below
  assert.equal(r.side, "bottom"); assert.equal(r.top, 70);
  r = h.placePopover({ left: 350, top: 700, right: 650, bottom: 740 }, { w: 400, h: 300 }, { w: 1000, h: 800 });
  assert.equal(r.side, "top"); assert.equal(r.top, 700 - 10 - 300);
  r = h.placePopover({ left: 5, top: 5, right: 55, bottom: 55 }, { w: 300, h: 300 }, { w: 320, h: 320 });  // nothing fits: still inside
  assert(r.left >= 8 && r.left + 300 <= 320 - 8 + 0.0001 || r.left === 8);
});
await t("WorkQueue: priority order, FIFO ties, dedupe, cancel before start", async () => {
  const ran = [];
  const q = new h.WorkQueue({ now: () => 0, schedule: async () => {}, budgetMs: 1e9 });
  let release; const gate = new Promise((r) => (release = r));
  const first = q.add("gate", 5, async () => { await gate; ran.push("gate"); return "g"; });   // occupies the loop while the rest queue up
  const a = q.add("a", 0, () => { ran.push("a"); return "A"; });
  const b = q.add("b", 2, () => { ran.push("b"); return "B"; });
  const c = q.add("c", 2, () => { ran.push("c"); return "C"; });
  const a2 = q.add("a", 3, () => { ran.push("a-dup"); return "A2"; });                     // same key: shares the job, raises its priority
  const d = q.add("d", 1, () => { ran.push("d"); return "D"; });
  d.cancel();
  release();
  assert.deepEqual(await Promise.all([first.promise, a.promise, b.promise, c.promise, a2.promise]), ["g", "A", "B", "C", "A"]);
  assert.deepEqual(ran, ["gate", "a", "b", "c"]);
  await assert.rejects(d.promise, (e) => e instanceof h.Cancelled);
  assert.equal(q.size, 0);
});
await t("WorkQueue: a job with one of two consumers cancelled still runs; yields after the budget", async () => {
  let clock = 0; let yields = 0;
  const q = new h.WorkQueue({ now: () => clock, schedule: async () => { yields++; }, budgetMs: 10 });
  const x = q.add("x", 1, () => { clock += 6; return 1; });
  const x2 = q.add("x", 1, () => 0); x2.cancel();
  const y = q.add("y", 1, () => { clock += 6; return 2; });
  const z = q.add("z", 1, () => { clock += 6; return 3; });
  assert.deepEqual(await Promise.all([x.promise, y.promise, z.promise]), [1, 2, 3]);
  assert(yields >= 1, "yielded at least once between jobs (" + yields + ")");
});
await t("WorkQueue: failing work rejects only its own promise", async () => {
  const q = new h.WorkQueue({ now: () => 0, schedule: async () => {}, budgetMs: 1e9 });
  const bad = q.add("bad", 1, () => { throw new Error("boom"); });
  const good = q.add("good", 1, () => "ok");
  await assert.rejects(bad.promise, /boom/); assert.equal(await good.promise, "ok");
});
rmSync(dir, { recursive: true, force: true });
console.log(process.exitCode ? "FAILED" : `${n} tests passed`);
