"use client";

import { useEffect, useState } from "react";
import type { Run } from "@/types/api";
import { BASE_ROSTER, rosterCards, type SwarmView } from "@/lib/swarm";
import { BarNote, fmtElapsed, Icon, PageFrame, Pill } from "@/components/ui";
import { plural, useI18n } from "@/lib/i18n";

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
  const { t, locale } = useI18n();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (liveSince === null) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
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
  const state = live
    ? t("common.agent.working")
    : stopped
      ? t("common.agent.stopped")
      : finished
        ? t("scopeGenerate.gen.finished")
        : started
          ? t("scopeGenerate.gen.interrupted")
          : null;
  const n = run.test_cases.length;
  const pct = Math.round((doneCount / agents.length) * 100);

  return (
    <PageFrame
      label={t("common.stepOf", { n: 2 })}
      title="Generate"
      lede={t("scopeGenerate.gen.lede")}
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote id="gen-note">
            {live
              ? t("scopeGenerate.gen.noteLive")
              : stopped
                ? t("scopeGenerate.gen.noteStopped")
                : importedDirectly
                  ? t(plural(locale, n, "scopeGenerate.gen.noteImportedOne", "scopeGenerate.gen.noteImportedMany"), { n })
                  : finished
                    ? t("scopeGenerate.gen.noteReady", { n })
                    : ""}
          </BarNote>
          {live && (
            <button type="button" className="ghost" onClick={onStop}>
              {t("scopeGenerate.gen.stop")}
            </button>
          )}
          <button
            type="button"
            className="primary"
            aria-disabled={!finished || undefined}
            aria-describedby="gen-note"
            onClick={() => finished && onContinue()}
          >
            {t("scopeGenerate.gen.continue")}
          </button>
        </>
      }
    >
      {importedDirectly ? (
        <div className="banner info" role="status">
          <Icon name="sheet" />
          <div className="grid gap-1">
            <b>{t("scopeGenerate.gen.importedTitle")}</b>
            <span>
              {t(plural(locale, n, "scopeGenerate.gen.importedBodyOne", "scopeGenerate.gen.importedBodyMany"), { n })}
            </span>
          </div>
        </div>
      ) : !state ? (
        <div className="empty">
          <Icon name="clock" />
          <span>{t("scopeGenerate.gen.empty")}</span>
        </div>
      ) : (
        <>
          <div className="status-line" aria-live="polite">
            <b>{state}</b>
            <span>{t("scopeGenerate.gen.elapsed", { time: fmtElapsed(elapsed) })}</span>
            <span>{t("scopeGenerate.gen.agentsDone", { done: doneCount, total: agents.length })}</span>
            {live && (
              <button type="button" className="ghost sm" onClick={onOpenHive}>
                {t("scopeGenerate.gen.watch")}
              </button>
            )}
          </div>
          <div className="prog" role="progressbar" aria-label={t("scopeGenerate.gen.progress")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
            <i style={{ width: `${pct}%` }} />
          </div>
          <h2 className="h2">{t("scopeGenerate.gen.agents")}</h2>
          <div className="rows">
            {agents.map((a, i) => (
              <div key={a.agent} className="row grid-cols-[22px_minmax(0,1fr)_auto]">
                <span className="text-faint" aria-hidden="true">
                  {i + 1}
                </span>
                <div>
                  <span className="t">{a.agent}</span>
                  <span className="d">{a.detail || (a.status === "waiting" ? t("scopeGenerate.gen.waitingTurn") : "")}</span>
                </div>
                {a.status === "done" ? (
                  <Pill tone="ok" icon="check">
                    {t("common.agent.done")}
                  </Pill>
                ) : a.status === "failed" ? (
                  <Pill tone="bad" icon="stop">
                    {t("common.agent.failed")}
                  </Pill>
                ) : a.status === "working" || a.status === "revising" ? (
                  live ? (
                    <Pill tone="acc" icon="spin">
                      {a.status === "revising" ? t("common.agent.revising") : t("common.agent.working")}
                    </Pill>
                  ) : (
                    <Pill icon="minus">{t("common.agent.stopped")}</Pill>
                  )
                ) : (
                  <Pill icon="clock">{t("common.agent.waiting")}</Pill>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </PageFrame>
  );
}
