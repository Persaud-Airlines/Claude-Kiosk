import { ActivityTable } from "../../components/ActivityTable";
import { LoadState, PageHeader } from "../../components/ui";
import { api, type AuditEntry } from "../../lib/api";
import { useLoad } from "../../lib/useLoad";

export default function ActivityPage() {
  const { data, error, reload } = useLoad(() => api<AuditEntry[]>("/api/v1/admin/activity?limit=300"), []);
  return (
    <>
      <PageHeader title="Activity" subtitle="Organizations, locations, payments and administrators: what was added, changed and deleted. Entries are erased after 90 days." />
      <div className="card"><LoadState data={data} error={error} onRetry={reload} />{data && <ActivityTable rows={data} />}</div>
    </>
  );
}
