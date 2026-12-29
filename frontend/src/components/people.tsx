import { useState, type FormEvent } from "react";
import { KeyRound, Pencil, ShieldCheck, ShieldOff, Trash2, UserCheck, UserPlus, UserX } from "lucide-react";
import { api, errorText, type PasswordLink, type Role, type User } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDate, ROLE_LABEL } from "../lib/format";
import { formatDateTime } from "../lib/live";
import { ConfirmModal, CopyButton, Empty, ErrorNote, Field, Menu, Modal } from "./ui";

/** Shows a one-time link. It cannot be shown again, so this waits for the person to close it. */
export function LinkModal({ link, name, onClose }: { link: PasswordLink; name: string; onClose: () => void }) {
  return (
    <Modal open onClose={onClose} title={`Send this link to ${name}`} wide>
      <div className="space-y-4 text-sm text-slate-600">
        <p>{name} opens it to choose a password. It works once and expires on <b>{formatDate(link.expires_at)}</b>.</p>
        <div className="flex gap-2">
          <input className="input font-mono text-xs" readOnly value={link.url} aria-label="Password link" onFocus={(e) => e.target.select()} />
          <CopyButton text={link.url} label="Copy link" />
        </div>
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-amber-900">Send it only to {name}. Anyone who has the link can take over the account. It is not shown again, but you can create a new one at any time.</p>
        <div className="flex justify-end"><button className="btn-secondary" onClick={onClose}>Done</button></div>
      </div>
    </Modal>
  );
}

export function AddPersonModal({ title, url, roles, explain, onClose, onSaved }: {
  title: string;
  url: string;
  roles?: Role[]; // omit when the address already decides the role
  explain?: string;
  onClose: () => void;
  onSaved: (link: PasswordLink | null, name: string) => void;
}) {
  const [f, setF] = useState({ full_name: "", email: "", role: roles?.[0] });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api<User & { password_link: PasswordLink | null }>(url, { method: "POST", json: f });
      onSaved(r.password_link, r.full_name);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title={title}>
      <form onSubmit={submit} className="space-y-4">
        {explain && <p className="text-sm text-slate-600">{explain}</p>}
        <Field label="Full name"><input className="input" autoFocus required maxLength={200} value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><input className="input" type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        {roles && roles.length > 1 && (
          <Field label="Role">
            <select className="input" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>{roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}</select>
          </Field>
        )}
        <p className="text-xs text-slate-500">You get a link to send them. They choose their own password, so nobody else ever knows it.</p>
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy}><UserPlus className="h-4 w-4" /> Add</button></div>
      </form>
    </Modal>
  );
}

type Pending = { kind: "link" | "mfa" | "deactivate" | "delete" | "edit"; person: User };

