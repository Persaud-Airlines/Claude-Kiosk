import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Search } from "lucide-react";
import { KioskRow } from "../components/kiosks";
import { Empty, LoadState, PageHeader } from "../components/ui";
import { api, qs, type KioskDevice } from "../lib/api";
import { locationPath, useAuth } from "../lib/auth";
import { roomLabel } from "../lib/format";
import { useLoad } from "../lib/useLoad";

const STATES = [["", "All"], ["online", "Online"], ["offline", "Offline"], ["unpaired", "Without a room"]] as const;

/** Every kiosk across locations, found by name, serial number, room or school. */
export default function FleetPage() {
  const { user } = useAuth();
  const operator = user?.role === "SUPERSUDO";
  const [params, setParams] = useSearchParams();
  const state = params.get("state") ?? "";
  const q = params.get("q") ?? "";
  const [search, setSearch] = useState(q);
  const [active, setActive] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => search !== q && setParams(Object.fromEntries(Object.entries({ state, q: search }).filter(([, v]) => v)), { replace: true }), 300);
    return () => clearTimeout(t);
  }, [search, q, state, setParams]);
  const { data, error, reload } = useLoad(async () => {
    const r = await api<KioskDevice[]>(`/api/v1/kiosks${qs({ q, state, limit: 300 })}`);
    setActive(r.some((k) => k.active_command));
    return r;
  }, [q, state], active ? 4000 : 20000);
  return (
    <>
      <PageHeader title="Kiosks" subtitle={operator ? "Every kiosk of every customer. Device health only, no student data." : "Every kiosk in your organization."} />
      <div className="card">
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-3">
          <label className="flex min-w-[14rem] flex-1 items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 focus-within:border-brand-500">
            <Search className="h-4 w-4 shrink-0 text-slate-400" />
            <input className="w-full bg-transparent text-sm focus:outline-none" placeholder="Name, serial number, room or location" aria-label="Search kiosks" value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <div role="group" aria-label="Show" className="flex rounded-lg border border-slate-300 p-0.5">
            {STATES.map(([value, label]) => (
              <button key={value} aria-pressed={state === value} className={`rounded-md px-3 py-1.5 text-sm font-semibold ${state === value ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-100"}`} onClick={() => setParams(Object.fromEntries(Object.entries({ state: value, q }).filter(([, v]) => v)), { replace: true })}>{label}</button>
            ))}
          </div>
        </div>
        <LoadState data={data} error={error} onRetry={reload} />
        {data && (data.length === 0 ? <Empty title={q || state ? "No kiosk matches" : "No kiosks yet"}>{!q && !state && "Open a location and pair the first one."}</Empty> : (
          <div className="divide-y divide-slate-100 px-4">
            {data.map((k) => (
              <KioskRow
                key={k.id}
                k={k}
                emergency={false}
                onChanged={reload}
                place={<><Link className="font-medium text-brand-700 hover:underline" to={locationPath(user, k.school_id ?? "")}>{k.school_name}</Link>{k.room_number && ` · ${roomLabel(k.room_number)}`}{operator && k.organization_name && ` · ${k.organization_name}`}</>}
              />
            ))}
          </div>
        ))}
        {data && data.length >= 300 && <p className="border-t border-slate-100 px-4 py-3 text-sm text-slate-500">Showing the first 300. Search to narrow it down.</p>}
      </div>
    </>
  );
}
