import { useState, type FormEvent } from "react";
import { ErrorNote, Modal } from "./ui";

/** Permanent deletion: the user must type the exact name and re-enter their password. */
export function TypedDeleteModal({ open, title, warning, expected, onClose, onConfirm }: {
  open: boolean;
  title: string;
  warning: string;
  expected: string;
  onClose: () => void;
  onConfirm: (password: string) => Promise<string | null>; // resolves to an error message, or null on success
}) {
  const [typed, setTyped] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ready = typed === expected && password.length > 0;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(await onConfirm(password));
    setBusy(false);
  };

  return (
    <Modal open={open} onClose={onClose} title={title}>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-red-700">{warning}</p>
        <div>
          <label className="label" htmlFor="typed-confirm">Type <b>{expected}</b> to confirm</label>
          <input id="typed-confirm" className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        </div>
        <div>
          <label className="label" htmlFor="typed-password">Re-enter your password</label>
          <input id="typed-password" type="password" className="input" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </div>
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-danger" disabled={!ready || busy}>Delete permanently</button>
        </div>
      </form>
    </Modal>
  );
}
