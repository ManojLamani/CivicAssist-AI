"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { assignComplaintDepartment, listDepartments, type StaffComplaint, type Department } from "@/lib/complaints";

export function DepartmentAssignmentForm({ complaint, onUpdated, onBusyChange }: {
  complaint: StaffComplaint; onUpdated: (data: StaffComplaint) => void; onBusyChange: (busy: boolean) => void;
}) {
  const currentId = complaint.department?.id ?? null;
  const [selected, setSelected] = useState(currentId ?? "");
  const [departments, setDepartments] = useState<Department[] | null>(null);
  const [error, setError] = useState("");
  const pending = useRef(false);
  useEffect(() => {
    let active = true;
    listDepartments().then(data => { if (active) setDepartments(data); })
      .catch(error => { if (active) setError(error instanceof Error ? error.message : "Could not load departments."); });
    return () => { active = false; };
  }, []);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current || selected === (currentId ?? "")) return;
    pending.current = true;
    onBusyChange(true);
    setError("");
    try { onUpdated(await assignComplaintDepartment(complaint.id, currentId, selected || null)); }
    catch (error) { setError(error instanceof Error ? error.message : "Could not save assignment."); }
    finally { pending.current = false; onBusyChange(false); }
  }

  if (complaint.status === "closed") return null;
  return <form onSubmit={submit} aria-label="Assign complaint department">
    <h2>Assign department</h2>
    {error && <p role="alert" className="form-error">{error}</p>}
    {departments === null ? <p role="status">{error ? "Use Refresh to try again." : "Loading departments…"}</p> : <>
      <div className="field"><label htmlFor="assigned-department">Department</label>
        <select id="assigned-department" value={selected} onChange={event => setSelected(event.target.value)}>
          <option value="">Unassigned</option>
          {currentId && !departments.some(item => item.id === currentId) &&
            <option value={currentId} disabled>{complaint.department?.name} (inactive)</option>}
          {departments.map(item => <option key={item.id} value={item.id}>{item.name} · {item.city}</option>)}
        </select>
      </div>
      {departments.length === 0 && <p className="hint">No active departments are available.</p>}
      <p><Link href="/admin/departments">Manage departments</Link></p>
      <button type="submit" disabled={selected === (currentId ?? "")}>Save department assignment</button>
    </>}
  </form>;
}
