// Batch status board, end to end: the demo mini UAV assembly (samples/demo/mini_uav_assembly.step) is made with ONE assembly Make through the
// API (EXAMPLE materials imported and released first, as in e2e/shop_floor.cjs); the project gets a monthly quantity (feature 4); the shop-floor
// page is opened once and two steps are ticked for one serial (feature 6); the mould pack is checked once. Then in the browser: the "Batch
// board" link in the Simple header opens the board; every part of the Make is listed with process, material, status, per month, checks, mould and
// built columns; filters (process, status), search, sort and Clear work; the CSV link downloads the same view; Advanced shows the rule ids and the
// per-aircraft column. Checks: the rule-checked / PLACEHOLDER wording is on the page; the board changes nothing; no console errors; no
// horizontal scroll. Screenshots: desktop 1500 (dark Simple, light Advanced) and phone 390 (light and dark, full page) into <outDir>.
// Usage: node e2e/batch_board.cjs <baseUrl> <outDir>   (fresh server, auth off)
const { chromium } = require("playwright");
const assert = require("assert"); const path = require("path"); const fs = require("fs");
const INIT = (theme, adv) => `try { localStorage.setItem("theme", "${theme}"); localStorage.setItem("dronecad.advanced", "${adv ? "1" : "0"}"); } catch (e) {}`;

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
  const pid = (await api("/api/projects", json("POST", { name: "Batch board e2e" }))).id;
  const fd = new FormData();
  fd.append("file", new Blob([fs.readFileSync(path.join(repo, "samples", "demo", "mini_uav_assembly.step"))]), "mini_uav_assembly.step"); fd.append("part_hint", "auto");
  let up = await api(`/api/projects/${pid}/uploads`, { method: "POST", body: fd });
  up = await poll(() => api(`/api/uploads/${up.id}`), (u) => !["UPLOADED", "INGESTING"].includes(u.status), 300000);
  await api(`/api/uploads/${up.id}/bodies`, json("PUT", { confirmed_by: "e2e" }));
  up = await poll(() => api(`/api/uploads/${up.id}`), (u) => !["PUBLISHING", "INGESTING", "UPLOADED"].includes(u.status), 300000);
  const pv = await api(`/api/uploads/${up.id}/materials/auto-preview`, json("POST", { scope: "unassigned", replace_manual: false }));
  await api(`/api/uploads/${up.id}/materials/auto-apply`, json("POST", { scope: "unassigned", replace_manual: false, preview_hash: pv.preview_hash, confirm: true, assigned_by: "e2e" }));
  // the board before anything is made: the confirmed bodies are listed as 'not made yet'
  const b0 = await api(`/api/board?project_id=${pid}`);
  assert(b0.total > 3 && b0.rows.every((r) => r.status === "not_made"), "bodies listed as not made yet: " + JSON.stringify(b0.facets.status));
  const plan = await api(`/api/uploads/${up.id}/make-plan`);
  let d = await api(`/api/uploads/${up.id}/make`, json("POST", { confirmed_by: "e2e", plan_hash: plan.plan_hash, parts: [] }));
  d = await poll(() => api(`/api/designs/${d.id}`), (x) => x.status === "READY" || x.status === "FAILED");
  assert.equal(d.status, "READY", "assembly made: " + JSON.stringify(d.error));
  // monthly quantity (feature 4), shop floor opened once + two ticks (feature 6), mould pack checked once (cached for the board)
  await api(`/api/projects/${pid}/monthly-quantity`, json("PUT", { units_per_month: 1500, updated_by: "e2e owner" }));
  const sf = await api(`/api/designs/${d.id}/shop-floor`);
  for (const s of sf.steps.slice(0, 2)) await api(`/api/designs/${d.id}/shop-floor/ticks`, json("POST", { unit: "SN-BB-0001", step_id: s.id, done: true, by: "Dana Floor" }));
  const pack = await api(`/api/designs/${d.id}/moulding/pack`);
  const parts0 = JSON.stringify((await api(`/api/designs/${d.id}`)).parts);

  const B = await api("/api/board");                                          // fresh server: this project only (the browser shows all projects)
  assert.equal(B.total, B.count);
  assert(B.rows.length >= d.parts.length, `every design part listed: ${B.rows.length} rows, ${d.parts.length} parts`);
  for (const p of d.parts) assert(B.rows.some((r) => r.part_no === p.part_no && r.design_id === d.id), "part on the board " + p.part_no);
  const made = B.rows.filter((r) => r.design_id === d.id && r.status !== "failed");
  assert(made.every((r) => r.status === "ready" && r.aircraft_per_month === 1500 && r.parts_per_month === r.qty_per_aircraft * 1500), "monthly quantity from the project");
  const dd = B.designs.find((x) => x.id === d.id);
  assert.equal(dd.shop.units, 1); assert.equal(dd.shop.steps_total, sf.total); assert.equal(dd.shop.complete, 0);
  const moulded = made.filter((r) => ["epp_mould", "injection_mould", "composite"].includes(r.process));
  for (const r of moulded) assert(r.mould !== "not_checked", "mould status from the cached pack " + r.part_no + " " + r.mould);
  for (const r of made.filter((x) => x.fail || x.warn)) assert(r.check_rule_ids.length + r.other_checks.length > 0, "every FAIL/WARN traceable (rule id, or the check name when it is not from a rule) " + r.part_no);
  const procs = Object.entries(B.facets.process).filter(([, n]) => n > 0).map(([k]) => k);
  const result = { design: d.id, rows: B.total, processes: B.facets.process, mould_pack: pack.status, attention: B.facets.attention };

  const b = await chromium.launch();
  const errors = [];
  const watch = (p) => { p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); }); };
  const noHScroll = async (p, what) => {
    const sw = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(sw <= 1, `no horizontal scroll (${what}): ${sw}`);
  };
  const rowCount = (p) => p.getByTestId("bb-row").count();
  const waitRows = async (p, n) => p.waitForFunction((x) => document.querySelectorAll('[data-testid="bb-row"]').length === x, n, { timeout: 60000 });

  // ---- Simple mode, dark, 1500: header link -> board, filters, search, sort, CSV
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } });
  await ctx.addInitScript(INIT("dark", false));
  const p = await ctx.newPage(); watch(p);
  await p.goto(base + "/");
  await p.getByTestId("nav-board").click();
  await p.waitForURL(/\/board/);
  await p.getByTestId("batch-board").waitFor({ timeout: 120000 });
  await p.getByTestId("bb-table").waitFor({ timeout: 120000 });
  await waitRows(p, B.total);
  assert.match(await p.getByTestId("rule-note").textContent(), /not a structural analysis[\s\S]*airworthiness[\s\S]*PLACEHOLDER/);
  assert.match(await p.getByTestId("bb-note").textContent(), /read-only[\s\S]*not set/);
  assert.equal(await p.locator(".bb-rules").count(), 0, "Simple mode shows no rule-id lists");
  assert.match(await p.locator(`[data-part="${made[0].part_no}"]`).textContent(), /1,500|[\d,]+ a month/);
  // process filter
  const pick = procs.find((k) => k !== "bought") ?? procs[0];
  await p.getByTestId("bb-process").selectOption(pick);
  await p.waitForURL(new RegExp(`process=${pick}`));
  await waitRows(p, B.facets.process[pick]);
  assert((await p.locator('[data-testid="bb-row"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-process")))).every((x) => x === pick), "process filter");
  // CSV of the filtered view
  const href = await p.getByTestId("bb-csv").getAttribute("href");
  assert(href.includes("format=csv") && href.includes(`process=${pick}`), "CSV keeps the filters: " + href);
  const csv = await (await fetchRetry(base + href)).text();
  assert(csv.startsWith("project,file,version,part_no,name,process"), "CSV header");
  assert.equal(csv.trim().split("\n").filter((l) => l && !l.startsWith('"#') && !l.startsWith("#")).length - 1, B.facets.process[pick], "CSV rows = filtered rows");
  // status filter + search + clear
  await p.getByTestId("bb-process").selectOption("");
  await p.getByTestId("bb-status").selectOption("ready");
  await waitRows(p, B.facets.status.ready);
  await p.getByTestId("bb-status").selectOption("");
  await p.getByTestId("bb-search").fill(made[0].part_no);
  await p.waitForURL(/q=/);
  await p.waitForFunction((pn) => [...document.querySelectorAll('[data-testid="bb-row"]')].every((e) => (e.textContent ?? "").toLowerCase().includes(pn.toLowerCase())), made[0].part_no, { timeout: 60000 });
  assert(await rowCount(p) >= 1);
  await p.getByTestId("bb-clear").click();
  await waitRows(p, B.total);
  await p.getByTestId("bb-sort").selectOption("monthly");
  await p.waitForURL(/sort=monthly/);
  await p.waitForTimeout(400);
  const firstPart = await p.getByTestId("bb-row").first().getAttribute("data-part");
  const top = [...B.rows].sort((x, y) => (y.parts_per_month ?? -1) - (x.parts_per_month ?? -1))[0];
  assert.equal((B.rows.find((r) => r.part_no === firstPart) ?? {}).parts_per_month, top.parts_per_month, "most per month first");
  await p.getByTestId("bb-sort").selectOption("part");
  await waitRows(p, B.total);
  await noHScroll(p, "dark 1500 simple");
  await p.screenshot({ path: path.join(out, "batch-board-1500-dark-simple.png") });
  await ctx.close();

  // ---- Advanced, light, 1500: rule ids and per-aircraft column
  const cA = await b.newContext({ viewport: { width: 1500, height: 950 } });
  await cA.addInitScript(INIT("light", true));
  const pa = await cA.newPage(); watch(pa);
  await pa.goto(base + "/board");
  await pa.getByTestId("bb-table").waitFor({ timeout: 120000 });
  await waitRows(pa, B.total);
  assert(await pa.getByRole("columnheader", { name: "Per aircraft" }).isVisible(), "Advanced: per-aircraft column");
  const ruleRows = B.rows.filter((r) => r.check_rule_ids.length || r.mould_rule_ids.length).length;
  if (ruleRows) assert(await pa.locator(".bb-rules code").count() > 0, "Advanced shows rule ids");
  assert(await pa.getByTestId("nav-board").isVisible(), "Advanced header has the board link");
  await noHScroll(pa, "light 1500 advanced");
  await pa.screenshot({ path: path.join(out, "batch-board-1500-light-advanced.png") });
  await cA.close();

  // ---- phone 390, light and dark (Simple): cards, no horizontal scroll, full page
  for (const theme of ["light", "dark"]) {
    const cx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    await cx.addInitScript(INIT(theme, false));
    const q = await cx.newPage(); watch(q);
    await q.goto(base + "/board?status=ready");
    await q.getByTestId("bb-table").waitFor({ timeout: 120000 });
    await waitRows(q, B.facets.status.ready);
    await q.waitForTimeout(300);
    await noHScroll(q, `${theme} 390`);
    assert.equal(await q.locator(".bb-table thead").isVisible(), false, "phone: cards, no table header");
    const sel = await q.getByTestId("bb-process").boundingBox();
    assert(sel && sel.height >= 44, "big touch target: " + JSON.stringify(sel));
    await q.screenshot({ path: path.join(out, `batch-board-390-${theme}.png`), fullPage: true });
    await cx.close();
  }
  await b.close();
  // read-only: the board changed nothing
  assert.equal(JSON.stringify((await api(`/api/designs/${d.id}`)).parts), parts0, "the board never changes the design");
  assert.equal((await api(`/api/designs/${d.id}/shop-floor/ticks?unit=SN-BB-0001`)).history.length, 2, "no tick added by the board");
  assert.equal(errors.length, 0, errors.join("\n"));
  console.log("batch board OK", JSON.stringify(result));
})().catch((e) => { console.error(e); process.exit(1); });
