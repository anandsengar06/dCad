// Simple mode workspace end-to-end, in real dark and light themes. Usage: node e2e/simple.cjs <baseUrl> <samplesDir> <outDir>
// Run it against a FRESH server (empty state dir). It drives the production person's path with a clean single part:
//   Drop -> "Looks right, make it" -> Download   (3 clicks), and checks on the way that the 3D view stays on screen, that the parts panel has
//   real thumbnails, that clicking a part row highlights it in 3D, that issues are grouped in plain words with their rule ids kept, that a changed
//   unit scale asks a second time, the 3-link nav, the Advanced switch round trip, a failing file, keyboard, phone width, the WebGL context
//   count and that the browser console stayed clean.
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

// Counts pixels close to a colour in the 3D canvas (the canvas keeps its drawing buffer). Used to prove that a selection / marker is drawn.
const COUNT = `(rgb) => { const cv = document.querySelector('[data-testid="ws-stage"] canvas'); if (!cv) return -1;
  const c = document.createElement('canvas'); c.width = cv.width; c.height = cv.height; const x = c.getContext('2d'); x.drawImage(cv, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height).data; let n = 0;
  for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - rgb[0]) < 40 && Math.abs(d[i + 1] - rgb[1]) < 40 && Math.abs(d[i + 2] - rgb[2]) < 40 && d[i + 3] > 200) n++;
  return n; }`;

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const shot = (page, name) => page.screenshot({ path: path.join(out, name + ".png"), fullPage: true });
  const result = {};

  for (const theme of (process.env.THEMES || "dark,light").split(",")) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);   // real app theme (emulateMedia alone does not switch it)
    await ctx.addInitScript(() => {                                                                       // count the WebGL contexts the page creates
      window.__gl = 0; window.__ctxs = []; const orig = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (t, ...a) { const c = orig.call(this, t, ...a); if (/webgl/.test(t) && c && !window.__ctxs.includes(c)) { window.__gl++; window.__ctxs.push(c); } return c; };
      window.__live = () => window.__ctxs.filter((c) => !c.isContextLost()).length;
    });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme}] ${e}`));
    page.on("console", (m) => { if (m.type() === "error") errors.push(`[${theme}] ${m.text()}`); });
    const T = (n) => `${theme}_${n}`;
    const glbReq = []; page.on("request", (r) => { if (/\/api\/(designs|uploads)\/\d+\/glb/.test(r.url())) glbReq.push(r.url()); });
    
    let clicks = 0;
    const click = async (loc, what) => { clicks++; await loc.click({ timeout: 600000 }); result[theme + "_log"] = (result[theme + "_log"] || []).concat(what); };

    // ---- Home
    await page.goto(base);
    await page.getByTestId("simple-home").waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme, "real theme applied");
    assert.equal(await page.getByTestId("dropzone").count(), 1);
    assert((await page.getByText("Drop your CAD file").count()) >= 1);
    const navItems = await page.$$eval('[data-testid="simple-nav"] > a, [data-testid="simple-nav"] > .hdrmenu > button', (els) => els.map((e) => e.textContent.replace(/[▾]/g, "").trim().replace(/\d+$/, "").trim()));
    assert.deepEqual(navItems, ["Projects", "Batch board", "Library", "Help"], "simple nav is exactly four items (no Approvals page): " + navItems);
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "false");
    assert((await page.getByText("not a structural analysis", { exact: false }).count()) >= 1, "the warning bar is visible in simple mode");
    // first-run hint on the empty Home: 3 short steps, dismissible and remembered; the demo is a small secondary button
    await page.locator('[data-testid="no-projects"], [data-testid="recent-card"]').first().waitFor();
    const firstRun = (await page.getByTestId("recent-card").count()) === 0;        // the light pass runs on the projects the dark pass made
    if (firstRun) {
    await page.getByTestId("first-hint").waitFor();
    assert.match(await page.getByTestId("first-hint").innerText(), /Drop your STEP file[\s\S]*Looks right[\s\S]*Download the production pack/);
    assert(await page.getByTestId("demo-small").isVisible(), "the demo is offered, small and secondary");
    } else assert.equal(await page.getByTestId("first-hint").count(), 0, "no first-run hint once projects exist");
    await shot(page, T("01_home_empty"));
    if (firstRun) {
    await page.getByTestId("hint-close").click();
    assert.equal(await page.getByTestId("first-hint").count(), 0, "hint dismissed");
    await page.reload(); await page.getByTestId("simple-home").waitFor(); await page.waitForTimeout(700);
    assert.equal(await page.getByTestId("first-hint").count(), 0, "dismissed hint stays dismissed after a reload");

    }

    // ---- 1 Drop (a file chosen through the drop zone input = the drop)
    const t0 = Date.now();
    clicks++;
    await page.getByTestId("file-input").setInputFiles(path.join(samples, "cad", "wing_rough_in_metres.step"));
    await page.getByTestId("simple-confirm").waitFor({ timeout: 120000 });
    const stage = page.getByTestId("ws-stage");
    await stage.locator("canvas").waitFor({ timeout: 60000 });
    assert.equal(await page.getByTestId("workspace").getAttribute("data-stage"), "confirm");
    assert.equal(await page.getByTestId("part-row").count(), 1, "the one uploaded part is listed");
    await page.locator('[data-testid="part-row"] .pt[data-state="ok"]').waitFor({ timeout: 60000 });   // a real thumbnail, not a placeholder
    await page.waitForTimeout(2500);
    assert((await page.getByTestId("det-units").innerText()).includes("metres"), "units shown in plain words");
    assert((await page.getByTestId("det-class").innerText()).toLowerCase().includes("wing"));
    assert((await page.getByTestId("tech-name").innerText()).includes("for 1,000/month"), "one-line technique: " + await page.getByTestId("tech-name").innerText());
    assert((await page.getByTestId("rule-note").innerText()).toLowerCase().includes("not a structural analysis"), "warning in the status bar");
    assert((await page.getByTestId("bar-rules").textContent()).includes("Rule set"), "rule set chip in the status bar");
    assert((await page.getByText("not a structural analysis", { exact: false }).count()) >= 1);
    await shot(page, T("02_confirm"));

    // ---- a changed unit scale needs a second, plain confirmation (nothing is started before it)
    await page.getByTestId("change-link").click();
    await page.getByLabel("Unit scale").fill("1");
    await page.getByTestId("looks-right").click();
    await page.getByTestId("scale-ask").waitFor();
    assert.match(await page.getByTestId("scale-ask").innerText(), /You changed the units to millimetres \(x 1 to millimetres\)\. Is that right\?/);
    assert.equal(await page.getByTestId("workspace").getAttribute("data-stage"), "confirm", "nothing started before the second confirmation");
    await shot(page, T("02b_scale_ask"));
    await page.getByTestId("scale-no").click();
    await page.getByLabel("Unit scale").fill("1000");
    await page.getByTestId("change-link").click();
    assert.equal(await page.getByTestId("scale-ask").count(), 0);

    // ---- 2 Looks right, make it  (confirms and starts the recommended technique)
    await click(page.getByTestId("looks-right"), "Looks right, make it");
    await page.getByTestId("simple-making").waitFor({ timeout: 120000 }).catch(() => {});
    assert((await stage.locator("canvas").count()) === 1, "the 3D view stays on screen while it is made");
    await shot(page, T("03_making"));
    await page.getByTestId("simple-result").waitFor({ timeout: 600000 });
    assert.equal(await page.getByTestId("workspace").getAttribute("data-stage"), "result");
    assert.match(page.url(), /\/designs\/\d+$/, "address follows the state: " + page.url());
    result[theme + "_designUrl"] = page.url();
    const word = (await page.getByTestId("verdict-word").textContent()).trim();
    assert(["Ready", "Needs attention"].includes(word), "verdict is plain: " + word);
    assert((await page.getByTestId("rule-note").innerText()).toLowerCase().includes("not an airworthiness"));
    assert((await page.getByTestId("release-line").innerText()).length > 10, "release state in one line");
    await page.getByTestId("download-pack").waitFor();

    // parts panel with real thumbnails; a failed part has a red marker
    const rowsN = await page.getByTestId("part-row").count();
    assert(rowsN >= 3, "the designed parts are listed: " + rowsN);
    await page.waitForFunction(() => document.querySelectorAll('[data-testid="part-row"] .pt[data-state="ok"]').length >= 2, null, { timeout: 90000 });
    const marks = await page.$$eval('[data-testid="part-row"]', (rs) => rs.map((r) => r.getAttribute("data-level")));
    assert(marks.every((m) => ["FAIL", "WARN", "OK"].includes(m)), "every part has a marker: " + marks);
    assert(marks.includes("FAIL"), "a failed part is marked");
    for (const r of await page.getByTestId("part-row").all()) assert((await r.innerText()).length > 4, "row has name / kind / mass text");

    // issues: grouped, plain headline + fix, rule ids in the small line, no rule id in the headline
    assert.equal(await page.getByTestId("issue-group").count(), 3, "only the first three problems are shown, the rest are behind Show all");
    await page.getByRole("button", { name: /^Show all \d+/ }).click();
    const groups = await page.getByTestId("issue-group").count();
    assert(groups >= 3, "issues grouped: " + groups);
    {   // the balance (CG) checks the release gate blocks on are listed too, so this screen never says "ready" while the release panel blocks on BAL-CG-001
      const did = page.url().split("/").pop();
      const dj = await (await page.context().request.get(new URL("/api/designs/" + did, page.url()).href)).json();
      const balFail = dj.balance_check.counts.FAIL;
      const rules = await page.$$eval('[data-testid="issue-rule"]', (e) => e.map((x) => x.textContent));
      if (balFail) {
        assert(rules.some((r) => r.includes("BAL-CG-001")), "a balance FAIL is listed with its rule id: " + rules.join(" | "));
        assert((await page.$$eval('[data-testid="issue-headline"]', (e) => e.map((x) => x.textContent))).some((h) => /centre of gravity is at [\d.]+% of the wing's mean chord; the allowed range is [\d.]+% to [\d.]+%/.test(h)), "plain CG sentence");
        assert.equal(await page.getByTestId("verdict-word").textContent(), "Needs attention");
      }
      console.log("balance FAIL count", balFail, "(listed in the Simple issues:", rules.some((r) => r.includes("BAL-CG-001")) + ")");
    }
    const heads = await page.$$eval('[data-testid="issue-headline"]', (e) => e.map((x) => x.textContent));
    assert(heads.some((h) => /is too thin: [\d.]+ mm, needs at least [\d.]+ mm\./.test(h)), "plain wall sentence: " + heads.join(" | "));
    for (const h of heads) assert(!/[A-Z]{2,4}-[A-Z]{2,5}-\d+/.test(h), "no rule id in a headline: " + h);
    const wall = page.locator('[data-testid="issue-group"][data-level="FAIL"]').first();
    assert.match(await wall.locator('[data-testid="issue-fix"]').innerText(), /What to do: .*(Thicken|thicken)/);
    const merged = await page.$$eval('[data-testid="issue-group"]', (g) => g.filter((x) => Number(x.getAttribute("data-count")) >= 2).length);
    assert(merged >= 3, "near-duplicate checks are merged into one line: " + merged);
    assert.equal(await wall.locator('[data-testid="issue-rule"]').isVisible(), false, "rule ids are under Details, not in the main line");
    assert(!/[A-Z]{2,4}-[A-Z]{2,5}-\d+/.test(await wall.locator(".ws-ibtn").innerText()), "no rule id in the visible issue text");
    await wall.locator(".ws-idetail summary").click();
    assert.match(await wall.locator('[data-testid="issue-rule"]').innerText(), /MLD-FOAM-001 v\d+ · DFM-PRC-EPP v\d+ · 2 checks merged/, "both rule ids kept in the small line");
    const nIssueRows = await page.getByTestId("issue-group").count();
    result[theme + "_issueGroups"] = nIssueRows;
    await shot(page, T("04_result"));

    // problem colours only while something is selected (or "Show problems" is on): material colours show otherwise
    assert.equal(await page.getByTestId("legend").count(), 0, "no red/amber/green tint and no legend before anything is selected");
    await page.getByTestId("problems-toggle").click(); await page.getByTestId("legend").waitFor(); await shot(page, T("04b_show_problems"));
    await page.getByTestId("problems-toggle").click(); assert.equal(await page.getByTestId("legend").count(), 0, "Show problems toggles off again");

    // clicking a part row highlights it (gold) in 3D
    const gold = [245, 184, 46];
    const before = await page.evaluate(`(${COUNT})(${JSON.stringify(gold)})`);
    const row = page.locator('[data-testid="part-row"]', { hasText: /Lower foam shell/ }).first();
    await row.locator(".ws-pick").click();
    assert.equal(await row.getAttribute("data-selected"), "1", "row selected");
    await page.waitForTimeout(600);
    const after = await page.evaluate(`(${COUNT})(${JSON.stringify(gold)})`);
    assert(after > before + 60, `gold highlight drawn in 3D (${before} -> ${after})`);
    await page.getByTestId("legend").waitFor();           // selected: the problem colours (and their key) are on
    await shot(page, T("05_selected"));

    // an issue with a measured spot: highlights the part and draws the marker
    const spotIssue = page.locator('[data-testid="issue-group"]', { hasText: /measured at/ }).first();
    const red = [255, 45, 85];
    const r0 = await page.evaluate(`(${COUNT})(${JSON.stringify(red)})`);
    await spotIssue.locator(".ws-ibtn").click();
    await page.waitForTimeout(700);
    const r1 = await page.evaluate(`(${COUNT})(${JSON.stringify(red)})`);
    assert(r1 > r0, `measured spot marker drawn (${r0} -> ${r1})`);
    const pn = await spotIssue.getAttribute("data-part");
    assert.equal(await page.locator(`[data-testid="part-row"][data-part="${pn}"]`).getAttribute("data-selected"), "1", "issue selects its part");
    await shot(page, T("06_issue_spot"));

    // hide a part with the eye (display only), then show it again
    await row.getByRole("button", { name: /Hide .* in view/ }).click();
    assert((await row.getAttribute("class")).includes("off"));
    await row.getByRole("button", { name: /Show .* in view/ }).click();

    // Tools toggle: existing explode / move / orientation tools
    await page.getByTestId("tools-toggle").click();
    await page.getByText("Move part").waitFor();
    await page.getByTestId("tools-toggle").click();

    // ---- WebGL: one 3D view + one shared offscreen renderer for all thumbnails (not one canvas per row)
    const gl = await page.evaluate(() => ({ created: window.__gl, live: window.__live() }));
    assert(gl.live <= 2, "live WebGL contexts stay low (one 3D view + one shared preview renderer): " + JSON.stringify(gl));
    result[theme + "_webglContexts"] = gl;

    // ---- 3 Download
    await page.getByText(/^Ready: .*\.zip/).waitFor({ timeout: 600000 });
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 60000 }), click(page.getByTestId("download-pack"), "Download")]);
    assert(/\.zip$/.test(dl.suggestedFilename()), dl.suggestedFilename());
    const zipPath = path.join(out, T("pack.zip")); await dl.saveAs(zipPath);
    assert(fs.statSync(zipPath).size > 10000, "pack has content");
    assert.equal(fs.readFileSync(zipPath).subarray(0, 2).toString(), "PK", "a zip file");
    assert.equal(clicks, 3, "drop -> looks right, make it -> download is exactly 3 clicks, got " + clicks);
    result[theme + "_clicks"] = clicks; result[theme + "_secondsDropToPack"] = Math.round((Date.now() - t0) / 1000); result[theme + "_pack"] = dl.suggestedFilename();

    // release panel reachable, More opens the full page without losing anything
    await page.getByTestId("release-toggle").click();
    await page.getByLabel("Release panel").waitFor();
    await page.getByTestId("release-toggle").click();
    await page.getByTestId("more").locator("summary").click();
    await page.getByTestId("more-full").click();
    await page.getByRole("tab", { name: "Validation" }).waitFor();
    assert((await page.getByRole("tab").count()) >= 15, "full design page keeps all its tabs");
    await page.getByTestId("back-simple").click();
    await page.getByTestId("simple-result").waitFor();
    await page.locator('[data-testid="issue-group"] .ws-idetail summary').first().click(); await page.locator('[data-testid="issue-group"] .ws-idet').first().click();       // "Details" lands on the matching advanced tab
    await page.locator(".tabs button.on").waitFor(); await page.goBack(); await page.getByTestId("simple-result").waitFor();

    // ---- 1920 wide and a deep link to the same design
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.goto(result[theme + "_designUrl"]);
    await page.getByTestId("simple-result").waitFor({ timeout: 60000 });
    await page.locator('[data-testid="part-row"] .pt[data-state="ok"]').first().waitFor({ timeout: 90000 });
    await page.waitForTimeout(1500);
    await shot(page, T("07_result_1920"));
    await page.setViewportSize({ width: 1440, height: 900 });

    // ---- Library menu + tools menu
    await page.goto(base);
    await page.getByTestId("simple-home").waitFor();
    await page.getByTestId("nav-library").click();
    for (const n of ["Materials", "Techniques", "Sourcing", "Rules"]) assert(await page.getByRole("link", { name: n, exact: true }).first().isVisible(), n);
    await page.keyboard.press("Escape");
    await page.getByTestId("nav-tools").click();
    for (const n of ["Bay", "Fit-check", "Checks", "Changes", "Audit", "Trash", "Demo project"]) assert(await page.getByRole("link", { name: n, exact: true }).first().isVisible(), n);
    await page.keyboard.press("Escape");

    // ---- Home gallery: card with a part picture, status chip and date. Once a design exists the card shows the generated design.
    assert((await page.getByTestId("recent-card").count()) >= 1);
    assert.match(await page.getByTestId("status-chip").first().textContent(), /Ready|Needs attention|Needs your OK|Making|Released/);
    await page.locator('[data-testid="card-thumb"] .pt[data-state="ok"]').first().waitFor({ timeout: 90000 });
    assert.match(await page.getByTestId("card-date").first().textContent(), /\d{4}/, "card shows a date");
    assert(glbReq.some((u) => /\/api\/designs\/\d+\/glb\?card=/.test(u)), "the home card picture comes from the generated design: " + glbReq.join(" "));
    for (const th of await page.locator('[data-testid="card-thumb"] .pt').all()) assert((await th.locator("img, svg").count()) >= 1, "a thumbnail is never blank");
    await page.waitForTimeout(600);
    await shot(page, T("08_home_with_project"));

    // ---- a failing file: plain message + CODE + a fix button
    await page.getByTestId("file-input").setInputFiles(path.join(samples, "cad", "bad_garbage.step"));
    const box = page.getByTestId("plain-error");
    await box.waitFor({ timeout: 120000 });
    const txt = await box.textContent();
    assert(/NOT_STEP/.test(txt), "CODE shown: " + txt);
    assert(/not a STEP file/i.test(txt), "plain lead sentence");
    assert(/How to fix it/.test(txt), "hint shown");
    assert(await box.getByRole("button", { name: "Choose another file" }).isVisible(), "fix button");
    await shot(page, T("09_error"));

    // ---- Advanced switch round trip, persisted across reload
    await page.getByTestId("adv-switch").click();
    await page.getByRole("link", { name: "Demo project" }).first().waitFor();
    const advNav = await page.$$eval("header .nav a", (as) => as.map((a) => a.textContent.trim()));
    assert(advNav.length >= 13, "advanced nav is the full set: " + advNav.length);
    await page.reload();
    await page.getByRole("link", { name: "Demo project" }).first().waitFor();
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "true", "advanced persists across reload");
    await page.goto(result[theme + "_designUrl"]);                                // Advanced mode shows the full design page for the same address
    await page.getByRole("tab", { name: "Validation" }).waitFor();
    await page.goto(base);
    await page.getByTestId("adv-switch").click();
    await page.getByTestId("simple-home").waitFor();
    await page.reload();
    await page.getByTestId("simple-home").waitFor();
    assert.equal(await page.getByTestId("adv-switch").getAttribute("aria-checked"), "false", "simple persists across reload");
    await page.goto(base + "/?advanced=1"); await page.getByRole("link", { name: "Demo project" }).first().waitFor();
    await page.goto(base + "/?simple=1"); await page.getByTestId("simple-home").waitFor();

    // ---- keyboard: tab reaches the drop zone, Enter opens the chooser; the parts panel is reachable with Tab and Enter selects
    await page.goto(base); await page.getByTestId("simple-home").waitFor();
    let reached = false;
    for (let i = 0; i < 25 && !reached; i++) { await page.keyboard.press("Tab"); reached = await page.evaluate(() => document.activeElement && document.activeElement.getAttribute("data-testid") === "dropzone"); }
    assert(reached, "drop zone reachable with Tab");
    await page.evaluate(() => { window.__inputClicked = false; document.addEventListener("click", (e) => { if (e.target.tagName === "INPUT" && e.target.type === "file") window.__inputClicked = true; }, true); });
    await page.keyboard.press("Enter");
    assert(await page.evaluate(() => window.__inputClicked), "Enter on the drop zone opens the file chooser");
    await page.goto(result[theme + "_designUrl"]); await page.getByTestId("simple-result").waitFor({ timeout: 60000 });
    let pick = false;
    for (let i = 0; i < 60 && !pick; i++) { await page.keyboard.press("Tab"); pick = await page.evaluate(() => document.activeElement && document.activeElement.classList.contains("ws-pick")); }
    assert(pick, "a part row is reachable with Tab");
    await page.keyboard.press("Enter");
    assert.equal(await page.locator('[data-testid="part-row"][data-selected="1"]').count(), 1, "Enter selects the focused part");
    await shot(page, T("10_focus"));

    // ---- phone width: workspace stacks (viewport, action card, parts), 16px gutter, no horizontal scroll
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(result[theme + "_designUrl"]); await page.getByTestId("simple-result").waitFor({ timeout: 60000 });
    await page.locator('[data-testid="part-row"] .pt[data-state="ok"]').first().waitFor({ timeout: 90000 });
    const m = await page.evaluate(() => {
      const top = (s) => document.querySelector(s).getBoundingClientRect().top + scrollY;
      return { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, pad: getComputedStyle(document.querySelector(".ws-right")).paddingLeft, padL: getComputedStyle(document.querySelector(".ws-left")).paddingLeft,
        stage: top(".ws-stage"), right: top(".ws-right"), left: top(".ws-left"), canvasH: document.querySelector(".ws-stage canvas").getBoundingClientRect().height };
    });
    assert(m.sw <= m.cw, `no horizontal scroll on phone (${m.sw} > ${m.cw})`);
    assert.equal(m.pad, "16px", "16px gutter (action card)"); assert.equal(m.padL, "16px", "16px gutter (parts)");
    assert(m.stage < m.right && m.right < m.left, `phone order viewport, action, parts: ${JSON.stringify(m)}`);
    assert(m.canvasH > 250, "the 3D view is still big on a phone: " + m.canvasH);
    await page.locator('[data-testid="part-row"] .ws-pick').first().click(); await page.getByTestId("legend").waitFor();
    const lg = await page.evaluate(() => { const l = document.querySelector('[data-testid="legend"]').getBoundingClientRect(), c = document.querySelector(".ws-stage canvas").getBoundingClientRect(); return { right: l.right, canvasRight: c.right, bottom: l.bottom, canvasBottom: c.bottom }; });
    assert(lg.right <= lg.canvasRight - 120, "phone: the colour key stays clear of the axis gizmo " + JSON.stringify(lg));
    await shot(page, T("11_phone_result"));
    await page.goto(base); await page.getByTestId("simple-home").waitFor();
    const h = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, pad: getComputedStyle(document.querySelector("main")).paddingLeft }));
    assert(h.sw <= h.cw, "no horizontal scroll on the phone home page"); assert.equal(h.pad, "16px");
    await shot(page, T("12_phone_home"));
    await ctx.close();
  }
  console.log(JSON.stringify(result, null, 1));
  assert.equal(errors.length, 0, "console errors:\n" + errors.join("\n"));
  await browser.close();
  console.log("simple e2e OK");
})().catch((e) => { console.error(e); process.exit(1); });
