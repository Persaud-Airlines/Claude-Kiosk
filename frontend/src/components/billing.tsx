import { useMemo, useState, type FormEvent } from "react";
import { Ban, ExternalLink, FileText } from "lucide-react";
import { api, errorText, type BillingState, type Location, type Organization, type Payment, type PaymentStatus, type Plan, type Prices } from "../lib/api";
import { formatDate, formatLastDay, formatMoney, isoDay } from "../lib/format";
import { useLoad } from "../lib/useLoad";
import { ConfirmModal, Empty, ErrorNote, Field, Menu, Modal } from "./ui";

const STATE: Record<BillingState["state"], [string, string]> = {
  ACTIVE: ["Paid", "bg-emerald-100 text-emerald-800"],
  TRIAL: ["Trial", "bg-sky-100 text-sky-800"],
  GRACE: ["Payment due", "bg-amber-100 text-amber-900"],
  RESTRICTED: ["Kiosks off", "bg-red-100 text-red-700"],
};

export function BillingBadge({ b }: { b: BillingState }) {
  return <span className={`badge whitespace-nowrap ${STATE[b.state][1]}`}>{STATE[b.state][0]}</span>;
}

/** One sentence that says what is going on and what happens next. */
export function billingSentence(b: BillingState): string {
  if (b.state === "ACTIVE" || b.state === "TRIAL") {
    if (b.paid_by === "manual") return `Paid until ${formatLastDay(b.covered_until)} (recorded by EduSafe).`;
    if (b.cancels_at_period_end) return `Cancelled. Kiosks keep working until ${formatDate(b.covered_until)}, then they are switched off. Lockdown and fire keep working.`;
    const plan = b.plan === "year" ? "Yearly plan. " : b.plan === "month" ? "Monthly plan. " : "";
    return plan + (b.covered_until ? `Renews on ${formatDate(b.covered_until)}.` : "The subscription is active.");
  }
  if (b.state === "GRACE") return `Not paid. Kiosks stop working in ${b.days_left} day${b.days_left === 1 ? "" : "s"}, on ${formatDate(b.restricted_on)}. Lockdown and fire keep working.`;
  return `Kiosks have been off since ${formatDate(b.restricted_on)} because the subscription ${b.subscription_status === "canceled" ? "was cancelled" : "is not paid"}. Lockdown and fire still work.`;
}

