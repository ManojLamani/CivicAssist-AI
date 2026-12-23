"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { authenticatedRequest, useAuth } from "@/lib/auth";
type Event = {
  id: string;
  actor_id: string;
  action: string;
  subject_id: string;
  detail: string;
  created_at: string;
};
export default function Page() {
  const session = useAuth((s) => s.session);
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState<Event[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (session?.user.role_name !== "administrator") return;
    let active = true;
    setBusy(true);
    setRows([]);
    setError("");
    authenticatedRequest<Event[]>(`admin/audit?offset=${offset}`)
      .then((data) => {
        if (active) setRows(data);
      })
      .catch((error) => {
        if (active) setError(error.message);
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [session?.id, session?.user.role_name, offset]);
  if (!session || session.user.role_name !== "administrator")
    return (
      <section className="account-panel">
        <h1>Administrator access is required.</h1>
        <Link href="/account">Back to account</Link>
      </section>
    );
  return (
    <section className="workspace">
      <p className="eyebrow">ACCOUNTABILITY</p>
      <h1>Activity audit.</h1>
      <p>
        Append-only records of saved complaint and administration actions. Times
        use your device locale.
      </p>
      {busy && <p role="status">Loading activity…</p>}
      {error && <p role="alert">{error}</p>}
      <ol className="complaint-list">
        {rows.map((row) => (
          <li key={row.id}>
            <strong>{row.action}</strong>
            <p>{row.detail}</p>
            <p className="hint">
              Actor: {row.actor_id}
              <br />
              Subject: {row.subject_id}
              <br />
              {new Date(row.created_at).toLocaleString()}
            </p>
          </li>
        ))}
      </ol>
      {!busy && !error && !rows.length && <p>No activity on this page.</p>}
      <div className="complaint-actions">
        <button
          disabled={busy || offset === 0}
          onClick={() => setOffset((n) => Math.max(0, n - 50))}
        >
          Previous
        </button>
        <button
          disabled={busy || rows.length < 50}
          onClick={() => setOffset((n) => n + 50)}
        >
          Next
        </button>
      </div>
    </section>
  );
}
