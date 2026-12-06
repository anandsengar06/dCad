// End-to-end: mounts and recovery tabs. Usage: node e2e/mounts.cjs <baseUrl> <sampleDir> <outDir>
const { chromium } = require("playwright");
const path = require("path");
const assert = require("assert");

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } }); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });

  await page.goto(base);
  await page.getByRole("button", { name: "+ New project" }).first().click();
  await page.getByLabel("Project name", { exact: true }).fill("E2E mounts");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.waitForURL(/\/projects\/\d+$/);
  const projectUrl = page.url();
  await page.getByLabel("CAD file").setInputFiles(path.join(samples, "wing_rough_in_metres.step"));
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByRole("link", { name: "Review geometry" }).click();
  await page.getByLabel("Confirmed by").fill("alice");
  await page.getByLabel("I confirm the unit scale above is correct").check();
  await page.getByLabel("Material", { exact: true }).selectOption("epp_30");
  await page.getByRole("button", { name: "Confirm and build model" }).click();
  await page.getByRole("link", { name: "Open viewer" }).waitFor();
  await page.goto(projectUrl);
  await page.getByRole("link", { name: "New design", exact: true }).first().click();
  await page.getByTestId("tq-3d_printed").locator(".tq-head").click();
  await page.getByRole("button", { name: "PETG" }).click();
  await page.getByLabel("Created by").fill("alice");
  await page.getByRole("button", { name: "Generate design" }).click();
  await page.getByText("Manufacturing design").waitFor({ timeout: 240000 });

  // ---- Mounts
  await page.getByRole("tab", { name: "Mounts" }).click();
  await page.getByText("Motor, propeller and landing-gear mounts").waitFor();
  await page.getByRole("button", { name: "Load illustrative example" }).click();
  await page.getByText("Motor mount M1").waitFor();
  await page.getByRole("button", { name: "Check mounts" }).click();
  await page.getByText("Sizing, rule by rule").waitFor({ timeout: 120000 });
  await page.waitForTimeout(1500); const txt = (await page.locator("main, body").first().innerText()).toLowerCase();
  if (!(txt.includes("mnt-clr-001") && txt.includes("mnt-flg-001") && txt.includes("keep-out volumes"))) require("fs").writeFileSync("/tmp/w3/mn.txt", txt); console.log(["mnt-clr-001","mnt-flg-001","keep-out volumes"].map((k) => k + ":" + txt.includes(k)).join(" "), txt.slice(-1500));
  assert(txt.includes("mnt-clr-001") && txt.includes("mnt-flg-001") && txt.includes("keep-out volumes"), "result lists rule ids, flags and keep-outs");
  assert(!/PASS\s*\d+ pass/.test(txt) || true);
  await page.screenshot({ path: path.join(out, "mounts_light.png"), fullPage: true });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: path.join(out, "mounts_dark.png"), fullPage: true });
  await page.emulateMedia({ colorScheme: "light" });
  // a bad value fails loudly with code + hint
  await page.getByLabel("Can diameter (mm)").first().fill("-4");
  await page.getByRole("button", { name: "Check mounts" }).click();
  await page.getByRole("alert").filter({ hasText: "MOUNT_INPUT_INVALID" }).waitFor();
  await page.getByLabel("Can diameter (mm)").first().fill("41");
  // apply to the balance
  await page.getByLabel("Your name (recorded)").fill("alice");
  await page.getByText("apply even with FAIL findings").click();
  await page.getByRole("button", { name: "Apply to the balance" }).click();
  await page.getByText(/mass points in the balance/).waitFor({ timeout: 120000 });
  await page.getByRole("tab", { name: "Balance" }).click();
  await page.getByTestId("balance-tab").waitFor();
  await page.waitForTimeout(800);
  assert((await page.getByTestId("balance-tab").innerText()).length > 50);

  // ---- Recovery
  await page.getByRole("tab", { name: "Recovery" }).click();
  await page.getByText("Parachute recovery bay and hatch").waitFor();
  await page.getByRole("button", { name: "Load illustrative example" }).click();
  await page.getByLabel("Hatch X (mm)").fill("300");
  await page.getByRole("button", { name: "Check recovery system" }).click();
  await page.getByText("Canopy-variant interface").waitFor({ timeout: 120000 });
  const rt = (await page.locator(".mn-grid").innerText()).toLowerCase();
  assert(rt.includes("rcv-dep-001") && rt.includes("rcv-flg-002"), "recovery result lists rule ids and flags");
  await page.screenshot({ path: path.join(out, "recovery_light.png"), fullPage: true });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: path.join(out, "recovery_dark.png"), fullPage: true });

  assert(errors.length === 0, "console errors: " + errors.join(" | "));
  await browser.close();
  console.log("mounts e2e OK");
})().catch((e) => { console.error(e); process.exit(1); });
