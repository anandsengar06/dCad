import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Project = lazy(() => import("./pages/Project"));
const Organise = lazy(() => import("./pages/Organise"));
const Confirm = lazy(() => import("./pages/Confirm"));
const Assembly = lazy(() => import("./pages/Assembly"));
const Viewer = lazy(() => import("./pages/Viewer"));
const UploadProduction = lazy(() => import("./pages/UploadProduction"));
const UploadWorkInstructions = lazy(() => import("./pages/UploadWorkInstructions"));
const UploadMoulding = lazy(() => import("./pages/UploadMoulding"));
const UploadQuality = lazy(() => import("./pages/UploadQuality"));
const UploadCnc = lazy(() => import("./pages/UploadCnc"));
const MassPage = lazy(() => import("./pages/Mass"));
const DesignWorkspace = lazy(() => import("./pages/DesignWorkspace"));
const DesignResult = lazy(() => import("./pages/DesignResult"));
const DesignViewer = lazy(() => import("./pages/DesignViewer"));
const ShopFloor = lazy(() => import("./shopfloor/ShopFloor"));
const BatchBoard = lazy(() => import("./board/BatchBoard"));          // batch status board: every part, process, status, monthly quantity (read-only)        // shop-floor mode: picture steps + tick-off checklist (same page in Simple and Advanced)
const VariantSetPage = lazy(() => import("./pages/Variants"));
const Techniques = lazy(() => import("./pages/Techniques"));
const Remaining = lazy(() => import("./pages/Remaining"));
const Materials = lazy(() => import("./pages/Materials"));
import { Mark } from "./components/Art";
import Login from "./pages/Login";
const Users = lazy(() => import("./pages/Users"));
const Audit = lazy(() => import("./pages/Audit"));
const Sourcing = lazy(() => import("./pages/Sourcing"));
const PayloadSwap = lazy(() => import("./pages/PayloadSwap"));           // WP-C swappable payload mode
const Bay = lazy(() => import("./pages/Bay"));
const FitCheck = lazy(() => import("./pages/FitCheck"));
const ChangeRequests = lazy(() => import("./pages/ChangeRequests"));
const DemoTour = lazy(() => import("./pages/DemoTour"));               // built-in demo project + guided tour (docs/DEMO_PROJECT.md)
const Trash = lazy(() => import("./pages/Trash"));                         // trash: restore / delete forever (docs/TRASH.md)
const Guide = lazy(() => import("./pages/Guide"));            // user guide: own chunk (Markdown sections bundled in it)
const RuleValues = lazy(() => import("./pages/RuleValues"));
const WingletTypes = lazy(() => import("./pages/WingletTypes"));   // the owner's winglet library (docs/WINGLETS.md)   // fill in real rule values: own chunk
import UserMenu from "./components/UserMenu";
import { useQueryClient } from "@tanstack/react-query";
import { authApi, can, useMe } from "./auth";
import { useTheme } from "./store";
import { useMode } from "./simple/mode";
import { AdvancedSwitch, SimpleNav, ToolsMenu } from "./simple/Header";
const SimpleHome = lazy(() => import("./simple/SimpleHome"));
const Workspace = lazy(() => import("./simple/Workspace"));
const SimpleAssembly = lazy(() => import("./simple/SimpleAssembly"));

/** Simple mode shows the one-screen versions; ?full=1 (or Advanced mode) shows the existing full page for the same address, so every deep link keeps working. */
function Pick({ simple, full }: { simple: JSX.Element; full: JSX.Element }) {
  const adv = useMode((m) => m.advanced);
  const [sp] = useSearchParams(); const loc = useLocation();
  if (adv) return full;
  if (sp.get("full") === "1") return <><div className="fullbar" data-testid="fullbar"><span>Full page view with every option.</span><Link className="btn sm" to={loc.pathname} data-testid="back-simple">Back to the simple view</Link></div>{full}</>;
  return simple;
}

function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  return (
    <div className="row" style={{ gap: 0 }} role="group" aria-label="Theme">
      {(["dark", "light"] as const).map((t) => (
        <button key={t} className={"sm " + (theme === t ? "primary" : "")} onClick={() => setTheme(t)} aria-pressed={theme === t} style={{ borderRadius: "var(--r-sm)" }}>{t}</button>
      ))}
    </div>
  );
}

