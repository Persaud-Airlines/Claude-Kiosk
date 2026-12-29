import type { Money } from "./api";

export function formatMoney(cents: number, currency: string): string {
  const code = currency.toUpperCase();
  const amount = new Intl.NumberFormat(undefined, { style: "currency", currency: code, currencyDisplay: "narrowSymbol" }).format(cents / 100);
  return `${amount} ${code}`; // "$" alone could be Canadian or American
}

export const formatMoneyList = (list: Money[]) => (list.length ? list.map((m) => formatMoney(m.amount_cents, m.currency)).join(" + ") : "—");

export function formatDate(iso: string | null | undefined, tz?: string): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", timeZone: tz }).format(new Date(iso));
}

/** Billing periods end at midnight after the last covered day. */
export const formatLastDay = (iso: string | null | undefined) => (iso ? formatDate(new Date(new Date(iso).getTime() - 1000).toISOString()) : "—");

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  const [n, unit] = s < 3600 ? [s / 60, "minute"] : s < 86400 ? [s / 3600, "hour"] : [s / 86400, "day"];
  return new Intl.RelativeTimeFormat(undefined, { numeric: "auto" }).format(-Math.floor(n as number), unit as Intl.RelativeTimeFormatUnit);
}

/** "Room 204", but "Gym" and "Portable 3" stand on their own. */
export const roomLabel = (n: string) => (/^\d/.test(n) ? `Room ${n}` : n);

export function formatUptime(seconds: number | null): string {
  if (seconds == null) return "—";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
}

/** yyyy-mm-dd in the browser's own calendar, for <input type="date">. */
export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export const ROLE_LABEL: Record<string, string> = {
  SUPERSUDO: "Platform operator",
  ORG_ADMIN: "Organization administrator",
  PRINCIPAL: "Principal",
  SCHOOL_ADMIN: "School administrator",
  TEACHER: "Teacher",
};
