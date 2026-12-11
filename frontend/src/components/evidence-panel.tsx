"use client";
import { useEffect, useRef, useState } from "react";
import { evidence, privateFile, type Evidence } from "@/lib/community";
import { ApiError, authenticatedRequest, useAuth } from "@/lib/auth";

export function EvidencePanel({complaintId,status}:{complaintId:string;status:string}){
  const session=useAuth(s=>s.session);
  const [items,setItems]=useState<Evidence[]>([]);
  const [images,setImages]=useState<Record<string,string>>({});
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const [feedback,setFeedback]=useState<{rating:number;note:string}|null>();
  const [saved,setSaved]=useState(false);
  const urls=useRef<string[]>([]);
  const mounted=useRef(true);
  useEffect(()=>{
    let active=true;
    Promise.all([evidence(complaintId),authenticatedRequest<{rating:number;note:string}|null>(`complaints/${complaintId}/feedback`)])
    .then(([rows,review])=>{if(active){setItems(rows);setFeedback(review);}}).catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[complaintId,session?.id,refresh]);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;urls.current.forEach(URL.revokeObjectURL);};},[]);
  async function preview(item:Evidence){
    try{const response=await privateFile(`complaints/${complaintId}/attachments/${item.id}`);const blob=await response.blob();if(!mounted.current)return;const url=URL.createObjectURL(blob);urls.current.push(url);setImages(old=>({...old,[item.id]:url}));}
    catch(e){setError(e instanceof Error?e.message:"Could not read photograph.");}
  }
  async function upload(file?:File){
    if(!file)return;
    setBusy(true);setError("");
    try{await privateFile(`complaints/${complaintId}/attachments?purpose=${session?.user.role_name==="citizen"?"evidence":"resolution"}`,file);setRefresh(v=>v+1);}
    catch(e){setError(e instanceof Error?e.message:"Upload failed.");}finally{setBusy(false);}
  }
  return <section><h2>Private evidence</h2><p className="hint">JPEG, PNG or WebP; up to 8 MB and 12 megapixels. Metadata is removed. Five photographs per evidence type.</p>
    {error&&<p className="form-error" role="alert">{error}</p>}
    <label>Upload {session?.user.role_name==="citizen"?"complaint":"resolution"} photograph<input disabled={busy} type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>upload(e.target.files?.[0])}/></label>
    {busy&&<p role="status">Saving photograph…</p>}<div className="evidence-grid">{items.map(item=><article key={item.id}><p>{item.purpose} · {new Date(item.created_at).toLocaleDateString()}</p>{images[item.id]?<img src={images[item.id]} alt={`${item.purpose} photograph`} width={300}/>:<button onClick={()=>preview(item)}>View photograph</button>}</article>)}</div>
    {feedback&&<p>Citizen feedback: {feedback.rating}/5 — {feedback.note}</p>}
    {session?.user.role_name==="citizen"&&["resolved","closed"].includes(status)&&feedback===null&&!saved&&<form onSubmit={async event=>{
      event.preventDefault();const values=new FormData(event.currentTarget);setBusy(true);
      try{await authenticatedRequest(`complaints/${complaintId}/feedback`,{rating:Number(values.get("rating")),note:String(values.get("note"))});setSaved(true);setRefresh(v=>v+1);}
      catch(e){setError(e instanceof ApiError&&e.status===409?"Feedback has changed. Refresh to view the saved response.":e instanceof Error?e.message:"Could not save feedback.");}finally{setBusy(false);}
    }}><h2>How was the resolution?</h2><fieldset disabled={busy}><label>Rating<select name="rating">{[5,4,3,2,1].map(n=><option key={n} value={n}>{n}/5</option>)}</select></label><label>Comment<textarea name="note" maxLength={1000}/></label><button>Save feedback</button></fieldset></form>}
    {saved&&<p role="status">Feedback saved.</p>}
  </section>;
}
