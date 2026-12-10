// Unit tests of the plain words of the revision comparison (src/simple/revWords.ts), run on a REAL server answer: GET /api/uploads/{id}/revision-match
// for revision B of the demo assembly against revision A (scripts/fixtures/revision_match_rev_b.json, captured from the backend; see
// samples/demo/make_mini_assembly_rev.py). Usage: node scripts/test-remember.mjs (also part of npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "rem-unit-"));
const outfile = join(dir, "revWords.mjs");
await build({ entryPoints: ["src/simple/revWords.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
const fx = JSON.parse(readFileSync("scripts/fixtures/revision_match_rev_b.json", "utf8"));
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

await t("the summary says how many are the same, changed, new and removed (server counts)", () => {
  const s = h.summaryParts(fx.counts, fx.source.rev);
  assert.deepEqual(s, [`${fx.counts.same} parts same as rev ${fx.source.rev} — answers carried over`, "1 changed", "2 new", "2 removed"]);
});
await t("a changed body says what changed with the server's numbers", () => {
  const rib = fx.bodies.find((b) => b.name === "Rib 3");
  assert.equal(rib.status, "changed");
  const w = rib.diffs.map(h.diffWords);
  assert.ok(w.includes("volume 1.2 → 2 cm³ (+67 %)"), w.join(" | "));
  assert.ok(w.includes("size x 3 → 5 mm"), w.join(" | "));
});
await t("every difference has words and keeps its rule id", () => {
  for (const b of fx.bodies) for (const d of b.diffs) { assert.ok(h.diffWords(d).length > 3); assert.equal(d.rule_id, "CHG-REM-001"); }
});
await t("a renamed body is new, not carried, with a hint only", () => {
  const tube = fx.bodies.find((b) => b.name === "Tube A");
  assert.equal(tube.status, "new"); assert.equal(tube.carried, null); assert.equal(tube.possible_rename_of.name, "Tube 1");
});
await t("only the same bodies carry answers; the others are the ones to answer", () => {
  assert.deepEqual(fx.bodies.filter((b) => b.carried).map((b) => b.index), fx.bodies.filter((b) => b.status === "same").map((b) => b.index));
  assert.deepEqual([...fx.needs_answer].sort((a, b) => a - b), fx.bodies.filter((b) => b.status !== "same").map((b) => b.index));
});
await t("moved, unit and position words", () => {
  assert.equal(h.diffWords({ what: "position", unit: "mm", source: [0, 0, 0], new: [5, 0, 0], tolerance: "0.1 mm", rule_id: "CHG-REM-001", moved_mm: 5 }), "moved 5 mm");
  assert.equal(h.diffWords({ what: "units", unit: "", source: {}, new: {}, tolerance: "", rule_id: "CHG-REM-001" }), "the units look different");
  assert.equal(h.summaryParts({ same: 1, changed: 0, new: 0, removed: 0 }, 2)[0], "1 part same as rev 2 — answers carried over");
});
console.log(`${n} checks passed`);
