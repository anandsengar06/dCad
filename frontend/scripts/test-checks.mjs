// Unit tests of the pass / review / fail helpers (src/api.ts) and the Simple status words (src/simple/plain.ts): every count is design + balance,
// and a balance check that could not run is shown as "balance not checked: CODE", never as zero. Usage: node scripts/test-checks.mjs
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "chk-unit-"));
const entry = join(dir, "entry.ts");
writeFileSync(entry, `export * from ${JSON.stringify(resolve("src/api.ts"))};\nexport { projectStatus, designVerdict } from ${JSON.stringify(resolve("src/simple/plain.ts"))};\n`);
const outfile = join(dir, "checks.mjs");
await build({ entryPoints: [entry], bundle: true, format: "esm", outfile, logLevel: "silent" });
const h = await import(pathToFileURL(outfile).href);
let n = 0;
const t = async (name, fn) => { try { await fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e); process.exitCode = 1; } };

const cg = { check: "balance.cg_envelope", status: "FAIL", rule_id: "BAL-CG-001", rule_version: 1, part_no: null, location_mm: null, suggested_fix: "", message: "CG aft" };
const design = (bc, findings = [{ check: "x", status: "PASS", rule_id: "R-1" }, { check: "analysis.structural", status: "WARN", rule_id: "R-2" }]) =>
  ({ id: 1, status: "READY", state: "READY", findings, balance_check: bc });

await t("findingCounts = design findings + balance findings, rule ids kept", () => {
  const d = design({ findings: [cg, { ...cg, status: "PASS", rule_id: "BAL-MASS-001" }], error: null, code: null, counts: { PASS: 1, WARN: 0, FAIL: 1 } });
  assert.deepEqual(h.findingCounts(d), { PASS: 2, WARN: 1, FAIL: 1 });
  assert.deepEqual(h.allFindings(d).map((f) => f.rule_id), ["R-1", "R-2", "BAL-CG-001", "BAL-MASS-001"]);
});
await t("balance not checked is explicit, with its code", () => {
  const c = { PASS: 1, WARN: 1, FAIL: 0, balance: "not_checked", balance_code: "WING_PLAN_INVALID", balance_error: "x" };
  assert.equal(h.balanceNote(c), "balance not checked: WING_PLAN_INVALID");
  assert.equal(h.checksScope(c), "design checks only (balance not checked: WING_PLAN_INVALID)");
  assert.equal(h.checksScope({ ...c, balance: "checked", balance_code: null }), "design + balance");
  assert.equal(h.balanceNote(null), "");
});
await t("Simple status: a balance FAIL or an unchecked balance is never 'Ready'", () => {
  const base = { uploads: [{ status: "READY" }] };
  assert.equal(h.projectStatus({ ...base, latest_design: { status: "READY", state: "READY", fail: 0, checks: { balance: "checked" } } }), "ready");
  assert.equal(h.projectStatus({ ...base, latest_design: { status: "READY", state: "READY", fail: 1, checks: { balance: "checked" } } }), "attention");
  assert.equal(h.projectStatus({ ...base, latest_design: { status: "READY", state: "READY", fail: 0, checks: { balance: "not_checked" } } }), "attention");
  assert.equal(h.designVerdict(design({ findings: [cg], error: null, code: null, counts: { PASS: 0, WARN: 0, FAIL: 1 } })).key, "attention");
  assert.equal(h.designVerdict(design({ findings: [], error: "could not run", code: "BALANCE_RULES_MISSING", counts: { PASS: 0, WARN: 0, FAIL: 0 } })).key, "attention");
  assert.equal(h.designVerdict(design({ findings: [], error: null, code: null, counts: { PASS: 0, WARN: 0, FAIL: 0 } })).key, "ready");
});
console.log(`${n} checks passed`);
