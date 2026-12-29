import { useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { CreditCard, ExternalLink, HandCoins, KeyRound, Link2, Pencil, Trash2, UserPlus } from "lucide-react";
import { billingSentence, BillingBadge, PaymentsTable, PlanPicker, RecordPaymentModal } from "../components/billing";
import { RoomsAndKiosks } from "../components/locations";
import { AddPersonModal, LinkModal, PeopleTable } from "../components/people";
import { Breadcrumbs, CopyButton, ErrorNote, Field, LoadState, Modal, PageHeader, Stat } from "../components/ui";
import { TypedDeleteModal } from "../components/TypedDeleteModal";
import { api, errorText, type LocationDetail, type Organization, type PasswordLink, type Payment, type Plan, type Prices, type User } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatMoney } from "../lib/format";
import { useLoad } from "../lib/useLoad";

export interface BillingStatus {
  prices: Prices;
  stripe_configured: boolean;
  managed_by_organization: string | null;
  can_manage: boolean;
  has_customer: boolean;
}

/** One school as the operator or its organization sees it. Students and sign-ins are not available here. */
export default function LocationPage() {
  const { id = "" } = useParams();
  const { user } = useAuth();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const operator = user?.role === "SUPERSUDO";
  const [busyKiosk, setBusyKiosk] = useState(false);
  const { data: d, error, reload } = useLoad(async () => {
    const r = await api<LocationDetail>(`/api/v1/locations/${id}`);
    setBusyKiosk([...r.rooms.flatMap((x) => x.kiosks), ...r.unassigned_kiosks].some((k) => k.active_command));
    return r;
  }, [id], busyKiosk ? 4000 : 15000);
  const pay = useLoad(() => api<{ total: number; items: Payment[] }>(`/api/v1/payments?school_id=${id}&limit=12`), [id]);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);

  if (!d) return <LoadState data={d} error={error} onRetry={reload} />;
  const up = operator ? (d.organization_id ? `/admin/organizations/${d.organization_id}` : "/admin/organizations") : "/org";
  return (
    <>
      <Breadcrumbs items={operator ? [{ label: "Organizations", to: "/admin/organizations" }, { label: d.organization_name ?? "Organization", to: up }, { label: d.name }] : [{ label: "Locations", to: "/org" }, { label: d.name }]} />
      <PageHeader title={d.name} subtitle={[d.address, d.timezone].filter(Boolean).join(" · ")} actions={<button className="btn-secondary" onClick={() => setEditing(true)}><Pencil className="h-4 w-4" /> Edit</button>} />
      <LoadState data={d} error={error} onRetry={reload} />
      {params.get("billing") === "success" && <p role="status" className="mb-4 rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-900">Thank you. The subscription shows as paid here within a minute.</p>}

      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Kiosks online" value={`${d.kiosks_online} of ${d.kiosks_total}`} tone={d.kiosks_online < d.kiosks_total ? "amber" : "slate"} />
        <Stat label="Rooms" value={d.rooms_total} />
        <Stat label="Per month" value={<span className="text-2xl">{d.billing.monthly.amount_cents ? formatMoney(d.billing.monthly.amount_cents, d.billing.monthly.currency) : "—"}{d.billing.plan === "year" && <span className="block text-xs font-medium text-slate-500">paid by the year</span>}</span>} />
        <Stat label="Billing" value={<BillingBadge b={d.billing} />} />
      </div>

      <RoomsAndKiosks d={d} reload={reload} />

      <div className="mt-6 grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
        <Subscription d={d} operator={operator} onChanged={() => { void reload(); void pay.reload(); }} />
        {operator ? <PrincipalAccess d={d} /> : <SchoolAdmins d={d} />}
      </div>

      <section className="card mt-6">
        <h2 className="border-b border-slate-100 px-4 py-3 font-bold text-slate-900">Payments for this location</h2>
        <LoadState data={pay.data} error={pay.error} onRetry={pay.reload} />
        {pay.data && <PaymentsTable items={pay.data.items} showLocation={false} operator={operator} onChanged={() => { void reload(); void pay.reload(); }} />}
      </section>

      <section className="card mt-6 border-red-200 p-5">
        <h2 className="flex items-center gap-2 font-bold text-red-700"><Trash2 className="h-4 w-4" /> Delete this location</h2>
        <p className="mt-2 max-w-3xl text-sm text-slate-600">Erases its rooms, students, sign-in history, staff and kiosks for good, and cancels its subscription. The payment history is kept.</p>
        <button className="btn-danger mt-3" onClick={() => setDeleting(true)}>Delete location</button>
      </section>

      {editing && <EditLocationModal d={d} operator={operator} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); void reload(); }} />}
      <TypedDeleteModal
        open={deleting}
        title={`Delete ${d.name}`}
        warning={`This permanently deletes ${d.name} with its ${d.rooms_total} rooms and ${d.kiosks_total} kiosks, all students and all sign-in history, and cancels its subscription. This cannot be undone.`}
        expected={d.name}
        onClose={() => setDeleting(false)}
        onConfirm={async (password) => {
          try {
            await api(`/api/v1/locations/${d.id}`, { method: "DELETE", json: { confirm_school_name: d.name, password } });
            nav(up, { replace: true });
            return null;
          } catch (e) {
            return errorText(e);
          }
        }}
      />
    </>
  );
}

