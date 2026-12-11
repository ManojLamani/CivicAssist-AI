"use client";
import Link from "next/link";
import { useAuth } from "@/lib/auth";
export function ProductNav(){
  const session=useAuth(s=>s.session);
  return <nav aria-label="Main navigation">{session?<><Link href="/dashboard">City view</Link><Link href="/assistant">Civic assistant</Link><Link href="/notifications">Inbox</Link><Link href="/profile">Profile</Link><Link href="/account">Account</Link>{session.user.role_name==="administrator"&&<><Link href="/admin/knowledge">Knowledge</Link><Link href="/admin/audit">Audit</Link></>}</>:<><Link href="/login">Sign in</Link><Link href="/register">Create account</Link></>}</nav>;
}
