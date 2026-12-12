// Mould-ready output (docs/MOULD_READY.md), end to end in real dark and light themes.
// Usage: node e2e/mould_ready.cjs <baseUrl> <outDir>
// Run it against a FRESH server (empty state dir, auth off). Through the API it uploads samples/cad/wing_rough.step, confirms it in EPP and
// makes an EPP moulded design with an aileron (insert horn EPP-LNK-001, keyed root fitting EPP-RJT-001), then downloads the production pack
// so mould_pack/ is written. Per theme: the Simple result shows one "Mould pack ready / needs attention (N)" card whose issues open a "Why?"
// with the rule id; Advanced mode, Moulding tab: the mould pack card with the mould_pack/ file list, and per part the viewer's Pull /
// undercut, Draft map and Wall map views and the parting-line toggle. Screens at 1500 px and, light, at 390 px (no horizontal scroll).
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

(async () => {
  const [base, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const repo = path.resolve(__dirname, "..", "..");
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const result = {};
  const fetchRetry = async (url, init) => { for (let i = 0; ; i++) { try { return await fetch(url, init); } catch (e) { if (i >= 4) throw e; await new Promise((r) => setTimeout(r, 2000)); } } };  // a busy server can reset a keep-alive socket
  const api = async (p, init) => { const r = await fetchRetry(base + p, init); const t = await r.text(); if (!r.ok) throw new Error(`${p}: ${r.status} ${t.slice(0, 400)}`); return JSON.parse(t); };
  const json = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const poll = async (fn, ok, ms = 900000) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (ok(v)) return v; if (Date.now() - t0 > ms) throw new Error("timeout " + JSON.stringify(v).slice(0, 300)); await new Promise((r) => setTimeout(r, 1500)); } };

  // ---- an EPP moulded wing with an aileron, made through the API
  const pid = (await api("/api/projects", json({ name: "Mould ready e2e" }))).id;
  const fd = new FormData();
  fd.append("file", new Blob([fs.readFileSync(path.join(repo, "samples", "cad", "wing_rough.step"))]), "wing_rough.step");
  fd.append("part_hint", "auto");
  let up = await api(`/api/projects/${pid}/uploads`, { method: "POST", body: fd });
  up = await poll(() => api(`/api/uploads/${up.id}`), (u) => !["UPLOADED", "INGESTING"].includes(u.status) && u.ingest && u.ingest.analysis, 300000);
  const a = up.ingest.analysis;
  await api(`/api/uploads/${up.id}/confirm`, json({ part_class: a.part_class, unit_scale: a.unit_scale, accept_unit_scale: a.unit_needs_confirmation, confirmed_by: "e2e", material_id: "epp_30" }));
  up = await poll(() => api(`/api/uploads/${up.id}`), (u) => !["PUBLISHING", "INGESTING", "UPLOADED"].includes(u.status), 300000);
  result.upload_status = up.status;
  let d = await api(`/api/uploads/${up.id}/designs`, json({ method: "epp_moulded", technique_id: "epp_moulded", volume_per_month: 1500, created_by: "e2e",
    control_surfaces: [{ name: "Aileron", span_from_frac: 0.55, span_to_frac: 0.95, hinge_chord_frac: 0.75 }] }));
  d = await poll(() => api(`/api/designs/${d.id}`), (x) => x.status === "READY" || x.status === "FAILED");
  assert.equal(d.status, "READY", "EPP design made: " + (d.error || ""));
  const parts = d.parts.map((p) => p.part_no);
  assert(parts.some((p) => p.endsWith("-HRN")), "EPP insert horn generated: " + parts);
  const f = (c) => d.findings.filter((x) => x.check === c);
  assert(f("epp.root_joint").some((x) => x.status === "PASS" && x.rule_id === "EPP-RJT-001"), "keyed root joint");
  assert(f("epp.part_data").some((x) => /needs part data/.test(x.message)), "needs part data finding for the insert");
  // the production pack writes mould_pack/
  const zr = await fetchRetry(base + `/api/designs/${d.id}/export`);
  assert(zr.ok, "production pack downloads");
  await zr.arrayBuffer();
  const pk = await api(`/api/designs/${d.id}/moulding/pack`);
  assert(pk.written, "mould_pack/ written into the production pack");
  assert(pk.files.includes("mould_pack_summary.html") && pk.files.some((x) => x.endsWith("/parting_pull.json")) && pk.files.some((x) => x.endsWith(".step")), pk.files.join(","));
  assert(!pk.files.some((x) => x.includes("draft_corrected")), "no draft-corrected copy without acceptance");
  for (const g of pk.issues) assert(g.rule_id, "every issue has a rule id: " + JSON.stringify(g));
  result.pack = { status: pk.status, attention: pk.attention_count, files: pk.files.length, top: pk.top_issues.map((g) => `${g.part_no} ${g.rule_id}: ${g.plain}`) };
  const title = pk.status === "ready" ? "Mould pack ready" : `Mould pack needs attention (${pk.problem_count})`;
  const seenTop = new Set(pk.top_issues.map((g) => g.part_no + "|" + g.plain));
  assert(seenTop.size === pk.top_issues.length, "Simple list shows each problem once per part");

  for (const [theme, width] of [["dark", 1500], ["light", 1500], ["light", 390]]) {
    const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 950 }, deviceScaleFactor: width < 500 ? 2 : 1 });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme} ${width}] ${e}`));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(`[${theme} ${width}] ${m.text()}`); });
    const T = (n) => `${theme}_${width}_${n}`;
    const noHScroll = async (what) => { const w = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]); assert(w[0] <= w[1] + 1, `no horizontal scroll (${what}): ${w}`); };

    // ---- Simple: one card
    await page.goto(`${base}/designs/${d.id}?simple=1`);
    await page.getByTestId("simple-result").waitFor({ timeout: 180000 });
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme, "real theme applied");
    const card = page.getByTestId("mould-pack-card");
    await card.waitFor({ timeout: 180000 });
    assert.equal((await page.getByTestId("mould-pack-title").textContent()).trim(), title);
    assert.equal(await page.locator('[data-testid="mould-pack-card"] [data-testid="mould-issue"]').count(), pk.top_issues.length, "top issues only");
    assert.equal(await page.getByTestId("mould-pack-files").count(), 0, "no file list in Simple mode");
    if (pk.top_issues.length) {
      await page.locator('[data-testid="mould-pack-card"] details summary').first().click();
      const why = await page.locator('[data-testid="mould-pack-card"] details').first().innerText();
      assert(why.includes(pk.top_issues[0].rule_id), "Why? shows the rule id: " + why);
    }
    assert(/not a structural analysis/.test(await card.innerText()), "rule-checked wording visible");
    await noHScroll("simple");
    await card.scrollIntoViewIfNeeded();
    await card.screenshot({ path: path.join(out, T("01_simple_mould_card.png")) });

    // ---- Advanced: Moulding tab
    await page.goto(`${base}/designs/${d.id}?advanced=1&tab=moulding`);
    await page.getByTestId("moulding-tab").waitFor({ timeout: 300000 });
    const files = page.getByTestId("mould-pack-files");
    await files.waitFor({ timeout: 180000 });
    const ft = await files.innerText();
    assert(ft.includes("written into the production pack") && ft.includes("mould_pack_summary.html"), ft.slice(0, 300));
    await noHScroll("moulding tab");
    await page.getByTestId("mould-pack-card").screenshot({ path: path.join(out, T("02_pack_listing.png")) });
    // a shell part (the largest moulded part)
    const shell = parts.find((p) => p.endsWith("-SHU")) || parts[0];
    const btn = page.getByTestId(`mould-card-${shell}`);
    if (await btn.count()) await btn.click();
    const viewer = page.getByTestId("moulding-viewer");
    await viewer.waitFor({ timeout: 300000 });
    await page.waitForTimeout(1500);
    const shotViewer = async (name) => { await viewer.scrollIntoViewIfNeeded(); await page.waitForTimeout(800); await page.getByTestId("moulding-part").screenshot({ path: path.join(out, T(name)) }); };
    assert.equal(await viewer.getAttribute("data-mode"), "faces");
    await shotViewer("03_pull_undercut_parting.png");
    await page.getByTestId("mould-view-draft").click();
    assert.equal(await viewer.getAttribute("data-mode"), "draft");
    assert(/MLD-DFT-FOAM|MLD-DFT-/.test(await viewer.innerText()), "draft legend names the rule");
    await shotViewer("04_draft_map.png");
    await page.getByTestId("mould-view-wall").click();
    assert.equal(await viewer.getAttribute("data-mode"), "wall");
    assert(/MLD-WALL-FOAM/.test(await viewer.innerText()), "wall legend names the EPP wall rule");
    await page.getByTestId("wall-kpi").waitFor();
    await shotViewer("05_wall_map.png");
    await page.getByTestId("mould-view-parting").uncheck();
    assert(!/parting line/.test(await viewer.innerText()), "parting line hidden");
    await page.getByTestId("mould-view-parting").check();
    await page.getByTestId("mould-view-faces").click();
    await noHScroll("viewer");
    await ctx.close();
  }
  await browser.close();
  result.errors = errors;
  fs.writeFileSync(path.join(out, "result.json"), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result, null, 2));
  if (errors.length) { console.error("console errors:", errors); process.exit(1); }
})().catch((e) => { console.error(e); process.exit(1); });
