// End-to-end: the guide tutorial and the trailer, in the real dark and light themes.
// Usage: node e2e/tutorial.cjs <baseUrl> <outDir>   (server: any state dir, built frontend; no demo project needed)
const { chromium } = require("playwright");
const assert = require("assert");
const fs = require("fs");

(async () => {
  const [base, out] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const errors = [];
  for (const theme of ["dark", "light"]) {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
    await ctx.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch (e) {} }, theme);
    const page = await ctx.newPage(); await page.addInitScript(() => { try { localStorage.setItem("dronecad.advanced", "1"); } catch (e) {} });
    page.on("pageerror", (e) => errors.push(`[${theme}] pageerror ${e}`));
    page.on("console", (m) => { if (m.type() === "error") errors.push(`[${theme}] ${page.url()} ${m.text()}`); });
    page.on("requestfailed", (r) => { if (/\/trailer\/|\/guide\//.test(r.url()) && !/ERR_ABORTED/.test(r.failure()?.errorText || "")) errors.push(`[${theme}] request failed ${r.url()}`); });
    const realTheme = async () => assert.strictEqual(await page.evaluate(() => document.documentElement.dataset.theme), theme, "data-theme must be the real " + theme);

    async function checkVideo(scope, label) {
      const v = page.locator(`${scope} video`).first();
      await v.waitFor();
      await page.waitForFunction((sel) => { const e = document.querySelector(sel + " video"); return e && e.readyState >= 1; }, scope, { timeout: 30000 });
      const info = await v.evaluate((e) => ({ dur: e.duration, controls: e.controls, preload: e.preload, poster: e.poster, w: e.videoWidth, h: e.videoHeight,
        tracks: [...e.querySelectorAll("track")].map((t) => ({ kind: t.kind, src: t.src, lang: t.srclang })), textTracks: e.textTracks.length, cur: e.currentSrc }));
      assert(info.dur > 30, `${label}: duration ${info.dur} should be > 30 s`);
      assert(info.controls && info.preload === "metadata", `${label}: controls + preload=metadata`);
      assert(info.w === 1920 && info.h === 1080, `${label}: expected 1920x1080, got ${info.w}x${info.h}`);
      assert(info.tracks.length === 1 && info.tracks[0].kind === "captions" && /\.vtt$/.test(info.tracks[0].src), `${label}: captions track`);
      assert(info.textTracks >= 1, `${label}: browser registered the text track`);
      const vtt = await page.evaluate(async (u) => { const r = await fetch(u); return { ok: r.ok, ct: r.headers.get("content-type"), t: await r.text() }; }, info.tracks[0].src);
      assert(vtt.ok && vtt.t.startsWith("WEBVTT") && (vtt.t.match(/-->/g) || []).length >= 8, `${label}: captions file is a WebVTT with cues`);
      const poster = await page.evaluate(async (u) => { const r = await fetch(u); return { ok: r.ok, ct: r.headers.get("content-type") }; }, info.poster);
      assert(poster.ok && /image\/jpeg/.test(poster.ct), `${label}: poster served as an image (${poster.ct})`);
      const rng = await page.evaluate(async (u) => { const r = await fetch(u, { headers: { Range: "bytes=0-99" } }); return { s: r.status, ct: r.headers.get("content-type") }; }, info.cur);
      assert.strictEqual(rng.s, 206, `${label}: range requests (seeking) must work, got ${rng.s}`);
      console.log(`[${theme}] ${label}: ${info.dur.toFixed(1)} s ${info.w}x${info.h} via ${info.cur.split(".").pop()} (${rng.ct}), captions ${vtt.t.match(/-->/g).length} cues`);
    }

    // guide home: tutorial is the first shortcut, the trailer is there and a shortcut points at it
    await page.goto(base + "/guide"); await page.getByTestId("guide-home").waitFor(); await realTheme();
    // Simple mode adds the 3-click quick start as the first shortcut; the tutorial must be next (and still be the "start here if you are new" one)
    const firstLink = page.locator('.gd-tasks li a[href="/guide/tutorial"]').first();
    assert(/tutorial/i.test(await firstLink.innerText()), "an I-want-to shortcut is the tutorial");
    assert(await page.locator(".gd-tasks li a").nth(1).getAttribute("href") === "/guide/tutorial", "the tutorial is within the first two shortcuts");
    assert.strictEqual(await firstLink.getAttribute("href"), "/guide/tutorial");
    const trailerLink = page.locator(".gd-tasks li a", { hasText: /trailer/i });
    assert.strictEqual(await trailerLink.count(), 1, "one Watch-the-trailer shortcut");
    await checkVideo("#trailer", "guide home trailer");
    await trailerLink.click(); await page.waitForTimeout(400);
    assert(await page.locator("#trailer").isVisible(), "trailer section visible after its shortcut");
    await page.screenshot({ path: `${out}/guide-home-${theme}.png` });

    // the Start here section links to the tutorial
    await page.goto(base + "/guide/start-here"); await page.getByTestId("guide-section").waitFor();
    assert(await page.locator('.gd-article a[href="/guide/tutorial"]').count() >= 1, "Start here links to the tutorial");

    // the tutorial (two parts): video at the top, steps 1..17, images load, every internal link resolves
    await firstLink.waitFor().catch(() => {});
    let visited = 0;
    for (const slug of ["tutorial", "tutorial-part-2"]) {
      await page.goto(base + "/guide/" + slug); await page.getByTestId("guide-section").waitFor(); await realTheme();
      if (slug === "tutorial") {
        await checkVideo(".gd-article", "tutorial trailer");
        const atTop = await page.evaluate(() => { const v = document.querySelector(".gd-article figure.gd-video"); const h = document.querySelector(".gd-article h2, .gd-article h3");
          return !!v && !!h && !!(v.compareDocumentPosition(h) & Node.DOCUMENT_POSITION_FOLLOWING); });
        assert(atTop, "the video sits at the top of the tutorial, before its first heading");
      }
      const text = await page.getByTestId("guide-section").innerText();
      assert(/not a structural analysis|NOT a structural analysis/i.test(text) || slug === "tutorial-part-2", "disclaimer in the tutorial intro");
      // images are loading="lazy": bring each into view so it really loads, then check it
      for (const img of await page.locator(".gd-article img").all()) await img.scrollIntoViewIfNeeded();
      await page.waitForFunction(() => [...document.images].every((i) => i.complete), null, { timeout: 20000 });
      await page.evaluate(() => window.scrollTo(0, 0));
      const bad = await page.evaluate(() => [...document.images].filter((i) => !i.naturalWidth).map((i) => i.src));
      assert.deepStrictEqual(bad, [], "all tutorial images load");
      const n = await page.locator(".gd-article img").count(); assert(n >= 8, `${slug}: screenshots present (${n})`);
      await page.screenshot({ path: `${out}/${slug}-${theme}.png`, fullPage: false });
    }
    const hrefs = new Set();
    for (const slug of ["tutorial", "tutorial-part-2"]) {
      await page.goto(base + "/guide/" + slug); await page.getByTestId("guide-section").waitFor();
      for (const h of await page.locator(".gd-article a[href^='/']").evaluateAll((as) => as.map((a) => a.getAttribute("href")))) hrefs.add(h);
    }
    assert(hrefs.size >= 20, "tutorial has internal links to walk (" + hrefs.size + ")");
    for (const h of hrefs) {
      await page.goto(base + h); await page.waitForLoadState("networkidle");
      const [path, hash] = h.split("#");
      if (path.startsWith("/guide")) {
        assert(!(await page.locator(".alert.warn", { hasText: "There is no guide section" }).count()), `${h}: guide section missing`);
        if (path !== "/guide") await page.getByTestId("guide-section").first().waitFor();
        if (hash) assert(await page.evaluate((id) => !!document.getElementById(id), hash), `${h}: anchor missing`);
      } else if (path === "/demo") {
        await page.getByText("Demo tour", { exact: false }).first().waitFor();
      } else assert.fail("unexpected link " + h);
      assert(!(await page.getByText("Page not found").count()), `${h}: page not found`);
      visited++;
    }
    console.log(`[${theme}] walked ${visited} internal links`);
    await ctx.close();
  }
  assert.strictEqual(errors.length, 0, "console / request errors:\n" + errors.join("\n"));
  console.log("TUTORIAL E2E OK, no console errors");
  await browser.close();
})().catch((e) => { console.error("TUTORIAL E2E FAILED", e); process.exit(1); });
