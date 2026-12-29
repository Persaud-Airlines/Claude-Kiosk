import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ErrorNote, Modal, PageHeader, Spinner } from "../components/ui";
import { TypedDeleteModal } from "../components/TypedDeleteModal";
import { api, ApiError, type Classroom, type User } from "../lib/api";
import { isAdminRole, useAuth } from "../lib/auth";

export default function ClassroomsPage() {
  const { schoolId, user } = useAuth();
  const admin = isAdminRole(user);
  const [rooms, setRooms] = useState<Classroom[] | null>(null);
  const [teachers, setTeachers] = useState<User[]>([]);
  const [editing, setEditing] = useState<Classroom | "new" | null>(null);
  const [everyRoom, setEveryRoom] = useState(false);

  const load = useCallback(async () => {
    if (!schoolId) return;
    setRooms(await api<Classroom[]>(`/api/v1/schools/${schoolId}/classrooms`));
    if (admin) setTeachers(await api<User[]>(`/api/v1/users?school_id=${schoolId}`));
  }, [schoolId, admin]);
  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  if (!rooms) return <Spinner />;
  // Teachers start with the rooms assigned to them, and can open any other room when they need to.
  const mine = rooms.filter((r) => r.assigned_teacher_id === user?.id);
  const shown = admin || everyRoom || mine.length === 0 ? rooms : mine;
  const teacherName = (id: string | null) => teachers.find((t) => t.id === id)?.full_name ?? "—";
  return (
    <>
      <PageHeader title={shown === mine ? "My classrooms" : "Classrooms"} subtitle="Open a room to see who is out and to sign students in or out." actions={!admin && mine.length > 0 ? <button className="btn-secondary" onClick={() => setEveryRoom(!everyRoom)}>{everyRoom ? "Only my classrooms" : `All ${rooms.length} classrooms`}</button> : admin && <button className="btn-primary" onClick={() => setEditing("new")}><Plus className="h-4 w-4" /> Add classroom</button>} />
      <div className="card relative overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-100">
          <thead><tr><th className="th">Room</th><th className="th">Name</th>{admin && <th className="th">Teacher</th>}<th className="th">Kiosk</th><th className="th">Out now</th><th className="th" /></tr></thead>
          <tbody className="divide-y divide-slate-50">
            {shown.map((r) => (
              <tr key={r.id} className="hover:bg-slate-50">
                <td className="td font-bold"><Link to={`/classrooms/${r.id}`} className="hover:underline">{r.room_number}</Link></td>
                <td className="td">{r.room_name ?? "—"}</td>
                {admin && <td className="td">{teacherName(r.assigned_teacher_id)}</td>}
                <td className="td">{r.kiosk_online === null ? <span className="text-slate-400">none</span> : r.kiosk_online ? <span className="text-emerald-600">online</span> : <span className="text-red-600">offline</span>}</td>
                <td className="td">{r.out_count}</td>
                <td className="td text-right">{admin && <button className="btn-ghost p-1" onClick={() => setEditing(r)} aria-label="Edit"><Pencil className="h-4 w-4" /></button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editing && <RoomModal room={editing === "new" ? null : editing} teachers={teachers} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />}
    </>
  );
}

function RoomModal({ room, teachers, onClose, onSaved }: { room: Classroom | null; teachers: User[]; onClose: () => void; onSaved: () => void }) {
  const { schoolId } = useAuth();
  const [num, setNum] = useState(room?.room_number ?? "");
  const [name, setName] = useState(room?.room_name ?? "");
  const [teacher, setTeacher] = useState(room?.assigned_teacher_id ?? "");
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const json = { room_number: num, room_name: name || null, assigned_teacher_id: teacher || null };
    try {
      if (room) await api(`/api/v1/schools/classrooms/${room.id}`, { method: "PATCH", json });
      else await api(`/api/v1/schools/${schoolId}/classrooms`, { method: "POST", json });
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed");
    }
  };
  const [deleting, setDeleting] = useState(false);
  const doDelete = async (password: string): Promise<string | null> => {
    if (!room) return "No room selected";
    try {
      await api(`/api/v1/schools/classrooms/${room.id}`, {
        method: "DELETE",
        json: { confirm_room_number: room.room_number, password },
      });
      onSaved();
      return null;
    } catch (err) {
      return err instanceof ApiError ? err.message : "Failed";
    }
  };
  return (
    <>
    <Modal open onClose={onClose} title={room ? `Edit Room ${room.room_number}` : "Add classroom"}>
      <form onSubmit={submit} className="space-y-4">
        <div><label className="label">Room number</label><input className="input" required value={num} onChange={(e) => setNum(e.target.value)} placeholder="204 or Lab B" /></div>
        <div><label className="label">Room name</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Grade 12 Physics" /></div>
        <div>
          <label className="label">Assigned teacher</label>
          <select className="input" value={teacher} onChange={(e) => setTeacher(e.target.value)}>
            <option value="">— none —</option>
            {teachers.filter((t) => t.is_active).map((t) => <option key={t.id} value={t.id}>{t.full_name}</option>)}
          </select>
        </div>
        <ErrorNote error={error} />
        <div className="flex items-center justify-between">
          {room ? <button type="button" className="btn-ghost text-red-600" onClick={() => setDeleting(true)}><Trash2 className="h-4 w-4" /> Delete</button> : <span />}
          <div className="flex gap-2"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary">Save</button></div>
        </div>
      </form>
    </Modal>
    {room && (
      <TypedDeleteModal
        open={deleting}
        title={`Delete Room ${room.room_number}`}
        warning="This permanently deletes the room, its sign-in history and its flags. Its kiosks will factory-reset. This cannot be undone."
        expected={room.room_number}
        onClose={() => setDeleting(false)}
        onConfirm={doDelete}
      />
    )}
    </>
  );
}
