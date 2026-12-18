"use client";

import { useEffect, useMemo, useState } from "react";
import type {
  ApiCheckResult,
  ApiLogEntry,
  AutomabilityTag,
  BrowserCompletedData,
  CaseTriageItem,
  DbCheckResult,
  DbConnectionTestResult,
  DbProfilePublic,
  ExecuteRequest,
  FixtureInfo,
  FlowAnalysisResult,
  FlowEstimate,
  Run,
  TestCase,
} from "@/types/api";
import type { SwarmView } from "@/lib/swarm";
import { overBudget } from "@/lib/stepBudget";
import { api } from "@/lib/api";
import {
  BarNote,
  errorMessage,
  fmtElapsed,
  fmtTokens,
  usageTokens,
  Icon,
  OutcomeBadge,
  PageFrame,
  Pill,
  Screenshot,
  Segmented,
  Switch,
} from "@/components/ui";
import { plural, useI18n, type Locale, type MessageKey, type Translate } from "@/lib/i18n";

const STEP_BUDGETS = ["15", "25", "40"] as const; // server hard ceiling is 40

type ScopeMode = "all" | "story" | "category" | "flow";
type StatusFilter = "all" | "not_run" | "failed_blocked";
type CategoryFacet = "category" | "dimension" | "severity" | "persona";
type ExecutionOrder = "parallel" | "sequential";

const SCOPE_OPTIONS: ReadonlyArray<readonly [ScopeMode, MessageKey]> = [
  ["all", "execute.scope.all"],
  ["story", "execute.scope.story"],
  ["category", "execute.scope.category"],
  ["flow", "execute.scope.flow"],
];

const FACET_OPTIONS: ReadonlyArray<readonly [CategoryFacet, MessageKey]> = [
  ["category", "execute.facet.category"],
  ["dimension", "execute.facet.dimension"],
  ["severity", "execute.facet.severity"],
  ["persona", "execute.facet.persona"],
];

const DIM_LABELS: Record<string, MessageKey> = {
  happy_path: "execute.dim.happyPath",
  edge_boundary: "execute.dim.edgeBoundary",
  negative_auth: "execute.dim.negativeAuth",
  manual: "execute.dim.manual",
  imported: "execute.dim.imported",
};

const SEV_ORDER = ["critical", "high", "medium", "low"];

const TRIAGE_META: Record<AutomabilityTag, { label: MessageKey; tone: "ok" | "acc" | "warn" | "bad" }> = {
  ui_ready: { label: "execute.triage.uiReady", tone: "ok" },
  needs_db: { label: "execute.triage.needsDb", tone: "acc" },
  multi_role: { label: "execute.triage.multiRole", tone: "warn" },
  manual_review: { label: "execute.triage.manualReview", tone: "bad" },
};

interface TestGroup {
  key: string;
  label: string;
  subtitle?: string;
  badge?: string;
  dependencyNotes?: string;
  automabilityCounts?: Record<string, number>;
  cases: TestCase[];
}

interface Props {
  run: Run;
  view: SwarmView;
  dbProfiles: DbProfilePublic[];
  liveSince: number | null;
  /** Test case ids of the run in flight (or last started in this tab). */
  planIds: string[];
  initialTest: string | null;
  error: string | null;
  onDismissError: () => void;
  onFlowAnalyzed?: (analysis: FlowAnalysisResult) => void;
  onExecute: (req: ExecuteRequest) => void;
  onStop: () => void;
  onContinue: () => void;
}

