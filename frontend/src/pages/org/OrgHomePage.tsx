import { useState } from "react";
import { Pencil, Plus } from "lucide-react";
import { AddLocationModal, LocationsTable } from "../../components/locations";
import { LinkModal } from "../../components/people";
import { Empty, LoadState, PageHeader, Stat } from "../../components/ui";
import { api, type Location, type Organization, type PasswordLink } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { formatMoneyList } from "../../lib/format";
import { useLoad } from "../../lib/useLoad";
import { EditOrganizationModal } from "../admin/OrganizationPage";

export default function OrgHomePage() {
  const { user } = useAuth();
  const id = user!.organization_id!;
  const org = useLoad(() => api<Organization>(`/api/v1/organizations/${id}`), [id], 30000);
  const locations = useLoad(() => api<Location[]>("/api/v1/locations"), [id], 30000);
  const [dialog, setDialog] = useState<"add" | "edit" | null>(null);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  const refresh = () => { void org.reload(); void locations.reload(); };
  const o = org.data;
  const unpaid = o ? o.locations_grace + o.locations_restricted : 0;
  return (
    <>
      <PageHeader title={o?.name ?? "Locations"} subtitle="Your schools, their rooms and kiosks." actions={o && <><button className="btn-secondary" onClick={() => setDialog("edit")}><Pencil className="h-4 w-4" /> Edit details</button><button className="btn-primary" onClick={() => setDialog("add")}><Plus className="h-4 w-4" /> Add location</button></>} />
      <LoadState data={o && locations.data} error={org.error ?? locations.error} onRetry={refresh} />
      {o && unpaid > 0 && (
        <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"><b>{unpaid} location{unpaid === 1 ? " is" : "s are"} not paid.</b> {o.locations_restricted > 0 ? `Kiosks are off at ${o.locations_restricted}. ` : ""}Open the location to subscribe. Lockdown and fire always keep working.</p>
      )}
      {o && (
        <div className="mb-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Stat label="Locations paid" value={`${o.locations_paid} of ${o.locations_total}`} tone={unpaid ? "amber" : "slate"} />
          <Stat label="Kiosks online" value={`${o.kiosks_online} of ${o.kiosks_total}`} tone={o.kiosks_online < o.kiosks_total ? "amber" : "slate"} />
          <Stat label="Per month" value={<span className="text-2xl">{formatMoneyList(o.monthly)}</span>} />
        </div>
      )}
      {locations.data && <div className="card"><LocationsTable items={locations.data} empty={<Empty title="Add your first school">Then pair its kiosks and invite its principal.</Empty>} /></div>}
      {dialog === "add" && <AddLocationModal organizationId={id} onClose={() => setDialog(null)} onSaved={(l, name) => { setDialog(null); refresh(); if (l) setLink({ link: l, name }); }} />}
      {dialog === "edit" && o && <EditOrganizationModal o={o} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); refresh(); }} />}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
    </>
  );
}
