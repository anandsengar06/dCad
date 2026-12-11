// Unit tests of the shop-floor helpers (src/shopfloor/words.ts) and the API error split (src/shopFloorApi.ts). Bundled with esbuild and run with
// node:assert like the other unit tests.  Usage: node scripts/test-shopfloor.mjs   (also: npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "sf-unit-"));
const load = async (entry, name) => { const outfile = join(dir, name); await build({ entryPoints: [entry], bundle: true, format: "esm", outfile, logLevel: "silent" }); return import(pathToFileURL(outfile).href); };
const w = await load("src/shopfloor/words.ts", "words.mjs");
const a = await load("src/shopFloorApi.ts", "api.mjs");
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };
const S = (id, code = "KIT") => ({ id, station: { code, name: code + " station" } });

await t("unitProblem matches the server rule (SHOP_UNIT_REQUIRED / SHOP_BAD_UNIT)", () => {
  for (const ok of ["SN-0001", "BATCH 2026-12/A", "a", "X".repeat(60), "Lot#7", "sn.1_b"]) assert.equal(w.unitProblem(ok), null, ok);
  assert.match(w.unitProblem(""), /Type the serial/); assert.match(w.unitProblem("   "), /Type the serial/);
  for (const bad of ["-x", " .x", "SN<1>", "X".repeat(61), "a;b", "é1"]) assert.match(w.unitProblem(bad), /1 to 60/, bad);
  assert.equal(w.unitProblem("  SN-1  "), null);                       // trimmed like the server
});
await t("progress counts only ticked steps that exist now", () => {
  const steps = [S("KIT-01"), S("KIT-02"), S("WGR-01", "WGR")];
  assert.deepEqual(w.progress(steps, undefined), { done: 0, total: 3, pct: 0, label: "0 of 3 steps done" });
  const st = { "KIT-01": { done: true }, "KIT-02": { done: false }, "OLD-01": { done: true } };
  assert.deepEqual(w.progress(steps, st), { done: 1, total: 3, pct: 33, label: "1 of 3 steps done" });
  assert.equal(w.progress([S("A")], { A: { done: true } }).label, "1 of 1 step done");
  assert.equal(w.progress([], {}).pct, 0);
});
await t("nextStep is the first unticked step in order", () => {
  const steps = [S("A"), S("B"), S("C")];
  assert.equal(w.nextStep(steps, { A: { done: true } }).id, "B");
  assert.equal(w.nextStep(steps, { A: { done: true }, B: { done: false } }).id, "B");
  assert.equal(w.nextStep(steps, { A: { done: true }, B: { done: true }, C: { done: true } }), null);
  assert.equal(w.nextStep(steps, undefined).id, "A");
});
await t("byStation keeps the assembly order and splits on station changes", () => {
  const g = w.byStation([S("K1"), S("K2"), S("W1", "WGR"), S("F1", "FAS"), S("F2", "FAS")]);
  assert.deepEqual(g.map((x) => [x.code, x.steps.map((s) => s.id)]), [["KIT", ["K1", "K2"]], ["WGR", ["W1"]], ["FAS", ["F1", "F2"]]]);
  assert.deepEqual(w.byStation([]), []);
});
await t("minutes in plain words", () => {
  assert.equal(w.minutes(null), ""); assert.equal(w.minutes(0), ""); assert.equal(w.minutes(12.4), "about 12 s"); assert.equal(w.minutes(0.2), "about 1 s");
  assert.equal(w.minutes(95), "about 1.5 min"); assert.equal(w.minutes(600), "about 10 min"); assert.equal(w.minutes(130), "about 2 min");
});
await t("splitDetail reads CODE: message Hint: hint", () => {
  assert.deepEqual(a.splitDetail(409, "SHOP_ALREADY_TICKED: Step KIT-01 of SN-1 was already ticked. Hint: Reload the page."),
    { status: 409, code: "SHOP_ALREADY_TICKED", message: "Step KIT-01 of SN-1 was already ticked.", hint: "Reload the page." });
  assert.deepEqual(a.splitDetail(422, "SHOP_BAD_UNIT: bad"), { status: 422, code: "SHOP_BAD_UNIT", message: "bad", hint: "" });
  assert.deepEqual(a.splitDetail(500, "Internal Server Error"), { status: 500, code: "", message: "Internal Server Error", hint: "" });
});
rmSync(dir, { recursive: true, force: true });
console.log(`${n} shop-floor unit tests passed`);
