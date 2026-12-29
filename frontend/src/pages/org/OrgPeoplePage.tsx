import { useState } from "react";
import { UserPlus } from "lucide-react";
import { AddPersonModal, LinkModal, PeopleTable } from "../../components/people";
import { LoadState, PageHeader } from "../../components/ui";
import { api, type PasswordLink, type User } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { useLoad } from "../../lib/useLoad";

export default function OrgPeoplePage() {
  const { user } = useAuth();
  const url = `/api/v1/organizations/${user!.organization_id}/admins`;
  const { data, error, reload } = useLoad(() => api<User[]>(url), [url]);
  const [adding, setAdding] = useState(false);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  return (
    <>
      <PageHeader title="Administrators" subtitle="They manage your locations, kiosks and billing. Principals are listed on each location's page." actions={<button className="btn-primary" onClick={() => setAdding(true)}><UserPlus className="h-4 w-4" /> Add administrator</button>} />
      <div className="card"><LoadState data={data} error={error} onRetry={reload} />{data && <PeopleTable people={data} manageable={["ORG_ADMIN"]} onChanged={reload} />}</div>
      {adding && <AddPersonModal title="Add an administrator" explain="They get the same access as you. Nobody at this level sees student records." url={url} onClose={() => setAdding(false)} onSaved={(l, name) => { setAdding(false); void reload(); if (l) setLink({ link: l, name }); }} />}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
    </>
  );
}
