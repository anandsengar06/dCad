// End-to-end: pass / review / fail counts include the balance (CG) checks on every screen (design + balance).
// Usage: node e2e/balance_counts.cjs <baseUrl> <outDir>     (run from frontend/; needs samples/cad/wing_rough.step)
// Setup through the API (master project, wing sub-project, upload + confirm, one printed design, an aft battery so BAL-CG-001 FAILs),
// then checks the Dashboard card / pipeline, the project's Designs table, the organisation tree and the 3D viewer against
// GET /api/designs/{id} (stored findings + balance_check findings), in dark and light, with screenshots.
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

const CAD = path.join(__dirname, "..", "..", "samples", "cad", "wing_rough.step");

(async () => {
  const [base, out] = process.argv.slice(2);
  if (!base || !out) { console.error("usage: node e2e/balance_counts.cjs <baseUrl> <outDir>"); process.exit(2); }
  fs.mkdirSync(out, { recursive: true });
  const j = async (method, url, body) => {
    const r = await fetch(base + url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const t = await r.text();
    if (!r.ok) throw new Error(`${method} ${url}: ${r.status} ${t}`);
    return t ? JSON.parse(t) : null;
  };
  // poll; a dropped connection while the generator threads keep the server busy is retried, any other error is thrown
  const wait = async (fn, ms = 15 * 60 * 1000) => { const t0 = Date.now(); for (;;) { let v = null; try { v = await fn(); } catch (e) { if (!/fetch failed/.test(String(e))) throw e; } if (v) return v; if (Date.now() - t0 > ms) throw new Error("timeout"); await new Promise((r) => setTimeout(r, 2000)); } };
  const tag = Date.now().toString(36).slice(-4).toUpperCase();

  // ---- data
  const master = await j("POST", "/api/projects", { name: "Trainer (balance counts E2E)", kind: "master" });
  const pr = await j("POST", "/api/projects", { name: `Wing ${tag}`, parent_id: master.id, code: "WNG" });
  const fd = new FormData();
  fd.append("file", new Blob([fs.readFileSync(CAD)]), "wing_rough.step"); fd.append("part_hint", "auto");
  let up = await (await fetch(`${base}/api/projects/${pr.id}/uploads`, { method: "POST", body: fd })).json();
  up = await wait(async () => { const u = await j("GET", `/api/uploads/${up.id}`); return u.status === "AWAITING_CONFIRMATION" ? u : u.status === "FAILED" ? (() => { throw new Error(JSON.stringify(u.error)); })() : null; });
  const a = up.ingest.analysis;
  await j("POST", `/api/uploads/${up.id}/confirm`, { part_class: a.part_class, unit_scale: a.unit_scale, accept_unit_scale: a.unit_needs_confirmation, confirmed_by: "alice", material_id: "pla" });
  await wait(async () => (await j("GET", `/api/uploads/${up.id}`)).status === "READY");
  let d = await j("POST", `/api/uploads/${up.id}/designs`, { method: "print", created_by: "alice" });
  console.log("design", d.id, "queued");
  d = await wait(async () => { const x = await j("GET", `/api/designs/${d.id}`); if (x.status === "FAILED") throw new Error(JSON.stringify(x.error)); return x.status === "READY" ? x : null; });
  const cg = d.balance_check;
  await j("PUT", `/api/designs/${d.id}/point-masses`, { point_masses: [{ name: "Battery", mass_g: 1500, x_mm: 400, y_mm: 0, z_mm: 0 }], updated_by: "alice" });
  d = await j("GET", `/api/designs/${d.id}`);
  const want = { PASS: 0, WARN: 0, FAIL: 0 };
  for (const f of [...d.findings, ...(d.balance_check?.findings ?? [])]) want[f.status]++;
  const bfail = (d.balance_check?.findings ?? []).filter((f) => f.status === "FAIL");
  console.log("design + balance", want, "balance before battery", cg?.counts, "balance FAILs", bfail.map((f) => f.rule_id));
  assert.ok(bfail.some((f) => f.rule_id === "BAL-CG-001"), "the aft battery must fail BAL-CG-001");
  assert.deepStrictEqual({ PASS: d.checks.PASS, WARN: d.checks.WARN, FAIL: d.checks.FAIL }, want, "server checks = page counts");

  // ---- API agreement
  const dash = await j("GET", "/api/dashboard");
  const row = dash.projects.find((p) => p.id === pr.id).latest_design;
  assert.strictEqual(row.fail, want.FAIL); assert.strictEqual(row.warn, want.WARN);
  const tree = await j("GET", `/api/projects/${master.id}/tree`);
  assert.strictEqual(tree.total.fail, want.FAIL); assert.strictEqual(tree.total.warn, want.WARN);

  // ---- UI
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 950 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(120000);
  await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const setTheme = async (t) => { await page.getByRole("button", { name: t === "dark" ? "DARK" : "LIGHT", exact: false }).first().click(); await page.waitForTimeout(300); };
  const txt = `${want.PASS} / ${want.WARN} / ${want.FAIL}`;
  for (const theme of ["dark", "light"]) {
    await page.goto(base + "/");
    await setTheme(theme);
    const card = page.locator(".pcard", { hasText: `Wing ${tag}` }).filter({ has: page.getByTestId("card-checks") }).first();
    await card.waitFor();
    const cardTxt = await card.getByTestId("card-checks").innerText();
    assert.ok(cardTxt.includes(txt) && /design \+ balance/i.test(cardTxt), "dashboard card: " + cardTxt);
    const cardAll = await card.innerText();
    assert.ok(cardAll.toLowerCase().includes(`${want.FAIL} failing`), "card chip counts the balance FAIL: " + cardAll);
    const pipe = await page.locator(".traj").innerText();
    assert.ok(pipe.includes(`${dash.stats.open_failures} FAIL`) && /design \+ balance/i.test(pipe), "pipeline: " + pipe);
    await page.evaluate(() => window.scrollTo(0, 0));   // full-page shot from the top (the sticky header stays in place)
    await page.screenshot({ path: path.join(out, `dashboard_${theme}.png`), fullPage: true });

    await page.goto(`${base}/projects/${pr.id}`);
    const cell = page.getByTestId(`design-checks-${d.id}`);
    await cell.waitFor();
    const cellTxt = (await cell.innerText()).replace(/\s+/g, " ");
    assert.ok(cellTxt.includes(`${want.PASS} ${want.WARN} ${want.FAIL}`), "project designs table: " + cellTxt);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: path.join(out, `project_${theme}.png`), fullPage: true });

    await page.goto(`${base}/projects/${master.id}/organise`);
    const tc = page.getByTestId("tree-checks");
    await tc.waitFor();
    const tcTxt = await tc.innerText();
    assert.ok(tcTxt.includes(`${want.FAIL} FAIL / ${want.WARN} REVIEW`) && /design \+ balance/i.test(tcTxt), "tree: " + tcTxt);
    await page.screenshot({ path: path.join(out, `project_tree_${theme}.png`), fullPage: true });
  }
  await page.goto(`${base}/designs/${d.id}/view`);
  const vc = page.getByTestId("viewer-checks");
  await vc.waitFor();
  const vcTxt = (await vc.innerText()).replace(/\s+/g, " ");
  assert.ok(vcTxt.includes(`${want.PASS} ${want.WARN} ${want.FAIL}`) && vcTxt.includes("BAL-CG-001") && /not structural analysis/.test(vcTxt), "viewer: " + vcTxt);
  await page.screenshot({ path: path.join(out, "viewer_light.png") });
  await page.goto(`${base}/designs/${d.id}`);
  const kpi = await page.locator(".kpi", { hasText: "Checks" }).first().innerText();
  assert.ok(kpi.includes(txt), "design page KPI: " + kpi);
  assert.deepStrictEqual(errors, [], "page errors: " + errors.join("\n"));
  await browser.close();
  console.log("OK balance counts agree on dashboard, project, tree, viewer and design page:", txt);
})().catch((e) => { console.error(e); process.exit(1); });
