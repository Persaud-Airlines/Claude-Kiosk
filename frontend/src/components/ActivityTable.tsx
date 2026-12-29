import type { AuditEntry } from "../lib/api";
import { actionText, detailText } from "../lib/activity";
import { formatDateTime } from "../lib/live";
import { Empty } from "./ui";

export function ActivityTable({ rows, tz, showAddress }: { rows: AuditEntry[]; tz?: string; showAddress?: boolean }) {
  if (!rows.length) return <Empty title="Nothing recorded yet" />;
  return (
    <div className="relative overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-100">
        <thead><tr><th className="th">When</th><th className="th">What</th><th className="th">Who</th>{showAddress && <th className="th">Address</th>}</tr></thead>
        <tbody className="divide-y divide-slate-50">
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="td whitespace-nowrap align-top text-xs">{formatDateTime(r.created_at, tz)}</td>
              <td className="td"><span className="font-semibold text-slate-900">{actionText(r.action)}</span>{detailText(r) && <span className="block text-xs text-slate-500">{detailText(r)}</span>}</td>
              <td className="td align-top">{r.actor === "system" ? <span className="text-slate-500">Automatic</span> : r.actor}</td>
              {showAddress && <td className="td align-top text-xs text-slate-500">{r.ip_address ?? "—"}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
