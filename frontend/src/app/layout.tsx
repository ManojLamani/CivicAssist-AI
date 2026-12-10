import type { Metadata } from "next";
import Link from "next/link";
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";
import "./globals.css";
import { ProductNav } from "@/components/product-nav";

export const metadata: Metadata = {
  title: "CivicAssist AI",
  description: "Independent civic technology for Bengaluru.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`}>
    <body><header className="site-header">
      <Link className="brand" href="/">CivicAssist <span>AI</span></Link>
      <ProductNav />
    </header><main>{children}</main></body>
  </html>;
}
