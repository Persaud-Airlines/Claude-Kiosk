import { useState } from "react";
import { ActivityTable } from "../components/ActivityTable";
import { LoadState, PageHeader } from "../components/ui";
import { ACTION_OPTIONS } from "../lib/activity";
import { api, qs, type AuditEntry } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useLoad } from "../lib/useLoad";

export default function AuditPage() {
  const { schoolId, school } = useAuth();
  const [action, setAction] = useState("");
  const [limit, setLimit] = useState(200);
  const { data, error, reload } = useLoad(() => api<AuditEntry[]>(`/api/v1/audit-logs${qs({ action, limit })}`), [schoolId, action, limit]);
  return (
    <>
      <PageHeader
        title="Audit log"
        subtitle={`Who did what, including anything EduSafe support or your organization did here. Entries cannot be edited and are erased after ${school?.record_retention_days ?? 90} days.`}
        actions={<select className="input w-auto" aria-label="Show" value={action} onChange={(e) => { setAction(e.target.value); setLimit(200); }}><option value="">Everything</option>{ACTION_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>}
      />
      <div className="card">
        <LoadState data={data} error={error} onRetry={reload} />
        {data && <ActivityTable rows={data} tz={school?.timezone} showAddress />}
        {data && data.length >= limit && limit < 1000 && <div className="border-t border-slate-100 p-3 text-center"><button className="btn-secondary" onClick={() => setLimit(1000)}>Show older entries</button></div>}
      </div>
    </>
  );
}
