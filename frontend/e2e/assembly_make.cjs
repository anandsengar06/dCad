// Simple mode, one Make for a whole airframe (docs/ASSEMBLY_MAKE.md): upload the multi-body STEP -> use the suggested materials -> Looks right ->
// the make plan (a process per body) -> change one body -> Make production pack -> progress -> per-part status (ready / needs attention / failed /
// bought / skipped) -> ONE download, checked for every part, the BOM and work instructions. Screenshots: plan and result, dark and light, 1500 and 390 px,
// with no horizontal scroll at 390 px.
// Usage: node e2e/assembly_make.cjs <baseUrl> <assembly.step> <outDir> <EXAMPLE_materials.csv>   (fresh server; samples/demo/mini_uav_assembly.step)
// The EXAMPLE materials (illustrative values, not datasheet data) are imported and released through the API first, as in e2e/simple_assembly.cjs.
const { chromium } = require("playwright");
const assert = require("assert"); const path = require("path"); const fs = require("fs"); const { execFileSync } = require("child_process");
const ARGS = ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];
const j = async (base, m, u, b) => { const r = await fetch(base + u, { method: m, headers: { "content-type": "application/json" }, body: b ? JSON.stringify(b) : undefined });
  const t = await r.text(); if (!r.ok) throw new Error(m + " " + u + " " + r.status + " " + t.slice(0, 300)); return JSON.parse(t); };
const INIT = (theme) => `try { localStorage.setItem("theme", "${theme}"); } catch (e) {}`;

