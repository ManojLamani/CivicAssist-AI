"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { categories, getComplaint, listComplaints, statusLabel, type StaffComplaint, type ComplaintPage, type ComplaintScope, type Receipt } from "@/lib/complaints";
import { StatusUpdateForm } from "@/components/status-update-form";
import { DepartmentAssignmentForm } from "@/components/department-assignment-form";
import { EvidencePanel } from "@/components/evidence-panel";
import { RemarksPanel } from "@/components/remarks-panel";
import { ReviewPanel } from "@/components/review-panel";

function submittedAt(value: string) {
  return new Date(value).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) + " IST";
}

export function ComplaintsView({ complaintId, scope = "citizen" }: { complaintId?: string; scope?: ComplaintScope }) {
  const admin = scope === "admin";
  const staff = scope !== "citizen";
  const requiredRole = { citizen: "citizen", admin: "administrator", operator: "department_operator" }[scope];
  const session = useAuth(state => state.session);
  const sessionId = session?.id;
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [saving, setSaving] = useState(false);
  const key = `${sessionId}:${scope}:${complaintId ?? "list"}:${offset}:${refresh}`;
  const [result, setResult] = useState<{ key: string; data?: ComplaintPage | Receipt | StaffComplaint; error?: string; message?: string } | null>(null);

  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    const request = complaintId ? getComplaint(complaintId, scope) : listComplaints(offset, scope);
    request.then(data => { if (active) setResult({ key, data }); })
      .catch(error => { if (active) setResult({ key, error: error instanceof Error ? error.message : "Could not load your complaints." }); });
    return () => { active = false; };
  }, [sessionId, complaintId, offset, refresh, key, scope]);

  if (!session) return <section className="account-panel">
    <h1>Sign in to view your complaints.</h1><Link className="button" href="/login">Sign in</Link>
  </section>;
  if (session.user.role_name !== requiredRole) return <section className="account-panel">
    <h1>{staff ? (admin ? "Administrator access is required." : "Department operator access is required.") : "A citizen account is required."}</h1><Link href="/account">Back to account</Link>
  </section>;

  const current = result?.key === key ? result : null;
  const data = current?.data;
  const loading = !current;
  const base = staff ? `/${scope}/complaints` : "/complaints";

  return <section className="account-panel" aria-labelledby="complaints-heading">
    <p className="eyebrow">{staff ? (admin ? "ADMINISTRATION" : "DEPARTMENT OPERATIONS") : "YOUR REPORTS"}</p>
    <h1 id="complaints-heading">{complaintId ? (staff ? "Review complaint." : "Track your complaint.") : staff ? (admin ? "Complaint queue." : "Department complaints.") : "Your complaints."}</h1>
    {scope === "operator" && !complaintId && <p className="hint">Complaints assigned to your active departments.</p>}
    <div className="complaint-actions">
      <Link href={complaintId ? base : staff ? "/account" : "/complaints/new"}>{complaintId ? "Back to complaints" : staff ? "Back to account" : "Report a civic issue"}</Link>
      <button disabled={loading || saving} onClick={() => setRefresh(value => value + 1)}>Refresh</button>
    </div>
    {loading && <p role="status">Loading your {complaintId ? "complaint" : "complaints"}…</p>}
    {current?.error && <p className="form-error" role="alert">{current.error}</p>}
    {current?.message && <p role="status">{current.message}</p>}
    {data && "items" in data && <>
      <p role="status">{data.total} {data.total === 1 ? "complaint" : "complaints"} saved.</p>
      {data.items.length === 0 ? <p>{offset === 0 ? (staff ? (admin ? "No complaints have been submitted yet." : "No complaints are assigned to your active departments.") : "You haven’t submitted any complaints yet.") : "No complaints on this page. Go back to the previous page."}</p> :
        <ul className="complaint-list">{data.items.map(complaint => <li key={complaint.id}>
          <Link href={`${base}/${complaint.id}`}>{complaint.title}</Link>
          <p className="hint">{categories[complaint.category]} · {statusLabel(complaint.status)} · {submittedAt(complaint.created_at)}</p>
          <p className="complaint-reference">{complaint.id}</p>
        </li>)}</ul>}
      <div className="complaint-actions" aria-label="Complaint pages">
        <button disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - data.limit))}>Previous</button>
        <button disabled={offset + data.items.length >= data.total} onClick={() => setOffset(value => value + data.limit)}>Next</button>
      </div>
    </>}
    {data && !("items" in data) && <>
      <h2>{data.title}</h2>
      <p className="receipt-id">{data.id}</p>
      <dl className="receipt-details">
        <dt>Current status</dt><dd>{statusLabel(data.status)}</dd>
        <dt>Reviewed priority</dt><dd>{data.approved_priority??"Not reviewed"}</dd>
        <dt>Department</dt><dd>{data.department ? `${data.department.name} · ${data.department.city}` : "Unassigned"}</dd>
        <dt>Submitted at</dt><dd>{submittedAt(data.created_at)}</dd>
        <dt>Category</dt><dd>{categories[data.category]}</dd>
        <dt>Location</dt><dd>{data.location}</dd>
      </dl>
      {data.analysis&&<details className="source-card"><summary>Saved AI suggestion (not an administrator decision)</summary><p>{data.analysis.model} · {new Date(data.analysis.created_at).toLocaleString()}</p><p>Category: {data.analysis.category} · Suggested priority: {data.analysis.suggested_priority}</p><p>{data.analysis.observations}</p><p>Uncertainty: {data.analysis.uncertainty}</p></details>}<h2>Description</h2><p className="complaint-description">{data.description}</p>
      {data.history && <><h2>Status history</h2><ol className="complaint-list">{data.history.map(event => <li key={event.id}>
        <strong>{statusLabel(event.to_status)}</strong><p className="hint">{submittedAt(event.created_at)}</p>
        <p className="complaint-description">{event.note}</p>
      </li>)}</ol></>}
      {staff && "allowed_statuses" in data && <fieldset disabled={saving} aria-busy={saving}>
        <StatusUpdateForm key={`${sessionId}:${data.id}:${data.status}`} complaint={data} onBusyChange={setSaving} scope={admin ? "admin" : "operator"}
          onUpdated={updated => { if (useAuth.getState().session?.id === sessionId) setResult({ key, data: updated, message: "Status updated." }); }} />
        {admin && <DepartmentAssignmentForm key={`${sessionId}:${data.id}:${data.department?.id ?? "none"}:${refresh}`} complaint={data} onBusyChange={setSaving}
          onUpdated={updated => { if (useAuth.getState().session?.id === sessionId) setResult({ key, data: updated, message: "Department assignment saved." }); }} />}
      </fieldset>}
      <p className="hint">This report stays in CivicAssist; government delivery is not connected.</p>
      <EvidencePanel key={`${sessionId}:${data.id}`} complaintId={data.id} status={data.status} />
      <RemarksPanel key={`remarks:${sessionId}:${data.id}:${refresh}`} complaintId={data.id}/>
      {admin&&<ReviewPanel key={`review:${sessionId}:${data.id}:${data.category}:${data.approved_priority}`} complaint={data} onSaved={()=>setRefresh(value=>value+1)}/>}
    </>}
    <p><Link href="/account">Back to account</Link></p>
  </section>;
}
