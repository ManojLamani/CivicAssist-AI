"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { authenticatedRequest } from "@/lib/auth";
import {
  categories,
  type ComplaintInput,
  type Department,
} from "@/lib/complaints";

type Mapping = {
  name: string;
  city: string;
  category: keyof typeof categories;
  scope: string;
  chunk_id?: string;
  reference_only?: boolean;
  title: string;
  url: string;
  page: number | null;
  version: number;
};
type Review = Mapping & { revision: string; current: boolean };

function Reference({ item }: { item: Mapping }) {
  return (
    <article className="source-card">
      <strong>
        {categories[item.category]} · {item.name}, {item.city}
      </strong>
      {item.reference_only && <p className="hint">City-level reference only</p>}
      <p>{item.scope}</p>
      <a href={item.url} target="_blank" rel="noopener noreferrer">
        {item.title}
      </a>
      <span>
        {" "}
        · v{item.version}
        {item.page ? " · p. " + item.page : ""}
      </span>
    </article>
  );
}

export function DepartmentGuidance({
  getData,
}: {
  getData: () => ComplaintInput;
}) {
  const [items, setItems] = useState<Mapping[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div>
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          setItems(undefined);
          try {
            setItems(
              await authenticatedRequest(
                "departments/responsibilities?category=" + getData().category,
              ),
            );
          } catch {
            setError(
              "Could not load department guidance. You can still submit.",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Checking…" : "Check department guidance"}
      </button>
      {error && <p role="alert">{error}</p>}
      {items && (
        <p role="status">
          {items.length
            ? "Review the city and service scope. Staff confirm the assignment."
            : "No reviewed department guidance for this category yet."}
        </p>
      )}
      {items?.map((item, i) => (
        <Reference item={item} key={i} />
      ))}
    </div>
  );
}

export function ResponsibilityEditor({
  department,
}: {
  department: Department;
}) {
  const path = "admin/departments/" + department.id + "/responsibilities";
  const [items, setItems] = useState<Review[]>();
  const [category, setCategory] = useState<keyof typeof categories>("roads");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const current = items?.find((item) => item.category === category);
  useEffect(() => {
    let active = true;
    authenticatedRequest<Review[]>(path)
      .then((rows) => {
        if (active) setItems(rows);
      })
      .catch(() => {
        if (active) setError("Could not load responsibilities.");
      });
    return () => {
      active = false;
    };
  }, [path, refresh]);
  async function save(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setItems(undefined);
      setRefresh((v) => v + 1);
    } catch {
      setError(
        "Check the passage and refresh the department before trying again.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <details>
      <summary>Review responsibilities for {department.name}</summary>
      <p>
        Use the <Link href="/admin/evaluation">passage inspector</Link> to
        verify the service and city. Save only the scope supported by the
        passage.
      </p>
      {error && <p role="alert">{error}</p>}
      {items?.map((item) => (
        <div key={item.revision}>
          <Reference item={item} />
          {!item.current && (
            <p role="status">Hidden until you review a current source.</p>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              save(() =>
                authenticatedRequest(
                  path + "/" + item.category + "?revision=" + item.revision,
                  undefined,
                  "DELETE",
                ),
              )
            }
          >
            Remove {categories[item.category]}
          </button>
        </div>
      ))}
      <form
        key={current?.revision ?? category}
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          save(() =>
            authenticatedRequest(path, {
              category,
              scope: data.get("scope"),
              chunk_id: data.get("chunk"),
              expected_revision: current?.revision ?? null,
            }),
          );
        }}
      >
        <fieldset disabled={!items || busy}>
          <label>
            Service category
            <select
              value={category}
              onChange={(e) =>
                setCategory(e.target.value as keyof typeof categories)
              }
            >
              {Object.entries(categories).map(([value, label]) => (
                <option value={value} key={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Official passage UUID
            <input
              name="chunk"
              required
              minLength={36}
              maxLength={36}
              defaultValue={current?.current ? current.chunk_id : ""}
            />
          </label>
          <label>
            Service scope
            <textarea
              name="scope"
              required
              minLength={5}
              maxLength={300}
              defaultValue={current?.scope}
            />
          </label>
          <button>
            {current ? "Update reviewed scope" : "Save reviewed scope"}
          </button>
        </fieldset>
      </form>
    </details>
  );
}