/** Monthly or yearly, side by side. Says what a year saves, so that nobody has to work it out. */
export function PlanPicker({ prices, value, onChange }: { prices: Prices; value: Plan; onChange: (p: Plan) => void }) {
  const saved = prices.month_cents * 12 - prices.year_cents;
  const plans: { id: Plan; title: string; cents: number; per: string; note: string }[] = [
    { id: "month", title: "Monthly", cents: prices.month_cents, per: "per month", note: "Cancel at the end of any month" },
    { id: "year", title: "Yearly", cents: prices.year_cents, per: "per year", note: saved > 0 ? `Saves ${formatMoney(saved, prices.currency)} a year` : "One invoice a year" },
  ];
  return (
    <fieldset className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <legend className="sr-only">Plan</legend>
      {plans.map((p) => (
        <label key={p.id} className={`relative cursor-pointer rounded-xl border-2 p-4 focus-within:ring-2 focus-within:ring-brand-100 ${value === p.id ? "border-brand-600 bg-brand-50" : "border-slate-200 hover:border-slate-300"}`}>
          <input type="radio" name="plan" className="absolute right-4 top-4 h-4 w-4" checked={value === p.id} onChange={() => onChange(p.id)} />
          <span className="block text-sm font-semibold text-slate-700">{p.title}</span>
          <span className="mt-1 block text-2xl font-extrabold tabular-nums text-slate-900">{formatMoney(p.cents, prices.currency)}</span>
          <span className="block text-sm text-slate-500">{p.per}</span>
          <span className={`mt-2 block text-sm ${p.id === "year" ? "font-semibold text-emerald-700" : "text-slate-500"}`}>{p.note}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** The list price for a period paid by cheque or bank transfer: whole years at the yearly price, the rest by the month. */
export function listPrice(from: string, until: string, prices: Prices): number {
  const months = Math.max(1, Math.round((Date.parse(until) - Date.parse(from) + 86400000) / 86400000 / 30.44));
  return Math.floor(months / 12) * prices.year_cents + Math.min((months % 12) * prices.month_cents, prices.year_cents);
}

const PAYMENT: Record<PaymentStatus, [string, string]> = {
  PAID: ["Paid", "bg-emerald-100 text-emerald-800"],
  OPEN: ["Open", "bg-sky-100 text-sky-800"],
  FAILED: ["Failed", "bg-red-100 text-red-700"],
  PARTIALLY_REFUNDED: ["Partly refunded", "bg-amber-100 text-amber-900"],
  REFUNDED: ["Refunded", "bg-slate-200 text-slate-700"],
  VOID: ["Void", "bg-slate-200 text-slate-700"],
  UNCOLLECTIBLE: ["Written off", "bg-slate-200 text-slate-700"],
};
export const PAYMENT_STATUSES = Object.entries(PAYMENT).map(([value, [label]]) => ({ value, label }));

export const METHOD_LABEL: Record<string, string> = {
  STRIPE: "Card",
  CHEQUE: "Cheque",
  BANK_TRANSFER: "Bank transfer",
  CASH: "Cash",
  COMPLIMENTARY: "Complimentary",
  OTHER: "Other",
};

export function PaymentsTable({ items, showOrganization, showLocation = true, operator, onChanged }: { items: Payment[]; showOrganization?: boolean; showLocation?: boolean; operator?: boolean; onChanged?: () => void }) {
  const [voiding, setVoiding] = useState<Payment | null>(null);
  if (!items.length) return <Empty title="No payments here yet">Card payments appear by themselves as soon as Stripe confirms them.</Empty>;
  return (
    <div className="relative overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-100">
        <thead>
          <tr>
            <th className="th">Date</th>
            {showOrganization && <th className="th">Organization</th>}
            {showLocation && <th className="th">Location</th>}
            <th className="th text-right">Amount</th>
            <th className="th">Status</th>
            <th className="th">Method</th>
            <th className="th">Covers</th>
            <th className="th"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-50">
          {items.map((p) => {
            const links = [
              ...(p.invoice_url ? [{ label: "Open invoice", icon: <ExternalLink className="h-4 w-4" />, onSelect: () => window.open(p.invoice_url!, "_blank", "noopener") }] : []),
              ...(p.invoice_pdf_url ? [{ label: "Download PDF", icon: <FileText className="h-4 w-4" />, onSelect: () => window.open(p.invoice_pdf_url!, "_blank", "noopener") }] : []),
              ...(operator && p.source === "MANUAL" && p.status === "PAID" ? [{ label: "Void this payment", icon: <Ban className="h-4 w-4" />, danger: true, onSelect: () => setVoiding(p) }] : []),
            ];
            return (
              <tr key={p.id}>
                <td className="td whitespace-nowrap">{formatDate(p.paid_at ?? p.issued_at)}</td>
                {showOrganization && <td className="td">{p.organization_name ?? "—"}{!p.organization_id && p.organization_name && <span className="block text-xs text-slate-500">deleted</span>}</td>}
                {showLocation && <td className="td">{p.school_name ?? "—"}{!p.school_id && p.school_name && <span className="block text-xs text-slate-500">deleted</span>}</td>}
                <td className="td whitespace-nowrap text-right font-semibold tabular-nums">
                  {formatMoney(p.status === "OPEN" || p.status === "FAILED" ? p.amount_due_cents : p.amount_paid_cents, p.currency)}
                  {p.amount_refunded_cents > 0 && <span className="block text-xs font-normal text-slate-500">{formatMoney(p.amount_refunded_cents, p.currency)} refunded</span>}
                </td>
                <td className="td">
                  <span className={`badge whitespace-nowrap ${PAYMENT[p.status][1]}`}>{PAYMENT[p.status][0]}</span>
                  {p.next_attempt_at && <span className="block whitespace-nowrap text-xs text-slate-500">next try {formatDate(p.next_attempt_at)}</span>}
                </td>
                <td className="td">{METHOD_LABEL[p.method] ?? p.method}{p.reference && <span className="block text-xs text-slate-500">{p.reference}</span>}{p.note && <span className="block text-xs italic text-slate-500">{p.note}</span>}</td>
                <td className="td whitespace-nowrap text-xs">{p.period_start && p.period_end ? `${formatDate(p.period_start)} to ${formatLastDay(p.period_end)}` : "—"}</td>
                <td className="td text-right">{links.length > 0 && <Menu label="Payment actions" items={links} />}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {voiding && (
        <ConfirmModal
          title="Void this payment?"
          confirmLabel="Void payment"
          danger
          onClose={() => setVoiding(null)}
          onConfirm={async () => {
            await api(`/api/v1/payments/${voiding.id}/void`, { method: "POST" });
            onChanged?.();
          }}
        >
          <p>{formatMoney(voiding.amount_paid_cents, voiding.currency)} for {voiding.school_name}. Use this for a payment recorded by mistake or a returned cheque.</p>
          <p>The time it paid for is taken back, so the location may need to pay again within 7 days. The entry stays in the history as void.</p>
        </ConfirmModal>
      )}
    </div>
  );
}

/** Money received per month in one currency: one series, so the title names it and no legend is needed. */
export function MonthlyChart({ months, currency }: { months: { month: string; received: { currency: string; amount_cents: number }[] }[]; currency: string }) {
  const [table, setTable] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const rows = useMemo(
    () => months.map((m) => {
      const [y, mo] = m.month.split("-").map(Number);
      const d = new Date(y, mo - 1, 1);
      return {
        cents: m.received.find((r) => r.currency === currency)?.amount_cents ?? 0,
        short: d.toLocaleDateString(undefined, { month: "short" }),
        long: d.toLocaleDateString(undefined, { month: "long", year: "numeric" }),
      };
    }),
    [months, currency],
  );
  const peak = Math.max(...rows.map((r) => r.cents), 0);
  const step = niceStep(peak / 100 / 3);
  const top = Math.max(1, Math.ceil(peak / 100 / step)) * step;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const labelled = new Set([rows.length - 1, rows.findIndex((r) => r.cents === peak)]);
  return (
    <figure>
      <figcaption className="mb-3 flex items-baseline justify-between gap-3">
        <span className="text-sm font-semibold text-slate-800">Received per month, {currency.toUpperCase()} <span className="font-normal text-slate-500">(refunds taken off)</span></span>
        <button type="button" className="text-xs font-semibold text-brand-700 underline" onClick={() => setTable(!table)}>{table ? "Show chart" : "Show as table"}</button>
      </figcaption>
      {table ? (
        <table className="w-full max-w-sm text-sm">
          <thead><tr><th className="th">Month</th><th className="th text-right">Received</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.long}><td className="td">{r.long}</td><td className="td text-right tabular-nums">{formatMoney(r.cents, currency)}</td></tr>)}</tbody>
        </table>
      ) : (
        <div className="flex h-52">
          <div className="relative mb-6 mt-4 w-14 shrink-0" aria-hidden>
            {ticks.map((t) => <span key={t} className="absolute right-2 -translate-y-1/2 text-xs tabular-nums text-slate-500" style={{ bottom: `${(t / top) * 100}%`, transform: "translateY(50%)" }}>{t.toLocaleString()}</span>)}
          </div>
          <div className="relative mt-4 min-w-0 flex-1">
            <div className="absolute inset-x-0 bottom-6 top-0" aria-hidden>
              {ticks.map((t) => <span key={t} className={`absolute inset-x-0 border-t ${t === 0 ? "border-slate-300" : "border-slate-100"}`} style={{ bottom: `${(t / top) * 100}%` }} />)}
            </div>
            <div className="absolute inset-0 flex">
              {rows.map((r, i) => (
                <button
                  key={r.long}
                  type="button"
                  className="group relative flex min-w-0 flex-1 cursor-default flex-col items-center focus:outline-none"
                  onPointerEnter={() => setActive(i)}
                  onPointerLeave={() => setActive(null)}
                  onFocus={() => setActive(i)}
                  onBlur={() => setActive(null)}
                  aria-label={`${r.long}: ${formatMoney(r.cents, currency)}`}
                >
                  <span className="relative w-full flex-1">
                    <span className={`absolute bottom-0 left-1/2 w-6 max-w-[70%] -translate-x-1/2 rounded-t bg-brand-500 ${active === i ? "opacity-80" : ""} group-focus-visible:ring-2 group-focus-visible:ring-brand-900`} style={{ height: `${(r.cents / 100 / top) * 100}%` }} />
                    {active !== i && labelled.has(i) && r.cents > 0 && (
                      <span className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap text-xs font-semibold tabular-nums text-slate-700" style={{ bottom: `calc(${(r.cents / 100 / top) * 100}% + 3px)` }}>{(r.cents / 100).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                    )}
                    {active === i && (
                      <span className={`pointer-events-none absolute z-10 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-left shadow-md ${i > rows.length / 2 ? "right-0" : "left-0"}`} style={{ bottom: `min(calc(${(r.cents / 100 / top) * 100}% + 6px), calc(100% - 44px))` }}>
                        <span className="block text-sm font-bold tabular-nums text-slate-900">{formatMoney(r.cents, currency)}</span>
                        <span className="block text-xs text-slate-500">{r.long}</span>
                      </span>
                    )}
                  </span>
                  <span className={`h-6 pt-1.5 text-xs text-slate-500 ${i % 2 === rows.length % 2 ? "invisible sm:visible" : ""}`}>{r.short}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </figure>
  );
}

function niceStep(raw: number): number {
  const power = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
  return [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? power;
}

/** Cheque, bank transfer or a free period, for one or several locations of an organization. */
export function RecordPaymentModal({ organizationId, locationId, onClose, onSaved }: { organizationId?: string; locationId?: string; onClose: () => void; onSaved: () => void }) {
  const orgs = useLoad(() => api<Organization[]>("/api/v1/organizations"), []);
  const settings = useLoad(() => api<{ prices: Prices }>("/api/v1/payments/summary?months=1"), []);
  const [org, setOrg] = useState(organizationId ?? "");
  const locations = useLoad(() => (org ? api<Location[]>(`/api/v1/locations?organization_id=${org}`) : Promise.resolve([])), [org]);
  const [chosen, setChosen] = useState<string[] | null>(locationId ? [locationId] : null);
  const today = new Date();
  const [f, setF] = useState({
    method: "CHEQUE", amount: null as string | null, currency: "", reference: "", note: "", received_on: isoDay(today), covers_from: isoDay(today),
    covers_until: isoDay(new Date(today.getFullYear() + 1, today.getMonth(), today.getDate() - 1)),
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const free = f.method === "COMPLIMENTARY";
  const prices = settings.data?.prices;
  const currency = (f.currency || prices?.currency || "cad").toLowerCase();
  // Filled in from the price list until someone types another amount.
  const amount = f.amount ?? (prices && f.covers_from && f.covers_until >= f.covers_from ? (listPrice(f.covers_from, f.covers_until, prices) / 100).toFixed(2) : "");
  const ids = chosen ?? (locations.data ?? []).map((l) => l.id);
  const cents = free ? 0 : Math.round(Number(amount.replace(",", ".")) * 100);
  const valid = ids.length > 0 && (free || cents > 0);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/payments/manual", {
        method: "POST",
        json: { school_ids: ids, amount_cents: cents, currency, method: f.method, reference: f.reference || null, note: f.note || null, received_on: f.received_on, covers_from: f.covers_from, covers_until: f.covers_until },
      });
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title="Record a payment" wide>
      <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <p className="text-sm text-slate-600 sm:col-span-2">For money received outside Stripe. The locations count as paid until the last day below. Card payments are recorded automatically.</p>
        <Field label="Organization">
          <select className="input" required value={org} disabled={!!organizationId} onChange={(e) => { setOrg(e.target.value); setChosen(null); }}>
            <option value="">Choose…</option>
            {(orgs.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </Field>
        <Field label="How it was paid">
          <select className="input" value={f.method} onChange={set("method")}>
            {Object.entries(METHOD_LABEL).filter(([k]) => k !== "STRIPE").map(([k, v]) => <option key={k} value={k}>{k === "COMPLIMENTARY" ? "Complimentary (free period)" : v}</option>)}
          </select>
        </Field>
        <fieldset className="sm:col-span-2">
          <legend className="label">Locations it pays for</legend>
          {!org ? <p className="text-sm text-slate-500">Choose an organization first.</p> : !locations.data ? <p className="text-sm text-slate-500">Loading…</p> : locations.data.length === 0 ? <p className="text-sm text-slate-500">This organization has no locations yet.</p> : (
            <div className="grid grid-cols-1 max-h-44 gap-1 overflow-y-auto rounded-lg border border-slate-200 p-2 sm:grid-cols-2">
              {locations.data.map((l) => (
                <label key={l.id} className="flex items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-slate-50">
                  <input type="checkbox" className="h-4 w-4" checked={ids.includes(l.id)} onChange={(e) => setChosen(e.target.checked ? [...ids, l.id] : ids.filter((x) => x !== l.id))} />
                  <span className="min-w-0 flex-1 truncate">{l.name}</span>
                  <BillingBadge b={l.billing} />
                </label>
              ))}
            </div>
          )}
        </fieldset>
        {!free && (
          <>
            <Field label="Amount per location">
              <div className="flex gap-2">
                <input className="input" inputMode="decimal" required pattern="\d+([.,]\d{1,2})?" value={amount} onChange={set("amount")} />
                <select className="input w-24" aria-label="Currency" value={currency} onChange={set("currency")}><option value="cad">CAD</option><option value="usd">USD</option></select>
              </div>
              {f.amount === null && <span className="mt-1 block text-xs font-normal normal-case text-slate-500">The list price for this period. Change it if they paid something else.</span>}
            </Field>
            <Field label="Reference"><input className="input" maxLength={100} placeholder="Cheque or transfer number" value={f.reference} onChange={set("reference")} /></Field>
          </>
        )}
        <Field label="Received on"><input type="date" className="input" required value={f.received_on} onChange={set("received_on")} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Covers from"><input type="date" className="input" required value={f.covers_from} onChange={set("covers_from")} /></Field>
          <Field label="Last covered day"><input type="date" className="input" required min={f.covers_from} value={f.covers_until} onChange={set("covers_until")} /></Field>
        </div>
        <Field label="Private note" className="sm:col-span-2"><input className="input" maxLength={500} placeholder="Only you can see this" value={f.note} onChange={set("note")} /></Field>
        <div className="sm:col-span-2"><ErrorNote error={error ?? orgs.error ?? locations.error} /></div>
        <div className="flex flex-wrap items-center justify-between gap-3 sm:col-span-2">
          <span className="text-sm text-slate-600">{valid && !free && <>{ids.length} location{ids.length === 1 ? "" : "s"}, total <b>{formatMoney(cents * ids.length, currency)}</b></>}</span>
          <span className="flex gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!valid || busy}>Record payment</button></span>
        </div>
      </form>
    </Modal>
  );
}
