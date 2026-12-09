// Unit tests of the finding grouping of the Simple workspace (src/simple/issues.ts), run on REAL findings of an EPP wing design
// (scripts/fixtures/epp_wing_findings.json, captured from the backend). Usage: node scripts/test-issues.mjs (also part of npm run test:unit)
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "iss-unit-"));
const outfile = join(dir, "issues.mjs");
await build({ entryPoints: ["src/simple/issues.ts"], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
const fx = JSON.parse(readFileSync("scripts/fixtures/epp_wing_findings.json", "utf8"));
const nameOf = (p) => fx.names[p] ?? p;
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

const groups = h.groupFindings(fx.findings, nameOf);
await t("fewer lines than findings, same result every time", () => {
  assert.ok(groups.length < fx.findings.length / 2, `${groups.length} groups from ${fx.findings.length} findings`);
  assert.deepEqual(h.groupFindings([...fx.findings].reverse(), nameOf).map((g) => g.key + g.headline), groups.map((g) => g.key + g.headline));
});
await t("no finding is lost: every merged finding keeps its rule id, check and message", () => {
  assert.equal(groups.reduce((a, g) => a + g.count, 0), fx.findings.length);
  for (const f of fx.findings) assert.ok(groups.some((g) => g.rules.some((r) => r.check === f.check && r.message === f.message && r.rule_id === f.rule_id)), f.check + " " + f.message);
});
await t("the two wall-thickness checks of a part are ONE line with both rule ids", () => {
  const w = groups.filter((g) => g.topic === "wall" && g.part_no === "WNG-001-SHL");
  assert.equal(w.length, 1);
  assert.equal(w[0].level, "FAIL");
  assert.match(w[0].headline, /too thin: 2\.48 mm, needs at least 6 mm/);
  const ids = w[0].rules.map((r) => r.rule_id).sort();
  assert.deepEqual(ids, ["DFM-PRC-EPP", "MLD-FOAM-001"]);
  assert.match(w[0].fix, /^Thicken to at least 6 mm or use smaller beads/);
  assert.ok(h.ruleLine(w[0]).includes("MLD-FOAM-001") && h.ruleLine(w[0]).includes("DFM-PRC-EPP"));
});
await t("headline names the part in words, not the part number", () => {
  const w = groups.find((g) => g.topic === "wall" && g.part_no === "WNG-001-SHU");
  assert.ok(!w.headline.includes("WNG-001"), w.headline);
});
await t("failures sort first; part levels follow the worst group", () => {
  const first = groups.findIndex((g) => g.level === "WARN"), lastFail = groups.map((g) => g.level).lastIndexOf("FAIL");
  assert.ok(lastFail < first);
  const lv = h.partLevels(groups);
  assert.equal(lv["WNG-001-SHU"], "FAIL"); assert.equal(lv["WNG-001-SHL"], "FAIL"); assert.equal(lv["WNG-001-SPAR"], undefined);
  assert.equal(lv["WNG-001-RFT"], "WARN");
});
await t("undercut and draft counts come from the findings' own ids (plus the 'and N more' line)", () => {
  const u = groups.find((g) => g.topic === "undercut" && g.part_no === "WNG-001-SHU");
  assert.match(u.headline, /has 4 undercuts that need a side action/);
  const d = groups.find((g) => g.topic === "draft" && g.part_no === "WNG-001-SHU");
  assert.match(d.headline, /3 areas with too little draft/);
});
await t("a measured spot is kept when any merged finding carries one", () => {
  const u = groups.find((g) => g.topic === "undercut" && g.part_no === "WNG-001-SHU");
  assert.ok(Array.isArray(u.location_mm) && u.location_mm.length === 3);
});
await t("an unknown check keeps the finding's own words", () => {
  const g = h.groupFindings([{ check: "x.new_thing", status: "WARN", message: "P-1: something odd 3 mm.", rule_id: "R-1", rule_version: 2, part_no: "P-1", location_mm: null, suggested_fix: "Fix >= 2 mm (supplier data)" }], () => "The widget");
  assert.equal(g[0].headline, "The widget: something odd 3 mm.");
  assert.equal(g[0].fix, "Fix at least 2 mm");
});
await t("every problem has a what-to-do sentence (the fix, else a generic step, never empty)", () => {
  const all = groups;
  for (const g of all) assert.ok(g.todo && g.todo.length > 10, "todo for " + g.key);
  const none = h.groupFindings([{ check: "x.new_thing", status: "WARN", message: "P-1: odd.", rule_id: "R-1", rule_version: 1, part_no: "P-1", location_mm: null, suggested_fix: "" }], () => "P");
  assert.match(none[0].todo, /Ask an engineer/);
  const wall = h.groupFindings([{ check: "mould.foam_wall", status: "FAIL", message: "P-1: 2 mm (10th percentile) is below the minimum 6 mm.", rule_id: "R-2", rule_version: 1, part_no: "P-1", location_mm: null, suggested_fix: "" }], () => "P");
  assert.match(wall[0].todo, /Thicken the wall/);
});

await t("a balance (BAL-CG-001) FAIL gets a plain sentence with the finding's own numbers and keeps its rule id", () => {
  const f = { check: "balance.cg_envelope", status: "FAIL", rule_id: "BAL-CG-001", rule_version: 1, part_no: null, location_mm: null, suggested_fix: "Move a heavy point mass forward.",
    message: "CG at 41.7% MAC (x 90.0 mm; MAC 200.0 mm, LE at x 6.6 mm), allowed 25-35% MAC: 6.7% MAC aft of the aft limit. Aircraft frame X aft, Y starboard, Z up." };
  const g = h.groupFindings([f], nameOf);
  assert.equal(g.length, 1);
  assert.equal(g[0].level, "FAIL");
  assert.equal(g[0].headline, "The centre of gravity is at 41.7% of the wing's mean chord; the allowed range is 25% to 35%.");
  assert.equal(g[0].rules[0].rule_id, "BAL-CG-001");
});
console.log(`${n} checks passed`);
