import { Link, NavLink, Route, Routes, useLocation, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import Dashboard from "./pages/Dashboard";
import Project from "./pages/Project";
import Organise from "./pages/Organise";
import Confirm from "./pages/Confirm";
import Assembly from "./pages/Assembly";
import Viewer from "./pages/Viewer";
import UploadProduction from "./pages/UploadProduction";
import UploadWorkInstructions from "./pages/UploadWorkInstructions";
import UploadMoulding from "./pages/UploadMoulding";
import UploadQuality from "./pages/UploadQuality";
import UploadCnc from "./pages/UploadCnc";
import MassPage from "./pages/Mass";
import DesignWorkspace from "./pages/DesignWorkspace";
import DesignResult from "./pages/DesignResult";
import DesignViewer from "./pages/DesignViewer";
import VariantSetPage from "./pages/Variants";
import Techniques from "./pages/Techniques";
import Remaining from "./pages/Remaining";
import Materials from "./pages/Materials";
import { Mark } from "./components/Art";
import Login from "./pages/Login";
import Users from "./pages/Users";
import Approvals from "./pages/Approvals";
import Audit from "./pages/Audit";
import Sourcing from "./pages/Sourcing";
import PayloadSwap from "./pages/PayloadSwap";           // WP-C swappable payload mode
import Bay from "./pages/Bay";
import FitCheck from "./pages/FitCheck";
import ChangeRequests from "./pages/ChangeRequests";
import DemoTour from "./pages/DemoTour";               // built-in demo project + guided tour (docs/DEMO_PROJECT.md)
import Trash from "./pages/Trash";                         // trash: restore / delete forever (docs/TRASH.md)
const Guide = lazy(() => import("./pages/Guide"));
const RuleValues = lazy(() => import("./pages/RuleValues"));   // fill in real rule values: own chunk            // user guide: own chunk (Markdown sections bundled in it)
import UserMenu from "./components/UserMenu";
import { rvApi } from "./ruleValuesApi";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { authApi, can, useMe } from "./auth";
import { useTheme } from "./store";
import { useMode } from "./simple/mode";
import { AdvancedSwitch, SimpleNav, ToolsMenu } from "./simple/Header";
import SimpleHome from "./simple/SimpleHome";
import Workspace from "./simple/Workspace";
import SimpleAssembly from "./simple/SimpleAssembly";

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

function InboxLink() {
  const { data } = useQuery({ queryKey: ["inbox"], queryFn: authApi.inbox, refetchInterval: 30000 });
  const { data: rv } = useQuery({ queryKey: ["rv-pending"], queryFn: () => rvApi.changes("PENDING"), refetchInterval: 30000 });
  const n = (data ?? []).filter((x) => x.you_can.length > 0).length + (rv ?? []).filter((c) => c.you_can.approve.allowed).length;
  return <NavLink to="/approvals">Approvals{n > 0 && <span className="navcount" aria-label={`${n} waiting for you`}>{n}</span>}</NavLink>;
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
  useEffect(() => {   // desktop: a second person's session ended -> drop the stale cookie and fall back to the owner (once)
    if (me && me.mode === "local" && !me.authenticated && !dropped.current) {
      dropped.current = true;
      authApi.logout().catch(() => null).finally(() => qc.invalidateQueries());
    }
  }, [me, qc]);
  if (meError) return <div className="login-wrap"><div className="alert bad">Cannot reach the DroneCAD server: {(meError as Error).message}</div></div>;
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
          {adv ? <nav className="nav"><NavLink to="/" end>Projects</NavLink><NavLink to="/techniques">Techniques</NavLink><NavLink to="/sourcing">Sourcing</NavLink><NavLink to="/materials">Materials</NavLink><NavLink to="/bay">Bay</NavLink><NavLink to="/fit-check">Fit-check</NavLink><NavLink to="/remaining">Checks</NavLink><NavLink to="/change-requests">Changes</NavLink><NavLink to="/rule-values" data-testid="nav-rule-values">Rule values</NavLink><InboxLink />{can(me, "manage_users") && <NavLink to="/users">Users</NavLink>}<NavLink to="/audit">Audit</NavLink><NavLink to="/demo" data-testid="nav-demo">Demo project</NavLink><NavLink to="/trash">Trash</NavLink><NavLink to="/guide">Guide</NavLink></nav>
            : <SimpleNav inbox={<InboxLink />} />}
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
          <Route path="/designs/:did/payload" element={<PayloadSwap />} />
          <Route path="/variant-sets/:sid" element={<VariantSetPage />} />
          <Route path="/techniques" element={<Techniques />} />
          <Route path="/remaining" element={<Remaining />} />
          <Route path="/sourcing" element={<Sourcing />} />
          <Route path="/materials" element={<Materials />} />
          <Route path="/change-requests" element={<ChangeRequests />} />
          <Route path="/approvals" element={<Approvals />} />
          <Route path="/rule-values" element={<Suspense fallback={<p className="muted">Loading the rule values...</p>}><RuleValues /></Suspense>} />
          <Route path="/users" element={<Users />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="/trash" element={<Trash />} />
          <Route path="/demo" element={<DemoTour />} />
          <Route path="/guide" element={<Suspense fallback={<p className="muted">Loading the guide...</p>}><Guide /></Suspense>} />
          <Route path="/guide/:section" element={<Suspense fallback={<p className="muted">Loading the guide...</p>}><Guide /></Suspense>} />
          <Route path="*" element={<p>Page not found. <Link to="/">Back to projects</Link></p>} />
        </Routes>
      </main>
    </div>
  );
}