export function PeopleTable({ people, manageable, onChanged }: { people: User[]; manageable: Role[]; onChanged: () => void }) {
  const { user } = useAuth();
  const [pending, setPending] = useState<Pending | null>(null);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!people.length) return <Empty title="Nobody yet" />;
  const patch = (u: User, json: object) => api(`/api/v1/users/${u.id}`, { method: "PATCH", json }).then(onChanged);
  const p = pending?.person;
  return (
    <div className="relative overflow-x-auto">
      {error && <div className="p-3"><ErrorNote error={error} /></div>}
      <table className="min-w-full divide-y divide-slate-100">
        <thead><tr><th className="th">Name</th><th className="th">Role</th><th className="th">Two-factor</th><th className="th">Last sign-in</th><th className="th"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody className="divide-y divide-slate-50">
          {people.map((u) => (
            <tr key={u.id}>
              <td className="td"><span className="font-semibold text-slate-900">{u.full_name}</span>{u.id === user?.id && <span className="text-slate-500"> (you)</span>}<span className="block text-xs text-slate-500">{u.email}</span></td>
              <td className="td">{ROLE_LABEL[u.role]}</td>
              <td className="td">{u.mfa_enabled ? <span className="inline-flex items-center gap-1 font-medium text-emerald-700"><ShieldCheck className="h-4 w-4" /> On</span> : <span className="text-slate-500">Off</span>}</td>
              <td className="td text-xs">{!u.is_active ? <span className="badge bg-slate-200 text-slate-700">Deactivated</span> : u.last_login_at ? formatDateTime(u.last_login_at) : <span className="badge bg-sky-100 text-sky-800">Has not signed in yet</span>}</td>
              <td className="td text-right">
                {u.id !== user?.id && manageable.includes(u.role) && (
                  <Menu
                    label={`Actions for ${u.full_name}`}
                    items={[
                      { label: "Edit", icon: <Pencil className="h-4 w-4" />, onSelect: () => setPending({ kind: "edit", person: u }) },
                      { label: u.last_login_at ? "New password link" : "New invitation link", icon: <KeyRound className="h-4 w-4" />, disabled: u.is_active ? undefined : "Reactivate the account first", onSelect: () => setPending({ kind: "link", person: u }) },
                      ...(u.mfa_enabled ? [{ label: "Reset two-factor (lost phone)", icon: <ShieldOff className="h-4 w-4" />, onSelect: () => setPending({ kind: "mfa", person: u }) }] : []),
                      u.is_active
                        ? { label: "Deactivate", icon: <UserX className="h-4 w-4" />, onSelect: () => setPending({ kind: "deactivate", person: u }) }
                        : { label: "Reactivate", icon: <UserCheck className="h-4 w-4" />, onSelect: () => void patch(u, { is_active: true }).then(() => setError(null)).catch((e) => setError(errorText(e))) },
                      { label: "Delete", icon: <Trash2 className="h-4 w-4" />, danger: true, onSelect: () => setPending({ kind: "delete", person: u }) },
                    ]}
                  />
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {p && pending.kind === "edit" && <EditPersonModal person={p} roles={manageable.filter((r) => (r === "ORG_ADMIN") === (p.role === "ORG_ADMIN"))} onClose={() => setPending(null)} onSaved={() => { setPending(null); onChanged(); }} />}
      {p && pending.kind === "link" && (
        <ConfirmModal title={`New link for ${p.full_name}?`} confirmLabel="Create link" onClose={() => setPending(null)} onConfirm={async () => {
          const l = await api<PasswordLink>(`/api/v1/users/${p.id}/password-link`, { method: "POST" });
          setLink({ link: l, name: p.full_name });
          onChanged();
        }}>
          <p>They use it to choose a new password. Earlier links stop working and they are signed out everywhere.</p>
        </ConfirmModal>
      )}
      {p && pending.kind === "mfa" && (
        <ConfirmModal title={`Reset two-factor for ${p.full_name}?`} confirmLabel="Reset two-factor" onClose={() => setPending(null)} onConfirm={() => patch(p, { reset_mfa: true })}>
          <p>For someone who lost their phone. They sign in with only their password until they set up an authenticator app again.</p>
          <p className="font-semibold text-amber-700">Make sure it really is {p.full_name} who is asking.</p>
        </ConfirmModal>
      )}
      {p && pending.kind === "deactivate" && (
        <ConfirmModal title={`Deactivate ${p.full_name}?`} confirmLabel="Deactivate" onClose={() => setPending(null)} onConfirm={() => patch(p, { is_active: false })}>
          <p>They are signed out at once and cannot sign in until you reactivate the account.</p>
        </ConfirmModal>
      )}
      {p && pending.kind === "delete" && (
        <ConfirmModal title={`Delete ${p.full_name}?`} confirmLabel="Delete account" danger onClose={() => setPending(null)} onConfirm={() => api(`/api/v1/users/${p.id}`, { method: "DELETE" }).then(onChanged)}>
          <p>The account is gone for good. What they did stays in the audit log under their name.</p>
        </ConfirmModal>
      )}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
    </div>
  );
}

function EditPersonModal({ person, roles, onClose, onSaved }: { person: User; roles: Role[]; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ full_name: person.full_name, role: person.role });
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api(`/api/v1/users/${person.id}`, { method: "PATCH", json: f });
      onSaved();
    } catch (err) {
      setError(errorText(err));
    }
  };
  return (
    <Modal open onClose={onClose} title={`Edit ${person.full_name}`}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Full name"><input className="input" required maxLength={200} value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        {roles.length > 1 && <Field label="Role" hint="Changing the role signs the person out."><select className="input" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>{roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}</select></Field>}
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary">Save</button></div>
      </form>
    </Modal>
  );
}
