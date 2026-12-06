// Step-0 measurement: the production person's main task in the ADVANCED (today's) UI, counting clicks / typing / page loads / screens.
// Usage: node e2e/baseline_walk.cjs <baseUrl> <cadFile> <outDir> [dashboard|project]
const { chromium } = require("playwright");
const path = require("path");
(async () => {
  const [base, file, out, route = "dashboard"] = process.argv.slice(2);
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 850 }, acceptDownloads: true });
  await ctx.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const page = await ctx.newPage();
  const n = { clicks: 0, typed: 0, choices: 0, loads: 0 }; const screens = []; const log = [];
  page.on("load", () => n.loads++);
  page.on("framenavigated", (f) => { if (f === page.mainFrame()) { const p = new URL(f.url()).pathname.replace(/\d+/g, ":id"); if (screens[screens.length - 1] !== p) screens.push(p); } });
  const click = async (loc, what) => { n.clicks++; log.push("click: " + what); await loc.click({ timeout: 600000 }); };
  const type = async (loc, v, what) => { n.typed++; log.push("type: " + what); await loc.fill(v); };
  const choose = async (fn, what) => { n.choices++; log.push("choose: " + what); await fn(); };
  await page.goto(base);
  const t0 = Date.now();
  let tabs = [], nav = [];
  await page.waitForSelector("header .nav a"); nav = await page.$$eval("header .nav a", (as) => as.map((a) => a.textContent.trim()));
  if (route === "dashboard") {
    await page.getByText("Upload CAD, sketch or image").waitFor();
    await choose(() => page.locator("#startfile").setInputFiles(file), "pick file on Home");
    await click(page.getByRole("button", { name: "Upload & start" }), "Upload & start");
  } else {
    await click(page.getByRole("button", { name: "+ New project" }).first(), "+ New project");
    await type(page.getByLabel("Project name", { exact: true }), "Walk", "project name");
    await click(page.getByRole("button", { name: "Create project" }), "Create project");
    await page.waitForURL(/\/projects\/\d+$/);
    await choose(() => page.getByLabel("CAD file").setInputFiles(file), "pick file");
    await click(page.getByRole("button", { name: "Upload" }), "Upload");
    await click(page.getByRole("link", { name: "Review geometry" }), "Review geometry");
  }
  await page.getByText("Confirm detected geometry").waitFor({ timeout: 120000 });
  await page.screenshot({ path: path.join(out, "base_confirm.png"), fullPage: true });
  await type(page.getByLabel("Confirmed by"), "walker", "your name");
  const chk = page.getByLabel("I confirm the unit scale above is correct");
  if (await chk.count()) { await click(chk, "tick unit scale"); }
  await click(page.getByRole("button", { name: "Confirm and build model" }), "Confirm and build model");
  await page.waitForURL(/\/projects\/\d+$/);
  await click(page.getByRole("link", { name: "New design", exact: true }).first(), "New design");
  await page.getByText("1. Manufacturing technique").waitFor();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(out, "base_workspace.png"), fullPage: true });
  await type(page.getByLabel("Created by"), "walker", "your name");
  await click(page.getByRole("button", { name: "Generate design" }), "Generate design");
  await page.getByText("Manufacturing design").waitFor({ timeout: 600000 });
  tabs = await page.$$eval("[role=tab]", (as) => as.map((a) => a.textContent.trim()));
  await page.screenshot({ path: path.join(out, "base_design.png"), fullPage: true });
  const t1 = Date.now();
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 600000 }), click(page.getByRole("link", { name: "Download package" }).first(), "Download package")]);
  const p = path.join(out, "base_" + dl.suggestedFilename()); await dl.saveAs(p);
  console.log(JSON.stringify({ route, counts: n, totalActions: n.clicks + n.typed + n.choices, screens, nav, navCount: nav.length, tabs, tabCount: tabs.length, pkg: dl.suggestedFilename(), seconds_to_design_page: Math.round((t1 - t0) / 1000), log }, null, 1));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