function formatDbCell(v: unknown): string {
  if (v === null || v === undefined) return "NULL";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function formatJsonExcerpt(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  try {
    return JSON.stringify(JSON.parse(trimmed), null, 2);
  } catch {
    return raw;
  }
}

function apiStatusTone(status: number): "ok" | "warn" | "bad" {
  if (status >= 200 && status < 400) return "ok";
  if (status >= 400 && status < 500) return "warn";
  return "bad";
}

function isApiErrorStatus(status: number): boolean {
  return status >= 400 || status < 200;
}

function ApiAssertionsEvidence({ checks }: { checks: ApiCheckResult[] }) {
  const { t } = useI18n();
  return (
    <div className="mt-4">
      <h2 className="h2 mt-4">{t("execute.api.assertions")}</h2>
      <div className="api-evi-list">
        {checks.map((chk, idx) => {
          const callPart = [chk.matched_method, chk.matched_path].filter(Boolean).join(" ");
          const statusPart =
            chk.matched_status !== null && chk.matched_status !== undefined ? String(chk.matched_status) : "";
          const callWithStatus =
            callPart && statusPart
              ? `${callPart} -> ${statusPart}`
              : callPart || (statusPart ? `HTTP ${statusPart}` : "");
          const stepPart =
            chk.matched_step !== null && chk.matched_step !== undefined && chk.matched_step > 0
              ? t("execute.stepN", { n: chk.matched_step })
              : "";
          const meta = [callWithStatus, stepPart].filter(Boolean).join(" · ");
          return (
            <div key={chk.check_id || idx} className="api-evi-card">
              <div className="api-evi-head">
                <Pill tone={chk.passed ? "ok" : "bad"} icon={chk.passed ? "check" : "stop"}>
                  {chk.passed ? t("execute.pass") : t("execute.fail")}
                </Pill>
                <span className="min-w-0 font-medium text-ink [overflow-wrap:anywhere]">{chk.label}</span>
                {meta && <span className="mono api-evi-meta">{meta}</span>}
              </div>
              {(!chk.error || chk.expected_summary || chk.actual_summary) && (
                <div className="api-evi-summary">
                  <div>
                    <span className="text-mute">{t("execute.expected")} </span>
                    <span>{chk.expected_summary || "—"}</span>
                  </div>
                  <div>
                    <span className="text-mute">{t("execute.actual")} </span>
                    <span>{chk.actual_summary || "—"}</span>
                  </div>
                </div>
              )}
              {chk.error && (
                <div className="banner bad m-0">
                  <Icon name="stop" />
                  <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{chk.error}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ApiLogInspector({ logs }: { logs: ApiLogEntry[] }) {
  const { t } = useI18n();
  const [filter, setFilter] = useState<"all" | "errors" | "mutations">("all");
  const errorCount = logs.filter((l) => isApiErrorStatus(l.status)).length;
  const mutationCount = logs.filter((l) => l.method.toUpperCase() !== "GET").length;
  const filtered = logs
    .map((log, originalIdx) => ({ log, originalIdx }))
    .filter(({ log }) => {
      if (filter === "errors") return isApiErrorStatus(log.status);
      if (filter === "mutations") return log.method.toUpperCase() !== "GET";
      return true;
    });

  return (
    <div className="mt-4">
      <div className="api-log-head">
        <h2 className="h2 m-0">{t("execute.api.logs")}</h2>
        <Segmented
          label={t("execute.api.filterLogs")}
          options={[
            ["all", t("execute.api.filterAll", { n: logs.length })],
            ["errors", `4xx / 5xx (${errorCount})`],
            ["mutations", t("execute.api.filterMutations", { n: mutationCount })],
          ] as const}
          value={filter}
          onChange={setFilter}
        />
      </div>
      {filtered.length === 0 ? (
        <div className="api-log-empty">
          {filter === "errors"
            ? t("execute.api.noErrors")
            : filter === "mutations"
              ? t("execute.api.noMutations")
              : t("execute.api.noLogs")}
        </div>
      ) : (
        <div className="api-log-list">
          {filtered.map(({ log, originalIdx }) => {
            const reqText = log.request_excerpt ? formatJsonExcerpt(log.request_excerpt) : "";
            const resText = log.response_excerpt ? formatJsonExcerpt(log.response_excerpt) : "";
            const hasMeta = Boolean(log.resource_type || log.content_type || log.timestamp);
            return (
              <details key={originalIdx} className="api-log-row">
                <summary className="api-log-summary">
                  <span className="api-method-pill">{log.method.toUpperCase()}</span>
                  <Pill tone={apiStatusTone(log.status)}>{log.status > 0 ? log.status : "ERR"}</Pill>
                  <span className="api-log-path mono min-w-0 [overflow-wrap:anywhere]">{log.path}</span>
                  <span className="api-log-meta">
                    {log.step_number > 0 && <span className="tag">{t("execute.stepN", { n: log.step_number })}</span>}
                    <span className="mono api-log-dur">{Math.round(log.duration_ms)} ms</span>
                    <span className="api-log-chevron" aria-hidden="true">
                      <Icon name="down" size={14} />
                    </span>
                  </span>
                </summary>
                <div className="api-log-body">
                  {hasMeta && (
                    <div className="api-log-meta-row mono">
                      {log.resource_type && <span>{t("execute.api.type", { type: log.resource_type })}</span>}
                      {log.content_type && <span>Content-Type: {log.content_type}</span>}
                      {log.timestamp && <span>{log.timestamp}</span>}
                    </div>
                  )}
                  {reqText && (
                    <div className="api-payload-block">
                      <div className="api-payload-label">{t("execute.api.requestPayload")}</div>
                      <pre className="api-json-pre">
                        <code>{reqText}</code>
                      </pre>
                    </div>
                  )}
                  {resText && (
                    <div className="api-payload-block">
                      <div className="api-payload-label">{t("execute.api.responsePayload")}</div>
                      <pre className="api-json-pre">
                        <code>{resText}</code>
                      </pre>
                    </div>
                  )}
                  {!reqText && !resText && (
                    <p className="hint m-0">{t("execute.api.noBody")}</p>
                  )}
                </div>
              </details>
            );
          })}
        </div>
      )}
    </div>
  );
}

function DbVerificationEvidence({ checks, top = false }: { checks: DbCheckResult[]; top?: boolean }) {
  const { t, locale } = useI18n();
  return (
    <div className={top ? "mt-2" : "mt-4"}>
      <h2 className={`h2 ${top ? "mt-0" : "mt-4"}`}>{t("execute.db.verification")}</h2>
      <div className="db-evi-list">
        {checks.map((chk, idx) => {
          const cols = chk.columns.length > 0 ? chk.columns : Object.keys(chk.sample_rows[0] ?? {});
          const meta = [
            chk.engine,
            t(plural(locale, chk.row_count, "execute.db.row", "execute.db.rows"), { n: chk.row_count }),
            `${Math.round(chk.duration_ms)} ms`,
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <div key={chk.check_id || idx} className="db-evi-card">
              <div className="db-evi-head">
                <Pill tone={chk.passed ? "ok" : "bad"} icon={chk.passed ? "check" : "stop"}>
                  {chk.passed ? t("execute.pass") : t("execute.fail")}
                </Pill>
                <span className="font-medium text-ink">{chk.label}</span>
                {meta && <span className="mono ml-auto text-[12px]">{meta}</span>}
              </div>
              {chk.error ? (
                <div className="banner bad m-0">
                  <Icon name="stop" />
                  <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{chk.error}</span>
                </div>
              ) : (
                <div className="db-evi-summary">
                  <div>
                    <span className="text-mute">{t("execute.expected")} </span>
                    <span>{chk.expected_summary || "—"}</span>
                  </div>
                  <div>
                    <span className="text-mute">{t("execute.actual")} </span>
                    <span>{chk.actual_summary || "—"}</span>
                  </div>
                </div>
              )}
              {chk.query && (
                <details className="db-evi-sql">
                  <summary>{t("execute.db.sqlQuery")}</summary>
                  <pre className="db-sql-pre">
                    <code>{chk.query}</code>
                  </pre>
                </details>
              )}
              {chk.sample_rows.length > 0 && cols.length > 0 && (
                <div className="db-sample-wrap relative overflow-x-auto">
                  <table className="db-sample-tbl">
                    <thead>
                      <tr>
                        {cols.map((c) => (
                          <th key={c}>{c}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {chk.sample_rows.map((row, ri) => (
                        <tr key={ri}>
                          {cols.map((c) => {
                            const raw = row[c];
                            return (
                              <td key={c}>
                                {raw === null || raw === undefined ? (
                                  <span className="text-faint">NULL</span>
                                ) : (
                                  formatDbCell(raw)
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function Evidence({ result }: { result: BrowserCompletedData }) {
  const steps = result.trajectory;
  const dbChecks = result.db_check_results ?? [];
  const apiLogs = result.api_logs ?? [];
  const apiChecks = result.api_check_results ?? [];
  const { t } = useI18n();
  const [picked, setPicked] = useState<number | null>(null);
  const k = picked ?? Math.max(0, steps.length - 1);
  const cur = steps[k];
  const shot = cur?.screenshot_path ?? result.final_screenshot_path;
  const isDbOnly =
    steps.length === 0 &&
    !result.final_screenshot_path &&
    apiLogs.length === 0 &&
    apiChecks.length === 0 &&
    (dbChecks.length > 0 || result.worker_name.startsWith("db-verifier"));

  return (
    <section className="evi" aria-labelledby="evi-h">
      <h2 className="h2 mt-0" id="evi-h">
        {t("execute.evidence")} · <span className="mono text-[15px]">{result.test_id}</span>
      </h2>
      {result.outcome !== "test_passed" && (
        <div className={`banner ${result.outcome === "bug_detected" ? "bad" : "warn"}`}>
          <Icon name={result.outcome === "bug_detected" ? "stop" : "warn"} />
          <div className="grid gap-1">
            <span>
              <b>{result.outcome === "bug_detected" ? t("execute.evi.failed") : t("execute.evi.blocked")}</b>{" "}
              {result.failure_reason ?? result.evidence_summary}
            </span>
            {result.outcome === "agent_blocked" && result.blocker_action_needed && (
              <span>
                <b>{t("execute.evi.actionNeeded")}</b> {result.blocker_action_needed}
              </span>
            )}
          </div>
        </div>
      )}
      {"captured_vars" in result && result.captured_vars && Object.keys(result.captured_vars).length > 0 && (
        <p className="d mt-2 text-[13px]">
          <b>{t("execute.evi.passedToNext")}</b>{" "}
          <span className="mono">
            {Object.entries(result.captured_vars)
              .map(([k, v]) => `${k}=${v}`)
              .join(", ")}
          </span>
        </p>
      )}
      {isDbOnly ? (
        <>
          {result.evidence_summary && <p className="hint mt-0">{result.evidence_summary}</p>}
          {dbChecks.length > 0 && <DbVerificationEvidence checks={dbChecks} top />}
        </>
      ) : (
        <>
          <Screenshot path={shot} alt={t("execute.evi.shotAlt", { id: result.test_id, step: cur?.step ?? t("execute.evi.final") })} />
          {steps.length > 0 && (
            <div className="film" role="group" aria-label={t("execute.evi.steps")}>
              {steps.map((s, i) => (
                <button
                  key={i}
                  type="button"
                  aria-current={i === k}
                  aria-label={`${t("execute.stepN", { n: s.step })}: ${s.action}${s.target ? ` ${s.target}` : ""}`}
                  onClick={() => setPicked(i)}
                >
                  <Screenshot path={s.screenshot_path} alt="" />
                  <span>{t("execute.stepN", { n: s.step })}</span>
                </button>
              ))}
            </div>
          )}
          <p className="hint mt-2">{result.evidence_summary}</p>
          {steps.length > 0 && (
            <>
              <h2 className="h2 mt-4">{t("execute.evi.actionLog")}</h2>
              <ol className="log">
                {steps.map((s, i) => (
                  <li key={i} aria-current={i === k || undefined}>
                    <span>{s.step}</span>
                    <div>
                      <div>{s.thought || s.action}</div>
                      <div className="mono break-all">
                        {s.action}
                        {s.target ? ` ${s.target}` : ""}
                      </div>
                      {s.warning && <div className="text-[13px] text-warn">{s.warning}</div>}
                    </div>
                  </li>
                ))}
              </ol>
            </>
          )}
          {(result.deviation_notes?.length ?? 0) > 0 && (
            <>
              <h2 className="h2 mt-4">{t("execute.evi.deviations")}</h2>
              <ul className="m-0 list-disc pl-5 text-[13px] text-mute">
                {result.deviation_notes!.map((d, i) => (
                  <li key={i} className="py-1">
                    {d}
                  </li>
                ))}
              </ul>
            </>
          )}
          {apiChecks.length > 0 && <ApiAssertionsEvidence checks={apiChecks} />}
          {apiLogs.length > 0 ? (
            <ApiLogInspector logs={apiLogs} />
          ) : (result.network_summary?.length ?? 0) > 0 ? (
            <>
              <h2 className="h2 mt-4">{t("execute.evi.network")}</h2>
              <ul className="mono m-0 list-none p-0 text-[12px] text-mute">
                {result.network_summary!.map((n, i) => (
                  <li key={i} className="break-all border-b border-line py-1">
                    {n}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          {dbChecks.length > 0 && <DbVerificationEvidence checks={dbChecks} />}
        </>
      )}
      {result.console_errors.length > 0 && (
        <>
          <h2 className="h2 mt-4">{t("execute.evi.consoleErrors")}</h2>
          <ul className="mono m-0 list-none p-0 text-bad">
            {result.console_errors.map((e, i) => (
              <li key={i} className="break-all border-b border-line py-1.5">
                {e}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function outcomeExtra(res: BrowserCompletedData, t: Translate, locale: Locale): string {
  const dbCount = res.db_check_results?.length ?? 0;
  const dbPassed = res.db_check_results?.filter((c) => c.passed).length ?? 0;
  const apiCount = res.api_check_results?.length ?? 0;
  const apiPassed = res.api_check_results?.filter((c) => c.passed).length ?? 0;
  if (res.worker_name.startsWith("api-verifier")) return ` · ${apiPassed}/${apiCount} API`;
  if (res.steps_taken === 0 && (dbCount > 0 || res.worker_name.startsWith("db-verifier")) && apiCount === 0) {
    return dbCount > 0 ? ` · ${dbPassed}/${dbCount} DB` : " · DB";
  }
  const parts = [t(plural(locale, res.steps_taken, "execute.nStep", "execute.nSteps"), { n: res.steps_taken })];
  if (apiCount > 0) parts.push(`${apiPassed}/${apiCount} API`);
  if (dbCount > 0) parts.push(`${dbPassed}/${dbCount} DB`);
  const tokens = usageTokens(res.token_usage);
  if (tokens > 0) parts.push(`${fmtTokens(tokens)} tok`);
  return ` · ${parts.join(" · ")}`;
}

function AutomabilitySummary({ counts }: { counts?: Record<string, number> }) {
  const { t } = useI18n();
  if (!counts) return null;
  const entries = (["ui_ready", "needs_db", "multi_role", "manual_review"] as const).filter(
    (tag) => (counts[tag] ?? 0) > 0,
  );
  if (entries.length === 0) return null;
  return (
    <>
      {entries.map((tag) => (
        <Pill key={tag} tone={TRIAGE_META[tag].tone}>
          {counts[tag]} {t(TRIAGE_META[tag].label)}
        </Pill>
      ))}
    </>
  );
}

function GroupCard({
  group,
  selectedIds,
  expanded,
  resultsById,
  triageById,
  showOrderIndex,
  onToggleExpand,
  onToggleGroup,
  onToggleCase,
}: {
  group: TestGroup;
  selectedIds: Set<string>;
  expanded: boolean;
  resultsById: Record<string, BrowserCompletedData | undefined>;
  triageById?: Record<string, CaseTriageItem>;
  showOrderIndex?: boolean;
  onToggleExpand: () => void;
  onToggleGroup: (checked: boolean) => void;
  onToggleCase: (id: string) => void;
}) {
  const { t } = useI18n();
  const countInGroup = group.cases.length;
  const checkedCount = group.cases.filter((c) => selectedIds.has(c.id)).length;
  const allChecked = countInGroup > 0 && checkedCount === countInGroup;
  const partial = checkedCount > 0 && checkedCount < countInGroup;

  const passedInGroup = group.cases.filter((c) => resultsById[c.id]?.outcome === "test_passed").length;
  const issueInGroup = group.cases.filter((c) => {
    const o = resultsById[c.id]?.outcome;
    return o === "bug_detected" || o === "agent_blocked";
  }).length;

  return (
    <div className={`sel-card ${checkedCount > 0 ? "active" : ""}`}>
      <div className="sel-card-head">
        <input
          type="checkbox"
          aria-label={t("execute.group.select", { label: group.label })}
          checked={allChecked}
          ref={(el) => {
            if (el) el.indeterminate = partial;
          }}
          onChange={(e) => onToggleGroup(e.target.checked)}
        />
        <button type="button" className="sel-card-btn" aria-expanded={expanded} onClick={onToggleExpand}>
          <span className="sel-card-title">
            {group.badge && <span className="tag">{group.badge}</span>}
            <span>{group.label}</span>
          </span>
          {group.subtitle && <span className="text-[13px] text-mute">{group.subtitle}</span>}
          <span className="sel-card-meta">
            <span>{t("execute.group.selected", { n: checkedCount, total: countInGroup })}</span>
            {passedInGroup > 0 && <span className="text-ok">{t("execute.group.passed", { n: passedInGroup })}</span>}
            {issueInGroup > 0 && <span className="text-warn">{t("execute.group.failedBlocked", { n: issueInGroup })}</span>}
            {group.dependencyNotes && <span>· {group.dependencyNotes}</span>}
          </span>
          {group.automabilityCounts && (
            <span className="mt-1 flex flex-wrap gap-1.5">
              <AutomabilitySummary counts={group.automabilityCounts} />
            </span>
          )}
        </button>
        <button
          type="button"
          className="icon-btn"
          aria-label={t(expanded ? "execute.group.collapse" : "execute.group.expand", { label: group.label })}
          aria-expanded={expanded}
          onClick={onToggleExpand}
        >
          <Icon name={expanded ? "up" : "down"} size={15} />
        </button>
      </div>
      {expanded && (
        <div className="sel-card-body">
          {group.cases.map((tc, idx) => {
            const res = resultsById[tc.id];
            const triage = triageById?.[tc.id];
            return (
              <label key={tc.id} className="sel-tc cursor-pointer">
                <input
                  type="checkbox"
                  checked={selectedIds.has(tc.id)}
                  onChange={() => onToggleCase(tc.id)}
                />
                <span className="mono whitespace-nowrap">
                  {showOrderIndex ? `${idx + 1}. ` : ""}
                  {tc.test_id}
                </span>
                <span className="sel-tc-title">
                  <span className="text-ink">{tc.title}</span>
                  {triage && (
                    <Pill tone={TRIAGE_META[triage.automability].tone}>
                      {t(TRIAGE_META[triage.automability].label)}
                    </Pill>
                  )}
                  {triage?.reason && <span className="sel-tc-reason">{triage.reason}</span>}
                </span>
                <span className="justify-self-end">
                  {res ? (
                    <OutcomeBadge outcome={res.outcome} />
                  ) : (
                    <span className="tag">{t("common.status.notRun")}</span>
                  )}
                </span>
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default function Execute({
  run,
  view,
  dbProfiles,
  liveSince,
  planIds,
  initialTest,
  error,
  onDismissError,
  onFlowAnalyzed,
  onExecute,
  onStop,
  onContinue,
}: Props) {
  const { t, tr, locale } = useI18n();
  const agy = run.model_pairing.provider === "agy";
  const [picked, setPicked] = useState<"1" | "2" | "3">("2");
  const concurrency = agy ? "1" : picked;
  const [ignoreHttps, setIgnoreHttps] = useState(false);
  const [fullPageShots, setFullPageShots] = useState(false);
  const [maskPii, setMaskPii] = useState(false);
  const [maskUsername, setMaskUsername] = useState(false);
  const [fixtures, setFixtures] = useState<FixtureInfo[]>([]);
  const [fixtureError, setFixtureError] = useState<string | null>(null);
  const [fixtureBusy, setFixtureBusy] = useState(false);
  useEffect(() => {
    let alive = true;
    api
      .listFixtures(run.id)
      .then((list) => alive && setFixtures(list))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [run.id]);
  const fixtureAction = async (fn: () => Promise<FixtureInfo[]>) => {
    setFixtureBusy(true);
    setFixtureError(null);
    try {
      setFixtures(await fn());
    } catch (e) {
      setFixtureError(errorMessage(e));
    } finally {
      setFixtureBusy(false);
    }
  };
  const [stepBudget, setStepBudget] = useState<(typeof STEP_BUDGETS)[number]>("15");
  const maxSteps = Number(stepBudget);
  const [headless, setHeadless] = useState(true);
  const [readonlyMode, setReadonlyMode] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [apiToken, setApiToken] = useState("");
  const [roleCreds, setRoleCreds] = useState<Record<string, { username: string; password: string }>>({});
  const [extraRoles, setExtraRoles] = useState<string[]>([]);
  const [newRole, setNewRole] = useState("");
  const [pickedDbMode, setPickedDbMode] = useState<"profile" | "dsn" | null>(null);
  const [pickedDbProfile, setPickedDbProfile] = useState<string | null>(null);
  const [dbDsn, setDbDsn] = useState("");
  const [testingDb, setTestingDb] = useState(false);
  const [dbTestResult, setDbTestResult] = useState<DbConnectionTestResult | null>(null);
  const [dbTestError, setDbTestError] = useState<string | null>(null);
  const [sel, setSel] = useState<string | null>(initialTest);
  const [now, setNow] = useState(() => Date.now());

  // Selective test scope state
  const [scopeMode, setScopeMode] = useState<ScopeMode>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [categoryFacet, setCategoryFacet] = useState<CategoryFacet>("category");
  const [selectedByMode, setSelectedByMode] = useState<Record<"story" | "category" | "flow", Set<string>>>(() => ({
    story: new Set(),
    category: new Set(),
    flow: new Set(),
  }));
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => new Set());
  const [executionOrderOverride, setExecutionOrderOverride] = useState<ExecutionOrder | null>(null);
  const [stopOnFailure, setStopOnFailure] = useState(false);
  const [pickerOpenAfterResults, setPickerOpenAfterResults] = useState(false);

  // Opt-in AI Flow estimate & analysis state
  const [flowEstimate, setFlowEstimate] = useState<FlowEstimate | null>(null);
  const [estimateError, setEstimateError] = useState<string | null>(null);
  const [analyzingFlows, setAnalyzingFlows] = useState(false);
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);
  const [showReanalyzeConfirm, setShowReanalyzeConfirm] = useState(false);

  const live = liveSince !== null;
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [live]);

  const approved = useMemo(() => run.test_cases.filter((t) => t.approved), [run.test_cases]);
  const approvedById = useMemo(() => {
    const map = new Map<string, TestCase>();
    for (const tc of approved) map.set(tc.id, tc);
    return map;
  }, [approved]);

  // Fetch 0-token flow estimate when user visits the AI Flow tab (never triggers LLM analysis).
  useEffect(() => {
    if (scopeMode !== "flow") return;
    let cancelled = false;
    api.flowEstimate(run.id).then(
      (est) => {
        if (cancelled) return;
        setFlowEstimate(est);
        setEstimateError(null);
      },
      (e) => {
        if (cancelled) return;
        setEstimateError(errorMessage(e));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [scopeMode, run.id, run.updated_at, run.flow_analysis]);

  const results = run.test_cases
    .map((t) => view.results[t.id])
    .filter((r): r is BrowserCompletedData => !!r);
  const pre = !live && results.length === 0;
  const failed = results.filter((r) => r.outcome === "bug_detected");
  const blocked = results.filter((r) => r.outcome === "agent_blocked");
  const notPassed = results.filter((r) => r.outcome !== "test_passed");
  const notRunCount = approved.filter((t) => !view.results[t.id]).length;

  // Apply quick status filter to approved cases
  const filteredApproved = useMemo(() => {
    if (statusFilter === "not_run") {
      return approved.filter((t) => !view.results[t.id]);
    }
    if (statusFilter === "failed_blocked") {
      return approved.filter((t) => {
        const o = view.results[t.id]?.outcome;
        return o === "bug_detected" || o === "agent_blocked";
      });
    }
    return approved;
  }, [approved, statusFilter, view.results]);

  const reqTitleMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const r of run.requirements) map.set(r.req_id, r.title);
    return map;
  }, [run.requirements]);

  // Deterministic Story groups (0 tokens)
  const storyGroups = useMemo<TestGroup[]>(() => {
    const buckets = new Map<string, TestCase[]>();
    for (const tc of filteredApproved) {
      const primaryReq = tc.source_req_ids[0]?.trim() || "__unlinked__";
      const list = buckets.get(primaryReq);
      if (list) list.push(tc);
      else buckets.set(primaryReq, [tc]);
    }
    const groups: TestGroup[] = [];
    for (const [reqId, cases] of buckets.entries()) {
      if (reqId === "__unlinked__") {
        groups.push({
          key: "story:__unlinked__",
          label: t("execute.story.unlinked"),
          subtitle: t("execute.story.unlinkedHint"),
          cases,
        });
      } else {
        const title = reqTitleMap.get(reqId);
        groups.push({
          key: `story:${reqId}`,
          badge: reqId,
          label: title && title !== reqId ? title : reqId,
          cases,
        });
      }
    }
    return groups;
  }, [filteredApproved, reqTitleMap, t]);

  // Deterministic Category groups (0 tokens)
  const categoryGroups = useMemo<TestGroup[]>(() => {
    const buckets = new Map<string, TestCase[]>();
    const dimLabel = (d: string) => (DIM_LABELS[d] ? t(DIM_LABELS[d]) : d);
    for (const tc of filteredApproved) {
      let bucketKey = "";
      if (categoryFacet === "category") {
        bucketKey = (tc.category || "").trim() || tc.dimension || "";
      } else if (categoryFacet === "dimension") {
        bucketKey = tc.dimension || "";
      } else if (categoryFacet === "severity") {
        bucketKey = tc.severity || "high";
      } else {
        bucketKey = (tc.persona || "").trim() || "default_user";
      }
      const list = buckets.get(bucketKey);
      if (list) list.push(tc);
      else buckets.set(bucketKey, [tc]);
    }
    // Keys stay language-neutral (raw dimension ids) so selections survive a language switch.
    const labelOf = (k: string) =>
      categoryFacet === "severity"
        ? SEV_ORDER.includes(k)
          ? t(`common.sev.${k}` as MessageKey)
          : k[0].toUpperCase() + k.slice(1)
        : k
          ? dimLabel(k)
          : t("execute.general");
    const keys = Array.from(buckets.keys());
    if (categoryFacet === "severity") {
      keys.sort((a, b) => {
        const ia = SEV_ORDER.indexOf(a);
        const ib = SEV_ORDER.indexOf(b);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      });
    } else {
      keys.sort((a, b) => labelOf(a).localeCompare(labelOf(b)));
    }
    return keys.map((k) => ({
      key: `cat:${categoryFacet}:${k}`,
      label: labelOf(k),
      cases: buckets.get(k) ?? [],
    }));
  }, [filteredApproved, categoryFacet, t]);

  // AI Flow groups (from cached run.flow_analysis)
  const cachedFlowAnalysis = run.flow_analysis ?? null;
  const filteredIdSet = useMemo(() => new Set(filteredApproved.map((t) => t.id)), [filteredApproved]);

  const flowGroups = useMemo<TestGroup[]>(() => {
    if (!cachedFlowAnalysis) return [];
    const groups: TestGroup[] = [];
    for (const fl of [...cachedFlowAnalysis.flows].sort((a, b) => a.recommended_order - b.recommended_order)) {
      const cases = fl.test_case_ids
        .filter((cid) => filteredIdSet.has(cid))
        .map((cid) => approvedById.get(cid))
        .filter((tc): tc is TestCase => Boolean(tc));
      if (cases.length === 0) continue;
      const counts: Record<string, number> = {
        ui_ready: 0,
        needs_db: 0,
        multi_role: 0,
        manual_review: 0,
      };
      for (const tc of cases) {
        const tag = cachedFlowAnalysis.case_triage[tc.id]?.automability ?? "ui_ready";
        counts[tag] = (counts[tag] ?? 0) + 1;
      }
      groups.push({
        key: `flow:${fl.id}`,
        badge: `Flow #${fl.recommended_order}`,
        label: fl.name,
        subtitle: fl.description || undefined,
        dependencyNotes: fl.dependency_notes || undefined,
        automabilityCounts: counts,
        cases,
      });
    }
    return groups;
  }, [cachedFlowAnalysis, filteredIdSet, approvedById]);

  // Compute the final ordered list of test case IDs to execute for the active scope mode.
  const selectedCaseIds = useMemo<string[]>(() => {
    if (scopeMode === "all") {
      return filteredApproved.map((t) => t.id);
    }
    const modeSet = selectedByMode[scopeMode];
    if (scopeMode === "flow") {
      // Preserve AI dependency order: Flow #1 -> Flow #2 -> ... and ordered TCs inside each flow.
      const ordered: string[] = [];
      const seen = new Set<string>();
      for (const grp of flowGroups) {
        for (const tc of grp.cases) {
          if (modeSet.has(tc.id) && !seen.has(tc.id)) {
            seen.add(tc.id);
            ordered.push(tc.id);
          }
        }
      }
      return ordered;
    }
    return filteredApproved.filter((t) => modeSet.has(t.id)).map((t) => t.id);
  }, [scopeMode, filteredApproved, selectedByMode, flowGroups]);

  const selectedCases = useMemo(
    () => selectedCaseIds.map((id) => approvedById.get(id)).filter((tc): tc is TestCase => Boolean(tc)),
    [selectedCaseIds, approvedById],
  );
  const longCases = selectedCases.filter(
    (tc) => ["ui", "ui_db"].includes(tc.execution_mode ?? "ui") && overBudget(tc.navigation_goal, maxSteps),
  );
  const fittingBudget = STEP_BUDGETS.find((b) => longCases.every((tc) => !overBudget(tc.navigation_goal, Number(b))));

  const needsDb = selectedCases.some(
    (t) => ["ui_db", "db_only"].includes(t.execution_mode ?? "ui") || (t.db_checks?.length ?? 0) > 0,
  );
  const hasApiOnly = selectedCases.some((t) => t.execution_mode === "api_only");
  const allDbOnly =
    selectedCases.length > 0 && selectedCases.every((t) => (t.execution_mode ?? "ui") === "db_only");

  const batchPersonas = useMemo(
    () => [
      ...new Set(
        selectedCases
          .filter((t) => !["db_only", "api_only"].includes(t.execution_mode ?? "ui"))
          .map((t) => t.persona.trim())
          .filter(Boolean),
      ),
    ],
    [selectedCases],
  );
  const roleRows = [...batchPersonas, ...extraRoles.filter((r) => !batchPersonas.includes(r))];
  const setRoleField = (role: string, field: "username" | "password", value: string) =>
    setRoleCreds((prev) => ({
      ...prev,
      [role]: { username: prev[role]?.username ?? "", password: prev[role]?.password ?? "", [field]: value },
    }));
  const addRole = () => {
    const r = newRole.trim();
    if (r && !roleRows.includes(r)) setExtraRoles((prev) => [...prev, r]);
    setNewRole("");
  };

  const effectiveOrder: ExecutionOrder =
    executionOrderOverride ?? (scopeMode === "flow" ? "sequential" : "parallel");

  const dbMode: "profile" | "dsn" =
    pickedDbMode === "profile" && dbProfiles.length === 0
      ? "dsn"
      : (pickedDbMode ?? (dbProfiles.length > 0 ? "profile" : "dsn"));
  const dbProfile =
    pickedDbProfile !== null && dbProfiles.some((p) => p.name === pickedDbProfile)
      ? pickedDbProfile
      : (dbProfiles[0]?.name ?? "");
  const canTestDb = dbMode === "profile" ? Boolean(dbProfile) : Boolean(dbDsn.trim());

  const updateModeSelection = (mode: "story" | "category" | "flow", updater: (prev: Set<string>) => Set<string>) => {
    setSelectedByMode((prev) => ({
      ...prev,
      [mode]: updater(prev[mode]),
    }));
  };

  const toggleGroupSelection = (mode: "story" | "category" | "flow", group: TestGroup, checked: boolean) => {
    updateModeSelection(mode, (prev) => {
      const next = new Set(prev);
      for (const tc of group.cases) {
        if (checked) next.add(tc.id);
        else next.delete(tc.id);
      }
      return next;
    });
  };

  const toggleSingleSelection = (mode: "story" | "category" | "flow", id: string) => {
    updateModeSelection(mode, (prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const selectAllInGroups = (mode: "story" | "category" | "flow", groups: TestGroup[]) => {
    updateModeSelection(mode, () => {
      const next = new Set<string>();
      for (const g of groups) {
        for (const tc of g.cases) next.add(tc.id);
      }
      return next;
    });
  };

  const clearModeSelection = (mode: "story" | "category" | "flow") => {
    updateModeSelection(mode, () => new Set());
  };

  const selectUiReadyInFlows = () => {
    if (!cachedFlowAnalysis) return;
    updateModeSelection("flow", () => {
      const next = new Set<string>();
      for (const grp of flowGroups) {
        for (const tc of grp.cases) {
          const tag = cachedFlowAnalysis.case_triage[tc.id]?.automability ?? "ui_ready";
          if (tag === "ui_ready") next.add(tc.id);
        }
      }
      return next;
    });
  };

  const toggleExpand = (key: string) => {
    setExpandedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const runAnalyzeFlows = async () => {
    if (analyzingFlows) return;
    setAnalyzingFlows(true);
    setAnalyzeError(null);
    try {
      const res = await api.analyzeFlows(run.id);
      onFlowAnalyzed?.(res);
      setShowReanalyzeConfirm(false);
      // Pre-select UI-ready cases from the fresh flow analysis so user can immediately review or run.
      const uiReady = new Set<string>();
      for (const fl of res.flows) {
        for (const cid of fl.test_case_ids) {
          const tag = res.case_triage[cid]?.automability ?? "ui_ready";
          if (tag === "ui_ready") uiReady.add(cid);
        }
      }
      setSelectedByMode((prev) => ({
        ...prev,
        flow: uiReady.size > 0 ? uiReady : new Set(res.flows.flatMap((f) => f.test_case_ids)),
      }));
    } catch (e) {
      setAnalyzeError(errorMessage(e));
    } finally {
      setAnalyzingFlows(false);
    }
  };

  const testDbConnection = async () => {
    if (testingDb || !canTestDb) return;
    const body: { db_profile?: string; db_dsn?: string } =
      dbMode === "profile" ? { db_profile: dbProfile } : { db_dsn: dbDsn.trim() };
    setTestingDb(true);
    setDbTestResult(null);
    setDbTestError(null);
    try {
      const res = await api.testDbConnection(body);
      setDbTestResult(res);
    } catch (e) {
      setDbTestError(errorMessage(e));
    } finally {
      setTestingDb(false);
    }
  };

  const start = (ids: string[], opts?: { order?: ExecutionOrder; stopEarly?: boolean }) => {
    if (ids.length === 0) return;
    const order = opts?.order ?? effectiveOrder;
    const stopEarly = opts?.stopEarly ?? (order === "sequential" && stopOnFailure);
    const req: ExecuteRequest = {
      test_case_ids: ids,
      concurrency: order === "sequential" ? 1 : (Number(concurrency) as 1 | 2 | 3),
      execution_order: order,
      stop_on_failure: stopEarly,
      headless,
      readonly_mode: readonlyMode,
      max_steps: maxSteps,
      ignore_https_errors: ignoreHttps,
      full_page_screenshots: fullPageShots,
      mask_pii_screenshots: maskPii,
      mask_username: maskUsername,
    };
    if (username.trim()) req.login_username = username.trim();
    if (password) req.login_password = password;
    if (apiToken) req.api_token = apiToken;
    const roleCredentials = roleRows.flatMap((role) => {
      const c = roleCreds[role];
      return c?.username.trim() ? [{ role, username: c.username.trim(), password: c.password }] : [];
    });
    if (roleCredentials.length > 0) req.role_credentials = roleCredentials;
    if (dbMode === "dsn" && dbDsn.trim()) {
      req.db_dsn = dbDsn.trim();
    } else if (dbMode === "profile" && dbProfile && (needsDb || pickedDbMode !== null || pickedDbProfile !== null)) {
      req.db_profile = dbProfile;
    }
    setPassword(""); // runtime only: never kept after the request is sent
    setApiToken("");
    setRoleCreds((prev) =>
      Object.fromEntries(Object.entries(prev).map(([k, v]) => [k, { ...v, password: "" }])),
    ); // role passwords are runtime only too
    setDbDsn(""); // runtime only: never kept after the request is sent
    setDbTestResult(null);
    setDbTestError(null);
    setSel(null);
    setPickerOpenAfterResults(false);
    onExecute(req);
  };

  const dbSettingsRows = (
    <>
      <div className="row">
        <div>
          <span className="t">{t("execute.db.target")}</span>
          <span className="d">
            {dbProfiles.length > 0 ? t("execute.db.targetHint") : t("execute.db.targetHintNoProfiles")}
          </span>
        </div>
        <Segmented
          label={t("execute.db.target")}
          options={[
            ["profile", t("execute.db.configuredProfile")],
            ["dsn", t("execute.db.transientDsn")],
          ] as const}
          value={dbMode}
          onChange={(nextMode) => {
            setPickedDbMode(nextMode);
            setDbTestResult(null);
            setDbTestError(null);
          }}
          disabled={dbProfiles.length === 0 ? ["profile"] : []}
        />
      </div>
      {dbMode === "profile" && dbProfiles.length > 0 ? (
        <div className="row">
          <div>
            <label className="t" htmlFor="ex-db-profile">
              {t("execute.db.profile")}
            </label>
            <span className="d">{t("execute.db.profileHint")}</span>
          </div>
          <select
            id="ex-db-profile"
            className="field min-w-0 sm:w-80"
            value={dbProfile}
            onChange={(e) => {
              setPickedDbProfile(e.target.value);
              setDbTestResult(null);
              setDbTestError(null);
            }}
          >
            {dbProfiles.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} ({p.engine} · {p.masked_target})
              </option>
            ))}
          </select>
        </div>
      ) : (
        <div className="row">
          <div>
            <label className="t" htmlFor="ex-db-dsn">
              {t("execute.db.dsn")}
            </label>
            <span className="d" id="ex-db-dsn-hint">
              {t("execute.db.dsnHint")}
            </span>
          </div>
          <input
            id="ex-db-dsn"
            className="field min-w-0 sm:w-80"
            type="password"
            autoComplete="new-password"
            aria-describedby="ex-db-dsn-hint"
            placeholder={t("execute.db.dsnPlaceholder")}
            value={dbDsn}
            onChange={(e) => {
              setDbDsn(e.target.value);
              setDbTestResult(null);
              setDbTestError(null);
            }}
          />
        </div>
      )}
      <div className="row stack">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="ghost sm"
            disabled={!canTestDb || testingDb}
            onClick={() => void testDbConnection()}
          >
            {testingDb && <Icon name="spin" size={14} />}
            {testingDb ? t("execute.db.testing") : t("execute.db.testConnection")}
          </button>
          {dbTestResult && (
            <>
              <Pill tone={dbTestResult.ok ? "ok" : "bad"} icon={dbTestResult.ok ? "check" : "stop"}>
                {dbTestResult.ok ? "OK" : t("common.status.failed")}
                {dbTestResult.engine ? ` · ${dbTestResult.engine}` : ""}
                {` · ${Math.round(dbTestResult.latency_ms)} ms`}
              </Pill>
              {dbTestResult.detail && (
                <span
                  className={`min-w-0 max-w-full [overflow-wrap:anywhere] text-[13px] ${
                    dbTestResult.ok ? "text-mute" : "text-bad"
                  }`}
                >
                  {dbTestResult.detail}
                </span>
              )}
            </>
          )}
          {dbTestError && (
            <>
              <Pill tone="bad" icon="stop">
                {t("common.status.failed")}
              </Pill>
              <span className="min-w-0 max-w-full [overflow-wrap:anywhere] text-[13px] text-bad">{dbTestError}</span>
            </>
          )}
        </div>
      </div>
    </>
  );

  const selectionPanel = (
    <section className="sel-panel" aria-labelledby="sel-scope-h">
      <div className="sel-bar">
        <div>
          <h2 className="h2 m-0" id="sel-scope-h">
            {t("execute.sel.title")}
          </h2>
          <p className="hint m-0">{t("execute.sel.lede")}</p>
        </div>
        <Segmented
          label={t("execute.sel.mode")}
          options={SCOPE_OPTIONS.map(([v, k]) => [v, t(k)] as const)}
          value={scopeMode}
          onChange={(nextMode) => {
            setScopeMode(nextMode);
            setExecutionOrderOverride(null);
          }}
        />
      </div>

      {/* Quick status filter */}
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("execute.filter.aria")}>
        <span className="text-[13px] text-mute">{t("execute.filter.label")}</span>
        {(
          [
            ["all", t("execute.filter.allApproved", { n: approved.length })],
            ["not_run", t("execute.filter.notRun", { n: notRunCount })],
            ["failed_blocked", t("execute.filter.failedBlocked", { n: notPassed.length })],
          ] as const
        ).map(([val, label]) => (
          <button
            key={val}
            type="button"
            className="chip-btn choice"
            aria-pressed={statusFilter === val}
            onClick={() => setStatusFilter(val)}
          >
            {label}
          </button>
        ))}
      </div>

      {scopeMode === "all" && (
        <div className="import-source-bar">
          <div className="min-w-0">
            <div className="font-medium text-ink">
              {t(plural(locale, selectedCaseIds.length, "execute.all.queuedOne", "execute.all.queued"), {
                n: selectedCaseIds.length,
              })}
            </div>
            <div className="text-[13px] text-mute">{t("execute.all.hint")}</div>
          </div>
          <Pill tone="acc">{t("execute.nSelected", { n: selectedCaseIds.length })}</Pill>
        </div>
      )}

      {scopeMode === "story" && (
        <div className="grid gap-2.5">
          <div className="sel-bar">
            <span className="text-[13px] text-mute">
              {t(plural(locale, storyGroups.length, "execute.story.countOne", "execute.story.count"), {
                n: storyGroups.length,
              })}
            </span>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="ghost sm"
                disabled={storyGroups.length === 0}
                onClick={() => selectAllInGroups("story", storyGroups)}
              >
                {t("execute.selectAll")}
              </button>
              <button
                type="button"
                className="ghost sm"
                disabled={selectedByMode.story.size === 0}
                onClick={() => clearModeSelection("story")}
              >
                {t("common.clear")}
              </button>
            </div>
          </div>
          {storyGroups.length === 0 ? (
            <div className="empty">{t("execute.emptyFilter")}</div>
          ) : (
            <div className="sel-list">
              {storyGroups.map((grp) => (
                <GroupCard
                  key={grp.key}
                  group={grp}
                  selectedIds={selectedByMode.story}
                  expanded={expandedGroups.has(grp.key)}
                  resultsById={view.results}
                  onToggleExpand={() => toggleExpand(grp.key)}
                  onToggleGroup={(checked) => toggleGroupSelection("story", grp, checked)}
                  onToggleCase={(id) => toggleSingleSelection("story", id)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {scopeMode === "category" && (
        <div className="grid gap-2.5">
          <div className="sel-bar">
            <Segmented
              label={t("execute.facet.label")}
              options={FACET_OPTIONS.map(([v, k]) => [v, t(k)] as const)}
              value={categoryFacet}
              onChange={setCategoryFacet}
            />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="ghost sm"
                disabled={categoryGroups.length === 0}
                onClick={() => selectAllInGroups("category", categoryGroups)}
              >
                {t("execute.selectAll")}
              </button>
              <button
                type="button"
                className="ghost sm"
                disabled={selectedByMode.category.size === 0}
                onClick={() => clearModeSelection("category")}
              >
                {t("common.clear")}
              </button>
            </div>
          </div>
          {categoryGroups.length === 0 ? (
            <div className="empty">{t("execute.emptyFilter")}</div>
          ) : (
            <div className="sel-list">
              {categoryGroups.map((grp) => (
                <GroupCard
                  key={grp.key}
                  group={grp}
                  selectedIds={selectedByMode.category}
                  expanded={expandedGroups.has(grp.key)}
                  resultsById={view.results}
                  onToggleExpand={() => toggleExpand(grp.key)}
                  onToggleGroup={(checked) => toggleGroupSelection("category", grp, checked)}
                  onToggleCase={(id) => toggleSingleSelection("category", id)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {scopeMode === "flow" && (
        <div className="grid gap-3">
          {estimateError && (
            <div className="banner bad m-0" role="alert">
              <Icon name="stop" />
              <span className="flex-1">{estimateError}</span>
            </div>
          )}
          {analyzeError && (
            <div className="banner bad m-0" role="alert">
              <Icon name="stop" />
              <span className="flex-1">{analyzeError}</span>
              <button type="button" className="icon-btn" aria-label={t("common.dismissError")} onClick={() => setAnalyzeError(null)}>
                <Icon name="x" />
              </button>
            </div>
          )}

          {(!cachedFlowAnalysis || showReanalyzeConfirm) && (
            <div className="banner warn m-0" role="status">
              <Icon name="warn" />
              <div className="grid flex-1 gap-2">
                <div>
                  <b>{t("execute.flow.tokenWarn")}</b>{" "}
                  {flowEstimate?.disclaimer ??
                    t("execute.flow.disclaimer", {
                      provider: run.model_pairing.provider,
                      model: run.model_pairing.reviewer_model,
                      n: approved.length,
                    })}
                </div>
                {flowEstimate && (
                  <div className="mono text-[12.5px]">
                    {t(plural(locale, flowEstimate.approved_count, "execute.flow.approvedOne", "execute.flow.approved"), {
                      n: flowEstimate.approved_count,
                    })}{" "}
                    ·{" "}
                    {t(plural(locale, flowEstimate.estimated_calls, "execute.flow.callOne", "execute.flow.calls"), {
                      n: flowEstimate.estimated_calls,
                    })}
                    {flowEstimate.chunk_count > 1 ? ` ${t("execute.flow.chunks", { n: flowEstimate.chunk_count })}` : ""} ·{" "}
                    {flowEstimate.provider}:{flowEstimate.model}
                  </div>
                )}
                <div className="flex flex-wrap items-center gap-2 pt-0.5">
                  <button
                    type="button"
                    className="primary"
                    disabled={analyzingFlows || approved.length === 0}
                    onClick={() => void runAnalyzeFlows()}
                  >
                    <Icon name={analyzingFlows ? "spin" : "sparkle"} size={15} />
                    {analyzingFlows
                      ? t("execute.flow.analyzing")
                      : cachedFlowAnalysis
                        ? t("execute.flow.confirmReanalyze")
                        : t("execute.flow.analyze")}
                  </button>
                  {cachedFlowAnalysis && (
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={analyzingFlows}
                      onClick={() => setShowReanalyzeConfirm(false)}
                    >
                      {t("common.cancel")}
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {cachedFlowAnalysis && (
            <>
              {flowEstimate?.is_stale && !showReanalyzeConfirm && (
                <div className="banner warn m-0" role="status">
                  <Icon name="warn" />
                  <span className="flex-1">
                    {t("execute.flow.stale")}
                  </span>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={analyzingFlows}
                    onClick={() => setShowReanalyzeConfirm(true)}
                  >
                    {t("execute.flow.reanalyze")}
                  </button>
                </div>
              )}

              <div className="import-source-bar">
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-ink">
                    {t(plural(locale, flowGroups.length, "execute.flow.cachedOne", "execute.flow.cached"), {
                      n: flowGroups.length,
                    })}
                  </div>
                  <div className="text-[13px] text-mute">
                    {cachedFlowAnalysis.summary} ({cachedFlowAnalysis.provider}:{cachedFlowAnalysis.model})
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" className="ghost sm" onClick={selectUiReadyInFlows}>
                    {t("execute.flow.selectUiReady")}
                  </button>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={flowGroups.length === 0}
                    onClick={() => selectAllInGroups("flow", flowGroups)}
                  >
                    {t("execute.selectAll")}
                  </button>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={selectedByMode.flow.size === 0}
                    onClick={() => clearModeSelection("flow")}
                  >
                    {t("common.clear")}
                  </button>
                  {!showReanalyzeConfirm && (
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={analyzingFlows}
                      onClick={() => setShowReanalyzeConfirm(true)}
                    >
                      <Icon name="sparkle" size={14} />
                      {t("execute.flow.reanalyze")}
                    </button>
                  )}
                </div>
              </div>

              {flowGroups.length === 0 ? (
                <div className="empty">{t("execute.flow.empty")}</div>
              ) : (
                <div className="sel-list">
                  {flowGroups.map((grp) => (
                    <GroupCard
                      key={grp.key}
                      group={grp}
                      selectedIds={selectedByMode.flow}
                      expanded={expandedGroups.has(grp.key)}
                      resultsById={view.results}
                      triageById={cachedFlowAnalysis.case_triage}
                      showOrderIndex
                      onToggleExpand={() => toggleExpand(grp.key)}
                      onToggleGroup={(checked) => toggleGroupSelection("flow", grp, checked)}
                      onToggleCase={(id) => toggleSingleSelection("flow", id)}
                    />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );

  const settings = (
    <div className="rows">
      <div className="row">
        <div>
          <span className="t">{t("execute.set.order")}</span>
          <span className="d">
            {scopeMode === "flow" ? t("execute.set.orderHintFlow") : t("execute.set.orderHint")}
          </span>
        </div>
        <Segmented
          label={t("execute.set.order")}
          options={[
            ["sequential", t("execute.set.sequential")],
            ["parallel", t("execute.set.parallel")],
          ] as const}
          value={effectiveOrder}
          onChange={setExecutionOrderOverride}
        />
      </div>
      {effectiveOrder === "sequential" ? (
        <div className="row">
          <div>
            <span className="t">{t("execute.set.stopOnFailure")}</span>
            <span className="d">{t("execute.set.stopOnFailureHint")}</span>
          </div>
          <Switch label={t("execute.set.stopOnFailureAria")} checked={stopOnFailure} onChange={setStopOnFailure} />
        </div>
      ) : (
        <div className="row">
          <div>
            <span className="t">{t("execute.set.runners")}</span>
            <span className="d">{agy ? t("execute.set.runnersHintAgy") : t("execute.set.runnersHint")}</span>
          </div>
          <Segmented
            label={t("execute.set.runners")}
            options={[
              ["1", "×1"],
              ["2", "×2"],
              ["3", "×3"],
            ] as const}
            value={concurrency}
            onChange={setPicked}
            disabled={agy ? ["2", "3"] : []}
          />
        </div>
      )}
      <div className="row">
        <div>
          <span className="t">{t("execute.set.maxSteps")}</span>
          <span className="d">{t("execute.set.maxStepsHint")}</span>
        </div>
        <Segmented
          label={t("execute.set.maxSteps")}
          options={STEP_BUDGETS.map((v) => [v, v] as const)}
          value={stepBudget}
          onChange={setStepBudget}
        />
      </div>
      {longCases.length > 0 && (
        <div className="banner warn" role="status">
          <Icon name="warn" />
          <div>
            {t(fittingBudget ? "execute.set.stepBudgetWarn" : "execute.set.stepBudgetSplit", {
              ids: longCases.map((tc) => tc.test_id || tc.title).join(", "),
              max: maxSteps,
              n: fittingBudget ?? "",
            })}
          </div>
        </div>
      )}
      <div className="row">
        <div>
          <span className="t">Headless</span>
          <span className="d">{t("execute.set.headlessHint")}</span>
        </div>
        <Switch label="Headless" checked={headless} onChange={setHeadless} />
      </div>
      <div className="row">
        <div>
          <span className="t">{t("execute.set.readonly")}</span>
          <span className="d">{t("execute.set.readonlyHint")}</span>
        </div>
        <Switch label={t("execute.set.readonlyAria")} checked={readonlyMode} onChange={setReadonlyMode} />
      </div>
      <div className="row">
        <div>
          <span className="t">{t("execute.set.ignoreHttps")}</span>
          <span className="d">{t("execute.set.ignoreHttpsHint")}</span>
        </div>
        <Switch label={t("execute.set.ignoreHttps")} checked={ignoreHttps} onChange={setIgnoreHttps} />
      </div>
      <div className="row">
        <div>
          <span className="t">{t("execute.set.fullPage")}</span>
          <span className="d">{t("execute.set.fullPageHint")}</span>
        </div>
        <Switch label={t("execute.set.fullPage")} checked={fullPageShots} onChange={setFullPageShots} />
      </div>
      <div className="row">
        <div>
          <span className="t">{t("execute.set.maskPii")}</span>
          <span className="d">{t("execute.set.maskPiiHint")}</span>
        </div>
        <Switch label={t("execute.set.maskPii")} checked={maskPii} onChange={setMaskPii} />
      </div>
      <div className="row">
        <div>
          <span className="t">{t("execute.set.maskUsername")}</span>
          <span className="d">{t("execute.set.maskUsernameHint")}</span>
        </div>
        <Switch label={t("execute.set.maskUsername")} checked={maskUsername} onChange={setMaskUsername} />
      </div>
      <details className="py-2" open={fixtures.length > 0 || undefined}>
        <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
          {t("execute.fix.title", { n: fixtures.length })}
        </summary>
        <p className="d mt-1 text-[13px] text-mute">{t("execute.fix.hint")}</p>
        {fixtures.length > 0 && (
          <ul className="mt-2 grid gap-1">
            {fixtures.map((f) => (
              <li key={f.name} className="flex min-w-0 flex-wrap items-center justify-between gap-2 text-[13.5px]">
                <span className="mono min-w-0 break-all">
                  {f.name} <span className="text-mute">· {Math.max(1, Math.round(f.size / 1024))} KB</span>
                </span>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={fixtureBusy}
                  aria-label={t("execute.fix.removeAria", { name: f.name })}
                  onClick={() => void fixtureAction(() => api.deleteFixture(run.id, f.name))}
                >
                  {t("execute.remove")}
                </button>
              </li>
            ))}
          </ul>
        )}
        <label className="mt-2 flex flex-wrap items-center gap-2 text-[13.5px]">
          <span className="sr">{t("execute.fix.add")}</span>
          <input
            type="file"
            disabled={fixtureBusy}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void fixtureAction(() => api.uploadFixture(run.id, file));
            }}
          />
        </label>
        {fixtureError && (
          <p className="mt-1 text-[13px] text-bad" role="alert">
            {fixtureError}
          </p>
        )}
      </details>
      {run.preset === "custom" && (
        <>
          <div className="row">
            <div>
              <label className="t" htmlFor="ex-user">
                {t("execute.login.username")}
              </label>
              <span className="d">{t("execute.login.usernameHint")}</span>
            </div>
            <input
              id="ex-user"
              className="field sm:w-64"
              autoComplete="off"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </div>
          <div className="row">
            <div>
              <label className="t" htmlFor="ex-pass">
                {t("execute.login.password")}
              </label>
              <span className="d" id="ex-pass-hint">
                {t("execute.login.passwordHint")}
              </span>
            </div>
            <input
              id="ex-pass"
              className="field sm:w-64"
              type="password"
              autoComplete="new-password"
              aria-describedby="ex-pass-hint"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          {hasApiOnly && (
            <div className="row">
              <div>
                <label className="t" htmlFor="ex-api-token">
                  API token
                </label>
                <span className="d" id="ex-api-token-hint">
                  {tr("execute.login.apiTokenHint", { token: "{{api_token}}" })}
                </span>
              </div>
              <input
                id="ex-api-token"
                className="field sm:w-64"
                type="password"
                autoComplete="off"
                aria-describedby="ex-api-token-hint"
                value={apiToken}
                onChange={(e) => setApiToken(e.target.value)}
              />
            </div>
          )}
          <details className="py-2" open={roleRows.length > 1 || undefined}>
            <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
              {t("execute.roles.title", { n: roleRows.length })}
            </summary>
            <p className="d mt-1 text-[13px] text-mute">{t("execute.roles.hint")}</p>
            <div className="role-grid">
              <span className="hd">{t("execute.roles.role")}</span>
              <span className="hd">{t("execute.roles.username")}</span>
              <span className="hd">{t("execute.roles.password")}</span>
              {roleRows.map((role) => (
                <div key={role} className="contents">
                  <span className="role-name mono text-[13px]">{role}</span>
                  <input
                    className="field"
                    autoComplete="off"
                    placeholder={t("execute.roles.username")}
                    aria-label={t("execute.roles.usernameFor", { role })}
                    value={roleCreds[role]?.username ?? ""}
                    onChange={(e) => setRoleField(role, "username", e.target.value)}
                  />
                  <input
                    className="field"
                    type="password"
                    autoComplete="new-password"
                    placeholder={t("execute.roles.password")}
                    aria-label={t("execute.roles.passwordFor", { role })}
                    value={roleCreds[role]?.password ?? ""}
                    onChange={(e) => setRoleField(role, "password", e.target.value)}
                  />
                </div>
              ))}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <input
                className="field sm:w-48"
                placeholder={t("execute.roles.addPlaceholder")}
                aria-label={t("execute.roles.newAria")}
                value={newRole}
                onChange={(e) => setNewRole(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addRole();
                  }
                }}
              />
              <button type="button" className="ghost sm" onClick={addRole} disabled={!newRole.trim()}>
                {t("execute.roles.add")}
              </button>
            </div>
          </details>
        </>
      )}
      {needsDb ? (
        dbSettingsRows
      ) : (
        <details className="py-2">
          <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
            {t("execute.db.optional")}
          </summary>
          <div className="rows mt-1">{dbSettingsRows}</div>
        </details>
      )}
    </div>
  );

  // Live rows: one per test in flight.
  const liveRows = planIds.map((id) => {
    const tc = run.test_cases.find((t) => t.id === id);
    const res = view.results[id];
    const last = view.steps.filter((s) => s.test_case_id === id).at(-1);
    const lastStep = last?.step;
    return (
      <div key={id} className="res">
        <span className="mono">{tc?.test_id ?? id}</span>
        <span>{tc?.title ?? id}</span>
        {res ? (
          <OutcomeBadge outcome={res.outcome} extra={outcomeExtra(res, t, locale)} />
        ) : lastStep ? (
          <OutcomeBadge outcome="in_progress" extra={` · ${t("execute.live.stepOf", { n: lastStep, max: last?.max_steps ?? maxSteps })}`} />
        ) : (
          <Pill icon="clock">{t("execute.live.queued")}</Pill>
        )}
      </div>
    );
  });
  const doneLive = planIds.filter((id) => view.results[id]).length;
  const liveTokens = planIds.reduce((sum, id) => sum + usageTokens(view.results[id]?.token_usage), 0);
  // ponytail: estimate = this run's average browser case; no cross-run history until a run has metered cases
  const meteredRuns = run.executions.filter((e) => (e.token_usage?.calls ?? 0) > 0);
  const avgCaseTokens = meteredRuns.length
    ? meteredRuns.reduce((sum, e) => sum + usageTokens(e.token_usage), 0) / meteredRuns.length
    : 0;
  const selectedUiCount = selectedCaseIds.filter(
    (id) => (approvedById.get(id)?.execution_mode ?? "ui") === "ui",
  ).length;

  const current = results.find((r) => r.test_case_id === sel) ?? notPassed[0] ?? results[0];

  const barSummary = allDbOnly
    ? t("execute.bar.dbOnly")
    : [
        t("execute.bar.upTo", { n: selectedCaseIds.length * maxSteps }),
        avgCaseTokens > 0 && selectedUiCount > 0
          ? t("execute.bar.tokens", { n: fmtTokens(avgCaseTokens * selectedUiCount) })
          : null,
        effectiveOrder === "sequential" ? t("execute.set.sequential") : t("execute.bar.parallel", { n: concurrency }),
        readonlyMode ? t("execute.bar.readonly") : null,
      ]
        .filter(Boolean)
        .join(" · ");

  return (
    <PageFrame
      label={t("common.stepOf", { n: 4 })}
      title="Execute"
      lede={
        allDbOnly
          ? t(plural(locale, approved.length, "execute.ledeDbOne", "execute.ledeDb"), {
              n: selectedCaseIds.length,
              total: approved.length,
            })
          : t(plural(locale, approved.length, "execute.ledeOne", "execute.lede"), { total: approved.length })
      }
      error={error}
      onDismissError={onDismissError}
      bar={
        live ? (
          <>
            <BarNote>{t("execute.bar.running")}</BarNote>
            <button type="button" className="ghost" onClick={onStop}>
              {t("execute.stop")}
            </button>
          </>
        ) : pre ? (
          <>
            <BarNote>{barSummary}</BarNote>
            <button
              type="button"
              className="primary"
              disabled={selectedCaseIds.length === 0}
              onClick={() => start(selectedCaseIds)}
            >
              {t(plural(locale, selectedCaseIds.length, "execute.runSelectedOne", "execute.runSelected"), { n: selectedCaseIds.length })}
            </button>
          </>
        ) : (
          <>
            <BarNote>{pickerOpenAfterResults ? barSummary : t("execute.bar.executed", { n: results.length, total: approved.length })}</BarNote>
            {pickerOpenAfterResults ? (
              <button
                type="button"
                className="primary"
                disabled={selectedCaseIds.length === 0}
                onClick={() => start(selectedCaseIds)}
              >
                {t(plural(locale, selectedCaseIds.length, "execute.runSelectedOne", "execute.runSelected"), {
                  n: selectedCaseIds.length,
                })}
              </button>
            ) : (
              <>
                {blocked.length > 0 && (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => start(blocked.map((r) => r.test_case_id), { order: "parallel", stopEarly: false })}
                  >
                    {t("execute.rerun.blocked", { n: blocked.length })}
                  </button>
                )}
                {failed.length > 0 && blocked.length > 0 && (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => start(notPassed.map((r) => r.test_case_id), { order: "parallel", stopEarly: false })}
                  >
                    {t("execute.rerun.failedBlocked", { n: notPassed.length })}
                  </button>
                )}
                {failed.length > 0 && blocked.length === 0 && (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => start(failed.map((r) => r.test_case_id), { order: "parallel", stopEarly: false })}
                  >
                    {t("execute.rerun.failed", { n: failed.length })}
                  </button>
                )}
                <button
                  type="button"
                  className="ghost"
                  onClick={() => setPickerOpenAfterResults(true)}
                >
                  {t("execute.selectBatch")}
                </button>
                <button type="button" className="primary" onClick={onContinue}>
                  {t("execute.continue")}
                </button>
              </>
            )}
          </>
        )
      }
    >
      {pre && (
        <>
          {selectionPanel}
          <h2 className="h2">{t("execute.runSettings")}</h2>
          {settings}
          <h2 className="h2">{t("execute.results")}</h2>
          <div className="empty">
            <Icon name="clock" />
            <span>
              {allDbOnly ? t("execute.noResultsDb") : t("execute.noResults", { n: maxSteps })}
            </span>
          </div>
        </>
      )}

      {live && (
        <>
          <div className="status-line" aria-live="polite">
            <b>{t("common.status.running")}</b>
            <span>{t("execute.live.elapsed", { time: fmtElapsed(now - liveSince) })}</span>
            <span>{t("execute.live.done", { n: doneLive, total: planIds.length })}</span>
            {liveTokens > 0 && <span>{t("execute.live.tokens", { n: fmtTokens(liveTokens) })}</span>}
            <span>
              {effectiveOrder === "sequential"
                ? t("execute.live.sequential")
                : t(plural(locale, Number(concurrency), "execute.live.runnerOne", "execute.live.runners"), { n: concurrency })}
            </span>
          </div>
          <div
            className="prog"
            role="progressbar"
            aria-label={t("execute.live.progress")}
            aria-valuemin={0}
            aria-valuemax={planIds.length}
            aria-valuenow={doneLive}
          >
            <i style={{ width: `${planIds.length ? (doneLive / planIds.length) * 100 : 0}%` }} />
          </div>
          <h2 className="h2">{t("execute.results")}</h2>
          <div className="rows">{liveRows}</div>
        </>
      )}

      {!live && !pre && current && (
        <>
          {notRunCount > 0 && !pickerOpenAfterResults && (
            <div className="banner info" role="status">
              <Icon name="sparkle" />
              <span className="flex-1">
                {t("execute.partial", { n: results.length, total: approved.length, notRun: notRunCount })}
              </span>
              <button
                type="button"
                className="ghost sm"
                onClick={() => {
                  setStatusFilter("not_run");
                  setPickerOpenAfterResults(true);
                }}
              >
                {t("execute.selectNext")}
              </button>
            </div>
          )}

          {pickerOpenAfterResults && (
            <div className="cov-box mb-6">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="font-semibold text-ink">{t("execute.nextBatch")}</span>
                <button
                  type="button"
                  className="ghost sm"
                  onClick={() => setPickerOpenAfterResults(false)}
                >
                  {t("execute.hidePicker")}
                </button>
              </div>
              {selectionPanel}
              <h2 className="h2">{t("execute.runSettings")}</h2>
              {settings}
            </div>
          )}

          <div className="exec-grid">
            <section aria-labelledby="res-h">
              <h2 className="h2 mt-0" id="res-h">
                {t("execute.results")}
              </h2>
              <p className="hint">
                {t("execute.passedOf", { n: results.length - notPassed.length, total: results.length })}
              </p>
              <div className="rows">
                {results.map((r) => {
                  const tc = run.test_cases.find((t) => t.id === r.test_case_id);
                  return (
                    <button
                      key={r.test_case_id}
                      type="button"
                      className="res"
                      aria-current={r === current}
                      onClick={() => setSel(r.test_case_id)}
                    >
                      <span className="mono">{r.test_id}</span>
                      <span>{tc?.title ?? r.test_id}</span>
                      <OutcomeBadge outcome={r.outcome} extra={outcomeExtra(r, t, locale)} />
                    </button>
                  );
                })}
              </div>
            </section>
            <Evidence key={current.test_case_id} result={current} />
          </div>
          {!pickerOpenAfterResults && (
            <details className="mt-8">
              <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
                {t("execute.rerunSettings")}
              </summary>
              {settings}
            </details>
          )}
        </>
      )}
    </PageFrame>
  );
}
