// Shop-floor mode, end to end: the demo mini UAV assembly (samples/demo/mini_uav_assembly.step) is made with ONE assembly Make through the
// API (EXAMPLE materials imported and released first, as in e2e/assembly_make.cjs), then in the browser (Simple mode): the "Shop floor" button
// on the result opens the picture steps; a serial number and a name are typed; three steps are ticked and one unticked; the page is reloaded
// and the ticks are still there (server-side, append-only history). Checks: every step shows a picture, parts with quantities, a "Why?" with
// its rule id; the rule-checked / PLACEHOLDER wording is on the page; no console errors; no horizontal scroll.
// Screenshots: dark 1500, light 1500, light 390 (full page at 390 px) into <outDir>.
// Usage: node e2e/shop_floor.cjs <baseUrl> <outDir>   (fresh server, auth off)
const { chromium } = require("playwright");
const assert = require("assert"); const path = require("path"); const fs = require("fs");
const ARGS = ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];
const INIT = (theme) => `try { localStorage.setItem("theme", "${theme}"); } catch (e) {}`;

(async () => {
  const [base, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const repo = path.resolve(__dirname, "..", "..");
  const fetchRetry = async (url, init) => { for (let i = 0; ; i++) { try { return await fetch(url, init); } catch (e) { if (i >= 4) throw e; await new Promise((r) => setTimeout(r, 2000)); } } };
  const api = async (p, init) => { const r = await fetchRetry(base + p, init); const t = await r.text(); if (!r.ok) throw new Error(`${p}: ${r.status} ${t.slice(0, 400)}`); return JSON.parse(t); };
  const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const poll = async (fn, ok, ms = 900000) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (ok(v)) return v; if (Date.now() - t0 > ms) throw new Error("timeout " + JSON.stringify(v).slice(0, 300)); await new Promise((r) => setTimeout(r, 1500)); } };

  // ---- EXAMPLE materials (illustrative values, not datasheet data), released for the test
  const fd0 = new FormData(); fd0.append("file", new Blob([fs.readFileSync(path.join(repo, "samples", "demo", "EXAMPLE_materials.csv"))]), "EXAMPLE_materials.csv");
  fd0.append("source_note", "EXAMPLE values from samples/demo (e2e test, illustrative, not datasheet data)"); fd0.append("imported_by", "importer"); fd0.append("dry_run", "false");
  const imp = await fetchRetry(base + "/api/materials/import", { method: "POST", body: fd0 }); assert(imp.ok, "import " + imp.status);
  for (const m of (await api("/api/materials")).library ?? []) await api(`/api/materials/${m.id}/release`, json("POST", { released_by: "releaser", note: "Checked: EXAMPLE values only, for the e2e test" }));
  // ---- the demo assembly: upload, confirm the bodies, suggested materials, ONE Make
  const pid = (await api("/api/projects", json("POST", { name: "Shop floor e2e" }))).id;
  const fd = new FormData();
  fd.append("file", new Blob([fs.readFileSync(path.join(repo, "samples", "demo", "mini_uav_assembly.step"))]), "mini_uav_assembly.step"); fd.append("part_hint", "auto");
  let up = await api(`/api/projects/${pid}/uploads`, { method: "POST", body: fd });
  up = await poll(() => api(`/api/uploads/${up.id}`), (u) => !["UPLOADED", "INGESTING"].includes(u.status), 300000);
  await api(`/api/uploads/${up.id}/bodies`, json("PUT", { confirmed_by: "e2e" }));
  up = await poll(() => api(`/api/uploads/${up.id}`), (u) => !["PUBLISHING", "INGESTING", "UPLOADED"].includes(u.status), 300000);
  const pv = await api(`/api/uploads/${up.id}/materials/auto-preview`, json("POST", { scope: "unassigned", replace_manual: false }));
  await api(`/api/uploads/${up.id}/materials/auto-apply`, json("POST", { scope: "unassigned", replace_manual: false, preview_hash: pv.preview_hash, confirm: true, assigned_by: "e2e" }));
  const plan = await api(`/api/uploads/${up.id}/make-plan`);
  let d = await api(`/api/uploads/${up.id}/make`, json("POST", { confirmed_by: "e2e", plan_hash: plan.plan_hash, parts: [] }));
  d = await poll(() => api(`/api/designs/${d.id}`), (x) => x.status === "READY" || x.status === "FAILED");
  assert.equal(d.status, "READY", "assembly made: " + JSON.stringify(d.error));
  assert.equal(d.method, "assembly");
  const sf = await api(`/api/designs/${d.id}/shop-floor`);
  assert(sf.total >= 5, "steps: " + sf.total);
  for (const s of sf.steps) assert(s.rule_ids.length && s.rule_id, "rule id on every step " + s.id);
  const result = { design: d.id, steps: sf.total, stations: [...new Set(sf.steps.map((s) => s.station.code))] };

  const b = await chromium.launch({ args: ARGS });
  const errors = [];
  const watch = (p) => { p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); }); };
  const noHScroll = async (p, what) => {
    const sw = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(sw <= 1, `no horizontal scroll (${what}): ${sw}`);
  };
  // ---- Simple mode result -> Shop floor -> tick, untick, reload
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } });
  await ctx.addInitScript(INIT("dark"));
  const p = await ctx.newPage(); watch(p);
  await p.goto(`${base}/designs/${d.id}`);
  await p.getByTestId("simple-result").waitFor({ timeout: 120000 });
  await p.getByTestId("shop-floor-btn").click();
  await p.waitForURL(/\/designs\/\d+\/shop-floor/);
  await p.getByTestId("shop-floor").waitFor({ timeout: 300000 });
  assert.equal(await p.getByTestId("sf-step").count(), sf.total, "one card per step");
  // exploded view of the whole assembly: opens, shows a 3D canvas, the slider moves the parts apart (view only)
  await p.getByTestId("sf-explode").locator("summary").click();
  await p.getByTestId("sf-explode").locator("canvas").waitFor({ timeout: 120000 });
  await p.getByTestId("sf-explode-slider").fill("0.8"); await p.waitForTimeout(1500);
  await p.getByTestId("sf-explode").screenshot({ path: path.join(out, "explode.png") });
  await p.getByTestId("sf-explode").locator("summary").click();
  assert.match(await p.getByTestId("rule-note").textContent(), /not a structural analysis[\s\S]*airworthiness[\s\S]*PLACEHOLDER/);
  assert.match(await p.getByTestId("sf-placeholder").textContent(), /PLACEHOLDER/);
  assert.match(await p.getByTestId("sf-state").textContent(), /Not released/);
  assert.equal(await p.getByTestId(`sf-tick-${sf.steps[0].id}`).isDisabled(), true, "no ticking before a unit is opened");
  // the first pictures are drawn (WebGL, the same preview renderer as the part thumbnails)
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="sf-pic"][data-state="ok"] img').length >= 2, null, { timeout: 180000 });
  // the Why? of the first step names its rule id
  const why = p.getByTestId("sf-why").first();
  await why.locator("summary").click();
  assert((await why.textContent()).includes(sf.steps[0].rule_id), "Why? shows the rule id");
  // parts with quantities on a step that has parts
  const withParts = sf.steps.find((s) => s.parts.length);
  assert.match(await p.locator(`[data-step="${withParts.id}"] .sf-parts`).textContent(), /\d+ x/);
  // checklist: name + serial
  await p.getByTestId("sf-name").fill("Dana Floor");
  await p.getByTestId("sf-unit").fill("-bad");
  assert(await p.getByTestId("sf-open").isDisabled(), "a bad serial is refused before it is sent");
  await p.getByTestId("sf-unit").fill("SN-E2E-0001");
  await p.getByTestId("sf-open").click();
  await p.waitForURL(/unit=SN-E2E-0001/);
  await p.waitForFunction(() => /0 of \d+ steps done/.test(document.querySelector('[data-testid="sf-count"]')?.textContent ?? ""), null, { timeout: 60000 });
  const ids = sf.steps.slice(0, 4).map((s) => s.id);
  for (const id of ids.slice(0, 3)) {
    await p.getByTestId(`sf-tick-${id}`).click();
    await p.waitForFunction((x) => document.querySelector(`[data-step="${x}"]`)?.getAttribute("data-done") === "1", id, { timeout: 60000 });
  }
  assert.match(await p.getByTestId("sf-count").textContent(), new RegExp(`3 of ${sf.total} steps done`));
  await p.getByTestId(`sf-tick-${ids[1]}`).click();                                     // untick: recorded, not erased
  await p.waitForFunction((x) => document.querySelector(`[data-step="${x}"]`)?.getAttribute("data-done") === "0", ids[1], { timeout: 60000 });
  await p.getByTestId(`sf-tick-${ids[3]}`).click();
  await p.waitForFunction((x) => document.querySelector(`[data-step="${x}"]`)?.getAttribute("data-done") === "1", ids[3], { timeout: 60000 });
  // reload: the ticks come back from the server
  await p.reload();
  await p.getByTestId("shop-floor").waitFor({ timeout: 300000 });
  await p.waitForFunction((n) => (document.querySelector('[data-testid="sf-count"]')?.textContent ?? "").startsWith("3 of " + n), sf.total, { timeout: 60000 });
  for (const [id, v] of [[ids[0], "1"], [ids[1], "0"], [ids[2], "1"], [ids[3], "1"]]) assert.equal(await p.locator(`[data-step="${id}"]`).getAttribute("data-done"), v, "after reload " + id);
  assert.match(await p.locator(`[data-step="${ids[0]}"] [data-testid="sf-who"]`).textContent(), /Done by Dana Floor/);
  assert.match(await p.locator(`[data-step="${ids[1]}"] [data-testid="sf-who"]`).textContent(), /Unticked by Dana Floor/);
  const tk = await api(`/api/designs/${d.id}/shop-floor/ticks?unit=SN-E2E-0001`);
  assert.equal(tk.history.length, 5, "append-only: 4 ticks + 1 untick"); assert.equal(tk.done, 3);
  await p.getByTestId("sf-history").locator("summary").click();
  assert.match(await p.getByTestId("sf-history").textContent(), /Unticked/);
  await noHScroll(p, "dark 1500");
  const shot = sf.steps.find((s) => s.station.code !== "KIT" && s.parts.length) ?? withParts;     // a real assembly step with its parts in gold
  await p.locator(`[data-step="${shot.id}"]`).scrollIntoViewIfNeeded();
  await p.waitForFunction((x) => document.querySelector(`[data-step="${x}"] [data-testid="sf-pic"]`)?.getAttribute("data-state") === "ok", shot.id, { timeout: 180000 });
  await p.evaluate((x) => document.querySelector(`[data-step="${x}"]`).scrollIntoView({ block: "start" }), shot.id);
  await p.evaluate(() => window.scrollBy(0, -90));
  await p.waitForTimeout(300);
  await p.screenshot({ path: path.join(out, "shop-floor-1500-dark.png") });
  // print view: the browser print media hides the controls, every step stays
  await p.emulateMedia({ media: "print" });
  assert.equal(await p.getByTestId("sf-check").isVisible(), false, "controls hidden in print");
  assert.equal(await p.getByTestId("sf-step").count(), sf.total);
  await p.screenshot({ path: path.join(out, "shop-floor-print.png") });
  await p.emulateMedia({ media: "screen" });
  // the design was not changed by ticking
  const d2 = await api(`/api/designs/${d.id}`);
  assert.equal(JSON.stringify(d2.parts), JSON.stringify(d.parts), "ticking never changes the design");
  assert.equal(d2.state, d.state);
  await ctx.close();

  // ---- light 1500 and light 390 (full page), no horizontal scroll
  for (const [theme, width] of [["light", 1500], ["light", 390]]) {
    const cx = await b.newContext({ viewport: { width, height: width < 500 ? 844 : 950 }, deviceScaleFactor: width < 500 ? 2 : 1 });
    await cx.addInitScript(INIT(theme));
    const q = await cx.newPage(); watch(q);
    await q.goto(`${base}/designs/${d.id}/shop-floor?unit=SN-E2E-0001`);
    await q.getByTestId("shop-floor").waitFor({ timeout: 300000 });
    await q.waitForFunction((n) => (document.querySelector('[data-testid="sf-count"]')?.textContent ?? "").startsWith("3 of " + n), sf.total, { timeout: 60000 });
    await q.waitForFunction(() => document.querySelectorAll('[data-testid="sf-pic"][data-state="ok"] img').length >= 2, null, { timeout: 180000 });
    await q.waitForTimeout(500);
    await noHScroll(q, `${theme} ${width}`);
    if (width < 500) {
      const tb = await q.getByTestId(`sf-tick-${ids[4] ?? ids[0]}`).boundingBox();
      assert(tb && tb.height >= 44, "tick button is a big touch target: " + JSON.stringify(tb));
    }
    await q.screenshot({ path: path.join(out, `shop-floor-${width}-${theme}.png`), fullPage: width < 500 });
    await cx.close();
  }
  await b.close();
  assert.equal(errors.length, 0, errors.join("\n"));
  console.log("shop floor OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
