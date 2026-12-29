import { Link } from "react-router-dom";
import { AlertTriangle, CreditCard, Tablet } from "lucide-react";
import { BillingBadge } from "../../components/billing";
import { Empty, LoadState, PageHeader, Stat } from "../../components/ui";
import { api, type Location, type Money, type Payment } from "../../lib/api";
import { formatDate, formatMoney, formatMoneyList } from "../../lib/format";
import { useLoad } from "../../lib/useLoad";

interface Overview {
  organizations: number;
  locations: number;
  locations_by_state: Record<"ACTIVE" | "TRIAL" | "GRACE" | "RESTRICTED", number>;
  kiosks_total: number;
  kiosks_online: number;
  recurring_monthly: Money[];
  received_this_month: Money[];
  outstanding: Money[];
  unpaid_locations: Location[];
  failed_payments: Payment[];
  offline_kiosks: { school_id: string; school_name: string; offline: number }[];
  stripe_configured: boolean;
  stripe_setup_outdated: boolean;
}

export default function OverviewPage() {
  const { data: ov, error, reload } = useLoad(() => api<Overview>("/api/v1/admin/overview"), [], 30000);
  if (!ov) return <LoadState data={ov} error={error} onRetry={reload} />;
  const paid = ov.locations_by_state.ACTIVE + ov.locations_by_state.TRIAL;
  if (ov.organizations === 0) return (
    <>
      <PageHeader title="Overview" />
      <div className="card"><Empty title="Add your first organization"><p className="max-w-md">An organization is a school board or an independent school. It has locations, locations have rooms, and rooms have kiosks.</p><Link className="btn-primary mt-4" to="/admin/organizations?new=1">Add an organization</Link></Empty></div>
    </>
  );
  return (
    <>
      <PageHeader title="Overview" subtitle={`${ov.organizations} organization${ov.organizations === 1 ? "" : "s"}, ${ov.locations} location${ov.locations === 1 ? "" : "s"}`} />
      <LoadState data={ov} error={error} onRetry={reload} />
      {!ov.stripe_configured && (
        <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"><b>Card payments are off.</b> Run scripts\stripe_setup.py on the server to connect your Stripe account (docs/DEPLOYMENT.md, section 9). Until then you can record payments yourself.</p>
      )}
      {ov.stripe_setup_outdated && (
        <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"><b>Stripe is only partly connected.</b> Run scripts\stripe_setup.py on the server once more, then restart it. Until then, payments and cancellations can take up to six hours to show here.</p>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Received this month" value={<span className="text-2xl">{formatMoneyList(ov.received_this_month)}</span>} />
        <Stat label="Recurring per month" value={<span className="text-2xl">{formatMoneyList(ov.recurring_monthly)}</span>} />
        <Stat label="Locations paid" value={`${paid} of ${ov.locations}`} tone={paid < ov.locations ? "amber" : "slate"} />
        <Stat label="Kiosks online" value={`${ov.kiosks_online} of ${ov.kiosks_total}`} tone={ov.kiosks_online < ov.kiosks_total ? "amber" : "slate"} />
      </div>

      <div className="mt-6 grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
        <section className="card">
          <h2 className="flex items-center gap-2 border-b border-slate-100 px-4 py-3 font-bold text-slate-900"><CreditCard className="h-4 w-4" /> Not paid{ov.unpaid_locations.length > 0 && ` (${ov.unpaid_locations.length})`}</h2>
          {ov.unpaid_locations.length === 0 ? <p className="px-4 py-3 text-sm text-slate-500">Every location is paid.</p> : (
            <ul className="divide-y divide-slate-100">
              {ov.unpaid_locations.slice(0, 12).map((l) => (
                <li key={l.id}>
                  <Link to={`/admin/locations/${l.id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-50">
                    <span className="min-w-0 flex-1"><span className="block truncate font-semibold text-slate-900">{l.name}</span><span className="block truncate text-xs text-slate-500">{l.organization_name}</span></span>
                    <span className="text-right text-xs text-slate-600">{l.billing.state === "GRACE" ? `${l.billing.days_left} day${l.billing.days_left === 1 ? "" : "s"} left` : `since ${formatDate(l.billing.restricted_on)}`}</span>
                    <BillingBadge b={l.billing} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
        <div className="space-y-6">
          {ov.failed_payments.length > 0 && (
            <section className="card">
              <h2 className="flex items-center gap-2 border-b border-slate-100 px-4 py-3 font-bold text-slate-900"><AlertTriangle className="h-4 w-4 text-red-600" /> Failed payments <span className="ml-auto text-sm font-semibold text-slate-600">{formatMoneyList(ov.outstanding)} owed</span></h2>
              <ul className="divide-y divide-slate-100">
                {ov.failed_payments.map((p) => (
                  <li key={p.id}>
                    <Link to={p.school_id ? `/admin/locations/${p.school_id}` : "/admin/payments"} className="flex items-center gap-3 px-4 py-3 text-sm hover:bg-slate-50">
                      <span className="min-w-0 flex-1"><span className="block truncate font-semibold text-slate-900">{p.school_name ?? p.organization_name}</span><span className="block text-xs text-slate-500">{p.next_attempt_at ? `Stripe tries again ${formatDate(p.next_attempt_at)}` : formatDate(p.issued_at)}</span></span>
                      <span className="font-semibold tabular-nums">{formatMoney(p.amount_due_cents, p.currency)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section className="card">
            <h2 className="flex items-center gap-2 border-b border-slate-100 px-4 py-3 font-bold text-slate-900"><Tablet className="h-4 w-4" /> Offline kiosks</h2>
            {ov.offline_kiosks.length === 0 ? <p className="px-4 py-3 text-sm text-slate-500">{ov.kiosks_total ? "Every kiosk is online." : "No kiosks are paired yet."}</p> : (
              <ul className="divide-y divide-slate-100">
                {ov.offline_kiosks.map((o) => (
                  <li key={o.school_id}><Link to={`/admin/locations/${o.school_id}`} className="flex items-center justify-between px-4 py-3 text-sm hover:bg-slate-50"><span className="font-semibold text-slate-900">{o.school_name}</span><span className="text-slate-600">{o.offline} offline</span></Link></li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </>
  );
}
