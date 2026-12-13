import type { ReactNode } from "react";
import type { AgentStatus, BrowserOutcome, RtmStatus, RunStatus, Severity, Verdict } from "@/types/api";
import { artifactUrl } from "@/lib/api";

const tone = {
  green: "bg-emerald-950 text-emerald-300 ring-1 ring-emerald-800",
  amber: "bg-amber-950 text-amber-300 ring-1 ring-amber-800",
  red: "bg-red-950 text-red-300 ring-1 ring-red-800",
  blue: "bg-sky-950 text-sky-300 ring-1 ring-sky-800",
  violet: "bg-violet-950 text-violet-300 ring-1 ring-violet-800",
  zinc: "bg-zinc-800 text-zinc-300 ring-1 ring-zinc-700",
} as const;

type Tone = keyof typeof tone;

export function Pill({ t, children }: { t: Tone; children: ReactNode }) {
  return <span className={`pill ${tone[t]}`}>{children}</span>;
}

const RUN_STATUS_TONE: Record<RunStatus, Tone> = {
  draft: "zinc",
  generating: "violet",
  planned: "blue",
  executing: "violet",
  completed: "amber",
  signed_off: "green",
};

export function RunStatusPill({ status }: { status: RunStatus }) {
  return <Pill t={RUN_STATUS_TONE[status] ?? "zinc"}>{status.replace("_", " ")}</Pill>;
}

const AGENT_TONE: Record<AgentStatus, Tone> = {
  waiting: "zinc",
  working: "blue",
  revising: "amber",
  done: "green",
  failed: "red",
};

export function AgentStatusPill({ status }: { status: AgentStatus }) {
  return <Pill t={AGENT_TONE[status] ?? "zinc"}>{status}</Pill>;
}

const OUTCOME: Record<BrowserOutcome, [Tone, string]> = {
  in_progress: ["blue", "in progress"],
  test_passed: ["green", "passed"],
  bug_detected: ["red", "bug detected"],
  agent_blocked: ["amber", "blocked"],
};

export function OutcomeBadge({ outcome }: { outcome: BrowserOutcome }) {
  const [t, label] = OUTCOME[outcome] ?? ["zinc", outcome];
  return <Pill t={t}>{label}</Pill>;
}

const SEVERITY_TONE: Record<Severity, Tone> = { critical: "red", high: "amber", medium: "blue", low: "zinc" };

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <Pill t={SEVERITY_TONE[severity] ?? "zinc"}>{severity}</Pill>;
}

const RTM_TONE: Record<RtmStatus, Tone> = { PASSED: "green", FAILED: "red", BLOCKED: "amber", NOT_RUN: "zinc" };

export function RtmBadge({ status }: { status: RtmStatus }) {
  return <Pill t={RTM_TONE[status] ?? "zinc"}>{status.replace("_", " ")}</Pill>;
}

export const VERDICT_STYLE: Record<Verdict, { label: string; box: string }> = {
  GO: { label: "GO", box: "border-emerald-700 bg-emerald-950/60 text-emerald-200" },
  CONDITIONAL_GO: { label: "CONDITIONAL GO", box: "border-amber-700 bg-amber-950/60 text-amber-200" },
  NO_GO: { label: "NO-GO", box: "border-red-700 bg-red-950/60 text-red-200" },
};

export function VerdictPill({ verdict }: { verdict: Verdict }) {
  const t: Tone = verdict === "GO" ? "green" : verdict === "NO_GO" ? "red" : "amber";
  return <Pill t={t}>{VERDICT_STYLE[verdict].label}</Pill>;
}

/** Annotated WebP evidence served by the backend artifact route. */
export function Screenshot({ path, alt, className }: { path: string | null; alt: string; className?: string }) {
  const src = artifactUrl(path);
  if (!src) return null;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- local API-served artifact, no optimization needed
    <img src={src} alt={alt} loading="lazy" className={className ?? "w-full rounded border border-zinc-800"} />
  );
}

export function ErrorBox({ message, onDismiss }: { message: string | null; onDismiss?: () => void }) {
  if (!message) return null;
  return (
    <div className="err flex items-start justify-between gap-3">
      <span className="whitespace-pre-wrap">{message}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="text-red-300 hover:text-white" aria-label="Dismiss error">
          ×
        </button>
      )}
    </div>
  );
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
