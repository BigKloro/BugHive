"use client";

import { useEffect, useState } from "react";
import type { Run } from "@/types/api";
import { BASE_ROSTER, rosterCards, type SwarmView } from "@/lib/swarm";
import { BarNote, fmtElapsed, Icon, PageFrame, Pill } from "@/components/ui";

interface Props {
  run: Run;
  view: SwarmView;
  /** Set while this tab streams generation for this run. */
  liveSince: number | null;
  stopped: boolean;
  error: string | null;
  onDismissError: () => void;
  onStop: () => void;
  onContinue: () => void;
  onOpenHive: () => void;
}

const DONE = new Set(["done", "failed"]);

export default function Generate({ run, view, liveSince, stopped, error, onDismissError, onStop, onContinue, onOpenHive }: Props) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (liveSince === null) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [liveSince]);

  const live = liveSince !== null;
  const agents = rosterCards(view, run.model_pairing).slice(0, BASE_ROSTER.length);
  const doneCount = agents.filter((a) => DONE.has(a.status)).length;
  const started = agents.some((a) => a.startedAt);
  const firstStart = agents.map((a) => a.startedAt).filter((s): s is string => !!s).sort()[0];
  const lastEnd = agents.map((a) => a.endedAt).filter((s): s is string => !!s).sort().at(-1);
  const elapsed = live ? now - liveSince : firstStart && lastEnd ? Date.parse(lastEnd) - Date.parse(firstStart) : 0;
  const finished = !live && run.test_cases.length > 0;
  const importedDirectly = !live && !started && run.test_cases.length > 0 && run.swarm_events.length === 0;
  const state = live ? "Working" : stopped ? "Stopped" : finished ? "Finished" : started ? "Interrupted" : null;
  const pct = Math.round((doneCount / agents.length) * 100);

  return (
    <PageFrame
      label="Step 2 of 5"
      title="Generate"
      lede="Three writers draft test cases in parallel, then the QA reviewer checks them and sends weak ones back."
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote id="gen-note">
            {live
              ? "Continue unlocks when every agent finishes."
              : stopped
                ? "Stopped. Go back to Scope to start again."
                : importedDirectly
                  ? `${run.test_cases.length} imported test case${run.test_cases.length === 1 ? "" : "s"} ready.`
                  : finished
                    ? `${run.test_cases.length} test cases ready.`
                    : ""}
          </BarNote>
          {live && (
            <button type="button" className="ghost" onClick={onStop}>
              Stop
            </button>
          )}
          <button
            type="button"
            className="primary"
            aria-disabled={!finished || undefined}
            aria-describedby="gen-note"
            onClick={() => finished && onContinue()}
          >
            Continue to review
          </button>
        </>
      }
    >
      {importedDirectly ? (
        <div className="banner info" role="status">
          <Icon name="sheet" />
          <div className="grid gap-1">
            <b>Test cases were imported directly (AI generation skipped).</b>
            <span>
              {run.test_cases.length} test case{run.test_cases.length === 1 ? "" : "s"} ready for review and execution. You can still start AI generation from Step 1 (Scope) to replace them.
            </span>
          </div>
        </div>
      ) : !state ? (
        <div className="empty">
          <Icon name="clock" />
          <span>Nothing generated yet. Start from the Scope step.</span>
        </div>
      ) : (
        <>
          <div className="status-line" aria-live="polite">
            <b>{state}</b>
            <span>{fmtElapsed(elapsed)} elapsed</span>
            <span>
              {doneCount} of {agents.length} agents done
            </span>
            {live && (
              <button type="button" className="ghost sm" onClick={onOpenHive}>
                Watch in the Hive
              </button>
            )}
          </div>
          <div className="prog" role="progressbar" aria-label="Generation progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
            <i style={{ width: `${pct}%` }} />
          </div>
          <h2 className="h2">Agents</h2>
          <div className="rows">
            {agents.map((a, i) => (
              <div key={a.agent} className="row grid-cols-[22px_minmax(0,1fr)_auto]">
                <span className="text-faint" aria-hidden="true">
                  {i + 1}
                </span>
                <div>
                  <span className="t">{a.agent}</span>
                  <span className="d">{a.detail || (a.status === "waiting" ? "Waiting for its turn" : "")}</span>
                </div>
                {a.status === "done" ? (
                  <Pill tone="ok" icon="check">
                    Done
                  </Pill>
                ) : a.status === "failed" ? (
                  <Pill tone="bad" icon="stop">
                    Failed
                  </Pill>
                ) : a.status === "working" || a.status === "revising" ? (
                  live ? (
                    <Pill tone="acc" icon="spin">
                      {a.status === "revising" ? "Revising" : "Working"}
                    </Pill>
                  ) : (
                    <Pill icon="minus">Stopped</Pill>
                  )
                ) : (
                  <Pill icon="clock">Waiting</Pill>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </PageFrame>
  );
}
