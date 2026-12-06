// Guide integrity test. Usage (from frontend/): node scripts/test-guide.mjs   (also part of npm run test:unit)
// Checks that every guide section file is well formed and numbered once, every internal link and anchor resolves, every image and
// the trailer files exist, the "I want to..." shortcuts point at real sections, every error CODE named in the tutorial exists in the
// backend source, and docs/USER_GUIDE.md is up to date.
import { build } from "esbuild";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const dir = mkdtempSync(join(tmpdir(), "guide-unit-"));
const outfile = join(dir, "markdown.mjs");
await build({ entryPoints: [join(root, "src/guide/markdown.tsx")], bundle: true, format: "esm", outfile, logLevel: "silent",
  platform: "node", jsx: "automatic" });
const md = await import(pathToFileURL(outfile).href);

const gdir = join(root, "src/guide");
const files = readdirSync(gdir).filter((f) => /\.md$/.test(f)).sort();
let n = 0;
const t = (name, fn) => { try { fn(); n++; console.log("ok  ", name); } catch (e) { console.error("FAIL", name, e.message); process.exitCode = 1; } };

const sections = files.map((f) => {
  const m = /^(\d+)-([\w-]+)\.md$/.exec(f);
  const text = readFileSync(join(gdir, f), "utf8");
  return { f, ok: !!m, order: m ? Number(m[1]) : -1, slug: m ? m[2] : "", text, blocks: md.parse(text) };
});
const bySlug = new Map(sections.map((s) => [s.slug, s]));

t("every guide file is named NN-slug.md with a unique number and slug (so sections.ts registers it)", () => {
  for (const s of sections) assert(s.ok, `${s.f} does not match NN-slug.md`);
  assert.equal(new Set(sections.map((s) => s.order)).size, sections.length, "duplicate section number");
  assert.equal(bySlug.size, sections.length, "duplicate slug");
  for (const s of sections) assert.equal(s.blocks.filter((b) => b.t === "h" && b.level === 1).length, 1, `${s.f}: exactly one # title`);
});

const sectionsTs = readFileSync(join(gdir, "sections.ts"), "utf8");
t("sections.ts loads every md file by glob and has a group for the tutorial", () => {
  assert(sectionsTs.includes('import.meta.glob("./*.md"'));
  assert(/\[43, "Tutorial"\]/.test(sectionsTs), "GROUPS has no entry for section 43");
  for (const s of sections.filter((x) => x.order >= 43)) assert(s.order >= 43);
});

const appTsx = readFileSync(join(root, "src/App.tsx"), "utf8");
const routes = [...appTsx.matchAll(/path="([^"]+)"/g)].map((m) => m[1]);
const routeRe = routes.filter((r) => r !== "*").map((r) => new RegExp("^" + r.replace(/:[\w]+/g, "[^/]+") + "$"));

function checkLink(href, where) {
  if (/^https?:\/\//.test(href) || href.startsWith("#")) return;
  const [path, hash] = href.split("#");
  const gm = /^\/guide(?:\/([\w-]+))?$/.exec(path);
  if (gm) {
    const slug = gm[1];
    if (!slug) { if (hash) assert(hash === "trailer" && readFileSync(join(root, "src/pages/Guide.tsx"), "utf8").includes('id="trailer"'), `${where}: /guide#${hash} has no target`); return; }
    if (slug === "all") return;
    const s = bySlug.get(slug);
    assert(s, `${where}: no guide section "${slug}"`);
    if (hash) assert(s.blocks.some((b) => b.t === "h" && b.id === hash), `${where}: no heading "#${hash}" in ${slug}`);
    return;
  }
  assert(routeRe.some((r) => r.test(path)), `${where}: ${href} is not a route of the app`);
}
const linksOf = (text) => [...text.matchAll(/\[[^\]]*\]\(([^)\s]+)\)/g)].map((m) => m[1]).filter((h) => !/^!/.test(h));

