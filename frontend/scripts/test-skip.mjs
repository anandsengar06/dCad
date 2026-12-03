// Unit tests of the pure skip / delete helpers (src/skip/helpers.ts). Usage: node scripts/test-skip.mjs (also part of npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "sk-unit-"));
const outfile = join(dir, "helpers.mjs");
await build({ entryPoints: ["src/skip/helpers.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("bodyIndexOf reads the body number of a part number", () => {
  assert.equal(h.bodyIndexOf("ASM-001-B012"), 11); assert.equal(h.bodyIndexOf("ASM-001-B001"), 0); assert.equal(h.bodyIndexOf("WNG-001"), null);
});
await t("thumbSource: skipped bodies of a confirmed model come from glb-with-skipped by label", () => {
  const sk = h.thumbSource(5, "READY", { label: "B003", part_no: null, skipped: true }, "abc");
  assert.deepEqual(sk, { glbUrl: "/api/uploads/5/glb-with-skipped?k=abc", partNo: "B003" });
  const inc = h.thumbSource(5, "READY", { label: "B003", part_no: "ASM-001-B003", skipped: false }, "abc");
  assert.deepEqual(inc, { glbUrl: "/api/uploads/5/glb?s=READY&r=abc", partNo: "ASM-001-B003" });
  const pre = h.thumbSource(5, "AWAITING_CONFIRMATION", { label: "B003", part_no: null, skipped: true }, "abc");
  assert.deepEqual(pre, { glbUrl: "/api/uploads/5/glb?s=AWAITING_CONFIRMATION", partNo: "B003" });
});
await t("skippedSignature changes with the included set and the skipped set, not with their order", () => {
  const a = h.skippedSignature([{ index: 0, skipped: false, included: true }, { index: 1, skipped: true, included: false }]);
  const same = h.skippedSignature([{ index: 1, skipped: true, included: false }, { index: 0, skipped: false, included: true }]);
  const other = h.skippedSignature([{ index: 0, skipped: false, included: true }, { index: 1, skipped: false, included: true }]);
  assert.equal(a, same); assert.notEqual(a, other);
});
await t("applyFilter: show all, hide skipped, only skipped", () => {
  const rows = [{ i: 1, skipped: false }, { i: 2, skipped: true }, { i: 3, skipped: false }];
  assert.equal(h.applyFilter(rows, "all").length, 3);
  assert.deepEqual(h.applyFilter(rows, "hide").map((r) => r.i), [1, 3]);
  assert.deepEqual(h.applyFilter(rows, "only").map((r) => r.i), [2]);
});
await t("bulkTargets only lists selected rows that would change", () => {
  const rows = [{ index: 0, skipped: false }, { index: 1, skipped: true }, { index: 2, skipped: false }];
  const sel = new Set([0, 1]);
  assert.deepEqual(h.bulkTargets(rows, sel, "skip"), [0]); assert.deepEqual(h.bulkTargets(rows, sel, "include"), [1]); assert.deepEqual(h.bulkTargets(rows, sel, "delete"), [0, 1]);
  assert.deepEqual(h.bulkTargets(rows, new Set(), "delete"), []);
});
await t("undoOf and summary", () => {
  assert.equal(h.undoOf("skip"), "include"); assert.equal(h.undoOf("include"), "skip"); assert.equal(h.undoOf("delete"), "restore"); assert.equal(h.undoOf("restore"), null);
  assert.equal(h.summary("delete", 3), "Deleted 3 bodies"); assert.equal(h.summary("skip", 1), "Skipped 1 body");
});
rmSync(dir, { recursive: true, force: true });
console.log(process.exitCode ? "FAILED" : `${n} tests passed`);
