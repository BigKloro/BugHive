"use client";

import { useState } from "react";
import type { HealthResponse, RunSummary } from "@/types/api";
import { Icon } from "@/components/ui";
import { useI18n, type MessageKey } from "@/lib/i18n";

export interface StepNavItem {
  n: number;
  label: string;
  state: "done" | "cur" | "open" | "locked";
  why?: string;
}

interface Props {
  runs: RunSummary[];
  runId: string | null;
  runTitle: string | null;
  step: number | null;
  steps: StepNavItem[];
  /** Run ids with a stream open in this tab (status from the list may lag). */
  liveRuns: Record<string, "generate" | "execute">;
  page: "new" | "settings" | "run";
  health: HealthResponse | null;
  offline: boolean;
  open: boolean;
  inert: boolean;
  onLocked: (why: string) => void;
}

function runLabel(r: RunSummary, live?: "generate" | "execute"): [MessageKey, boolean] {
  if (live === "generate" || r.status === "generating") return ["shell.runStatus.generating", true];
  if (live === "execute" || r.status === "executing") return ["shell.runStatus.running", true];
  if (r.verdict) return ["shell.runStatus.signedOff", false];
  if (r.passed_count + r.failed_count + r.blocked_count > 0) return ["shell.runStatus.tested", false];
  if (r.test_case_count > 0) return ["shell.runStatus.review", false];
  return ["shell.runStatus.draft", false];
}

const HEALTH_HINT = {
  claude_code: ["claude", "shell.health.claudeOk", "shell.health.claudeMissing"],
  agy: ["agy", "shell.health.agyOk", "shell.health.agyMissing"],
} as const;

export default function Sidebar({ runs, runId, runTitle, step, steps, liveRuns, page, health, offline, open, inert, onLocked }: Props) {
  const { t } = useI18n();
  const [hint, setHint] = useState<string | null>(null);

  const healthItems: { key: string; label: string; ok: boolean; text: string }[] = offline
    ? [{ key: "backend", label: "backend", ok: false, text: t("shell.health.backendDown") }]
    : health
      ? [
          ...(["claude_code", "agy"] as const).map((k) => ({
            key: k,
            label: HEALTH_HINT[k][0],
            ok: health.providers[k],
            text: t(health.providers[k] ? HEALTH_HINT[k][1] : HEALTH_HINT[k][2]),
          })),
          {
            key: "qdrant",
            label: "qdrant",
            ok: health.qdrant_points !== null,
            text:
              health.qdrant_points === null
                ? t("shell.health.qdrantDown")
                : t("shell.health.qdrantOk", { n: health.qdrant_points }),
          },
        ]
      : [];
  const hintItem = healthItems.find((h) => h.key === hint);

  return (
    <aside id="sidebar" className={`side ${open ? "open" : ""}`} aria-label={t("shell.sidebar")} inert={inert}>
      <div className="flex items-center gap-2.5 px-2.5 pb-3 pt-1 text-[15px] font-semibold">
        <svg width="22" height="16" viewBox="0 0 16 10" shapeRendering="crispEdges" aria-hidden="true">
          <g fill="var(--faint)">
            <rect x="6" y="0" width="3" height="1" />
            <rect x="10" y="0" width="3" height="1" />
            <rect x="5" y="1" width="9" height="1" />
          </g>
          <rect x="4" y="3" width="11" height="5" fill="var(--acc)" />
          <g fill="#2a1f14">
            <rect x="1" y="4" width="3" height="3" />
            <rect x="7" y="3" width="2" height="5" />
            <rect x="11" y="3" width="2" height="5" />
          </g>
        </svg>
        BugHive
      </div>
      <a
        href="#/new"
        className="nav mb-2.5 border border-border bg-raise"
        aria-current={page === "new" ? "page" : undefined}
      >
        <span className="text-acc">
          <Icon name="plus" />
        </span>
        {t("shell.newRun")}
      </a>

      <nav aria-labelledby="runs-h" className="flex min-h-0 flex-col">
        <h2 className="grp" id="runs-h">
          {t("shell.runs")}
        </h2>
        <div className="runs">
          {runs.length === 0 && <p className="px-2.5 text-[13px] text-faint">{t("shell.noRuns")}</p>}
          {runs.map((r) => {
            const [label, live] = runLabel(r, liveRuns[r.id]);
            return (
              <a key={r.id} href={`#/run/${r.id}`} className="nav" aria-current={r.id === runId && page === "run" ? "page" : undefined}>
                <span className={`dot ${live ? "live" : ""}`} aria-hidden="true" />
                <span className="truncate">{r.title}</span>
                <span className={`sub ${live ? "live" : ""}`}>{t(label)}</span>
              </a>
            );
          })}
        </div>
      </nav>

      {runId && runTitle && (
        <>
          <div className="sep" />
          <nav aria-labelledby="steps-h" className="min-h-0 overflow-y-auto">
            <h2 className="grp truncate" id="steps-h">
              {runTitle}
            </h2>
            {steps.map((s, i) => {
              const firstLocked = s.state === "locked" && steps[i - 1]?.state !== "locked";
              const current = page === "run" && step === s.n;
              const num = (
                <span className={`num ${s.state === "done" ? "done" : s.state === "cur" ? "cur" : ""}`} aria-hidden="true">
                  {s.state === "done" ? "✓" : s.n}
                </span>
              );
              if (s.state === "locked") {
                return (
                  <div key={s.n}>
                    <button type="button" className="nav" aria-disabled="true" aria-describedby={`why-${s.n}`} onClick={() => onLocked(s.why ?? t("shell.locked"))}>
                      {num}
                      {s.label}
                      <span className="sub">
                        <Icon name="lock" size={13} />
                      </span>
                    </button>
                    <p id={`why-${s.n}`} className={firstLocked ? "lockwhy" : "sr"}>
                      {s.why}
                    </p>
                  </div>
                );
              }
              return (
                <a key={s.n} href={`#/run/${runId}/${s.n}`} className="nav" aria-current={current ? "step" : undefined}>
                  {num}
                  {s.label}
                  {s.state === "done" && <span className="sr">{t("shell.done")}</span>}
                </a>
              );
            })}
          </nav>
        </>
      )}

      <div className="mt-auto flex-none">
        <div className="sep" />
        <a href="#/settings" className="nav" aria-current={page === "settings" ? "page" : undefined}>
          <Icon name="gear" />
          {t("shell.settings")}
        </a>
        <div className="flex flex-wrap gap-1 px-1.5 py-1">
          {!health && !offline && <span className="px-2 text-[13px] text-faint">{t("shell.checking")}</span>}
          {healthItems.map((h) => (
            <button
              key={h.key}
              type="button"
              className={`hb ${h.ok ? "" : "off"}`}
              aria-expanded={hint === h.key}
              aria-controls="health-hint"
              aria-label={`${h.label}: ${t(h.ok ? "shell.health.ready" : "shell.health.unavailable")}`}
              onClick={() => setHint(hint === h.key ? null : h.key)}
            >
              <i aria-hidden="true" />
              {h.label}
            </button>
          ))}
        </div>
        <div id="health-hint" aria-live="polite">
          {hintItem && <div className={`banner ${hintItem.ok ? "ok" : "bad"} mx-2 mb-1.5 mt-0.5`}>{hintItem.text}</div>}
        </div>
      </div>
    </aside>
  );
}
