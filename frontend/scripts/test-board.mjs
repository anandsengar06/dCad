// Unit tests of the batch status board helpers (src/board/words.ts) and the CSV address (src/boardApi.ts). Bundled with esbuild and run with
// node:assert like the other unit tests.  Usage: node scripts/test-board.mjs   (also: npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "board-unit-"));
const load = async (entry, name) => { const outfile = join(dir, name); await build({ entryPoints: [entry], bundle: true, format: "esm", outfile, logLevel: "silent" }); return import(pathToFileURL(outfile).href); };
const w = await load("src/board/words.ts", "words.mjs");
const a = await load("src/boardApi.ts", "api.mjs");
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("boardQuery leaves out empty values and the default sort, same order every time", () => {
  assert.equal(w.boardQuery({}), "");
  assert.equal(w.boardQuery({ sort: "part", q: "  ", process: "", status: "", project_id: null }), "");
  assert.equal(w.boardQuery({ q: " wing  ", sort: "monthly", status: "ready", process: "print", project_id: 3 }), "?project_id=3&process=print&status=ready&q=wing&sort=monthly");
  assert.equal(w.boardQuery({ sort: "name", process: "bought" }), w.boardQuery({ process: "bought", sort: "name" }));
  assert.equal(w.boardQuery({ q: "a&b=c" }), "?q=a%26b%3Dc");
});
await t("csvUrl keeps the filters and asks for csv", () => {
  assert.equal(a.boardApi.csvUrl({ process: "epp_mould", sort: "part" }), "/api/board?process=epp_mould&format=csv");
  assert.equal(a.boardApi.csvUrl({}), "/api/board?format=csv");
});
await t("filtersFrom reads the address bar back", () => {
  assert.deepEqual(w.filtersFrom(new URLSearchParams("process=print&q=wng&project_id=4&sort=status")), { project_id: 4, process: "print", status: "", q: "wng", sort: "status" });
  assert.deepEqual(w.filtersFrom(new URLSearchParams("project_id=abc")), { project_id: null, process: "", status: "", q: "", sort: "part" });
  assert.equal(w.filtersFrom(new URLSearchParams("project_id=-2")).project_id, null);
});
await t("perMonth says not set and why, never guesses", () => {
  assert.deepEqual(w.perMonth({ qty_per_aircraft: 2, aircraft_per_month: null, parts_per_month: null }), { text: "not set", set: false, why: "monthly" });
  assert.deepEqual(w.perMonth({ qty_per_aircraft: null, aircraft_per_month: 1500, parts_per_month: null }), { text: "not set", set: false, why: "qty" });
  assert.deepEqual(w.perMonth({ qty_per_aircraft: 2, aircraft_per_month: 1500, parts_per_month: 3000 }), { text: "3,000 a month", set: true, why: null });
  assert.equal(w.perMonthDetail({ qty_per_aircraft: 2, aircraft_per_month: 1500, parts_per_month: 3000 }), "2 per aircraft x 1,500 aircraft");
  assert.equal(w.perMonthDetail({ qty_per_aircraft: null, aircraft_per_month: 1500, parts_per_month: null }), "");
});
await t("checks, tones and shop-floor words", () => {
  assert.equal(w.checksText(0, 0), "No problems"); assert.equal(w.checksText(2, 1), "2 FAIL, 1 WARN"); assert.equal(w.checksText(0, 3), "3 WARN");
  assert.equal(w.checksTone(1, 0), "bad"); assert.equal(w.checksTone(0, 1), "warn"); assert.equal(w.checksTone(0, 0), "ok");
  assert.equal(w.statusTone("released"), "ok"); assert.equal(w.statusTone("failed"), "bad"); assert.equal(w.statusTone("ready"), "warn"); assert.equal(w.statusTone("not_made"), "");
  assert.equal(w.mouldTone("ready"), "ok"); assert.equal(w.mouldTone("needs_attention"), "bad"); assert.equal(w.mouldTone("not_checked"), "warn"); assert.equal(w.mouldTone("not_moulded"), "");
  assert.equal(w.shopText(null), "-"); assert.equal(w.shopText({ units: 0, complete: 0, steps_total: null }), "None started");
  assert.equal(w.shopText({ units: 2, complete: 1, steps_total: 12 }), "2 started, 1 complete");
  assert.equal(w.shopText({ units: 1, complete: null, steps_total: null }), "1 started, complete: not checked yet");
});
rmSync(dir, { recursive: true, force: true });
console.log(`${n} batch board unit tests passed`);
