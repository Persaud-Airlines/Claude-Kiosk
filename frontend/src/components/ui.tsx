import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, ChevronRight, Copy, Loader2, MoreVertical, ShieldCheck, X } from "lucide-react";
import { Link } from "react-router-dom";
import { errorText } from "../lib/api";

export function Logo({ className = "h-9 w-9" }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden>
      <path d="M32 4 8 13v17c0 15 10 26 24 30 14-4 24-15 24-30V13L32 4z" fill="#14213d" stroke="#38bdf8" strokeWidth="2" />
      <circle cx="29" cy="29" r="10" fill="none" stroke="#38bdf8" strokeWidth="4" />
      <path d="m36 36 9 9" stroke="#38bdf8" strokeWidth="5" strokeLinecap="round" />
    </svg>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-slate-500">
      <Loader2 className="h-4 w-4 animate-spin" /> {label ?? "Loading…"}
    </div>
  );
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-10 text-center text-slate-500">
      {icon}
      <p className="font-semibold text-slate-700">{title}</p>
      {children && <div className="text-sm">{children}</div>}
    </div>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>;
}

/** Spinner while loading, message with a retry when loading failed, nothing once there is data. */
export function LoadState({ data, error, onRetry }: { data: unknown; error: string | null; onRetry: () => void }) {
  if (data && !error) return null;
  if (!error) return <Spinner />;
  return (
    <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      <span>{data ? `Showing earlier information. ${error}` : error}</span>
      <button className="font-semibold underline" onClick={onRetry}>Try again</button>
    </div>
  );
}

export function Breadcrumbs({ items }: { items: { label: string; to?: string }[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-3 flex flex-wrap items-center gap-1 text-sm text-slate-500">
      {items.map((c, i) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && <ChevronRight className="h-3.5 w-3.5 text-slate-300" />}
          {c.to ? <Link to={c.to} className="hover:text-slate-800 hover:underline">{c.label}</Link> : <span className="font-medium text-slate-700">{c.label}</span>}
        </span>
      ))}
    </nav>
  );
}

/** Asks before doing something, does it, and shows why when it did not work. */
export function ConfirmModal({ title, children, confirmLabel, danger, onClose, onConfirm }: {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  onClose: () => void;
  onConfirm: () => Promise<unknown>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title={title}>
      <div className="space-y-4">
        <div className="space-y-2 text-sm text-slate-600">{children}</div>
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" autoFocus className={danger ? "btn-danger" : "btn-primary"} disabled={busy} onClick={go}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />} {confirmLabel}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export interface MenuItem {
  label: string;
  icon?: ReactNode;
  onSelect: () => void;
  danger?: boolean;
  disabled?: string; // the reason, shown under the label
}

/** "..." button with a list of actions. Works with mouse, touch and keyboard. */
export function Menu({ label, items }: { label: string; items: MenuItem[] }) {
  const [at, setAt] = useState<{ top: number; right: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const open = () => {
    const r = button.current!.getBoundingClientRect();
    const height = items.length * 44 + 16;
    // Opens upwards near the bottom of the window. Fixed position, so scrolling tables cannot cut it off.
    setAt({ top: r.bottom + height > window.innerHeight ? Math.max(8, r.top - height) : r.bottom + 4, right: window.innerWidth - r.right });
  };
  useEffect(() => {
    if (!at) return;
    list.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
    const openedAt = button.current!.getBoundingClientRect().top;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent && e.key !== "Escape") return;
      // Only when the page really moved under the menu, not for a scroll that was still settling when it opened.
      if (e.type === "scroll" && Math.abs((button.current?.getBoundingClientRect().top ?? -99) - openedAt) < 8) return;
      if (e instanceof MouseEvent && list.current?.contains(e.target as Node)) return;
      setAt(null);
      if (e instanceof KeyboardEvent) button.current?.focus();
    };
    window.addEventListener("keydown", close);
    window.addEventListener("mousedown", close);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("keydown", close);
      window.removeEventListener("mousedown", close);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [at]);
  return (
    <>
      <button ref={button} type="button" className="btn-ghost p-2" aria-label={label} aria-haspopup="menu" aria-expanded={!!at} onClick={() => (at ? setAt(null) : open())}>
        <MoreVertical className="h-4 w-4" />
      </button>
      {at && (
        <div ref={list} role="menu" aria-label={label} style={at} className="fixed z-40 w-64 rounded-xl border border-slate-200 bg-white p-1.5 text-left shadow-lg">
          {items.map((m) => (
            <button
              key={m.label}
              type="button"
              role="menuitem"
              disabled={!!m.disabled}
              onClick={() => {
                setAt(null);
                m.onSelect();
              }}
              className={`flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left text-sm font-medium focus:bg-slate-100 focus:outline-none enabled:hover:bg-slate-100 disabled:cursor-not-allowed ${m.danger ? "text-red-600" : "text-slate-700"} ${m.disabled ? "opacity-60" : ""}`}
            >
              <span className="mt-0.5 shrink-0">{m.icon}</span>
              <span>
                {m.label}
                {m.disabled && <span className="block text-xs font-normal text-slate-500">{m.disabled}</span>}
              </span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn-primary shrink-0"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 2500);
        } catch {
          window.prompt("Copy this:", text); // clipboard access needs HTTPS; this always works
        }
      }}
    >
      {done ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {done ? "Copied" : label}
    </button>
  );
}

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={`block ${className ?? ""}`}>
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export function Stat({ label, value, tone = "slate", icon }: { label: string; value: ReactNode; tone?: "slate" | "amber" | "red" | "green" | "blue"; icon?: ReactNode }) {
  const tones = {
    slate: "text-slate-900",
    amber: "text-amber-600",
    red: "text-red-600",
    green: "text-emerald-600",
    blue: "text-brand-600",
  };
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500">
        {label}
        {icon}
      </div>
      <div className={`mt-2 text-3xl font-bold tabular-nums ${tones[tone]}`}>{value}</div>
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div onMouseDown={(e) => e.stopPropagation()} aria-label={title} className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/50 p-4 sm:items-center" role="dialog" aria-modal>
      <div className={`card w-full ${wide ? "max-w-2xl" : "max-w-md"} p-0`}>
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h2 className="text-base font-bold text-slate-900">{title}</h2>
          <button className="btn-ghost p-1" onClick={onClose} aria-label="Close">
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function AccommodationBadge() {
  return (
    <span className="badge bg-emerald-50 text-emerald-700" title="An approved accommodation is on file">
      <ShieldCheck className="h-3.5 w-3.5" /> Approved Accommodation on File
    </span>
  );
}

export function EventBadge({ type }: { type: "SIGN_OUT" | "SIGN_IN" }) {
  return type === "SIGN_OUT" ? (
    <span className="badge bg-orange-100 text-orange-700">SIGNED OUT</span>
  ) : (
    <span className="badge bg-teal-100 text-teal-700">SIGNED IN</span>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
