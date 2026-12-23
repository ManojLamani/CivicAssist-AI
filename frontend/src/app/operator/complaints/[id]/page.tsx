import type { Metadata } from "next";
import { ComplaintsView } from "@/components/complaints-view";

export const metadata: Metadata = { title: "Review department complaint | CivicAssist AI" };
export default async function OperatorComplaint({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ComplaintsView scope="operator" complaintId={id} />;
}
