// Captures the real app, running, for the trailer. Usage: node capture.cjs <setup|shoot|all> <baseUrl> <workDir>
//   setup : changes state on a FRESH server (builds the demo project, uploads and generates a real wing, saves a point mass,
//           submits it for review, imports and releases the EXAMPLE materials, uploads the sample assembly) and takes the shots that
//           show a before/after state. Writes <workDir>/state.json.
//   shoot : takes the remaining shots from the state setup left behind (can be re-run).
// Every shot is a real 1920x900 viewport of the app at device scale 2 (3840x1800 PNG, the 2.13:1 shape of the video's picture
// area, so the app is filmed at its true 1920 px width with the two-row header, see docs/TRAILER.md), dark theme (the data-theme attribute is asserted), so the
// render step can zoom and pan without blur. Nothing here draws, edits or fakes UI.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [mode = "all", base = "http://localhost:8953", work = "build/trailer"] = process.argv.slice(2);
const repo = path.resolve(__dirname, "..", "..");
const shots = path.join(work, "shots");
fs.mkdirSync(shots, { recursive: true });
const stateFile = path.join(work, "state.json");
const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : {};
const save = () => fs.writeFileSync(stateFile, JSON.stringify(state, null, 1));
// the server is busy while it builds the demo, so a dropped connection is retried, not fatal
const api = async (p, opt) => {
  for (let i = 0; i < 30; i++) {
    try { const r = await fetch(base + p, opt); const t = await r.text(); try { return JSON.parse(t); } catch (e) { return { raw: t, status: r.status }; } }
    catch (e) { await new Promise((r) => setTimeout(r, 4000)); }
  }
  throw new Error("server not reachable: " + p);
};

