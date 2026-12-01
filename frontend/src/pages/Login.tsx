import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { authApi, type Me } from "../auth";
import { Mark } from "../components/Art";

/** Sign-in page. On a fresh server (no accounts yet) it creates the first account, which becomes the administrator.
 *  In desktop (local) mode it signs in a second person (e.g. the release approver) on this computer. */
export default function Login({ me, onDone }: { me: Me; onDone?: () => void }) {
  const qc = useQueryClient();
  const boot = me.needs_bootstrap;
  const [username, setUsername] = useState("");
  const [name, setName] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const short = boot && pw.length > 0 && pw.length < me.min_password_length;
  const mismatch = boot && pw2.length > 0 && pw !== pw2;
  const ok = username.trim() && pw && (!boot || (name.trim() && !short && pw === pw2));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(""); setBusy(true);
    try {
      if (boot) await authApi.bootstrap(username.trim(), name.trim(), pw);
      else await authApi.login(username.trim(), pw);
      await qc.invalidateQueries();
      onDone?.();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="login-wrap">
      <form className="card login" onSubmit={submit} aria-label={boot ? "Create the first account" : "Sign in"}>
        <div className="brand" style={{ marginBottom: 18 }}><span className="mark"><Mark size={18} /></span>DroneCAD</div>
        <div className="eyebrow">{boot ? "First run" : me.mode === "local" ? "Sign in as another person" : "Sign in"}</div>
        <h1 style={{ fontSize: 34, margin: "4px 0 10px" }}>{boot ? "Create the administrator" : "Welcome back"}</h1>
        {boot ? <p className="muted" style={{ marginTop: 0 }}>No accounts exist yet. The first account you create here becomes the <b>administrator</b>: it can add
          designers, reviewers and approvers on the Users page.</p>
          : me.mode === "local" ? <p className="muted" style={{ marginTop: 0 }}>Desktop mode: you normally work as <b>{me.user?.display_name ?? "the owner"}</b> without a password.
            Release sign-off needs a <b>second named person</b>: they sign in here with the account the owner created for them.</p>
          : <p className="muted" style={{ marginTop: 0 }}>Use the account your administrator created for you.</p>}
        {me.error && !boot && !me.error.startsWith("AUTH_REQUIRED") && <div className="alert warn">{me.error}</div>}
        <label className="field">User name<input autoFocus value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" aria-label="User name" /></label>
        {boot && <label className="field">Display name (shown on approvals)<input value={name} onChange={(e) => setName(e.target.value)} aria-label="Display name" /></label>}
        <label className="field">Password<input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete={boot ? "new-password" : "current-password"} aria-label="Password" /></label>
        {boot && <label className="field">Repeat password<input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} autoComplete="new-password" aria-label="Repeat password" /></label>}
        {short && <div className="muted">At least {me.min_password_length} characters (a passphrase of a few words works well).</div>}
        {mismatch && <div className="muted">The passwords do not match.</div>}
        {err && <div className="alert bad" role="alert">{err}</div>}
        <div className="row between" style={{ marginTop: 14 }}>
          <span className="muted" style={{ fontSize: 12 }}>{me.mode === "on" ? "Accounts are local to this DroneCAD server." : ""}</span>
          <button className="primary" disabled={!ok || busy} type="submit">{boot ? "Create administrator" : "Sign in"}</button>
        </div>
        <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>Repeated failed sign-ins lock the account for a while. Forgotten passwords are reset by an administrator.</p>
      </form>
    </div>
  );
}
