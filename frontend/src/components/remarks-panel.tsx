"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { authenticatedRequest, useAuth } from "@/lib/auth";
type Remark = {
  id: string;
  kind: string;
  author_role: string;
  text: string;
  created_at: string;
};
export function RemarksPanel({ complaintId }: { complaintId: string }) {
  const session = useAuth((s) => s.session);
  const [related, setRelated] = useState<
    { related_id: string; note: string }[]
  >([]);
  const [items, setItems] = useState<Remark[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    Promise.all([
      authenticatedRequest<Remark[]>(`complaints/${complaintId}/comments`),
      authenticatedRequest<typeof related>(
        `complaints/${complaintId}/duplicates`,
      ),
    ])
      .then(([rows, links]) => {
        if (active) {
          setItems(rows);
          setRelated(links);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [complaintId, refresh]);
  return (
    <section>
      {related.length > 0 && (
        <>
          <h2>Reviewed related reports</h2>
          <ul>
            {related.map((row) => (
              <li key={row.related_id}>
                {session?.user.role_name === "administrator" ? (
                  <Link href={`/admin/complaints/${row.related_id}`}>
                    {row.related_id}
                  </Link>
                ) : (
                  <code>{row.related_id}</code>
                )}
                <p>{row.note}</p>
                <p className="hint">
                  Each report retains its own status. Other citizens’ report
                  details remain private.
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
      <h2>Remarks and information requests</h2>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <ol className="complaint-list">
        {items.map((item) => (
          <li key={item.id}>
            <strong>{item.kind.replaceAll("_", " ")}</strong>
            <p className="hint">
              {item.author_role.replaceAll("_", " ")} ·{" "}
              {new Date(item.created_at).toLocaleString()}
            </p>
            <p className="complaint-description">{item.text}</p>
          </li>
        ))}
      </ol>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const values = new FormData(e.currentTarget),
            form = e.currentTarget;
          setBusy(true);
          try {
            await authenticatedRequest(`complaints/${complaintId}/comments`, {
              text: String(values.get("text")),
              kind: String(values.get("kind") ?? "message"),
            });
            form.reset();
            setRefresh((v) => v + 1);
          } catch (error) {
            setError(
              error instanceof Error ? error.message : "Could not save remark.",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        <fieldset disabled={busy}>
          {session?.user.role_name !== "citizen" && (
            <label>
              Remark type
              <select name="kind">
                <option value="message">Citizen-visible remark</option>
                <option value="information_request">
                  Request additional information
                </option>
              </select>
            </label>
          )}
          <label>
            Message
            <textarea
              name="text"
              required
              minLength={1}
              maxLength={2000}
              rows={3}
            />
          </label>
          <p className="hint">
            Visible to the submitting citizen and authorized staff.
          </p>
          <button>{busy ? "Saving…" : "Post message"}</button>
        </fieldset>
      </form>
    </section>
  );
}