function Subscription({ d, operator, onChanged }: { d: LocationDetail; operator: boolean; onChanged: () => void }) {
  const st = useLoad(() => api<BillingStatus>(`/api/v1/billing/status?school_id=${d.id}`), [d.id]);
  const [recording, setRecording] = useState(false);
  const [payLink, setPayLink] = useState<string | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [plan, setPlan] = useState<Plan>("month");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const covered = d.billing.state === "ACTIVE" || d.billing.state === "TRIAL";
  const owes = ["past_due", "unpaid"].includes(d.billing.subscription_status);
  const go = async (path: string, extra: object = {}) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ url: string }>(path, { method: "POST", json: { school_id: d.id, ...extra } });
      setChoosing(false);
      if (operator) setPayLink(r.url);
      else window.location.assign(r.url);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card p-5">
      <div className="flex items-center justify-between gap-3"><h2 className="flex items-center gap-2 font-bold text-slate-900"><CreditCard className="h-4 w-4" /> Subscription</h2><BillingBadge b={d.billing} /></div>
      <p className="mt-3 text-sm text-slate-700">{billingSentence(d.billing)}</p>
      {st.data && d.billing.paid_by !== "stripe" && <p className="mt-1 text-sm text-slate-500">Price: {formatMoney(st.data.prices.month_cents, st.data.prices.currency)} per month or {formatMoney(st.data.prices.year_cents, st.data.prices.currency)} per year.</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        {operator && <button className="btn-primary" onClick={() => setRecording(true)}><HandCoins className="h-4 w-4" /> Record a payment</button>}
        {operator && !covered && !owes && st.data?.stripe_configured && <button className="btn-secondary" disabled={busy} onClick={() => setChoosing(true)}><Link2 className="h-4 w-4" /> Create payment link</button>}
        {!operator && !owes && d.billing.paid_by !== "stripe" && <button className="btn-primary" disabled={busy || !st.data?.stripe_configured} onClick={() => setChoosing(true)}><CreditCard className="h-4 w-4" /> Subscribe</button>}
        {!operator && st.data?.has_customer && <button className="btn-secondary" disabled={busy || !st.data.stripe_configured} onClick={() => go("/api/v1/billing/create-portal-session")}><ExternalLink className="h-4 w-4" /> {owes ? "Update card and pay" : d.billing.paid_by === "stripe" ? "Change plan, card or cancel" : "Cards and invoices"}</button>}
      </div>
      {st.data && !st.data.stripe_configured && <p className="mt-3 text-sm text-amber-800">{operator ? "Card payments are not connected yet: run scripts\\stripe_setup.py on the server (docs/DEPLOYMENT.md, section 9)." : "Card payments are not available yet. Please contact EduSafe to arrange payment."}</p>}
      <div className="mt-3"><ErrorNote error={error ?? st.error} /></div>
      {recording && <RecordPaymentModal organizationId={d.organization_id ?? undefined} locationId={d.id} onClose={() => setRecording(false)} onSaved={() => { setRecording(false); onChanged(); }} />}
      {choosing && st.data && (
        <Modal open onClose={() => setChoosing(false)} title={operator ? "Create a payment link" : "Subscribe"} wide>
          <p className="mb-4 text-sm text-slate-600">{operator ? `How should the customer pay for ${d.name}?` : `How would you like to pay for ${d.name}? You enter your card on Stripe's own page.`}</p>
          <PlanPicker prices={st.data.prices} value={plan} onChange={setPlan} />
          <div className="mt-3"><ErrorNote error={error} /></div>
          <div className="mt-5 flex justify-end gap-2">
            <button className="btn-secondary" onClick={() => setChoosing(false)}>Cancel</button>
            <button className="btn-primary" disabled={busy} onClick={() => go("/api/v1/billing/create-checkout-session", { plan })}>{operator ? "Create link" : "Continue to payment"}</button>
          </div>
        </Modal>
      )}
      {payLink && (
        <Modal open onClose={() => setPayLink(null)} title="Payment link" wide>
          <div className="space-y-4 text-sm text-slate-600">
            <p>Send this to the customer. They enter their card on Stripe's own page, and {d.name} is then paid every {plan}. The link works for 24 hours.</p>
            <div className="flex gap-2"><input className="input font-mono text-xs" readOnly value={payLink} aria-label="Payment link" /><CopyButton text={payLink} label="Copy link" /></div>
          </div>
        </Modal>
      )}
    </section>
  );
}

