"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { authenticatedRequest, useAuth } from "@/lib/auth";
export default function Page() {
  const session = useAuth((s) => s.session);
  const [text, setText] = useState(
    '[{"question":"Your reviewed civic question","relevant_ids":["current-chunk-uuid"]}]',
  );
  const [result, setResult] = useState<unknown>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [documentId, setDocumentId] = useState("");
  const [chunks, setChunks] = useState<
    { id: string; page: number | null; text: string }[]
  >([]);
  const [history, setHistory] = useState<
    { id: string; created_at: string; result: unknown; gold_cases: unknown }[]
  >([]);
  useEffect(() => {
    if (session?.user.role_name !== "administrator") return;
    let active = true;
    authenticatedRequest<typeof history>("knowledge/evaluations")
      .then((rows) => {
        if (active) setHistory(rows);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [session?.id, session?.user.role_name, result]);
  if (!session || session.user.role_name !== "administrator")
    return (
      <section className="account-panel">
        <h1>Administrator access is required.</h1>
        <Link href="/account">Back to account</Link>
      </section>
    );
  return (
    <section className="workspace">
      <p className="eyebrow">RETRIEVAL LAB</p>
      <h1>Measure, then improve.</h1>
      <p>
        Use human-reviewed questions and relevant chunk IDs from authentic
        documents. Results compare keyword, dense, hybrid, and reranked
        retrieval. No benchmark accuracy is assumed.
      </p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setError("");
          try {
            if (!/^[0-9a-f-]{36}$/i.test(documentId))
              throw new Error(
                "Enter a document UUID from the knowledge register.",
              );
            setChunks(
              await authenticatedRequest(
                `knowledge/documents/${documentId}/chunks`,
              ),
            );
          } catch (error) {
            setError(
              error instanceof Error ? error.message : "Could not read chunks.",
            );
          }
        }}
      >
        <label>
          Document UUID
          <input
            required
            value={documentId}
            onChange={(e) => setDocumentId(e.target.value)}
          />
        </label>
        <button>Inspect current chunks</button>
      </form>
      <details>
        <summary>Current chunks ({chunks.length})</summary>
        {chunks.map((chunk) => (
          <article className="source-card" key={chunk.id}>
            <code>{chunk.id}</code>
            <p>Page {chunk.page ?? "not applicable"}</p>
            <p>{chunk.text}</p>
          </article>
        ))}
      </details>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            const cases = JSON.parse(text);
            setResult(
              await authenticatedRequest(
                "knowledge/evaluate",
                { cases, k: 5 },
                undefined,
                180000,
              ),
            );
          } catch (error) {
            setError(
              error instanceof Error ? error.message : "Evaluation failed.",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          Reviewed gold cases (JSON array)
          <textarea
            rows={9}
            value={text}
            onChange={(e) => setText(e.target.value)}
            required
            maxLength={100000}
          />
        </label>
        <button disabled={busy}>
          {busy ? "Evaluating…" : "Compare retrieval modes"}
        </button>
      </form>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {result !== undefined && (
        <>
          <h2>Measured results</h2>
          <pre className="evaluation-output">
            {JSON.stringify(result, null, 2)}
          </pre>
          <button
            onClick={() => {
              const url = URL.createObjectURL(
                new Blob([JSON.stringify(result, null, 2)], {
                  type: "application/json",
                }),
              );
              const link = document.createElement("a");
              link.href = url;
              link.download = "retrieval-evaluation.json";
              link.click();
              URL.revokeObjectURL(url);
            }}
          >
            Export result JSON
          </button>
        </>
      )}
      <h2>Saved evaluations</h2>
      {history.map((run) => (
        <details key={run.id}>
          <summary>{new Date(run.created_at).toLocaleString()}</summary>
          <pre className="evaluation-output">
            {JSON.stringify(
              { result: run.result, gold_cases: run.gold_cases },
              null,
              2,
            )}
          </pre>
        </details>
      ))}
    </section>
  );
}
