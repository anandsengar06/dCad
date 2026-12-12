import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { can, type Me } from "../auth";
import { useMode } from "./mode";
import "./simple.css";

/** Small drop-down: a button and a list of links. Escape or a click outside closes it and puts focus back on the button; a link click closes it. */
export function HeaderMenu({ label, children, right, testid }: { label: React.ReactNode; children: React.ReactNode; right?: boolean; testid?: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null); const btn = useRef<HTMLButtonElement>(null);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname, loc.search]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    document.addEventListener("mousedown", away); document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", key); };
  }, [open]);
  return (
    <div className={"hdrmenu" + (right ? " right" : "")} ref={box}>
      <button ref={btn} aria-haspopup="true" aria-expanded={open} onClick={() => setOpen(!open)} data-testid={testid}>{label} <span aria-hidden="true">&#9662;</span></button>
      {open && <div className="pop" role="group" aria-label={typeof label === "string" ? label : undefined}>{children}</div>}
    </div>
  );
}

/** Simple mode top links: exactly four. Projects (the Home), Batch board (production status), Library (menu), Help. A design is released from its own page. */
export function SimpleNav() {
  return (
    <nav className="nav" aria-label="Main" data-testid="simple-nav">
      <NavLink to="/" end>Projects</NavLink>
      <NavLink to="/board" data-testid="nav-board">Batch board</NavLink>
      <HeaderMenu label="Library" testid="nav-library">
        <Link to="/materials">Materials</Link><Link to="/techniques">Techniques</Link><Link to="/sourcing">Sourcing</Link><Link to="/guide/rules">Rules</Link>
      </HeaderMenu>
      <NavLink to="/guide">Help</NavLink>
    </nav>
  );
}

/** Everything Simple mode does not put in the top bar. Users stays permission-gated exactly as in the full header. */
export function ToolsMenu({ me }: { me: Me }) {
  return (
    <HeaderMenu label="Advanced tools" right testid="nav-tools">
      <div className="cap">Check and fit</div>
      <Link to="/bay">Bay</Link><Link to="/fit-check">Fit-check</Link><Link to="/remaining">Checks</Link><Link to="/change-requests">Changes</Link>
      <div className="sep" />
      <div className="cap">Records</div>
      {can(me, "manage_users") && <Link to="/users">Users</Link>}<Link to="/audit">Audit</Link><Link to="/trash">Trash</Link>
      <div className="sep" />
      <Link to="/demo" data-testid="nav-demo">Demo project</Link>
    </HeaderMenu>
  );
}

/** The Advanced switch: on = the full interface (every page and tab), off = Simple. Remembered per browser. */
export function AdvancedSwitch() {
  const { advanced, setAdvanced } = useMode();
  const nav = useNavigate(); const loc = useLocation();
  const flip = () => {
    setAdvanced(!advanced);
    if (loc.search.includes("full=1")) nav(loc.pathname, { replace: true });     // the full-page flag only means something in Simple mode
  };
  return (
    <button role="switch" aria-checked={advanced} className="advswitch" onClick={flip} data-testid="adv-switch"
      title={advanced ? "Back to the simple view" : "Show every page, tab and option"}>
      <span className="track" aria-hidden="true" />Advanced
    </button>
  );
}
