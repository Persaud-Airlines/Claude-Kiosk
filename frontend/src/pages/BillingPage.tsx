import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CreditCard, ExternalLink, ShieldCheck } from "lucide-react";
import { BillingBadge, billingSentence, PaymentsTable, PlanPicker } from "../components/billing";
import { ErrorNote, LoadState, PageHeader } from "../components/ui";
import { api, errorText, type BillingState, type Payment, type Plan } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useLoad } from "../lib/useLoad";
import type { BillingStatus } from "./LocationPage";

/** Billing as a school sees it. When its organization pays, there is nothing to do here. */
export default function BillingPage() {
  const { schoolId, school, reloadSchool } = useAuth();
  const [params] = useSearchParams();
  const st = useLoad(() => api<BillingStatus & BillingState>("/api/v1/billing/status"), [schoolId], 15000);
  const pay = useLoad(() => api<{ total: number; items: Payment[] }>("/api/v1/payments?limit=100"), [schoolId]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [plan, setPlan] = useState<Plan>("month");
  const state = st.data?.state;
  useEffect(() => {
    void reloadSchool(); // keeps the banner in step after paying
  }, [state, reloadSchool]);
  const go = async (path: string, json: object = {}) => {
    setBusy(true);
    setError(null);
    try {
      window.location.assign((await api<{ url: string }>(path, { method: "POST", json })).url);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  const b = st.data;
  if (!b) return <LoadState data={b} error={st.error} onRetry={st.reload} />;
  const owes = ["past_due", "unpaid"].includes(b.subscription_status);
  const canSubscribe = !b.managed_by_organization && !owes && b.paid_by !== "stripe";
  return (
    <>
      <PageHeader title="Billing" subtitle={school?.name} />
      <LoadState data={b} error={st.error} onRetry={st.reload} />
      {params.get("status") === "success" && b.state !== "ACTIVE" && <p role="status" className="mb-4 rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-900">Thank you. Your subscription shows as paid here within a minute.</p>}
      <section className="card max-w-2xl p-6">
        <div className="flex items-start justify-between gap-3">
          <h2 className="font-bold text-slate-900">School subscription</h2>
          <BillingBadge b={b} />
        </div>
        <p className="mt-2 text-sm text-slate-700">{billingSentence(b)}</p>
        {canSubscribe && b.stripe_configured && <div className="mt-5"><PlanPicker prices={b.prices} value={plan} onChange={setPlan} /></div>}
        {b.managed_by_organization ? <p className="mt-2 text-sm text-slate-600"><b>{b.managed_by_organization}</b> pays for this school. Please contact them about invoices or cards.</p> : (
          <div className="mt-5 flex flex-wrap gap-2">
            {canSubscribe && <button className="btn-primary" disabled={busy || !b.stripe_configured} onClick={() => go("/api/v1/billing/create-checkout-session", { plan })}><CreditCard className="h-4 w-4" /> Subscribe</button>}
            {b.has_customer && <button className="btn-secondary" disabled={busy || !b.stripe_configured} onClick={() => go("/api/v1/billing/create-portal-session")}><ExternalLink className="h-4 w-4" /> {owes ? "Update card and pay" : b.paid_by === "stripe" ? "Change plan, card or cancel" : "Cards and invoices"}</button>}
          </div>
        )}
        {!b.stripe_configured && !b.managed_by_organization && <p className="mt-3 text-sm text-amber-800">Card payments are not available yet. Please contact EduSafe to arrange payment.</p>}
        <div className="mt-3"><ErrorNote error={error} /></div>
      </section>
      <p className="mt-4 flex max-w-2xl gap-3 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900"><ShieldCheck className="h-5 w-5 shrink-0" /><span><b>Emergencies always work.</b> If a payment is late, kiosks keep working for 7 days. After that only everyday sign-ins stop: lockdown and fire sign-in, the locator and the roll-call are never switched off.</span></p>
      <section className="card mt-6"><h2 className="border-b border-slate-100 px-4 py-3 font-bold text-slate-900">Payments</h2><LoadState data={pay.data} error={pay.error} onRetry={pay.reload} />{pay.data && <PaymentsTable items={pay.data.items} showLocation={false} />}</section>
    </>
  );
}
