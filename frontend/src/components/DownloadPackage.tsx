import { useEffect, useRef, useState } from "react";

/** Design-package download with feedback. The first download of a version builds every plan (production, moulding, quality, CNC...)
 *  and can take a few minutes, so the file is fetched here and saved when it is complete: the link is disabled while the package is
 *  prepared, the elapsed time is shown, and a failure shows the server's message. Same URL and file as a plain link. */
const preparing = new Set<string>();          // one request per URL even when several buttons for it are on the page

function filenameOf(cd: string | null, fallback: string) {
  const m = cd && /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  return m ? decodeURIComponent(m[1]) : fallback;
}

export default function DownloadPackage({ url, label = "Download package", className = "btn accent" }: { url: string; label?: string; className?: string }) {
  const [start, setStart] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const [err, setErr] = useState("");
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  useEffect(() => {
    if (start == null) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [start]);
  const busy = start != null;
  const go = async (e: React.MouseEvent) => {
    e.preventDefault();
    if (busy || preparing.has(url)) return;
    preparing.add(url); setErr(""); setStart(Date.now()); setNow(Date.now());
    try {
      const r = await fetch(url);
      if (!r.ok) {
        let msg = r.statusText || `HTTP ${r.status}`;
        try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
        throw new Error(msg);
      }
      const blob = await r.blob();
      const a = document.createElement("a");
      const href = URL.createObjectURL(blob);
      a.href = href; a.download = filenameOf(r.headers.get("Content-Disposition"), "design-package.zip");
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 60_000);
    } catch (x) {
      if (alive.current) setErr(`The package could not be prepared: ${(x as Error).message || "network error"}. Try again; if it keeps failing, check the Validation tab and the server log.`);
    } finally {
      preparing.delete(url);
      if (alive.current) setStart(null);
    }
  };
  const secs = start != null ? Math.max(0, Math.round((now - start) / 1000)) : 0;
  const el = secs >= 60 ? `${Math.floor(secs / 60)} min ${String(secs % 60).padStart(2, "0")} s` : `${secs} s`;
  return (
    <span className="dlpkg">
      <a className={className + (busy ? " busy" : "")} href={url} onClick={go} aria-disabled={busy} aria-busy={busy}>{busy ? "Preparing package..." : label}</a>
      {busy && <span className="dlpkg-msg" role="status">Preparing package (this can take a few minutes the first time)... {el}</span>}
      {err && <span className="dlpkg-msg bad" role="alert">{err}</span>}
    </span>
  );
}
