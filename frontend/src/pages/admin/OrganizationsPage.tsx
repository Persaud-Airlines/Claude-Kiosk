import { useMemo, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ChevronRight, Plus, Search } from "lucide-react";
import { LinkModal } from "../../components/people";
import { Empty, ErrorNote, Field, LoadState, Modal, PageHeader } from "../../components/ui";
import { api, errorText, type Organization, type PasswordLink } from "../../lib/api";
import { formatDate, formatMoneyList } from "../../lib/format";
import { useLoad } from "../../lib/useLoad";

export default function OrganizationsPage() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const { data, error, reload } = useLoad(() => api<Organization[]>("/api/v1/organizations"), [], 30000);
  const [q, setQ] = useState("");
  const [link, setLink] = useState<{ link: PasswordLink; name: string; id: string } | null>(null);
  const adding = params.get("new") === "1";
  const setAdding = (on: boolean) => setParams(on ? { new: "1" } : {}, { replace: true });
  const rows = useMemo(() => (data ?? []).filter((o) => [o.name, o.contact_name, o.contact_email].some((v) => v?.toLowerCase().includes(q.trim().toLowerCase()))), [data, q]);
  return (
    <>
      <PageHeader title="Organizations" subtitle="School boards and independent schools, with their locations and payments." actions={<button className="btn-primary" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add organization</button>} />
      <LoadState data={data} error={error} onRetry={reload} />
      {data && (
        <div className="card">
          {data.length > 5 && (
            <label className="flex items-center gap-2 border-b border-slate-100 px-4 py-2.5"><Search className="h-4 w-4 text-slate-400" /><input className="w-full bg-transparent text-sm focus:outline-none" placeholder="Search by name or contact" aria-label="Search organizations" value={q} onChange={(e) => setQ(e.target.value)} /></label>
          )}
          {rows.length === 0 ? <Empty title={data.length ? "Nothing matches" : "No organizations yet"}>{!data.length && "Add a school board or an independent school to get started."}</Empty> : (
            <div className="relative overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-100">
                <thead><tr><th className="th">Organization</th><th className="th">Locations paid</th><th className="th">Kiosks online</th><th className="th text-right">Per month</th><th className="th text-right">Owed</th><th className="th">Last payment</th><th className="th" /></tr></thead>
                <tbody className="divide-y divide-slate-50">
                  {rows.map((o) => (
                    <tr key={o.id} className="cursor-pointer hover:bg-slate-50" onClick={() => nav(`/admin/organizations/${o.id}`)}>
                      <td className="td"><button className="text-left font-semibold text-slate-900 hover:underline">{o.name}</button>{o.contact_name && <span className="block text-xs text-slate-500">{o.contact_name}</span>}</td>
                      <td className="td tabular-nums">
                        {o.locations_total === 0 ? <span className="text-slate-500">none yet</span> : `${o.locations_paid} of ${o.locations_total}`}
                        {o.locations_grace > 0 && <span className="badge ml-2 bg-amber-100 text-amber-900">{o.locations_grace} due</span>}
                        {o.locations_restricted > 0 && <span className="badge ml-2 bg-red-100 text-red-700">{o.locations_restricted} off</span>}
                      </td>
                      <td className="td tabular-nums">{o.kiosks_total === 0 ? <span className="text-slate-500">none</span> : <span className={o.kiosks_online < o.kiosks_total ? "font-semibold text-amber-700" : ""}>{o.kiosks_online} of {o.kiosks_total}</span>}</td>
                      <td className="td whitespace-nowrap text-right tabular-nums">{formatMoneyList(o.monthly)}</td>
                      <td className={`td whitespace-nowrap text-right tabular-nums ${o.outstanding.length ? "font-semibold text-red-700" : ""}`}>{formatMoneyList(o.outstanding)}</td>
                      <td className="td whitespace-nowrap">{formatDate(o.last_payment_at)}</td>
                      <td className="td text-right text-slate-400"><ChevronRight className="inline h-4 w-4" /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      {adding && <AddOrganizationModal onClose={() => setAdding(false)} onSaved={(o, name) => { setAdding(false); if (o.password_link) { setLink({ link: o.password_link, name, id: o.id }); void reload(); } else nav(`/admin/organizations/${o.id}`); }} />}
      {link && <LinkModal {...link} onClose={() => nav(`/admin/organizations/${link.id}`)} />}
    </>
  );
}

function AddOrganizationModal({ onClose, onSaved }: { onClose: () => void; onSaved: (o: Organization & { password_link: PasswordLink | null }, name: string) => void }) {
  const [f, setF] = useState({ name: "", contact_phone: "", admin_name: "", admin_email: "", notes: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const json = { ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim() || null])), contact_name: f.admin_name || null, contact_email: f.admin_email || null };
      onSaved(await api("/api/v1/organizations", { method: "POST", json }), f.admin_name);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title="Add an organization" wide>
      <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Field label="Name" className="sm:col-span-2"><input className="input" autoFocus required minLength={2} maxLength={200} placeholder="Halton District School Board" value={f.name} onChange={set("name")} /></Field>
        <div className="border-t border-slate-100 pt-3 text-sm text-slate-600 sm:col-span-2"><b className="text-slate-800">Administrator</b> (you can add this later). They manage locations, kiosks and billing, but never see student records. You get a link to send them.</div>
        <Field label="Name"><input className="input" value={f.admin_name} onChange={set("admin_name")} required={!!f.admin_email} /></Field>
        <Field label="Email"><input className="input" type="email" value={f.admin_email} onChange={set("admin_email")} required={!!f.admin_name} /></Field>
        <Field label="Phone"><input className="input" maxLength={40} value={f.contact_phone} onChange={set("contact_phone")} /></Field>
        <Field label="Private notes" hint="Only you can see these."><input className="input" maxLength={5000} value={f.notes} onChange={set("notes")} /></Field>
        <div className="sm:col-span-2"><ErrorNote error={error} /></div>
        <div className="flex justify-end gap-2 sm:col-span-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy}>Add organization</button></div>
      </form>
    </Modal>
  );
}
