// Simple mode, multi-body file: drop -> list with tick boxes -> material suggestion (preview, then 'Use suggested materials') -> Looks right -> summary.
// Usage: node e2e/simple_assembly.cjs <baseUrl> <assembly.step> <outDir>   (fresh server; samples/demo/mini_uav_assembly.step)
const { chromium } = require("playwright");
const assert = require("assert"); const path = require("path"); const fs = require("fs");
(async () => {
  const [base, file, out] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = []; const p = await b.newPage({ viewport: { width: 1400, height: 900 } });
  p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await p.goto(base); await p.getByTestId("simple-home").waitFor();
  await p.getByTestId("file-input").setInputFiles(file);
  await p.getByTestId("simple-assembly").waitFor({ timeout: 300000 });
  await p.getByTestId("body-row").first().waitFor();
  const n = await p.getByTestId("body-row").count();
  assert(n >= 10, "bodies listed: " + n);
  const before = await p.getByTestId("body-list").locator("h2").textContent();
  await p.getByRole("checkbox").nth(1).uncheck();
  const after = await p.getByTestId("body-list").locator("h2").textContent();
  assert.notEqual(before, after, "unticking changes the count");
  await p.getByTestId("mat-suggest").waitFor();
  await p.waitForTimeout(1500);
  await p.screenshot({ path: path.join(out, "asm_confirm.png"), fullPage: true });
  const hasSuggest = await p.getByTestId("use-materials").count();
  if (hasSuggest) { await p.getByTestId("use-materials").click(); await p.getByTestId("mat-msg").waitFor(); }
  await p.getByTestId("looks-right").click();
  await p.getByTestId("simple-assembly-summary").waitFor({ timeout: 300000 });
  assert((await p.getByText("not a structural analysis", { exact: false }).count()) >= 1);
  await p.screenshot({ path: path.join(out, "asm_summary.png"), fullPage: true });
  assert.equal(errors.length, 0, errors.join("\n")); await b.close(); console.log("simple assembly OK, bodies", n, "suggestion button", !!hasSuggest);
})().catch((e) => { console.error(e); process.exit(1); });
