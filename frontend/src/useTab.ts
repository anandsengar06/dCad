import { useCallback, useState } from "react";

/** The tab a person last used on a page. Order: ?tab= in the address (deep links, a refresh), then what this browser remembered for the
 *  page (`dronecad.tab.<page>`), then the default. The choice is written back to both, so a refresh, another page and a return all land
 *  on the same tab. Storage may be blocked (private window): then it only lives in the address, and nothing breaks. */
const KEY = (page: string) => `dronecad.tab.${page}`;
const read = (page: string): string | null => { try { return localStorage.getItem(KEY(page)); } catch { return null; } };

export function useTab<T extends string>(page: string, def: T, allowed?: readonly T[]): [T, (t: T) => void] {
  const ok = (v: string | null): v is T => !!v && (!allowed || (allowed as readonly string[]).includes(v));
  const [tab, set] = useState<T>(() => {
    const url = new URLSearchParams(window.location.search).get("tab");
    if (url && (!allowed || ok(url))) return url as T;
    const saved = read(page);
    return ok(saved) ? saved : def;
  });
  const setTab = useCallback((t: T) => {
    set(t);
    try { localStorage.setItem(KEY(page), t); } catch { /* blocked storage: the address still keeps it */ }
    try { const u = new URL(window.location.href); u.searchParams.set("tab", t); window.history.replaceState(window.history.state, "", u); } catch { /* ignore */ }
  }, [page]);
  return [tab, setTab];
}
