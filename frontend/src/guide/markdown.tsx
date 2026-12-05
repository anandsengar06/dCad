// A tiny, safe Markdown renderer for the user guide. It builds React elements only (no innerHTML), so nothing in the
// guide text can inject markup or script. Supported: # headings, paragraphs, - and 1. lists (one nested level),
// | tables |, ``` code ```, > callouts (**Note:** / **Tip:** / **Warning:**), ![images](/guide/x.png), a video line
// !video[Title](/trailer/name.mp4) (a native <video> with poster name-poster.jpg and captions name.vtt, bundled files only), ---, and inline
// `code`, **bold**, *italic*, [links](/guide/section#anchor | https://...).
import { Fragment, ReactNode } from "react";
import { Link } from "react-router-dom";

export type Item = { text: string; sub: string[] };
export type Block =
  | { t: "h"; level: number; text: string; id: string }
  | { t: "p"; text: string }
  | { t: "ul" | "ol"; items: Item[]; start: number }
  | { t: "table"; head: string[]; rows: string[][] }
  | { t: "code"; text: string }
  | { t: "quote"; kind: "note" | "tip" | "warn" | "plain"; blocks: Block[] }
  | { t: "img"; alt: string; src: string }
  | { t: "video"; title: string; base: string }
  | { t: "hr" };

export function slugify(s: string): string {
  return plain(s).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
}