(async () => {
  const b = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const ctx = await b.newContext({ viewport: { width: 1920, height: 900 }, deviceScaleFactor: 2 });
  await ctx.addInitScript(() => { try { localStorage.setItem("theme", "dark"); } catch (e) {} });
  const p = await ctx.newPage();
  const errs = [];
  p.on("pageerror", (e) => errs.push(String(e)));
  p.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errs.push(m.text()); });
  const go = async (u, w = 2500) => {
    await p.goto(base + u); await p.waitForLoadState("networkidle"); await p.waitForTimeout(w);
    const t = await p.evaluate(() => document.documentElement.dataset.theme);
    if (t !== "dark") throw new Error(`data-theme is ${t}, expected dark`);
  };
  const shot = async (n) => { await p.screenshot({ path: path.join(shots, n + ".png") }); console.log("shot", n); };
  const scrollTop = async (y) => { await p.evaluate((v) => window.scrollTo(0, v), y); await p.waitForTimeout(500); };
  const scrollToEl = async (loc, off = 100) => { await loc.first().evaluate((e, o) => window.scrollTo(0, e.getBoundingClientRect().top + window.scrollY - o), off); await p.waitForTimeout(600); };
  const toTabs = () => scrollToEl(p.locator("[role=tab]"), 100);
  const toText = (t, off) => scrollToEl(p.getByText(t, { exact: false }), off);

  if (mode === "setup" || mode === "all") {
    // ---- demo project (real generators; takes a few minutes)
    const cur = await api("/api/demo-project");
    if (cur.state !== "ready") await api("/api/demo-project", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
    for (let i = 0; i < 600; i++) {
      const s = await api("/api/demo-project");
      if (s.state === "ready") break;
      if (s.state === "failed") throw new Error("demo build failed: " + JSON.stringify(s.error));
      await new Promise((r) => setTimeout(r, 3000));
    }
    // ---- a real wing, from the sample file
    await go("/");
    await p.setInputFiles("input[type=file]", path.join(repo, "samples/cad/wing_rough.step"));
    await p.getByLabel("New project name").fill("Trailer wing");
    await p.getByLabel("Part type").selectOption({ label: "wing" });
    await p.waitForTimeout(600); await scrollTop(40); await shot("01-upload");
    await p.getByRole("button", { name: "Upload & start" }).click();
    await p.waitForURL(/\/uploads\/\d+\/confirm/, { timeout: 180000 });
    state.wingUpload = Number(/uploads\/(\d+)/.exec(p.url())[1]);
    await p.waitForLoadState("networkidle"); await p.waitForTimeout(4000); await scrollTop(60); await shot("02-confirm");
    await p.getByLabel("Confirmed by").fill("A. Designer");
    await p.getByRole("button", { name: "Confirm and build model" }).click();
    await p.waitForURL(/\/projects\/\d+/, { timeout: 120000 });
    await go(`/uploads/${state.wingUpload}/design`);
    await p.getByLabel("Aircraft per month").fill("20"); await p.waitForTimeout(1200);
    await p.getByText("Printed wing, tail and fuselage segments").click(); await p.waitForTimeout(800);
    await scrollTop(120); await shot("04-technique");
    await p.getByLabel("Created by").fill("A. Designer");
    await p.getByRole("button", { name: "Generate design" }).click();
    await p.waitForURL(/\/designs\/\d+/, { timeout: 60000 });
    state.design = Number(/designs\/(\d+)/.exec(p.url())[1]);
    await p.getByText("READY", { exact: true }).first().waitFor({ timeout: 900000 });
    save();
    // ---- balance before and after a battery
    await go(`/designs/${state.design}?tab=balance`); await toTabs(); await shot("07a-balance-before");
    await p.getByRole("button", { name: "Add point mass" }).click(); await p.waitForTimeout(400);
    await p.getByLabel("Point mass 1 name").fill("Battery");
    await p.getByLabel("Point mass 1 mass_g").fill("180");
    await p.getByLabel("Point mass 1 x_mm").fill("-60"); await p.getByLabel("Point mass 1 y_mm").fill("0"); await p.getByLabel("Point mass 1 z_mm").fill("0");
    await p.getByLabel("Saved by").fill("A. Designer");
    await p.getByRole("button", { name: "Save point masses" }).click(); await p.waitForTimeout(3500);
    await toTabs(); await shot("07b-balance-after");
    // ---- submit for review (the author cannot approve: that is the point of the release scene)
    await go(`/designs/${state.design}`);
    await p.getByRole("button", { name: "Submit for review" }).first().click();
    await p.getByLabel("Note for the reviewers").fill("Balance checked. Needs a second person to review.");
    await p.getByRole("button", { name: "Submit", exact: true }).click(); await p.waitForTimeout(3500);
    // ---- materials: EXAMPLE values from samples/demo (labelled illustrative), released by the owner, then the sample assembly
    await go("/materials");
    await p.setInputFiles("input[type=file]", path.join(repo, "samples/demo/EXAMPLE_materials.csv"));
    await p.getByLabel("Source note").fill("EXAMPLE values from samples/demo (trailer capture, not datasheet data)");
    await p.getByRole("button", { name: "Import as proposals" }).click(); await p.waitForTimeout(3000);
    for (let i = 0; i < 5; i++) {
      await p.locator("button:has-text('Release for use')").first().click();
      await p.getByLabel(/release note/).fill("Checked: EXAMPLE values only, for the trailer capture");
      await p.getByRole("button", { name: "Verify and release" }).click(); await p.waitForTimeout(1500);
    }
    await go("/");
    await p.setInputFiles("input[type=file]", path.join(repo, "samples/demo/mini_uav_assembly.step"));
    await p.getByLabel("New project name").fill("Trailer assembly");
    await p.getByRole("button", { name: "Upload & start" }).click();
    await p.waitForURL(/\/uploads\/\d+\/(confirm|assembly)/, { timeout: 240000 });
    state.asmUpload = Number(/uploads\/(\d+)/.exec(p.url())[1]);
    save();
  }

  if (mode === "shoot" || mode === "all") {
    if (!state.design) throw new Error("run setup first (state.json has no design)");
    const tour = await api("/api/demo-project/tour");
    const link = (id) => { const s = (tour.steps || []).find((x) => x.id === id); if (!s) throw new Error("demo tour has no step " + id); return s.link; };
    // assembly page: skip column, material table, then the auto-assign preview (nothing is applied)
    await go(`/uploads/${state.asmUpload}/confirm`, 4000);
    await toText("Material per body", 110); await shot("03a-assembly");
    await p.getByRole("button", { name: "Auto-assign" }).click(); await p.waitForTimeout(800);
    await p.getByRole("button", { name: "Preview", exact: true }).click(); await p.waitForTimeout(3000); await shot("03b-autoassign");
    // real design
    await go(`/designs/${state.design}?tab=validation`); await toTabs(); await shot("05-validation");
    await go(`${link("viewer")}`, 7000); await shot("06-viewer");
    await go(`/designs/${state.design}`); await toText("Release sign-off", 110); await shot("11-release");
    await go(`/designs/${state.design}?tab=export`); await toTabs(); await shot("12-export");
    // demo project
    const fus = link("fuselage");
    await go(link("bay"), 3500);
    await p.getByRole("button", { name: "Show" }).first().click().catch(() => {}); await p.waitForTimeout(2500);
    await toText("Generate the printable bay set", 110); await shot("08a-bay");
    await go(link("fitcheck"), 3000); await scrollTop(40); await shot("08b-fitcheck");
    await go(`${fus}?tab=harness`); await toTabs(); await shot("09a-harness");
    await go(`${fus}?tab=keepout`, 3500); await toTabs(); await shot("09b-keepout");
    await go(`${fus}?tab=mounts`);
    await p.getByRole("button", { name: "Check mounts" }).click(); await p.waitForTimeout(12000); await toTabs(); await shot("10a-mounts");
    await go(`${fus}?tab=recovery`);
    await p.getByRole("button", { name: "Check recovery system" }).click(); await p.waitForTimeout(8000); await toTabs(); await shot("10b-recovery");
  }
  fs.writeFileSync(path.join(work, "console-errors.txt"), errs.join("\n"));
  console.log("console/page errors:", errs.length);
  await b.close();
})().catch((e) => { console.error("CAPTURE FAILED", e); process.exit(1); });
