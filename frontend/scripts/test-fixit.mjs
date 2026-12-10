// Unit tests of the fix-it helpers (src/fixApi.ts): which issue line / finding row gets a Fix it button, and the result sentence.
// Usage: node scripts/test-fixit.mjs (also part of npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "fix-unit-"));
const outfile = join(dir, "fix.mjs");
await build({ entryPoints: ["src/fixApi.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

const fix = (o) => ({ changes: [], why: "", value_source: "", changes_geometry: false, rule_id: "R", rule_version: 1, status: "WARN", finding: "", title: o.fix_id, ...o });
const view = { design_id: 1, number: 1, method: "print", basis: "b", unavailable: [], fix_all: { fix_ids: [], left_out: [] }, counts: { PASS: 0, WARN: 0, FAIL: 0 }, disclaimer: "",
  fixes: [fix({ fix_id: "supports:W-S02", kind: "accept_supports", check: "print.supports", part_no: "W-S02", clears: { check: "print.supports", part_no: "W-S02" } }),
          fix({ fix_id: "ballast:BAL-CG-001", kind: "ballast", check: "balance.cg_envelope", part_no: null, clears: { check: "balance.cg_envelope", part_no: null } })] };

await t("a part fix lands only on its own part's line", () => {
  assert.deepEqual(h.fixesFor(view, "W-S02", "supports").map((f) => f.fix_id), ["supports:W-S02"]);
  assert.deepEqual(h.fixesFor(view, "W-S01", "supports"), []);
  assert.deepEqual(h.fixesFor(view, "W-S02", "layer_direction"), []);
});
await t("a whole-design fix (ballast) lands on the balance line", () => {
  assert.deepEqual(h.fixesFor(view, null, "cg_envelope").map((f) => f.fix_id), ["ballast:BAL-CG-001"]);
  assert.deepEqual(h.fixesFor(undefined, null, "cg_envelope"), []);
});
await t("topics match the Simple issue grouping (wall checks are one topic)", () => {
  assert.equal(h.topicOf("mould.foam_wall"), "wall"); assert.equal(h.topicOf("dfm.wall"), "wall"); assert.equal(h.topicOf("mould.shut_off"), "parting");
});
await t("full-page rows: by check and part, never on a PASS row", () => {
  const f = { check: "print.supports", status: "WARN", part_no: "W-S02", message: "", rule_id: "PRC-PRINT-001", rule_version: 1, location_mm: null, suggested_fix: "" };
  assert.equal(h.fixesForFinding(view, f).length, 1);
  assert.equal(h.fixesForFinding(view, { ...f, status: "PASS" }).length, 0);
  assert.equal(h.fixesForFinding(view, { ...f, part_no: "W-S01" }).length, 0);
});
await t("result sentence: fixed and left, and a fix that did not clear is said plainly", () => {
  const r = { ready: true, of_number: 3, fixed: 2, fixes: [{ fix_id: "a", title: "Accept supports", cleared: true }, { fix_id: "b", title: "Add 8 g ballast", cleared: false, still: ["CG at 35.1% MAC"] }, { fix_id: "c", title: "X", cleared: true }] };
  assert.equal(h.resultLine(r, 1), "Corrected copy of v3: 2 problems fixed, 1 left");
  assert.equal(h.resultLine({ ...r, fixed: 1 }, 4), "Corrected copy of v3: 1 problem fixed, 4 left");
  assert.deepEqual(h.notCleared(r), ['"Add 8 g ballast" did not clear the problem. Still open: CG at 35.1% MAC']);
  const r2 = { ...r, fixes: [{ fix_id: "b", title: "Add 211 g ballast", cleared: false, was: "FAIL", now: "WARN", still: ["CG at 33.0% MAC: inside, but within the warn margin"] }] };
  assert.deepEqual(h.notCleared(r2), ['"Add 211 g ballast" did not clear the problem. It is now a warning instead of a failure, but still open: CG at 33.0% MAC: inside, but within the warn margin']);
  assert.match(h.resultLine({ ...r, ready: false }, 0), /being made/);
});
console.log(`${n} fix-it unit tests passed`);
