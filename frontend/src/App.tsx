import { Component, type ErrorInfo, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import Layout from "./components/Layout";
import { Spinner } from "./components/ui";
import type { Role } from "./lib/api";
import { homePath, useAuth } from "./lib/auth";
import AccountPage from "./pages/AccountPage";
import AuditPage from "./pages/AuditPage";
import BillingPage from "./pages/BillingPage";
import ClassroomPage from "./pages/ClassroomPage";
import ClassroomsPage from "./pages/ClassroomsPage";
import DashboardPage from "./pages/DashboardPage";
import FlagsPage from "./pages/FlagsPage";
import FleetPage from "./pages/FleetPage";
import KiosksPage from "./pages/KiosksPage";
import LocationPage from "./pages/LocationPage";
import LockdownPage from "./pages/LockdownPage";
import LoginPage from "./pages/LoginPage";
import PairPage from "./pages/PairPage";
import PaymentsPage from "./pages/PaymentsPage";
import SetPasswordPage, { PaymentCompletePage } from "./pages/SetPasswordPage";
import SettingsPage from "./pages/SettingsPage";
import StudentPage from "./pages/StudentPage";
import StudentsPage from "./pages/StudentsPage";
import UsersPage from "./pages/UsersPage";
import ActivityPage from "./pages/admin/ActivityPage";
import OrganizationPage from "./pages/admin/OrganizationPage";
import OrganizationsPage from "./pages/admin/OrganizationsPage";
import OverviewPage from "./pages/admin/OverviewPage";
import OrgHomePage from "./pages/org/OrgHomePage";
import OrgPeoplePage from "./pages/org/OrgPeoplePage";

/** A bug on one page must not take the whole portal down with a blank screen. */
class PageErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Page failed", error, info.componentStack);
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="card mx-auto mt-10 max-w-md p-6 text-center">
        <p className="font-bold text-slate-900">This page could not be shown</p>
        <p className="mt-2 text-sm text-slate-600">The rest of EduSafe still works. Reload to try again; if it keeps happening, tell EduSafe what you were doing.</p>
        <button className="btn-primary mt-4" onClick={() => window.location.reload()}>Reload</button>
      </div>
    );
  }
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading, unreachable } = useAuth();
  const loc = useLocation();
  if (loading) return <Spinner label={unreachable ? "The EduSafe server cannot be reached. Trying again…" : "Checking session…"} />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  return <>{children}</>;
}

/** Pages exist only for the roles listed. The server enforces the same rules; this keeps people out of dead ends. */
function Only({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const { user } = useAuth();
  const loc = useLocation();
  if (!user || !roles.includes(user.role)) return <Navigate to={homePath(user)} replace />;
  return <PageErrorBoundary key={loc.pathname}>{children}</PageErrorBoundary>;
}

const ADMINS: Role[] = ["PRINCIPAL", "SCHOOL_ADMIN"];
const STAFF: Role[] = [...ADMINS, "TEACHER"];
const OPERATOR: Role[] = ["SUPERSUDO"];
const ORG: Role[] = ["ORG_ADMIN"];

export default function App() {
  const page = (roles: Role[], el: ReactNode) => <Only roles={roles}>{el}</Only>;
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/set-password" element={<SetPasswordPage />} />
      <Route path="/payment-complete" element={<PaymentCompletePage />} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        {/* A school's own staff */}
        <Route index element={page(STAFF, <DashboardPage />)} />
        <Route path="lockdown" element={page(STAFF, <LockdownPage />)} />
        <Route path="classrooms" element={page(STAFF, <ClassroomsPage />)} />
        <Route path="classrooms/:id" element={page(STAFF, <ClassroomPage />)} />
        <Route path="students" element={page(STAFF, <StudentsPage />)} />
        <Route path="students/:id" element={page(STAFF, <StudentPage />)} />
        <Route path="flags" element={page(STAFF, <FlagsPage />)} />
        <Route path="kiosks" element={page(ADMINS, <KiosksPage />)} />
        <Route path="users" element={page(ADMINS, <UsersPage />)} />
        <Route path="settings" element={page(ADMINS, <SettingsPage />)} />
        <Route path="billing" element={page(ADMINS, <BillingPage />)} />
        <Route path="audit" element={page(ADMINS, <AuditPage />)} />
        {/* An organization: its locations, kiosks and billing */}
        <Route path="org" element={page(ORG, <OrgHomePage />)} />
        <Route path="org/locations/:id" element={page(ORG, <LocationPage />)} />
        <Route path="org/kiosks" element={page(ORG, <FleetPage />)} />
        <Route path="org/billing" element={page(ORG, <PaymentsPage />)} />
        <Route path="org/people" element={page(ORG, <OrgPeoplePage />)} />
        {/* The platform operator */}
        <Route path="admin" element={page(OPERATOR, <OverviewPage />)} />
        <Route path="admin/organizations" element={page(OPERATOR, <OrganizationsPage />)} />
        <Route path="admin/organizations/:id" element={page(OPERATOR, <OrganizationPage />)} />
        <Route path="admin/locations/:id" element={page(OPERATOR, <LocationPage />)} />
        <Route path="admin/payments" element={page(OPERATOR, <PaymentsPage />)} />
        <Route path="admin/kiosks" element={page(OPERATOR, <FleetPage />)} />
        <Route path="admin/activity" element={page(OPERATOR, <ActivityPage />)} />
        {/* Everyone who can manage kiosks: the QR code on a new kiosk opens this */}
        <Route path="pair" element={page([...ADMINS, ...ORG, ...OPERATOR], <PairPage />)} />
        <Route path="account" element={page([...STAFF, ...ORG, ...OPERATOR], <AccountPage />)} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
