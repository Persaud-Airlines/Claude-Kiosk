import { useState } from "react";
import { ActivityTable } from "../components/ActivityTable";
import { RoomsAndKiosks } from "../components/locations";
import { LoadState, Modal, PageHeader } from "../components/ui";
import { api, type AuditEntry, type LocationDetail } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useLoad } from "../lib/useLoad";

export default function KiosksPage() {
  const { schoolId, school } = useAuth();
  const [active, setActive] = useState(false);
  const [logFor, setLogFor] = useState<string | null>(null);
  const { data, error, reload } = useLoad(async () => {
    const r = await api<LocationDetail>(`/api/v1/locations/${schoolId}`);
    setActive([...r.rooms.flatMap((x) => x.kiosks), ...r.unassigned_kiosks].some((k) => k.active_command));
    return r;
  }, [schoolId], active ? 4000 : 15000);
  return (
    <>
      <PageHeader title="Kiosks" subtitle="Pair, name, restart and reset the kiosks in your rooms." />
      <LoadState data={data} error={error} onRetry={reload} />
      {data && <RoomsAndKiosks d={data} reload={reload} onHistory={setLogFor} />}
      {logFor && <DeviceLog id={logFor} tz={school?.timezone} onClose={() => setLogFor(null)} />}
    </>
  );
}

function DeviceLog({ id, tz, onClose }: { id: string; tz?: string; onClose: () => void }) {
  const { data, error, reload } = useLoad(() => api<AuditEntry[]>(`/api/v1/kiosks/${id}/log?limit=200`), [id]);
  return (
    <Modal open onClose={onClose} title="Device log" wide>
      <LoadState data={data} error={error} onRetry={reload} />
      {data && <div className="max-h-[60vh] overflow-y-auto"><ActivityTable rows={data} tz={tz} /></div>}
    </Modal>
  );
}
