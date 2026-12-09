// End-to-end: print a wing mounted on a fuselage with the tool-free quick-release root pin, in ADVANCED mode.
// Usage: node e2e/wing_fuselage.cjs <baseUrl> <outDir>      (run from frontend/; needs samples/cad/*.step in the repo)
// Drives the real UI: upload + confirm fuselage and wing, New design with "Mount on a fuselage" + quick-release, wait for the
// job (about 2.5 minutes), then checks findings, parts, the 3D viewer, downloads, both themes, and the failure paths.
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

const SAMPLES = path.join(__dirname, "..", "..", "samples", "cad");
const JOB_TIMEOUT = 15 * 60 * 1000;

(async () => {
  const [base, out] = process.argv.slice(2);
  if (!base || !out) { console.error("usage: node e2e/wing_fuselage.cjs <baseUrl> <outDir>"); process.exit(2); }
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 950 }, acceptDownloads: true });
  const page = await ctx.newPage();
  page.setDefaultTimeout(180000);   // the server is slow while the generator threads run
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  const shot = (name, o = {}) => page.screenshot({ path: path.join(out, name + ".png"), ...o });
  const log = (...a) => console.log(...a);
  const setTheme = async (t) => { await page.getByRole("button", { name: t === "dark" ? "DARK" : "LIGHT", exact: false }).first().click(); await page.waitForTimeout(300); };

  // ---- project + uploads (real file chooser) and confirmation
  await page.goto(base);
  await page.getByRole("button", { name: "+ New project" }).first().click();
  await page.getByLabel("Project name", { exact: true }).fill("Wing on fuselage E2E");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.waitForURL(/\/projects\/\d+$/);
  const projectUrl = page.url();
  for (const f of ["fuselage_section_rough.step", "wing_rough.step"]) {
    await page.getByLabel("CAD file").setInputFiles(path.join(SAMPLES, f));
    await page.getByRole("button", { name: "Upload" }).click();
    await page.getByText(f).first().waitFor();
    await page.getByRole("link", { name: "Review geometry" }).first().waitFor();
    await page.goto(projectUrl);   // the uploads list is refreshed on load
    await page.getByLabel("CAD file").waitFor();
  }
  const reviewLinks = page.getByRole("link", { name: "Review geometry" });
  await reviewLinks.nth(1).waitFor();
  assert.strictEqual(await reviewLinks.count(), 2, "expected two uploads waiting for review");
  await shot("01_project_two_uploads");
  for (let i = 0; i < 2; i++) {
    await page.goto(projectUrl);
    await page.getByRole("link", { name: "Review geometry" }).first().click();
    await page.getByText("Confirm detected geometry").waitFor();
    const cls = await page.getByLabel("Part class").inputValue();
    log("confirm:", await page.locator("h1").innerText(), "-> detected class", cls);
    await page.getByLabel("Confirmed by").fill("alice");
    const accept = page.getByLabel("I confirm the unit scale above is correct");
    if (await accept.count()) await accept.check();
    await page.getByLabel("Material", { exact: true }).selectOption({ index: 1 });
    if (i === 0) await shot("02_confirm_" + cls);
    await page.getByRole("button", { name: "Confirm and build model" }).click();
    await page.getByRole("link", { name: "Open viewer" }).waitFor();
  }
  // a third file: the same wing at half size (unit scale 0.5 typed on the confirm page), to try to get a single-segment wing
  const smallStep = path.join(out, "wing_half_scale.step");
  fs.copyFileSync(path.join(SAMPLES, "wing_rough.step"), smallStep);
  await page.goto(projectUrl);
  await page.getByLabel("CAD file").setInputFiles(smallStep);
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByText("wing_half_scale.step").first().waitFor();
  await page.goto(projectUrl);
  await page.getByRole("link", { name: "Review geometry" }).first().click();
  await page.getByText("Confirm detected geometry").waitFor();
  await page.getByLabel("Unit scale", { exact: true }).fill("0.5");
  await page.getByLabel("Confirmed by").fill("alice");
  const acc2 = page.getByLabel("I confirm the unit scale above is correct");
  if (await acc2.count()) await acc2.check();   // only shown when DroneCAD suspects the units
  await page.getByLabel("Material", { exact: true }).selectOption({ index: 1 });
  await page.getByRole("button", { name: "Confirm and build model" }).click();
  await page.getByRole("link", { name: "Open viewer" }).first().waitFor();
  await page.goto(projectUrl);
  await page.getByRole("link", { name: "New design", exact: true }).nth(2).waitFor();
  await shot("03_project_confirmed");

  // ---- New design for the WING
  const wingRow = page.locator("tr, li, .card").filter({ hasText: "wing_rough.step" }).filter({ has: page.getByRole("link", { name: "New design", exact: true }) }).last();
  await wingRow.getByRole("link", { name: "New design", exact: true }).first().click();
  await page.getByText("1. Manufacturing technique").waitFor();
  await page.getByTestId("tq-3d_printed").locator(".tq-head").click();
  await page.getByRole("button", { name: "PETG" }).click();
  const qr = page.getByLabel("Quick-release joints");
  log("quick-release box checked by default:", await qr.isChecked());
  if (!(await qr.isChecked())) await qr.check();
  await page.getByLabel("Fuselage").waitFor();
  log("Fuselage options:", await page.getByLabel("Fuselage").locator("option").allInnerTexts());
  await page.getByLabel("Fuselage").selectOption({ label: "fuselage_section_rough.step" });
  await page.getByLabel("Created by").fill("alice");
  await page.getByLabel("Fuselage").scrollIntoViewIfNeeded();
  await shot("04_new_design_mount", { fullPage: true });
  const designUrls = {};
  const startDesign = async (name) => {
    await page.getByRole("button", { name: "Generate design" }).click();
    await page.waitForURL(/\/designs\/\d+$/);
    designUrls[name] = page.url();
    log("started", name, page.url());
  };
  await startDesign("main");
  await shot("05_generating");

  // ---- failure path 1: one wing segment + quick-release on the fuselage
  const spans = {};
  const newWingDesign = async (file = "wing_rough.step") => {
    await page.goto(projectUrl);
    const row = page.locator("tr, li, .card").filter({ hasText: file }).filter({ has: page.getByRole("link", { name: "New design", exact: true }) }).last();
    await row.getByRole("link", { name: "New design", exact: true }).first().click();
    await page.getByText("1. Manufacturing technique").waitFor();
    await page.waitForFunction(() => /span \d/.test(document.querySelector(".pagehead p")?.textContent || ""), null, { timeout: 120000 });
    const head = await page.locator("h1 + p, .pagehead p").first().innerText();
    log("new design page for", file, "->", head);
    const span = Number(/span (\d+(?:\.\d+)?) mm/.exec(head)?.[1]);
    assert(span > 0, "header shows a span: " + head);
    spans[file] = span;
    if (spans["wing_rough.step"] && spans["wing_half_scale.step"]) {   // the header must use the CONFIRMED unit scale (0.5), not the detected one
      const r = spans["wing_half_scale.step"] / spans["wing_rough.step"];
      assert(Math.abs(r - 0.5) < 0.02, `half-scale wing header span ${spans["wing_half_scale.step"]} mm vs full ${spans["wing_rough.step"]} mm (ratio ${r.toFixed(3)}, expected 0.5)`);
      log("half-scale header span ratio OK:", r.toFixed(3));
    }
    await page.getByTestId("tq-3d_printed").locator(".tq-head").click({ timeout: 180000 }).catch(async (e) => { await shot("99_debug_picker", { fullPage: true }); throw e; });
    await page.getByRole("button", { name: "PETG" }).click();
    await page.getByLabel("Created by").fill("alice");
  };
  await newWingDesign();
  await page.getByLabel("Fuselage").selectOption({ label: "fuselage_section_rough.step" });
  await page.getByLabel("Segments: automatic (fewest that fit)").uncheck();
  await page.getByLabel("Segments", { exact: true }).fill("1");
  log("one-segment run: quick-release checked =", await page.getByLabel("Quick-release joints").isChecked());
  await startDesign("one_segment");

  // ---- failure path 1b: half-size wing, automatic segments, quick-release + fuselage (single segment if it fits one print)
  await newWingDesign("wing_half_scale.step");
  await page.getByLabel("Fuselage").selectOption({ label: "fuselage_section_rough.step" });
  await startDesign("half_scale");

  // ---- failure path 2: no fuselage chosen (wing only, quick-release still ticked)
  await newWingDesign();
  log("wing-only run: fuselage select value =", JSON.stringify(await page.getByLabel("Fuselage").inputValue()), "quick-release checked =", await page.getByLabel("Quick-release joints").isChecked());
  await startDesign("wing_only");

  // ---- wait for jobs (poll the UI page status through the API the page uses)
  // the server is busy with the generator threads: retry transient connection resets
  const api = async (p) => { for (let i = 0; ; i++) { try { return await (await ctx.request.get(base + p, { timeout: 60000 })).json(); } catch (e) { if (i >= 20) throw e; await new Promise((r) => setTimeout(r, 3000)); } } };
  const waitDone = async (name) => {
    const id = designUrls[name].split("/").pop();
    const t0 = Date.now();
    for (;;) {
      const d = await api("/api/designs/" + id);
      if (d.status === "READY" || d.status === "FAILED") { log(name, "->", d.status, Math.round((Date.now() - t0) / 1000) + "s (since polling began)"); return d; }
      if (Date.now() - t0 > JOB_TIMEOUT) throw new Error("timeout waiting for " + name);
      await new Promise((r) => setTimeout(r, 5000));
    }
  };
  const main = await waitDone("main");
  assert.strictEqual(main.status, "READY", "main design failed: " + JSON.stringify(main.error));

  // ---- main result screen, both themes
  await page.goto(designUrls.main);
  await page.getByText("Manufacturing design").waitFor({ timeout: 60000 });
  await setTheme("dark");
  await shot("10_result_dark", { fullPage: true });
  await setTheme("light");
  await shot("11_result_light", { fullPage: true });
  await setTheme("dark");
  log("eyebrow:", await page.locator(".eyebrow").first().innerText());

  // ---- one honest pass/fail summary: the Checks KPI counts the design checks AND the balance (CG) checks the release gate blocks on
  const mainFull = await api("/api/designs/" + designUrls.main.split("/").pop());
  const bal = mainFull.balance_check;
  assert(bal && bal.counts, "design API carries balance_check");
  const want = { PASS: 0, WARN: 0, FAIL: 0 };
  for (const f of [...mainFull.findings, ...bal.findings]) want[f.status]++;
  const kpiTxt = (await page.locator(".kpis .kpi").filter({ hasText: "Checks" }).first().innerText()).replace(/\s+/g, " ");
  log("Checks KPI:", kpiTxt, "| expected P/W/F", JSON.stringify(want), "| design-only", JSON.stringify(mainFull.summary.findings), "| balance", JSON.stringify(bal.counts));
  assert(kpiTxt.includes(`${want.PASS} / ${want.WARN} / ${want.FAIL}`), "Checks KPI = design + balance: " + kpiTxt);
  const rel = await api("/api/designs/" + designUrls.main.split("/").pop() + "/release");
  const blk = rel.blockers.find((b) => b.kind === "fail_findings");
  assert.strictEqual(blk ? blk.items.length : 0, want.FAIL, "release 'fail_findings' blocker lists exactly the FAIL findings the Checks KPI counts");
  if (bal.counts.FAIL) {
    assert(want.FAIL >= bal.counts.FAIL && (await page.locator("main").innerText()).includes("BAL-CG-001"), "a balance FAIL is visible on the page");
    log("balance FAIL is shown in the KPI and in the release panel");
  }

  // ---- no horizontal overflow of the design page (the 17-tab bar wraps): every width, both themes
  const overflow = () => page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth }));
  for (const [w, h] of [[1280, 900], [1500, 950], [1920, 1000], [2560, 1200], [390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    for (const th of ["dark", "light"]) {
      const tb = page.getByRole("button", { name: th === "dark" ? "DARK" : "LIGHT", exact: false }).first();
      if (!(await tb.isVisible())) await page.locator(".menubtn").click();   // phone width: the controls live in the menu
      await tb.click();
      if (await page.locator(".topmenu.open").count()) await page.locator(".menubtn").click();
      await page.waitForTimeout(300);
      const o = await overflow();
      log(`overflow ${w}px ${th}:`, JSON.stringify(o));
      assert(o.sw <= o.iw && o.bw <= o.iw, `design page overflows horizontally at ${w}px ${th}: ${JSON.stringify(o)}`);
      const last = await page.getByRole("tab", { name: "Export" }).boundingBox();
      assert(last && last.x >= 0 && last.x + last.width <= w + 1, `Export tab not fully visible at ${w}px: ${JSON.stringify(last)}`);
      await shot(`10b_design_${w}_${th}`, { fullPage: false });
    }
  }
  await page.setViewportSize({ width: 1500, height: 950 });
  await setTheme("dark");

  // findings (Validation tab)
  await page.getByRole("tab", { name: "Validation" }).click();
  await page.waitForTimeout(500);
  const val = await page.locator("main, #root").first().innerText();
  const need = ["joint.quick_release", "JNT-QR-002", "joint.quick_release_access", "JNT-ACC-001", "geometry.interference", "joint.load_path_continuity"];
  for (const n of need) log("validation shows", n, ":", val.includes(n));
  const findings = main.findings;
  for (const k of ["joint.quick_release", "joint.quick_release_access", "geometry.interference", "joint.load_path_continuity"]) {
    const f = findings.find((x) => x.check === k || x.id === k || x.name === k);
    log("finding", k, f ? `${f.status} rule=${f.rule_id}` : "MISSING (keys: " + Object.keys(findings[0] || {}).join(",") + ")");
  }
  fs.writeFileSync(path.join(out, "findings_main.json"), JSON.stringify(findings, null, 1));
  for (const n of need) assert(val.includes(n), "Validation tab lacks " + n);
  await shot("12_validation_dark", { fullPage: true });
  await setTheme("light");
  await shot("13_validation_light", { fullPage: true });
  await setTheme("dark");

  // parts
  await page.getByRole("tab", { name: "Parts" }).click();
  await page.waitForTimeout(500);
  const partsTxt = await page.locator("main, #root").first().innerText();
  for (const p of ["WNG-001-QR00", "FUS-001-ACC01"]) { log("parts list has", p, ":", partsTxt.includes(p)); assert(partsTxt.includes(p), p); }
  log("parts list mentions sleeve:", /sleeve/i.test(partsTxt), " dowel:", /dowel/i.test(partsTxt));
  fs.writeFileSync(path.join(out, "parts_main.json"), JSON.stringify(main.parts.map((p) => [p.part_no, p.name, p.kind]), null, 1));
  await shot("14_parts_dark", { fullPage: true });

  // tabs offered on the combined design
  log("tabs offered:", await page.getByRole("tab").allInnerTexts());

  // 3D viewer
  await page.getByRole("link", { name: "Open in 3D" }).click();
  await page.getByTestId("viewer-canvas").waitFor();
  await page.waitForTimeout(6000);
  const colours = await page.evaluate(() => {
    const c = document.querySelector("canvas"); const g = document.createElement("canvas");
    g.width = 200; g.height = 120; const x = g.getContext("2d"); x.drawImage(c, 0, 0, 200, 120);
    const d = x.getImageData(0, 0, 200, 120).data; const seen = new Set();
    for (let i = 0; i < d.length; i += 4) seen.add((d[i] >> 4) + "," + (d[i + 1] >> 4) + "," + (d[i + 2] >> 4));
    return seen.size;
  });
  log("3D canvas distinct colours:", colours);
  assert(colours > 6, "3D canvas looks blank");
  await shot("15_viewer_dark");
  await setTheme("light");
  await page.waitForTimeout(1500);
  await shot("16_viewer_light");
  await setTheme("dark");

  // downloads: production package zip + export tab
  await page.goto(designUrls.main);
  await page.getByText("Manufacturing design").waitFor();
  const dlBtn = page.getByRole("link", { name: "Download package" }).first();   // a link; building the zip the first time takes ~3 minutes
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 900000 }), dlBtn.click()]);
  const zipPath = path.join(out, "package.zip");
  await dl.saveAs(zipPath);
  log("package download:", dl.suggestedFilename(), fs.statSync(zipPath).size, "bytes");
  await page.getByRole("tab", { name: "Export" }).click();
  await page.waitForTimeout(500);
  await shot("17_export_tab", { fullPage: true });
  const exportLinks = await page.locator("a[href*='/api/']").evaluateAll((as) => as.map((a) => a.textContent.trim() + " -> " + a.getAttribute("href")));
  log("export links:", exportLinks);
  for (const t of ["Production", "Work instructions"]) {
    await page.getByRole("tab", { name: t }).click();
    await page.waitForTimeout(1500);
    await shot("18_tab_" + t.replace(/\s/g, "_"), { fullPage: true });
  }

  // ---- failure paths: what the UI shows
  for (const name of ["one_segment", "half_scale", "wing_only"]) {
    const d = await waitDone(name);
    await page.goto(designUrls[name]);
    await page.waitForTimeout(2000);
    if (d.status === "FAILED") {
      const alert = await page.getByRole("alert").first().innerText();
      log(name, "UI ALERT:", alert.replace(/\n/g, " | "));
      await shot("20_fail_" + name);
    } else {
      await page.getByText("Manufacturing design").waitFor();
      log(name, "READY; checks:", JSON.stringify(d.summary.findings), "segments:", d.summary.segments, "eyebrow:", await page.locator(".eyebrow").first().innerText());
      log(name, "quick-release findings:", JSON.stringify(d.findings.filter((f) => /quick_release/.test(f.check || f.id || "")).map((f) => [f.check || f.id, f.status, f.rule_id])));
      await shot("20_ok_" + name);
    }
  }

  // ---- control surface: does the UI offer it on a combined design?
  await page.goto(designUrls.main);
  await page.getByText("Manufacturing design").waitFor();
  const tabs = (await page.getByRole("tab").allInnerTexts()).map((t) => t[0].toUpperCase() + t.slice(1).toLowerCase());
  log("Control surfaces tab offered on the combined design:", tabs.includes("Control surfaces"));
  if (tabs.includes("Control surfaces")) {
    await page.getByRole("tab", { name: "Control surfaces" }).click();
    await page.getByRole("button", { name: "Generate & check" }).last().click();
    await page.waitForURL((u) => u.href !== designUrls.main && /\/designs\/\d+$/.test(u.pathname));
    designUrls.cs = page.url();
    const cs = await (async () => { const id = designUrls.cs.split("/").pop(); const t0 = Date.now(); for (;;) { const d = await api("/api/designs/" + id); if (d.status === "READY" || d.status === "FAILED") return d; if (Date.now() - t0 > JOB_TIMEOUT) throw new Error("timeout cs"); await new Promise((r) => setTimeout(r, 5000)); } })();
    log("aileron design:", cs.status, cs.error ? JSON.stringify(cs.error) : JSON.stringify(cs.summary.findings), "parts with AIL:", (cs.parts || []).filter((p) => /AIL|control/i.test(p.name + p.part_no)).map((p) => p.part_no));
    await page.goto(designUrls.cs);
    await page.waitForTimeout(2500);
    await shot("21_aileron_result", { fullPage: true });
  }

  fs.writeFileSync(path.join(out, "design_urls.json"), JSON.stringify(designUrls, null, 1));
  log("console/page errors:", errors.length ? errors : "none");
  await browser.close();
})().catch((e) => { console.error("E2E FAILED:", e); process.exit(1); });