t("every internal link in every section resolves to a section, anchor or app route", () => {
  for (const s of sections) for (const h of linksOf(s.text)) if (!/^\/(guide|trailer)\/[\w.-]+\.(png|jpe?g|webp|svg|mp4)$/.test(h) || /^\/guide\/\w+$/.test(h)) checkLink(h, s.f);
});

t("every shortcut on the guide home (TASKS) resolves, the Simple mode quick start is first and the tutorial second", () => {
  const tasks = [...sectionsTs.matchAll(/\{ label: "([^"]+)", to: "([^"]+)" \}/g)];
  assert(tasks.length > 20);
  for (const [, , to] of tasks) checkLink(to, "TASKS");
  assert.equal(tasks[0][2], "/guide/quick-start", "the quick start is the first shortcut"); assert.equal(tasks[1][2], "/guide/tutorial", "the tutorial is the second shortcut");
  assert(tasks.some(([, label, to]) => /trailer/i.test(label) && to === "/guide#trailer"), "a Watch-the-trailer shortcut exists");
});

t("every image in the guide exists in public/guide, and is only a safe local path", () => {
  for (const s of sections) for (const b of s.blocks.flatMap((x) => (x.t === "quote" ? x.blocks : [x]))) {
    if (b.t !== "img") continue;
    assert(/^\/guide\/[\w.-]+\.(png|jpe?g|webp|svg)$/i.test(b.src), `${s.f}: unsafe image path ${b.src}`);
    assert(existsSync(join(root, "public", b.src)), `${s.f}: missing image ${b.src}`);
  }
});

t("every video line points at a trailer with mp4, poster and captions in public/trailer", () => {
  let found = 0;
  for (const s of sections) for (const b of s.blocks) if (b.t === "video") {
    found++;
    for (const ext of ["mp4", "vtt"]) assert(existsSync(join(root, "public/trailer", `${b.base}.${ext}`)), `${s.f}: missing ${b.base}.${ext}`);
    assert(existsSync(join(root, "public/trailer", `${b.base}-poster.jpg`)), `${s.f}: missing poster`);
  }
  assert(found >= 1, "the tutorial embeds the trailer");
  const bad = md.parse("!video[x](https://evil.example/a.mp4)\n!video[x](/trailer/../a.mp4)");
  assert(!bad.some((b) => b.t === "video"), "a video line outside /trailer/ must not parse as a video");
});

t("the tutorial exists (section 43), is linked from Start here, and says what the app does not do", () => {
  const tut = bySlug.get("tutorial"), p2 = bySlug.get("tutorial-part-2");
  assert(tut && tut.order === 43 && p2 && p2.order === 44);
  assert(linksOf(bySlug.get("start-here").text).includes("/guide/tutorial"));
  const all = (tut.text + p2.text).toLowerCase();
  for (const w of ["not a structural analysis", "not an airworthiness certification", "placeholder", "separation_of_duties"]) assert(all.includes(w), `tutorial lacks "${w}"`);
  for (let i = 1; i <= 17; i++) assert(new RegExp(`^## ${i}\\. `, "m").test(tut.text + "\n" + p2.text), `tutorial step ${i} missing`);
});

t("every error CODE named in the tutorial exists in the backend source", () => {
  const be = join(root, "..", "backend", "dronecad");
  const src = [];
  const walk = (d) => { for (const e of readdirSync(d)) { const p = join(d, e); if (statSync(p).isDirectory()) walk(p); else if (/\.py$/.test(e)) src.push(readFileSync(p, "utf8")); } };
  walk(be);
  const blob = src.join("\n");
  const tut = bySlug.get("tutorial").text + bySlug.get("tutorial-part-2").text;
  const codes = new Set([...tut.matchAll(/`([A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+)`/g)].map((m) => m[1]).filter((c) => !/^DRONECAD_/.test(c)));
  assert(codes.size > 15, "expected the troubleshooting table codes");
  for (const c of codes) assert(blob.includes(c), `code ${c} is not in the backend source`);
});

t("docs/USER_GUIDE.md is up to date", () => {
  execFileSync("node", [join(root, "scripts/build-guide-md.mjs"), "--check"], { stdio: "pipe" });
});

console.log(`${n} guide checks passed`);
