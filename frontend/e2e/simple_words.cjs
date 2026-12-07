// Counts the words and buttons a person has to read on each Simple screen (home, confirm card, result card), for the before/after table in
// docs/SIMPLE_MODE.md. Usage: NODE_PATH=/opt/node-tools/node_modules node e2e/simple_words.cjs <baseUrl> <samplesDir> <outDir>   (fresh server)
const { chromium } = require("playwright"); const path = require("path"); const fs = require("fs");
const words = (t) => t.replace(/\s+/g, " ").trim().split(" ").filter(Boolean).length;
(async () => {
  const [base, samples, out] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } }); const p = await ctx.newPage();
  const res = {};
  const count = async (name, sel) => {
    const r = await p.evaluate((s) => { const el = document.querySelector(s); const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden"; };
      const clone = el.innerText; const btns = [...el.querySelectorAll("button, a.btn, a[href], summary, [role=button]")].filter(vis).length; return { text: clone, controls: btns }; }, sel);
    res[name] = { words: words(r.text), controls: r.controls };
  };
  await p.goto(base); await p.waitForSelector('[data-testid="simple-home"]');
  await p.waitForTimeout(800);
  await count("home_empty", '[data-testid="simple-home"]');
  await p.getByTestId("file-input").setInputFiles(path.join(samples, "cad", "wing_rough_in_metres.step"));
  await p.getByTestId("simple-confirm").waitFor({ timeout: 120000 }); await p.waitForTimeout(2500);
  await count("confirm_card", ".ws-right");
  await p.getByTestId("looks-right").click();
  await p.getByTestId("simple-result").waitFor({ timeout: 600000 }); await p.waitForTimeout(1500);
  await count("result_card", ".ws-right");
  await p.goto(base); await p.waitForSelector('[data-testid="simple-home"]'); await p.waitForTimeout(800);
  await count("home_with_project", '[data-testid="simple-home"]');
  console.log(JSON.stringify(res, null, 1)); fs.writeFileSync(path.join(out, "words.json"), JSON.stringify(res, null, 1)); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
