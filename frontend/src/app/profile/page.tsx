"use client";
import Link from "next/link";
import { useState } from "react";
import { authenticatedRequest,loadCurrentUser,useAuth } from "@/lib/auth";
export default function Page(){
  const session=useAuth(s=>s.session);const [message,setMessage]=useState("");const [busy,setBusy]=useState(false);
  if(!session)return <section className="account-panel"><h1>Sign in to edit your profile.</h1><Link href="/login">Sign in</Link></section>;
  return <section className="account-panel"><h1>Your profile.</h1><p>{session.user.email}</p><p>Role: {session.user.role_name.replaceAll("_"," ")}</p><form key={session.id} onSubmit={async e=>{e.preventDefault();const values=new FormData(e.currentTarget);setBusy(true);try{await authenticatedRequest("profile",{full_name:String(values.get("full_name"))},"PATCH");await loadCurrentUser();setMessage("Profile saved.");}catch(error){setMessage(error instanceof Error?error.message:"Could not save.");}finally{setBusy(false);}}}><label>Full name<input name="full_name" required maxLength={160} defaultValue={session.user.full_name}/></label><button disabled={busy}>{busy?"Saving…":"Save profile"}</button></form><p role="status">{message}</p><Link href="/account">Back to account</Link></section>;
}
