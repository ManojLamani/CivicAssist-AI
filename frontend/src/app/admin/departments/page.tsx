import type { Metadata } from "next";
import { DepartmentManager } from "@/components/department-manager";

export const metadata: Metadata = { title: "Departments | CivicAssist AI" };
export default function Departments() { return <DepartmentManager />; }
