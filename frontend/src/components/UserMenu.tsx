import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { authApi, can, type Me } from "../auth";

/** Header user menu: name and role, sign out, change password; in desktop mode "sign in as another person". */
export default function UserMenu({ me, onSignInOther }: { me: Me; onSignInOther: () => void }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [pw, setPw] = useState({ old: "", nw: "" });
  const [msg, setMsg] = useState("");
  if (me.mode === "off") return <span className="chip warn" title={me.message}>auth off</span>;
  const u = me.user;
  if (!u) return null;
  const asOther = me.mode === "local" && u.source !== "local_owner";
  const signOut = async () => { await authApi.logout().catch(() => null); setOpen(false); await qc.invalidateQueries(); };
  const change = async () => {
    setMsg("");
    try { await authApi.changePassword(pw.old, pw.nw); setPw({ old: "", nw: "" }); setMsg("Password changed. Your other sessions were signed out."); }
    catch (e) { setMsg((e as Error).message); }
  };
  return (
    <div className="usermenu">
      <button className="sm" onClick={() => setOpen(!open)} aria-expanded={open} aria-label="User menu">
        <span className="avatar">{(u.display_name || u.username).slice(0, 1).toUpperCase()}</span>
        <span style={{ textAlign: "left", lineHeight: 1.15 }}>{u.display_name}<br /><span className="muted" style={{ fontSize: 10 }}>{u.role}{asOther ? " - signed in" : ""}</span></span>
      </button>
      {open && (
        <div className="card menu" role="menu">
          <div><b>{u.display_name}</b> <span className="muted mono">{u.username}</span></div>
          <div className="muted" style={{ fontSize: 12, margin: "4px 0 10px" }}>Role <b>{u.role}</b>: {u.permissions.join(", ")}</div>
          {me.mode === "local" && u.source === "local_owner" && <p className="muted" style={{ fontSize: 12 }}>Desktop owner: no password needed on this computer.</p>}
          <div className="row" style={{ gap: 6 }}>
            {can(me, "manage_users") && <Link className="btn sm" to="/users" onClick={() => setOpen(false)}>Users</Link>}
            <Link className="btn sm" to="/audit" onClick={() => setOpen(false)}>Audit trail</Link>
            {me.mode === "local" && !asOther && <button className="sm" onClick={() => { setOpen(false); onSignInOther(); }}>Sign in as another person</button>}
            {(me.mode === "on" || asOther) && <button className="sm" onClick={signOut}>{asOther ? `Sign out (back to ${me.local_owner ?? "owner"})` : "Sign out"}</button>}
          </div>
          {u.source !== "local_owner" && (
            <details style={{ marginTop: 10 }}><summary className="muted" style={{ cursor: "pointer", fontSize: 12 }}>Change password</summary>
              <div className="row" style={{ marginTop: 6 }}>
                <input type="password" placeholder="current" value={pw.old} onChange={(e) => setPw({ ...pw, old: e.target.value })} aria-label="Current password" style={{ width: 120 }} />
                <input type="password" placeholder="new" value={pw.nw} onChange={(e) => setPw({ ...pw, nw: e.target.value })} aria-label="New password" style={{ width: 120 }} />
                <button className="sm" disabled={!pw.old || pw.nw.length < me.min_password_length} onClick={change}>Change</button>
              </div>
              {msg && <div className="muted" style={{ fontSize: 12 }}>{msg}</div>}
            </details>)}
        </div>)}
    </div>
  );
}
