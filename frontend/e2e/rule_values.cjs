// Fill in real rule values, end to end, in the real dark and light themes at 1500 px and 390 px. One person, no approval.
// Usage: node e2e/rule_values.cjs <baseUrl> <outDir>
// Run it against a FRESH server with DRONECAD_AUTH=off whose DRONECAD_CONFIG_DIR is a TEMP COPY of config/ (Apply writes the rule file):
// the page, the per-file progress, invalid values refused with CODE + message + hint and nothing written, a valid preview with its impact,
// Apply writes the file (1 of 9 confirmed, file version bumped, new rule set id, audit entry, source + typed name recorded), and
// "Release this file" refused until every value is confirmed (RULE_VALUES_NOT_ALL_CONFIRMED).
// Advanced mode via localStorage "dronecad.advanced" = "1". Fails on any browser console error.
const { chromium, request } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

const SRC = "CG test report TR-12 rev B, table 3";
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
  const ctxFor = async (theme, width) => {
    const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 950 } });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }, theme);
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
  const openBalance = async (page) => {
    await page.goto(base);
    await page.locator('[data-testid="nav-rule-values"]:visible, .menubtn:visible').first().waitFor();
    const nav = page.getByTestId("nav-rule-values");
    if (await nav.isVisible().catch(() => false)) await nav.click();
    else { await page.locator(".menubtn").click(); await page.getByTestId("nav-rule-values").click(); }   // phone: the top bar is behind "Menu"
    await page.getByTestId("rule-values").waitFor();
    await page.locator('[data-testid="rv-file-balance.yaml"]:visible, [data-testid="rv-file-select"]:visible').first().waitFor();
    if (await page.getByTestId("rv-file-balance.yaml").isVisible()) await page.getByTestId("rv-file-balance.yaml").click();
    else await page.getByTestId("rv-file-select").selectOption("balance.yaml");
    await page.getByTestId("rv-panel").waitFor();
    await page.waitForFunction(() => /balance: \d+ of \d+ values confirmed/.test(document.querySelector('[data-testid="rv-progress"]')?.textContent || ""));
  };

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
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, `${theme}_${width}_rule_values`);
    await ctx.close();
  }

  await browser.close();
  assert.deepEqual(errors, [], "browser console stayed clean:\n" + errors.join("\n"));
  fs.writeFileSync(path.join(out, "result.json"), JSON.stringify(result, null, 2));
  console.log("rule_values e2e OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
