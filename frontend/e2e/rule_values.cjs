// Fill in real rule values, end to end, in the real dark and light themes at 1500 px and 390 px. One person, no approval.
// Usage: node e2e/rule_values.cjs <baseUrl> <outDir>
// Run it against a FRESH server with DRONECAD_AUTH=off whose DRONECAD_CONFIG_DIR is a TEMP COPY of config/ (Apply writes the rule file):
// the page, the per-file progress, invalid values refused with CODE + message + hint and nothing written, a valid preview with its impact,
// Apply writes the file (1 of 9 confirmed, file version bumped, new rule set id, audit entry, source + typed name recorded), and
// "Release this file" refused until every value is confirmed (RULE_VALUES_NOT_ALL_CONFIRMED).
// Fewer values to fill in: "Processes we use" (nothing hidden until the owner chooses; unticking CNC machining and Vacuum casting moves
// cnc.yaml and vacuum_casting.yaml under "Not used here (2 files)", the headline count drops, the rule set id does not change, a hidden
// file still opens), and one source for many values ("Select all not confirmed" on fitcheck.yaml, one "Source for selected values",
// Apply: every value confirmed unchanged with that source, one change id).
// Advanced mode via localStorage "dronecad.advanced" = "1" (one Simple screenshot with "0"). Fails on any browser console error.
const { chromium, request } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

const SRC = "CG test report TR-12 rev B, table 3";
const SRC_ALL = "Fit-check procedure FC-2 rev A, section 3";
const NAME = "Ana Engineer";

