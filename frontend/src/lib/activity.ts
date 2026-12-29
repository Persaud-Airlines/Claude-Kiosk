import type { AuditEntry } from "./api";
import { METHOD_LABEL } from "../components/billing";
import { formatMoney } from "./format";

const TEXT: Record<string, string> = {
  LOGIN_SUCCESS: "Signed in",
  LOGIN_FAILED: "Failed sign-in",
  LOGIN_LOCKED: "Sign-in blocked after repeated failures",
  MFA_FAILED: "Wrong two-factor code",
  MFA_ENABLED: "Turned on two-factor",
  MFA_DISABLED: "Turned off two-factor",
  PASSWORD_CHANGED: "Changed password",
  PASSWORD_LINK_CREATED: "Created a password link",
  LOGOUT_ALL_SESSIONS: "Signed out everywhere",
  CREATE_USER: "Added an account",
  UPDATE_USER: "Changed an account",
  DELETE_USER: "Deleted an account",
  CREATE_ORGANIZATION: "Added an organization",
  UPDATE_ORGANIZATION: "Changed an organization",
  DELETE_ORGANIZATION: "Deleted an organization",
  CREATE_LOCATION: "Added a location",
  UPDATE_LOCATION: "Changed the location",
  DELETE_SCHOOL: "Deleted a location",
  RECORD_PAYMENT: "Recorded a payment",
  VOID_PAYMENT: "Voided a payment",
  SYNC_PAYMENTS: "Updated payments from Stripe",
  UPDATE_SUBSCRIPTION: "Subscription update",
  OPEN_BILLING_PORTAL: "Opened the billing page",
  PAIR_KIOSK: "Paired a kiosk",
  PAIR_KIOSK_FAILED: "Pairing failed",
  PAIR_TOKEN_DELIVERED: "Kiosk finished pairing",
  UPDATE_KIOSK: "Changed a kiosk",
  REVOKE_KIOSK: "Withdrew a kiosk's access",
  DELETE_KIOSK: "Removed a kiosk",
  KIOSK_COMMAND: "Sent a command to a kiosk",
  KIOSK_COMMAND_CANCELLED: "Cancelled a kiosk command",
  KIOSK_COMMAND_DONE: "Kiosk carried out a command",
  KIOSK_COMMAND_FAILED: "Kiosk could not carry out a command",
  KIOSK_RESTARTED: "Kiosk restarted",
  KIOSK_RECONNECTED: "Kiosk was offline",
  KIOSK_FACTORY_RESET: "Kiosk was reset on site",
  KIOSK_PIN_OK: "Kiosk menu opened with PIN",
  KIOSK_PIN_FAILED: "Wrong PIN on a kiosk",
  UPDATE_SCHOOL_SETTINGS: "Changed school settings",
  CREATE_CLASSROOM: "Added a classroom",
  UPDATE_CLASSROOM: "Changed a classroom",
  DELETE_CLASSROOM: "Deleted a classroom",
  LOCKDOWN_START: "Started a lockdown",
  LOCKDOWN_END: "Ended the lockdown",
  FIRE_START: "Started a fire emergency",
  FIRE_END: "Ended the fire emergency",
  LOCKDOWN_SEARCH: "Searched for a student",
  LOCKDOWN_ROLL_CALL_VIEW: "Viewed the roll-call",
  CREATE_STUDENT: "Added a student",
  UPDATE_STUDENT: "Changed a student",
  IMPORT_ROSTER: "Imported students",
  EXPORT_STUDENT_HISTORY: "Exported a student's history",
  STAFF_EVENT: "Signed a student in or out",
  VIEW_STUDENT_EXEMPTION: "Viewed accommodation details",
  CREATE_EXEMPTION: "Added an accommodation",
  UPDATE_EXEMPTION: "Changed an accommodation",
  REVIEW_FLAG: "Reviewed a flag",
};

export const ACTION_OPTIONS = Object.entries(TEXT).sort((a, b) => a[1].localeCompare(b[1]));
export const actionText = (action: string) => TEXT[action] ?? action.toLowerCase().replace(/_/g, " ");

const COMMANDS: Record<string, string> = { RESTART: "restart", IDENTIFY: "show on screen", FACTORY_RESET: "factory reset" };

/** The part of an entry worth reading, in words. */
export function detailText(e: AuditEntry): string {
  const d = (e.details ?? {}) as Record<string, unknown>;
  const out: string[] = [];
  const add = (v: unknown, prefix = "") => v !== undefined && v !== null && v !== "" && out.push(`${prefix}${v}`);
  if (e.action === "RECORD_PAYMENT" || e.action === "VOID_PAYMENT") {
    add(Array.isArray(d.locations) ? d.locations.join(", ") : d.location);
    const cents = (d.amount_cents_each ?? d.amount_cents) as number | undefined;
    if (cents !== undefined && d.currency) out.push(`${formatMoney(cents, String(d.currency))}${Array.isArray(d.locations) && d.locations.length > 1 ? " each" : ""}`);
    if (d.method) out.push(METHOD_LABEL[String(d.method)] ?? String(d.method));
    return out.join(" · ");
  }
  add(d.command && (COMMANDS[String(d.command)] ?? d.command));
  add(d.kiosk ?? d.name ?? d.school_name ?? d.room_number);
  add(d.organization, "in ");
  add(d.room, "room ");
  add(d.reason && String(d.reason).replace(/_/g, " "));
  if (typeof d.offline_minutes === "number" && d.offline_minutes > 0) out.push(`for ${d.offline_minutes} min`);
  add(d.message);
  if (Array.isArray(d.locations) && d.locations.length) out.push(`with ${d.locations.join(", ")}`);
  if (typeof d.role === "string") out.push(d.role.toLowerCase().replace("_", " "));
  if (Array.isArray(d.fields) && d.fields.length) out.push(d.fields.map((f) => String(f).replace(/_/g, " ")).join(", "));
  for (const [key, label] of [["events", "sign-ins erased"], ["events_deleted", "sign-ins erased"], ["students", "students erased"], ["kiosks", "kiosks"], ["rows", "rows"], ["created", "added"], ["updated", "updated"]] as const)
    if (typeof d[key] === "number" && d[key]) out.push(`${d[key]} ${label}`);
  return out.join(" · ");
}
