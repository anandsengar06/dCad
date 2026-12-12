// Simple mode, remember decisions across revisions (docs/REMEMBER_DECISIONS.md): revision A of the demo airframe is uploaded, confirmed and made
// (the person makes the three sections "as drawn" and buys the strobe); revision B (one body thicker, one renamed, one removed, one new) is uploaded
// into the SAME project: the workspace shows "21 parts same as rev 1 - answers carried over · 1 changed · 2 new · 2 removed" with filters, the changed
// and new bodies highlighted to answer, ONE button to confirm; nothing is used before it. The make plan then offers revision A's choices marked
// "same as rev 1", and the Make runs. Screenshots of the comparison and the plan in dark and light at 1500 and 390 px (no horizontal scroll).
// Usage: node e2e/remember.cjs <baseUrl> <outDir> <repoRoot>          (fresh server; the revision files are written by
//        samples/demo/make_mini_assembly_rev.py with the repo's Python, PYTHON env var or /home/user/dronecad/.venv/bin/python)
const { chromium } = require("playwright");
const assert = require("assert"); const path = require("path"); const fs = require("fs"); const { execFileSync } = require("child_process");
const ARGS = ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];
const j = async (base, m, u, b) => { const r = await fetch(base + u, { method: m, headers: { "content-type": "application/json" }, body: b ? JSON.stringify(b) : undefined });
  const t = await r.text(); if (!r.ok) throw new Error(m + " " + u + " " + r.status + " " + t.slice(0, 300)); return JSON.parse(t); };
const INIT = (theme) => `try { localStorage.setItem("theme", "${theme}"); } catch (e) {}`;
const noScroll = async (q, what) => { const sw = await q.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth); assert(sw <= 1, `no horizontal scroll at 390 px (${what}): ${sw}`); };

