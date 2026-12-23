"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useAuth } from "@/lib/auth";
import {
  categories,
  complaintSchema,
  submitComplaint,
  type ComplaintInput,
  type Receipt,
} from "@/lib/complaints";
import { privateFile } from "@/lib/community";
import { VoiceInput } from "@/components/voice-input";
import { DraftIntelligence } from "@/components/draft-intelligence";
const CityMap = dynamic(() => import("@/components/city-map"), {
  ssr: false,
  loading: () => <p>Loading location picker…</p>,
});

export default function Page() {
  const session = useAuth((s) => s.session);
  if (!session)
    return (
      <section className="account-panel">
        <h1>Sign in to report an issue.</h1>
        <Link href="/login">Sign in</Link>
      </section>
    );
  if (session.user.role_name !== "citizen")
    return (
      <section className="account-panel">
        <h1>A citizen account is required.</h1>
        <Link href="/account">Back to account</Link>
      </section>
    );
  return <ComplaintForm key={session.id} />;
}

function ComplaintForm() {
  const [step, setStep] = useState(1);
  const [receipt, setReceipt] = useState<Receipt>();
  const [files, setFiles] = useState<File[]>([]);
  const [notice, setNotice] = useState("");
  const pending = useRef(false);
  const draft = useRef<{ signature: string; id: string } | null>(null);
  const {
    register,
    handleSubmit,
    trigger,
    getValues,
    setValue,
    watch,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<ComplaintInput>({
    resolver: zodResolver(complaintSchema),
    defaultValues: {
      title: "",
      description: "",
      category: "other",
      location: "",
    },
  });
  const selectedCategory = watch("category");
  const lat = watch("latitude"),
    lon = watch("longitude");
  async function submit(data: ComplaintInput) {
    if (pending.current) return;
    pending.current = true;
    const signature = JSON.stringify(data);
    if (draft.current?.signature !== signature)
      draft.current = { signature, id: crypto.randomUUID() };
    try {
      const saved = await submitComplaint(data, draft.current.id);
      for (const file of files) {
        try {
          await privateFile(
            `complaints/${saved.id}/attachments?purpose=evidence`,
            file,
          );
        } catch {
          setNotice(
            "Report saved. Some photographs could not be uploaded; retry from the tracking page.",
          );
          break;
        }
      }
      setReceipt(saved);
    } catch (error) {
      setError("root", {
        message:
          error instanceof Error ? error.message : "Could not submit report.",
      });
    } finally {
      pending.current = false;
    }
  }
  if (receipt)
    return (
      <section className="account-panel">
        <p className="eyebrow">REPORT SAVED</p>
        <h1>Your complaint is submitted.</h1>
        <p className="receipt-id">{receipt.id}</p>
        <h2>{receipt.title}</h2>
        <p>{receipt.location}</p>
        {notice && <p role="alert">{notice}</p>}
        <p className="hint">
          Saved in CivicAssist. Government delivery is not connected.
        </p>
        <Link className="button" href={`/complaints/${receipt.id}`}>
          Track complaint and evidence
        </Link>
        <p>
          <Link href="/dashboard">Return to city view</Link>
        </p>
      </section>
    );
  return (
    <section className="account-panel">
      <p className="eyebrow">CITIZEN REPORT / STEP {step} OF 3</p>
      <h1>Make the issue visible.</h1>
      <p>Describe it, locate it, then review your report.</p>
      {notice && <p role="status">{notice}</p>}
      <form
        noValidate
        onSubmit={(event) => {
          if (step !== 3) {
            event.preventDefault();
            setNotice(
              "Use Continue to review the full report before submitting.",
            );
            return;
          }
          void handleSubmit(submit)(event);
        }}
      >
        <fieldset disabled={isSubmitting}>
          <section hidden={step !== 1}>
            <h2>1. Describe the issue</h2>
            <label htmlFor="title">Issue title</label>
            <input id="title" maxLength={160} {...register("title")} />
            {errors.title && (
              <p role="alert" className="field-error">
                {errors.title.message}
              </p>
            )}
            <label htmlFor="description">What needs attention?</label>
            <textarea
              id="description"
              rows={5}
              maxLength={5000}
              {...register("description")}
            />
            {errors.description && (
              <p role="alert" className="field-error">
                {errors.description.message}
              </p>
            )}
            <label htmlFor="category">Category</label>
            <select id="category" {...register("category")}>
              {Object.entries(categories).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
            <p className="hint">
              Choose the category yourself. Suggestions, when enabled, remain
              editable.
            </p>
            {step === 1 && (
              <VoiceInput
                onText={(text) =>
                  setValue(
                    "description",
                    `${getValues("description")} ${text}`.trim().slice(0, 5000),
                  )
                }
              />
            )}
          </section>
          <section hidden={step !== 2}>
            <h2>2. Location and photographs</h2>
            <label htmlFor="location">Street, area or landmark</label>
            <input id="location" maxLength={500} {...register("location")} />
            {errors.location && (
              <p role="alert" className="field-error">
                {errors.location.message}
              </p>
            )}
            <div className="filter-row">
              <label>
                Latitude
                <input
                  type="number"
                  step="any"
                  {...register("latitude", {
                    setValueAs: (value) =>
                      value === "" ? undefined : Number(value),
                  })}
                />
              </label>
              <label>
                Longitude
                <input
                  type="number"
                  step="any"
                  {...register("longitude", {
                    setValueAs: (value) =>
                      value === "" ? undefined : Number(value),
                  })}
                />
              </label>
            </div>
            {errors.latitude && (
              <p role="alert" className="field-error">
                {errors.latitude.message}
              </p>
            )}
            {errors.longitude && (
              <p role="alert" className="field-error">
                {errors.longitude.message}
              </p>
            )}
            <button
              type="button"
              onClick={() => {
                if (!navigator.geolocation) {
                  setNotice("Geolocation is unavailable; select the map.");
                  return;
                }
                navigator.geolocation.getCurrentPosition(
                  (p) => {
                    setValue("latitude", p.coords.latitude);
                    setValue("longitude", p.coords.longitude);
                  },
                  () =>
                    setNotice(
                      "Location permission unavailable. Click the map or enter coordinates.",
                    ),
                );
              }}
            >
              Use my location
            </button>
            <p className="hint">
              Click to set coordinates. Exact locations stay private; shared
              markers show approximate areas.
            </p>
            {step === 2 && (
              <CityMap
                selected={
                  typeof lat === "number" &&
                  Number.isFinite(lat) &&
                  typeof lon === "number" &&
                  Number.isFinite(lon)
                    ? [lat, lon]
                    : undefined
                }
                center={
                  typeof lat === "number" &&
                  Number.isFinite(lat) &&
                  typeof lon === "number" &&
                  Number.isFinite(lon)
                    ? [lat, lon]
                    : undefined
                }
                onPick={(latitude, longitude) => {
                  setValue("latitude", Number(latitude.toFixed(6)));
                  setValue("longitude", Number(longitude.toFixed(6)));
                }}
              />
            )}
            <label>
              Photographs (up to five)
              <input
                type="file"
                multiple
                accept="image/jpeg,image/png,image/webp"
                onChange={(e) => {
                  const chosen = Array.from(e.target.files ?? []);
                  if (
                    chosen.length > 5 ||
                    chosen.some((f) => f.size > 8 * 1024 * 1024)
                  ) {
                    setNotice(
                      "Choose at most five photographs, each 8 MB or smaller.",
                    );
                    setFiles([]);
                  } else {
                    setFiles(chosen);
                    setNotice("");
                  }
                }}
              />
            </label>
            <p className="hint">
              {files.length} photographs selected. Images are saved privately
              and stripped of metadata.
            </p>
          </section>
          <section hidden={step !== 3}>
            <h2>3. Review and submit</h2>
            <h3>{getValues("title")}</h3>
            <p className="complaint-description">{getValues("description")}</p>
            <p>
              {categories[selectedCategory]} · {getValues("location")}
            </p>
            <p>
              Coordinates: {lat ?? "not provided"}, {lon ?? "not provided"}.{" "}
              {files.length} photographs.
            </p>
            <p className="hint">
              This creates an independent CivicAssist report, not an official
              government complaint.
            </p>
          </section>
          {step === 3 && (
            <DraftIntelligence
              getData={getValues}
              photo={files[0]}
              onCategory={(category) => setValue("category", category)}
              onAnalysis={(id) => setValue("analysis_id", id)}
            />
          )}
          {errors.root && (
            <p role="alert" className="form-error">
              {errors.root.message}
            </p>
          )}
          <div className="complaint-actions">
            {step > 1 && (
              <button
                type="button"
                onClick={() => {
                  setValue("analysis_id", undefined);
                  setStep((v) => v - 1);
                }}
              >
                Back
              </button>
            )}
            {step < 3 ? (
              <button
                type="button"
                onClick={async (event) => {
                  event.preventDefault();
                  if (step === 2 && (lat == null || lon == null)) {
                    setNotice(
                      "Choose the issue location on the map or enter both coordinates.",
                    );
                    return;
                  }
                  setNotice("");
                  if (
                    await trigger(
                      step === 1
                        ? ["title", "description", "category"]
                        : ["location", "latitude", "longitude"],
                    )
                  )
                    setStep((v) => v + 1);
                }}
              >
                Continue
              </button>
            ) : (
              <button type="submit">
                {isSubmitting ? "Saving…" : "Submit complaint"}
              </button>
            )}
          </div>
        </fieldset>
      </form>
      <Link href="/dashboard">Back to city view</Link>
    </section>
  );
}
