// Typed API client. Access token lives in memory only (never localStorage); the refresh token is an
// httpOnly, SameSite=Strict cookie scoped to /api/v1/auth, so XSS cannot exfiltrate long-lived credentials.

export type Role = "SUPERSUDO" | "ORG_ADMIN" | "PRINCIPAL" | "SCHOOL_ADMIN" | "TEACHER";
export type EventType = "SIGN_OUT" | "SIGN_IN";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  school_id: string | null;
  organization_id: string | null;
  mfa_enabled: boolean;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface School {
  id: string;
  board_id: string | null;
  name: string;
  address: string | null;
  timezone: string;
  subscription_status: string;
  subscription_current_period_end: string | null;
  kiosk_destinations_json: string[];
  flag_threshold_count: number;
  flag_threshold_weekly_count: number;
  flag_duration_minutes: number;
  lockdown_active: boolean;
  lockdown_started_at: string | null;
  fire_active: boolean;
  fire_started_at: string | null;
  record_retention_days: number;
  allowed_email_domains: string[];
  subscription_lapsed_at: string | null;
  created_at: string;
  billing: BillingState | null;
}

export interface Money {
  currency: string;
  amount_cents: number;
}

export type Plan = "month" | "year";

/** What a school pays, by the month or by the year. */
export interface Prices {
  currency: string;
  month_cents: number;
  year_cents: number;
}

export interface BillingState {
  state: "ACTIVE" | "TRIAL" | "GRACE" | "RESTRICTED";
  paid_by: "stripe" | "manual" | null;
  subscription_status: string;
  covered_until: string | null;
  cancels_at_period_end: boolean;
  restricted_on: string | null;
  days_left: number;
  plan: Plan | null;
  monthly: Money;
}

export interface PasswordLink {
  url: string;
  expires_at: string;
}

export interface Organization {
  id: string;
  name: string;
  contact_name: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  notes: string | null;
  allowed_email_domains: string[];
  created_at: string;
  locations_total: number;
  locations_paid: number;
  locations_grace: number;
  locations_restricted: number;
  kiosks_total: number;
  kiosks_online: number;
  monthly: Money[];
  outstanding: Money[];
  last_payment_at: string | null;
}

export interface Location {
  id: string;
  name: string;
  address: string | null;
  timezone: string;
  organization_id: string | null;
  organization_name: string | null;
  emergency: "NONE" | "LOCKDOWN" | "FIRE";
  billing: BillingState;
  rooms_total: number;
  kiosks_total: number;
  kiosks_online: number;
  created_at: string;
}

export type CommandType = "RESTART" | "IDENTIFY" | "FACTORY_RESET";

export interface KioskCommand {
  id: string;
  kiosk_device_id: string;
  command: CommandType;
  status: "PENDING" | "DELIVERED" | "SUCCEEDED" | "FAILED" | "EXPIRED" | "CANCELLED";
  requested_by: string;
  created_at: string;
  expires_at: string;
  delivered_at: string | null;
  completed_at: string | null;
  result_message: string | null;
}

export interface LocationDetail extends Location {
  rooms: { id: string; room_number: string; room_name: string | null; kiosks: KioskDevice[] }[];
  unassigned_kiosks: KioskDevice[];
  recent_commands: KioskCommand[];
}

export type PaymentStatus = "OPEN" | "PAID" | "FAILED" | "PARTIALLY_REFUNDED" | "REFUNDED" | "VOID" | "UNCOLLECTIBLE";

export interface Payment {
  id: string;
  organization_id: string | null;
  organization_name: string | null;
  school_id: string | null;
  school_name: string | null;
  source: "STRIPE" | "MANUAL";
  status: PaymentStatus;
  method: string;
  currency: string;
  amount_due_cents: number;
  amount_paid_cents: number;
  amount_refunded_cents: number;
  reference: string | null;
  note: string | null;
  period_start: string | null;
  period_end: string | null;
  issued_at: string;
  paid_at: string | null;
  next_attempt_at: string | null;
  invoice_url: string | null;
  invoice_pdf_url: string | null;
}

export interface Classroom {
  id: string;
  school_id: string;
  room_number: string;
  room_name: string | null;
  assigned_teacher_id: string | null;
  out_count: number;
  kiosk_online: boolean | null;
}

export interface HallEvent {
  id: string;
  classroom_id: string;
  student_id: string;
  scanned_first_name: string;
  scanned_last_name: string;
  event_type: EventType;
  destination: string | null;
  entry_method: string;
  recorded_at_utc: string;
  occurred_at_utc: string;
  was_offline_queued: boolean;
  is_lockdown_cross_room: boolean;
  during_lockdown: boolean;
  notes: string | null;
  room_number: string | null;
  student_name: string | null;
}

export interface OutNow {
  event_id: string;
  student_id: string;
  first_name: string;
  last_name: string;
  destination: string | null;
  classroom_id: string;
  room_number: string | null;
  signed_out_at_utc: string;
  minutes_out: number;
  overdue: boolean;
  has_accommodation: boolean;
}

