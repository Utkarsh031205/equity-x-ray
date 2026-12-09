import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Suspense } from "react";
import { Sidebar } from "@/components/Sidebar";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "EquityX-Ray — Forensic Equity Research",
  description: "Evidence-backed forensic research on Indian listed companies.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} antialiased`}>
      <body className="flex min-h-screen flex-col md:flex-row">
        <Suspense fallback={<aside className="hidden h-screen w-[220px] shrink-0 border-r border-line bg-sidebar md:block" />}>
          <Sidebar />
        </Suspense>
        <main className="min-w-0 flex-1 px-4 py-6 md:px-8 md:py-7">
          <div className="mx-auto max-w-[1520px]">{children}</div>
        </main>
      </body>
    </html>
  );
}
