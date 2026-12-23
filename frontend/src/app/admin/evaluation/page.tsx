"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { authenticatedRequest, useAuth } from "@/lib/auth";

type Scores = Record<string, number | null>;
type Result = {
  k: number;
  case_count: number;
  retrieval: Record<string, { metrics: Scores | null; warnings: string[] }>;
  generation_metrics: Scores;
  review_counts?: { answers: number; claims: number; citations: number };
};

function Metrics({ run }: { run: Result }) {
  const score = (value: number | null | undefined) =>
    value == null ? "—" : (100 * value).toFixed(1) + "%";
  const names = [
    "precision_at_k",
    "recall_at_k",
    "mrr",
    "ndcg",
    "context_precision",
    "context_recall",
  ];
  return (
    <>
      <p>
        {run.case_count} questions · Top {run.k} passages
      </p>
      <div style={{ overflowX: "auto" }}>
        <table className="review-table">
          <thead>
            <tr>
              <th>Method</th>
              <th>Precision</th>
              <th>Recall</th>
              <th>MRR</th>
              <th>NDCG</th>
              <th>Context precision</th>
              <th>Context recall</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(run.retrieval).map(([method, row]) => (
              <tr key={method}>
                <th scope="row">{method}</th>
                {names.map((key) => (
                  <td key={key}>{score(row.metrics?.[key])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {Object.entries(run.retrieval).map(
        ([name, row]) =>
          row.warnings.length > 0 && (
            <p key={name}>
              {name} · {row.warnings.join(" ")}
            </p>
          ),
      )}
      {run.review_counts?.answers ? (
        <>
          <h3>Reviewed answer quality</h3>
          <p>
            {run.review_counts.answers} answers · {run.review_counts.claims}{" "}
            claims · {run.review_counts.citations} citations
          </p>
          {Object.entries(run.generation_metrics).map(([name, value]) => (
            <p key={name}>
              {name.replaceAll("_", " ")} · <strong>{score(value)}</strong>
            </p>
          ))}
        </>
      ) : (
        <p>No reviewed answers in this run.</p>
      )}
    </>
  );
}
export default function Page() {
  const session = useAuth((s) => s.session);
  const [text, setText] = useState(
    '[{"question":"Your reviewed civic question","relevant_ids":["current-chunk-uuid"]}]',
  );
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [documentId, setDocumentId] = useState("");
  const [k, setK] = useState(3);
  const [chunks, setChunks] = useState<
    { id: string; page: number | null; text: string }[]
  >([]);
  const [history, setHistory] = useState<
    { id: string; created_at: string; result: Result; gold_cases: unknown }[]
  >([]);
  useEffect(() => {
    if (session?.user.role_name !== "administrator") return;
    let active = true;
    authenticatedRequest<typeof history>("knowledge/evaluations")
      .then((rows) => {
        if (active) setHistory(rows);
      })
      .catch(() => {
        if (active) setError("Could not load saved evaluations.");
      });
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
      <h1>Retrieval and answer quality</h1>
      <p>
        Use human-reviewed questions and relevant chunk IDs from authentic
        documents. Results compare keyword, dense, hybrid, and reranked
        retrieval. No benchmark accuracy is assumed.
      </p>
      <details>
        <summary>How to score an answer</summary>
        <p>
          Add a review to a case only after checking the actual answer against
          the sources. Remove personal information. Mark relevance once per
          answer, support once per factual claim in order, and accuracy once per
          cited passage. Use an empty citations object when there are no
          citations.
        </p>
        <pre className="evaluation-output">
          {JSON.stringify(
            {
              review: {
                answer: "Paste the reviewed answer",
                relevant: true,
                supported_claims: [true, false],
                citations: { "current-chunk-uuid": true },
              },
            },
            null,
            2,
          )}
        </pre>
      </details>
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
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setError("");
          setBusy(true);
          try {
            const dataset = await authenticatedRequest<{
              cases: unknown[];
              k: number;
            }>("knowledge/benchmark");
            setText(JSON.stringify(dataset.cases, null, 2));
            setK(dataset.k);
          } catch {
            setError(
              "Could not load the civic benchmark. Check that all catalog documents and reviewed passages are available.",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        Load civic benchmark
      </button>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            const cases = JSON.parse(text);
            setResult(
              await authenticatedRequest<Result>(
                "knowledge/evaluate",
                { cases, k },
                undefined,
                60 * 60 * 1000,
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
        <label>
          Passages per question
          <input
            type="number"
            min={1}
            max={20}
            required
            value={k || ""}
            onChange={(e) => setK(Number(e.target.value))}
          />
        </label>
        <p className="hint">
          CPU reranking can take several minutes per question. For a quick
          check, keep one or two cases. Leave this page open during a full run.
        </p>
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
          <Metrics run={result} />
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
          <Metrics run={run.result} />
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
