// Renders the caption bars and the title / end cards of the trailer as PNGs with the app's own fonts (Barlow, Barlow Condensed,
// JetBrains Mono from node_modules/@fontsource, so no network and no system fonts are needed). Usage: node overlays.cjs <workDir>
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const work = process.argv[2] || "build/trailer";
const scenes = JSON.parse(fs.readFileSync(path.join(__dirname, "scenes.json"), "utf8"));
const fontDir = path.resolve(__dirname, "..", "..", "frontend", "node_modules", "@fontsource");
const face = (fam, pkg, w, file) => `@font-face{font-family:"${fam}";font-weight:${w};src:url("file://${fontDir}/${pkg}/files/${file}") format("woff2")}`;
const FONTS = [face("Barlow", "barlow", 500, "barlow-latin-500-normal.woff2"), face("Barlow", "barlow", 600, "barlow-latin-600-normal.woff2"),
  face("Barlow Condensed", "barlow-condensed", 600, "barlow-condensed-latin-600-normal.woff2"), face("Barlow Condensed", "barlow-condensed", 700, "barlow-condensed-latin-700-normal.woff2"),
  face("JetBrains Mono", "jetbrains-mono", 400, "jetbrains-mono-latin-400-normal.woff2"), face("JetBrains Mono", "jetbrains-mono", 500, "jetbrains-mono-latin-500-normal.woff2")].join("\n");
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
const CSS = `${FONTS}
*{box-sizing:border-box;margin:0}
body{width:1920px;background:#000;color:#f4f5f7;font-family:"Barlow",sans-serif;-webkit-font-smoothing:antialiased}
.bar{height:180px;border-top:1px solid #5b5f67;background:#000;padding:26px 64px 0;position:relative}
.eyebrow{font:500 20px "JetBrains Mono",monospace;letter-spacing:.14em;text-transform:uppercase;color:#8b929c;display:flex;justify-content:space-between}
.eyebrow b{font-weight:500;color:#c9ced6}
.cap{font:600 40px/1.2 "Barlow",sans-serif;color:#f4f5f7;margin-top:12px;max-width:1790px}
.card{height:1080px;position:relative;overflow:hidden;background:radial-gradient(70% 55% at 50% 100%,#34363b 0%,#0b0b0c 55%,#000 100%);padding:0 140px;display:flex;flex-direction:column;justify-content:center}
.brand{font:500 26px "JetBrains Mono",monospace;letter-spacing:.3em;color:#c9ced6;text-transform:uppercase}
h1{font:700 190px/0.95 "Barlow Condensed",sans-serif;text-transform:uppercase;letter-spacing:.02em;margin:26px 0 34px}
.tag{font:600 56px/1.2 "Barlow",sans-serif;max-width:1500px}
.note{font:400 24px "JetBrains Mono",monospace;letter-spacing:.06em;color:#8b929c;margin-top:48px;text-transform:uppercase}
.big{font:700 112px/1.02 "Barlow Condensed",sans-serif;text-transform:uppercase;letter-spacing:.02em;margin:22px 0}
.sub{font:600 44px/1.3 "Barlow",sans-serif;color:#f0b955;margin-top:30px;max-width:1500px}
.line{width:120px;border-top:3px solid #fff;margin:6px 0 10px}`;
const html = (body) => `<!doctype html><meta charset="utf-8"><style>${CSS}</style><body>${body}</body>`;
const cards = {
  title: html(`<div class="card"><div class="brand">DroneCAD</div><h1>Rough CAD in.<br>Rule-checked out.</h1><div class="line"></div>
    <div class="tag">Drone-part CAD, checked against your rules, with every finding traceable to a rule id.</div>
    <div class="note">Real captures of the running app &middot; sample data from the demo project</div></div>`),
  end: html(`<div class="card"><div class="brand">DroneCAD</div><div class="big">Rule-checked.<br>Not structural analysis.<br>Not airworthiness certification.</div><div class="line"></div>
    <div class="sub">Rule values are placeholders until your engineers release real ones.</div>
    <div class="note">Guide &rsaquo; Tutorial walks through every step shown here</div></div>`),
};
const load = async (p, h, out, id) => { const f = path.resolve(out, id + ".html"); fs.writeFileSync(f, h); await p.goto("file://" + f); };
(async () => {
  const out = path.join(work, "overlays"); fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1920, height: 180 } })).newPage();
  for (const s of scenes.scenes) {
    if (s.card) { await p.setViewportSize({ width: 1920, height: 1080 }); await load(p, cards[s.card], out, s.id); }
    else { await p.setViewportSize({ width: 1920, height: 180 });
      await load(p, html(`<div class="bar"><div class="eyebrow"><b>${esc(s.label)}</b><span>${esc(s.source)}</span></div><div class="cap">${esc(s.caption)}</div></div>`), out, s.id); }
    await p.evaluate(() => document.fonts.ready); await p.waitForTimeout(200);
    const n = await p.evaluate(() => [...document.fonts].filter((f) => f.status === "loaded").length);
    if (n < 2) throw new Error("fonts did not load: " + n);
    await p.screenshot({ path: path.join(out, s.id + ".png") });
    fs.unlinkSync(path.resolve(out, s.id + ".html"));
    console.log("overlay", s.id);
  }
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