/** The operator can help a principal get in, but does not see who works at the school. */
function PrincipalAccess({ d }: { d: LocationDetail }) {
  const [adding, setAdding] = useState(false);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  return (
    <section className="card p-5">
      <h2 className="flex items-center gap-2 font-bold text-slate-900"><KeyRound className="h-4 w-4" /> Principal access</h2>
      <p className="mt-3 text-sm text-slate-600">Add a principal, or enter the email of the current one to give them a new password link. For privacy you do not see the school's staff list, and the school sees this action in its audit log.</p>
      <button className="btn-secondary mt-4" onClick={() => setAdding(true)}><UserPlus className="h-4 w-4" /> Add or reset a principal</button>
      {adding && <AddPersonModal title={`Principal of ${d.name}`} url={`/api/v1/locations/${d.id}/admins`} onClose={() => setAdding(false)} onSaved={(l, name) => { setAdding(false); if (l) setLink({ link: l, name }); }} />}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
    </section>
  );
}

function SchoolAdmins({ d }: { d: LocationDetail }) {
  const people = useLoad(() => api<User[]>(`/api/v1/locations/${d.id}/admins`), [d.id]);
  const [adding, setAdding] = useState(false);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  return (
    <section className="card">
      <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"><h2 className="font-bold text-slate-900">Principals and administrators</h2><button className="btn-secondary py-1.5" onClick={() => setAdding(true)}><UserPlus className="h-4 w-4" /> Add</button></div>
      <LoadState data={people.data} error={people.error} onRetry={people.reload} />
      {people.data && <PeopleTable people={people.data} manageable={["PRINCIPAL", "SCHOOL_ADMIN"]} onChanged={people.reload} />}
      {adding && <AddPersonModal title="Add a principal or administrator" roles={["PRINCIPAL", "SCHOOL_ADMIN"]} url={`/api/v1/locations/${d.id}/admins`} onClose={() => setAdding(false)} onSaved={(l, name) => { setAdding(false); if (l) setLink({ link: l, name }); void people.reload(); }} />}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
    </section>
  );
}

function EditLocationModal({ d, operator, onClose, onSaved }: { d: LocationDetail; operator: boolean; onClose: () => void; onSaved: () => void }) {
  const zones = useLoad(() => api<string[]>("/api/v1/schools/timezones"), []);
  const orgs = useLoad(() => (operator ? api<Organization[]>("/api/v1/organizations") : Promise.resolve([])), [operator]);
  const [f, setF] = useState({ name: d.name, address: d.address ?? "", timezone: d.timezone, organization_id: d.organization_id ?? "" });
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api(`/api/v1/locations/${d.id}`, { method: "PATCH", json: { name: f.name, address: f.address || null, timezone: f.timezone, ...(operator && f.organization_id ? { organization_id: f.organization_id } : {}) } });
      onSaved();
    } catch (err) {
      setError(errorText(err));
    }
  };
  return (
    <Modal open onClose={onClose} title="Edit location">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Name"><input className="input" required minLength={2} maxLength={200} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Address"><input className="input" maxLength={400} value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} /></Field>
        <Field label="Timezone" hint="Kiosk clocks change within 30 seconds."><select className="input" value={f.timezone} onChange={(e) => setF({ ...f, timezone: e.target.value })}>{(zones.data ?? [f.timezone]).map((z) => <option key={z}>{z}</option>)}</select></Field>
        {operator && <Field label="Organization" hint="Moving a location gives the other organization's administrators access to it."><select className="input" value={f.organization_id} onChange={(e) => setF({ ...f, organization_id: e.target.value })}>{(orgs.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select></Field>}
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary">Save</button></div>
      </form>
    </Modal>
  );
}
