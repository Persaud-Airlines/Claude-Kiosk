import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";
import { ErrorNote, Field, LoadState, PageHeader } from "../components/ui";
import { api, errorText, type KioskDevice, type Location, type LocationDetail } from "../lib/api";
import { locationPath, useAuth } from "../lib/auth";
import { roomLabel } from "../lib/format";
import { useLoad } from "../lib/useLoad";

/** Opened by scanning the QR code on a new kiosk. */
export default function PairPage() {
  const { user, schoolId } = useAuth();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const [chosen, setChosen] = useState("");
  const several = !schoolId; // operators and organizations first choose where the kiosk goes
  const list = useLoad(() => (several ? api<Location[]>("/api/v1/locations") : Promise.resolve([])), [several]);
  const id = schoolId ?? (chosen || (list.data?.length === 1 ? list.data[0].id : ""));
  const loc = useLoad(() => (id ? api<LocationDetail>(`/api/v1/locations/${id}`) : Promise.resolve(null)), [id]);
  return (
    <div className="mx-auto max-w-lg">
      <PageHeader title="Pair a kiosk" subtitle="Put the kiosk that shows this code into a room." />
      <div className="card space-y-4 p-5">
        <LoadState data={list.data} error={list.error} onRetry={list.reload} />
        {several && list.data && (
          <Field label="Location">
            <select className="input" value={id} onChange={(e) => setChosen(e.target.value)}>
              <option value="">Choose…</option>
              {list.data.map((l) => <option key={l.id} value={l.id}>{l.name}{l.organization_name && user?.role === "SUPERSUDO" ? ` (${l.organization_name})` : ""}</option>)}
            </select>
          </Field>
        )}
        {id && !loc.data && <LoadState data={loc.data} error={loc.error} onRetry={loc.reload} />}
        {loc.data && <PairForm key={loc.data.id} location={loc.data} initialCode={params.get("code") ?? ""} deviceUid={params.get("uid") ?? undefined} onDone={() => nav(locationPath(user, id))} />}
      </div>
    </div>
  );
}

export function PairForm({ location, roomId: presetRoom, initialCode = "", deviceUid, onPaired, onDone }: {
  location: LocationDetail;
  roomId?: string;
  initialCode?: string;
  deviceUid?: string;
  onPaired?: () => void;
  onDone: () => void;
}) {
  const free = location.rooms.find((r) => r.kiosks.length === 0) ?? location.rooms[0];
  const [code, setCode] = useState(initialCode);
  const [roomId, setRoomId] = useState(presetRoom ?? free?.id ?? "__new");
  const [newRoom, setNewRoom] = useState("");
  const [newRoomName, setNewRoomName] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<KioskDevice | null>(null);
  const taken = location.rooms.find((r) => r.id === roomId)?.kiosks.length ?? 0;

  useEffect(() => {
    if (!done) return;
    const t = setTimeout(onDone, 6000);
    return () => clearTimeout(t);
  }, [done, onDone]);

  const format = (v: string) => {
    const c = v.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8);
    return c.length > 4 ? `${c.slice(0, 4)}-${c.slice(4)}` : c;
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const room = roomId === "__new" ? { new_room_number: newRoom, new_room_name: newRoomName || null } : { classroom_id: roomId };
      setDone(await api<KioskDevice>("/api/v1/kiosks/claim", { method: "POST", json: { pairing_code: code, device_uid: deviceUid, school_id: location.id, name: name || null, ...room } }));
      onPaired?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  if (done) return (
    <div className="flex flex-col items-center gap-2 py-4 text-center" role="status">
      <CheckCircle2 className="h-12 w-12 text-emerald-500" />
      <p className="text-lg font-bold">{done.name ? `${done.name} is` : "The kiosk is"} paired to {roomLabel(done.room_number ?? "").replace("Room", "room")}</p>
      {done.serial_number && <p className="font-mono text-sm text-slate-600">{done.serial_number}</p>}
      <p className="text-sm text-slate-500">It switches to its home screen within a few seconds.</p>
      <button className="btn-secondary mt-2" onClick={onDone}>Done</button>
    </div>
  );

  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Code shown on the kiosk">
        <input className="input text-center font-mono text-3xl font-bold tracking-widest" placeholder="XXXX-XXXX" required autoComplete="off" value={code} onChange={(e) => setCode(format(e.target.value))} autoFocus={!initialCode} />
      </Field>
      <Field label="Room" hint={taken ? "This room already has a kiosk. That is fine for a room with two doors." : undefined}>
        <select className="input" value={roomId} onChange={(e) => setRoomId(e.target.value)}>
          {location.rooms.map((r) => <option key={r.id} value={r.id}>{roomLabel(r.room_number)}{r.room_name ? ` · ${r.room_name}` : ""}{r.kiosks.length ? " (has a kiosk)" : ""}</option>)}
          <option value="__new">+ New room…</option>
        </select>
      </Field>
      {roomId === "__new" && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Room number"><input className="input" required maxLength={40} placeholder="204" value={newRoom} onChange={(e) => setNewRoom(e.target.value)} /></Field>
          <Field label="Room name"><input className="input" maxLength={200} placeholder="Optional" value={newRoomName} onChange={(e) => setNewRoomName(e.target.value)} /></Field>
        </div>
      )}
      <Field label="Name for this kiosk" hint="Optional. You can change it later."><input className="input" maxLength={60} placeholder="Front hallway" value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <ErrorNote error={error} />
      <button className="btn-primary w-full py-2.5" disabled={code.length !== 9 || busy}>Pair kiosk</button>
    </form>
  );
}
