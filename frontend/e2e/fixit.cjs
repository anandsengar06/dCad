// Fix-it buttons end-to-end (docs/FIX_IT.md). Usage: node e2e/fixit.cjs <baseUrl> <repoRoot> <outDir>   (run against a FRESH server)
// Simple mode: drop samples/cad/wing_rough.step, make it 3D printed, then
//   1. Fix it on a print-supports finding (PRC-PRINT-001)  -> preview -> Make corrected copy -> v2, banner "1 problem fixed"
//   2. Fix it on the balance finding (BAL-CG-001)          -> preview shows the exact suggested ballast -> v3
//   3. back on v1: Fix all that can be fixed (2)           -> one copy with both fixes -> v4
// and checks that the thin / as-drawn kind of finding has NO Fix button (layer direction here), that v1 never changes, the full design page
// has the same buttons, no horizontal scroll at 390 px, the browser console stays clean. Screenshots: dark + light at 1500 and 390 px.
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

  // ---------------------------------------------------------------- dark, 1500 px: the whole flow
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
  const supIds = fx1.fixes.filter((f) => f.kind === "accept_supports").map((f) => f.fix_id);
  assert(supIds.length >= 1 && fx1.fixes.some((f) => f.fix_id === "ballast:BAL-CG-001"), "v1 offers supports + ballast fixes: " + fx1.fixes.map((f) => f.fix_id));
  // Fix it buttons only where DroneCAD can apply the fix; the layer-direction and 'no point masses' lines keep only their text
  const btns = await page.$$eval('[data-testid="issue-group"]', (gs) => gs.map((g) => ({ head: g.querySelector('[data-testid="issue-headline"]').textContent, fix: !!g.querySelector('[data-testid="fix-it"]') })));
  assert(btns.some((b) => b.fix) && btns.some((b) => !b.fix), "some lines have Fix it, some do not: " + JSON.stringify(btns));
  assert(btns.filter((b) => /layers stacked along the span|No point masses/i.test(b.head)).every((b) => !b.fix), "no Fix it on lines DroneCAD cannot fix");
  assert.equal(await page.getByTestId("fix-all").count(), 1);
  assert.match(await page.getByTestId("fix-all").innerText(), new RegExp(`Fix all that can be fixed \\(${fx1.fix_all.fix_ids.length}\\)`, "i"));
  assert((await page.getByText("not a structural analysis", { exact: false }).count()) >= 1, "the rule-checked note stays");
  await shot(page, "dark_1500_01_issues_with_fix_buttons");

  // 1. supports
  await page.locator(`[data-testid="fix-it"][data-fix="${supIds[0]}"]`).click();
  await page.getByTestId("fix-sheet").waitFor();
  const sheet1 = await page.getByTestId("fix-sheet").innerText();
  assert(/PRC-PRINT-001/.test(sheet1) && /Parts printed with supports/.test(sheet1) && /corrected copy/i.test(sheet1) && /stay exactly as they are/.test(sheet1), sheet1);
  await shot(page, "dark_1500_02_preview_supports");
  await page.getByTestId("fix-cancel").click();
  assert.equal(await page.getByTestId("fix-sheet").count(), 0, "cancel closes the preview, nothing is made");
  assert.equal((await api(page, `/api/projects/${d1.project_id}/designs`)).length, 1);
  await page.locator(`[data-testid="fix-it"][data-fix="${supIds[0]}"]`).click();
  const v2 = await makeCopy(page, v1);
  const b2 = await page.getByTestId("fix-banner-line").innerText();
  assert.match(b2, /^Corrected copy of v1: 1 problem fixed, \d+ left$/, b2);
  result.banner_v2 = b2;
  await shot(page, "dark_1500_03_copy_v2_banner");

  // 2. balance (ballast) on v2
  await page.locator('[data-testid="fix-it"][data-fix="ballast:BAL-CG-001"]').click();
  await page.getByTestId("fix-sheet").waitFor();
  const fx2 = await api(page, `/api/designs/${v2}/fixes`);
  const bal = fx2.fixes.find((f) => f.kind === "ballast").changes[0].new;
  const sheet2 = await page.getByTestId("fix-sheet").innerText();
  assert(sheet2.includes("Ballast (suggested)") && sheet2.includes(`${bal.mass_g} g`) && /BAL-CG-001/.test(sheet2) && /Suggestion only/.test(sheet2), sheet2);
  await shot(page, "dark_1500_04_preview_ballast");
  const v3 = await makeCopy(page, v2);
  const b3 = await page.getByTestId("fix-banner-line").innerText();
  assert.match(b3, /^Corrected copy of v2: \d problems? fixed, \d+ left$/, b3);
  result.banner_v3 = b3;
  const d3 = await api(page, `/api/designs/${v3}`);
  assert.deepEqual(d3.options.point_masses, [bal], "the exact suggested ballast is in v3");
  await shot(page, "dark_1500_05_copy_v3_banner");

  // 3. Fix all on v1 (v1 itself is unchanged)
  await page.goto(new URL(`/designs/${v1}`, base).href);
  await waitResult(page);
  assert.deepEqual((await api(page, `/api/designs/${v1}`)).options, d1.options, "v1 unchanged");
  await page.getByTestId("fix-all").click();
  await page.getByTestId("fix-sheet").waitFor();
  assert.equal(await page.getByTestId("fix-preview").count(), fx1.fix_all.fix_ids.length);
  await shot(page, "dark_1500_06_preview_fix_all");
  const v4 = await makeCopy(page, v1);
  const b4 = await page.getByTestId("fix-banner-line").innerText();
  assert.match(b4, new RegExp(`^Corrected copy of v1: ${fx1.fix_all.fix_ids.length} problems fixed, \\d+ left$`), b4);
  result.banner_v4 = b4;
  await shot(page, "dark_1500_07_fix_all_banner");

  // the full design page has the same buttons
  await page.goto(new URL(`/designs/${v1}?full=1&tab=validation`, base).href);
  await page.locator('.finding [data-testid="fix-it"]').first().waitFor({ timeout: 60000 });
  assert(await page.locator('.finding [data-testid="fix-it"]').count() >= 2);
  await shot(page, "dark_1500_08_full_page_findings");
  await ctx.close();

  // ---------------------------------------------------------------- phone width and the light theme
  for (const [theme, width, h] of [["dark", 390, 844], ["light", 1500, 900], ["light", 390, 844]]) {
    ({ ctx, page } = await ctxFor(theme, width, h));
    const T = `${theme}_${width}`;
    await page.goto(new URL(`/designs/${v1}`, base).href);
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
    await page.goto(new URL(`/designs/${v4}`, base).href);
    await waitResult(page);
    await page.getByTestId("fix-banner").waitFor();
    await page.getByTestId("fix-banner").scrollIntoViewIfNeeded();
    await noHScroll(page, T + " banner");
    await shot(page, `${T}_03_fix_all_banner`);
    await ctx.close();
  }
  await browser.close();
  result.designs = { v1, v2, v3, v4 };
  result.errors = errors;
  fs.writeFileSync(path.join(out, "fixit_result.json"), JSON.stringify(result, null, 2));
  assert.deepEqual(errors, [], "browser console clean");
  console.log("FIXIT E2E OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
