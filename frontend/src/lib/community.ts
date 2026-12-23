import { ApiError, authenticatedRequest, loadCurrentUser, useAuth } from "./auth.ts";

export type MapIssue = { id: string; category: string; status: string; latitude: number; longitude: number; date: string };
export type DashboardData = { total: number; statuses: Record<string, number>; categories: Record<string, number>; daily: {date:string;count:number}[]; unread:number; monthly:{month:string;count:number}[];departments:{department:string;total:number;resolved:number;mean_first_resolution_hours:number|null}[] };
export type Notice = { id:string; complaint_id:string;message:string;read_at:string|null;created_at:string };
export type Evidence = { id:string;purpose:string;created_at:string };
export const dashboard = () => authenticatedRequest<DashboardData>("dashboard");
export const notifications = (offset=0) => authenticatedRequest<Notice[]>(`notifications?offset=${offset}`);
export const markRead = (id:string) => authenticatedRequest(`notifications/${id}/read`, {}, "PATCH");
export const nearby = (lat:number,lon:number,category="",status="",since="",until="") => authenticatedRequest<MapIssue[]>(`map/nearby?latitude=${lat}&longitude=${lon}&category=${encodeURIComponent(category)}&status=${encodeURIComponent(status)}${since?`&since=${since}`:""}${until?`&until=${until}`:""}`);
export const evidence = (id:string) => authenticatedRequest<Evidence[]>(`complaints/${id}/attachments`);

export async function privateFile(path:string, file?:File):Promise<Response> {
  const original = useAuth.getState().session;
  if (!original) throw new Error("Sign in to continue.");
  await loadCurrentUser();
  const session = useAuth.getState().session;
  if (!session || session.id !== original.id) throw new Error("Session changed.");
  const body = file ? new FormData() : undefined;
  if (file) body!.append("file",file);
  const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/${path}`, {
    method: file ? "POST" : "GET", headers:{Authorization:`Bearer ${session.tokens.access_token}`}, body,
    cache:"no-store", signal:AbortSignal.timeout(120_000),
  });
  if (!response.ok) {
    const problem=await response.json().catch(()=>null);
    if(typeof problem?.detail==="string")throw new Error(problem.detail);
    throw new ApiError(response.status);
  }
  if (useAuth.getState().session?.id !== session.id) throw new Error("Session changed.");
  return response;
}
