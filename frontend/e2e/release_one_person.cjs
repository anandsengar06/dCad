// One-person design release, end to end, in the real dark (1500 px) and light (390 px) themes.
// Usage: node e2e/release_one_person.cjs <baseUrl> <outDir> <repoRoot>
// Run it against a FRESH server with DRONECAD_AUTH=off whose DRONECAD_CONFIG_DIR is a TEMP COPY of config/.
// Generates a printed wing from samples/cad/wing_rough.step through the API, then in the browser: the Release panel shows the
// one-person policy, Release stays disabled until every blocking check has a waiver reason (placeholder rule values always block
// with the shipped rules), a too-short reason is refused, Release writes the release record (state RELEASED, released by the
// typed name, waivers on the record, audit entries) and the standing "rule-checked" warning stays. Fails on any console error.
const { chromium, request } = require("playwright");
const path = require("path");
const fs = require("fs");
const assert = require("assert");

const NAME = "Ana Engineer";
const WHY = "Prototype for ground tests only; rule values to be released before series production.";

(async () => {
  const [base, out, root] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const api = await request.newContext({ baseURL: base });
  const j = async (r) => { const t = await r.text(); assert(r.ok(), `${r.status()} ${t}`); return JSON.parse(t); };
  assert.equal((await j(await api.get("/api/auth/me"))).mode, "off", "run this against a server with DRONECAD_AUTH=off");

  // ---- a generated design (real CAD), through the API
  const pid = (await j(await api.post("/api/projects", { data: { name: "One-person release" } }))).id;
  const up = await j(await api.post(`/api/projects/${pid}/uploads`, { multipart: { part_hint: "auto",
    file: { name: "wing_rough.step", mimeType: "application/octet-stream", buffer: fs.readFileSync(path.join(root, "samples/cad/wing_rough.step")) } } }));
  let u = up;                                              // ingest runs in the background: wait for it
  for (let i = 0; i < 300 && !(u.ingest && u.ingest.analysis) && u.status !== "FAILED"; i++) { await new Promise((r) => setTimeout(r, 1000)); u = await j(await api.get(`/api/uploads/${up.id}`)); }
  assert(u.ingest && u.ingest.analysis, "upload analysed: " + (u.error || u.status));
  const a = u.ingest.analysis;
  await j(await api.post(`/api/uploads/${up.id}/confirm`, { data: { part_class: a.part_class, unit_scale: a.unit_scale,
    accept_unit_scale: a.unit_needs_confirmation, confirmed_by: "e2e", material_id: "epp_30" } }));
  for (let i = 0; i < 300 && u.status !== "READY" && u.status !== "FAILED"; i++) { await new Promise((r) => setTimeout(r, 1000)); u = await j(await api.get(`/api/uploads/${up.id}`)); }
  assert.equal(u.status, "READY", "upload published: " + (u.error || u.status));
  let d = await j(await api.post(`/api/uploads/${up.id}/designs`, { data: { method: "print", printer_id: "bambu_h2s", material_id: "petg", segments: 2, created_by: "e2e" } }));
  const did = d.id;
  for (let i = 0; i < 600 && !["READY", "FAILED"].includes(d.status); i++) { await new Promise((r) => setTimeout(r, 1000)); d = await j(await api.get(`/api/designs/${did}`)); }
  assert.equal(d.status, "READY", "design generated: " + (d.error || d.status));
  const st0 = await j(await api.get(`/api/designs/${did}/release`));
  assert(st0.actions.release_now.allowed, "one-person release offered: " + st0.actions.release_now.reason);
  const blockers = st0.blockers.filter((b) => !b.waived && b.waivable);
  assert(blockers.some((b) => b.kind === "placeholder_rules"), "placeholder rule values block with the shipped rules");

  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  const shots = [];
  let allowFail = 0;
  const open = async (theme, width) => {
    const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 950 } });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} }, theme);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`[${theme} ${width}] ${e}`));
    page.on("console", (m) => { if (m.type() !== "error") return; if (allowFail > 0 && /status of 4\d\d/.test(m.text())) { allowFail--; return; } errors.push(`[${theme} ${width}] ${m.text()}`); });
    await page.goto(`${base}/designs/${did}#release`);
    await page.getByTestId("release-now").waitFor({ timeout: 120000 });
    return { ctx, page };
  };
  const panel = (page) => page.locator("#release");
  const noHScroll = async (page, what) => {
    const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
    assert(w[0] <= w[1] + 1, `${what}: no horizontal page scroll (scrollWidth ${w[0]} > ${w[1]})`);
  };

  // ---- light, 390 px: the panel before release
  {
    const { ctx, page } = await open("light", 390);
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "light");
    await noHScroll(page, "light 390 design page");
    for (const b of blockers) await page.getByTestId(`waive-${b.kind}`).fill(WHY);
    await panel(page).scrollIntoViewIfNeeded();
    await panel(page).screenshot({ path: path.join(out, "light_390_release_panel.png") });
    shots.push(path.join(out, "light_390_release_panel.png"));
    await ctx.close();
  }

  // ---- dark, 1500 px: release it
  {
    const { ctx, page } = await open("dark", 1500);
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark");
    assert.match(await page.getByTestId("release-policy").innerText(), /REL-SOD-001[\s\S]*one person may release/);
    assert.match(await panel(page).innerText(), /NOT been structurally analysed[\s\S]*NOT an airworthiness certification/i, "standing warning kept");
    for (const s of ["Submit for review", "Review: approve", "Approve release"]) assert.equal(await panel(page).getByRole("button", { name: s }).count(), 0, s + " hidden");
    const btn = page.getByTestId("release-now-btn");
    assert(await btn.isDisabled(), "Release is disabled while a blocking check has no waiver reason");
    assert.match(await page.getByTestId("release-needs-waiver").innerText(), /Placeholder rule values/);
    // server: a too-short reason is refused, nothing recorded
    allowFail++;
    const short = await page.evaluate(async (id) => { const r = await fetch(`/api/designs/${id}/release/now`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ waivers: [{ blocker: "placeholder_rules", reason: "ok" }] }) }); return [r.status, (await r.json()).detail]; }, did);
    assert.equal(short[0], 422, JSON.stringify(short)); assert.match(short[1], /^COMMENT_REQUIRED/);
    assert.equal((await j(await api.get(`/api/designs/${did}/release`))).timeline.length, 0, "nothing recorded");
    await page.getByTestId("release-name").fill(NAME);
    await page.getByTestId("release-note").fill("Ground-test article.");
    for (const b of blockers) await page.getByTestId(`waive-${b.kind}`).fill(WHY);
    assert(await btn.isEnabled(), "Release enabled once every blocking check has a reason");
    await panel(page).scrollIntoViewIfNeeded();
    await panel(page).screenshot({ path: path.join(out, "dark_1500_release_ready.png") });
    shots.push(path.join(out, "dark_1500_release_ready.png"));
    await btn.click();
    await page.getByText("Download released package (.zip)").waitFor({ timeout: 300000 });
    const st = await j(await api.get(`/api/designs/${did}/release`));
    assert.equal(st.state, "RELEASED");
    assert.equal(st.release_record.released_by.username, NAME, "released by the typed name");
    const rec = (await j(await api.get(`/api/designs/${did}/release/record`))).record;
    assert.deepEqual(rec.waivers.map((w) => w.blocker).sort(), blockers.map((b) => b.kind).sort());
    assert(rec.waivers.every((w) => w.by.username === NAME && w.reason === WHY));
    const audit = await j(await api.get(`/api/audit?entity_type=design&entity_id=${did}`));
    const acts = audit.entries.filter((e) => e.action.startsWith("design.") && e.actor === NAME).map((e) => e.action).reverse();
    assert.deepEqual(acts.filter((x) => x !== "design.waiver"), ["design.submit", "design.approve", "design.release"], acts.join(","));
    await panel(page).scrollIntoViewIfNeeded();
    await panel(page).screenshot({ path: path.join(out, "dark_1500_released.png") });
    shots.push(path.join(out, "dark_1500_released.png"));
    await ctx.close();
  }
  await browser.close();
  assert.deepEqual(errors, [], "browser console stayed clean:\n" + errors.join("\n"));
  console.log("release_one_person e2e OK", JSON.stringify({ design: did, shots }));
})().catch((e) => { console.error(e); process.exit(1); });
