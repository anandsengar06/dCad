// End-to-end: the demo project. Usage: node e2e/demo.cjs <baseUrl> <outDir>   (server: fresh DRONECAD_STATE_DIR, DRONECAD_AUTH=off, built frontend)
const { chromium } = require("playwright");
const assert = require("assert");
const fs = require("fs");

(async () => {
  const [base, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  async function newPage(theme) {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await ctx.addInitScript((t) => { try { if (!localStorage.getItem("theme")) localStorage.setItem("theme", t); } catch (e) {} }, theme);
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
    page.on("pageerror", (e) => errors.push(`[${theme}] pageerror ${e}`));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(`[${theme}] ${page.url()} ${m.text()}`); });
    return page;
  }
  async function shot(page, name, theme) {
    const t = await page.evaluate(() => document.documentElement.dataset.theme);
    assert.strictEqual(t, theme, `theme attribute should be ${theme} for a real ${theme} capture, got ${t}`);
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await page.screenshot({ path: `${out}/${name}-${theme}.png`, fullPage: false });
    return bg;
  }
  const dark = await newPage("dark");
  await dark.goto(base);
  await dark.getByTestId("empty-create-demo").scrollIntoViewIfNeeded();
  const bgDark = await shot(dark, "01-empty-state-create-button", "dark");
  const light = await newPage("light");
  await light.goto(base);
  await light.getByTestId("empty-create-demo").scrollIntoViewIfNeeded();
  const bgLight = await shot(light, "01-empty-state-create-button", "light");
  assert.notStrictEqual(bgDark, bgLight, "dark and light captures must differ");
  console.log("backgrounds", bgDark, bgLight);

  const already = (await (await dark.request.get(base + "/api/demo-project")).json()).state === "ready";   // re-run on a built demo: skip creation
  if (!already) {
  await dark.getByTestId("empty-create-demo").waitFor();
  await dark.getByTestId("empty-create-demo").click();
  await dark.getByTestId("demo-progress").first().waitFor({ timeout: 30000 });
  await dark.waitForTimeout(8000);
  const progText = await dark.getByTestId("demo-progress").first().innerText();
  assert(/Step \d+\/\d+.*\d+%/.test(progText), progText);
  await dark.getByTestId("demo-progress").first().scrollIntoViewIfNeeded();
  await shot(dark, "02-progress", "dark");
  await light.reload(); await light.getByTestId("demo-progress").first().waitFor({ timeout: 30000 });
  await light.getByTestId("demo-progress").first().scrollIntoViewIfNeeded();
  await shot(light, "02-progress", "light");
  console.log("progress:", progText.split("\n")[0]);

  }
  // wait for ready
  for (let i = 0; i < 1800; i++) {
    let s = { state: "building" };
    try { s = await (await dark.request.get(base + "/api/demo-project")).json(); } catch (e) { /* server busy while building: retry */ }
    if (s.state === "ready") break;
    assert(s.state !== "failed", JSON.stringify(s.error));
    await dark.waitForTimeout(2000);
  }
  // idempotent: the button now opens the existing demo
  await dark.goto(base);
  await dark.getByTestId("demo-link").or(dark.getByTestId("empty-create-demo")).first().waitFor();
  const st = await (await dark.request.get(base + "/api/demo-project")).json();
  assert.strictEqual(st.state, "ready");
  const pid = st.project_id;

  // project page + tour, both themes
  for (const [page, theme] of [[dark, "dark"], [light, "light"]]) {
    await page.goto(`${base}/projects/${pid}`);
    await page.getByTestId("demo-badge").waitFor();
    await page.waitForTimeout(800);
    await shot(page, "03-finished-project-page", theme);
    await page.goto(`${base}/demo`);
    await page.getByTestId("tour-steps").waitFor();
    await shot(page, "04-tour", theme);
  }
  // checklist ticks persist (browser storage)
  await dark.getByLabel("Done: The project page").check();
  await dark.reload(); await dark.getByTestId("tour-steps").waitFor();
  assert(await dark.getByLabel("Done: The project page").isChecked(), "tick should be remembered");
  assert(await dark.getByTestId("not-do").isVisible());
  await dark.getByTestId("not-do").scrollIntoViewIfNeeded();
  await shot(dark, "05-not-do-box", "dark");

  // every tour step deep link renders demo data without console errors
  const tour = await (await dark.request.get(base + "/api/demo-project/tour")).json();
  const SHOTS = new Set(["wing", "fuselage", "balance", "bay", "fitcheck", "keepout", "checks", "release", "assembly", "servo_wing", "tail", "variants", "foam_wing", "composite_wing", "compare"]);
  const TAB = { balance: "Balance", keepout: "Keep-out" };
  for (const s of tour.steps) {
    for (const [page, theme] of (SHOTS.has(s.id) ? [[dark, "dark"], [light, "light"]] : [[dark, "dark"]])) {
      const before = errors.length;
      await page.goto(base + s.link);
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(1200);
      const body = await page.locator("main").innerText();
      assert(!/Page not found/.test(body), `${s.id}: not found`);
      const bad = await page.locator(".alert.bad:not(.finding)").allInnerTexts();   // a rule FAIL shown as a finding is not a page error
      if (s.id === "servo_wing") assert(bad.length === 1 && /COMPONENT_MOUNT_OUTSIDE_POCKET/.test(bad[0]), `servo_wing: the generator refusal must be shown: ${bad.join(" | ")}`);   // the one refusal the demo keeps visible
      else assert(!bad.length, `${s.id}: error alert: ${bad.join(" | ")}`);
      assert(body.length > 80, `${s.id}: page is empty`);
      if (/^\/designs\/\d+$/.test(s.link) && s.id !== "wing" && s.id !== "plans" && s.id !== "release") { /* design page */ }
      if (s.id === "balance" || s.id === "keepout") {
        await page.getByRole("tab", { name: TAB[s.id] }).click(); await page.waitForTimeout(1500);
        assert(!(await page.locator(".alert.bad:not(.finding)").count()), `${s.id}: error in tab`);
      }
      if (s.id === "release") {
        await page.getByTestId("demo-release-disabled").waitFor();
        assert(await page.getByTestId("demo-badge").first().isVisible());
      }
      if (SHOTS.has(s.id)) await shot(page, `06-${s.id}`, theme);
      assert.strictEqual(errors.length, before, `${s.id}: console errors: ${errors.slice(before).join(" | ")}`);
    }
    console.log("ok step", s.n, s.id, s.link);
  }
  // downloads from the demo carry the DEMO line (the server marks every file that leaves a demo project)
  const sid = tour.steps.find((x) => x.id === "fitcheck").link.split("/")[2];
  const dl = await dark.request.get(`${base}/api/bay-sets/${sid}/bom.csv`);
  assert((await dl.text()).startsWith("# DEMO") && /-DEMO\.csv/.test(dl.headers()["content-disposition"]), "bay-set bom.csv must carry DEMO");
  // release panel: every action is disabled, with the reason
  await dark.goto(`${base}/designs/${st.project_id ? tour.steps.find((s) => s.id === "wing").link.split("/")[2] : ""}`);
  await dark.getByTestId("demo-release-disabled").waitFor();
  assert.strictEqual(errors.length, 0, errors.join("\n"));
  console.log("E2E OK, no console errors");
  await browser.close();
})().catch((e) => { console.error("E2E FAILED", e); process.exit(1); });
