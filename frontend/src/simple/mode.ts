import { create } from "zustand";

/** Simple / Advanced mode. Simple is the default. The choice is remembered per browser (localStorage, always inside try/catch: it can
 *  be blocked or empty in private windows); ?advanced=1 and ?simple=1 in the URL force a mode (and are remembered too). Nothing here
 *  touches the server: both modes use the same APIs, the same rules and the same permissions. */
export const MODE_KEY = "dronecad.advanced";

function initial(): boolean {
  let adv = false;
  try { adv = localStorage.getItem(MODE_KEY) === "1"; } catch { /* storage blocked: default to simple */ }
  try {
    const q = new URLSearchParams(window.location.search);
    const force = q.get("advanced") === "1" ? true : q.get("simple") === "1" ? false : null;
    if (force !== null) {
      adv = force;
      try { localStorage.setItem(MODE_KEY, force ? "1" : "0"); } catch { /* ignore */ }
    }
  } catch { /* no window.location (never in the browser) */ }
  return adv;
}

interface ModeState { advanced: boolean; setAdvanced: (b: boolean) => void }
export const useMode = create<ModeState>((set) => ({
  advanced: initial(),
  setAdvanced: (advanced) => { try { localStorage.setItem(MODE_KEY, advanced ? "1" : "0"); } catch { /* ignore */ } set({ advanced }); },
}));
