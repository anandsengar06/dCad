// End-to-end: bay generator panel + Fit-check record page. Usage: node e2e/baygen.cjs <baseUrl> <designId> <outDir>
// Server: DRONECAD_STATE_DIR=<fresh> PYTHONPATH=backend python frontend/e2e/baygen_server.py <port>
const { chromium } = require("playwright");
const path = require("path");
const assert = require("assert");

(async () => {
  const [base, did, out] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } }); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });

  // 1. generator needs a check first
  await page.goto(`${base}/bay/design/${did}`);
  await page.getByTestId("baygen-panel").waitFor();
  await page.getByTestId("baygen-needs-check").waitFor();
  assert(await page.getByTestId("baygen-run").isDisabled(), "generate stays disabled until a bay check ran");

  // 2. bay check: custom pouch pack, swappable
  await page.getByLabel("Length X (mm)").fill("100");
  await page.getByLabel("Width Y (mm)").fill("40");
  await page.getByLabel("Height Z (mm)").fill("30");
  await page.getByLabel("Mass (g)").fill("200");
  await page.getByLabel("Cell format").selectOption("pouch");
  await page.getByLabel("X (aft)").fill("300");
  await page.getByLabel("Skip the connector check (reported as not checked)").check();
  await page.getByLabel("Swappable (tray + latch)").check();
  await page.getByRole("button", { name: /^Check/ }).first().click();
  await page.getByTestId("bay-flags").waitFor();
  await page.getByTestId("baygen-run").waitFor();
  assert(!(await page.getByTestId("baygen-run").isDisabled()), "generate is enabled after a bay check");

  // 3. canopy options: every latch / opening / sealing option is offered
  await page.getByLabel("Canopy / hatch").check();
  await page.getByTestId("canopy-options").waitFor();
  const latches = await page.getByLabel("Latch", { exact: true }).locator("option").allInnerTexts();
  assert(latches.length === 6, "six latch types offered, got " + latches.length);
  await page.getByLabel("Latch", { exact: true }).selectOption("snap");
  await page.getByLabel("Sealing", { exact: true }).selectOption("gasket_groove");

  // 4. generate
  await page.getByTestId("baygen-run").click();
  await page.getByTestId("bayset-result").waitFor({ timeout: 120000 });
  const parts = await page.getByTestId("bayset-parts").innerText();
  for (const no of ["BAY-001-SHL", "BAY-001-TRY", "CAN-001-CVR", "FIT-001-GGO"]) assert(parts.includes(no), "part " + no);
  assert((await page.getByTestId("bayset-gate").innerText()).includes("BLOCKED_OPEN"));
  await page.getByTestId("bayset-cg").waitFor();
  await page.screenshot({ path: path.join(out, "bay_generator_dark.png"), fullPage: true });
  await page.getByRole("button", { name: "light", exact: true }).click();
  await page.screenshot({ path: path.join(out, "bay_generator_light.png"), fullPage: true });
  await page.getByRole("button", { name: "dark", exact: true }).click();

  // 5. fit-check record page
  await page.getByRole("link", { name: "Fit-check", exact: true }).first().click();
  await page.getByTestId("fit-list").waitFor();
  await page.getByRole("link", { name: "Open", exact: true }).first().click();
  await page.getByTestId("fit-detail").waitFor();
  assert((await page.getByTestId("fit-gate").innerText()) === "BLOCKED_OPEN");
  await page.getByLabel("Recorded by").fill("Ana");
  // result before the print is refused with the server's code
  await page.getByLabel("Checklist item").selectOption("battery_go");
  await page.getByTestId("fit-save").click();
  await page.getByTestId("fit-error").waitFor();
  assert((await page.getByTestId("fit-error").innerText()).includes("FITCHECK_PRINT_NOT_RECORDED"));
  await page.getByLabel("Printed by").fill("Ben");
  await page.getByRole("button", { name: "Record the print" }).click();
  await page.getByTestId("fit-header").waitFor();
  // a FAIL needs a note, then PASS
  await page.getByLabel("Result").selectOption("FAIL");
  await page.getByTestId("fit-save").click();
  await page.getByTestId("fit-error").waitFor();
  await page.getByLabel("Note").fill("pack 0.6 mm too wide at the connector end");
  await page.getByTestId("fit-save").click();
  await page.waitForFunction(() => document.querySelector('[data-testid="fit-gate"]').innerText === "BLOCKED_FAILED");
  await page.getByLabel("Result").selectOption("PASS");
  await page.getByLabel("Measured value").fill("40.9");
  await page.getByTestId("fit-save").click();
  await page.waitForFunction(() => document.querySelector('[data-testid="fit-gate"]').innerText === "BLOCKED_OPEN");
  // not testable item
  await page.getByLabel("Checklist item").selectOption("connector_footprint");
  await page.getByLabel("Note").fill("");
  await page.getByTestId("fit-save").click();
  await page.waitForFunction(() => document.querySelector('[data-testid="fit-error"]')?.innerText.includes("FITCHECK_ITEM_NOT_TESTABLE"));
  // waiver
  await page.getByLabel("Waiver reason").fill("Connector size will be measured on the real harness");
  await page.getByRole("button", { name: "Record waiver" }).click();
  await page.getByTestId("fit-history").getByText("waiver", { exact: true }).waitFor();
  const hist = await page.getByTestId("fit-history").innerText();
  assert(hist.includes("waiver") && hist.includes("print") && hist.includes("failed") && hist.includes("passed"), "history lists every event");
  await page.screenshot({ path: path.join(out, "fit_check_dark.png"), fullPage: true });
  await page.getByRole("button", { name: "light", exact: true }).click();
  await page.screenshot({ path: path.join(out, "fit_check_light.png"), fullPage: true });
  assert(errors.filter((e) => !/Failed to load resource/.test(e)).length === 0, "console errors: " + errors.join("\n"));
  await browser.close();
  console.log("baygen e2e OK");
})().catch((e) => { console.error(e); process.exit(1); });
