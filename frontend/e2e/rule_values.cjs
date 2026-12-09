// Fill in real rule values, end to end, in the real dark and light themes at 1500 px and 390 px.
// Usage: node e2e/rule_values.cjs <baseUrl> <outDir>
// Run it against a FRESH server whose DRONECAD_CONFIG_DIR is a TEMP COPY of config/ (approving writes the rule file).
//  * DRONECAD_AUTH=off: the page, the per-file progress, invalid values refused with CODE + message + hint, a valid preview with its
//    impact, and submitting refused (RULE_VALUES_NEED_IDENTITY), exactly like the design release sign-off.
//  * DRONECAD_AUTH=on (fresh database): also the whole approval: 'ana' submits, cannot approve her own change (SEPARATION_OF_DUTIES),
//    'ben' approves from the Approvals page, the file is written (1 of N confirmed, new rule set id, version bumped).
// Advanced mode via localStorage "dronecad.advanced" = "1". Fails on any browser console error.
const { chromium, request } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

const PW = "correct horse battery";
const SRC = "CG test report TR-12 rev B, table 3";

(async () => {
  const [base, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const api = await request.newContext({ baseURL: base });
  const me = await (await api.get("/api/auth/me")).json();
  const mode = me.mode;
  const result = { mode, shots: [] };
  if (mode === "on") {                                    // first account (admin) + a second person with rule permissions
    const b = await api.post("/api/auth/bootstrap", { data: { username: "ana", display_name: "Ana Engineer", password: PW } });
    assert.equal(b.status(), 201, "bootstrap on a fresh database: " + (await b.text()));
    const tok = (await b.json()).token;
    const u = await api.post("/api/users", { data: { username: "ben", display_name: "Ben Checker", role: "rule_admin", password: PW }, headers: { Authorization: `Bearer ${tok}` } });
    assert.equal(u.status(), 201, await u.text());
  }
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  let allow403 = 0;                                       // a deliberate refused request (logged by the browser as a failed resource)
  const shot = async (page, name) => { const f = path.join(out, name + ".png"); await page.screenshot({ path: f, fullPage: true }); result.shots.push(f); };
  const ctxFor = async (theme, width, who) => {
    const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 950 } });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }, theme);
    if (mode === "on" && who) assert.equal((await ctx.request.post(base + "/api/auth/login", { data: { username: who, password: PW } })).status(), 200);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme} ${width}] ${e}`));
    page.on("console", (m) => {
      if (m.type() !== "error") return;
      if (allow403 > 0 && /status of 403/.test(m.text())) { allow403--; return; }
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

  // ------------------------------------------------------------------ dark, 1500 px: the author's path
  {
    const { ctx, page } = await ctxFor("dark", 1500, "ana");
    await openBalance(page);
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark");
    const chipHref = await page.getByTestId("rule-chip").getAttribute("href");
    assert.equal(chipHref, "/rule-values", "the RULES ... PLACEHOLDER chip links to the page");
    const prog0 = await page.getByTestId("rv-progress").innerText();
    assert.match(prog0, /balance: 0 of 9 values confirmed/, prog0);
    assert.match(await page.getByTestId("rv-disclaimer").innerText(), /not a structural analysis[\s\S]*not an airworthiness certification/i);
    const r = row(page, "forward_limit_pct_mac");
    assert.match(await r.innerText(), /forward_limit_pct_mac[\s\S]*Now:\s*25[\s\S]*% MAC/, "current value and unit shown");
    assert.equal(await r.getByTestId("rv-input-value").inputValue(), "", "nothing pre-filled: the engineer types the real value");
    assert.match(await page.getByTestId("rv-release-why").innerText(), /9 of 9 values of balance.yaml are not confirmed/);
    await shot(page, "dark_1500_01_page");

    // invalid value -> refused with CODE + message + hint, nothing stored
    await r.getByTestId("rv-input-value").fill("500");
    await r.getByTestId("rv-input-source").fill(SRC);
    await page.getByTestId("rv-preview").click();
    await page.getByTestId("rv-preview-error").waitFor();
    const bad = await page.getByTestId("rv-preview-error").innerText();
    assert.match(bad, /RULE_VALUES_INVALID[\s\S]*RULE_SCHEMA_INVALID[\s\S]*BAL-CG-001[\s\S]*How to fix it/, bad);
    assert.equal(await page.getByTestId("rv-submit").count(), 0, "an invalid change cannot be submitted");
    await page.getByTestId("rv-preview-error").scrollIntoViewIfNeeded();
    await shot(page, "dark_1500_02_invalid");

    // missing source -> refused
    await r.getByTestId("rv-input-value").fill("24");
    await r.getByTestId("rv-input-source").fill("");
    await page.getByTestId("rv-preview").click();
    await page.waitForFunction(() => /RULE_VALUE_SOURCE_MISSING/.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));

    // valid -> preview with impact, then submit
    await r.getByTestId("rv-input-source").fill(SRC);
    await page.getByTestId("rv-preview").click();
    await page.waitForFunction(() => /Valid\./.test(document.querySelector('[data-testid="rv-preview-result"]')?.textContent || ""));
    const ok = await page.getByTestId("rv-preview-result").innerText();
    assert.match(ok, /BAL-CG-001[\s\S]*forward_limit_pct_mac: 25 -> 24 % MAC/, ok);
    assert.match(ok, /Stored designs checked: \d+/, "impact preview shown");
    assert.match(ok, /RULE_CROSSREF_INVALID[\s\S]*mass_budget.yaml MSB-CG-001/, "a cross-file WARNING is shown with its code");
    await page.getByTestId("rv-reason").fill("First real CG envelope from the ground test.");
    if (mode === "off") {
      assert(await page.getByTestId("rv-submit").isDisabled(), "auth off: submitting is not available");
      assert.match(await page.getByTestId("rv-identity").innerText(), /RULE_VALUES_NEED_IDENTITY/);
      allow403++;
      const resp = await page.evaluate(async (src) => (await fetch("/api/rules/values/changes", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file: "balance.yaml", edits: [{ rule_id: "BAL-CG-001", field: "forward_limit_pct_mac", value: "24", source: src }] }) })).status, SRC);
      assert.equal(resp, 403, "the server refuses too");
      await page.getByTestId("rv-preview-result").scrollIntoViewIfNeeded();
      await shot(page, "dark_1500_03_preview_auth_off");
    } else {
      await page.getByTestId("rv-submit").click();
      await page.getByTestId("rv-submitted").waitFor();
      const ch = page.locator('[data-testid^="rv-change-RVC-"]').first();
      await ch.waitFor();
      assert.equal(await ch.getByTestId("rv-approve").count(), 0, "the author gets no approve button");
      assert.match(await ch.getByTestId("rv-why").innerText(), /SEPARATION_OF_DUTIES/);
      assert.match(await row(page, "forward_limit_pct_mac").innerText(), /proposes 24 % MAC: waiting for approval/);
      assert.match(await page.getByTestId("rv-progress").innerText(), /0 of 9/, "nothing is written before approval");
      allow403++;
      const own = await page.evaluate(async (id) => (await fetch(`/api/rules/values/changes/${id}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).status,
        Number((await ch.getAttribute("data-testid")).replace("rv-change-RVC-", "")));
      assert.equal(own, 403, "server: the author cannot approve");
      await shot(page, "dark_1500_03_submitted");
    }
    await ctx.close();
  }

  // ------------------------------------------------------------------ dark, 1500 px: the second person approves (auth on)
  let before = null;
  if (mode === "on") {
    const { ctx, page } = await ctxFor("dark", 1500, "ben");
    before = (await (await ctx.request.get(base + "/api/health")).json()).ruleset_id;
    await page.goto(base + "/approvals");
    await page.getByTestId("rv-inbox").waitFor();
    await shot(page, "dark_1500_04_approvals_inbox");
    await page.getByTestId("rv-inbox").getByText("review and approve").click();
    await page.getByTestId("rv-panel").waitFor();
    const ch = page.locator('[data-testid^="rv-change-RVC-"]').first();
    await ch.getByTestId("rv-approve").waitFor();
    await ch.getByTestId("rv-comment").fill("Checked against TR-12.");
    await shot(page, "dark_1500_05_approve");
    await ch.getByTestId("rv-approve").click();
    await page.waitForFunction(() => /balance: 1 of 9 values confirmed/.test(document.querySelector('[data-testid="rv-progress"]')?.textContent || ""));
    await page.getByTestId("rv-only-open").uncheck();
    const done = await row(page, "forward_limit_pct_mac").innerText();
    assert.match(done, /Now:\s*24[\s\S]*Confirmed by ben[\s\S]*Source: CG test report TR-12/, done);
    const after = (await (await ctx.request.get(base + "/api/health")).json()).ruleset_id;
    assert.notEqual(after, before, "the rule set id changed");
    await page.waitForFunction((id) => (document.querySelector('[data-testid="rule-chip"]')?.textContent || "").includes(id), after);
    const f = await (await ctx.request.get(base + "/api/rules/values/file?file=balance.yaml")).json();
    assert.equal(f.file_version, "0.1.1", "file version bumped");
    const audit = await (await ctx.request.get(base + "/api/audit?entity_type=rule_file")).json();
    assert(audit.entries.some((e) => e.action === "rule_values.applied" && e.actor === "ben"), "audit entry written");
    result.ruleset = { before, after };
    await row(page, "forward_limit_pct_mac").scrollIntoViewIfNeeded();
    await shot(page, "dark_1500_06_applied");
    await ctx.close();
  }

  // ------------------------------------------------------------------ light 1500, and both themes at 390 px
  for (const [theme, width] of [["light", 1500], ["dark", 390], ["light", 390]]) {
    const { ctx, page } = await ctxFor(theme, width, "ana");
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
    if (width === 390) {
      await page.goto(base + "/approvals");
      await page.locator('[data-testid="rv-inbox"], [data-testid="rv-inbox-empty"]').first().waitFor();
      await noHScroll(page, `${theme} ${width} approvals`);
      await shot(page, `${theme}_${width}_approvals`);
    }
    await ctx.close();
  }

  await browser.close();
  assert.deepEqual(errors, [], "browser console stayed clean:\n" + errors.join("\n"));
  fs.writeFileSync(path.join(out, "result.json"), JSON.stringify(result, null, 2));
  console.log("rule_values e2e OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
