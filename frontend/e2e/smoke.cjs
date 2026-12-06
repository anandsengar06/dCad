// End-to-end browser smoke test. Usage: node e2e/smoke.cjs <baseUrl> <sampleDir> <outDir>
const { chromium } = require("playwright");
const path = require("path");
const assert = require("assert");

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1400, height: 850 } }); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });

  await page.goto(base);
  await page.getByText("Start your first project").waitFor();
  await page.screenshot({ path: path.join(out, "dashboard_empty.png"), fullPage: true });
  await page.getByRole("button", { name: "+ New project" }).first().click();
  await page.getByLabel("Project name", { exact: true }).fill("E2E wing");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.waitForURL(/\/projects\/\d+$/);
  const projectUrl = page.url();

  // 1. bad file fails loudly with an actionable message
  await page.getByLabel("CAD file").setInputFiles(path.join(samples, "bad_open_shell.step"));
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByRole("alert").filter({ hasText: "OPEN_SHELL" }).waitFor();
  assert((await page.getByRole("alert").first().innerText()).includes("free edge"));

  // 2. good wing: confirmation gate
  await page.getByLabel("CAD file").setInputFiles(path.join(samples, "wing_rough_in_metres.step"));
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByRole("link", { name: "Review geometry" }).waitFor();
  await page.getByRole("link", { name: "Review geometry" }).click();
  await page.getByText("Confirm detected geometry").waitFor();
  assert((await page.getByLabel("Unit scale", { exact: true }).inputValue()) === "1000");
  const btn = page.getByRole("button", { name: "Confirm and build model" });
  await page.getByLabel("Confirmed by").fill("alice");
  assert(await btn.isDisabled(), "must stay disabled until the unit scale is explicitly confirmed");
  await page.getByLabel("I confirm the unit scale above is correct").check();
  await page.getByLabel("Material", { exact: true }).selectOption("epp_30");
  await page.screenshot({ path: path.join(out, "confirm.png"), fullPage: true });
  assert(await btn.isEnabled());
  await btn.click();
  await page.getByRole("link", { name: "Open viewer" }).waitFor();
  await page.getByRole("link", { name: "Open viewer" }).click();

  // 3. viewer
  await page.getByTestId("tree-WNG-001").waitFor();
  const canvas = page.getByTestId("viewer-canvas");
  await canvas.waitFor();
  await page.waitForTimeout(2500);
  const nonBlank = async () => page.evaluate(() => {
    const c = document.querySelector("canvas"); const g = document.createElement("canvas");
    g.width = 200; g.height = 120; const x = g.getContext("2d"); x.drawImage(c, 0, 0, 200, 120);
    const d = x.getImageData(0, 0, 200, 120).data; const seen = new Set();
    for (let i = 0; i < d.length; i += 4) seen.add((d[i] >> 4) + "," + (d[i + 1] >> 4) + "," + (d[i + 2] >> 4));
    return seen.size;
  });
  assert((await nonBlank()) > 6, "3D canvas rendered nothing");
  await page.screenshot({ path: path.join(out, "viewer_shaded_edges.png") });

  const box = await canvas.boundingBox();
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await page.getByTestId("info").waitFor();
  assert((await page.getByTestId("info").innerText()).includes("WNG-001"));
  assert((await page.getByTestId("info").innerText()).includes("48.7 g"), "mass should be 48.7 g");

  for (const v of ["top", "front", "right"]) { await page.getByRole("button", { name: v, exact: true }).click(); await page.waitForTimeout(300); }
  await page.getByRole("button", { name: "Wireframe" }).click(); await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(out, "viewer_wireframe.png") });
  await page.getByRole("button", { name: "Perspective" }).click();       // -> orthographic
  await page.getByRole("button", { name: "top", exact: true }).click(); await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(out, "viewer_ortho_top.png") });
  assert((await nonBlank()) > 4);

  // hide / isolate / search
  await page.getByLabel("Toggle visibility WNG-001").click(); await page.waitForTimeout(300);
  await page.getByLabel("Toggle visibility WNG-001").click();
  await page.getByLabel("Search parts").fill("zzz");
  await page.getByText("No parts match.").waitFor();
  await page.getByLabel("Search parts").fill("wng");
  await page.getByTestId("tree-WNG-001").waitFor();

  // 3b. design for printing on the H2S
  await page.goto(projectUrl);
  await page.getByRole("link", { name: "New design", exact: true }).first().click();
  await page.getByText("New design").first().waitFor();
  await page.getByTestId("tq-3d_printed").locator(".tq-head").click();      // the picker pre-selects the best suitable technique (EPP at 1000/month): pick printing explicitly
  assert((await page.getByRole("button", { name: /H2S/ }).getAttribute("aria-pressed")) === "true", "H2S is the default printer");
  await page.getByRole("button", { name: /A1/ }).click();
  assert((await page.getByRole("button", { name: "PETG" }).count()) === 1 && (await page.getByRole("button", { name: "PA12" }).count()) === 0, "only PLA/PETG offered");
  await page.getByRole("button", { name: /H2S/ }).click();
  await page.getByRole("button", { name: "PETG" }).click();
  await page.getByLabel("Created by").fill("alice");
  await page.screenshot({ path: path.join(out, "design_workspace.png"), fullPage: true });
  await page.getByRole("button", { name: "Generate design" }).click();
  await page.getByText("Manufacturing design").waitFor({ timeout: 240000 });
  await page.getByText("Segments", { exact: true }).first().waitFor();
  await page.screenshot({ path: path.join(out, "design_result.png"), fullPage: true });
  await page.getByRole("tab", { name: "Validation" }).click();
  await page.getByText("NOT analysed").waitFor();
  await page.screenshot({ path: path.join(out, "design_validation.png"), fullPage: true });
  await page.getByRole("tab", { name: "Print plan" }).click();
  await page.getByText("Plate 1").waitFor();
  // 3a. balance: no point masses -> WARN; add a battery, save, the CG / suggestion update (nothing in the CAD moves)
  await page.getByRole("tab", { name: "Balance" }).click();
  await page.getByTestId("cg-bar").waitFor();
  assert((await page.getByTestId("balance-tab").innerText()).includes("No point masses entered"), "balance warns without point masses");
  await page.getByRole("button", { name: "Add point mass" }).click();
  await page.getByLabel("Point mass 1 mass_g").fill("300");
  await page.getByLabel("Saved by").fill("e2e");
  await page.getByRole("button", { name: "Save point masses" }).click();
  await page.getByText("last saved by e2e").waitFor();
  assert((await page.getByTestId("balance-suggestion").innerText()).length > 10, "balance suggestion shown");
  await page.screenshot({ path: path.join(out, "design_balance.png"), fullPage: true });
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 300000 }), page.getByRole("link", { name: "Download package" }).first().click({ timeout: 300000 })]);   // the first download refreshes every plan: can take minutes
  assert(dl.suggestedFilename().includes("DRAFT"), "package must be labelled DRAFT");
  await page.getByRole("link", { name: "Open in 3D" }).click();
  await page.getByTestId("tree-WNG-001-S01").waitFor();
  await page.waitForTimeout(3000);
  assert((await nonBlank()) > 6, "design 3D canvas rendered nothing");
  await page.getByTestId("tree-WNG-001-S01").click();
  await page.getByTestId("info").waitFor();
  assert((await page.getByTestId("info").innerText()).includes("PETG"));
  await page.screenshot({ path: path.join(out, "design_viewer.png") });
  await page.getByRole("button", { name: "CG / MAC" }).click();
  await page.getByTestId("balance-readout").waitFor();
  assert((await page.getByTestId("balance-readout").innerText()).includes("% MAC"), "CG readout in % MAC");
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(out, "design_viewer_cg.png") });
  await page.getByRole("button", { name: "CG / MAC" }).click();

  // 3c. viewer: hide / show / X-ray / transparency / CAD-style explode steps / move part
  await page.getByRole("button", { name: "Hide all parts" }).click();
  assert((await page.getByRole("button", { name: /Toggle visibility/ }).allInnerTexts()).every((t) => /show/i.test(t)), "hide all hides every part");
  await page.getByRole("button", { name: "Show all parts" }).click();
  assert((await page.getByRole("button", { name: /Toggle visibility/ }).allInnerTexts()).every((t) => /hide/i.test(t)), "show all restores");
  await page.getByLabel("X-ray transparency mode").check(); await page.waitForTimeout(400);
  assert((await nonBlank()) > 4, "x-ray render blank");
  await page.getByLabel("X-ray transparency mode").uncheck();
  await page.getByRole("button", { name: "Transparency WNG-001-S01" }).click();
  await page.getByLabel("Explode amount").fill("0.8"); await page.getByLabel("Explode amount").dispatchEvent("input");
  await page.getByTestId("explode-steps").waitFor();
  assert((await page.getByTestId("explode-steps").innerText()).includes("Pull the spar tube out along the span"), "CAD-style explode steps listed");
  await page.waitForTimeout(600);
  assert((await nonBlank()) > 4, "exploded render blank");
  await page.screenshot({ path: path.join(out, "design_exploded.png") });
  await page.getByRole("button", { name: "Move part" }).waitFor();
  await page.goto(base);
  await page.getByText("Mission log").waitFor();
  const text = await page.locator("body").innerText();
  assert(text.includes("H2S") && text.includes("A1") && text.toUpperCase().includes("OVERVIEW"), "printers and overview must show");
  // dashboard start panel: a sketch image becomes a stored reference in a new project
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");
  await page.getByTestId("start-panel").waitFor();
  await page.locator("#startfile").setInputFiles({ name: "aileron_sketch.png", mimeType: "image/png", buffer: png });
  await page.getByLabel("New project name").fill("Sketch project");
  await page.getByRole("button", { name: "Upload & start" }).click();
  await page.waitForURL(/\/projects\/\d+$/, { timeout: 20000 });
  await page.getByText("sketch / reference").waitFor();
  await page.goto(base);
  await page.getByTestId("hero").waitFor();
  await page.locator('[data-testid="hero"] canvas').waitFor({ timeout: 30000 });      // the 3D scene is a lazy chunk
  assert((await page.locator('[data-testid="hero"] canvas').count()) === 1, "3D hero canvas missing");
  assert((await page.locator("tbody tr").count()) >= 3, "mission log should list events");
  await page.waitForTimeout(3000);
  await page.screenshot({ path: path.join(out, "dashboard.png"), fullPage: true });
  assert((await page.evaluate(() => document.documentElement.dataset.theme)) === "dark", "dark is the default theme");
  await page.getByRole("button", { name: "light", exact: true }).click();
  assert((await page.evaluate(() => document.documentElement.dataset.theme)) === "light");
  await page.screenshot({ path: path.join(out, "dashboard_light.png") });
  await page.getByRole("button", { name: "dark", exact: true }).click();

  // 4. mass page
  await page.goto(projectUrl + "/mass");
  await page.getByText("Mass and CG", { exact: true }).first().waitFor();
  await page.getByText("PLACEHOLDER rule values").waitFor();
  assert((await page.locator("tbody").innerText()).includes("48.7"));
  await page.screenshot({ path: path.join(out, "mass.png"), fullPage: true });

  // 5. user guide: contents, a section, client-side search, and a contextual "?" link
  await page.getByRole("link", { name: "Guide", exact: true }).click();
  await page.getByTestId("guide-toc").waitFor();
  assert((await page.getByTestId("guide-toc").locator("a").count()) > 20, "guide table of contents listed");
  await page.getByTestId("guide-toc").getByRole("link", { name: /Upload and confirm geometry/ }).click();
  await page.getByTestId("guide-section").waitFor();
  assert((await page.getByTestId("guide-section").innerText()).includes("Unit scale to mm"), "guide section rendered");
  await page.getByLabel("Search the guide").fill("OPEN_SHELL");
  await page.getByTestId("guide-results").waitFor();
  assert((await page.getByTestId("guide-results").innerText()).includes("Troubleshooting"), "guide search finds the error code");
  await page.screenshot({ path: path.join(out, "guide.png") });
  await page.goto(base);
  await page.getByRole("link", { name: "Guide: Uploading files" }).click();
  await page.getByTestId("guide-section").waitFor();

  const real = errors.filter((e) => !/GPU stall|swiftshader|WebGL/i.test(e));
  assert.deepStrictEqual(real, [], "console errors: " + real.join("\n"));
  await browser.close();
  console.log("E2E OK");
})().catch((e) => { console.error("E2E FAILED:", e); process.exit(1); });
