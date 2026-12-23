"use client";
import Link from "next/link";
import { useEffect,useState } from "react";
import { useAuth } from "@/lib/auth";
import { notifications, markRead, type Notice } from "@/lib/community";
export default function Page(){
  const [offset,setOffset]=useState(0);
  const session=useAuth(s=>s.session);const [items,setItems]=useState<{id:string;rows:Notice[]}>();const [error,setError]=useState("");const [refresh,setRefresh]=useState(0);
  useEffect(()=>{if(!session)return;let active=true;notifications(offset).then(rows=>{if(active)setItems({id:`${session.id}:${offset}`,rows});}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[session?.id,refresh,offset]);
  if(!session)return <section className="account-panel"><h1>Sign in to read notifications.</h1><Link href="/login">Sign in</Link></section>;
  const rows=items?.id===`${session.id}:${offset}`?items.rows:undefined;
  return <section className="account-panel"><p className="eyebrow">YOUR INBOX</p><h1>City updates.</h1><button onClick={()=>setRefresh(v=>v+1)}>Refresh</button>{error&&<p role="alert">{error}</p>}{!rows&&<p role="status">Loading notifications…</p>}{rows?.length===0&&<p>No notifications yet.</p>}<ul className="complaint-list">{rows?.map(item=><li key={item.id}><p>{item.message}</p><p className="hint">{new Date(item.created_at).toLocaleString()}</p><Link href={session.user.role_name==="citizen"?`/complaints/${item.complaint_id}`:"/dashboard"}>View update</Link>{!item.read_at&&<button onClick={async()=>{try{await markRead(item.id);setRefresh(v=>v+1);}catch(e){setError(e instanceof Error?e.message:"Could not update notification.");}}}>Mark read</button>}</li>)}</ul><div className="complaint-actions"><button disabled={offset===0||!rows} onClick={()=>setOffset(n=>Math.max(0,n-50))}>Previous</button><button disabled={!rows||rows.length<50} onClick={()=>setOffset(n=>n+50)}>Next</button></div></section>;
}
