import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";
import { ErrorNote, Field, Logo, Spinner } from "../components/ui";
import { api, ApiError, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useLoad } from "../lib/useLoad";

export function PublicPage({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-navy-900 via-navy-800 to-brand-900 p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center text-white">
          <Logo className="h-16 w-16" />
          <h1 className="mt-3 text-2xl font-extrabold tracking-wide">EduSafe</h1>
          <p className="text-sm text-slate-300">by DE-TECH-TIVE TECHNOLOGIES Inc</p>
        </div>
        {children}
      </div>
    </div>
  );
}

/** Opened from a one-time link. The token follows the '#', so it is never sent in a web address or logged. */
export default function SetPasswordPage() {
  const token = new URLSearchParams(useLocation().hash.slice(1)).get("token") ?? "";
  const { logout } = useAuth();
  const who = useLoad(async () => {
    if (token.length < 20) throw new ApiError(410, "This link is incomplete. Copy the whole link, or ask for a new one.");
    return api<{ email: string; full_name: string }>("/api/v1/auth/set-password/check", { method: "POST", json: { token } });
  }, [token]);
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (pw !== again) return setError("The two passwords are not the same.");
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/auth/set-password", { method: "POST", json: { token, new_password: pw } });
      await logout(); // in case someone else was signed in on this computer
      setDone(true);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  return (
    <PublicPage>
      <div className="card p-6">
        {done ? (
          <div className="flex flex-col items-center gap-3 text-center">
            <CheckCircle2 className="h-12 w-12 text-emerald-500" />
            <p className="font-bold text-slate-900">Your password is set</p>
            <Link className="btn-primary w-full py-2.5" to="/login">Sign in</Link>
          </div>
        ) : who.error ? (
          <div className="space-y-4"><ErrorNote error={who.error} /><p className="text-sm text-slate-600">Ask the person who invited you for a new link: your principal, your organization's administrator, or EduSafe.</p></div>
        ) : !who.data ? <Spinner /> : (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm text-slate-600">Hello <b className="text-slate-900">{who.data.full_name}</b>. Choose a password for <b className="text-slate-900">{who.data.email}</b>.</p>
            <input type="email" className="hidden" autoComplete="username" readOnly value={who.data.email} />
            <Field label="New password" hint="At least 12 characters, with three of these: lowercase, uppercase, digit, symbol."><input className="input" type="password" autoFocus required minLength={12} autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
            <Field label="Same password again"><input className="input" type="password" required autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} /></Field>
            <ErrorNote error={error} />
            <button className="btn-primary w-full py-2.5" disabled={busy}>Set password</button>
          </form>
        )}
      </div>
    </PublicPage>
  );
}

/** Where a customer lands after paying through a link the operator sent. */
export function PaymentCompletePage() {
  return (
    <PublicPage>
      <div className="card flex flex-col items-center gap-3 p-6 text-center">
        <p className="text-lg font-bold text-slate-900">Thank you</p>
        <p className="text-sm text-slate-600">If you completed the payment, the subscription is active within a minute and Stripe has sent you a receipt. If you went back without paying, the link still works.</p>
        <Link className="btn-secondary w-full" to="/login">Open EduSafe</Link>
      </div>
    </PublicPage>
  );
}
