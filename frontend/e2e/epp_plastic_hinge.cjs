// E2E: choose plastic hinges in the Control surfaces tab of an EPP moulded wing. Usage: node e2e/epp_plastic_hinge.cjs <baseUrl> <sampleDir> <outDir>
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  const browser = await chromium.launch();
  const errors = [];
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  await page.goto(base);
  const api = (p, o) => page.evaluate(async ([p, o]) => { const r = await fetch(p, o); return { s: r.status, j: await r.json().catch(() => null) }; }, [p, o]);
  const post = (p, b) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
  const pid = (await post("/api/projects", { name: "E2E EPP plastic hinges" })).j.id;
  const uid = await page.evaluate(async ([pid, bytes]) => {
    const fd = new FormData(); fd.append("file", new Blob([new Uint8Array(bytes)]), "wing_rough.step"); fd.append("part_hint", "wing");
    return (await (await fetch(`/api/projects/${pid}/uploads`, { method: "POST", body: fd })).json()).id;
  }, [pid, [...fs.readFileSync(path.join(samples, "wing_rough.step"))]]);
  const waitUp = async () => { for (let i = 0; i < 120; i++) { const u = (await api(`/api/uploads/${uid}`)).j; if (u && !["QUEUED", "INGESTING", "UPLOADED"].includes(u.status)) return u; await page.waitForTimeout(1000); } throw new Error("ingest timeout"); };
  const up = await waitUp();
  const c = await post(`/api/uploads/${uid}/confirm`, { part_class: "wing", unit_scale: 1, accept_unit_scale: true, confirmed_by: "e2e", material_id: "epp_30" });
  assert(c.s < 300, "confirm failed " + JSON.stringify(c.j));
  for (let i = 0; i < 120; i++) { const u = (await api(`/api/uploads/${uid}`)).j; if (u && u.status !== "PUBLISHING") break; await page.waitForTimeout(1000); }
  const d0 = (await post(`/api/uploads/${uid}/designs`, { method: "epp_moulded", technique_id: "epp_moulded", volume_per_month: 3000, created_by: "e2e" })).j;
  const waitD = async (id) => { for (let i = 0; i < 600; i++) { const d = (await api(`/api/designs/${id}`)).j; if (d.status === "READY" || d.status === "FAILED") return d; await page.waitForTimeout(2000); } throw new Error("design timeout"); };
  assert(d0.id, "design not created: " + JSON.stringify(d0)); assert.equal((await waitD(d0.id)).status, "READY");
  await page.goto(`${base}/designs/${d0.id}`);
  await page.getByRole("tab", { name: /control surfaces/i }).click();
  await page.getByTestId("cs-epp-hinge-choice").waitFor();
  await page.getByLabel("Hinge type").selectOption("plastic");
  assert((await page.getByTestId("cs-epp-hinge-choice").innerText()).includes("EPP-HNG-001"), "the choice names the rule");
  await page.getByLabel("Hinge chord percent").fill("50");
  await page.getByRole("button", { name: "Generate & check" }).last().click();
  await page.waitForURL((u) => /\/designs\/\d+$/.test(u.pathname) && !u.pathname.endsWith("/" + d0.id));
  const id = page.url().split("/").pop();
  const d1 = await waitD(id);
  assert.equal(d1.status, "READY", JSON.stringify(d1.error));
  const cs = d1.summary.control_surfaces[0];
  assert.equal(cs.hinge_type, "plastic"); assert(cs.hinges >= 2, "at least two hinges");
  assert(d1.parts.filter((p) => /-CS01-HNG\d+$/.test(p.part_no)).length === cs.hinges, "one purchased hinge part per hinge");
  assert(!d1.parts.some((p) => p.features.some((f) => f.kind === "tape_hinge")), "no tape hinge");
  await page.goto(`${base}/designs/${id}`);
  await page.getByRole("tab", { name: /control surfaces/i }).click();
  await page.getByText(/plastic hinges x\d/i).first().waitFor();
  await page.screenshot({ path: path.join(out, "epp_plastic_hinge_tab.png"), fullPage: true });
  assert.deepEqual(errors, []);
  await browser.close();
  console.log("epp plastic hinge e2e passed");
})().catch((e) => { console.error(e); process.exit(1); });
