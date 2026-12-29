import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, ChevronRight, Plus, RotateCw, Search } from "lucide-react";
import { api, errorText, type Location, type LocationDetail, type PasswordLink } from "../lib/api";
import { useAuth, locationPath } from "../lib/auth";
import { formatMoney, roomLabel } from "../lib/format";
import { useLoad } from "../lib/useLoad";
import { PairForm } from "../pages/PairPage";
import { BillingBadge } from "./billing";
import { CommandHistory, KioskRow } from "./kiosks";
import { ConfirmModal, Empty, ErrorNote, Field, Modal } from "./ui";

export function LocationsTable({ items, showOrganization, empty }: { items: Location[]; showOrganization?: boolean; empty?: ReactNode }) {
  const { user } = useAuth();
  const nav = useNavigate();
  if (!items.length) return <>{empty ?? <Empty title="No locations yet" />}</>;
  return (
    <div className="relative overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-100">
        <thead><tr><th className="th">Location</th>{showOrganization && <th className="th">Organization</th>}<th className="th">Billing</th><th className="th">Kiosks online</th><th className="th">Rooms</th><th className="th text-right">Per month</th><th className="th" /></tr></thead>
        <tbody className="divide-y divide-slate-50">
          {items.map((l) => (
            <tr key={l.id} className="cursor-pointer hover:bg-slate-50" onClick={() => nav(locationPath(user, l.id))}>
              <td className="td">
                <a href={`/app${locationPath(user, l.id)}`} className="font-semibold text-slate-900 hover:underline" onClick={(e) => { if (!e.ctrlKey && !e.metaKey) e.preventDefault(); else e.stopPropagation(); }}>{l.name}</a>
                {l.emergency !== "NONE" && <span className="badge ml-2 bg-red-600 text-white">{l.emergency === "FIRE" ? "FIRE" : "LOCKDOWN"}</span>}
                {l.address && <span className="block text-xs text-slate-500">{l.address}</span>}
              </td>
              {showOrganization && <td className="td">{l.organization_name ?? "—"}</td>}
              <td className="td"><BillingBadge b={l.billing} />{l.billing.state === "GRACE" && <span className="block text-xs text-slate-500">{l.billing.days_left} day{l.billing.days_left === 1 ? "" : "s"} left</span>}</td>
              <td className="td tabular-nums">{l.kiosks_total === 0 ? <span className="text-slate-500">none</span> : <span className={l.kiosks_online < l.kiosks_total ? "font-semibold text-amber-700" : ""}>{l.kiosks_online} of {l.kiosks_total}</span>}</td>
              <td className="td tabular-nums">{l.rooms_total}</td>
              <td className="td whitespace-nowrap text-right tabular-nums">{l.billing.monthly.amount_cents ? formatMoney(l.billing.monthly.amount_cents, l.billing.monthly.currency) : "—"}{l.billing.plan === "year" && <span className="block text-xs text-slate-500">yearly</span>}</td>
              <td className="td text-right text-slate-400"><ChevronRight className="inline h-4 w-4" /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AddLocationModal({ organizationId, onClose, onSaved }: { organizationId: string; onClose: () => void; onSaved: (link: PasswordLink | null, name: string) => void }) {
  const zones = useLoad(() => api<string[]>("/api/v1/schools/timezones"), []);
  const [f, setF] = useState({ name: "", address: "", timezone: "America/Toronto", principal_name: "", principal_email: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const json = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim() || null]));
      const r = await api<Location & { password_link: PasswordLink | null }>(`/api/v1/organizations/${organizationId}/locations`, { method: "POST", json });
      onSaved(r.password_link, f.principal_name || f.name);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title="Add a location" wide>
      <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Field label="School name" className="sm:col-span-2"><input className="input" autoFocus required minLength={2} maxLength={200} value={f.name} onChange={set("name")} /></Field>
        <Field label="Address"><input className="input" maxLength={400} value={f.address} onChange={set("address")} /></Field>
        <Field label="Timezone"><select className="input" value={f.timezone} onChange={set("timezone")}>{(zones.data ?? [f.timezone]).map((z) => <option key={z}>{z}</option>)}</select></Field>
        <div className="border-t border-slate-100 pt-3 text-sm text-slate-600 sm:col-span-2"><b className="text-slate-800">Principal</b> (you can add this later). They manage rooms, staff and students. You get a link to send them.</div>
        <Field label="Name"><input className="input" value={f.principal_name} onChange={set("principal_name")} required={!!f.principal_email} /></Field>
        <Field label="Email"><input className="input" type="email" value={f.principal_email} onChange={set("principal_email")} required={!!f.principal_name} /></Field>
        <p className="text-xs text-slate-500 sm:col-span-2">A new location has 7 days to subscribe before its kiosks stop working.</p>
        <div className="sm:col-span-2"><ErrorNote error={error} /></div>
        <div className="flex justify-end gap-2 sm:col-span-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy}><Plus className="h-4 w-4" /> Add location</button></div>
      </form>
    </Modal>
  );
}

/** Rooms with the kiosks in them: the heart of a location page. Used by the operator, organizations and schools. */
export function RoomsAndKiosks({ d, reload, onHistory }: { d: LocationDetail; reload: () => void; onHistory?: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [onlyProblems, setOnlyProblems] = useState(false);
  const [pairing, setPairing] = useState<string | true | null>(null); // a room id, or true for "choose one"
  const [restarting, setRestarting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const emergency = d.emergency !== "NONE";
  const all = useMemo(() => [...d.rooms.flatMap((r) => r.kiosks), ...d.unassigned_kiosks], [d]);
  const rooms = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return d.rooms.filter((r) => {
      if (onlyProblems && !r.kiosks.some((k) => !k.online || k.camera_connected === false || k.offline_queue_depth > 0)) return false;
      if (!needle) return true;
      return [r.room_number, r.room_name, ...r.kiosks.flatMap((k) => [k.name, k.serial_number, k.device_uid])].some((v) => v?.toLowerCase().includes(needle));
    });
  }, [d, q, onlyProblems]);
  const restartable = all.filter((k) => k.online && k.capabilities.includes("RESTART")).length;

  return (
    <>
      <section className="card">
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-3">
          <h2 className="mr-auto font-bold text-slate-900">Rooms and kiosks</h2>
          {restartable > 1 && <button className="btn-secondary py-1.5" disabled={emergency} onClick={() => setRestarting(true)}><RotateCw className="h-4 w-4" /> Restart all</button>}
          <button className="btn-primary py-1.5" onClick={() => setPairing(true)}><Plus className="h-4 w-4" /> Pair a kiosk</button>
        </div>
        {emergency && (
          <p className="flex items-center gap-2 bg-red-50 px-4 py-2.5 text-sm font-semibold text-red-800"><AlertTriangle className="h-4 w-4 shrink-0" /> {d.emergency === "FIRE" ? "A fire emergency" : "A lockdown"} is active. Kiosks cannot be restarted or reset until it ends, so students can keep signing in.</p>
        )}
        {notice && <p role="status" className="bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900">{notice}</p>}
        {d.rooms.length > 5 && (
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-2.5">
            <label className="flex min-w-0 flex-1 items-center gap-2 rounded-lg border border-slate-300 px-3 py-1.5 focus-within:border-brand-500">
              <Search className="h-4 w-4 shrink-0 text-slate-400" />
              <input className="w-full bg-transparent text-sm focus:outline-none" placeholder="Room, kiosk name or serial number" aria-label="Search rooms and kiosks" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" className="h-4 w-4" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} /> Only problems</label>
          </div>
        )}
        {d.rooms.length === 0 ? (
          <Empty title="No rooms yet">Rooms are created when you pair the first kiosk, or by the principal under Classrooms.</Empty>
        ) : rooms.length === 0 ? (
          <Empty title={onlyProblems ? "No problems found" : "Nothing matches"} />
        ) : (
          <ul className="divide-y divide-slate-100">
            {rooms.map((r) => (
              <li key={r.id} className="grid grid-cols-1 gap-x-4 px-4 lg:grid-cols-[11rem_minmax(0,1fr)]">
                <div className="pt-3 lg:py-3">
                  <div className="font-bold text-slate-900">{roomLabel(r.room_number)}</div>
                  {r.room_name && <div className="text-xs text-slate-500">{r.room_name}</div>}
                </div>
                <div className="divide-y divide-slate-50">
                  {r.kiosks.map((k) => <KioskRow key={k.id} k={k} rooms={d.rooms} emergency={emergency} onChanged={reload} onHistory={onHistory && (() => onHistory(k.id))} />)}
                  {r.kiosks.length === 0 && (
                    <div className="flex items-center justify-between gap-3 py-3 text-sm text-slate-500">
                      No kiosk <button className="font-semibold text-brand-700 hover:underline" onClick={() => setPairing(r.id)}>Pair one here</button>
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {d.unassigned_kiosks.length > 0 && (
        <section className="card mt-6">
          <h2 className="border-b border-slate-100 px-4 py-3 font-bold text-slate-900">Kiosks without a room</h2>
          <p className="px-4 pt-3 text-sm text-slate-500">These were reset or their room was deleted. Set them up again on site and pair them, or remove them.</p>
          <div className="divide-y divide-slate-50 px-4">
            {d.unassigned_kiosks.map((k) => <KioskRow key={k.id} k={k} rooms={d.rooms} emergency={emergency} onChanged={reload} onHistory={onHistory && (() => onHistory(k.id))} />)}
          </div>
        </section>
      )}

      <section className="card mt-6">
        <h2 className="border-b border-slate-100 px-4 py-3 font-bold text-slate-900">Recent commands</h2>
        <CommandHistory commands={d.recent_commands} kiosks={all} />
      </section>

      {pairing && (
        <Modal open onClose={() => setPairing(null)} title="Pair a kiosk">
          <PairForm location={d} roomId={pairing === true ? undefined : pairing} onPaired={reload} onDone={() => setPairing(null)} />
        </Modal>
      )}
      {restarting && (
        <ConfirmModal title={`Restart ${restartable} kiosks?`} confirmLabel="Restart all" onClose={() => setRestarting(false)} onConfirm={async () => {
          const r = await api<{ queued: number; skipped: number }>(`/api/v1/locations/${d.id}/restart-kiosks`, { method: "POST" });
          setNotice(`${r.queued} kiosk${r.queued === 1 ? "" : "s"} will restart as soon as nobody is using ${r.queued === 1 ? "it" : "them"}.${r.skipped ? ` ${r.skipped} skipped because they are offline or need newer software.` : ""}`);
          setTimeout(() => setNotice(null), 15000);
          reload();
        }}>
          <p>Every online kiosk at {d.name} restarts as soon as nobody is using it. Each one is back in about 20 seconds.</p>
        </ConfirmModal>
      )}
    </>
  );
}
