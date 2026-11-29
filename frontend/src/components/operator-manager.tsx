"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useAuth, type User } from "@/lib/auth";
import { listManagedDepartments, type ManagedDepartment } from "@/lib/departments";
import { addOperator, listOperators, operatorSchema, removeOperator, type OperatorInput, type OperatorPage } from "@/lib/operators";

export function OperatorManager() {
  const session = useAuth(state => state.session);
  if (!session) return <section className="account-panel"><h1>Sign in to manage operators.</h1><Link href="/login">Sign in</Link></section>;
  if (session.user.role_name !== "administrator") return <section className="account-panel"><h1>Administrator access is required.</h1><Link href="/account">Back to account</Link></section>;
  return <OperatorWorkspace key={session.id} sessionId={session.id} />;
}

function OperatorWorkspace({ sessionId }: { sessionId: string }) {
  const [departmentId, setDepartmentId] = useState("");
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [message, setMessage] = useState("");
  const [actionError, setActionError] = useState("");
  const key = `${departmentId}:${offset}:${refresh}`;
  const [result, setResult] = useState<{ key: string; departments?: ManagedDepartment[]; page?: OperatorPage; error?: string } | null>(null);
  const { register, handleSubmit, reset, formState: { errors } } = useForm<OperatorInput>({
    resolver: zodResolver(operatorSchema), defaultValues: { email: "" },
  });
  useEffect(() => {
    let active = true;
    Promise.all([listManagedDepartments(), departmentId ? listOperators(departmentId, offset) : Promise.resolve(undefined)])
      .then(([departments, page]) => { if (active) setResult({ key, departments, page }); })
      .catch(error => { if (active) setResult({ key, error: error instanceof Error ? error.message : "Could not load operators." }); });
    return () => { active = false; };
  }, [departmentId, offset, refresh, key]);
  const current = result?.key === key ? result : null;
  const selected = current?.departments?.find(item => item.id === departmentId);

  async function mutate(action: () => Promise<unknown>, success: string) {
    if (pending.current) return;
    pending.current = true; setBusy(true); setActionError(""); setMessage("");
    try {
      await action();
      if (useAuth.getState().session?.id !== sessionId) return;
      reset(); setOffset(0); setRefresh(value => value + 1); setMessage(success);
    } catch (error) {
      if (useAuth.getState().session?.id === sessionId) setActionError(error instanceof Error ? error.message : "Could not save operator membership.");
    } finally { pending.current = false; setBusy(false); }
  }
  function remove(operator: User) {
    return mutate(() => removeOperator(departmentId, operator.id), "Operator removed from this department.");
  }
  return <section className="account-panel">
    <p className="eyebrow">ADMINISTRATION</p><h1>Department operators.</h1>
    <div className="complaint-actions"><Link href="/account">Back to account</Link>
      <button disabled={!current || busy} onClick={() => { setActionError(""); setMessage(""); setRefresh(value => value + 1); }}>Refresh</button></div>
    {message && <p role="status">{message}</p>}
    {actionError && <p role="alert" className="form-error">{actionError}</p>}
    {current?.error && <p role="alert" className="form-error">{current.error}</p>}
    {!current && <p role="status">Loading operators…</p>}
    <fieldset disabled={!current || busy} aria-busy={!current || busy} aria-label="Operator management">
      <div className="field"><label htmlFor="operator-department">Department</label>
        <select id="operator-department" value={departmentId} onChange={event => {
          setDepartmentId(event.target.value); setOffset(0); setActionError(""); setMessage(""); reset();
        }}><option value="">Choose a department</option>
          {current?.departments?.map(item => <option key={item.id} value={item.id}>{item.name} · {item.city}{item.is_active ? "" : " (inactive)"}</option>)}
        </select>
      </div>
      {current?.departments?.length === 0 && <p>No departments exist yet. <Link href="/admin/departments">Create a department</Link>.</p>}
      {selected && <>
        <p className="hint">Adding a citizen changes their role to operator, enabling access to this department’s complaints and disabling citizen reporting. Removing their last department restores the citizen role.</p>
        {selected.is_active ? <form noValidate aria-label="Add department operator" onSubmit={handleSubmit(input => mutate(() => addOperator(departmentId, input), "Operator assigned to this department."))}>
          <div className="field"><label htmlFor="operator-email">Registered account email</label>
            <input id="operator-email" type="email" maxLength={320} {...register("email")} aria-invalid={!!errors.email} aria-describedby={errors.email ? "operator-email-error" : undefined} />
            {errors.email && <p id="operator-email-error" role="alert" className="field-error">{errors.email.message}</p>}
          </div><button type="submit">Add operator</button>
        </form> : <p className="hint">This department is inactive. Existing memberships can be removed; adding operators requires an active department.</p>}
        {current?.page && <>
          <h2>Operators ({current.page.total})</h2>
          {current.page.items.length === 0 ? <p>No operators on this page.</p> : <ul className="complaint-list">{current.page.items.map(operator => <li key={operator.id}>
            <strong>{operator.full_name}</strong><p>{operator.email}</p><p className="hint">Role: {operator.role_name.replaceAll("_", " ")}</p>
            <button type="button" onClick={() => remove(operator)} aria-label={`Remove ${operator.email} from this department`}>Remove from department</button>
          </li>)}</ul>}
          <div className="complaint-actions" aria-label="Operator pages">
            <button disabled={offset === 0} onClick={() => { setOffset(value => Math.max(0, value - 20)); setMessage(""); }}>Previous</button>
            <button disabled={offset + current.page.items.length >= current.page.total} onClick={() => { setOffset(value => value + 20); setMessage(""); }}>Next</button>
          </div>
        </>}
      </>}
    </fieldset>
  </section>;
}
