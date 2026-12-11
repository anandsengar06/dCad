// Unit tests of the mould overlays and the mould pack card words (src/mouldBands.ts), run on a REAL server answer: GET
// /api/uploads/{id}/moulding/pack for a thin ABS lid and a thick ABS block (scripts/fixtures/mould_pack_view.json, captured from the backend
// with the helpers of backend/tests/test_moulding_pack.py). Usage: node scripts/test-mould.mjs (also part of npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "mould-unit-"));
const outfile = join(dir, "mouldBands.mjs");
await build({ entryPoints: ["src/mouldBands.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
const fx = JSON.parse(readFileSync("scripts/fixtures/mould_pack_view.json", "utf8"));
const t = async (name, fn) => { try { await fn(); console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("draft bands: undercut, below rule, at rule, above", () => {
  assert.equal(h.draftBand(-0.5, 1), 0);
  assert.equal(h.draftBand(0, 1), 1);
  assert.equal(h.draftBand(0.99, 1), 1);
  assert.equal(h.draftBand(1, 1), 2);
  assert.equal(h.draftBand(1.9, 1), 2);
  assert.equal(h.draftBand(2, 1), 3);
  assert.equal(h.draftBand(90, 2), 3);
});
await t("wall bands: thin, near minimum, in range, thick, unknown", () => {
  assert.equal(h.wallBand(0.5, 0.8, 4), 0);
  assert.equal(h.wallBand(0.9, 0.8, 4), 1);
  assert.equal(h.wallBand(2, 0.8, 4), 2);
  assert.equal(h.wallBand(4, 0.8, 4), 2);
  assert.equal(h.wallBand(4.5, 0.8, 4), 3);
  assert.equal(h.wallBand(null, 0.8, 4), 4);
  assert.equal(h.wallBand(NaN, 0.8, 4), 4);
  assert.equal(h.DRAFT_COLOURS.length, 4);
  assert.equal(h.WALL_COLOURS.length, 5);
});
await t("card title: ready, needs attention (N), none", () => {
  assert.equal(h.packTitle({ status: "ready", attention_count: 0 }), "Mould pack ready");
  assert.equal(h.packTitle({ status: "needs_attention", attention_count: 3 }), "Mould pack needs attention (3)");
  assert.equal(h.packTitle({ status: "no_moulded_parts", attention_count: 0 }), "No moulded parts");
  assert.equal(h.packTitle({ status: "needs_attention", attention_count: 35, problem_count: 29 }, true), "Mould pack needs attention (29)");
  assert.equal(h.packTitle({ status: "needs_attention", attention_count: 35, problem_count: 29 }), "Mould pack needs attention (35)");
});
await t("the fixture is a real answer: the thick block needs attention, every issue has a rule id and plain words", () => {
  assert.equal(fx.status, "needs_attention");
  assert.equal(h.packTitle(fx), `Mould pack needs attention (${fx.issues.length})`);
  assert.ok(fx.top_issues.length <= fx.issues.length && fx.top_issues.length > 0);
  for (const g of fx.issues) {
    assert.match(g.rule_id, /^[A-Z]+(-[A-Z0-9]+)+$/, JSON.stringify(g));
    assert.ok(g.plain && !g.plain.includes("_"), g.plain);
    assert.ok(["WARN", "FAIL"].includes(g.status));
  }
  assert.equal(fx.top_issues[0].status, "FAIL", "FAIL first");
  assert.equal(fx.top_issues[0].rule_id, "MLD-WALL-INJ");
  assert.ok(fx.rule_ids_used.includes("MLD-PACK-001"));
  assert.match(fx.wording, /not a structural analysis/);
  assert.ok(fx.placeholder_rules && /PLACEHOLDER/.test(fx.placeholder_note));
  assert.ok(fx.files.includes("mould_pack_summary.html") && fx.files.some((f) => f.endsWith("parting_pull.json")));
  assert.ok(!fx.files.some((f) => f.includes("draft_corrected")), "no draft-corrected copy unless a person accepted it");
});
