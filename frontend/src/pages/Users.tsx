import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { authApi, can, fmtTime, useMe, type UserRow } from "../auth";

function NewUser({ roles, minPw }: { roles: string[]; minPw: number }) {
  const qc = useQueryClient();
  const [u, setU] = useState(""); const [n, setN] = useState(""); const [r, setR] = useState("approver"); const [p, setP] = useState("");
  const m = useMutation({ mutationFn: () => authApi.createUser({ username: u.trim(), display_name: n.trim(), role: r, password: p }),
    onSuccess: () => { setU(""); setN(""); setP(""); qc.invalidateQueries({ queryKey: ["users"] }); } });
  return (
    <div className="card">
      <h2>Add a user</h2>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field">User name<input value={u} onChange={(e) => setU(e.target.value)} aria-label="New user name" placeholder="e.g. sam" /></label>
        <label className="field">Display name<input value={n} onChange={(e) => setN(e.target.value)} aria-label="New display name" placeholder="Sam Checker" /></label>
        <label className="field">Role<select value={r} onChange={(e) => setR(e.target.value)} aria-label="New role">{roles.map((x) => <option key={x}>{x}</option>)}</select></label>
        <label className="field">Initial password<input type="password" value={p} onChange={(e) => setP(e.target.value)} aria-label="New password" autoComplete="new-password" /></label>
        <button className="primary" disabled={!u.trim() || !n.trim() || p.length < minPw || m.isPending} onClick={() => m.mutate()}>Create user</button>
      </div>
      <p className="muted" style={{ marginBottom: 0 }}>At least {minPw} characters. Give the person their password privately; they can change it from the user menu.</p>
      {m.error && <div className="alert bad" role="alert">{(m.error as Error).message}</div>}
    </div>
  );
}

function Row({ u, roles, self }: { u: UserRow; roles: string[]; self: boolean }) {
  const qc = useQueryClient();
  const [pw, setPw] = useState("");
  const m = useMutation({ mutationFn: (b: Parameters<typeof authApi.patchUser>[1]) => authApi.patchUser(u.id, b),
    onSuccess: () => { setPw(""); qc.invalidateQueries({ queryKey: ["users"] }); } });
  return (
    <tr style={{ opacity: u.disabled ? 0.55 : 1 }}>
      <td><b>{u.display_name}</b><div className="muted mono">{u.username}</div>
        {u.local_owner && <span className="chip accent" title="Desktop single-user owner: no password, trusted on this computer only">desktop owner</span>}
        {u.locked_until && <span className="chip warn">locked until {fmtTime(u.locked_until)}</span>}</td>
      <td><select value={u.role} disabled={m.isPending} onChange={(e) => m.mutate({ role: e.target.value })} aria-label={`Role of ${u.username}`}>
        {roles.map((x) => <option key={x}>{x}</option>)}</select></td>
      <td>{u.disabled ? <span className="chip bad">disabled</span> : <span className="chip ok">active</span>}</td>
      <td className="muted">{fmtTime(u.last_login_at)}</td>
      <td>
        <div className="row" style={{ gap: 6 }}>
          <button className="sm" disabled={self || m.isPending} title={self ? "You cannot disable your own account" : ""}
            onClick={() => m.mutate({ disabled: !u.disabled })}>{u.disabled ? "Enable" : "Disable"}</button>
          {!u.local_owner && <>
            <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} placeholder="new password" aria-label={`New password for ${u.username}`} style={{ width: 150, padding: "5px 8px" }} />
            <button className="sm" disabled={!pw || m.isPending} onClick={() => m.mutate({ password: pw })}>Reset password</button></>}
        </div>
        {m.error && <div className="alert bad" role="alert">{(m.error as Error).message}</div>}
      </td>
    </tr>
  );
}

export default function Users() {
  const { data: me } = useMe();
  const users = useQuery({ queryKey: ["users"], queryFn: authApi.users, enabled: can(me, "manage_users") });
  if (!me) return null;
  if (!can(me, "manage_users")) return <div className="alert warn">You need the <b>manage_users</b> permission (admin role) to manage users.</div>;
  const roles = me.roles.map((r) => r.id);
  return (
    <>
      <div className="pagehead"><div><div className="eyebrow">Administration</div><h1>Users and roles</h1>
        <p>Who can do what is set by the role (config/rules/roles.yaml). Separation of duties applies to everybody, administrators included.</p></div></div>
      {me.mode === "local" && <div className="alert">Desktop mode: you work as <b>{me.user?.display_name}</b> without a password. To release a design, a <b>second named person</b> must review
        and approve it: add them here (role <b>approver</b>), then they choose <b>Sign in as another person</b> in the user menu on this computer.</div>}
      <NewUser roles={roles} minPw={me.min_password_length} />
      <div className="card" style={{ padding: 4 }}>
        <table><thead><tr><th>User</th><th>Role</th><th>Status</th><th>Last sign-in</th><th></th></tr></thead>
          <tbody>{users.data?.map((u) => <Row key={u.id} u={u} roles={roles} self={u.username === me.user?.username} />)}</tbody></table>
        {users.error && <div className="alert bad">{(users.error as Error).message}</div>}
      </div>
      <div className="card">
        <h2>Permission matrix <span className="chip warn">{me.roles_source === "roles.yaml" ? "roles.yaml - placeholder policy" : me.roles_source}</span></h2>
        <table><thead><tr><th>Role</th>{["view", "upload", "generate_design", "edit_point_masses", "review", "approve_release", "edit_rules", "manage_users", "export", "release_materials", "trash", "purge"].map((p) => <th key={p} style={{ fontSize: 10 }}>{p.replace(/_/g, " ")}</th>)}</tr></thead>
          <tbody>{me.roles.map((r) => (
            <tr key={r.id}><td><b>{r.id}</b><div className="muted" style={{ fontSize: 12 }}>{r.description}</div></td>
              {["view", "upload", "generate_design", "edit_point_masses", "review", "approve_release", "edit_rules", "manage_users", "export", "release_materials", "trash", "purge"].map((p) =>
                <td key={p} className="mono" style={{ textAlign: "center" }}>{r.permissions.includes(p) ? "+" : <span className="muted">-</span>}</td>)}</tr>))}</tbody></table>
      </div>
    </>
  );
}