(async () => {
  const [base, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const api = await request.newContext({ baseURL: base });
  const mode = (await (await api.get("/api/auth/me")).json()).mode;
  assert.equal(mode, "off", "run this against a server with DRONECAD_AUTH=off");
  const result = { mode, shots: [] };
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  let allowFail = 0;                                      // a deliberate refused request (logged by the browser as a failed resource)
  const shot = async (page, name) => { const f = path.join(out, name + ".png"); await page.screenshot({ path: f, fullPage: true }); result.shots.push(f); };
  const ctxFor = async (theme, width, adv = true) => {
    const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 950 }, deviceScaleFactor: 1 });
    await ctx.addInitScript(([t, a]) => { try { localStorage.setItem("theme", t); localStorage.setItem("dronecad.advanced", a); } catch (e) {} }, [theme, adv ? "1" : "0"]);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme} ${width}] ${e}`));
    page.on("console", (m) => {
      if (m.type() !== "error") return;
      if (allowFail > 0 && /status of (409|422)/.test(m.text())) { allowFail--; return; }
      errors.push(`[${theme} ${width}] ${m.text()}`);
    });
    return { ctx, page };
  };
  const noHScroll = async (page, what) => {
    const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
    assert(w[0] <= w[1] + 1, `${what}: no horizontal page scroll (scrollWidth ${w[0]} > ${w[1]})`);
  };
  const row = (page, field) => page.getByTestId(`rv-row-BAL-CG-001-${field}`);
  const openFile = async (page, file) => {
    await page.locator(`[data-testid="rv-file-${file}"]:visible, [data-testid="rv-file-select"]:visible`).first().waitFor();
    if (await page.getByTestId(`rv-file-${file}`).isVisible()) await page.getByTestId(`rv-file-${file}`).click();
    else await page.getByTestId("rv-file-select").selectOption(file);
    await page.getByTestId("rv-panel").waitFor();
    const stem = file.replace(/\.yaml$/, "");
    await page.waitForFunction((st) => new RegExp(`^${st}: \\d+ of \\d+ values confirmed`).test(document.querySelector('[data-testid="rv-progress"]')?.textContent || ""), stem);
  };
  const openBalance = async (page) => {
    await page.goto(base);
    await page.locator('[data-testid="nav-rule-values"]:visible, .menubtn:visible').first().waitFor();
    const nav = page.getByTestId("nav-rule-values");
    if (await nav.isVisible().catch(() => false)) await nav.click();
    else { await page.locator(".menubtn").click(); await page.getByTestId("nav-rule-values").click(); }   // phone: the top bar is behind "Menu"
    await page.getByTestId("rule-values").waitFor();
    await openFile(page, "balance.yaml");
  };
  const toFill = async (page) => { const t = await page.getByTestId("rv-to-fill").textContent(); return [Number(/^(\d+)/.exec(t)[1]), t]; };

  // ------------------------------------------------------------------ dark, 1500 px: one engineer fills in a value
  {
    const { ctx, page } = await ctxFor("dark", 1500);
    await openBalance(page);
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark");
    assert.equal(await page.getByTestId("rule-chip").getAttribute("href"), "/rule-values", "the RULES ... PLACEHOLDER chip links to the page");
    const prog0 = await page.getByTestId("rv-progress").innerText();
    assert.match(prog0, /balance: 0 of 9 values confirmed/, prog0);
    assert.match(await page.getByTestId("rv-disclaimer").innerText(), /not a structural analysis[\s\S]*not an airworthiness certification/i);
    const steps = await page.locator(".rv-steps li").allInnerTexts();
    assert.equal(steps.length, 4, "4 steps, no approval step: " + steps.join(" | "));
    assert(!/approv/i.test(steps.join(" ")), "no approval step");
    assert.equal(await page.getByTestId("rv-name-input").inputValue(), "", "the optional name is empty");
    const r = row(page, "forward_limit_pct_mac");
    assert.match(await r.innerText(), /forward_limit_pct_mac[\s\S]*Now:\s*25[\s\S]*% MAC/, "current value and unit shown");
    assert.equal(await r.getByTestId("rv-input-value").inputValue(), "", "nothing pre-filled: the engineer types the real value");
    assert.match(await page.getByTestId("rv-release-why").innerText(), /9 of 9 values of balance.yaml are not confirmed/);
    assert.equal(await page.getByTestId("rv-release-btn").count(), 0, "no release button before every value is confirmed");
    allowFail++;
    const rel0 = await page.evaluate(async () => { const r = await fetch("/api/rules/values/release", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file: "balance.yaml" }) }); const d = (await r.json()).detail; return [r.status, typeof d === "string" ? d.split(":")[0] : d.code]; });
    assert.deepEqual(rel0, [409, "RULE_VALUES_NOT_ALL_CONFIRMED"], "the server refuses the release too");
    await shot(page, "dark_1500_01_page");

    // invalid value -> refused with CODE + message + hint, nothing written
    const before = (await (await ctx.request.get(base + "/api/health")).json()).ruleset_id;
    await r.getByTestId("rv-input-value").fill("500");
    await r.getByTestId("rv-input-source").fill(SRC);
    await page.getByTestId("rv-preview").click();
    await page.getByTestId("rv-preview-error").waitFor();
    const bad = await page.getByTestId("rv-preview-error").innerText();
    assert.match(bad, /RULE_VALUES_INVALID[\s\S]*RULE_SCHEMA_INVALID[\s\S]*BAL-CG-001[\s\S]*How to fix it/, bad);
    assert.equal(await page.getByTestId("rv-apply").count(), 0, "an invalid value cannot be applied");
    allowFail++;
    const forced = await page.evaluate(async (src) => { const r = await fetch("/api/rules/values/apply", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file: "balance.yaml", edits: [{ rule_id: "BAL-CG-001", field: "forward_limit_pct_mac", value: "500", source: src }] }) }); return [r.status, (await r.json()).detail.code]; }, SRC);
    assert.deepEqual(forced, [422, "RULE_VALUES_INVALID"], "the server refuses an invalid value");
    assert.equal((await (await ctx.request.get(base + "/api/health")).json()).ruleset_id, before, "nothing written");
    await page.getByTestId("rv-preview-error").scrollIntoViewIfNeeded();
    await shot(page, "dark_1500_02_invalid");

    // missing source -> refused
    await r.getByTestId("rv-input-value").fill("24");
    await r.getByTestId("rv-input-source").fill("");
    await page.getByTestId("rv-preview").click();
    await page.waitForFunction(() => /RULE_VALUE_SOURCE_MISSING/.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));

    // valid -> preview with impact, then Apply writes the file straight away
    await r.getByTestId("rv-input-source").fill(SRC);
    await page.getByTestId("rv-name-input").fill(NAME);
    await page.getByTestId("rv-preview").click();
    await page.waitForFunction(() => /Valid\./.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));
    const ok = await page.getByTestId("rv-preview-result").innerText();
    assert.match(ok, /BAL-CG-001[\s\S]*forward_limit_pct_mac: 25 -> 24 % MAC/, ok);
    assert.match(ok, /Stored designs checked: \d+/, "impact preview shown");
    assert.match(ok, /RULE_CROSSREF_INVALID[\s\S]*mass_budget.yaml MSB-CG-001/, "a cross-file WARNING is shown with its code");
    await page.getByTestId("rv-reason").fill("First real CG envelope from the ground test.");
    await page.getByTestId("rv-preview-result").scrollIntoViewIfNeeded();
    await shot(page, "dark_1500_03_preview");
    await page.getByTestId("rv-apply").click();
    await page.getByTestId("rv-applied").waitFor();
    assert.match(await page.getByTestId("rv-applied").innerText(), /RVC-\d+ applied[\s\S]*file version 0\.1\.1[\s\S]*Recorded as Ana Engineer/);
    await page.waitForFunction(() => /balance: 1 of 9 values confirmed/.test(document.querySelector('[data-testid="rv-progress"]')?.textContent || ""));
    await page.getByTestId("rv-only-open").uncheck();
    const done = await row(page, "forward_limit_pct_mac").innerText();
    assert.match(done, /Now:\s*24[\s\S]*Confirmed by Ana Engineer[\s\S]*RVC-\d+[\s\S]*Source: CG test report TR-12/, done);
    const after = (await (await ctx.request.get(base + "/api/health")).json()).ruleset_id;
    assert.notEqual(after, before, "the rule set id changed");
    await page.waitForFunction((id) => (document.querySelector('[data-testid="rule-chip"]')?.textContent || "").includes(id), after);
    const f = await (await ctx.request.get(base + "/api/rules/values/file?file=balance.yaml")).json();
    assert.equal(f.file_version, "0.1.1", "file version bumped");
    assert.equal(f.status, "PLACEHOLDER", "not released yet");
    const audit = await (await ctx.request.get(base + "/api/audit?entity_type=rule_file")).json();
    assert(audit.entries.some((e) => e.action === "rule_values.applied" && e.actor === NAME), "audit entry written");
    result.ruleset = { before, after };
    await row(page, "forward_limit_pct_mac").scrollIntoViewIfNeeded();
    await shot(page, "dark_1500_04_applied");
    await ctx.close();
  }

  // ------------------------------------------------------------------ dark, 1500 px: processes we use, then one source for many values
  {
    const { ctx, page } = await ctxFor("dark", 1500);
    await openBalance(page);
    const procSum = await page.getByTestId("rv-processes-summary").innerText();
    assert.match(procSum, /not chosen yet, so every file is shown/, procSum);
    assert.equal(await page.getByTestId("rv-hidden-files").count(), 0, "nothing hidden before the owner chooses");
    const [all0, t0] = await toFill(page);
    assert.match(t0, /^\d+ values to fill$/, t0);
    for (const k of ["printing_3d", "cnc", "epp", "injection_moulding", "vacuum_casting"])
      assert(await page.getByTestId(`rv-proc-${k}`).locator("input").isChecked(), `${k} ticked while nothing is chosen`);
    assert.match(await page.getByTestId("rv-processes-in-designs").innerText(), /Stored designs use: .*information only/);
    const rsBefore = (await (await ctx.request.get(base + "/api/health")).json()).ruleset_id;
    await page.getByTestId("rv-proc-cnc").locator("input").uncheck();
    await page.getByTestId("rv-proc-vacuum_casting").locator("input").uncheck();
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, "dark_1500_05_processes_checklist");
    await page.getByTestId("rv-processes-save").click();
    await page.getByTestId("rv-hidden-summary").waitFor();
    assert.equal(await page.getByTestId("rv-hidden-summary").innerText(), "Not used here (2 files)");
    const [n1, t1] = await toFill(page);
    assert.match(t1, new RegExp(`^${n1} values to fill for your processes \\(of ${all0}\\)$`), t1);
    assert(n1 < all0, `the headline count dropped (${n1} < ${all0})`);
    assert.match(await page.getByTestId("rv-processes-summary").innerText(), /Processes we use: 3D printing, EPP foam, Injection moulding$/);
    assert.equal(await page.getByTestId("rv-hidden-files").locator('[data-testid="rv-file-cnc.yaml"]').count(), 1, "cnc.yaml is under Not used here");
    assert.equal(await page.getByTestId("rv-hidden-files").locator('[data-testid="rv-file-vacuum_casting.yaml"]').count(), 1);
    assert.equal(await page.getByTestId("rv-hidden-files").locator('[data-testid="rv-file-epp.yaml"]').count(), 0, "epp.yaml stays in the list");
    assert.equal((await (await ctx.request.get(base + "/api/health")).json()).ruleset_id, rsBefore, "hiding never changes the rule set id");
    const audit = await (await ctx.request.get(base + "/api/audit?entity_type=rule_settings")).json();
    assert(audit.entries.some((e) => e.action === "rule_values.processes_set" && JSON.stringify(e.detail.to) === JSON.stringify(["printing_3d", "epp", "injection_moulding"])), "audit entry");
    await page.getByTestId("rv-hidden-summary").click();                      // still openable
    await page.getByTestId("rv-file-cnc.yaml").click();
    await page.getByTestId("rv-file-hidden").waitFor();
    assert.match(await page.getByTestId("rv-file-hidden").innerText(), /Not used here: CNC machining is not ticked/);
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, "dark_1500_06_not_used_here");

    // one source for many values
    await openFile(page, "fitcheck.yaml");
    const total = Number(/of (\d+) values/.exec(await page.getByTestId("rv-progress").innerText())[1]);
    const sel = page.getByTestId("rv-select-open");
    assert.equal(await sel.textContent(), `Select all not confirmed (${total})`);
    await sel.click();
    assert.equal(await page.getByTestId("rv-selected-count").innerText(), `${total} selected`);
    const infill = page.getByTestId("rv-row-FIT-PRT-001-infill_pct");
    assert(await infill.getByTestId("rv-select").isChecked());
    assert.equal(await infill.getByTestId("rv-input-value").inputValue(), "10", "a selected value starts at its current number");
    assert.equal(await page.getByTestId("rv-source-all").inputValue(), "", "the source is never pre-filled");
    assert.equal(await infill.getByTestId("rv-input-source").inputValue(), "");
    await page.getByTestId("rv-preview").click();                             // no source anywhere -> refused
    await page.waitForFunction(() => /RULE_VALUE_SOURCE_MISSING/.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));
    await page.getByTestId("rv-source-all").fill(SRC_ALL);
    assert.match(await page.getByTestId("rv-submit-count").innerText(), new RegExp(`${total} values in this change, with one source`));
    await page.getByTestId("rv-preview").click();
    await page.waitForFunction(() => /Valid\./.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));
    const pvText = await page.getByTestId("rv-preview-result").innerText();
    assert.match(pvText, /infill_pct: 10 %, kept as it is \(source: Fit-check procedure FC-2 rev A, section 3\)/, pvText);
    await page.evaluate(() => window.scrollTo(0, 0));                       // full-page shot from the top (the sticky header stays on top)
    await shot(page, "dark_1500_07_multi_select");
    await page.getByTestId("rv-apply").click();
    await page.getByTestId("rv-applied").waitFor();
    await page.waitForFunction((n) => new RegExp(`fitcheck: ${n} of ${n} values confirmed`).test(document.querySelector('[data-testid="rv-progress"]')?.textContent || ""), total);
    const f = await (await ctx.request.get(base + "/api/rules/values/file?file=fitcheck.yaml")).json();
    const ids = new Set(f.values.map((v) => v.confirmed && v.confirmed.change_id));
    assert(f.values.every((v) => v.confirmed && v.confirmed.source === SRC_ALL), "every value confirmed with the one source");
    assert.equal(ids.size, 1, "one change for all values");
    assert.equal(f.changes[0].edits.length, total, "each value recorded separately in the change");
    assert.equal(await page.getByTestId("rv-release-btn").count(), 1, "the file can now be released");
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, "dark_1500_08_all_confirmed");
    await ctx.close();
  }

  // ------------------------------------------------------------------ dark, 1500 px, Simple mode (the page is reachable from the Simple header chip)
  {
    const { ctx, page } = await ctxFor("dark", 1500, false);
    await page.goto(base + "/rule-values");
    await page.getByTestId("rule-values").waitFor();
    await openFile(page, "balance.yaml");
    await noHScroll(page, "dark 1500 Simple");
    await page.getByTestId("rv-processes-summary").click();
    await page.getByTestId("rv-row-BAL-CG-001-aft_limit_pct_mac").getByTestId("rv-select").check();
    await page.getByTestId("rv-row-BAL-MASS-001-max_total_mass_g").getByTestId("rv-select").check().catch(() => {});
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, "dark_1500_simple_rule_values");
    await ctx.close();
  }

  // ------------------------------------------------------------------ light 1500, and both themes at 390 px
  for (const [theme, width] of [["light", 1500], ["dark", 390], ["light", 390]]) {
    const { ctx, page } = await ctxFor(theme, width);
    await openBalance(page);
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme);
    await noHScroll(page, `${theme} ${width} rule values`);
    const r = row(page, "aft_limit_pct_mac");
    await r.getByTestId("rv-input-value").fill("abc");
    await r.getByTestId("rv-input-source").fill(SRC);
    await page.getByTestId("rv-preview").click();
    await page.waitForFunction(() => /RULE_VALUE_NOT_NUMBER/.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));
    await noHScroll(page, `${theme} ${width} with an error`);
    await page.getByTestId("rv-processes-summary").click();                  // the checklist, open
    await page.getByTestId("rv-proc-cnc").waitFor();
    await r.getByTestId("rv-select").uncheck();
    await page.getByTestId("rv-select-open").click();                         // the multi-select with one source
    await page.getByTestId("rv-source-all").fill(SRC);
    assert.match(await page.getByTestId("rv-selected-count").innerText(), /^\d+ selected$/);
    await noHScroll(page, `${theme} ${width} with the checklist and the multi-select`);
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, `${theme}_${width}_rule_values`);
    await ctx.close();
  }

  await browser.close();
  assert.deepEqual(errors, [], "browser console stayed clean:\n" + errors.join("\n"));
  fs.writeFileSync(path.join(out, "result.json"), JSON.stringify(result, null, 2));
  console.log("rule_values e2e OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
