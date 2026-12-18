// E2E: viewer ground controls and the opt-in rounded-nose Fix it. Usage: node e2e/ground_nose.cjs <baseUrl> <sampleDir> <outDir> <sqliteDbFile>  (FRESH server, DRONECAD_AUTH=off)
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, samples, out, dbfile] = process.argv.slice(2);
  const browser = await chromium.launch();
  const errors = [];
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  await page.goto(base);
  const api = (p, o) => page.evaluate(async ([p, o]) => { const r = await fetch(p, o); return { s: r.status, j: await r.json().catch(() => null) }; }, [p, o]);
  const post = (p, b) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
  const pid = (await post("/api/projects", { name: "E2E ground and nose" })).j.id;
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
  // a plastic-hinge aileron (rounded nose is the default)
  const cs = [{ name: "Aileron", span_from_frac: 0.55, span_to_frac: 0.95, hinge_chord_frac: 0.5, hinge: "plastic" }];
  const r1 = await post(`/api/designs/${d0.id}/control-surfaces`, { control_surfaces: cs, created_by: "e2e" });
  assert(r1.s < 300, "cs " + JSON.stringify(r1.j));
  const d1 = await waitD(r1.j.id); assert.equal(d1.status, "READY", JSON.stringify(d1.error));
  assert((d1.summary.control_surfaces[0].nose_radius_mm || 0) > 1, "rounded nose by default");
  assert(!(await api(`/api/designs/${d1.id}/fixes`)).j.fixes.some((f) => f.kind === "round_nose"), "no nose fix on a version that already has it");
  // ground controls (view only): the viewer offers them; choosing Snap to ground keeps the page error-free
  await page.goto(`${base}/designs/${d1.id}/view`);
  const gc = page.getByTestId("ground-controls"); await gc.waitFor({ timeout: 120000 });
  const sel = gc.locator("select"); await sel.selectOption({ index: 2 }); await page.waitForTimeout(1500);
  await sel.selectOption({ index: 1 }); await page.waitForTimeout(800);
  await page.screenshot({ path: path.join(out, "ground.png") });
  // an older flat version: mark it flat in the database, then Fix it offers the rounded nose
  require("child_process").execFileSync("python3", ["-c", `import sqlite3,json,sys; c=sqlite3.connect(sys.argv[1]); o=json.loads(c.execute("select options from designs where id=?",(${d1.id},)).fetchone()[0]); o["round_nose"]=False; c.execute("update designs set options=? where id=?",(json.dumps(o),${d1.id})); sm=json.loads(c.execute("select summary from designs where id=?",(${d1.id},)).fetchone()[0]); [x.pop("nose_radius_mm",None) for x in sm["control_surfaces"]]; c.execute("update designs set summary=? where id=?",(json.dumps(sm),${d1.id})); c.commit()`, dbfile]);
  const fx = (await api(`/api/designs/${d1.id}/fixes`)).j.fixes.find((f) => f.kind === "round_nose");
  assert(fx, "the flat version is offered the rounded nose");
  await page.goto(`${base}/designs/${d1.id}`);
  await page.getByRole("tab", { name: /^validation$/i }).click(); await page.getByRole("button", { name: /^PASS \d+/ }).click();
  const btn = page.locator('[data-testid=fix-it][data-fix~="nose:round"]').first();
  await btn.waitFor({ timeout: 60000 }); await btn.click();
  await page.getByTestId("fix-sheet").waitFor(); await page.screenshot({ path: path.join(out, "nose_fix_sheet.png") });
  await page.getByRole("button", { name: /make corrected copy/i }).click();
  await page.waitForURL((u) => /\/designs\/\d+$/.test(u.pathname) && !u.pathname.endsWith("/" + d1.id), { timeout: 60000 });
  const d2 = await waitD(page.url().split("/").pop()); assert.equal(d2.status, "READY", JSON.stringify(d2.error));
  assert((d2.summary.control_surfaces[0].nose_radius_mm || 0) > 1, "the corrected copy has the rounded nose");
  assert.deepEqual(errors, []);
  await browser.close();
  console.log("ground + nose e2e passed");
})().catch((e) => { console.error(e); process.exit(1); });
