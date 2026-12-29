import { useState, type FormEvent, type ReactNode } from "react";
import { CameraOff, DoorOpen, Eraser, Eye, History, Pencil, RotateCw, Trash2, Wifi, WifiOff } from "lucide-react";
import { api, errorText, type CommandType, type KioskCommand, type KioskDevice } from "../lib/api";
import { formatUptime, roomLabel, timeAgo } from "../lib/format";
import { formatDateTime } from "../lib/live";
import { ConfirmModal, ErrorNote, Field, Menu, Modal, type MenuItem } from "./ui";

export const COMMAND_LABEL: Record<CommandType, string> = { RESTART: "Restart", IDENTIFY: "Show on screen", FACTORY_RESET: "Factory reset" };

export const kioskTitle = (k: KioskDevice) => k.name || (k.room_number ? `Kiosk in ${roomLabel(k.room_number).replace("Room", "room")}` : "Unnamed kiosk");

export function KioskStatus({ k }: { k: KioskDevice }) {
  if (k.pairing_status === "revoked") return <span className="badge bg-slate-200 text-slate-700">Access withdrawn</span>;
  if (k.pairing_status !== "paired") return <span className="badge bg-slate-200 text-slate-700">Needs pairing</span>;
  return k.online ? (
    <span className="badge bg-emerald-100 text-emerald-800"><Wifi className="h-3 w-3" /> Online</span>
  ) : (
    <span className="badge bg-red-100 text-red-700"><WifiOff className="h-3 w-3" /> Offline</span>
  );
}

const signalWord = (rssi: number) => (rssi >= -60 ? "strong" : rssi >= -72 ? "fair" : "weak");

/** Things worth fixing, in plain words. */
function warnings(k: KioskDevice): { icon: ReactNode; text: string }[] {
  if (k.pairing_status !== "paired") return [];
  const out = [];
  if (k.online && k.camera_connected === false) out.push({ icon: <CameraOff className="h-3.5 w-3.5" />, text: "Camera not detected" });
  if (k.online && k.wifi_rssi != null && k.wifi_rssi < -72) out.push({ icon: <Wifi className="h-3.5 w-3.5" />, text: "Weak Wi-Fi signal" });
  if (k.offline_queue_depth > 0) out.push({ icon: <History className="h-3.5 w-3.5" />, text: `${k.offline_queue_depth} sign-in${k.offline_queue_depth === 1 ? "" : "s"} not sent yet` });
  return out;
}

function CommandProgress({ k, onChanged }: { k: KioskDevice; onChanged: () => void }) {
  const c = k.active_command;
  if (!c) return null;
  const cancel = () => api(`/api/v1/kiosks/${k.id}/commands/${c.id}`, { method: "DELETE" }).catch(() => undefined).then(onChanged);
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs font-semibold text-brand-700" role="status">
      <RotateCw className="h-3.5 w-3.5 animate-spin" />
      {COMMAND_LABEL[c.command]}: {c.status === "PENDING" ? (k.online ? "sending…" : "waiting for the kiosk to connect") : "in progress…"}
      {c.status === "PENDING" && <button className="font-semibold text-slate-500 underline" onClick={cancel}>Cancel</button>}
    </div>
  );
}

type Dialog = "rename" | "move" | "restart" | "reset" | "remove" | "details";

