import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { HandCoins, Mail, Pencil, Phone, Plus, Trash2, UserPlus } from "lucide-react";
import { PaymentsTable, RecordPaymentModal } from "../../components/billing";
import { AddLocationModal, LocationsTable } from "../../components/locations";
import { AddPersonModal, LinkModal, PeopleTable } from "../../components/people";
import { Breadcrumbs, Empty, ErrorNote, Field, LoadState, Modal, PageHeader, Stat } from "../../components/ui";
import { TypedDeleteModal } from "../../components/TypedDeleteModal";
import { api, errorText, type Location, type Organization, type PasswordLink, type Payment, type User } from "../../lib/api";
import { formatDate, formatMoneyList } from "../../lib/format";
import { useLoad } from "../../lib/useLoad";

export default function OrganizationPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const org = useLoad(() => api<Organization>(`/api/v1/organizations/${id}`), [id], 30000);
  const locations = useLoad(() => api<Location[]>(`/api/v1/locations?organization_id=${id}`), [id], 30000);
  const admins = useLoad(() => api<User[]>(`/api/v1/organizations/${id}/admins`), [id]);
  const pay = useLoad(() => api<{ total: number; items: Payment[] }>(`/api/v1/payments?organization_id=${id}&limit=8`), [id]);
  const [dialog, setDialog] = useState<"edit" | "location" | "admin" | "payment" | "delete" | null>(null);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  const close = () => setDialog(null);
  const refresh = () => { void org.reload(); void locations.reload(); void pay.reload(); };
  const o = org.data;
  if (!o) return <LoadState data={o} error={org.error} onRetry={org.reload} />;
  return (
    <>
      <Breadcrumbs items={[{ label: "Organizations", to: "/admin/organizations" }, { label: o.name }]} />
      <PageHeader
        title={o.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
            {o.contact_name && <span>{o.contact_name}</span>}
            {o.contact_email && <a className="inline-flex items-center gap-1 hover:underline" href={`mailto:${o.contact_email}`}><Mail className="h-3.5 w-3.5" /> {o.contact_email}</a>}
            {o.contact_phone && <a className="inline-flex items-center gap-1 hover:underline" href={`tel:${o.contact_phone}`}><Phone className="h-3.5 w-3.5" /> {o.contact_phone}</a>}
            <span>Customer since {formatDate(o.created_at)}</span>
          </span>
        }
        actions={<><button className="btn-secondary" onClick={() => setDialog("edit")}><Pencil className="h-4 w-4" /> Edit</button><button className="btn-primary" onClick={() => setDialog("payment")} disabled={!o.locations_total}><HandCoins className="h-4 w-4" /> Record a payment</button></>}
      />
      <LoadState data={o} error={org.error ?? locations.error} onRetry={refresh} />
      {o.notes && <p className="mb-4 whitespace-pre-wrap rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-900">{o.notes}</p>}
      <div className="mb-6 grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Stat label="Locations paid" value={`${o.locations_paid} of ${o.locations_total}`} tone={o.locations_paid < o.locations_total ? "amber" : "slate"} />
        <Stat label="Kiosks online" value={`${o.kiosks_online} of ${o.kiosks_total}`} tone={o.kiosks_online < o.kiosks_total ? "amber" : "slate"} />
        <Stat label="Per month" value={<span className="text-2xl">{formatMoneyList(o.monthly)}</span>} />
        <Stat label="Owed" value={<span className="text-2xl">{formatMoneyList(o.outstanding)}</span>} tone={o.outstanding.length ? "red" : "slate"} />
      </div>

      <section className="card">
        <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"><h2 className="font-bold text-slate-900">Locations</h2><button className="btn-primary py-1.5" onClick={() => setDialog("location")}><Plus className="h-4 w-4" /> Add location</button></div>
        {locations.data ? <LocationsTable items={locations.data} empty={<Empty title="No locations yet">Add the first school of {o.name}.</Empty>} /> : <LoadState data={null} error={locations.error} onRetry={locations.reload} />}
      </section>

      <section className="card mt-6">
        <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"><h2 className="font-bold text-slate-900">Payments</h2><Link className="text-sm font-semibold text-brand-700 hover:underline" to={`/admin/payments?organization=${o.id}`}>All payments{pay.data && pay.data.total > 8 ? ` (${pay.data.total})` : ""}</Link></div>
        {pay.data ? <PaymentsTable items={pay.data.items} operator onChanged={refresh} /> : <LoadState data={null} error={pay.error} onRetry={pay.reload} />}
      </section>

      <section className="card mt-6">
        <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"><h2 className="font-bold text-slate-900">Administrators</h2><button className="btn-secondary py-1.5" onClick={() => setDialog("admin")}><UserPlus className="h-4 w-4" /> Add</button></div>
        {admins.data ? (admins.data.length ? <PeopleTable people={admins.data} manageable={["ORG_ADMIN"]} onChanged={admins.reload} /> : <Empty title="No administrator yet">Without one, each school's principal manages its own subscription.</Empty>) : <LoadState data={null} error={admins.error} onRetry={admins.reload} />}
      </section>

      <section className="card mt-6 border-red-200 p-5">
        <h2 className="flex items-center gap-2 font-bold text-red-700"><Trash2 className="h-4 w-4" /> Delete this organization</h2>
        <p className="mt-2 max-w-3xl text-sm text-slate-600">Erases the organization with all of its locations, students, sign-in history, staff and kiosks, and cancels every subscription. The payment history is kept.</p>
        <button className="btn-danger mt-3" onClick={() => setDialog("delete")}>Delete organization</button>
      </section>

      {dialog === "edit" && <EditOrganizationModal o={o} operator onClose={close} onSaved={() => { close(); refresh(); }} />}
      {dialog === "location" && <AddLocationModal organizationId={o.id} onClose={close} onSaved={(l, name) => { close(); refresh(); if (l) setLink({ link: l, name }); }} />}
      {dialog === "payment" && <RecordPaymentModal organizationId={o.id} onClose={close} onSaved={() => { close(); refresh(); }} />}
      {dialog === "admin" && <AddPersonModal title={`Add an administrator for ${o.name}`} explain="They manage locations, kiosks and billing. They never see student records." url={`/api/v1/organizations/${o.id}/admins`} onClose={close} onSaved={(l, name) => { close(); void admins.reload(); if (l) setLink({ link: l, name }); }} />}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
      <TypedDeleteModal
        open={dialog === "delete"}
        title={`Delete ${o.name}`}
        warning={`This permanently deletes ${o.name} with its ${o.locations_total} location${o.locations_total === 1 ? "" : "s"}, ${o.kiosks_total} kiosks, all students and all sign-in history, and cancels every subscription. This cannot be undone.`}
        expected={o.name}
        onClose={close}
        onConfirm={async (password) => {
          try {
            await api(`/api/v1/organizations/${o.id}`, { method: "DELETE", json: { confirm_name: o.name, password } });
            nav("/admin/organizations", { replace: true });
            return null;
          } catch (e) {
            return errorText(e);
          }
        }}
      />
    </>
  );
}

export function EditOrganizationModal({ o, operator, onClose, onSaved }: { o: Organization; operator?: boolean; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ name: o.name, contact_name: o.contact_name ?? "", contact_email: o.contact_email ?? "", contact_phone: o.contact_phone ?? "", notes: o.notes ?? "", domains: o.allowed_email_domains.join(", ") });
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api(`/api/v1/organizations/${o.id}`, {
        method: "PATCH",
        json: { name: f.name, contact_name: f.contact_name || null, contact_email: f.contact_email || null, contact_phone: f.contact_phone || null, allowed_email_domains: f.domains.split(",").map((d) => d.trim()).filter(Boolean), ...(operator ? { notes: f.notes || null } : {}) },
      });
      onSaved();
    } catch (err) {
      setError(errorText(err));
    }
  };
  return (
    <Modal open onClose={onClose} title="Edit organization" wide>
      <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Field label="Name" className="sm:col-span-2"><input className="input" required minLength={2} maxLength={200} value={f.name} onChange={set("name")} /></Field>
        <Field label="Contact person"><input className="input" maxLength={200} value={f.contact_name} onChange={set("contact_name")} /></Field>
        <Field label="Contact email"><input className="input" type="email" value={f.contact_email} onChange={set("contact_email")} /></Field>
        <Field label="Phone"><input className="input" maxLength={40} value={f.contact_phone} onChange={set("contact_phone")} /></Field>
        <Field label="Google sign-in email domains" hint="For the organization's administrators. Each school sets its own."><input className="input" placeholder="hdsb.ca" value={f.domains} onChange={set("domains")} /></Field>
        {operator && <Field label="Private notes" hint="Only you can see these." className="sm:col-span-2"><textarea className="input" rows={3} maxLength={5000} value={f.notes} onChange={set("notes")} /></Field>}
        <div className="sm:col-span-2"><ErrorNote error={error} /></div>
        <div className="flex justify-end gap-2 sm:col-span-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary">Save</button></div>
      </form>
    </Modal>
  );
}
