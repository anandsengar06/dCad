// E2E: the last tab used on a page survives a refresh and a visit to other pages. Usage: node e2e/remember_tab.cjs <baseUrl> <outDir>
const { chromium } = require("playwright");
const assert = require("assert");
(async () => {
  const [base, out] = process.argv.slice(2);
  const browser = await chromium.launch();
  const errors = [];
  const ctx = await browser.newContext({ viewport: { width: 1300, height: 900 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { if (!localStorage.getItem("dronecad.advanced")) localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const on = async () => (await page.locator('[role="tab"].on').first().innerText()).trim().toLowerCase();
  await page.goto(base + "/sourcing");
  await page.getByRole("tab", { name: "Suppliers" }).waitFor();
  assert.equal(await on(), "items and records", "default tab");
  await page.getByRole("tab", { name: "Suppliers" }).click();
  await page.reload(); await page.getByRole("tab", { name: "Suppliers" }).waitFor();
  assert.equal(await on(), "suppliers", "kept after a refresh");
  await page.goto(base + "/");                                   // another page, then back with a clean address
  await page.goto(base + "/sourcing"); await page.getByRole("tab", { name: "Suppliers" }).waitFor();
  assert.equal(await on(), "suppliers", "kept after visiting another page");
  await page.getByRole("tab", { name: "Import / export" }).click();
  await page.goto(base + "/sourcing?tab=items"); await page.getByRole("tab", { name: "Suppliers" }).waitFor();
  assert.equal(await on(), "items and records", "a deep link beats the remembered tab");
  await page.evaluate(() => localStorage.setItem("dronecad.tab.sourcing", "nonsense"));
  await page.goto(base + "/sourcing"); await page.getByRole("tab", { name: "Suppliers" }).waitFor();
  assert.equal(await on(), "items and records", "an unknown remembered tab falls back to the default");
  assert.deepEqual(errors, []);
  await browser.close();
  console.log("remember tab e2e passed");
})().catch((e) => { console.error(e); process.exit(1); });
