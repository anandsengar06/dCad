// The user guide: one Markdown file per section in this folder (NN-slug.md), bundled at build time with Vite's ?raw
// import so the guide works offline (desktop installer, servers without internet). docs/USER_GUIDE.md is generated from
// the same files by scripts/build-guide-md.mjs.
import { Block, parse, plain } from "./markdown";

const files = import.meta.glob("./*.md", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

export interface Section { slug: string; order: number; title: string; summary: string; group: string; blocks: Block[]; text: string;
  headings: { id: string; text: string; level: number }[] }

// Table-of-contents groups, by section number.
const GROUPS: [number, string][] = [[1, "Getting started"], [4, "Design step by step"], [14, "Manufacturing"], [19, "Sign-off and admin"], [22, "Reference"], [43, "Tutorial"]];

export const SECTIONS: Section[] = Object.entries(files).map(([path, md]) => {
  const m = /\.\/(\d+)-([\w-]+)\.md$/.exec(path)!;
  const order = Number(m[1]);
  const blocks = parse(md);
  const h1 = blocks.find((b) => b.t === "h" && b.level === 1);
  const first = blocks.find((b) => b.t === "p");
  return {
    slug: m[2], order, blocks: blocks.filter((b) => b !== h1),
    title: h1 && h1.t === "h" ? plain(h1.text) : m[2],
    summary: first && first.t === "p" ? plain(first.text).replace(/^You will:?\s*/i, "") : "",
    group: [...GROUPS].reverse().find(([n]) => order >= n)?.[1] ?? "",
    text: plain(md).toLowerCase(),
    headings: blocks.filter((b): b is Extract<Block, { t: "h" }> => b.t === "h" && b.level === 2).map((b) => ({ id: b.id, text: plain(b.text), level: b.level })),
  };
}).sort((a, b) => a.order - b.order);

export const bySlug = (s: string | undefined) => SECTIONS.find((x) => x.slug === s);

/** Plain-text search over every section: each hit names the section, the nearest heading above it and a snippet. */
export function search(q: string, limit = 40) {
  const words = q.toLowerCase().split(/\s+/).filter((w) => w.length > 1);
  if (!words.length) return [];
  const hits: { section: Section; heading: { id: string; text: string } | null; snippet: string; score: number }[] = [];
  for (const s of SECTIONS) {
    let heading: { id: string; text: string } | null = null;
    for (const b of s.blocks) {
      if (b.t === "h") { heading = { id: b.id, text: plain(b.text) }; }
      const txt = blockText(b);
      const low = txt.toLowerCase();
      if (!txt || !words.every((w) => low.includes(w) || s.title.toLowerCase().includes(w))) continue;
      if (!words.some((w) => low.includes(w))) continue;
      const at = Math.max(0, low.indexOf(words[0]) - 60);
      const snippet = (at > 0 ? "..." : "") + txt.slice(at, at + 200) + (txt.length > at + 200 ? "..." : "");
      const score = words.reduce((a, w) => a + (s.title.toLowerCase().includes(w) ? 3 : 0) + (b.t === "h" ? 2 : 1), 0);
      hits.push({ section: s, heading: b.t === "h" ? { id: b.id, text: plain(b.text) } : heading, snippet, score });
    }
  }
  return hits.sort((a, b) => b.score - a.score || a.section.order - b.section.order).slice(0, limit);
}

function blockText(b: Block): string {
  switch (b.t) {
    case "h": case "p": return plain(b.text);
    case "ul": case "ol": return b.items.map((i) => plain([i.text, ...i.sub].join(" "))).join(" ");
    case "table": return [b.head, ...b.rows].map((r) => plain(r.join(" "))).join(" ");
    case "quote": return b.blocks.map(blockText).join(" ");
    case "code": return b.text;
    case "img": return b.alt;
    case "video": return b.title;
    default: return "";
  }
}

/** "I want to..." shortcuts on the guide start page. */
export const TASKS: { label: string; to: string }[] = [
  { label: "get production files in three clicks (Simple mode quick start)", to: "/guide/quick-start" },
  { label: "learn the whole path with a step-by-step tutorial (start here if you are new)", to: "/guide/tutorial" },
  { label: "watch the product trailer", to: "/guide#trailer" },
  { label: "turn a SolidWorks part into a file DroneCAD can read", to: "/guide/prepare-cad#export-from-solidworks" },
  { label: "upload a wing and confirm its geometry", to: "/guide/upload-and-confirm" },
  { label: "import a whole multi-body assembly", to: "/guide/assembly-import" },
  { label: "import materials and assign them to bodies", to: "/guide/materials-library" },
  { label: "choose how the part will be made", to: "/guide/techniques" },
  { label: "let the monthly quantity pick the process", to: "/guide/monthly-quantity" },
  { label: "generate a design and read the checks", to: "/guide/generate-and-validate" },
  { label: "add a servo, ESC or strobe", to: "/guide/components" },
  { label: "add an aileron or flap", to: "/guide/control-surfaces" },
  { label: "pick a wingtip or winglet, or use your own winglet STEP", to: "/guide/wingtips" },
  { label: "check the centre of gravity", to: "/guide/balance" },
  { label: "check that a battery or payload fits its bay", to: "/guide/bay-check" },
  { label: "size a motor, propeller or landing-gear mount and check propeller clearance", to: "/guide/mounts" },
  { label: "add a parachute recovery bay and hatch", to: "/guide/recovery" },
  { label: "compare foam, composite and printed variants", to: "/guide/variants" },
  { label: "plan production for 1,000-5,000 aircraft a month", to: "/guide/production-plan" },
  { label: "check a part for moulding", to: "/guide/moulding" },
  { label: "nest plates and plan CNC parts", to: "/guide/cnc" },
  { label: "get assembly work instructions and fixtures", to: "/guide/work-instructions" },
  { label: "build an inspection plan and FAI form", to: "/guide/quality-plan" },
  { label: "get a design reviewed, approved and released", to: "/guide/release" },
  { label: "let other people sign in on the desktop", to: "/guide/users-and-audit#add-a-person" },
  { label: "understand an error message", to: "/guide/troubleshooting" },
  { label: "follow a complete example", to: "/guide/worked-example" },
];
