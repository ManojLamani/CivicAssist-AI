"use client";

import Link from "next/link";
import { ResponsibilityEditor } from "./responsibilities";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useAuth } from "@/lib/auth";
import { departmentSchema, listManagedDepartments, saveDepartment, type DepartmentInput, type ManagedDepartment } from "@/lib/departments";

function DepartmentForm({ original, onSaved, onCancel, onBusyChange }: {
  original?: ManagedDepartment; onSaved: (department: ManagedDepartment) => void;
  onCancel: () => void; onBusyChange: (busy: boolean) => void;
}) {
  const pending = useRef(false);
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm<DepartmentInput>({
    resolver: zodResolver(departmentSchema),
    defaultValues: original ?? { name: "", city: "", is_active: true },
  });
  async function submit(input: DepartmentInput) {
    if (pending.current) return;
    pending.current = true; onBusyChange(true);
    try { onSaved(await saveDepartment(input, original)); }
    catch (error) { setError("root", { message: error instanceof Error ? error.message : "Could not save department." }); }
    finally { pending.current = false; onBusyChange(false); }
  }
  return <form noValidate onSubmit={handleSubmit(submit)} aria-label={original ? "Edit department" : "Create department"}>
    <h2>{original ? "Edit department" : "Create department"}</h2>
    <fieldset disabled={isSubmitting}>
      <div className="field"><label htmlFor="department-name">Department name</label>
        <input id="department-name" maxLength={160} {...register("name")} aria-invalid={!!errors.name} aria-describedby={errors.name ? "department-name-error" : undefined} />
        {errors.name && <p id="department-name-error" className="field-error" role="alert">{errors.name.message}</p>}
      </div>
      <div className="field"><label htmlFor="department-city">City</label>
        <input id="department-city" maxLength={100} {...register("city")} aria-invalid={!!errors.city} aria-describedby={errors.city ? "department-city-error" : undefined} />
        {errors.city && <p id="department-city-error" className="field-error" role="alert">{errors.city.message}</p>}
      </div>
      <div className="field"><label className="checkbox-label" htmlFor="department-active">
        <input id="department-active" type="checkbox" {...register("is_active")} aria-describedby="department-active-help" />Active
      </label><p id="department-active-help" className="hint">Inactive departments stay on existing complaints but are unavailable for assignment and operator work. Reactivating restores access for existing operators.</p></div>
      {errors.root && <p className="form-error" role="alert">{errors.root.message}</p>}
      <button type="submit" aria-busy={isSubmitting}>{isSubmitting ? "Saving…" : "Save department"}</button>
      {original && <button type="button" onClick={onCancel}>Cancel editing</button>}
    </fieldset>
  </form>;
}

export function DepartmentManager() {
  const session = useAuth(state => state.session);
  const sessionId = session?.id;
  const [refresh, setRefresh] = useState(0);
  const key = `${sessionId}:${refresh}`;
  const [result, setResult] = useState<{ key: string; items?: ManagedDepartment[]; error?: string; message?: string } | null>(null);
  const [editing, setEditing] = useState<{ key: string; department: ManagedDepartment }>();
  const [formVersion, setFormVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    listManagedDepartments().then(items => { if (active) setResult({ key, items }); })
      .catch(error => { if (active) setResult({ key, error: error instanceof Error ? error.message : "Could not load departments." }); });
    return () => { active = false; };
  }, [sessionId, refresh, key]);

  if (!session) return <section className="account-panel"><h1>Sign in to manage departments.</h1><Link href="/login">Sign in</Link></section>;
  if (session.user.role_name !== "administrator") return <section className="account-panel"><h1>Administrator access is required.</h1><Link href="/account">Back to account</Link></section>;
  const current = result?.key === key ? result : null;
  const selected = editing?.key === key ? editing.department : undefined;
  function saved(department: ManagedDepartment) {
    if (useAuth.getState().session?.id !== sessionId) return;
    setResult(previous => previous?.key === key && previous.items ? {
      key, items: [...previous.items.filter(item => item.id !== department.id), department]
        .sort((a, b) => a.city.localeCompare(b.city) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id)),
      message: "Department saved.",
    } : previous);
    setEditing(undefined); setFormVersion(value => value + 1);
  }
  return <section className="account-panel">
    <p className="eyebrow">ADMINISTRATION</p><h1>Departments.</h1>
    <div className="complaint-actions"><Link href="/account">Back to account</Link>
      <button disabled={!current || busy} onClick={() => { setEditing(undefined); setRefresh(value => value + 1); }}>Refresh</button></div>
    {!current && <p role="status">Loading departments…</p>}
    {current?.error && <p className="form-error" role="alert">{current.error}</p>}
    {current?.message && <p role="status">{current.message}</p>}
    {current?.items && <fieldset disabled={busy} aria-busy={busy} aria-label="Department management">
      <DepartmentForm key={`${sessionId}:${selected?.id ?? "new"}:${formVersion}:${refresh}`} original={selected} onSaved={saved} onBusyChange={setBusy} onCancel={() => setEditing(undefined)} />
      {selected?.is_active && <ResponsibilityEditor key={selected.id} department={selected} />}
      <h2>All departments</h2>
      {current.items.length === 0 ? <p>No departments have been created yet.</p> : <ul className="complaint-list">{current.items.map(item => <li key={item.id}>
        <strong>{item.name}</strong><p className="hint">{item.city} · {item.is_active ? "Active" : "Inactive"}</p>
        <button type="button" onClick={() => setEditing({ key, department: item })} aria-label={`Edit ${item.name}, ${item.city}`}>Edit</button>
      </li>)}</ul>}
    </fieldset>}
  </section>;
}
