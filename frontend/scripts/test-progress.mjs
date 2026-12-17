// Unit tests of the progress percent (src/progressApi.ts): the server's overall percent of a design build is used first, eased towards the
// end of the step now running and never past it; step counts next; otherwise a labelled estimate. Usage: node scripts/test-progress.mjs
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "prog-unit-"));
const outfile = join(dir, "progressApi.mjs");
await build({ entryPoints: ["src/progressApi.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
const t = async (name, fn) => { try { await fn(); console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };
const run = (o) => ({ kind: "design", id: 1, analysis: "make", run_id: 3, status: "running", stage: "Building", step: 0, total: null, elapsed_s: 40, message: null, ...o });

await t("the server's overall percent is exact and shown as is when it just changed", () => {
  assert.deepEqual(h.progressPercent(run({ pct: 42.4, pct_cap: 60, pct_age_s: 0 }), 40, "make"), { pct: 42, exact: true });
  assert.equal(h.percentLabel(h.progressPercent(run({ pct: 42.4, pct_cap: 60, pct_age_s: 0 }), 40, "make")), "42%");
});
await t("while a step works the bar eases towards its end and never passes it", () => {
  const at = (age) => h.progressPercent(run({ pct: 40, pct_cap: 60, pct_age_s: age }), 40, "make").pct;
  assert.ok(at(4) > 40 && at(4) < at(16) && at(16) < 60, [at(4), at(16)].join(","));
  assert.ok(at(1000) <= 60);
});
await t("the overall percent wins over a sub-step count", () => {
  assert.equal(h.progressPercent(run({ pct: 70, pct_cap: 70, pct_age_s: 0, step: 1, total: 4 }), 40, "make").pct, 70);
});
await t("never 100 while running", () => {
  assert.equal(h.progressPercent(run({ pct: 100, pct_cap: 100, pct_age_s: 9 }), 40, "make").pct, 99);
});
await t("without a server percent: step counts, else an 'about' estimate", () => {
  assert.deepEqual(h.progressPercent(run({ step: 1, total: 4 }), 40, "make"), { pct: 25, exact: true });
  const e = h.progressPercent(run({ pct: null }), 40, "make");
  assert.equal(e.exact, false); assert.ok(h.percentLabel(e).startsWith("about "));
});
await t("the banner text uses the steady percent it is given", () => {
  assert.ok(h.progressText(run({ pct: 10, pct_cap: 10, pct_age_s: 0 }), 40, "make", { pct: 12, exact: true }).endsWith("12%"));
});
await t("a long step keeps moving: the easing follows the run's own speed", () => {
  // 3.4 % reached after 3 s (about 1.1 %/s): a step to 23 % should take about 17 s at that speed, so it is still moving at 30 s
  const at = (age) => h.progressPercent(run({ pct: 3.4, pct_cap: 23, pct_age_s: age, elapsed_s: 3 + age }), 3 + age, "make").pct;
  assert.ok(at(10) < at(30) && at(30) < 23, [at(10), at(30)].join(","));
  assert.ok(at(10) <= 15, String(at(10)));                                   // not at the end of the step after 10 s
});
