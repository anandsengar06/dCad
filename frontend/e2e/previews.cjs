// Part previews end-to-end test. Usage: node e2e/previews.cjs <baseUrl> <assembly.step> <wing.step> <outDir>
// Creates a project, uploads a multi-body STEP twice (one stays AWAITING_CONFIRMATION, one is confirmed), uploads a wing and makes a print design,
// then checks thumbnails, hover card, modal, WebGL context count, timings and the no-WebGL fallback. Screenshots go to <outDir>.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const [base, asmFile, wingFile, out] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const j = async (m, u, b) => { let r; for (let i = 0; ; i++) { try { r = await fetch(base + u, { method: m, headers: { "content-type": "application/json" }, body: b ? JSON.stringify(b) : undefined }); break; } catch (e) { if (i >= 4) throw e; await sleep(1500); } }   // the dev server resets idle sockets now and then
  const t = await r.text(); if (!r.ok) throw new Error(m + " " + u + " " + r.status + " " + t.slice(0, 300)); return JSON.parse(t); };
async function upload(pid, file) {
  const fd = new FormData(); fd.append("file", new Blob([fs.readFileSync(file)]), path.basename(file));
  const r = await fetch(`${base}/api/projects/${pid}/uploads`, { method: "POST", body: fd }); const u = await r.json();
  for (let i = 0; i < 60; i++) { const s = await j("GET", `/api/uploads/${u.id}`); if (!["UPLOADED", "INGESTING"].includes(s.status)) return s; await sleep(1000); }
  throw new Error("upload did not finish");
}
async function waitStatus(path, want) { for (let i = 0; i < 90; i++) { const s = await j("GET", path); if (s.status === want) return s; if (s.status === "FAILED") throw new Error(path + " failed"); await sleep(1000); } throw new Error("timeout " + path); }

const INIT = (theme) => `try { localStorage.setItem("theme", "${theme}"); } catch (e) {}
  window.__gl = { created: 0, lost: 0 };
  const gc = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (t, ...a) { const c = gc.call(this, t, ...a); if (c && /webgl/.test(t) && !this.__counted) { this.__counted = true; window.__gl.created++; this.addEventListener("webglcontextlost", () => window.__gl.lost++); } return c; };
  window.__t = { first: 0, screen: 0 };
  const iv = setInterval(() => {
    const els = [...document.querySelectorAll('[data-testid="mat-table"] .pt')];
    const vis = els.filter((e) => { const r = e.getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0; });
    if (!window.__t.first && els.some((e) => e.dataset.state === "ok")) window.__t.first = performance.now();
    if (vis.length && vis.every((e) => e.dataset.state !== "loading")) { window.__t.screen = performance.now(); window.__t.n = vis.length; clearInterval(iv); }
  }, 10);`;
