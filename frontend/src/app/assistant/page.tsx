"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { authenticatedRequest, useAuth } from "@/lib/auth";

type Source = {
  id: string;
  title: string;
  url: string;
  publisher: string;
  page: number | null;
  version: number;
  publication_date: string | null;
  source_updated_date?: string | null;
  text: string;
};
type Entry = { role: string; text: string; sources?: Source[] };
type Thread = { id: string; title: string };
type Answer = {
  conversation_id: string;
  answer: string;
  sources: Source[];
  mode: string;
  warnings: string[];
};
export default function Page() {
  const session = useAuth((s) => s.session);
  if (!session)
    return (
      <section className="account-panel">
        <h1>Know the next step.</h1>
        <p>Search government documents with traceable evidence.</p>
        <Link href="/login">Sign in</Link>
      </section>
    );
  return <Assistant key={session.id} sessionId={session.id} />;
}
function Assistant({ sessionId }: { sessionId: string }) {
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadId, setThreadId] = useState<string>();
  const [entries, setEntries] = useState<Entry[]>([]);
  const [question, setQuestion] = useState("");
  const [generate, setGenerate] = useState(false);
  const [generationAvailable, setGenerationAvailable] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  useEffect(() => {
    let active = true;
    authenticatedRequest<Thread[]>("assistant/conversations")
      .then((items) => {
        if (active) setThreads(items);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    let active = true;
    authenticatedRequest<{ generation: boolean }>("ai/config")
      .then((value) => {
        if (active) setGenerationAvailable(value.generation);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  async function ask(event: React.FormEvent) {
    event.preventDefault();
    if (busy || question.trim().length < 3) return;
    const text = question;
    setBusy(true);
    setError("");
    setWarnings([]);
    try {
      const result = await authenticatedRequest<Answer>(
        "assistant/chat",
        { question: text, conversation_id: threadId, generate },
        undefined,
        180000,
      );
      if (useAuth.getState().session?.id !== sessionId) return;
      setThreadId(result.conversation_id);
      setEntries((old) => [
        ...old,
        { role: "user", text },
        { role: "assistant", text: result.answer, sources: result.sources },
      ]);
      setWarnings(result.warnings);
      setQuestion("");
      setThreads(
        await authenticatedRequest<Thread[]>("assistant/conversations"),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Assistant unavailable.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="knowledge-workspace">
      <header className="workspace-heading">
        <div>
          <p className="eyebrow">CIVIC KNOWLEDGE / EVIDENCE FIRST</p>
          <h1>Know the next step.</h1>
          <p>Grounded passages, visible sources, and honest uncertainty.</p>
        </div>
        <button
          disabled={busy}
          onClick={() => {
            setThreadId(undefined);
            setEntries([]);
            setError("");
          }}
        >
          New question
        </button>
      </header>
      <div className="dashboard-layout">
        <section>
          {entries.length === 0 && (
            <div className="question-prompts">
              <h2>Start with a procedure</h2>
              {[
                "How can I report overflowing drainage?",
                "Which authority handles damaged roads?",
                "What is the documented grievance procedure?",
              ].map((text) => (
                <button key={text} onClick={() => setQuestion(text)}>
                  {text}
                </button>
              ))}
            </div>
          )}
          {entries.map((entry, index) => (
            <article
              key={index}
              className={
                entry.role === "user" ? "question-entry" : "answer-entry"
              }
            >
              <p className="eyebrow">
                {entry.role === "user"
                  ? "YOUR QUESTION"
                  : "DOCUMENT-BASED RESPONSE"}
              </p>
              <p className="complaint-description">{entry.text}</p>
              {entry.sources?.map((source) => (
                <details className="source-card" key={source.id}>
                  <summary>
                    {source.title} ·{" "}
                    {source.page ? `page ${source.page}` : "web page"}
                  </summary>
                  <p>
                    {source.publisher} · version {source.version} · publication
                    date {source.publication_date ?? "not provided"} · source
                    updated {source.source_updated_date ?? "not provided"}
                  </p>
                  <p className="complaint-description">{source.text}</p>
                  <a
                    href={source.url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Open source document
                  </a>
                </details>
              ))}
            </article>
          ))}
          {warnings.map((warning) => (
            <p key={warning} role="status" className="hint">
              {warning}
            </p>
          ))}
          {error && (
            <p role="alert" className="form-error">
              {error}
            </p>
          )}
          {generationAvailable && (
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={generate}
                onChange={(e) => setGenerate(e.target.checked)}
                disabled={busy}
              />
              Generate a grounded answer with Gemini
            </label>
          )}
          {generate && (
            <p className="hint">
              Your question and retrieved passages will be processed by Google
              Gemini.
            </p>
          )}
          <form onSubmit={ask}>
            <label htmlFor="civic-question">
              Your civic question (English, Hindi, or Kannada)
            </label>
            <textarea
              id="civic-question"
              required
              minLength={3}
              maxLength={2000}
              rows={3}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
            />
            <button disabled={busy}>
              {busy ? "Retrieving evidence…" : "Find guidance"}
            </button>
          </form>
          <p className="hint">
            This independent assistant cannot submit government complaints or
            verify that an old policy remains current. Follow-up questions use
            earlier user questions for context; previous generated answers are
            not authoritative sources.
          </p>
        </section>
        <aside className="activity-panel">
          <h2>Your questions</h2>
          {threads.length === 0 && <p>No saved conversations yet.</p>}
          <ul className="complaint-list">
            {threads.map((thread) => (
              <li key={thread.id}>
                <button
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const rows = await authenticatedRequest<Entry[]>(
                        `assistant/conversations/${thread.id}`,
                      );
                      if (useAuth.getState().session?.id === sessionId) {
                        setEntries(rows);
                        setThreadId(thread.id);
                      }
                    } catch (e) {
                      setError(
                        e instanceof Error
                          ? e.message
                          : "Could not open conversation.",
                      );
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {thread.title}
                </button>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </section>
  );
}
