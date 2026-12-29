import { useState, type FormEvent } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  AlertTriangle, BarChart3, Building2, CreditCard, DoorOpen, Flag, HandCoins, History, LayoutDashboard, LogOut, Menu, School as SchoolIcon,
  ScrollText, Search, Settings, ShieldAlert, Tablet, UserCog, Users, X, type LucideIcon,
} from "lucide-react";
import { useAuth, isAdminRole } from "../lib/auth";
import { ROLE_LABEL } from "../lib/format";
import { billingSentence } from "./billing";
import { Logo } from "./ui";

interface NavItem { to: string; label: string; icon: LucideIcon; end?: boolean; alarm?: boolean }

const OPERATOR_NAV: NavItem[] = [
  { to: "/admin", label: "Overview", icon: BarChart3, end: true },
  { to: "/admin/organizations", label: "Organizations", icon: Building2 },
  { to: "/admin/payments", label: "Payments", icon: HandCoins },
  { to: "/admin/kiosks", label: "Kiosks", icon: Tablet },
  { to: "/admin/activity", label: "Activity", icon: History },
];
const ORG_NAV: NavItem[] = [
  { to: "/org", label: "Locations", icon: SchoolIcon, end: true },
  { to: "/org/kiosks", label: "Kiosks", icon: Tablet },
  { to: "/org/billing", label: "Payments", icon: HandCoins },
  { to: "/org/people", label: "Administrators", icon: UserCog },
];
const STAFF_NAV: NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/lockdown", label: "Emergency", icon: ShieldAlert, alarm: true },
  { to: "/classrooms", label: "Classrooms", icon: DoorOpen },
  { to: "/students", label: "Students", icon: Users },
  { to: "/flags", label: "Flags", icon: Flag },
];
const ADMIN_NAV: NavItem[] = [
  { to: "/kiosks", label: "Kiosks", icon: Tablet },
  { to: "/users", label: "Staff", icon: UserCog },
  { to: "/settings", label: "School settings", icon: Settings },
  { to: "/billing", label: "Billing", icon: CreditCard },
  { to: "/audit", label: "Audit log", icon: ScrollText },
];

export default function Layout() {
  const { user, school, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const nav = useNavigate();
  const loc = useLocation();
  const staff = !!user?.school_id;
  const links = user?.role === "SUPERSUDO" ? OPERATOR_NAV : user?.role === "ORG_ADMIN" ? ORG_NAV : [...STAFF_NAV, ...(isAdminRole(user) ? ADMIN_NAV : [])];
  // A location page belongs to "Organizations" for the operator and to "Locations" for an organization.
  const inLocation = /^\/(admin|org)\/locations\//.test(loc.pathname);

  const search = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim().length >= 2) nav(`/lockdown?q=${encodeURIComponent(q.trim())}`);
  };
  const emergency = school?.lockdown_active ? "LOCKDOWN" : school?.fire_active ? "FIRE" : null;
  const unpaid = isAdminRole(user) && school?.billing && (school.billing.state === "GRACE" || school.billing.state === "RESTRICTED");

  return (
    <div className="flex min-h-screen">
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-64 transform flex-col bg-navy-900 text-slate-200 transition lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"}`}>
        <div className="flex items-center gap-3 px-5 py-5">
          <Logo />
          <div className="leading-tight">
            <div className="text-base font-extrabold tracking-wide text-white">EduSafe</div>
            <div className="text-xs text-slate-400">by DE-TECH-TIVE</div>
          </div>
          <button className="ml-auto lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu"><X className="h-5 w-5" /></button>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto px-3">
          {links.map((l) => (
            <NavLink
              key={l.to}
              to={l.to}
              end={l.end}
              onClick={() => setOpen(false)}
              className={({ isActive }) => {
                const on = isActive || (inLocation && (l.to === "/admin/organizations" || l.to === "/org"));
                return `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium ${on ? "bg-white/10 text-white" : l.alarm ? "text-red-300 hover:bg-white/5" : "text-slate-300 hover:bg-white/5 hover:text-white"}`;
              }}
            >
              <l.icon className="h-4 w-4" /> {l.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-white/10 p-4 text-xs">
          <NavLink to="/account" onClick={() => setOpen(false)} className="block truncate text-sm font-semibold text-white hover:underline">{user?.full_name}</NavLink>
          <div className="truncate text-slate-400">{user && ROLE_LABEL[user.role]}</div>
          <button className="mt-3 flex items-center gap-2 text-slate-300 hover:text-white" onClick={logout}><LogOut className="h-4 w-4" /> Sign out</button>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setOpen(false)} />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className={`sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur ${staff || emergency ? "" : "lg:hidden"}`}>
          {emergency && (
            <NavLink to="/lockdown" className="flex items-center justify-center gap-2 bg-red-600 px-4 py-2 text-sm font-bold text-white">
              <AlertTriangle className="h-4 w-4 animate-pulse" /> {emergency === "FIRE" ? "FIRE EMERGENCY" : "LOCKDOWN"} ACTIVE. Open the roll-call
            </NavLink>
          )}
          {unpaid && <NavLink to="/billing" className="block bg-amber-100 px-4 py-1.5 text-center text-xs font-semibold text-amber-900">{billingSentence(school!.billing!)} Open billing</NavLink>}
          <div className="flex items-center gap-3 px-4 py-3 sm:px-6">
            <button className="lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu className="h-6 w-6 text-slate-700" /></button>
            {staff ? (
              <>
                <div className="hidden min-w-0 sm:block">
                  <div className="truncate text-sm font-bold text-slate-900">{school?.name}</div>
                  <div className="text-xs text-slate-500">{school?.timezone}</div>
                </div>
                <form onSubmit={search} role="search" className="ml-auto flex w-full max-w-md items-center gap-2 rounded-lg border-2 border-red-200 bg-red-50 px-3 py-1.5 focus-within:border-red-500">
                  <Search className="h-4 w-4 shrink-0 text-red-600" />
                  <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Where is this student right now?" className="w-full bg-transparent text-sm text-slate-900 placeholder:text-red-700/70 focus:outline-none" aria-label="Find a student now" />
                </form>
              </>
            ) : <span className="font-bold text-slate-900">EduSafe</span>}
          </div>
        </header>
        {user && !user.mfa_enabled && user.role !== "TEACHER" && loc.pathname !== "/account" && (
          <div className="border-b border-sky-200 bg-sky-50 px-4 py-2 text-center text-sm text-sky-900">Protect this account: a stolen password alone should not be enough. <NavLink to="/account" className="font-semibold underline">Turn on two-factor sign-in</NavLink></div>
        )}
        <main className="mx-auto w-full max-w-screen-2xl flex-1 px-4 py-6 sm:px-6"><Outlet /></main>
      </div>
    </div>
  );
}
