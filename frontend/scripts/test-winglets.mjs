// Unit tests of the wingtip helpers (src/wingletApi.ts): plain words, addresses and the CODE / message / hint error a failed call throws.
// Bundled with esbuild and run with node:assert like the other unit tests.  Usage: node scripts/test-winglets.mjs   (also: npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "winglet-unit-"));
const outfile = join(dir, "api.mjs");
await build({ entryPoints: ["src/wingletApi.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const a = await import(pathToFileURL(outfile).href);
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("every shape and every way of making a tip has plain words", () => {
  assert.deepEqual(Object.keys(a.SHAPE_WORDS).sort(), ["blended", "raked", "rounded_cap"]);
  for (const k of ["merged", "own_part", "moulded_with_shells", "laid_up_with_skins", "printed_plug_bond"]) assert.ok(a.attachWords(k).length > 10 && !a.attachWords(k).includes("_"), k);
  assert.equal(a.attachWords(undefined), "");
});
await t("preview address escapes the type id and names the rule set (a new rule set gets a new picture)", () => {
  assert.equal(a.wingletApi.previewUrl(7, "tall blend", "rs1"), "/api/designs/7/wingtip/preview/tall%20blend?r=rs1");
  assert.notEqual(a.wingletApi.previewUrl(7, "raked", "rs1"), a.wingletApi.previewUrl(7, "raked", "rs2"));
});
await t("cruise estimate: query leaves out empty values, words and signs are plain", () => {
  assert.equal(a.aeroQuery({}), "");
  assert.equal(a.aeroQuery({ mass_kg: " 2.5 ", speed_mps: "", altitude_m: "300" }), "?mass_kg=2.5&altitude_m=300");
  assert.equal(a.aeroQuery({ make: "print" }), "?make=print");                  // the tip's make changes its added mass
  assert.equal(a.aeroQuery({ mass_kg: "2", make: undefined }), "?mass_kg=2");
  assert.equal(a.pctWords(-6.24), "6.2% less"); assert.equal(a.pctWords(3), "3.0% more"); assert.equal(a.pctWords(0.01), "no change");
  assert.equal(a.signedPct(-6.24), "-6.2%"); assert.equal(a.signedPct(12), "+12.0%"); assert.equal(a.signedPct(NaN), "-");
  const row = (p) => ({ vs_no_tip: { total_drag_pct: p } });
  assert.equal(a.aeroLine(row(-6.4)), "about 6% less drag at cruise (estimate)");
  assert.equal(a.aeroLine(row(2.6)), "about 3% more drag at cruise (estimate)");
  assert.equal(a.aeroLine(row(0.2)), "about the same drag at cruise (estimate)");
});
await t("a refused choice throws CODE, message and hint", async () => {
  globalThis.fetch = async () => ({ ok: false, status: 409, statusText: "Conflict",
    json: async () => ({ detail: { code: "WINGLET_ALREADY_CHOSEN", message: "Design v2 already has the raked tip.", hint: "Pick another tip." } }) });
  await assert.rejects(a.wingletApi.choose(3, "raked", "bob"), (e) => e.code === "WINGLET_ALREADY_CHOSEN" && e.hint === "Pick another tip." && e.status === 409);
});
await t("an invalid type lists every problem", async () => {
  const issues = [{ code: "RULE_INVALID", message: "height_pct_semispan 50 is outside 2..30", hint: "" }];
  globalThis.fetch = async () => ({ ok: false, status: 422, statusText: "", json: async () => ({ detail: { code: "WINGLET_TYPE_INVALID", message: "1 problem(s)", hint: "h", issues } }) });
  await assert.rejects(a.wingletApi.addType({ id: "x", label: "x", description: "xxxxx", shape: "raked", params: {} }, "src", "", ""),
    (e) => e.code === "WINGLET_TYPE_INVALID" && e.issues.length === 1);
});
rmSync(dir, { recursive: true, force: true });
console.log(`${n} winglet unit tests passed`);