/** One kiosk with its state and everything that can be done to it. */
export function KioskRow({ k, rooms, emergency, onChanged, place, onHistory }: {
  k: KioskDevice;
  rooms?: { id: string; room_number: string; room_name: string | null }[]; // leave out where moving makes no sense
  emergency: boolean;
  onChanged: () => void;
  place?: ReactNode; // shown in lists that span several locations
  onHistory?: () => void;
}) {
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const paired = k.pairing_status === "paired";
  const close = () => setDialog(null);
  const command = async (c: CommandType) => {
    await api(`/api/v1/kiosks/${k.id}/commands`, { method: "POST", json: { command: c } });
    onChanged();
  };
  const blocked = (c: CommandType) =>
    emergency ? "Not during an emergency" : !k.capabilities.includes(c) && c !== "FACTORY_RESET" ? "Needs kiosk software 1.1.0 or newer" : undefined;

  const items: MenuItem[] = [
    { label: "Rename", icon: <Pencil className="h-4 w-4" />, onSelect: () => setDialog("rename") },
    ...(paired
      ? [
          ...(rooms ? [{ label: "Move to another room", icon: <DoorOpen className="h-4 w-4" />, onSelect: () => setDialog("move"), disabled: rooms.length < 2 ? "There is no other room" : undefined }] : []),
          {
            label: "Show on screen",
            icon: <Eye className="h-4 w-4" />,
            disabled: blocked("IDENTIFY") ?? (k.online ? undefined : "The kiosk is offline"),
            onSelect: () => command("IDENTIFY").then(() => setError(null)).catch((e) => setError(errorText(e))),
          },
          { label: "Restart", icon: <RotateCw className="h-4 w-4" />, onSelect: () => setDialog("restart"), disabled: blocked("RESTART") },
        ]
      : []),
    { label: "Details", icon: <History className="h-4 w-4" />, onSelect: () => setDialog("details") },
    ...(paired ? [{ label: "Factory reset", icon: <Eraser className="h-4 w-4" />, danger: true, onSelect: () => setDialog("reset"), disabled: blocked("FACTORY_RESET") }] : []),
    { label: "Remove", icon: <Trash2 className="h-4 w-4" />, danger: true, onSelect: () => setDialog("remove") },
  ];

  const unsent = k.offline_queue_depth > 0 && (
    <p className="font-semibold text-red-700">
      This kiosk last reported {k.offline_queue_depth} sign-in{k.offline_queue_depth === 1 ? "" : "s"} it has not sent yet.
      {dialog === "remove" ? " They will be lost." : " It tries to send them first."}
    </p>
  );

  return (
    <div className="flex items-start gap-3 py-3">
      <div className="grid grid-cols-1 min-w-0 flex-1 gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <button className="truncate text-left font-semibold text-slate-900 hover:underline" onClick={() => setDialog("details")}>{kioskTitle(k)}</button>
            <KioskStatus k={k} />
          </div>
          <div className="mt-0.5 font-mono text-xs text-slate-500">{k.serial_number ?? "Serial number not reported yet"}</div>
          {place && <div className="mt-0.5 text-xs text-slate-500">{place}</div>}
        </div>
        <div className="text-xs text-slate-600">
          <div>{paired ? (k.online ? `Running for ${formatUptime(k.uptime_seconds)}` : `Last seen ${timeAgo(k.last_seen_at)}`) : `Last seen ${timeAgo(k.last_seen_at)}`}</div>
          <div className="text-slate-500">Software {k.firmware_version ?? "unknown"}{k.online && k.wifi_rssi != null && ` · Wi-Fi ${signalWord(k.wifi_rssi)}`}</div>
        </div>
        <div className="space-y-0.5">
          {warnings(k).map((w) => (
            <div key={w.text} className="flex items-center gap-1.5 text-xs font-semibold text-amber-700">{w.icon} {w.text}</div>
          ))}
        </div>
        <div className="sm:col-span-3">
          <CommandProgress k={k} onChanged={onChanged} />
          {error && <div className="mt-1"><ErrorNote error={error} /></div>}
        </div>
      </div>
      <Menu label={`Actions for ${kioskTitle(k)}`} items={items} />

      {dialog === "rename" && <RenameModal k={k} onClose={close} onSaved={() => { close(); onChanged(); }} />}
      {dialog === "move" && rooms && <MoveModal k={k} rooms={rooms} onClose={close} onSaved={() => { close(); onChanged(); }} />}
      {dialog === "details" && <DetailsModal k={k} onClose={close} onHistory={onHistory && (() => { close(); onHistory(); })} />}
      {dialog === "restart" && (
        <ConfirmModal title={`Restart ${kioskTitle(k)}?`} confirmLabel="Restart" onClose={close} onConfirm={() => command("RESTART")}>
          <p>The kiosk restarts as soon as nobody is using it and is back in about 20 seconds. Nothing is lost.</p>
          {!k.online && <p className="font-semibold text-amber-700">It is offline right now. If it does not reconnect within 10 minutes, the restart is cancelled.</p>}
        </ConfirmModal>
      )}
      {dialog === "reset" && (
        <ConfirmModal title={`Factory reset ${kioskTitle(k)}?`} confirmLabel="Factory reset" danger onClose={close} onConfirm={() => command("FACTORY_RESET")}>
          <p>The kiosk erases everything, including its Wi-Fi password, and starts with the setup screens. Someone has to set it up on site. It keeps its name and history when it is paired here again.</p>
          <p>Sign-in records in EduSafe are not affected.</p>
          {!k.online && <p className="font-semibold text-amber-700">It is offline right now. The reset happens when it connects again, within the next 30 days.</p>}
          {unsent}
        </ConfirmModal>
      )}
      {dialog === "remove" && (
        <ConfirmModal
          title={`Remove ${kioskTitle(k)}?`}
          confirmLabel="Remove kiosk"
          danger
          onClose={close}
          onConfirm={async () => {
            await api(`/api/v1/kiosks/${k.id}`, { method: "DELETE" });
            onChanged();
          }}
        >
          <p>The kiosk disappears from this location now and stops working. It erases itself the next time it connects. Sign-in records are kept.</p>
          <p>Use this for a kiosk that is lost, sold or moving to another organization.</p>
          {emergency && <p className="font-semibold text-red-700">An emergency is active here. Students can no longer sign in on this kiosk once it is removed.</p>}
          {unsent}
        </ConfirmModal>
      )}
    </div>
  );
}

