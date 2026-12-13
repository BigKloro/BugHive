import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "QA-Copilot · SIT Workspace",
  description:
    "Local-first SIT copilot: spec to LangGraph test generation, human review, parallel Playwright execution and evidence-backed sign-off.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full bg-zinc-950 text-zinc-100">{children}</body>
    </html>
  );
}
