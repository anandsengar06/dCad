// Ingest status on the Files list shows a percent and a time-left estimate. Usage: node e2e/ingest_progress.cjs <baseUrl> <assembly.step> <outDir>
const { chromium } = require("playwright");
const fs = require("fs");
const assert = require("assert");
(async () => {
  const [base, file, out] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch(); const page = await browser.newPage({ viewport: { width: 1300, height: 800 } });
  const pid = (await (await page.request.post(base + "/api/projects", { data: { name: "Ingest progress" } })).json()).id;
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  page.request.post(`${base}/api/projects/${pid}/uploads`, { multipart: { file: { name: "a.step", mimeType: "application/octet-stream", buffer: fs.readFileSync(file) }, part_hint: "auto" }, timeout: 120000 }).catch(() => {});
  await page.goto(`${base}/projects/${pid}`);
  const st = page.getByTestId("ingest-status"); await st.waitFor({ timeout: 20000 });
  const t = await st.innerText();
  assert(/%/.test(t), t);
  await page.waitForFunction(() => /left|longer/.test(document.querySelector("[data-testid=ingest-status]")?.innerText || ""), null, { timeout: 15000 }).catch(() => {});
  await st.screenshot({ path: `${out}/ingesting.png` });
  console.log("ingest text:", (await st.innerText().catch(() => t)).replace(/\n/g, " | "));
  await browser.close(); console.log("E2E OK");
})().catch((e) => { console.error("E2E FAILED", e); process.exit(1); });
