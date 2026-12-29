import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setAccessToken, setOnAuthLost, tryRefresh, type School, type TokenResponse, type User } from "./api";

interface AuthState {
  user: User | null;
  loading: boolean;
  unreachable: boolean;
  school: School | null;
  schoolId: string | null;
  reloadSchool: () => Promise<void>;
  login: (email: string, password: string) => Promise<TokenResponse>;
  verifyMfa: (mfaToken: string | null, code: string) => Promise<void>;
  logout: () => Promise<void>;
  updateUser: (changes: Partial<User>) => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [unreachable, setUnreachable] = useState(false);
  const [school, setSchool] = useState<School | null>(null);

  // Only school staff have a school. The platform operator and organizations never load school records.
  const schoolId = user?.school_id ?? null;

  const reloadSchool = useCallback(async () => {
    if (!schoolId) {
      setSchool(null);
      return;
    }
    try {
      setSchool(await api<School>("/api/v1/schools/current"));
    } catch {
      /* keep what we have; the next reload corrects it */
    }
  }, [schoolId]);

  useEffect(() => {
    let stop = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    setOnAuthLost(() => {
      setAccessToken(null);
      setUser(null);
    });
    const start = async () => {
      try {
        const r = await tryRefresh();
        if (stop) return;
        setUser(r?.user ?? null);
        setUnreachable(false);
        setLoading(false);
      } catch {
        if (stop) return;
        setUnreachable(true); // server restarting or no internet: wait here instead of showing a sign-in form
        retry = setTimeout(start, 4000);
      }
    };
    void start();
    // Proactive refresh so long lockdown sessions never silently expire
    const t = setInterval(() => {
      tryRefresh()
        .then((r) => r?.user && setUser(r.user))
        .catch(() => undefined);
    }, 20 * 60 * 1000);
    return () => {
      stop = true;
      clearTimeout(retry);
      clearInterval(t);
    };
  }, []);

  useEffect(() => {
    void reloadSchool();
  }, [reloadSchool]);

  const login = useCallback(async (email: string, password: string) => {
    const r = await api<TokenResponse>("/api/v1/auth/login", { method: "POST", json: { email, password } });
    if (r.access_token && r.user) {
      setAccessToken(r.access_token);
      setUser(r.user);
    }
    return r;
  }, []);

  const verifyMfa = useCallback(async (mfaToken: string | null, code: string) => {
    // With Google sign-in the pending second factor is held in a secure cookie, so no token is sent.
    const json = mfaToken ? { mfa_token: mfaToken, code } : { code };
    const r = await api<TokenResponse>("/api/v1/auth/mfa/verify", { method: "POST", json });
    setAccessToken(r.access_token);
    setUser(r.user);
  }, []);

  const logout = useCallback(async () => {
    await api("/api/v1/auth/logout", { method: "POST" }).catch(() => undefined);
    setAccessToken(null);
    setUser(null);
    setSchool(null);
  }, []);

  const updateUser = useCallback((changes: Partial<User>) => setUser((u) => (u ? { ...u, ...changes } : u)), []);

  const value = useMemo(
    () => ({ user, loading, unreachable, school, schoolId, reloadSchool, login, verifyMfa, logout, updateUser }),
    [user, loading, unreachable, school, schoolId, reloadSchool, login, verifyMfa, logout, updateUser],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}

/** Runs a school: principal or school administrator. */
export const isAdminRole = (u: User | null) => u?.role === "PRINCIPAL" || u?.role === "SCHOOL_ADMIN";

export const homePath = (u: User | null) => (u?.role === "SUPERSUDO" ? "/admin" : u?.role === "ORG_ADMIN" ? "/org" : "/");

/** Where a location's page lives for this user; the principal's own location is the Kiosks page. */
export const locationPath = (u: User | null, id: string) =>
  u?.role === "SUPERSUDO" ? `/admin/locations/${id}` : u?.role === "ORG_ADMIN" ? `/org/locations/${id}` : "/kiosks";