function RuleChip() {
  const { data } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  if (!data) return null;
  const ph = data.placeholder_files.length > 0;
  return <Link to="/rule-values" className={"chip " + (ph ? "warn" : "ok")} data-testid="rule-chip" title={"Every design records the rule set it was built with" + (ph ? ". Some rule files are PLACEHOLDER values: click to fill in real values." : ". Click to see the rule values.")}><span className="dotl" />Rules {data.ruleset_id}{ph ? <span className="rc-ph"> - placeholder</span> : ""}</Link>;
}

export default function App() {
  const { data: me, error: meError } = useMe();
  const adv = useMode((m) => m.advanced);
  const [signInOther, setSignInOther] = useState(false);
  const qc = useQueryClient();
  const dropped = useRef(false);
  const [menuOpen, setMenuOpen] = useState(false);        // phone widths: the top bar collapses into a "Menu" button
  const loc = useLocation();
  useEffect(() => setMenuOpen(false), [loc.pathname]);
  useEffect(() => {   // once the first screen is up, fetch the 3D pages' code in idle time so opening a design does not wait for it
    const w = window as Window & { requestIdleCallback?: (f: () => void, o?: { timeout: number }) => number };
    const go = () => { import("./simple/Workspace"); import("./pages/DesignViewer"); import("./pages/DesignResult"); import("./pages/Project"); };
    const t = w.requestIdleCallback ? w.requestIdleCallback(go, { timeout: 4000 }) : window.setTimeout(go, 2500);
    return () => { if (!w.requestIdleCallback) clearTimeout(t); };
  }, []);
  useEffect(() => {   // desktop: a second person's session ended -> drop the stale cookie and fall back to the owner (once)
    if (me && me.mode === "local" && !me.authenticated && !dropped.current) {
      dropped.current = true;
      authApi.logout().catch(() => null).finally(() => qc.invalidateQueries());
    }
  }, [me, qc]);
  if (meError) return <div className="login-wrap"><div className="alert bad" role="alert" data-testid="no-server">
    <p><b>Cannot reach the DroneCAD server.</b> It may still be starting, or it was closed. Your files and designs are kept; work that was running is picked up again when it starts.</p>
    <p className="muted">Technical detail: {(meError as Error).message}</p>
    <p><button className="primary" onClick={() => window.location.reload()}>Try again</button> If it keeps happening: desktop - start DroneCAD again; server - tell IT.</p></div></div>;
  if (!me) return <div className="login-wrap"><p className="muted">Loading...</p></div>;
  if (me.mode === "on" && !me.authenticated) return <Login me={me} />;
  if (me.mode === "local" && !me.authenticated && dropped.current) return <div className="login-wrap"><div className="alert bad" role="alert">{me.error ?? "Not signed in."}</div></div>;
  return (
    <div className="app">
      {signInOther && <div className="modal-back" onClick={() => setSignInOther(false)}><div onClick={(e) => e.stopPropagation()}>
        <Login me={me} onDone={() => setSignInOther(false)} /></div></div>}
      <header className="top">
        <Link to="/" className="brand"><span className="mark"><Mark size={18} /></span>DroneCAD</Link>
        <button className="sm menubtn" aria-expanded={menuOpen} aria-controls="topmenu" onClick={() => setMenuOpen(!menuOpen)}>Menu</button>
        <div id="topmenu" className={"topmenu" + (menuOpen ? " open" : "")}>
          {/* Audit: the audit page and GET /api/audit have no extra permission (any signed-in user may read the trail), so the link shows for everyone the app lets in */}
          {adv ? <nav className="nav"><NavLink to="/" end>Projects</NavLink><NavLink to="/board" data-testid="nav-board">Batch board</NavLink><NavLink to="/techniques">Techniques</NavLink><NavLink to="/sourcing">Sourcing</NavLink><NavLink to="/materials">Materials</NavLink><NavLink to="/bay">Bay</NavLink><NavLink to="/fit-check">Fit-check</NavLink><NavLink to="/remaining">Checks</NavLink><NavLink to="/change-requests">Changes</NavLink><NavLink to="/rule-values" data-testid="nav-rule-values">Rule values</NavLink><NavLink to="/winglet-types" data-testid="nav-winglet-types">Winglet types</NavLink>{can(me, "manage_users") && <NavLink to="/users">Users</NavLink>}<NavLink to="/audit">Audit</NavLink><NavLink to="/demo" data-testid="nav-demo">Demo project</NavLink><NavLink to="/trash">Trash</NavLink><NavLink to="/guide">Guide</NavLink></nav>
            : <SimpleNav />}
          <span className="spacer" />
          <ThemeToggle />
          <AdvancedSwitch />
          {!adv && <ToolsMenu me={me} />}
          <RuleChip />
          <UserMenu me={me} onSignInOther={() => setSignInOther(true)} />
        </div>
      </header>
      <div className="disclaimer">Checks run against the configured rule set only. They are not a structural analysis or an airworthiness certification.</div>
      <main>
        {/* Every page is its own chunk (route-level code splitting): the first screen no longer waits for the whole app, three.js included. */}
        <Suspense fallback={<p className="muted" role="status" style={{ padding: 24 }}>Loading...</p>}>
        <Routes>
          <Route path="/" element={adv ? <Dashboard /> : <SimpleHome />} />
          <Route path="/projects/:pid" element={<Project />} />
          <Route path="/projects/:pid/organise" element={<Organise />} />
          <Route path="/projects/:pid/mass" element={<MassPage />} />
          <Route path="/uploads/:uid/confirm" element={<Pick simple={<Workspace />} full={<Confirm />} />} />
          <Route path="/uploads/:uid/assembly" element={<Pick simple={<SimpleAssembly />} full={<Assembly />} />} />
          <Route path="/uploads/:uid/view" element={<Viewer />} />
          <Route path="/uploads/:uid/production" element={<UploadProduction />} />
          <Route path="/uploads/:uid/work-instructions" element={<UploadWorkInstructions />} />
          <Route path="/uploads/:uid/moulding" element={<UploadMoulding />} />
          <Route path="/uploads/:uid/quality" element={<UploadQuality />} />
          <Route path="/uploads/:uid/cnc" element={<UploadCnc />} />
          <Route path="/uploads/:uid/design" element={<Pick simple={<Workspace />} full={<DesignWorkspace />} />} />
          <Route path="/designs/:did" element={<Pick simple={<Workspace />} full={<DesignResult />} />} />
          <Route path="/bay" element={<Bay />} />
          <Route path="/bay/:kind/:id" element={<Bay />} />
          <Route path="/fit-check" element={<FitCheck />} />
          <Route path="/fit-check/:sid" element={<FitCheck />} />
          <Route path="/designs/:did/view" element={<DesignViewer />} />
          <Route path="/designs/:did/shop-floor" element={<ShopFloor />} />
          <Route path="/board" element={<BatchBoard />} />
          <Route path="/winglet-types" element={<WingletTypes />} />
          <Route path="/designs/:did/payload" element={<PayloadSwap />} />
          <Route path="/variant-sets/:sid" element={<VariantSetPage />} />
          <Route path="/techniques" element={<Techniques />} />
          <Route path="/remaining" element={<Remaining />} />
          <Route path="/sourcing" element={<Sourcing />} />
          <Route path="/materials" element={<Materials />} />
          <Route path="/change-requests" element={<ChangeRequests />} />
          {/* The Approvals page was removed (owner decision): a design is released from its own page. Old links land on the projects. */}
          <Route path="/approvals" element={<Navigate to="/" replace />} />
          <Route path="/rule-values" element={<Suspense fallback={<p className="muted">Loading the rule values...</p>}><RuleValues /></Suspense>} />
          <Route path="/users" element={<Users />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="/trash" element={<Trash />} />
          <Route path="/demo" element={<DemoTour />} />
          <Route path="/guide" element={<Suspense fallback={<p className="muted">Loading the guide...</p>}><Guide /></Suspense>} />
          <Route path="/guide/:section" element={<Suspense fallback={<p className="muted">Loading the guide...</p>}><Guide /></Suspense>} />
          <Route path="*" element={<p>Page not found. <Link to="/">Back to projects</Link></p>} />
        </Routes>
        </Suspense>
      </main>
    </div>
  );
}