const live = (page) => page.evaluate(() => window.__gl.created - window.__gl.lost);
const states = (page, sel) => page.$$eval(sel, (els) => els.reduce((a, e) => ((a[e.dataset.state] = (a[e.dataset.state] || 0) + 1), a), {}));

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const pid = (await j("POST", "/api/projects", { name: "Previews e2e" })).id;
  const a1 = await upload(pid, asmFile);            // stays AWAITING_CONFIRMATION: preview.glb with nodes B001...
  const a2 = await upload(pid, asmFile);
  assert.equal(a1.ingest.source_kind, "assembly");
  const v2 = await j("GET", `/api/uploads/${a2.id}/bodies`);
  await j("PUT", `/api/uploads/${a2.id}/bodies`, { confirmed_by: "tester", apply_orientation: true, default_material_id: null, bodies: v2.bodies.map((b) => ({ index: b.index, role: b.role.role, include: true })) });
  await waitStatus(`/api/uploads/${a2.id}`, "READY");
  const w = await upload(pid, wingFile);
  await j("POST", `/api/uploads/${w.id}/confirm`, { part_class: "wing", unit_scale: 1000, accept_unit_scale: true, confirmed_by: "tester", material_id: "epp_30" });
  await waitStatus(`/api/uploads/${w.id}`, "READY");
  const did = (await j("POST", `/api/uploads/${w.id}/designs`, { method: "print", created_by: "tester" })).id;
  await waitStatus(`/api/designs/${did}`, "READY");
  console.log("setup", { pid, awaiting: a1.id, ready: a2.id, wing: w.id, design: did, bodies: v2.bodies.length });

  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const problems = [];
  const watch = (page) => {
    page.on("pageerror", (e) => problems.push("pageerror: " + e.message));
    page.on("console", (m) => { if (m.type() === "error" || (m.type() === "warning" && !/GPU stall|GL Driver Message/.test(m.text()))) problems.push(m.type() + ": " + m.text()); });
  };
  const report = {};

  for (const theme of ["dark", "light"]) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await ctx.addInitScript(INIT(theme));
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }); watch(page);
    await page.goto(`${base}/uploads/${a1.id}/assembly`);
    const table = page.locator('[data-testid="mat-table"]');
    await table.waitFor();
    await page.evaluate(() => document.querySelector('[data-testid="mat-table"]').scrollIntoView());
    await page.waitForFunction(() => window.__t.screen > 0, null, { timeout: 30000 });
    const t = await page.evaluate(() => ({ ...window.__t, glbEnd: performance.getEntriesByType("resource").filter((r) => /\/glb/.test(r.name)).map((r) => Math.round(r.responseEnd))[0] }));
    report[theme] = { glbDownloadedAtMs: t.glbEnd, firstThumbAtMs: Math.round(t.first), firstScreenfulAtMs: Math.round(t.screen), screenfulRows: t.n, afterGlbMs: Math.round(t.screen - t.glbEnd) };
    assert(t.screen - t.glbEnd < 2000, "first screenful must be ready within 2 s of the GLB download");
    await page.screenshot({ path: path.join(out, `materials-${theme}.png`) });

    // scroll through every row; the app must keep exactly one offscreen context for the thumbnails
    const n = await page.locator('[data-testid="mat-table"] tbody tr').count();
    for (let y = 0; y < 12000; y += 500) { await page.mouse.wheel(0, 500); await sleep(60); }
    await page.waitForFunction((n) => [...document.querySelectorAll('[data-testid="mat-table"] .pt')].filter((e) => e.dataset.state === "ok").length === n, n, { timeout: 30000 });
    assert.equal(await live(page), 1, "live WebGL contexts after scrolling all rows");
    report[theme].rows = n; report[theme].contextsAfterScroll = await live(page);

    // hover card
    await page.evaluate(() => document.querySelector('[data-testid="mat-table"]').scrollIntoView());
    const th = page.locator('[data-testid="matrow-B004"] [data-testid="thumb-B004"]');
    await th.hover();
    await page.locator('[data-testid="part-popover"] img').waitFor();
    await sleep(250);
    const pr = await page.locator('[data-testid="part-popover"]').boundingBox();
    assert(pr.x >= 0 && pr.y >= 0 && pr.x + pr.width <= 1440 && pr.y + pr.height <= 900, "popover inside the viewport");
    assert((await page.locator('[data-testid="part-popover"]').innerText()).includes("B004"));
    await page.screenshot({ path: path.join(out, `hover-${theme}.png`) });
    await page.mouse.move(700, 5);
    await page.locator('[data-testid="part-popover"]').waitFor({ state: "detached" });

    // modal
    await th.focus(); await page.keyboard.press("Enter");
    const dlg = page.getByRole("dialog");
    await dlg.waitFor();
    assert.equal(await dlg.getAttribute("aria-modal"), "true");
    await page.locator('[data-testid="part-modal-canvas"]').waitFor();
    await sleep(800);
    const cv = await page.locator('[data-testid="part-modal-canvas"]').boundingBox();
    const nonBlank = () => page.evaluate(() => { const c = document.querySelector('[data-testid="part-modal-canvas"] canvas'); const g = document.createElement("canvas"); g.width = 160; g.height = 100; const x = g.getContext("2d"); x.drawImage(c, 0, 0, 160, 100); const d = x.getImageData(0, 0, 160, 100).data; const s = new Set(); for (let i = 0; i < d.length; i += 4) s.add((d[i] >> 4) + "," + (d[i + 1] >> 4) + "," + (d[i + 2] >> 4) + "," + d[i + 3]); return s.size; });
    assert((await nonBlank()) > 4, "modal canvas drew nothing");
    const before = await page.evaluate(() => { const c = document.querySelector('[data-testid="part-modal-canvas"] canvas'); return c.toDataURL().length + ":" + c.toDataURL().slice(5000, 5100); });
    await page.mouse.move(cv.x + cv.width / 2, cv.y + cv.height / 2); await page.mouse.down(); await page.mouse.move(cv.x + cv.width / 2 + 120, cv.y + cv.height / 2 + 40, { steps: 8 }); await page.mouse.up();
    await sleep(500);
    const after = await page.evaluate(() => { const c = document.querySelector('[data-testid="part-modal-canvas"] canvas'); return c.toDataURL().length + ":" + c.toDataURL().slice(5000, 5100); });
    assert.notEqual(before, after, "dragging must rotate the model");
    assert.equal(await live(page), 2, "thumbnail renderer + modal canvas");
    await page.screenshot({ path: path.join(out, `modal-rotated-${theme}.png`) });
    await page.getByRole("button", { name: "Show in context" }).click(); await sleep(700);
    await page.screenshot({ path: path.join(out, `modal-context-${theme}.png`) });
    await page.getByRole("button", { name: "Top" }).click(); await sleep(400);
    for (let i = 0; i < 14; i++) { await page.keyboard.press("Tab"); assert(await page.evaluate(() => !!document.activeElement.closest('[role="dialog"]')), "focus escaped the dialog"); }
    await page.keyboard.press("Escape");
    await dlg.waitFor({ state: "detached" });
    await sleep(100);
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.getAttribute("data-testid")), "thumb-B004", "focus restored to the thumb");
    await th.click(); await dlg.waitFor();
    await page.mouse.click(5, 5); await dlg.waitFor({ state: "detached" });          // click outside closes
    await page.waitForFunction(() => window.__gl.created - window.__gl.lost === 1, null, { timeout: 5000 }).catch(() => undefined);   // r3f releases its context ~0.5 s after unmount
    assert.equal(await live(page), 1, "modal canvas released");
    await ctx.close();
  }

  // viewer of the confirmed assembly: tree thumbs with the selection outline, one viewer context plus the thumb renderer
  {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await ctx.addInitScript(INIT("dark"));
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }); watch(page);
    await page.goto(`${base}/uploads/${a2.id}/view`);
    await page.locator('[data-testid^="tree-"]').first().waitFor();
    await page.waitForFunction(() => [...document.querySelectorAll(".tree-item .pt")].filter((e) => e.dataset.state === "ok").length >= 10, null, { timeout: 30000 });
    await sleep(800);
    await page.locator(".tree-item .pt").nth(3).click({ force: true });             // click on the thumb: modal opens AND the row is selected
    await page.getByRole("dialog").waitFor();
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "detached" });
    assert((await page.locator(".tree-item.sel .pt.pt-sel").count()) === 1, "selected row shows the gold outline on its thumb");
    await page.waitForFunction(() => window.__gl.created - window.__gl.lost <= 2, null, { timeout: 5000 }).catch(() => undefined);
    report.viewer = { contexts: await live(page), states: await states(page, ".tree-item .pt") };
    assert(report.viewer.contexts <= 2);
    await page.screenshot({ path: path.join(out, "viewer-tree-dark.png") });
    await ctx.close();
    const c2 = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await c2.addInitScript(INIT("light"));
    const p2 = await c2.newPage(); await p2.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }); watch(p2);
    await p2.goto(`${base}/uploads/${a2.id}/view`);
    await p2.waitForFunction(() => [...document.querySelectorAll(".tree-item .pt")].filter((e) => e.dataset.state === "ok").length >= 10, null, { timeout: 30000 });
    await sleep(800); await p2.screenshot({ path: path.join(out, "viewer-tree-light.png") });
    await c2.close();
  }

  // design: Parts tab, BOM tab
  {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await ctx.addInitScript(INIT("dark"));
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }); watch(page);
    await page.goto(`${base}/designs/${did}`);
    await page.getByRole("tab", { name: "Parts" }).waitFor();
    await page.waitForFunction(() => document.querySelectorAll("table .pt").length >= 3 && [...document.querySelectorAll("table .pt")].every((e) => e.dataset.state !== "loading"), null, { timeout: 30000 });
    report.designParts = await states(page, "table .pt");
    await page.screenshot({ path: path.join(out, "design-parts-dark.png") });
    await page.getByRole("tab", { name: "BOM" }).click();
    await page.waitForFunction(() => document.querySelectorAll("table.sr-bom .pt").length >= 3 && [...document.querySelectorAll("table.sr-bom .pt")].every((e) => e.dataset.state !== "loading"), null, { timeout: 30000 });
    report.designBom = await states(page, "table.sr-bom .pt");
    await page.screenshot({ path: path.join(out, "design-bom-dark.png") });
    await ctx.close();
  }

  // touch: a tap opens the modal and never the hover card
  {
    const ctx = await browser.newContext({ viewport: { width: 420, height: 800 }, hasTouch: true, isMobile: true });
    await ctx.addInitScript(INIT("dark"));
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }); watch(page);
    await page.goto(`${base}/designs/${did}`);
    await page.waitForFunction(() => [...document.querySelectorAll("table .pt")].some((e) => e.dataset.state === "ok"), null, { timeout: 30000 });
    await page.evaluate(() => document.querySelector("table .pt").scrollIntoView({ block: "center" }));
    await sleep(300);
    const bb = await page.locator("table .pt").first().boundingBox();
    await page.touchscreen.tap(bb.x + bb.width / 2, bb.y + bb.height / 2);
    await page.getByRole("dialog").waitFor();
    assert.equal(await page.locator('[data-testid="part-popover"]').count(), 0, "no hover card on touch");
    await page.screenshot({ path: path.join(out, "modal-touch-dark.png") });
    await ctx.close();
  }

  // no WebGL: placeholders, a message for assistive tech, the page keeps working
  {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await ctx.addInitScript(`const gc = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (t, ...a) { return /webgl/.test(t) ? null : gc.call(this, t, ...a); };`);
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
    const errs = []; page.on("pageerror", (e) => errs.push(e.message));
    await page.goto(`${base}/uploads/${a1.id}/assembly`);
    await page.locator('[data-testid="mat-table"]').waitFor();
    await page.evaluate(() => document.querySelector('[data-testid="mat-table"]').scrollIntoView());
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-table"] .pt[data-state="fail"]'), null, { timeout: 20000 });
    const msg = await page.locator('[data-testid="mat-table"] .pt[data-state="fail"] .pt-sr').first().innerText();
    assert(/WebGL is not available/i.test(msg), "fallback message: " + msg);
    assert.equal(errs.length, 0, "no uncaught errors without WebGL: " + errs.join(";"));
    await page.screenshot({ path: path.join(out, "no-webgl-dark.png") });
    report.noWebgl = "placeholders with message, page works";
    await ctx.close();
  }
  await browser.close();
  console.log(JSON.stringify(report, null, 1));
  console.log("console problems:", problems.length ? problems : "none");
  assert.equal(problems.length, 0, "console must be clean");
  console.log("PREVIEWS E2E OK");
})().catch((e) => { console.error(e); process.exit(1); });
