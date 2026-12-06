// Simple mode end-to-end, in real dark and light themes. Usage: node e2e/simple.cjs <baseUrl> <samplesDir> <outDir>
// Run it against a FRESH server (empty state dir). It drives the production person's path with a clean single part:
//   Drop -> Looks right -> Make -> Download   (4 clicks), then checks the 4-link nav, the Advanced switch round trip (persists across a
//   reload), the not-structural-analysis warning, a failing file (plain message + CODE + fix button), the keyboard path, phone width and
//   that the browser console stayed clean.
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const shot = (page, name) => page.screenshot({ path: path.join(out, name + ".png"), fullPage: true });
  const result = {};

  for (const theme of ["dark", "light"]) {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, acceptDownloads: true });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);   // real app theme (emulateMedia alone does not switch it)
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme}] ${e}`));
    page.on("console", (m) => { if (m.type() === "error") errors.push(`[${theme}] ${m.text()}`); });
    const T = (n) => `${theme}_${n}`;
    let clicks = 0;
    const click = async (loc, what) => { clicks++; await loc.click({ timeout: 600000 }); result[theme + "_log"] = (result[theme + "_log"] || []).concat(what); };

    // ---- Home
    await page.goto(base);
    await page.getByTestId("simple-home").waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme, "real theme applied");
    assert.equal(await page.getByTestId("dropzone").count(), 1);
    assert((await page.getByText("Drop your CAD file").count()) >= 1);
    // the 4-link nav (Library is a menu button, not a page link)
    const navItems = await page.$$eval('[data-testid="simple-nav"] > a, [data-testid="simple-nav"] > .hdrmenu > button', (els) => els.map((e) => e.textContent.replace(/[▾]/g, "").trim().replace(/\d+$/, "").trim()));
    assert.deepEqual(navItems, ["Projects", "Library", "Approvals", "Help"], "simple nav is exactly four items: " + navItems);
    // header controls
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "false");
    assert((await page.getByText("not a structural analysis", { exact: false }).count()) >= 1, "the warning bar is visible in simple mode");
    await shot(page, T("01_home_empty"));

    // ---- 1 Drop (a file chosen through the drop zone input = the drop)
    const t0 = Date.now();
    clicks++;                                                    // click 1: drop the file
    await page.getByTestId("file-input").setInputFiles(path.join(samples, "cad", "wing_rough_in_metres.step"));
    await page.getByTestId("simple-confirm").waitFor({ timeout: 120000 });
    await page.getByTestId("confirm-preview").waitFor();
    await page.waitForTimeout(2500);
    assert((await page.getByTestId("det-units").innerText()).includes("metres"), "units shown in plain words");
    assert((await page.getByTestId("det-class").innerText()).toLowerCase().includes("wing"));
    assert((await page.getByText("not a structural analysis", { exact: false }).count()) >= 1);
    await shot(page, T("02_confirm"));
    // ---- 2 Looks right
    await click(page.getByTestId("looks-right"), "Looks right");
    await page.getByTestId("simple-make").waitFor();
    await page.getByTestId("tech-name").waitFor({ timeout: 60000 });
    await page.getByTestId("why-link").click();                  // small links are not part of the 4 clicks (they are optional)
    await page.getByTestId("why-panel").waitFor();
    await shot(page, T("03_make_why"));
    await page.getByTestId("why-link").click();
    await shot(page, T("04_make"));
    // ---- 3 Make
    await click(page.getByTestId("make-btn"), "Make");
    await page.getByTestId("simple-making").waitFor({ timeout: 30000 }).catch(() => {});
    await shot(page, T("05_making"));
    await page.getByTestId("simple-result").waitFor({ timeout: 600000 });
    const word = (await page.getByTestId("verdict-word").textContent()).trim();
    assert(["Ready", "Needs attention"].includes(word), "verdict is plain: " + word);
    assert((await page.getByTestId("rule-note").innerText()).toLowerCase().includes("not a structural analysis"));
    assert((await page.getByTestId("rule-note").innerText()).toLowerCase().includes("not an airworthiness"));
    const nIssues = await page.getByTestId("issue").count();
    for (let i = 0; i < Math.min(nIssues, 3); i++) assert((await page.getByTestId("issue-rule").nth(i).innerText()).length > 3, "issue shows its check / rule id");
    assert((await page.getByTestId("release-line").innerText()).length > 10, "release state in one line");
    await page.getByTestId("download-pack").waitFor();
    // wait until the pack is prepared (the click itself also works while it is preparing; here we want to show the finished state)
    await page.getByText(/^Ready: .*\.zip/).waitFor({ timeout: 600000 });
    await shot(page, T("06_result"));
    // ---- 4 Download
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 60000 }), click(page.getByTestId("download-pack"), "Download")]);
    assert(/\.zip$/.test(dl.suggestedFilename()), dl.suggestedFilename());
    const zipPath = path.join(out, T("pack.zip")); await dl.saveAs(zipPath);
    assert(fs.statSync(zipPath).size > 10000, "pack has content");
    assert.equal(clicks, 4, "drop -> looks right -> make -> download is exactly 4 clicks, got " + clicks);
    result[theme + "_clicks"] = clicks; result[theme + "_secondsDropToPack"] = Math.round((Date.now() - t0) / 1000); result[theme + "_pack"] = dl.suggestedFilename();

    // release panel reachable, More opens the full page without losing anything
    await page.getByTestId("release-toggle").click();
    await page.getByLabel("Release panel").waitFor();
    await page.getByTestId("release-toggle").click();
    await page.getByTestId("more").locator("summary").click();
    await page.getByTestId("more-full").click();
    await page.getByRole("tab", { name: "Validation" }).waitFor();
    assert((await page.getByRole("tab").count()) >= 15, "full design page keeps all its tabs");
    await shot(page, T("07_full_page"));
    await page.getByTestId("back-simple").click();
    await page.getByTestId("simple-result").waitFor();
    // an issue's "Open details" lands on the matching advanced tab
    if (nIssues > 0) { await page.getByTestId("issue-open").first().click(); await page.locator(".tabs button.on").waitFor(); await page.goBack(); await page.getByTestId("simple-result").waitFor(); }

    // ---- Library menu + tools menu
    await page.goto(base);
    await page.getByTestId("simple-home").waitFor();
    await page.getByTestId("nav-library").click();
    for (const n of ["Materials", "Techniques", "Sourcing", "Rules"]) assert(await page.getByRole("link", { name: n, exact: true }).first().isVisible(), n);
    await shot(page, T("08_library_menu"));
    await page.keyboard.press("Escape");
    await page.getByTestId("nav-tools").click();
    for (const n of ["Bay", "Fit-check", "Checks", "Changes", "Audit", "Trash", "Demo project"]) assert(await page.getByRole("link", { name: n, exact: true }).first().isVisible(), n);
    await page.keyboard.press("Escape");
    // recent project card
    assert((await page.getByTestId("recent-card").count()) >= 1);
    assert.match(await page.getByTestId("status-chip").first().textContent(), /Ready|Needs attention|Needs your OK|Making|Released/);
    await shot(page, T("09_home_with_project"));

    // ---- a failing file: plain message + CODE + a fix button
    await page.getByTestId("file-input").setInputFiles(path.join(samples, "cad", "bad_garbage.step"));
    const box = page.getByTestId("plain-error");
    await box.waitFor({ timeout: 120000 });
    const txt = await box.textContent();
    assert(/NOT_STEP/.test(txt), "CODE shown: " + txt);
    assert(/not a STEP file/i.test(txt), "plain lead sentence");
    assert(/How to fix it/.test(txt), "hint shown");
    assert(await box.getByRole("button", { name: "Choose another file" }).isVisible(), "fix button");
    await shot(page, T("10_error"));

    // ---- Advanced switch round trip, persisted across reload
    await page.getByTestId("adv-switch").click();
    await page.getByRole("link", { name: "Demo project" }).first().waitFor();
    const advNav = await page.$$eval("header .nav a", (as) => as.map((a) => a.textContent.trim()));
    assert(advNav.length >= 13, "advanced nav is the full set: " + advNav.length);
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "true");
    await shot(page, T("11_advanced_home"));
    await page.reload();
    await page.getByRole("link", { name: "Demo project" }).first().waitFor();
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "true", "advanced persists across reload");
    await page.getByTestId("adv-switch").click();
    await page.getByTestId("simple-home").waitFor();
    await page.reload();
    await page.getByTestId("simple-home").waitFor();
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "false", "simple persists across reload");
    await page.goto(base + "/?advanced=1"); await page.getByRole("link", { name: "Demo project" }).first().waitFor();   // URL params force a mode
    await page.goto(base + "/?simple=1"); await page.getByTestId("simple-home").waitFor();
    // deep links work in both modes
    const designUrl = result[theme + "_designUrl"] || null;

    // ---- keyboard: tab reaches the drop zone, it has a visible label; Enter opens the chooser
    await page.goto(base); await page.getByTestId("simple-home").waitFor();
    let reached = false;
    for (let i = 0; i < 25 && !reached; i++) { await page.keyboard.press("Tab"); reached = await page.evaluate(() => document.activeElement && document.activeElement.getAttribute("data-testid") === "dropzone"); }
    assert(reached, "drop zone reachable with Tab");
    await page.evaluate(() => { window.__inputClicked = false; document.addEventListener("click", (e) => { if (e.target.tagName === "INPUT" && e.target.type === "file") window.__inputClicked = true; }, true); });
    await page.keyboard.press("Enter");          // Enter on the focused drop zone opens the file chooser (the click on the file input)
    assert(await page.evaluate(() => window.__inputClicked), "Enter on the drop zone opens the file chooser");
    await shot(page, T("12_focus"));

    // ---- phone width: 16px gutter, no horizontal scroll
    await page.setViewportSize({ width: 390, height: 800 });
    await page.goto(base); await page.getByTestId("simple-home").waitFor();
    const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, pad: getComputedStyle(document.querySelector("main")).paddingLeft }));
    assert(m.sw <= m.cw, `no horizontal scroll on phone (${m.sw} > ${m.cw})`);
    assert.equal(m.pad, "16px", "16px gutter");
    await shot(page, T("13_phone_home"));
    await page.getByRole("button", { name: "Menu" }).click();
    await shot(page, T("14_phone_menu"));
    await ctx.close();
  }
  console.log(JSON.stringify(result, null, 1));
  assert.equal(errors.length, 0, "console errors:\n" + errors.join("\n"));
  await browser.close();
  console.log("simple e2e OK");
})().catch((e) => { console.error(e); process.exit(1); });
