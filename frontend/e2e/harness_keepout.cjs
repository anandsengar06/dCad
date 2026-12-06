// E2E for the Harness and Keep-out tabs. Usage: node e2e/harness_keepout.cjs <baseUrl> <designId> <outDir>
// The server runs with a state dir seeded by e2e/seed_harness_keepout.py and DRONECAD_AUTH=off.
const { chromium } = require("playwright");
const path = require("path");
const assert = require("assert");

(async () => {
  const [base, did, out] = process.argv.slice(2);
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } }); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/favicon|Failed to load resource/.test(m.text())) errors.push(m.text()); });
  const shot = async (name) => {
    for (const theme of ["dark", "light"]) {
      await page.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
      await page.screenshot({ path: path.join(out, `${name}_${theme}.png`), fullPage: true });
    }
    await page.evaluate(() => { document.documentElement.dataset.theme = "dark"; });
  };

  await page.goto(`${base}/designs/${did}`);
  await page.getByRole("tab", { name: "Harness" }).click();
  await page.getByTestId("harness-tab").waitFor();
  assert((await page.getByTestId("harness-tab").innerText()).includes("Planning only"), "the planning-only warning is shown");
  assert((await page.getByTestId("harness-tab").innerText()).includes("HARNESS_EMPTY") || (await page.getByText("No harness has been entered").count()) > 0, "an empty harness is a loud warning");

  // two nodes: battery at the origin, ESC taking its position from the installed component (400, 0, 0)
  await page.getByTestId("harness-add-node").click();
  await page.getByTestId("harness-add-node").click();
  const ids = page.getByLabel("node id");
  await ids.nth(0).fill("bat"); await ids.nth(1).fill("esc");
  for (const [i, v] of ["0", "0", "0"].entries()) await page.getByLabel(`bat ${"xyz"[i]} mm`).fill(v);
  await page.getByLabel("source type").nth(1).selectOption("component");
  await page.getByLabel("source ref").fill("FUS-001-ESC");
  await page.getByLabel("node connectors").nth(0).fill("main=xt60");
  await page.getByLabel("node connectors").nth(0).blur();
  await page.getByLabel("node connectors").nth(1).fill("in");
  await page.getByLabel("node connectors").nth(1).blur();
  await page.getByLabel("Nominal voltage").fill("22.2");
  await page.getByTestId("harness-add-link").click();
  await page.getByLabel("from", { exact: true }).selectOption("bat/main");
  await page.getByLabel("to", { exact: true }).selectOption("esc/in");
  await page.getByLabel("current", { exact: true }).fill("20");
  await page.getByTestId("harness-save").click();
  await page.getByText("Saved.").waitFor();
  await page.getByTestId("harness-links").waitFor();
  const links = await page.getByTestId("harness-links").innerText();
  // path 400 mm, 0 bends -> (400 + 2 x 30) x 1.10 = 506 mm; 20 A x 1.25 = 25 A -> class_5 (35 A)
  assert(links.includes("506"), "length 506 mm by hand: " + links);
  assert(links.includes("class_4") || links.includes("class_5"), "a wire class is selected: " + links);
  const f = await page.getByTestId("harness-findings").innerText();
  assert(f.includes("PINOUT_EMPTY") || f.includes("no pinout"), "an empty pinout is a loud warning: " + f);
  assert((await page.getByTestId("harness-status").innerText()) !== "PASS", "never PASS");
  await shot("harness");

  // reload: the harness is stored on the design
  await page.reload();
  await page.getByRole("tab", { name: "Harness" }).click();
  await page.getByTestId("harness-links").waitFor();

  // keep-out
  await page.getByRole("tab", { name: "Keep-out" }).click();
  await page.getByTestId("keepout-tab").waitFor();
  assert((await page.getByTestId("keepout-tab").innerText()).includes("no RF analysis"), "RF disclaimer shown");
  await page.getByTestId("keepout-add-antenna").click();
  const ko = page.getByTestId("keepout-tab");
  await ko.getByLabel("id", { exact: true }).first().fill("gps1");
  await ko.getByLabel("name", { exact: true }).first().fill("GPS puck");
  await ko.getByLabel("kind", { exact: true }).first().selectOption("gps");
  await ko.getByLabel("centre x", { exact: true }).first().fill("0");
  await page.getByTestId("keepout-save").click();
  await page.getByText("Saved.").waitFor();
  await page.getByTestId("ko-topview").waitFor();
  // the seeded carbon spar spans x 40..300: gap 40 - 10 = 30 mm to the GPS box, the GPS carbon distance is 40 mm -> intrusion 10 mm
  const n = Number(await page.getByTestId("keepout-overlaps").innerText());
  assert(n >= 1, "the carbon spar overlaps the GPS zone");
  const tbl = await page.getByTestId("keepout-overlap-table").innerText();
  assert(tbl.includes("FUS-001-S01") && tbl.includes("10.0"), "spar overlap with 10.0 mm intrusion: " + tbl);
  assert((await page.getByTestId("keepout-status").innerText()) !== "PASS", "never PASS");
  await shot("keepout");

  // exports respond
  for (const u of [`/api/designs/${did}/harness/export?format=csv`, `/api/designs/${did}/harness/export?format=xlsx`, `/api/designs/${did}/keepout/export?format=csv`]) {
    const r = await page.request.get(base + u);
    assert(r.ok(), u + " " + r.status());
  }
  assert.deepStrictEqual(errors, [], "no console errors: " + errors.join(" | "));
  await browser.close();
  console.log("OK harness + keep-out e2e");
})().catch((e) => { console.error(e); process.exit(1); });
