import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { KeyRound, Loader2 } from "lucide-react";
import { ErrorNote } from "../components/ui";
import { api, ApiError, errorText } from "../lib/api";
import { homePath, useAuth } from "../lib/auth";
import { PublicPage } from "./SetPasswordPage";

const GOOGLE_ERRORS: Record<string, string> = {
  google_cancelled: "Google sign-in was cancelled.",
  google_account_not_registered: "This Google account is not set up for a school yet. Ask your principal to add you.",
  google_domain_not_allowed: "Google sign-in is not enabled for this email address. Ask your administrator.",
  google_email_not_verified: "Your Google email address is not verified.",
  google_session_expired: "The sign-in took too long. Please try again.",
  google_state_mismatch: "The sign-in could not be verified. Please try again.",
  google_account_mismatch: "This account is linked to a different Google account.",
  use_password_login: "Platform administrators sign in with a password.",
  account_disabled: "This account is disabled.",
  google_not_configured: "Google sign-in is not available. Use your email and password.",
};

export default function LoginPage() {
  const { user, login, verifyMfa } = useAuth();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [google, setGoogle] = useState(false);
  const [forgot, setForgot] = useState(false);
  useEffect(() => {
    api<{ google: boolean }>("/api/v1/auth/providers").then((p) => setGoogle(p.google)).catch(() => undefined);
  }, []);

  const next = params.get("next");
  const googleMfa = params.get("mfa") === "1";
  const inMfa = !!mfaToken || googleMfa;
  const urlError = params.get("error");
  const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
  if (user) return <Navigate to={safeNext === "/" ? homePath(user) : safeNext} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (inMfa) await verifyMfa(mfaToken, code);
      else {
        const r = await login(email, password);
        if (r.mfa_required && r.mfa_token) setMfaToken(r.mfa_token);
      }
    } catch (err) {
      setError(errorText(err));
      if (err instanceof ApiError && mfaToken && err.message.includes("expired")) setMfaToken(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <PublicPage>
        <form onSubmit={submit} className="card space-y-4 p-6">
          {!inMfa ? (
            <>
              <div>
                <label className="label" htmlFor="email">Email</label>
                <input id="email" className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div>
                <label className="label" htmlFor="pw">Password</label>
                <input id="pw" className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
            </>
          ) : (
            <div>
              <div className="mb-3 flex items-center gap-2 text-sm text-slate-600">
                <KeyRound className="h-4 w-4" /> Enter the 6-digit code from your authenticator app.
              </div>
              <input className="input text-center text-2xl tracking-[0.5em]" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
            </div>
          )}
          <ErrorNote error={error ?? (urlError ? GOOGLE_ERRORS[urlError] ?? "Sign-in failed. Please try again." : null)} />
          <button className="btn-primary w-full py-2.5" disabled={busy}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />} {inMfa ? "Verify" : "Sign in"}
          </button>
        </form>
        {google && !inMfa && (
          <a href="/api/v1/auth/google/start?next=/app/" className="btn-secondary mt-3 w-full py-2.5">Sign in with Google</a>
        )}
        {!inMfa && (
          <div className="mt-4 text-center text-sm text-slate-300">
            <button type="button" className="underline" aria-expanded={forgot} onClick={() => setForgot(!forgot)}>Forgot your password?</button>
            {forgot && <p className="mt-2 rounded-lg bg-white/10 px-3 py-2 text-left">Ask for a new password link. Teachers get it from the principal, principals from their organization, and organizations from EduSafe.</p>}
          </div>
        )}
        <p className="mt-4 text-center text-xs text-slate-400">Authorized staff only. All access is logged.</p>
    </PublicPage>
  );
}
