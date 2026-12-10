"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useAuth } from "@/lib/auth";
import { categories } from "@/lib/complaints";
import { dashboard, nearby, type DashboardData, type MapIssue } from "@/lib/community";
const CityMap = dynamic(()=>import("./city-map"),{ssr:false,loading:()=> <p>Loading map…</p>});

export function Dashboard() {
  const session=useAuth(s=>s.session);
  const [result,setResult]=useState<{id:string;data?:DashboardData;issues?:MapIssue[];error?:string}>();
  const [center,setCenter]=useState<[number,number]>([12.9716,77.5946]);
  const [category,setCategory]=useState("");
  const [status,setStatus]=useState("");
  const [locationError,setLocationError]=useState("");
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    if (!session) return;
    let active=true;
    Promise.all([dashboard(),nearby(...center,category,status)]).then(([data,issues])=>{if(active)setResult({id:session.id,data,issues});})
      .catch(error=>{if(active)setResult({id:session.id,error:error.message});});
    return()=>{active=false;};
  },[session?.id,center,category,status,refresh]);
  if(!session)return <section className="account-panel"><h1>Your city, in view.</h1><Link className="button" href="/login">Sign in</Link></section>;
  const current=result?.id===session.id?result:undefined;
  const staff=session.user.role_name!=="citizen";
  return <section className="workspace">
    <header className="workspace-heading"><div><p className="eyebrow">BENGALURU / URBAN INTELLIGENCE</p><h1>{staff?"City operations.":`Hello, ${session.user.full_name}.`}</h1>
      <p>Reports, places, and progress. Independent civic technology.</p></div><Link className="button" href={staff?(session.user.role_name==="administrator"?"/admin/complaints":"/operator/complaints"):"/complaints/new"}>{staff?"Open complaint queue":"Report an issue"}</Link></header>
    <div className="dashboard-layout"><section className="map-panel"><div className="complaint-actions">
      <h2>Nearby issues</h2><button onClick={()=>navigator.geolocation.getCurrentPosition(p=>{setCenter([p.coords.latitude,p.coords.longitude]);setLocationError("");},()=>setLocationError("Location unavailable. Select an area on the map instead."))}>Use my location</button>
    </div><p className="hint">Shared markers show approximate areas, without addresses, descriptions, or photographs. Click the map to search an area.</p>
      {locationError&&<p role="alert">{locationError}</p>}
      <div className="filter-row"><label>Category<select value={category} onChange={e=>setCategory(e.target.value)}><option value="">All categories</option>{Object.entries(categories).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
      <label>Status<select value={status} onChange={e=>setStatus(e.target.value)}><option value="">All statuses</option>{["submitted","acknowledged","in_progress","resolved","closed"].map(s=><option key={s}>{s}</option>)}</select></label></div>
      <CityMap issues={current?.issues} center={center} onPick={(lat,lon)=>setCenter([lat,lon])}/>
      <p className="hint">Up to 200 reports within 5 km. OpenStreetMap is a third-party map provider.</p>
      {current?.issues?.length===0&&<p>No geolocated reports match these filters.</p>}
    </section><aside className="activity-panel"><p className="eyebrow">{staff?"YOUR OPERATIONAL SCOPE":"YOUR REPORTS"}</p>
      {current?.data?<><div className="big-number">{current.data.total}</div><p>complaints in your scope</p><dl className="status-ledger">{Object.entries(current.data.statuses).map(([key,count])=><div key={key}><dt>{key.replaceAll("_"," ")}</dt><dd>{count}</dd></div>)}</dl><Link href="/notifications">{current.data.unread} unread notifications</Link></>:<p role="status">Loading activity…</p>}
      {current?.error&&<p role="alert" className="form-error">{current.error}</p>}<p><button onClick={()=>setRefresh(v=>v+1)}>Refresh activity</button></p>
    </aside></div>
    {staff&&current?.data&&<section className="analytics"><h2>Report activity</h2><p className="hint">Counts come from saved complaints in your authorized scope.</p>
      <div className="charts"><ResponsiveContainer width="100%" height={260}><LineChart data={current.data.daily}><CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="date"/><YAxis allowDecimals={false}/><Tooltip/><Line dataKey="count" stroke="#183b32"/></LineChart></ResponsiveContainer>
      <ResponsiveContainer width="100%" height={260}><BarChart data={Object.entries(current.data.categories).map(([name,count])=>({name:name.replaceAll("_"," "),count}))}><XAxis dataKey="name"/><YAxis allowDecimals={false}/><Tooltip/><Bar dataKey="count" fill="#183b32"/></BarChart></ResponsiveContainer></div>
    </section>}
  </section>;
}
