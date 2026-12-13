// Fix-it buttons end-to-end (docs/FIX_IT.md). Usage: node e2e/fixit.cjs <baseUrl> <repoRoot> <outDir>   (run against a FRESH server)
// A. Simple mode: drop samples/cad/wing_rough.step, make it 3D printed (Simple defaults: quick-release joints, automatic segments).
//    Quick-release goes on field joints only (JNT-FLD-001): the 600 mm wing's segment joint is a factory joint, so segment 2 has no
//    quick-release boss and its best orientation needs supports (PRC-PRINT-001 WARN). That version's fixable findings are those supports
//    and the balance (BAL-CG-001); the layer-direction lines keep only their "What to do" text.
//    Fix it on balance -> preview shows the suggested ballast (rounded up to whole grams) -> Make corrected copy -> v2, banner "Corrected copy of v1: 1 problem fixed, N left".
// B. The same upload made with an explicit segment count of 1 (generator defaults, through the API) FAILS with SEGMENTS_DO_NOT_FIT:
//    the Simple failed card offers Fix it (automatic segments) -> v4 READY. v4 has a print-supports WARN (PRC-PRINT-001) and the balance FAIL:
//    Fix it on supports -> v5; back on v4 Fix all that can be fixed (2) -> one copy with both -> v6.
// Checks v1 / v4 never change, the full design page has the same buttons, no horizontal scroll at 390 px, the console stays clean.
// Screenshots: dark + light at 1500 and 390 px.
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, repo, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const result = {};
  const ctxFor = async (theme, width, height = 900) => {
    const ctx = await browser.newContext({ viewport: { width, height } });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("dronecad.newDesign.last", JSON.stringify({ technique_id: "3d_printed", volume: "1000" })); } catch (e) {} }, theme);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme} ${width}] ${e}`));
    page.on("console", (m) => { if (m.type() === "error" && !/status of 409|status of 422/.test(m.text())) errors.push(`[${theme} ${width}] ${m.text()}`); });
    return { ctx, page };
  };
  const shot = (page, name) => page.screenshot({ path: path.join(out, name + ".png"), fullPage: true });
  const api = async (page, p) => (await page.context().request.get(new URL(p, base).href)).json();
  const post = async (page, p, data) => (await page.context().request.post(new URL(p, base).href, { data })).json();
  const checkBanner = async (page, did, ofNumber) => {
    const r = await api(page, `/api/designs/${did}/fix-result`);
    assert(r.ready, "fix result ready");
    const line = await page.getByTestId("fix-banner-line").innerText();
    assert.match(line, new RegExp(`^Corrected copy of v${ofNumber}: ${r.fixed} problems? fixed, \\d+ left$`), line);
    if (r.not_cleared) assert((await page.getByTestId("fix-not-cleared").first().innerText()).includes("did not clear"), "a fix that did not clear is said plainly");
    return { line, fixes: r.fixes.map((f) => ({ fix_id: f.fix_id, cleared: f.cleared, was: f.was, now: f.now })) };
  };
  const didOf = (page) => Number(page.url().split("/").pop().split("?")[0]);
  const noHScroll = async (page, what) => {
    const w = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    assert(w[0] <= w[1] + 1, `no horizontal scroll (${what}): ${w}`);
  };
  const showAll = async (page) => { const b = page.getByRole("button", { name: /^Show all \d+/ }); if (await b.count()) await b.click(); };
  const waitResult = async (page) => { await page.getByTestId("simple-result").waitFor({ timeout: 900000 }); await showAll(page); };
  const makeCopy = async (page, from) => {
    await page.getByTestId("fix-make").click();
    await page.waitForFunction((d) => /\/designs\/\d+$/.test(location.pathname) && Number(location.pathname.split("/").pop()) !== d, from, { timeout: 60000 });
    await waitResult(page);
    await page.getByTestId("fix-banner").waitFor({ timeout: 60000 });
    return didOf(page);
  };

  // ---------------------------------------------------------------- A. dark, 1500 px: Simple make + balance fix
  let { ctx, page } = await ctxFor("dark", 1500);
  await page.goto(base);
  await page.getByTestId("simple-home").waitFor();
  await page.getByTestId("file-input").setInputFiles(path.join(repo, "samples", "cad", "wing_rough.step"));
  await page.getByTestId("simple-confirm").waitFor({ timeout: 180000 });
  await page.locator('[data-testid="tech-name"]').waitFor({ timeout: 60000 });
  assert.match(await page.getByTestId("tech-name").innerText(), /print/i, "3D printed chosen: " + await page.getByTestId("tech-name").innerText());
  await page.getByTestId("looks-right").click();
  await waitResult(page);
  const v1 = didOf(page);
  const d1 = await api(page, `/api/designs/${v1}`);
  assert.equal(d1.method, "print");
  const fx1 = await api(page, `/api/designs/${v1}/fixes`);
  assert.deepEqual(fx1.fixes.map((f) => f.fix_id), ["supports:WNG-001-S02", "ballast:BAL-CG-001"], "v1 offers the segment 2 supports and the ballast fix");
  assert(fx1.unavailable.some((u) => u.check === "print.layer_direction" && u.code === "NO_PARAMETER"), "layer direction: no fix, with a reason");
  const btns = await page.$$eval('[data-testid="issue-group"]', (gs) => gs.map((g) => ({ head: g.querySelector('[data-testid="issue-headline"]').textContent, fix: !!g.querySelector('[data-testid="fix-it"]') })));
  assert(btns.some((b) => b.fix) && btns.some((b) => !b.fix), "some lines have Fix it, some do not: " + JSON.stringify(btns));
  assert.equal(btns.filter((b) => b.fix).length, 2, "only the supports and balance lines have Fix it: " + JSON.stringify(btns));
  assert.match(await page.getByTestId("fix-all").innerText(), /Fix all that can be fixed \(2\)/i, "Fix all when 2 or more");
  assert((await page.getByText("not a structural analysis", { exact: false }).count()) >= 1, "the rule-checked note stays");
  await shot(page, "dark_1500_01_v1_issues_balance_fix");
  const bal = fx1.fixes.find((f) => f.fix_id === "ballast:BAL-CG-001").changes[0].new;
  await page.locator('[data-testid="fix-it"][data-fix="ballast:BAL-CG-001"]').click();
  await page.getByTestId("fix-sheet").waitFor();
  const sheet1 = await page.getByTestId("fix-sheet").innerText();
  assert(sheet1.includes("Ballast (suggested)") && sheet1.includes(`${bal.mass_g} g`) && /BAL-CG-001/.test(sheet1) && /Suggestion only/.test(sheet1), sheet1);
  assert(Number.isInteger(bal.mass_g) && /rounds the exact/.test(sheet1), "whole grams, and the preview says it was rounded up: " + sheet1);
  await shot(page, "dark_1500_02_preview_ballast");
  await page.getByTestId("fix-cancel").click();
  assert.equal(await page.getByTestId("fix-sheet").count(), 0, "cancel closes the preview, nothing is made");
  assert.equal((await api(page, `/api/projects/${d1.project_id}/designs`)).length, 1);
  await page.locator('[data-testid="fix-it"][data-fix="ballast:BAL-CG-001"]').click();
  const v2 = await makeCopy(page, v1);
  result.banner_v2 = await checkBanner(page, v2, d1.number);
  assert(result.banner_v2.fixes[0].cleared && result.banner_v2.fixes[0].now === "PASS", "the rounded-up ballast clears BAL-CG-001");
  assert.match(result.banner_v2.line, /^Corrected copy of v1: 1 problem fixed, \d+ left$/);
  const d2 = await api(page, `/api/designs/${v2}`);
  assert.deepEqual(d2.options.point_masses, [bal], "the exact suggested ballast is in v2");
  assert.equal((await api(page, `/api/designs/${v2}/fixes`)).fixes.filter((f) => f.kind === "ballast").length, 0, "no second ballast (no chains)");
  await shot(page, "dark_1500_03_copy_v2_banner");
  assert.deepEqual((await api(page, `/api/designs/${v1}`)).options, d1.options, "v1 unchanged");

  // ---------------------------------------------------------------- B. failed version -> Fix it (segments), then supports and Fix all
  const f3 = await post(page, `/api/uploads/${d1.upload_id}/designs`, { method: "print", segments: 1, created_by: "e2e" });
  await page.goto(new URL(`/designs/${f3.id}`, base).href);
  await page.getByTestId("simple-failed").waitFor({ timeout: 900000 });
  await page.locator('[data-testid="simple-failed"] [data-testid="fix-it"][data-fix="segments:auto"]').click();
  await page.getByTestId("fix-sheet").waitFor();
  const sheet3 = await page.getByTestId("fix-sheet").innerText();
  assert(/segments/i.test(sheet3) && /PRN-/.test(sheet3), sheet3);
  await shot(page, "dark_1500_04_failed_version_fix_segments");
  const v4 = await makeCopy(page, f3.id);
  const d4 = await api(page, `/api/designs/${v4}`);
  result.banner_v4 = await checkBanner(page, v4, f3.number);
  assert(result.banner_v4.fixes[0].cleared, "automatic segments: the copy is READY");
  const fx4 = await api(page, `/api/designs/${v4}/fixes`);
  const supIds = fx4.fixes.filter((f) => f.kind === "accept_supports").map((f) => f.fix_id);
  assert(supIds.length >= 1 && fx4.fixes.some((f) => f.fix_id === "ballast:BAL-CG-001"), "v4 offers supports + ballast: " + fx4.fixes.map((f) => f.fix_id));
  assert.match(await page.getByTestId("fix-all").innerText(), new RegExp(`Fix all that can be fixed \\(${fx4.fix_all.fix_ids.length}\\)`, "i"));
  await page.locator(`[data-testid="fix-it"][data-fix="${supIds[0]}"]`).scrollIntoViewIfNeeded();
  await shot(page, "dark_1500_05_v4_issues_with_fix_buttons");
  await page.locator(`[data-testid="fix-it"][data-fix="${supIds[0]}"]`).click();
  await page.getByTestId("fix-sheet").waitFor();
  const sheet4 = await page.getByTestId("fix-sheet").innerText();
  assert(/PRC-PRINT-001/.test(sheet4) && /Parts printed with supports/.test(sheet4) && /corrected copy/i.test(sheet4) && /stay exactly as they are/.test(sheet4), sheet4);
  await shot(page, "dark_1500_06_preview_supports");
  const v5 = await makeCopy(page, v4);
  result.banner_v5 = await checkBanner(page, v5, d4.number);
  assert(result.banner_v5.fixes[0].cleared, "supports accepted: print.supports cleared");
  await shot(page, "dark_1500_07_copy_supports_banner");

  await page.goto(new URL(`/designs/${v4}`, base).href);
  await waitResult(page);
  await page.getByTestId("fix-all").click();
  await page.getByTestId("fix-sheet").waitFor();
  assert.equal(await page.getByTestId("fix-preview").count(), fx4.fix_all.fix_ids.length);
  await shot(page, "dark_1500_08_preview_fix_all");
  const v6 = await makeCopy(page, v4);
  result.banner_v6 = await checkBanner(page, v6, d4.number);
  assert.equal(result.banner_v6.fixes.length, fx4.fix_all.fix_ids.length, "one copy with every fix");
  assert(result.banner_v6.fixes.every((f) => f.cleared), "every fix in the Fix all copy cleared its finding");
  assert.match(result.banner_v6.line, new RegExp(`^Corrected copy of v${d4.number}: ${fx4.fix_all.fix_ids.length} problems fixed, \\d+ left$`));
  await shot(page, "dark_1500_09_fix_all_banner");
  assert.deepEqual((await api(page, `/api/designs/${v4}`)).options, d4.options, "v4 unchanged");

  // the full design page has the same buttons
  await page.goto(new URL(`/designs/${v4}?full=1&tab=validation`, base).href);
  await page.locator('.finding [data-testid="fix-it"]').first().waitFor({ timeout: 60000 });
  assert(await page.locator('.finding [data-testid="fix-it"]').count() >= 2);
  await shot(page, "dark_1500_10_full_page_findings");
  await ctx.close();

  // ---------------------------------------------------------------- phone width and the light theme
  for (const [theme, width, h] of [["dark", 390, 844], ["light", 1500, 900], ["light", 390, 844]]) {
    ({ ctx, page } = await ctxFor(theme, width, h));
    const T = `${theme}_${width}`;
    await page.goto(new URL(`/designs/${v4}`, base).href);
    await waitResult(page);
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme);
    await page.locator(`[data-testid="fix-it"][data-fix="${supIds[0]}"]`).scrollIntoViewIfNeeded();
    await noHScroll(page, T + " issues");
    await shot(page, `${T}_01_issues_with_fix_buttons`);
    await page.locator('[data-testid="fix-it"][data-fix="ballast:BAL-CG-001"]').click();
    await page.getByTestId("fix-sheet").waitFor();
    await noHScroll(page, T + " sheet");
    await page.screenshot({ path: path.join(out, `${T}_02_preview_ballast.png`) });
    await page.getByTestId("fix-cancel").click();
    await page.goto(new URL(`/designs/${v6}`, base).href);
    await waitResult(page);
    await page.getByTestId("fix-banner").waitFor();
    await page.getByTestId("fix-banner").scrollIntoViewIfNeeded();
    await noHScroll(page, T + " banner");
    await shot(page, `${T}_03_fix_all_banner`);
    await ctx.close();
  }
  await browser.close();
  result.designs = { v1, v2, failed: f3.id, v4, v5, v6 };
  result.errors = errors;
  fs.writeFileSync(path.join(out, "fixit_result.json"), JSON.stringify(result, null, 2));
  assert.deepEqual(errors, [], "browser console clean");
  console.log("FIXIT E2E OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