function RenameModal({ k, onClose, onSaved }: { k: KioskDevice; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(k.name ?? "");
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api(`/api/v1/kiosks/${k.id}`, { method: "PATCH", json: { name } });
      onSaved();
    } catch (err) {
      setError(errorText(err));
    }
  };
  return (
    <Modal open onClose={onClose} title="Name this kiosk">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Name" hint={`Serial number ${k.serial_number ?? "not reported yet"}. The name also appears on the kiosk itself.`}>
          <input className="input" autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} placeholder="Front hallway" />
        </Field>
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary">Save name</button></div>
      </form>
    </Modal>
  );
}

function MoveModal({ k, rooms, onClose, onSaved }: { k: KioskDevice; rooms: { id: string; room_number: string; room_name: string | null }[]; onClose: () => void; onSaved: () => void }) {
  const [room, setRoom] = useState(k.classroom_id ?? "");
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api(`/api/v1/kiosks/${k.id}`, { method: "PATCH", json: { classroom_id: room } });
      onSaved();
    } catch (err) {
      setError(errorText(err));
    }
  };
  return (
    <Modal open onClose={onClose} title={`Move ${kioskTitle(k)}`}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Room" hint="The kiosk shows the new room within 30 seconds. Earlier sign-ins stay with the room they were made in.">
          <select className="input" value={room} onChange={(e) => setRoom(e.target.value)}>
            {rooms.map((r) => <option key={r.id} value={r.id}>{roomLabel(r.room_number)}{r.room_name ? ` · ${r.room_name}` : ""}</option>)}
          </select>
        </Field>
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!room || room === k.classroom_id}>Move kiosk</button></div>
      </form>
    </Modal>
  );
}

function DetailsModal({ k, onClose, onHistory }: { k: KioskDevice; onClose: () => void; onHistory?: () => void }) {
  const rows: [string, ReactNode][] = [
    ["Serial number", k.serial_number ?? "Not reported (needs kiosk software 1.1.0 or newer)"],
    ["Room", k.room_number ? `${k.room_number}${k.room_name ? ` · ${k.room_name}` : ""}` : "None"],
    ["Location", k.school_name ?? "—"],
    ["Status", <KioskStatus key="s" k={k} />],
    ["Last seen", k.last_seen_at ? `${formatDateTime(k.last_seen_at)} (${timeAgo(k.last_seen_at)})` : "never"],
    ["Running for", k.online ? formatUptime(k.uptime_seconds) : "—"],
    ["Last start", k.reset_reason ?? "—"],
    ["Software", k.firmware_version ?? "unknown"],
    ["Camera", k.camera_connected == null ? "—" : k.camera_connected ? "Connected" : "Not detected"],
    ["Wi-Fi signal", k.wifi_rssi != null ? `${signalWord(k.wifi_rssi)} (${k.wifi_rssi} dBm)` : "—"],
    ["Network address", k.ip_address ?? "—"],
    ["Waiting to be sent", String(k.offline_queue_depth)],
    ["Paired", k.paired_at ? formatDateTime(k.paired_at) : "—"],
    ["Device ID", <span key="u" className="break-all font-mono text-xs">{k.device_uid}</span>],
  ];
  return (
    <Modal open onClose={onClose} title={kioskTitle(k)}>
      <dl className="grid grid-cols-[9rem_1fr] gap-x-3 gap-y-2 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="contents"><dt className="text-slate-500">{label}</dt><dd className="min-w-0 font-medium text-slate-800">{value}</dd></div>
        ))}
      </dl>
      {onHistory && <button className="btn-secondary mt-5 w-full" onClick={onHistory}><History className="h-4 w-4" /> Device log</button>}
    </Modal>
  );
}

const OUTCOME: Record<KioskCommand["status"], [string, string]> = {
  PENDING: ["Waiting", "bg-sky-100 text-sky-800"],
  DELIVERED: ["In progress", "bg-sky-100 text-sky-800"],
  SUCCEEDED: ["Done", "bg-emerald-100 text-emerald-800"],
  FAILED: ["Failed", "bg-red-100 text-red-700"],
  EXPIRED: ["Expired", "bg-amber-100 text-amber-800"],
  CANCELLED: ["Cancelled", "bg-slate-200 text-slate-700"],
};

export function CommandHistory({ commands, kiosks }: { commands: KioskCommand[]; kiosks: KioskDevice[] }) {
  if (!commands.length) return <p className="px-4 py-3 text-sm text-slate-500">Restarts and resets you order appear here.</p>;
  const names = Object.fromEntries(kiosks.map((k) => [k.id, kioskTitle(k)]));
  return (
    <ul className="divide-y divide-slate-100">
      {commands.map((c) => (
        <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm">
          <span className={`badge ${OUTCOME[c.status][1]}`}>{OUTCOME[c.status][0]}</span>
          <span className="font-semibold text-slate-800">{COMMAND_LABEL[c.command]}</span>
          <span className="text-slate-600">{names[c.kiosk_device_id] ?? "Removed kiosk"}</span>
          <span className="ml-auto text-xs text-slate-500">{c.requested_by} · {formatDateTime(c.created_at)}</span>
          {c.result_message && <span className="w-full text-xs text-slate-500">{c.result_message}</span>}
        </li>
      ))}
    </ul>
  );
}
