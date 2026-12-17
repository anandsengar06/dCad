// 'What next?' card (RMN-NXT-001). Usage: NODE_PATH=/opt/node-tools/node_modules node e2e/next_steps.cjs <baseUrl> <outDir>
// Needs a server that already holds at least one READY design (any e2e or the demo project leaves one). Checks the card on the advanced
// design page and in Simple mode, that it cites its rule only in the advanced view, and that the idle hint appears after the rule's limit.
const { chromium } = require("playwright");
const fs = require("fs");
const assert = require("assert");
(async () => {
  const [base, out] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const errors = []; page.on("pageerror", (e) => errors.push(String(e)));
  let did = null;
  for (const p of await (await page.request.get(base + "/api/projects")).json()) {
    const ds = await (await page.request.get(`${base}/api/projects/${p.id}/designs`)).json();
    const d = ds.find((x) => x.status === "READY" && x.method !== "assembly"); if (d) { did = d.id; break; }
  }
  assert(did, "no READY design on this server");
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  await page.goto(`${base}/designs/${did}`);
  const card = page.getByTestId("next-steps"); await card.waitFor({ timeout: 30000 });
  const txt = await card.innerText();
  assert(/What next\?/.test(txt) && /RMN-NXT-001/.test(txt) && /airworthiness/.test(txt), txt);
  await card.screenshot({ path: `${out}/advanced.png` });
  // idle hint: shorten the wait by answering the endpoint with a large idle value
  const r = await (await page.request.get(`${base}/api/designs/${did}/next-steps?idle_s=80000`)).json();
  assert(r.stuck === true && r.stuck_message, JSON.stringify(r));
  const r0 = await (await page.request.get(`${base}/api/designs/${did}/next-steps?idle_s=0`)).json();
  assert(r0.stuck === false);
  // Simple mode
  const s = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  await s.addInitScript(() => { try { localStorage.removeItem("dronecad.advanced"); } catch (e) {} });
  await s.goto(`${base}/designs/${did}`);
  await s.getByTestId("next-steps").waitFor({ timeout: 30000 });
  assert(!/RMN-NXT-001/.test(await s.getByTestId("next-steps").innerText()), "Simple mode must not show rule ids");
  await s.getByTestId("next-steps").screenshot({ path: `${out}/simple.png` });
  assert(errors.length === 0, errors.join("\n"));
  await browser.close(); console.log("E2E OK, no console errors");
})().catch((e) => { console.error("E2E FAILED", e); process.exit(1); });
