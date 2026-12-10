// Unit tests of the plain words of the monthly quantity (src/simple/qtyWords.ts), run on a REAL server answer: GET /api/projects/{id}/monthly-quantity
// for a project holding the demo mini assembly with the quantity set to 1,500 a month (scripts/fixtures/monthly_quantity_view.json, captured from the
// backend by frontend/e2e/monthly_quantity.cjs). Usage: node scripts/test-quantity.mjs (also part of npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "qty-unit-"));
const outfile = join(dir, "qtyWords.mjs");
await build({ entryPoints: ["src/simple/qtyWords.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
const fx = JSON.parse(readFileSync("scripts/fixtures/monthly_quantity_view.json", "utf8"));
const t = async (name, fn) => { try { await fn(); console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("typed numbers: plain, with separators, empty and wrong", () => {
  assert.equal(h.parseCount("500"), 500);
  assert.equal(h.parseCount(" 1,000 "), 1000);
  assert.equal(h.parseCount("1 500"), 1500);
  assert.equal(h.parseCount(""), null);
  assert.equal(h.parseCount("0"), null);
  assert.equal(h.parseCount("12.5"), null);
  assert.equal(h.parseCount("-3"), null);
  assert.equal(h.parseCount("lots"), null);
});
await t("the fixture is a real answer with the quantity set", () => {
  assert.equal(fx.set, true);
  assert.equal(fx.quantity.units_per_month, 1500);
  assert.ok(fx.parts.some((p) => p.recommendation), "some part has a recommendation");
  assert.match(fx.disclaimer, /not a structural analysis/);
});
await t("every recommendation sentence names its band and technique rule ids and the quantity", () => {
  for (const p of fx.parts.filter((x) => x.recommendation)) {
    const r = p.recommendation;
    assert.ok(r.sentence.includes(r.band.rule_id) && r.sentence.includes(r.technique.rule_id), r.sentence);
    assert.ok(r.sentence.includes("1,500"), r.sentence);
  }
});
await t("grouping by technique counts every part once and keeps the rule ids", () => {
  const g = h.groupByTechnique(fx.parts);
  const total = g.groups.reduce((s, x) => s + x.count, 0) + g.uncovered;
  assert.equal(total, fx.parts.length);
  for (const x of g.groups) {
    assert.match(x.ruleId, /^TEC-/);
    assert.match(x.bandRuleId, /^QTY-BND-/);
    assert.ok(x.classes.length > 0);
  }
  assert.equal(g.uncovered, fx.parts.filter((p) => !p.recommendation).length);
});
await t("choosing the recommendation or the stand-in says nothing; another way is one plain line with the rule id", () => {
  const r = fx.parts.find((p) => p.recommendation)?.recommendation;
  assert.equal(h.overrideWords(r, r.technique.id, r.technique.label), null);
  if (r.make_with) assert.equal(h.overrideWords(r, r.make_with.id, r.make_with.label), null);
  const w = h.overrideWords(r, "something_else", "Something else");
  assert.ok(w.startsWith("You chose Something else instead of " + r.technique.label), w);
  assert.ok(w.includes(r.band.rule_id) && w.includes("recorded"), w);
  assert.equal(h.overrideWords(null, "x", "X"), null);
});
