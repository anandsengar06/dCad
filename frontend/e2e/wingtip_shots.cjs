// Screenshots of the Wingtip tab (blended winglet picked, cruise table, Make the tip by on EPP). Usage: node e2e/wingtip_shots.cjs <baseUrl> <sampleDir> <outDir>
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 3400 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); localStorage.setItem("theme", "dark"); } catch (e) {} });
  await page.goto(base);
  const api = (p, o) => page.evaluate(async ([p, o]) => { const r = await fetch(p, o); return { s: r.status, j: await r.json().catch(() => null) }; }, [p, o]);
  const post = (p, b) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
  const pid = (await post("/api/projects", { name: "Winglet demo wing" })).j.id;
  const uid = await page.evaluate(async ([pid, bytes]) => {
    const fd = new FormData(); fd.append("file", new Blob([new Uint8Array(bytes)]), "wing_rough.step"); fd.append("part_hint", "wing");
    return (await (await fetch(`/api/projects/${pid}/uploads`, { method: "POST", body: fd })).json()).id;
  }, [pid, [...fs.readFileSync(path.join(samples, "wing_rough.step"))]]);
  for (let i = 0; i < 120; i++) { const u = (await api(`/api/uploads/${uid}`)).j; if (u && !["QUEUED", "INGESTING", "UPLOADED"].includes(u.status)) break; await page.waitForTimeout(1000); }
  const c = await post(`/api/uploads/${uid}/confirm`, { part_class: "wing", unit_scale: 1, accept_unit_scale: true, confirmed_by: "e2e" });
  assert(c.s < 300, "confirm failed " + JSON.stringify(c.j));
  for (let i = 0; i < 120; i++) { const u = (await api(`/api/uploads/${uid}`)).j; if (u && u.status !== "PUBLISHING") break; await page.waitForTimeout(1000); }
  const waitD = async (id) => { for (let i = 0; i < 600; i++) { const d = (await api(`/api/designs/${id}`)).j; if (d.status === "READY" || d.status === "FAILED") return d; await page.waitForTimeout(2000); } throw new Error("design timeout"); };
  const wingtipTab = async (id) => { await page.goto(`${base}/designs/${id}`); await page.getByRole("tab", { name: /wingtip/i }).click(); await page.getByTestId("wingtip-tab").waitFor(); };

  // 1) printed wing: cards, cruise table, pick the blended winglet
  const d0 = (await post(`/api/uploads/${uid}/designs`, { method: "print", printer_id: "bambu_h2s", material_id: "petg", created_by: "e2e" })).j;
  assert(d0.id, "design not created: " + JSON.stringify(d0)); assert.equal((await waitD(d0.id)).status, "READY");
  await wingtipTab(d0.id);
  await page.getByTestId("tip-aero-table").waitFor({ timeout: 240000 });
  await page.getByTestId("wingtip-tab").screenshot({ path: `${out}/wingtip-picker-dark.png` });
  await page.getByTestId("tip-pick-blended").click();
  await page.waitForURL((u) => /\/designs\/\d+$/.test(u.pathname) && !u.pathname.endsWith("/" + d0.id), { timeout: 60000 });
  const id1 = page.url().split("/").pop();
  assert.equal((await waitD(id1)).status, "READY");
  await wingtipTab(id1);
  await page.getByTestId("wingtip-current").waitFor();
  await page.getByTestId("wingtip-tab").screenshot({ path: `${out}/wingtip-chosen-dark.png` });

  // 2) EPP moulded wing: Make the tip by
  const d2 = (await post(`/api/uploads/${uid}/designs`, { method: "epp_moulded", technique_id: "epp_moulded", volume_per_month: 1500, created_by: "e2e" })).j;
  assert(d2.id, "epp design not created: " + JSON.stringify(d2)); assert.equal((await waitD(d2.id)).status, "READY");
  await wingtipTab(d2.id);
  await page.getByTestId("tip-make").waitFor();
  await page.getByTestId("tip-aero-table").waitFor({ timeout: 240000 });
  await page.getByTestId("wingtip-tab").screenshot({ path: `${out}/wingtip-make-by-dark.png` });

  assert.deepStrictEqual(errors, [], "no page errors");
  await browser.close();
  console.log("wingtip shots OK");
})().catch((e) => { console.error(e); process.exit(1); });
