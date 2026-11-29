import type { Metadata } from "next";
import { ComplaintsView } from "@/components/complaints-view";

export const metadata: Metadata = { title: "Department complaints | CivicAssist AI" };
export default function OperatorComplaints() { return <ComplaintsView scope="operator" />; }