/** Inline markup removed: for search, slugs and the table of contents. */
export function plain(s: string): string {
  return s.replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/[*`]/g, "");
}

const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));

export function parse(md: string): Block[] {
  const lines = md.replace(/\r\n?/g, "\n").split("\n");
  const out: Block[] = [];
  const used = new Set<string>();
  let para: string[] = [];
  const flush = () => { if (para.length) { out.push({ t: "p", text: para.join(" ") }); para = []; } };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^```/.test(line)) {
      flush();
      const buf: string[] = [];
      for (i++; i < lines.length && !/^```/.test(lines[i]); i++) buf.push(lines[i]);
      out.push({ t: "code", text: buf.join("\n") });
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) {
      flush();
      let id = slugify(h[2]) || "section";
      for (let n = 2; used.has(id); n++) id = `${slugify(h[2])}-${n}`;
      used.add(id);
      out.push({ t: "h", level: h[1].length, text: h[2].trim(), id });
      continue;
    }
    if (/^\s*$/.test(line)) { flush(); continue; }
    if (/^---+\s*$/.test(line)) { flush(); out.push({ t: "hr" }); continue; }
    const vid = /^!video\[([^\]]*)\]\(\/trailer\/([\w-]+)\.mp4\)\s*$/.exec(line);
    if (vid) { flush(); out.push({ t: "video", title: vid[1], base: vid[2] }); continue; }
    const img = /^!\[([^\]]*)\]\(([^)\s]+)\)\s*$/.exec(line);
    if (img) { flush(); out.push({ t: "img", alt: img[1], src: img[2] }); continue; }
    if (/^>/.test(line)) {
      flush();
      const buf: string[] = [];
      for (; i < lines.length && /^>/.test(lines[i]); i++) buf.push(lines[i].replace(/^>\s?/, ""));
      i--;
      const first = buf[0] ?? "";
      const kind = /^\*\*(Warning|Important|Caution)/i.test(first) ? "warn" : /^\*\*Tip/i.test(first) ? "tip" : /^\*\*Note/i.test(first) ? "note" : "plain";
      out.push({ t: "quote", kind, blocks: parse(buf.join("\n")) });
      continue;
    }
    if (/^\|/.test(line)) {
      flush();
      const rows: string[][] = [];
      for (; i < lines.length && /^\|/.test(lines[i]); i++) if (!/^\|[\s:|-]+\|?\s*$/.test(lines[i])) rows.push(cells(lines[i]));
      i--;
      out.push({ t: "table", head: rows[0] ?? [], rows: rows.slice(1) });
      continue;
    }
    const li = /^(\s*)([-*]|\d+[.)])\s+(.*)$/.exec(line);
    if (li && li[1].length < 2) {
      flush();
      const ordered = /\d/.test(li[2]);
      const items: Item[] = [];
      const start = ordered ? parseInt(li[2], 10) : 1;
      for (; i < lines.length; i++) {
        const m = /^(\s*)([-*]|\d+[.)])\s+(.*)$/.exec(lines[i]);
        if (m && m[1].length < 2 && /\d/.test(m[2]) === ordered) items.push({ text: m[3], sub: [] });
        else if (m && m[1].length >= 2 && items.length) items[items.length - 1].sub.push(m[3]);
        else if (/^\s{2,}\S/.test(lines[i]) && items.length) {
          const it = items[items.length - 1];
          if (it.sub.length) it.sub[it.sub.length - 1] += " " + lines[i].trim(); else it.text += " " + lines[i].trim();
        } else break;
      }
      i--;
      out.push({ t: ordered ? "ol" : "ul", items, start });
      continue;
    }
    para.push(line.trim());
  }
  flush();
  return out;
}

// ------------------------------------------------------------------ inline
const SAFE_IMG = /^\/guide\/[\w.-]+\.(png|jpe?g|webp|svg)$/i;

function linkEl(href: string, children: ReactNode, key: number): ReactNode {
  if (/^https?:\/\//i.test(href)) return <a key={key} href={href} target="_blank" rel="noreferrer noopener">{children}</a>;
  if (href.startsWith("#")) return <a key={key} href={href}>{children}</a>;
  if (/^\/[\w\-/#?=&.%]*$/.test(href)) return <Link key={key} to={href}>{children}</Link>;
  return <Fragment key={key}>{children}</Fragment>;                // anything else (javascript:, data: ...) is shown as plain text
}

export function inline(s: string, hl?: RegExp | null): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(\[[^\]]+\]\([^)\s]+\))/;
  let rest = s, k = 0;
  while (rest.length) {
    const m = re.exec(rest);
    if (!m) { out.push(...mark(rest, hl, k)); break; }
    if (m.index > 0) out.push(...mark(rest.slice(0, m.index), hl, k));
    k += 10;
    const tok = m[0];
    if (m[1]) out.push(<code key={k}>{tok.slice(1, -1)}</code>);
    else if (m[2]) out.push(<b key={k}>{inline(tok.slice(2, -2), hl)}</b>);
    else if (m[3]) out.push(<i key={k}>{inline(tok.slice(1, -1), hl)}</i>);
    else {
      const lm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(tok)!;
      out.push(linkEl(lm[2], inline(lm[1], hl), k));
    }
    rest = rest.slice(m.index + tok.length);
    k += 10;
  }
  return out;
}

function mark(text: string, hl: RegExp | null | undefined, k: number): ReactNode[] {
  if (!hl) return [text];
  const parts = text.split(hl);
  return parts.map((p, i) => (i % 2 === 1 ? <mark key={`${k}-${i}`}>{p}</mark> : p));
}

// ------------------------------------------------------------------ blocks
export function Blocks({ blocks, hl }: { blocks: Block[]; hl?: RegExp | null }) {
  return <>{blocks.map((b, i) => <BlockEl key={i} b={b} hl={hl} />)}</>;
}

function BlockEl({ b, hl }: { b: Block; hl?: RegExp | null }) {
  switch (b.t) {
    case "h": {
      const H = (`h${Math.min(b.level + 1, 5)}`) as "h2" | "h3" | "h4" | "h5";
      return <H id={b.id} className={"gd-h gd-h" + b.level}>{inline(b.text, hl)}<a className="gd-anchor" href={`#${b.id}`} aria-label="Link to this heading">#</a></H>;
    }
    case "p": return <p>{inline(b.text, hl)}</p>;
    case "ul": return <ul>{b.items.map((it, i) => <li key={i}>{inline(it.text, hl)}{it.sub.length > 0 && <ul>{it.sub.map((s, j) => <li key={j}>{inline(s, hl)}</li>)}</ul>}</li>)}</ul>;
    case "ol": return <ol start={b.start}>{b.items.map((it, i) => <li key={i}>{inline(it.text, hl)}{it.sub.length > 0 && <ul>{it.sub.map((s, j) => <li key={j}>{inline(s, hl)}</li>)}</ul>}</li>)}</ol>;
    case "table": return (
      <div className="gd-table"><table>
        <thead><tr>{b.head.map((c, i) => <th key={i}>{inline(c, hl)}</th>)}</tr></thead>
        <tbody>{b.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{inline(c, hl)}</td>)}</tr>)}</tbody>
      </table></div>);
    case "code": return <pre className="gd-code"><code>{b.text}</code></pre>;
    case "quote": return <div className={"gd-callout " + b.kind} role="note"><Blocks blocks={b.blocks} hl={hl} /></div>;
    case "img": return SAFE_IMG.test(b.src)
      ? <figure className="gd-fig"><img src={b.src} alt={b.alt} loading="lazy" /><figcaption>{b.alt}</figcaption></figure>
      : <p className="muted">[image not shown: {b.alt}]</p>;
    case "video": return <TrailerVideo title={b.title} base={b.base} />;
    case "hr": return <hr />;
  }
}

/** The product trailer: a native video with controls, a poster and a captions track. Only files in /trailer/ are ever referenced
 *  (the parser accepts nothing else), so the text of the guide cannot point the player at another address. */
export function TrailerVideo({ title, base }: { title: string; base: string }) {
  const dir = "/trailer/" + base;
  return (
    <figure className="gd-fig gd-video" data-testid="guide-video">
      <video controls preload="metadata" poster={`${dir}-poster.jpg`} aria-label={title} playsInline>
        <source src={`${dir}.mp4`} type="video/mp4" />
        <source src={`${dir}.webm`} type="video/webm" />
        <track kind="captions" src={`${dir}.vtt`} srcLang="en" label="English captions" default />
        Your browser cannot play this video. The same captions are in the file {base}.vtt.
      </video>
      <figcaption>{title}</figcaption>
    </figure>
  );
}