export interface Student {
  id: string;
  school_id: string;
  student_number: string | null;
  first_name: string;
  last_name: string;
  homeroom_classroom_id: string | null;
  grade: string | null;
  auto_registered: boolean;
  is_active: boolean;
  created_at: string;
  has_accommodation: boolean;
}

export interface LocateResult {
  student: Student;
  state: "IN_ROOM" | "OUT" | "NO_ACTIVITY";
  current_room_number: string | null;
  current_room_name: string | null;
  current_classroom_id: string | null;
  destination: string | null;
  last_event_type: EventType | null;
  last_event_at_utc: string | null;
  last_event_local: string | null;
  homeroom_number: string | null;
  is_cross_room: boolean;
  before_emergency: boolean;
  timeline: HallEvent[];
}

export interface Exemption {
  id: string;
  student_id: string;
  applies_to_destinations: string[];
  valid_from: string;
  valid_until: string | null;
  is_active: boolean;
  created_at: string;
  redacted: boolean;
  reason_category: string | null;
  reason_notes: string | null;
}

export interface Flag {
  id: string;
  student_id: string;
  student_name: string;
  flag_type: "EXCESSIVE_FREQUENCY" | "EXTENDED_DURATION" | "UNRETURNED_SESSION";
  trigger_details: string;
  is_suppressed_by_exemption: boolean;
  status: "OPEN" | "ACKNOWLEDGED" | "RESOLVED" | "SUPPRESSED_BY_EXEMPTION";
  reviewed_at: string | null;
  created_at: string;
}

export interface KioskDevice {
  id: string;
  device_uid: string;
  serial_number: string | null;
  name: string | null;
  organization_id: string | null;
  organization_name: string | null;
  school_id: string | null;
  school_name: string | null;
  classroom_id: string | null;
  room_number: string | null;
  room_name: string | null;
  pairing_status: "unpaired" | "paired" | "revoked";
  online: boolean;
  firmware_version: string | null;
  last_seen_at: string | null;
  ip_address: string | null;
  wifi_rssi: number | null;
  offline_queue_depth: number;
  camera_connected: boolean | null;
  uptime_seconds: number | null;
  reset_reason: string | null;
  capabilities: string[];
  paired_at: string | null;
  active_command: KioskCommand | null;
}

export interface AuditEntry {
  id: string;
  actor_user_id: string | null;
  actor_device_id: string | null;
  actor: string;
  action: string;
  target_resource: string | null;
  details: Record<string, unknown> | null;
  ip_address: string | null;
  created_at: string;
}

export interface TokenResponse {
  access_token: string | null;
  expires_in: number;
  mfa_required: boolean;
  mfa_token: string | null;
  user: User | null;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onAuthLost: (() => void) | null = null;

export function setAccessToken(t: string | null) {
  accessToken = t;
}
export function getAccessToken() {
  return accessToken;
}
export function setOnAuthLost(fn: () => void) {
  onAuthLost = fn;
}

export async function tryRefresh(): Promise<TokenResponse | null> {
  const r = await fetch("/api/v1/auth/refresh", { method: "POST", credentials: "same-origin" });
  // Only a clear "no" ends the session. While the server is restarting, stay signed in and try again later.
  if (r.status !== 401 && !r.ok) throw new ApiError(r.status, "refresh failed");
  if (!r.ok) return null;
  const body = (await r.json()) as TokenResponse;
  accessToken = body.access_token;
  return body;
}

function detailMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && d.length) {
      const first = d[0] as { msg?: string; loc?: unknown[] };
      const field = first.loc?.slice(1).join(" ").replace(/_/g, " ");
      return `${(first.msg ?? "Invalid input").replace(/^Value error, /, "")}${field ? ` (${field})` : ""}`;
    }
  }
  return fallback;
}

const UNREACHABLE = "The EduSafe server cannot be reached right now. Check your connection and try again.";

async function send(path: string, init: RequestInit & { json?: unknown }, retry: boolean): Promise<Response> {
  const headers = new Headers(init.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers, body, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (res.status === 401 && retry && !path.startsWith("/api/v1/auth/")) {
    refreshing ??= tryRefresh().then((r) => !!r).catch(() => false).finally(() => (refreshing = null));
    if (await refreshing) return send(path, init, false);
    onAuthLost?.();
  }
  return res;
}

async function readJson(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    // Not our server's answer: usually the tunnel's own error page while the server is restarting.
    throw new ApiError(res.status, UNREACHABLE);
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const res = await send(path, init, true);
  if (res.status === 204) return undefined as T;
  const data = await readJson(res);
  if (!res.ok) throw new ApiError(res.status, detailMessage(data, res.statusText || "Something went wrong"));
  return data as T;
}

/** Downloads a file that needs a signed-in session (a plain link could not send the access token). */
export async function download(path: string): Promise<void> {
  const res = await send(path, {}, true);
  if (!res.ok) throw new ApiError(res.status, detailMessage(await readJson(res), "The download failed"));
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong. Please try again.");

export const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};
