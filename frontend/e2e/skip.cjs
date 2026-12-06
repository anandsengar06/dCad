// Skip / delete of unwanted bodies, end to end. Usage: NODE_PATH=/opt/node-tools/node_modules node e2e/skip.cjs <baseUrl> <assembly.step | -> <outDir>
// The assembly must have EXACTLY 8 different bodies. Pass '-' for the committed one: samples/demo/skip_assembly_8.step (made by samples/demo/make_skip_assembly.py).
// Per theme (dark, light): a confirmed 8-body assembly; Skip toggle in the Material table, undo toast, bulk skip / include, quick filters,
// hover-card and modal buttons, delete with the before / after confirm dialog, Deleted bodies list with Restore / Restore all, bulk delete,
// then the viewer tree (skipped hidden until 'Show skipped'). Screenshots go to <outDir>.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const [base, asmArg, out] = process.argv.slice(2);
const asmFile = !asmArg || asmArg === "-" ? path.join(__dirname, "..", "..", "samples", "demo", "skip_assembly_8.step") : asmArg;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const j = async (m, u, b) => { const r = await fetch(base + u, { method: m, headers: { "content-type": "application/json" }, body: b ? JSON.stringify(b) : undefined });
  const t = await r.text(); if (!r.ok) throw new Error(m + " " + u + " " + r.status + " " + t.slice(0, 300)); return JSON.parse(t); };
