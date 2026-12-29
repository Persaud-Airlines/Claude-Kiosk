import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Download, HandCoins, RefreshCw } from "lucide-react";
import { MonthlyChart, PAYMENT_STATUSES, PaymentsTable, RecordPaymentModal } from "../components/billing";
import { ErrorNote, LoadState, PageHeader, Stat } from "../components/ui";
import { api, download, errorText, qs, type Money, type Organization, type Payment } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatMoneyList } from "../lib/format";
import { useLoad } from "../lib/useLoad";

const PAGE = 50;

/** Every payment: for the operator across all organizations, for an organization its own. */
export default function PaymentsPage() {
  const { user } = useAuth();
  const operator = user?.role === "SUPERSUDO";
  const [params, setParams] = useSearchParams();
  const filter = { organization_id: params.get("organization") ?? "", status: params.get("status") ?? "", since: params.get("since") ?? "", until: params.get("until") ?? "", q: params.get("q") ?? "" };
  const page = Number(params.get("page") ?? 0);
  const [search, setSearch] = useState(filter.q);
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };
  useEffect(() => {
    const t = setTimeout(() => search !== filter.q && set("q", search), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const key = JSON.stringify([filter, page]);
  const orgs = useLoad(() => (operator ? api<Organization[]>("/api/v1/organizations") : Promise.resolve([])), [operator]);
  const list = useLoad(() => api<{ total: number; items: Payment[] }>(`/api/v1/payments${qs({ ...filter, limit: PAGE, offset: page * PAGE })}`), [key]);
  const sum = useLoad(() => api<{ received_this_month: Money[]; outstanding: Money[]; months: { month: string; received: Money[] }[]; stripe_configured: boolean; currency: string }>(`/api/v1/payments/summary${qs({ organization_id: filter.organization_id })}`), [filter.organization_id]);
  const refresh = () => { void list.reload(); void sum.reload(); };
  const run = async (job: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await job();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const currencies = [...new Set((sum.data?.months ?? []).flatMap((m) => m.received.map((r) => r.currency)))].sort();
  const yearTotal = (sum.data?.months ?? []).flatMap((m) => m.received).reduce<Record<string, number>>((a, r) => ({ ...a, [r.currency]: (a[r.currency] ?? 0) + r.amount_cents }), {});
  const filtered = Object.values(filter).some(Boolean);
  const total = list.data?.total ?? 0;

  return (
    <>
      <PageHeader
        title="Payments"
        subtitle={operator ? "Everything your customers paid, owe or got back." : "Everything your organization paid for EduSafe."}
        actions={
          <>
            <button className="btn-secondary" disabled={busy || total === 0} onClick={() => run(() => download(`/api/v1/payments/export.csv${qs(filter)}`))}><Download className="h-4 w-4" /> Export</button>
            {operator && sum.data?.stripe_configured && (
              <button className="btn-secondary" disabled={busy} title="Runs by itself every six hours" onClick={() => run(async () => {
                const r = await api<{ invoices: number; subscriptions: number; errors: string[] }>("/api/v1/payments/sync", { method: "POST" });
                setMessage(`Up to date with Stripe: ${r.invoices} invoices and ${r.subscriptions} subscriptions checked.${r.errors.length ? ` Not everything worked: ${r.errors.join("; ")}.` : ""}`);
                refresh();
              })}><RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} /> Update from Stripe</button>
            )}
            {operator && <button className="btn-primary" onClick={() => setRecording(true)}><HandCoins className="h-4 w-4" /> Record a payment</button>}
          </>
        }
      />
      {message && <p role="status" className="mb-4 rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-900">{message}</p>}
      {error && <div className="mb-4"><ErrorNote error={error} /></div>}

      <LoadState data={sum.data} error={sum.error} onRetry={sum.reload} />
      {sum.data && (
        <div className="mb-6 grid grid-cols-1 gap-3 lg:grid-cols-[16rem_minmax(0,1fr)]">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-1">
            <Stat label="Received this month" value={<span className="text-2xl">{formatMoneyList(sum.data.received_this_month)}</span>} />
            <Stat label="Last 12 months" value={<span className="text-2xl">{formatMoneyList(Object.entries(yearTotal).map(([currency, amount_cents]) => ({ currency, amount_cents })))}</span>} />
            <Stat label="Owed" tone={sum.data.outstanding.length ? "red" : "slate"} value={<span className="text-2xl">{formatMoneyList(sum.data.outstanding)}</span>} />
          </div>
          <div className="card space-y-6 p-4">
            {currencies.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">The monthly chart appears after the first payment.</p> : currencies.map((c) => <MonthlyChart key={c} months={sum.data!.months} currency={c} />)}
          </div>
        </div>
      )}

      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="min-w-[12rem] flex-1"><span className="label">Search</span><input className="input" placeholder="Name, invoice or cheque number" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
        {operator && <label><span className="label">Organization</span><select className="input" value={filter.organization_id} onChange={(e) => set("organization", e.target.value)}><option value="">All</option>{(orgs.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select></label>}
        <label><span className="label">Status</span><select className="input" value={filter.status} onChange={(e) => set("status", e.target.value)}><option value="">All</option>{PAYMENT_STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</select></label>
        <label><span className="label">From</span><input type="date" className="input" value={filter.since} onChange={(e) => set("since", e.target.value)} /></label>
        <label><span className="label">To</span><input type="date" className="input" value={filter.until} onChange={(e) => set("until", e.target.value)} /></label>
        {filtered && <button className="btn-ghost" onClick={() => { setSearch(""); setParams({}, { replace: true }); }}>Clear</button>}
      </div>
      <div className="card">
        <LoadState data={list.data} error={list.error} onRetry={list.reload} />
        {list.data && (filtered && total === 0 ? <p className="px-4 py-8 text-center text-sm text-slate-500">No payment matches these filters.</p> : <PaymentsTable items={list.data.items} showOrganization={operator} operator={operator} onChanged={refresh} />)}
        {total > PAGE && (
          <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-sm text-slate-600">
            <span>{page * PAGE + 1} to {Math.min(total, (page + 1) * PAGE)} of {total}</span>
            <span className="flex gap-2"><button className="btn-secondary py-1" disabled={page === 0} onClick={() => set("page", String(page - 1 || ""))}>Newer</button><button className="btn-secondary py-1" disabled={(page + 1) * PAGE >= total} onClick={() => set("page", String(page + 1))}>Older</button></span>
          </div>
        )}
      </div>
      {recording && <RecordPaymentModal organizationId={filter.organization_id || undefined} onClose={() => setRecording(false)} onSaved={() => { setRecording(false); setMessage("Payment recorded."); refresh(); }} />}
    </>
  );
}
