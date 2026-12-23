"use client";
import { useEffect, useState } from "react";
import { authenticatedRequest } from "@/lib/auth";
import type { ComplaintInput } from "@/lib/complaints";
import { privateFile } from "@/lib/community";
import { DepartmentGuidance } from "./responsibilities";
type Analysis = {
  analysis_id?: string;
  category: ComplaintInput["category"];
  suggested_priority: string;
  observations: string;
  uncertainty: string;
  recommended_department?: { name: string; city: string };
  sources?: { id: string; title: string; url: string }[];
};
type Candidate = {
  id: string;
  category: string;
  status: string;
  similarity: number;
  approximate_distance_m: number;
  explanation: string;
};
export function DraftIntelligence({
  getData,
  onCategory,
  onAnalysis,
  photo,
}: {
  getData: () => ComplaintInput;
  onCategory: (category: ComplaintInput["category"]) => void;
  photo?: File;
  onAnalysis: (id: string) => void;
}) {
  const [config, setConfig] = useState<{
    generation: boolean;
    embeddings: boolean;
  }>();
  const [analysis, setAnalysis] = useState<Analysis>();
  const [duplicates, setDuplicates] = useState<{
    items: Candidate[];
    warnings: string[];
  }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    authenticatedRequest<{ generation: boolean; embeddings: boolean }>(
      "ai/config",
    )
      .then((value) => {
        if (active) setConfig(value);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  async function analyze(image = false) {
    setBusy(true);
    setError("");
    try {
      const data = { ...getData() };
      delete data.analysis_id;
      const result: Analysis =
        image && photo
          ? await (await privateFile("ai/analyze-image", photo)).json()
          : await authenticatedRequest("ai/classify", data, undefined, 180000);
      setAnalysis(result);
      if (result.analysis_id) onAnalysis(result.analysis_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Analysis unavailable.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="analysis-panel">
      <h2>Review intelligence</h2>
      <DepartmentGuidance key={getData().category} getData={getData} />
      <p className="hint">
        Suggestions are editable and are not verified emergencies or official
        department decisions. Reports are never automatically merged.
      </p>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      {config?.generation ? (
        <>
          <p className="hint">
            Choosing analysis sends the draft text or selected photograph to
            Google Gemini. Private image metadata is removed first.
          </p>
          <div className="complaint-actions">
            <button type="button" disabled={busy} onClick={() => analyze()}>
              Analyze draft
            </button>
            {photo && (
              <button
                type="button"
                disabled={busy}
                onClick={() => analyze(true)}
              >
                Analyze first photograph
              </button>
            )}
          </div>
        </>
      ) : (
        <p>
          Smart suggestions are unavailable. You can submit your own
          description and category.
        </p>
      )}
      {analysis && (
        <article className="source-card">
          <h3>Suggested category: {analysis.category.replaceAll("_", " ")}</h3>
          <p>
            Suggested priority: {analysis.suggested_priority} (not
            administrator-approved)
          </p>
          <p>{analysis.observations}</p>
          <p>
            <strong>Uncertainty:</strong> {analysis.uncertainty}
          </p>
          {analysis.recommended_department && (
            <p>
              Possible department: {analysis.recommended_department.name} ·{" "}
              {analysis.recommended_department.city}
            </p>
          )}
          {analysis.sources?.map((source) => (
            <p key={source.id}>
              <a href={source.url} target="_blank" rel="noopener noreferrer">
                {source.title}
              </a>
            </p>
          ))}
          <button
            type="button"
            onClick={() => {
              onCategory(analysis.category);
              setDuplicates(undefined);
            }}
          >
            Use suggested category
          </button>
        </article>
      )}
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            const data = { ...getData() };
            delete data.analysis_id;
            setDuplicates(
              await authenticatedRequest(
                "ai/detect-duplicates",
                data,
                undefined,
                180000,
              ),
            );
          } catch (e) {
            setError(
              e instanceof Error ? e.message : "Duplicate search unavailable.",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        Check nearby related reports
      </button>
      {busy && <p role="status">Processing…</p>}
      {duplicates && (
        <>
          {duplicates.warnings.map((item) => (
            <p key={item} role="status">
              {item}
            </p>
          ))}
          {duplicates.items.length === 0 &&
            duplicates.warnings.length === 0 && (
              <p>No potential related reports matched this search.</p>
            )}
          <ul>
            {duplicates.items.map((item) => (
              <li key={item.id}>
                <p>
                  {item.category} · {item.status} · approximately{" "}
                  {item.approximate_distance_m} m away
                </p>
                <p>
                  Similarity score {item.similarity}; {item.explanation}
                </p>
                <code>{item.id}</code>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
