import type { Metadata } from "next";
import { OperatorManager } from "@/components/operator-manager";

export const metadata: Metadata = { title: "Department operators | CivicAssist AI" };
export default function Operators() { return <OperatorManager />; }