(async () => {
  const [base, out, repo] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const py = process.env.PYTHON || "/home/user/dronecad/.venv/bin/python";
  const revA = path.join(out, "uav_rev_a.step"), revB = path.join(out, "uav_rev_b.step");
  for (const [f, v] of [[revA, "a"], [revB, "b"]]) execFileSync(py, [path.join(repo, "samples/demo/make_mini_assembly_rev.py"), f, v], { cwd: repo, stdio: "ignore" });

  const b = await chromium.launch({ args: ARGS });
  const errors = [];
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } });
  await ctx.addInitScript(INIT("dark"));
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => { if (m.type() === "error" && !/409|Conflict/.test(m.text())) errors.push(m.text()); });
  const t0 = Date.now();
  // ---- revision A: upload, Looks right, make the sections as drawn and buy the strobe, Make
  await p.goto(base); await p.getByTestId("simple-home").waitFor();
  await p.getByTestId("file-input").setInputFiles(revA);
  await p.getByTestId("simple-assembly").waitFor({ timeout: 300000 });
  assert.equal(await p.getByTestId("remember").count(), 0, "a first revision has nothing to remember");
  await p.getByTestId("looks-right").click();
  await p.getByTestId("make-plan").waitFor({ timeout: 300000 });
  const uidA = Number(/uploads\/(\d+)/.exec(p.url())[1]);
  for (const l of ["B001", "B002", "B003"]) if (await p.getByTestId(`mk-build-${l}`).count()) await p.getByTestId(`mk-build-${l}`).selectOption("as_drawn");
  await p.getByTestId("mk-choice-B006").selectOption("bought");
  await p.getByTestId("make-pack-btn").click();
  await p.waitForURL(/\/designs\/\d+/, { timeout: 60000 });
  await p.getByTestId("simple-result").waitFor({ timeout: 900000 });
  const dA = Number(/designs\/(\d+)/.exec(p.url())[1]);
  const pid = (await j(base, "GET", `/api/uploads/${uidA}`)).project_id;
  const tA = Math.round((Date.now() - t0) / 1000);

  // ---- revision B into the same project
  await p.goto(base); await p.getByTestId("simple-home").waitFor();
  await p.locator("details.sm-options summary").click();
  await p.getByLabel("Project", { exact: true }).selectOption(String(pid));
  await p.getByTestId("file-input").setInputFiles(revB);
  await p.getByTestId("remember").waitFor({ timeout: 300000 });
  const uidB = Number(/uploads\/(\d+)/.exec(p.url())[1]);
  const m = await j(base, "GET", `/api/uploads/${uidB}/revision-match`);
  assert.equal(m.source.upload_id, uidA); assert.deepEqual(m.counts, { same: 21, changed: 1, new: 2, removed: 2 });
  const sum = (await p.getByTestId("remember-summary").textContent()).replace(/\s+/g, " ");
  assert.match(sum, /21 parts same as rev 1 — answers carried over · 1 changed · 2 new · 2 removed/, sum);
  // nothing applied by looking
  const upB = await j(base, "GET", `/api/uploads/${uidB}`);
  assert.equal(upB.status, "AWAITING_CONFIRMATION"); assert.equal(upB.confirm, null);
  // filters
  await p.getByTestId("remember-f-changed").click();
  assert.equal(await p.getByTestId("remember-row").count(), 1);
  assert.match(await p.locator('[data-testid="remember-row"][data-label="B009"]').textContent(), /Rib 3[\s\S]*Changed: volume 1\.2 → 2 cm³/);
  await p.getByTestId("remember-f-removed").click();
  assert.equal(await p.getByTestId("remember-row").count(), 2);
  await p.getByTestId("remember-f-same").click();
  assert.match(await p.locator('[data-testid="remember-row"][data-label="B006"]').textContent(), /same as rev 1[\s\S]*|made: bought/);
  await p.getByTestId("remember-f-ask").click();
  assert.equal(await p.getByTestId("remember-row").count(), 3);
  assert(await p.getByTestId("remember-confirm").isDisabled(), "the button waits for the highlighted answers");
  assert.match(await p.getByTestId("remember-note").textContent(), /Answer the 3 highlighted parts first/);
  await p.screenshot({ path: path.join(out, "remember-ask-1500-dark.png"), fullPage: true });

  // ---- themes and phone width while the comparison is open (it disappears once confirmed)
  for (const theme of ["dark", "light"]) for (const width of [1500, 390]) {
    const cx = await b.newContext({ viewport: { width, height: width > 400 ? 950 : 844 } });
    await cx.addInitScript(INIT(theme));
    const q = await cx.newPage(); q.on("pageerror", (e) => errors.push(String(e)));
    await q.goto(`${base}/uploads/${uidB}/assembly`); await q.getByTestId("remember").waitFor({ timeout: 120000 });
    await q.waitForTimeout(500);
    if (width < 400) await noScroll(q, `${theme}, comparison`);
    await q.getByTestId("remember").scrollIntoViewIfNeeded();
    await q.screenshot({ path: path.join(out, `remember-${width}-${theme}.png`), fullPage: width < 400 });
    await cx.close();
  }

  // ---- answer the three highlighted ones, confirm once
  await p.getByTestId("rm-ok-B009").click();                                   // keep rib 3 as in revision 1 (a person looked at it)
  await p.getByTestId("rm-role-B019").selectOption("hardware");                // Tube A (renamed Tube 1): answered
  await p.getByTestId("rm-ok-B024").click();                                   // the new bracket: OK as shown
  assert(!(await p.getByTestId("remember-confirm").isDisabled()));
  assert.match(await p.getByTestId("remember-confirm").textContent(), /Confirm all carried over \+ 3 answers/);
  await p.getByTestId("remember-confirm").click();
  await p.getByTestId("make-plan").waitFor({ timeout: 300000 });
  const link = (await j(base, "GET", `/api/uploads/${uidB}/revision-link`)).link;
  assert(link && link.source_upload_id === uidA && link.rule_id === "CHG-REM-001" && link.counts.same === 21, JSON.stringify(link));
  const audit = (await j(base, "GET", "/api/audit?limit=200")).entries.filter((e) => e.action === "upload.revision_carried_over");
  assert.equal(audit.length, 1);
  // the plan offers revision 1's choices, marked
  const plan = await j(base, "GET", `/api/uploads/${uidB}/make-plan`);
  const row = (l) => plan.parts.find((x) => x.label === l);
  assert.equal(row("B006").choice, "bought"); assert.equal(row("B006").carried_from.rev, 1);
  for (const l of ["B001", "B002", "B003"]) assert.notEqual(row(l).build, "generate", l + " stays as drawn like revision 1");
  assert(row("B009").carried_from === null && row("B024").carried_from === null, "changed / new bodies are proposed afresh");
  assert.match(await p.getByTestId("make-carried").textContent(), /made the same way as revision 1/);
  assert((await p.getByTestId("mk-same").count()) >= 10);
  await p.screenshot({ path: path.join(out, "plan-carried-1500-dark.png"), fullPage: true });
  for (const theme of ["dark", "light"]) for (const width of [1500, 390]) {
    const cx = await b.newContext({ viewport: { width, height: width > 400 ? 950 : 844 } });
    await cx.addInitScript(INIT(theme));
    const q = await cx.newPage(); q.on("pageerror", (e) => errors.push(String(e)));
    await q.goto(`${base}/uploads/${uidB}/assembly`); await q.getByTestId("make-plan").waitFor({ timeout: 120000 });
    await q.waitForTimeout(800);
    if (width < 400) await noScroll(q, `${theme}, plan`);
    await q.getByTestId("make-plan").scrollIntoViewIfNeeded();
    await q.screenshot({ path: path.join(out, `plan-carried-${width}-${theme}.png`), fullPage: width < 400 });
    await cx.close();
  }
  // ---- Make revision B
  await p.getByTestId("make-pack-btn").click();
  await p.waitForURL(/\/designs\/\d+/, { timeout: 60000 });
  await p.getByTestId("simple-result").waitFor({ timeout: 900000 });
  const dB = Number(/designs\/(\d+)/.exec(p.url())[1]);
  const d = await j(base, "GET", `/api/designs/${dB}`);
  assert.equal(d.status, "READY");
  const r6 = d.summary.assembly_make.parts.find((x) => x.label === "B006");
  assert.equal(r6.status, "bought");
  await p.screenshot({ path: path.join(out, "result-rev-b-1500-dark.png"), fullPage: true });
  await ctx.close();
  assert.equal(errors.length, 0, errors.join("\n")); await b.close();
  console.log("remember OK: rev A upload", uidA, "design", dA, `(${tA} s)`, "rev B upload", uidB, "design", dB, "counts", JSON.stringify(m.counts), "link", link.id,
              "total", Math.round((Date.now() - t0) / 1000), "s");
})().catch((e) => { console.error(e); process.exit(1); });