(async () => {
  const [base, file, out, csv] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const fd = new FormData(); fd.append("file", new Blob([fs.readFileSync(csv)]), path.basename(csv));
  fd.append("source_note", "EXAMPLE values from samples/demo (e2e test, illustrative, not datasheet data)"); fd.append("imported_by", "importer"); fd.append("dry_run", "false");
  const imp = await fetch(base + "/api/materials/import", { method: "POST", body: fd }); assert(imp.ok, "import " + imp.status);
  for (const m of (await j(base, "GET", "/api/materials")).library ?? []) await j(base, "POST", `/api/materials/${m.id}/release`, { released_by: "releaser", note: "Checked: EXAMPLE values only, for the e2e test" });

  const b = await chromium.launch({ args: ARGS });
  const errors = [];
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 }, acceptDownloads: true });
  await ctx.addInitScript(INIT("dark"));
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  // ---- 1. upload, 2. confirm once (suggested materials, Looks right)
  await p.goto(base); await p.getByTestId("simple-home").waitFor();
  await p.getByTestId("file-input").setInputFiles(file);
  await p.getByTestId("simple-assembly").waitFor({ timeout: 300000 });
  await p.getByTestId("use-materials").waitFor({ timeout: 120000 });
  await p.getByTestId("use-materials").click();
  await p.waitForFunction(() => /Materials set/.test(document.querySelector('[data-testid="mat-msg"]')?.textContent ?? ""), null, { timeout: 60000 });
  await p.getByTestId("looks-right").click();
  // ---- 3. the plan: one process per body, why, and ONE button
  await p.getByTestId("make-plan").waitFor({ timeout: 300000 });
  const uid = Number(/uploads\/(\d+)/.exec(p.url())[1]);
  const plan = await j(base, "GET", `/api/uploads/${uid}/make-plan`);
  const rows = await p.getByTestId("mk-row").count();
  assert(rows >= 10 && rows <= 20, "plan rows on the first page: " + rows);                // paged (20 per page) even for 24 bodies
  assert.match(await p.getByTestId("make-plan-summary").textContent(), new RegExp(`${plan.parts.length} parts`));
  assert.equal(await p.getByRole("button", { name: "Make production pack" }).count(), 1, "exactly one Make button");
  // owner decision: ribs and plates are made in-house (TEC-MAKE-001 / ING-CLS-SPLATE); only pins and tube stubs are bought (DFM-ASM-001)
  const ribsPlates = plan.parts.filter((x) => /^(Rib|Plate) /.test(x.name));
  assert.equal(ribsPlates.length, 11, "8 ribs and 3 plates in the demo");
  for (const r of ribsPlates) assert(r.role === "rib_plate" && r.choice !== "bought" && r.build === "as_drawn", "made in-house: " + JSON.stringify(r));
  for (const r of ribsPlates.filter((x) => /^Plate /.test(x.name))) assert(r.rule_id === "TEC-MAKE-001" && r.reason.includes("TEC-MAKE-001"), r.reason);
  assert.equal(plan.counts.bought, 7, "bought: 4 pins and 3 tube stubs: " + JSON.stringify(plan.counts));
  assert.notEqual(await p.getByTestId("mk-choice-B007").inputValue(), "bought", "rib 1 shows a made process in the plan");
  await p.locator('[data-testid="mk-row"][data-label="B002"] details summary').click();
  assert((await p.locator('[data-testid="mk-row"][data-label="B002"] details').textContent()).includes("TEC-"), "the reason names the technique rule");
  // change one body: the H tail through the EPP moulded generator (it cannot fit its spar: a real per-part failure the pack must report)
  await p.getByTestId("mk-choice-B003").selectOption("epp_moulded");
  await p.getByTestId("mk-build-B003").waitFor();
  assert.equal(await p.getByTestId("mk-build-B003").inputValue(), "generate");
  // and the strobe (a small fitting) bought instead of made: the plan counts the person's changes
  await p.getByTestId("mk-choice-B006").selectOption("bought");
  const b3 = plan.parts.find((x) => x.label === "B003"); const b6 = plan.parts.find((x) => x.label === "B006");
  const expectChanged = (b3.choice === "epp_moulded" && b3.build === "generate" ? 0 : 1) + (b6.choice === "bought" ? 0 : 1);
  assert.equal(Number((await p.getByTestId("make-changed").textContent()).trim()), expectChanged);
  await p.screenshot({ path: path.join(out, "plan-changed-1500-dark.png"), fullPage: true });
  // ---- 4. Make: progress, then the per-part status and one download
  await p.getByTestId("make-pack-btn").click();
  await p.waitForURL(/\/designs\/\d+/, { timeout: 60000 });
  const did = Number(/designs\/(\d+)/.exec(p.url())[1]);
  await p.getByTestId("simple-making").waitFor({ timeout: 60000 }).catch(() => {});             // may already be done on a fast machine
  await p.getByTestId("simple-result").waitFor({ timeout: 900000 });
  await p.getByTestId("make-status").waitFor();
  const d = await j(base, "GET", `/api/designs/${did}`);
  const c = d.summary.assembly_make.counts;
  assert.equal(c.failed, 1, "one failed part: " + JSON.stringify(c));
  assert(c.bought === 8 && c.ready + c.needs_attention >= 14, JSON.stringify(c));            // 7 bought + the strobe the person switched
  assert.match(await p.getByTestId("make-count-failed").textContent(), /Failed 1/);
  assert.match(await p.getByTestId("make-failed-note").textContent(), /not made/);
  await p.getByTestId("make-count-failed").click();
  assert.equal(await p.getByTestId("mk-status-row").count(), 1);
  assert.match(await p.getByTestId("mk-error").textContent(), /SPAR_DOES_NOT_FIT[\s\S]*What to do/);
  await p.getByTestId("make-counts").getByRole("button", { name: /^All/ }).click();
  assert(await p.getByText("not a structural analysis", { exact: false }).count() >= 1, "the rule-checked-only warning stays");
  const [dl] = await Promise.all([p.waitForEvent("download", { timeout: 600000 }), p.getByTestId("download-pack").click()]);
  const zipPath = path.join(out, dl.suggestedFilename()); await dl.saveAs(zipPath);
  const names = execFileSync("python3", ["-c", "import sys, zipfile; print('\\n'.join(zipfile.ZipFile(sys.argv[1]).namelist()))", zipPath]).toString().trim().split("\n");
  for (const n of ["README.md", "bom.csv", "bom.xlsx", "parts_status.csv", "findings.csv", "assembly.step", "manifest.json", "design_document.md"]) assert(names.includes(n), "pack has " + n);
  assert(names.some((n) => n.startsWith("assembly/")), "pack has work instructions (assembly/)");
  for (const r of d.summary.assembly_make.parts.filter((x) => x.build === "as_drawn" && x.status !== "failed")) assert(names.includes(`parts/${r.part_no}.step`), "as drawn STEP " + r.part_no);
  for (const r of d.summary.assembly_make.parts.filter((x) => x.build === "generate" && x.status !== "failed")) assert(names.some((n) => n.startsWith(`parts/${r.part_no}/`)), "generated section " + r.part_no);
  await p.screenshot({ path: path.join(out, "result-1500-dark.png"), fullPage: true });
  await ctx.close();

  // ---- 5. both themes, desktop and phone: plan and result, no horizontal scroll at 390 px
  for (const theme of ["dark", "light"]) {
    for (const width of [1500, 390]) {
      const cx = await b.newContext({ viewport: { width, height: width > 400 ? 950 : 844 } });
      await cx.addInitScript(INIT(theme));
      const q = await cx.newPage();
      q.on("pageerror", (e) => errors.push(String(e)));
      await q.goto(`${base}/designs/${did}`); await q.getByTestId("make-status").waitFor({ timeout: 120000 });
      await q.waitForTimeout(800);
      if (width < 400) {
        const sw = await q.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        assert(sw <= 1, `no horizontal scroll at 390 px (${theme}, result): ${sw}`);
      }
      await q.getByTestId("make-status").scrollIntoViewIfNeeded();
      await q.screenshot({ path: path.join(out, `result-${width}-${theme}.png`), fullPage: width < 400 });
      await q.goto(`${base}/uploads/${uid}/assembly`); await q.getByTestId("make-plan").waitFor({ timeout: 120000 });
      await q.waitForTimeout(800);
      if (width < 400) {
        const sw = await q.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        assert(sw <= 1, `no horizontal scroll at 390 px (${theme}, plan): ${sw}`);
      }
      await q.getByTestId("make-plan").scrollIntoViewIfNeeded();
      await q.screenshot({ path: path.join(out, `plan-${width}-${theme}.png`), fullPage: width < 400 });
      await cx.close();
    }
  }
  assert.equal(errors.length, 0, errors.join("\n")); await b.close();
  console.log("assembly make OK: upload", uid, "design", did, "counts", JSON.stringify(c), "pack files", names.length);
})().catch((e) => { console.error(e); process.exit(1); });
