import { Link, NavLink, Route, Routes } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import Dashboard from "./pages/Dashboard";
import Project from "./pages/Project";
import Organise from "./pages/Organise";
import Confirm from "./pages/Confirm";
import Viewer from "./pages/Viewer";
import MassPage from "./pages/Mass";
import DesignWorkspace from "./pages/DesignWorkspace";
import DesignResult from "./pages/DesignResult";
import DesignViewer from "./pages/DesignViewer";
import { Mark } from "./components/Art";
import { useTheme } from "./store";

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
  return <span className={"chip " + (ph ? "warn" : "ok")} title="Every design records the rule set it was built with"><span className="dotl" />Rules {data.ruleset_id}{ph ? " - placeholder" : ""}</span>;
}

export default function App() {
  return (
    <div className="app">
      <header className="top">
        <Link to="/" className="brand"><span className="mark"><Mark size={18} /></span>DroneCAD</Link>
        <nav className="nav"><NavLink to="/" end>Projects</NavLink></nav>
        <span className="spacer" />
        <ThemeToggle />
        <RuleChip />
      </header>
      <div className="disclaimer">Checks run against the configured rule set only. They are not a structural analysis or an airworthiness certification.</div>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/projects/:pid" element={<Project />} />
          <Route path="/projects/:pid/organise" element={<Organise />} />
          <Route path="/projects/:pid/mass" element={<MassPage />} />
          <Route path="/uploads/:uid/confirm" element={<Confirm />} />
          <Route path="/uploads/:uid/view" element={<Viewer />} />
          <Route path="/uploads/:uid/design" element={<DesignWorkspace />} />
          <Route path="/designs/:did" element={<DesignResult />} />
          <Route path="/designs/:did/view" element={<DesignViewer />} />
          <Route path="*" element={<p>Page not found. <Link to="/">Back to projects</Link></p>} />
        </Routes>
      </main>
    </div>
  );
}
