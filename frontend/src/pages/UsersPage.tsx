import { useState } from "react";
import { UserPlus } from "lucide-react";
import { AddPersonModal, LinkModal, PeopleTable } from "../components/people";
import { LoadState, PageHeader } from "../components/ui";
import { api, type PasswordLink, type Role, type User } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useLoad } from "../lib/useLoad";

export default function UsersPage() {
  const { schoolId, user } = useAuth();
  const { data, error, reload } = useLoad(() => api<User[]>("/api/v1/users"), [schoolId]);
  const [adding, setAdding] = useState(false);
  const [link, setLink] = useState<{ link: PasswordLink; name: string } | null>(null);
  const manageable: Role[] = user?.role === "PRINCIPAL" ? ["TEACHER", "SCHOOL_ADMIN", "PRINCIPAL"] : ["TEACHER"];
  return (
    <>
      <PageHeader title="Staff" subtitle="Teachers, administrators and principals of your school." actions={<button className="btn-primary" onClick={() => setAdding(true)}><UserPlus className="h-4 w-4" /> Add staff</button>} />
      <div className="card"><LoadState data={data} error={error} onRetry={reload} />{data && <PeopleTable people={data} manageable={manageable} onChanged={reload} />}</div>
      {adding && <AddPersonModal title="Add staff" roles={manageable} url="/api/v1/users" onClose={() => setAdding(false)} onSaved={(l, name) => { setAdding(false); void reload(); if (l) setLink({ link: l, name }); }} />}
      {link && <LinkModal {...link} onClose={() => setLink(null)} />}
    </>
  );
}
