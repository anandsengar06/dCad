// Monthly quantity drives the process (docs/MONTHLY_QUANTITY.md), end to end in real dark and light themes.
// Usage: node e2e/monthly_quantity.cjs <baseUrl> <samplesDir> <outDir> [fixtureOut]
// Run it against a FRESH server (empty state dir, auth off). Per theme it: drops a clean wing in Simple mode and checks that with the
// quantity NOT set the technique line is exactly as before ("for 1,000/month"); types 1500 in "How many per month?" and checks the one
// sentence (QTY-BND-005, TEC-EPP-001) and the pre-selected EPP moulded; 50 (soft tooling, hot-wire foam) and 5 (printed); picks another way
// and checks the plain override line; makes it and checks on the server that the override was recorded with the name; opens the project
// card in Advanced mode (bands, per part, overrides); clears the quantity (not set again). Then an assembly: the grouped recommendation.
// Screens at 1500 px and 390 px. With [fixtureOut] the dark pass writes the real assembly project answer used by scripts/test-quantity.mjs.
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, samples, out, fixtureOut] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const result = {};
  const api = async (p, init) => { const r = await fetch(base + p, init); const t = await r.text(); if (!r.ok) throw new Error(`${p}: ${r.status} ${t}`); return JSON.parse(t); };
  const poll = async (fn, ok, ms = 240000) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (ok(v)) return v; if (Date.now() - t0 > ms) throw new Error("timeout " + JSON.stringify(v).slice(0, 300)); await new Promise((r) => setTimeout(r, 800)); } };

  for (const theme of (process.env.THEMES || "dark,light").split(",")) {
    const ctx = await browser.newContext({ viewport: { width: 1500, height: 950 }, acceptDownloads: true });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); if (!sessionStorage.getItem("__adv")) localStorage.removeItem("dronecad.advanced"); } catch (e) {} }, theme);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme}] ${e}`));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(`[${theme}] ${m.text()}`); });
    const T = (n) => `${theme}_${n}`;
    const shot = (name, full = true) => page.screenshot({ path: path.join(out, T(name) + ".png"), fullPage: full });
    const techName = () => page.getByTestId("tech-name").innerText();
    const setQty = async (n) => {
      const inp = page.getByTestId("qty-input");
      await inp.fill(String(n)); await inp.press("Enter");
      if (n === "") await page.getByTestId("qty-not-set").waitFor();
      else await page.waitForFunction((n) => { const e = document.querySelector('[data-testid="tech-name"]'); return e && e.textContent.includes(Number(n).toLocaleString() + "/month"); }, n, { timeout: 60000 });
    };

    // ---- a clean single wing through the Simple drop zone
    await page.goto(base);
    await page.getByTestId("simple-home").waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme, "real theme applied");
    await page.getByTestId("file-input").setInputFiles(path.join(samples, "cad", "wing_rough.step"));
    await page.getByTestId("simple-confirm").waitFor({ timeout: 120000 });
    await page.getByTestId("tech-name").waitFor({ timeout: 120000 });
    const uid = Number(/uploads\/(\d+)/.exec(page.url())[1]);
    const pid = (await api(`/api/uploads/${uid}`)).project_id;

    // not set: exactly as before
    assert(await page.getByTestId("qty-input").isVisible(), "the one input is there");
    assert.equal(await page.getByTestId("qty-input").inputValue(), "");
    await page.getByTestId("qty-not-set").waitFor();
    assert((await techName()).includes("for 1,000/month"), "not set: default volume as before: " + await techName());
    assert.equal(await page.getByTestId("qty-rec").count(), 0, "not set: no quantity sentence");
    assert.equal((await api(`/api/projects/${pid}/monthly-quantity`)).set, false);
    await shot("01_not_set");

    // 1500 a month: full volume, EPP moulded
    await setQty(1500);
    await page.getByTestId("qty-sentence").waitFor();
    let s = await page.getByTestId("qty-sentence").innerText();
    assert(/^Wings at about 1,500 a month: EPP moulded, because .*\(QTY-BND-005, TEC-EPP-001\)\.$/.test(s), "sentence: " + s);
    await page.waitForFunction(() => document.querySelector('[data-testid="tech-name"]').textContent.includes("EPP moulded"), null, { timeout: 60000 });
    assert((await page.getByTestId("qty-rec").innerText()).includes("PLACEHOLDER"), "placeholder note next to the sentence");
    const v1 = await api(`/api/projects/${pid}/monthly-quantity`);
    assert(v1.set && v1.quantity.units_per_month === 1500 && v1.quantity.set_by, "stored on the project with who");
    result[theme + "_1500"] = s;
    await shot("02_set_1500");
    await page.getByTestId("why-link").click();
    await page.getByTestId("qty-tooling").waitFor();
    assert(/epp foam moulding, .*DFM-PRC-EPP.*lasts about [\d,.]+ months at 1,500 a month/.test(await page.getByTestId("qty-tooling").innerText()), "tooling from rule values: " + await page.getByTestId("qty-tooling").innerText());
    await shot("03_why_tooling");
    await page.getByTestId("why-link").click();

    // 50 a month: soft tooling, hot-wire foam; 5 a month: printed
    await setQty(50);
    await page.waitForFunction(() => document.querySelector('[data-testid="qty-sentence"]')?.textContent.includes("QTY-BND-002"));
    s = await page.getByTestId("qty-sentence").innerText();
    assert(s.includes("Foam core, hot-wire cut") && s.includes("TEC-FHW-001"), s);
    await page.waitForFunction(() => document.querySelector('[data-testid="tech-name"]').textContent.includes("Foam core"));
    result[theme + "_50"] = s;
    await shot("04_set_50");
    await setQty(5);
    await page.waitForFunction(() => document.querySelector('[data-testid="qty-sentence"]')?.textContent.includes("QTY-BND-001"));
    await page.waitForFunction(() => document.querySelector('[data-testid="tech-name"]').textContent.includes("3D printed"));
    result[theme + "_5"] = await page.getByTestId("qty-sentence").innerText();
    // bad input: plain hint, nothing saved
    await page.getByTestId("qty-input").fill("lots");
    await page.getByText("Type a whole number, for example 500.").waitFor();
    await page.getByTestId("qty-input").fill("1500"); await page.getByTestId("qty-input").press("Enter");
    await page.waitForFunction(() => document.querySelector('[data-testid="tech-name"]').textContent.includes("EPP moulded"), null, { timeout: 60000 });

    // another way: the override line, then made -> recorded on the server with the name
    await page.getByTestId("change-tech-link").click();
    await page.getByTestId("change-tech-panel").waitFor();
    assert.equal(await page.getByLabel("Aircraft per month").count(), 0, "with a quantity there is only the one input");
    await page.locator('[data-testid="tq-3d_printed"] .tq-head').click();
    await page.getByTestId("qty-override").waitFor();
    const ov = await page.getByTestId("qty-override").innerText();
    assert(ov.startsWith("You chose 3D printed instead of EPP moulded") && ov.includes("QTY-BND-005") && ov.includes("recorded"), ov);
    await shot("05_override");
    await page.getByTestId("looks-right").click();
    await page.waitForURL(/\/designs\/\d+/, { timeout: 300000 });
    const vo = await poll(() => api(`/api/projects/${pid}/monthly-quantity`), (v) => v.overrides.length === 1);
    assert.equal(vo.overrides[0].chosen_technique_id, "3d_printed");
    assert.equal(vo.overrides[0].recommended_technique_id, "epp_moulded");
    assert(vo.overrides[0].by, "recorded with a name");
    result[theme + "_override"] = vo.overrides[0];

    // Advanced: the project card
    await page.evaluate(() => { sessionStorage.setItem("__adv", "1"); localStorage.setItem("dronecad.advanced", "1"); });
    await page.goto(`${base}/projects/${pid}?qty=1`);
    await page.getByTestId("qty-card").waitFor();
    await page.getByTestId("qty-bands").waitFor();
    assert.equal(await page.locator('[data-testid="qty-bands"] tbody tr').count(), 5);
    assert.equal(await page.locator('[data-testid="qty-bands"] tr[data-current="1"]').count(), 1, "the current band is marked");
    await page.getByTestId("qty-parts").waitFor();
    await page.getByTestId("qty-part-override").waitFor();
    assert((await page.getByTestId("qty-overrides").innerText()).includes("3d printed"), "override listed");
    assert((await page.getByTestId("qty-card").innerText()).includes("not a structural analysis"), "warning on the card");
    await page.getByTestId("qty-card").scrollIntoViewIfNeeded();
    await page.getByTestId("qty-card").screenshot({ path: path.join(out, T("06_advanced_card") + ".png") });
    // composite share (Advanced only)
    await page.getByTestId("qty-card-composite").fill("200");
    await page.getByTestId("qty-card-save").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="qty-parts"]')?.textContent.includes("QTY-CMP-001"));
    await page.getByTestId("qty-card").screenshot({ path: path.join(out, T("07_advanced_composite") + ".png") });
    await page.getByTestId("qty-card-composite").fill("0");
    await page.getByTestId("qty-card-save").click();
    await page.waitForFunction(() => !document.querySelector('[data-testid="qty-parts"]')?.textContent.includes("QTY-CMP-001"));
    // Advanced New design page: the project quantity is the volume
    await page.goto(`${base}/uploads/${uid}/design`);
    await page.getByTestId("dw-project-qty").waitFor();
    await page.getByTestId("qty-sentence").waitFor();
    await page.getByTestId("tq-preselected").waitFor();
    assert((await page.getByTestId("tq-preselected").innerText()).includes("EPP moulded"), await page.getByTestId("tq-preselected").innerText());
    await shot("08_advanced_new_design");
    await page.evaluate(() => { sessionStorage.removeItem("__adv"); localStorage.removeItem("dronecad.advanced"); });

    // ---- an assembly: one input, the processes grouped
    const ap = await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: `Mini UAV ${theme}` }) });
    const fd = new FormData(); fd.append("file", new Blob([fs.readFileSync(path.join(samples, "demo", "mini_uav_assembly.step"))]), "mini_uav_assembly.step");
    const aup = await api(`/api/projects/${ap.id}/uploads`, { method: "POST", body: fd });
    await poll(() => api(`/api/uploads/${aup.id}`), (u) => u.status === "AWAITING_CONFIRMATION");
    await api(`/api/uploads/${aup.id}/bodies`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirmed_by: "e2e", default_material_id: "epo_30" }) });
    await poll(() => api(`/api/uploads/${aup.id}`), (u) => u.status === "READY");
    await page.goto(`${base}/uploads/${aup.id}/design`);
    await page.getByTestId("qty-assembly").waitFor({ timeout: 120000 });
    await page.getByTestId("qty-input").fill("1500"); await page.getByTestId("qty-input").press("Enter");
    await page.getByTestId("qty-groups").waitFor({ timeout: 60000 });
    const groups = await page.getByTestId("qty-groups").innerText();
    assert(/Injection-moulded/.test(groups) && /QTY-BND-005/.test(groups) && /TEC-INJ-001/.test(groups), groups);
    result[theme + "_assembly_groups"] = groups;
    await shot("09_assembly_grouped");
    if (fixtureOut && theme === "dark") fs.writeFileSync(fixtureOut, JSON.stringify(await api(`/api/projects/${ap.id}/monthly-quantity`), null, 1) + "\n");

    // ---- phone width: no horizontal scroll, the input and the sentence on screen
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${base}/uploads/${aup.id}/design`);
    await page.getByTestId("qty-groups").waitFor({ timeout: 60000 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), "no horizontal scroll at 390 px (assembly)");
    await page.getByTestId("qty-assembly").scrollIntoViewIfNeeded();
    await shot("10_phone_assembly", false);
    const sp = await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: `Wing phone ${theme}` }) });
    const fd2 = new FormData(); fd2.append("file", new Blob([fs.readFileSync(path.join(samples, "cad", "htail_rough.step"))]), "htail_rough.step");
    const sup = await api(`/api/projects/${sp.id}/uploads`, { method: "POST", body: fd2 });
    await api(`/api/projects/${sp.id}/monthly-quantity`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ units_per_month: 60, updated_by: "e2e" }) });
    await poll(() => api(`/api/uploads/${sup.id}`), (u) => u.status === "AWAITING_CONFIRMATION");
    await page.goto(`${base}/uploads/${sup.id}/confirm`);
    await page.getByTestId("qty-sentence").waitFor({ timeout: 120000 });
    assert((await page.getByTestId("qty-sentence").innerText()).startsWith("Tail surfaces at about 60 a month: Foam core, hot-wire cut"), await page.getByTestId("qty-sentence").innerText());
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), "no horizontal scroll at 390 px (single part)");
    await page.getByTestId("qty-box").scrollIntoViewIfNeeded();
    await shot("11_phone_single", false);

    // clear: not set again, exactly as before
    await page.setViewportSize({ width: 1500, height: 950 });
    await page.goto(`${base}/uploads/${uid}/confirm`);
    await page.getByTestId("qty-input").waitFor({ timeout: 120000 });
    await page.getByTestId("tech-name").waitFor({ timeout: 120000 });
    await setQty("");
    await page.waitForFunction(() => document.querySelector('[data-testid="tech-name"]')?.textContent.includes("for 1,000/month"), null, { timeout: 60000 });
    assert.equal((await api(`/api/projects/${pid}/monthly-quantity`)).set, false);
    assert.equal(await page.getByTestId("qty-rec").count(), 0);
    await ctx.close();
  }
  await browser.close();
  result.errors = errors;
  console.log(JSON.stringify(result, null, 1));
  assert.deepEqual(errors, [], "console clean");
  console.log("MONTHLY QUANTITY E2E OK");
})().catch((e) => { console.error(e); process.exit(1); });
