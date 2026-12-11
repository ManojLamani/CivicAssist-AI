"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ApiError, authenticatedRequest } from "@/lib/auth";
import { categories, type Receipt } from "@/lib/complaints";
type Candidate = {
  id: string;
  category: string;
  status: string;
  similarity: number;
  explanation: string;
};
export function ReviewPanel({
  complaint,
  onSaved,
}: {
  complaint: Receipt;
  onSaved: () => void;
}) {
  const [guidance, setGuidance] = useState<{
    suggested_priority: string;
    reasons: string[];
    note: string;
  }>();
  useEffect(() => {
    let active = true;
    authenticatedRequest<typeof guidance>(
      `complaints/${complaint.id}/priority-guidance`,
    )
      .then((value) => {
        if (active) setGuidance(value);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [complaint.id]);
  const [candidates, setCandidates] = useState<Candidate[]>([]),
    [warnings, setWarnings] = useState<string[]>([]),
    [error, setError] = useState(""),
    [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function mutate(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError("");
    try {
      await action();
      setMessage(success);
      onSaved();
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 409
          ? "This report changed. Refresh and review."
          : e instanceof Error
            ? e.message
            : "Could not save review.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <h2>Administrator review</h2>
      <p className="hint">
        Category and priority are human decisions. Priority is not an official
        emergency assessment.
      </p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
      {guidance && Array.isArray(guidance.reasons) && (
        <details className="source-card">
          <summary>Rule suggestion: {guidance.suggested_priority}</summary>
          {guidance.reasons.map((reason) => (
            <p key={reason}>{reason}</p>
          ))}
          <p>{guidance.note}</p>
        </details>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          mutate(
            () =>
              authenticatedRequest(
                `admin/complaints/${complaint.id}/review`,
                {
                  expected_category: complaint.category,
                  expected_priority: complaint.approved_priority ?? null,
                  category: String(data.get("category")),
                  priority: String(data.get("priority")),
                  note: String(data.get("note")),
                },
                "PATCH",
              ),
            "Classification reviewed.",
          );
        }}
      >
        <fieldset disabled={busy}>
          <label>
            Reviewed category
            <select name="category" defaultValue={complaint.category}>
              {Object.entries(categories).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Reviewed priority
            <select
              name="priority"
              defaultValue={complaint.approved_priority ?? "normal"}
            >
              {["low", "normal", "high"].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <label>
            Reason (visible to citizen)
            <textarea name="note" required minLength={5} maxLength={1000} />
          </label>
          <button>Save review</button>
        </fieldset>
      </form>
      <h2>Related report review</h2>
      <button
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            const result = await authenticatedRequest<{
              items: Candidate[];
              warnings: string[];
            }>(
              `admin/complaints/${complaint.id}/duplicates/suggestions`,
              undefined,
              undefined,
              180000,
            );
            setCandidates(result.items);
            setWarnings(result.warnings);
          } catch (e) {
            setError(e instanceof Error ? e.message : "Search unavailable.");
          } finally {
            setBusy(false);
          }
        }}
      >
        Find potential duplicates
      </button>
      {warnings.map((text) => (
        <p key={text} role="status">
          {text}
        </p>
      ))}
      <ul>
        {candidates.map((item) => (
          <li key={item.id}>
            <Link href={`/admin/complaints/${item.id}`}>{item.id}</Link>
            <p>
              {item.category} · {item.status} · similarity {item.similarity}
            </p>
            <p>{item.explanation}</p>
          </li>
        ))}
      </ul>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          mutate(
            () =>
              authenticatedRequest(
                `admin/complaints/${complaint.id}/duplicates`,
                {
                  related_id: String(data.get("related_id")),
                  note: String(data.get("note")),
                },
              ),
            "Duplicate relationship confirmed. Both original reports remain separate.",
          );
        }}
      >
        <fieldset disabled={busy}>
          <label>
            Related complaint UUID
            <input name="related_id" required />
          </label>
          <label>
            Review explanation (visible to citizens)
            <textarea name="note" required minLength={5} maxLength={1000} />
          </label>
          <button>Confirm relationship</button>
        </fieldset>
      </form>
    </section>
  );
}
