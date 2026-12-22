"use client";
import Link from "next/link";
import { useEffect,useState } from "react";
import { authenticatedRequest,useAuth } from "@/lib/auth";
type Document={id:string;title:string;source_url:string;publisher:string;category:string;current_version:number;status:string;error:string|null;is_active:boolean};
export default function Page(){
  const session=useAuth(s=>s.session);
  if(!session)return <section className="account-panel"><h1>Sign in to manage knowledge.</h1><Link href="/login">Sign in</Link></section>;
  if(session.user.role_name!=="administrator")return <section className="account-panel"><h1>Administrator access is required.</h1><Link href="/account">Back to account</Link></section>;
  return <Knowledge key={session.id} sessionId={session.id}/>;
}
function Knowledge({sessionId}:{sessionId:string}){
  const [items,setItems]=useState<Document[]>([]);const [error,setError]=useState("");const [busy,setBusy]=useState(false);const [refresh,setRefresh]=useState(0);const [offset,setOffset]=useState(0);
  useEffect(()=>{let active=true;authenticatedRequest<Document[]>(`knowledge/documents?offset=${offset}`).then(rows=>{if(active)setItems(rows);}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[refresh,offset]);
  async function mutate(action:()=>Promise<unknown>){setBusy(true);setError("");try{await action();if(useAuth.getState().session?.id===sessionId)setRefresh(v=>v+1);}catch(e){setError(e instanceof Error?e.message:"Knowledge service unavailable.");}finally{setBusy(false);}}
  return <section className="workspace"><p className="eyebrow">KNOWLEDGE OPERATIONS</p><h1>Sources with a paper trail.</h1><p>Register an authentic government-hosted PDF or web page. Leave unknown publication dates empty.</p><p className="hint">Ingestion runs in the worker. Retry failed jobs here. Reindexing publishes a new version and requires a fresh review of linked responsibilities.</p>{error&&<p role="alert" className="form-error">{error}</p>}
    <form onSubmit={e=>{e.preventDefault();const data=new FormData(e.currentTarget);const form=e.currentTarget;mutate(async()=>{await authenticatedRequest("knowledge/documents",{title:String(data.get("title")),source_url:String(data.get("source_url")),publisher:String(data.get("publisher")),category:String(data.get("category")),publication_date:data.get("publication_date")||null,source_updated_date:data.get("source_updated_date")||null});form.reset();});}}><fieldset disabled={busy}>
      <div className="filter-row"><label>Document title<input name="title" required minLength={3} maxLength={300}/></label><label>Publishing organization<input name="publisher" required maxLength={200}/></label><label>Government source URL<input name="source_url" type="url" required maxLength={2048} placeholder="https://…gov.in/…"/></label><label>Category<input name="category" required minLength={2} maxLength={80}/></label><label>Publication date (if known)<input name="publication_date" type="date"/></label><label>Source updated date (if known)<input name="source_updated_date" type="date"/></label></div><button>Register and ingest source</button>
    </fieldset></form><div className="complaint-actions"><h2>Ingestion register</h2><button disabled={busy} onClick={()=>setRefresh(v=>v+1)}>Refresh jobs</button></div>
    {items.length===0&&<p>No documents on this page.</p>}<ul className="complaint-list">{items.map(item=><li key={item.id}><h3>{item.title}</h3><code>{item.id}</code><p>{item.publisher} · {item.category} · version {item.current_version} · {item.status} · {item.is_active?"active":"inactive"}</p><a href={item.source_url} target="_blank" rel="noopener noreferrer">Official source</a>{item.error&&<p role="alert" className="form-error">{item.error}</p>}<div className="complaint-actions"><button disabled={busy} onClick={()=>mutate(()=>authenticatedRequest(`knowledge/documents/${item.id}/reindex`,{}))}>Reindex / retry</button><button disabled={busy} onClick={()=>mutate(()=>authenticatedRequest(`knowledge/documents/${item.id}`,{is_active:!item.is_active},"PATCH"))}>{item.is_active?"Disable retrieval":"Enable retrieval"}</button></div></li>)}</ul>
    <div className="complaint-actions"><button disabled={busy||offset===0} onClick={()=>setOffset(v=>Math.max(0,v-50))}>Previous</button><button disabled={busy||items.length<50} onClick={()=>setOffset(v=>v+50)}>Next</button></div><Link href="/admin/evaluation">Evaluate retrieval and inspect passages</Link>
  </section>;
}