async function upload(pid, file) {
  const fd = new FormData(); fd.append("file", new Blob([fs.readFileSync(file)]), path.basename(file));
  const r = await fetch(`${base}/api/projects/${pid}/uploads`, { method: "POST", body: fd }); const u = await r.json();
  for (let i = 0; i < 60; i++) { const s = await j("GET", `/api/uploads/${u.id}`); if (!["UPLOADED", "INGESTING"].includes(s.status)) return s; await sleep(1000); }
  throw new Error("upload did not finish");
}
async function confirmed(pid) {
  const u = await upload(pid, asmFile);
  const v = await j("GET", `/api/uploads/${u.id}/bodies`);
  await j("PUT", `/api/uploads/${u.id}/bodies`, { confirmed_by: "tester", apply_orientation: true, default_material_id: "birch_ply", bodies: v.bodies.map((b) => ({ index: b.index, role: b.role.role, include: true, material_id: "birch_ply" })) });
  return u.id;
}
const INIT = (theme) => `try { localStorage.setItem("theme", "${theme}"); } catch (e) {}`;
const mat = (page) => page.locator('[data-testid="mat-assign"]');
const thumbsOk = (page, n) => page.waitForFunction((n) => [...document.querySelectorAll('[data-testid="mat-table"] .pt')].filter((e) => e.dataset.state === "ok").length >= n, n, { timeout: 40000 });
const includedChip = async (page) => (await mat(page).locator(".mat-count .chip").first().textContent()).trim();

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const pid = (await j("POST", "/api/projects", { name: "Skip e2e" })).id;
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const problems = [];
  for (const theme of ["dark", "light"]) {
    const uid = await confirmed(pid);
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await ctx.addInitScript(INIT(theme));
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
    page.on("pageerror", (e) => problems.push("pageerror: " + e.message));
    page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) problems.push("console: " + m.text()); });
    await page.goto(`${base}/uploads/${uid}/assembly`);
    await mat(page).waitFor();
    await thumbsOk(page, 8);
    assert.equal(await includedChip(page), "8 included bodies");
    const matRow = (l) => page.locator(`[data-testid="matrow-${l}"]`);
    const matSkip = (l) => matRow(l).locator(`[data-testid="skip-${l}"]`);

    // 1. Skip toggle in the Material table: row dimmed + chip, count, mass, toast with Undo, then Undo
    await matSkip("B002").click();
    await page.locator('[data-testid="skip-toast"]').filter({ hasText: "Skipped 1 body" }).waitFor();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("7 included bodies"));
    assert(await matRow("B002").locator('[data-testid="skipped-chip"]').count() === 1, "skipped chip");
    assert.equal(await matRow("B002").evaluate((e) => e.classList.contains("sk-row-skipped")), true);
    await thumbsOk(page, 8);                                                    // the greyed thumbnail still renders (from glb-with-skipped)
    assert.equal(await page.locator('[data-testid="asm-table"] [data-testid="body-B002"]').evaluate((e) => e.classList.contains("sk-row-skipped")), true, "Bodies table follows");
    assert((await page.locator('[data-testid="asm-table"] [data-testid="skip-B002"]').isChecked()), "Bodies table toggle follows");
    await page.locator('[data-testid="skip-undo"]').click();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("8 included bodies"));
    assert.equal(await matSkip("B002").isChecked(), false);

    // 2. bulk: select B003 + B004 + B006, 'Skip selected (3)', filters
    for (const l of ["B003", "B004", "B006"]) await matRow(l).locator('input[aria-label^="Select"]').check();
    const bar = mat(page).locator('[data-testid="skip-bar"]');
    assert((await bar.getByTestId("bulk-skip").textContent()).includes("(3)"));
    await bar.getByTestId("bulk-skip").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("5 included bodies"));
    await matSkip("B002").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("4 included bodies"));
    await matRow("B001").locator('input[aria-label^="Select"]').check();
    await matRow("B005").locator('input[aria-label^="Select"]').check();
    await page.locator('[data-testid="skip-toast"]').waitFor();
    await mat(page).scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(out, `material-skipped-bulk-${theme}.png`) });
    await bar.getByTestId("filter-hide-skipped").click();
    assert.equal(await mat(page).locator('[data-testid="mat-table"] tbody tr').count(), 4, "hide skipped");
    await bar.getByRole("button", { name: /Only skipped/ }).click();
    assert.equal(await mat(page).locator('[data-testid="mat-table"] tbody tr').count(), 4, "only skipped");
    await bar.getByRole("button", { name: "Show skipped" }).click();
    assert.equal(await mat(page).locator('[data-testid="mat-table"] tbody tr').count(), 8, "show skipped");
    await mat(page).getByRole("button", { name: "Clear selection" }).click();
    assert.equal(await bar.getByTestId("bulk-include").isDisabled(), true, "Include selected is disabled with an empty selection");
    // include them all again (bulk include on selection)
    for (const l of ["B002", "B003", "B004", "B006"]) await matRow(l).locator('input[aria-label^="Select"]').check();
    await bar.getByTestId("bulk-include").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("8 included bodies"));

    // 3. hover card with the new buttons: Skip this part
    const th = (l) => matRow(l).locator('[data-testid^="thumb-"]').first();
    await th("B005").hover();
    const pop = page.locator('[data-testid="part-popover"]');
    await pop.locator("img").waitFor();
    await pop.getByTestId("popover-actions").waitFor();
    await sleep(250);
    await page.screenshot({ path: path.join(out, `hover-actions-${theme}.png`) });
    await pop.getByRole("button", { name: "Skip this part" }).click();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("7 included bodies"));
    await th("B005").hover();
    await pop.getByRole("button", { name: "Include this part" }).waitFor();
    await pop.getByRole("button", { name: "Include this part" }).click();
    await page.waitForFunction(() => document.querySelector('[data-testid="mat-counts"]').textContent.includes("8 included bodies"));

    // 4. hover card Delete: confirm dialog with before / after mass and count; Cancel keeps everything
    await th("B008").hover();
    await pop.getByRole("button", { name: "Delete this part" }).click();
    const dlg = page.getByTestId("skip-dialog");
    await dlg.waitFor();
    await dlg.getByTestId("skip-before-after").waitFor();
    await page.waitForFunction(() => document.querySelector('[data-testid="mass-after"]') && document.querySelector('[data-testid="mass-after"]').innerText !== "");
    assert((await dlg.textContent()).includes("The original file is not changed. You can restore it from Deleted bodies."));
    await page.screenshot({ path: path.join(out, `delete-confirm-${theme}.png`) });
    await page.keyboard.press("Escape");
    await dlg.waitFor({ state: "detached" });
    assert.equal(await mat(page).locator('[data-testid="mat-table"] tbody tr').count(), 8);

    // 5. modal buttons: Delete this part for B001 (a rib: the mass really changes), confirm
    await th("B001").click();
    const modal = page.getByTestId("part-modal");
    await modal.waitFor();
    await modal.getByTestId("modal-actions").waitFor();
    await modal.getByRole("button", { name: "Delete this part" }).click();
    await dlg.waitFor();
    await dlg.getByTestId("skip-before-after").waitFor();
    await page.waitForFunction(() => document.querySelector('[data-testid="mass-after"]').innerText !== "");
    const mb = await dlg.getByTestId("mass-before").innerText(), ma = await dlg.getByTestId("mass-after").innerText();
    assert.notEqual(mb, ma, "deleting a rib changes the mass: " + mb + " -> " + ma);
    await dlg.getByLabel("Reason").fill("stray rib");
    await page.screenshot({ path: path.join(out, `delete-confirm-mass-${theme}.png`) });
    await dlg.getByTestId("skip-confirm").click();
    await dlg.waitFor({ state: "detached" });
    await page.locator('[data-testid="skip-toast"]').filter({ hasText: "Deleted 1 body" }).waitFor();
    assert.equal(await page.locator('[data-testid="skip-undo"]').count(), 1, "undo toast after delete");
    await page.screenshot({ path: path.join(out, `undo-toast-${theme}.png`) });
    assert.equal(await mat(page).locator('[data-testid="mat-table"] tbody tr').count(), 7, "B001 left the table");
    assert.equal(await page.locator('[data-testid="asm-table"] [data-testid="body-B001"]').count(), 0, "and the Bodies table");
    assert((await mat(page).locator(".mat-count").textContent()).includes("1 deleted"));
    await page.locator('[data-testid="skip-undo"]').click();                      // undo = restore
    await page.waitForFunction(() => document.querySelectorAll('[data-testid="mat-table"] tbody tr').length === 8);

    // 6. bulk delete selected (2) -> dialog count -> Deleted bodies list -> Restore one, Restore all
    for (const l of ["B002", "B004"]) await matRow(l).locator('input[aria-label^="Select"]').check();
    await page.locator('[data-testid="asm-table"]').scrollIntoViewIfNeeded();
    await bar.getByTestId("bulk-delete").click();
    assert((await dlg.locator("h2").textContent()).includes("Delete 2 bodies?"));
    await dlg.getByTestId("skip-before-after").waitFor();
    await dlg.getByTestId("skip-confirm").click();
    await dlg.waitFor({ state: "detached" });
    await page.waitForFunction(() => document.querySelectorAll('[data-testid="mat-table"] tbody tr').length === 6);
    const del = page.getByTestId("deleted-bodies");
    await del.scrollIntoViewIfNeeded();
    await del.locator("summary").click();
    await del.getByTestId("deleted-B002").waitFor();
    await page.screenshot({ path: path.join(out, `deleted-bodies-${theme}.png`) });
    await del.getByRole("button", { name: "Restore B002" }).click();
    await page.waitForFunction(() => document.querySelectorAll('[data-testid="mat-table"] tbody tr').length === 7);
    await del.getByTestId("restore-all").click();
    await page.waitForFunction(() => document.querySelectorAll('[data-testid="mat-table"] tbody tr').length === 8);
    await page.getByTestId("deleted-bodies").waitFor({ state: "detached" });          // the list is gone when nothing is deleted
    assert.equal(await includedChip(page), "8 included bodies");
    // the server agrees
    const sv = await j("GET", `/api/uploads/${uid}/bodies`);
    assert.equal(sv.bodies.length, 8); assert.equal(sv.body_counts.included, 8);

    // 7. viewer: skip from the tree, skipped hidden until 'Show skipped'
    await page.goto(`${base}/uploads/${uid}/view`);
    await page.locator('[data-testid^="tree-ASM"]').first().waitFor();
    assert.equal(await page.locator('[data-testid^="tree-ASM"]').count(), 8);
    await page.locator('[data-testid^="tree-ASM"][data-testid$="-B003"]').hover();                          // the row buttons appear on hover
    await page.locator('[data-testid^="tree-skip-ASM"][data-testid$="-B003"]').click();
    await page.waitForFunction(() => document.querySelectorAll('[data-testid^="tree-ASM"]').length === 7);
    assert.equal(await page.locator('[data-testid^="tree-skipped-"]').count(), 0, "skipped rows hidden by default");
    await page.getByLabel("Show skipped parts").check();
    await page.getByTestId("tree-skipped-B003").waitFor();
    await page.waitForFunction(() => [...document.querySelectorAll('[data-testid^="tree-skipped-"] .pt')].every((e) => e.dataset.state === "ok"), null, { timeout: 30000 });
    await page.screenshot({ path: path.join(out, `viewer-show-skipped-${theme}.png`) });
    await page.getByTestId("tree-skipped-B003").hover();
    await page.getByRole("button", { name: "Include B003" }).click();
    await page.waitForFunction(() => document.querySelectorAll('[data-testid^="tree-ASM"]').length === 8);
    await ctx.close();
  }
  await browser.close();
  if (problems.length) { console.error("PROBLEMS\n" + problems.join("\n")); process.exit(1); }
  console.log("skip e2e OK");
})().catch((e) => { console.error(e); process.exit(1); });
