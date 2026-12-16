import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geist = Geist({ subsets: ["latin"], variable: "--font-geist" });
const geistMono = Geist_Mono({ subsets: ["latin"], variable: "--font-geist-mono" });

export const metadata: Metadata = {
  title: "BugHive · SIT Workspace",
  description:
    "Local-first SIT copilot: spec to LangGraph test generation, human review, parallel Playwright execution and evidence-backed sign-off.",
};

// Applies the saved theme and language before first paint so there is no light/dark flash.
const INIT_SCRIPT = `try{var t=localStorage.getItem("qa.theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t;if(localStorage.getItem("qa.lang")==="id")document.documentElement.lang="id"}catch(e){}`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${geist.variable} ${geistMono.variable} antialiased`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: INIT_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
