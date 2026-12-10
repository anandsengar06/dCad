// Simple mode, multi-body file: drop -> list with tick boxes -> material suggestion (preview, then 'Use suggested materials') -> Looks right ->
// the make plan (one process per body, one Make button) -> the workspace (3D view, parts with thumbnails, skip).
// Usage: node e2e/simple_assembly.cjs <baseUrl> <assembly.step> <outDir> <EXAMPLE_materials.csv>   (fresh server; samples/demo/mini_uav_assembly.step)
// Before the browser starts it imports samples/demo/EXAMPLE_materials.csv (values labelled EXAMPLE, illustrative, not datasheet data) and releases the
// materials as a second person, exactly as a user would on the Materials page, so the released library has materials and the suggestion button appears.
const { chromium } = require("playwright");
const assert = require("assert"); const path = require("path"); const fs = require("fs");
const j = async (base, m, u, b) => { const r = await fetch(base + u, { method: m, headers: { "content-type": "application/json" }, body: b ? JSON.stringify(b) : undefined });
  const t = await r.text(); if (!r.ok) throw new Error(m + " " + u + " " + r.status + " " + t.slice(0, 300)); return JSON.parse(t); };
(async () => {
  const [base, file, out, csv] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  // ---- import + release the EXAMPLE materials (nothing is released that the user did not choose: this is the test's own throwaway state dir)
  const fd = new FormData(); fd.append("file", new Blob([fs.readFileSync(csv)]), path.basename(csv));
  fd.append("source_note", "EXAMPLE values from samples/demo (e2e test, illustrative, not datasheet data)"); fd.append("imported_by", "importer"); fd.append("dry_run", "false");
  const imp = await fetch(base + "/api/materials/import", { method: "POST", body: fd }); assert(imp.ok, "import " + imp.status + " " + (await imp.clone().text()).slice(0, 200));
  const lib = await j(base, "GET", "/api/materials");
  const rows = lib.library ?? [];
  assert(rows.length >= 4, "materials imported: " + rows.length);
  let released = 0;
  for (const m of rows) { await j(base, "POST", `/api/materials/${m.id}/release`, { released_by: "releaser", note: "Checked: EXAMPLE values only, for the e2e test" }); released++; }
  const b = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = []; const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await p.goto(base); await p.getByTestId("simple-home").waitFor();
  await p.getByTestId("file-input").setInputFiles(file);
  await p.getByTestId("simple-assembly").waitFor({ timeout: 300000 });
  await p.getByTestId("body-row").first().waitFor();
  const n = await p.getByTestId("body-row").count();
  assert(n >= 10, "bodies listed: " + n);
  const before = await p.getByTestId("body-list").locator("h2").textContent();
  await p.getByRole("checkbox").nth(1).uncheck();
  const after = await p.getByTestId("body-list").locator("h2").textContent();
  assert.notEqual(before, after, "unticking changes the count");
  await p.getByRole("checkbox").nth(1).check();
  await p.getByTestId("mat-suggest").waitFor();
  await p.getByTestId("use-materials").waitFor({ timeout: 60000 });                       // the suggestion button now appears
  const suggestedFor = await p.getByTestId("suggest-rows").locator(".sm-body").count();
  assert(suggestedFor >= 1, "suggested materials are listed before anything is applied: " + suggestedFor);
  assert((await p.getByTestId("mat-suggest").textContent()).includes("This is only a suggestion until you press the button"));
  await p.screenshot({ path: path.join(out, "asm_confirm.png"), fullPage: true });
  await p.getByTestId("use-materials").click();                                          // the apply path, for real
  await p.getByTestId("mat-msg").waitFor({ timeout: 60000 });
  const msg = await p.getByTestId("mat-msg").textContent();
  assert(/assigned|applied|material/i.test(msg), "apply message: " + msg);
  await p.screenshot({ path: path.join(out, "asm_applied.png"), fullPage: true });
  // the suggestion can be undone with one click, then applied again
  await p.getByTestId("undo-materials").click();
  await p.waitForFunction(() => /Undone/.test(document.querySelector('[data-testid="mat-msg"]')?.textContent ?? ""), null, { timeout: 60000 });
  await p.getByTestId("use-materials").waitFor({ timeout: 60000 });
  await p.getByTestId("use-materials").click();
  await p.waitForFunction(() => /Materials set/.test(document.querySelector('[data-testid="mat-msg"]')?.textContent ?? ""), null, { timeout: 60000 });
  await p.getByTestId("looks-right").click();
  await p.getByTestId("simple-assembly-summary").waitFor({ timeout: 300000 });
  assert((await p.getByText("not a structural analysis", { exact: false }).count()) >= 1);
  await p.screenshot({ path: path.join(out, "asm_summary.png"), fullPage: true });
  // one obvious next action: Make production pack (the whole airframe in one go, e2e/assembly_make.cjs makes it); the plan alone is under More
  await p.getByTestId("make-plan").waitFor({ timeout: 120000 });
  assert(await p.getByTestId("make-pack-btn").isVisible(), "one 'Make production pack' button");
  assert.match(await p.getByTestId("make-plan-summary").textContent(), /built by DroneCAD|made as drawn|bought/);
  assert((await p.getByTestId("mk-row").count()) >= 10, "a process per body is listed");
  await p.getByTestId("simple-assembly-summary").getByTestId("more").locator("summary").click();
  const [dlPlan] = await Promise.all([p.waitForEvent("download", { timeout: 120000 }), p.getByRole("button", { name: "Production plan only (.md)" }).or(p.getByRole("link", { name: "Production plan only (.md)" })).click()]);
  assert(/\.md$/.test(dlPlan.suggestedFilename()), "production plan downloads: " + dlPlan.suggestedFilename());
  const uid = Number(/uploads\/(\d+)/.exec(p.url())[1]);
  // the applied materials are really on the bodies (server state), and the library only offered released ones
  const bodies = await j(base, "GET", `/api/uploads/${uid}/bodies`);
  const withMat = bodies.bodies.filter((x) => (x.mass?.material_id ?? x.confirmed?.material_id)).length;
  assert(withMat >= 1, "materials assigned on the server: " + withMat);

  // ---- the workspace for the confirmed assembly: 3D view, parts with thumbnails, skip
  await p.goto(`${base}/uploads/${uid}/design`);
  await p.getByTestId("simple-assembly-summary").waitFor({ timeout: 120000 });
  await p.getByTestId("ws-stage").locator("canvas").waitFor({ timeout: 60000 });
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="part-row"]').length >= 8, null, { timeout: 60000 });
  const nRows = await p.getByTestId("part-row").count();
  assert(nRows >= 8, "assembly parts listed: " + nRows);
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="part-row"] .pt[data-state="ok"]').length >= 4, null, { timeout: 120000 });
  assert((await p.locator('[data-testid^="tree-skip-"]').count()) >= 1, "skip button on the rows of an imported assembly");
  assert.match(await p.locator('[data-testid^="tree-skip-"]').first().textContent(), /Leave out of the build/);
  assert((await p.getByRole("button", { name: /Hide .* in view/ }).count()) >= 8, "plain 'Hide in view' on every row");
  await p.locator('[data-testid^="tree-skip-"]').first().click();
  await p.getByTestId("skip-toast").waitFor();
  await p.getByTestId("skip-undo").click();
  await p.screenshot({ path: path.join(out, "asm_workspace.png"), fullPage: true });
  assert.equal(errors.length, 0, errors.join("\n")); await b.close();
  console.log("simple assembly OK, bodies", n, "suggested for", suggestedFor, "released", released, "workspace rows", nRows);
})().catch((e) => { console.error(e); process.exit(1); });
