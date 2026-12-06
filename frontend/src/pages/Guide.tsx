// In-app user guide: /guide (start page with "I want to..." shortcuts), /guide/:section (one section), /guide/all (every
// section, for printing). Content: frontend/src/guide/NN-slug.md, bundled into the app so it works offline.
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom";
import { Blocks, TrailerVideo } from "../guide/markdown";
import { bySlug, search, SECTIONS, Section, TASKS } from "../guide/sections";
import "../guide/guide.css";

function Toc({ current, onPick }: { current: Section | undefined; onPick: () => void }) {
  const groups = [...new Set(SECTIONS.map((s) => s.group))];
  return (
    <nav aria-label="Guide contents" data-testid="guide-toc">
      <Link to="/guide" className={"gd-toc-home" + (!current ? " on" : "")} onClick={onPick}>Guide home</Link>
      <Link to="/guide/tutorial" className="gd-toc-home" onClick={onPick}>New? Start with the tutorial</Link>
      {groups.map((g) => (
        <div key={g} className="gd-toc-group">
          <div className="eyebrow">{g}</div>
          <ol>
            {SECTIONS.filter((s) => s.group === g).map((s) => (
              <li key={s.slug}>
                <Link to={`/guide/${s.slug}`} className={current?.slug === s.slug ? "on" : ""} aria-current={current?.slug === s.slug ? "page" : undefined} onClick={onPick}>
                  <span className="mono muted">{String(s.order).padStart(2, "0")}</span> {s.title}</Link>
                {current?.slug === s.slug && s.headings.length > 0 && (
                  <ul>{s.headings.map((h) => <li key={h.id}><a href={`#${h.id}`} onClick={onPick}>{h.text}</a></li>)}</ul>)}
              </li>))}
          </ol>
        </div>))}
      <Link to="/guide/all" className="gd-toc-home" onClick={onPick}>Whole guide on one page</Link>
    </nav>
  );
}

function Home() {
  return (
    <div data-testid="guide-home">
      <section id="trailer" className="card gd-trailer" aria-label="Product trailer">
        <h2>Watch the trailer</h2>
        <TrailerVideo title="DroneCAD trailer (about 88 seconds, captions on, no sound). Every scene is a real capture of the app showing the demo project's sample data." base="dronecad-trailer" />
        <p className="muted">Rule-checked, not structural analysis, not airworthiness certification. Rule values are placeholders until your engineers release real ones. New here? <Link to="/guide/tutorial">Follow the step-by-step tutorial</Link>.</p>
      </section>
      <div className="card gd-tasks">
        <h2>I want to...</h2>
        <ul>{TASKS.map((t) => <li key={t.to}><Link to={t.to}>{t.label}</Link></li>)}</ul>
      </div>
      <div className="gd-cards">
        {SECTIONS.map((s) => (
          <Link key={s.slug} to={`/guide/${s.slug}`} className="card gd-card">
            <div className="eyebrow">{String(s.order).padStart(2, "0")} · {s.group}</div>
            <h3>{s.title}</h3>
            <p className="muted">{s.summary.length > 170 ? s.summary.slice(0, 167) + "..." : s.summary}</p>
          </Link>))}
      </div>
    </div>
  );
}

function Results({ q }: { q: string }) {
  const hits = useMemo(() => search(q), [q]);
  return (
    <div data-testid="guide-results">
      <h2>{hits.length ? `${hits.length}${hits.length === 40 ? "+" : ""} result${hits.length === 1 ? "" : "s"} for "${q}"` : `Nothing found for "${q}"`}</h2>
      {!hits.length && <p className="muted">Try fewer or different words, for example an error code such as OPEN_SHELL, or a tab name such as Balance.</p>}
      <ol className="gd-results">
        {hits.map((h, i) => (
          <li key={i}>
            <Link to={`/guide/${h.section.slug}?hl=${encodeURIComponent(q.split(/\s+/)[0])}${h.heading ? "#" + h.heading.id : ""}`}><b>{h.section.title}</b>{h.heading && <span className="muted"> › {h.heading.text}</span>}</Link>
            <div className="muted">{h.snippet}</div>
          </li>))}
      </ol>
    </div>
  );
}

function SectionView({ s, hl }: { s: Section; hl: RegExp | null }) {
  const i = SECTIONS.indexOf(s);
  const prev = SECTIONS[i - 1], next = SECTIONS[i + 1];
  return (
    <article className="gd-article" data-testid="guide-section">
      <div className="eyebrow">{String(s.order).padStart(2, "0")} · {s.group}</div>
      <h1 className="gd-title">{s.title}</h1>
      <Blocks blocks={s.blocks} hl={hl} />
      <div className="gd-prevnext">
        {prev ? <Link className="btn" to={`/guide/${prev.slug}`}>&larr; {prev.title}</Link> : <span />}
        {next ? <Link className="btn" to={`/guide/${next.slug}`}>{next.title} &rarr;</Link> : <span />}
      </div>
    </article>
  );
}

export default function Guide() {
  const { section } = useParams();
  const { hash } = useLocation();
  const [sp, setSp] = useSearchParams();
  const q = sp.get("q") ?? "";
  const [draft, setDraft] = useState(q);
  const [tocOpen, setTocOpen] = useState(false);
  const all = section === "all";
  const cur = bySlug(section);
  useEffect(() => { setDraft(q); }, [q]);
  useEffect(() => {                                    // run the search shortly after typing stops; keeps ?q= in the address for sharing
    const t = setTimeout(() => { if (draft.trim() !== q) setSp(draft.trim() ? { q: draft.trim() } : {}, { replace: true }); }, 250);
    return () => clearTimeout(t);
  }, [draft]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (q) return;
    const id = decodeURIComponent(hash.replace(/^#/, ""));
    const el = id ? document.getElementById(id) : null;
    if (el) el.scrollIntoView({ block: "start" }); else window.scrollTo(0, 0);
  }, [section, hash, q]);
  useEffect(() => { document.title = `${cur ? cur.title + " - " : ""}DroneCAD guide`; return () => { document.title = "DroneCAD"; }; }, [cur]);
  const hl = useMemo(() => {
    const w = (sp.get("hl") ?? "").trim();
    return w ? new RegExp(`(${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi") : null;
  }, [sp]);

  return (
    <div className="gd" data-testid="guide">
      <div className="pagehead gd-head">
        <div><div className="eyebrow">Help</div><h1>User guide</h1>
          <p>How to use DroneCAD, step by step, from your CAD file to a released manufacturing package.</p></div>
        <div className="row gd-tools">
          <input type="search" placeholder="Search the guide (e.g. OPEN_SHELL, aileron, takt)" value={draft} onChange={(e) => setDraft(e.target.value)}
            aria-label="Search the guide" className="gd-search" />
          <button onClick={() => window.print()}>Print this page</button>
          <button className="gd-toc-btn" aria-expanded={tocOpen} onClick={() => setTocOpen(!tocOpen)}>Contents</button>
        </div>
      </div>
      <div className="gd-grid">
        <aside className={"gd-side" + (tocOpen ? " open" : "")}><Toc current={cur} onPick={() => setTocOpen(false)} /></aside>
        <div className="gd-main">
          {q ? <Results q={q} />
            : all ? SECTIONS.map((s) => <SectionView key={s.slug} s={s} hl={null} />)
            : cur ? <SectionView s={cur} hl={hl} />
            : section ? <div className="alert warn">There is no guide section called "{section}". <Link to="/guide">Back to the guide</Link></div>
            : <Home />}
        </div>
      </div>
    </div>
  );
}
