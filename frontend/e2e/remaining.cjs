// E2E for the Checks page (linkage, living hinge, mesh guard, snapshot parity). Usage: node e2e/remaining.cjs <baseUrl> <sampleDir> <outDir>
const { chromium } = require("playwright");
const path = require("path");
const assert = require("assert");

(async () => {
  const [base, samples, out] = process.argv.slice(2);
  const browser = await chromium.launch();
  const errors = [];
  for (const scheme of ["dark", "light"]) {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 }, colorScheme: scheme });
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    await page.addInitScript((s) => { try { localStorage.setItem("theme", s); } catch (e) {} }, scheme);
    await page.goto(base);
    // an uploaded STL gets the guard at upload; create a project and upload the sample wing mesh
    const pid = await page.evaluate(async () => (await (await fetch("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "E2E checks" }) })).json()).id);
    const uid = await page.evaluate(async ([pid, name, bytes]) => {
      const fd = new FormData(); fd.append("file", new Blob([new Uint8Array(bytes)]), name); fd.append("part_hint", "auto");
      return (await (await fetch(`/api/projects/${pid}/uploads`, { method: "POST", body: fd })).json()).id;
    }, [pid, "wing_rough.stl", [...require("fs").readFileSync(path.join(samples, "wing_rough.stl"))]]);

    await page.goto(base + "/remaining");
    await page.getByRole("heading", { name: "Servo linkage" }).waitFor();
    assert(await page.getByText("not structural analysis and not airworthiness").count());
    await page.getByRole("button", { name: "Check linkage" }).click();
    const lr = page.getByTestId("linkage-result"); await lr.waitFor();
    assert((await lr.innerText()).includes("58.788"), "rod length sqrt(60^2-12^2) = 58.788");
    await page.getByRole("button", { name: "Check hinge" }).click();
    const hr = page.getByTestId("hinge-result"); await hr.waitFor();
    assert((await hr.innerText()).includes("1.9635") || (await hr.innerText()).includes("1.96"), "hinge strain 1.96 %");
    await page.getByLabel("Upload number").fill(String(uid));
    await page.getByRole("button", { name: "Check mesh" }).click();
    const mr = page.getByTestId("mesh-result"); await mr.waitFor();
    assert((await mr.innerText()).match(/triangles/));
    await page.getByRole("button", { name: "Repair preview" }).click();
    assert((await page.getByTestId("repair-preview").innerText()).includes("applied = false"));
    // the confirmed repair: a closed 40 x 20 x 10 mm box plus one collapsed triangle, repaired into a NEW upload
    const box = (() => {
      const v = [[0,0,0],[40,0,0],[40,20,0],[0,20,0],[0,0,10],[40,0,10],[40,20,10],[0,20,10]];
      const f = [[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]];
      const tris = f.map((t) => t.map((i) => v[i])); tris.push([[0,0,0],[20,0,0],[40,0,0]]);       // the collapsed one
      return "solid box\n" + tris.map((t) => "facet normal 0 0 0\nouter loop\n" + t.map((p) => `vertex ${p[0]} ${p[1]} ${p[2]}`).join("\n") + "\nendloop\nendfacet").join("\n") + "\nendsolid box\n";
    })();
    const bad = await page.evaluate(async ([pid, text]) => {
      const fd = new FormData(); fd.append("file", new Blob([text]), "bracket.stl"); fd.append("part_hint", "auto");
      return (await (await fetch(`/api/projects/${pid}/uploads`, { method: "POST", body: fd })).json()).id;
    }, [pid, box]);
    await page.getByLabel("Upload number").fill(String(bad));
    await page.getByRole("button", { name: "Repair preview" }).click();
    await page.getByTestId("repair-confirm").waitFor();
    assert(await page.getByRole("button", { name: "Make a repaired copy" }).isDisabled(), "needs a name before it can be pressed");
    await page.getByLabel("Who confirms the repair").fill("E2E tester");
    await page.getByRole("button", { name: "Make a repaired copy" }).click();
    const done = page.getByTestId("repair-done"); await done.waitFor();
    assert((await done.innerText()).includes("bracket_repaired.stl") && (await done.innerText()).includes("is unchanged"));
    const orig = await page.evaluate(async (id) => (await (await fetch(`/api/uploads/${id}`)).json()).filename, bad);
    assert.strictEqual(orig, "bracket.stl", "the original upload keeps its name");
    await page.getByTestId("card-parity").getByText("Snapshot parity").waitFor();
    await page.screenshot({ path: path.join(out, `checks_${scheme}.png`), fullPage: true });
    await ctx.close();
  }
  await browser.close();
  assert.deepStrictEqual(errors.filter((e) => !/favicon|Failed to load resource/.test(e)), [], "no console errors");
  console.log("remaining e2e passed");
})().catch((e) => { console.error(e); process.exit(1); });
