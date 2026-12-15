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

const STEP_BUDGETS = ["15", "25", "40"] as const; // server hard ceiling is 40

type ScopeMode = "all" | "story" | "category" | "flow";
type StatusFilter = "all" | "not_run" | "failed_blocked";
type CategoryFacet = "category" | "dimension" | "severity" | "persona";
type ExecutionOrder = "parallel" | "sequential";

const SCOPE_OPTIONS: ReadonlyArray<readonly [ScopeMode, string]> = [
  ["all", "All"],
  ["story", "By Story"],
  ["category", "By Category"],
  ["flow", "AI Flow"],
];

const FACET_OPTIONS: ReadonlyArray<readonly [CategoryFacet, string]> = [
  ["category", "Category / Type"],
  ["dimension", "Dimension"],
  ["severity", "Severity"],
  ["persona", "Persona"],
];

const DIM_LABELS: Record<string, string> = {
  happy_path: "Happy path",
  edge_boundary: "Edge / boundary",
  negative_auth: "Negative / auth",
  manual: "Manual",
  imported: "Imported",
};

const SEV_ORDER = ["critical", "high", "medium", "low"];

const TRIAGE_META: Record<AutomabilityTag, { label: string; tone: "ok" | "acc" | "warn" | "bad" }> = {
  ui_ready: { label: "UI Ready", tone: "ok" },
  needs_db: { label: "Needs DB", tone: "acc" },
  multi_role: { label: "Multi-Role", tone: "warn" },
  manual_review: { label: "Manual Review", tone: "bad" },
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
  return (
    <div className="mt-4">
      <h2 className="h2 mt-4">API assertions</h2>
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
              ? `Step ${chk.matched_step}`
              : "";
          const meta = [callWithStatus, stepPart].filter(Boolean).join(" · ");
          return (
            <div key={chk.check_id || idx} className="api-evi-card">
              <div className="api-evi-head">
                <Pill tone={chk.passed ? "ok" : "bad"} icon={chk.passed ? "check" : "stop"}>
                  {chk.passed ? "PASS" : "FAIL"}
                </Pill>
                <span className="min-w-0 font-medium text-ink [overflow-wrap:anywhere]">{chk.label}</span>
                {meta && <span className="mono api-evi-meta">{meta}</span>}
              </div>
              {(!chk.error || chk.expected_summary || chk.actual_summary) && (
                <div className="api-evi-summary">
                  <div>
                    <span className="text-mute">Expected: </span>
                    <span>{chk.expected_summary || "—"}</span>
                  </div>
                  <div>
                    <span className="text-mute">Actual: </span>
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
        <h2 className="h2 m-0">API logs</h2>
        <Segmented
          label="Filter API logs"
          options={[
            ["all", `All (${logs.length})`],
            ["errors", `4xx / 5xx (${errorCount})`],
            ["mutations", `Mutations (${mutationCount})`],
          ] as const}
          value={filter}
          onChange={setFilter}
        />
      </div>
      {filtered.length === 0 ? (
        <div className="api-log-empty">
          {filter === "errors"
            ? "No 4xx/5xx responses captured."
            : filter === "mutations"
              ? "No non-GET mutation requests captured."
              : "No API logs captured."}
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
                    {log.step_number > 0 && <span className="tag">Step {log.step_number}</span>}
                    <span className="mono api-log-dur">{Math.round(log.duration_ms)} ms</span>
                    <span className="api-log-chevron" aria-hidden="true">
                      <Icon name="down" size={14} />
                    </span>
                  </span>
                </summary>
                <div className="api-log-body">
                  {hasMeta && (
                    <div className="api-log-meta-row mono">
                      {log.resource_type && <span>Type: {log.resource_type}</span>}
                      {log.content_type && <span>Content-Type: {log.content_type}</span>}
                      {log.timestamp && <span>{log.timestamp}</span>}
                    </div>
                  )}
                  {reqText && (
                    <div className="api-payload-block">
                      <div className="api-payload-label">Request payload</div>
                      <pre className="api-json-pre">
                        <code>{reqText}</code>
                      </pre>
                    </div>
                  )}
                  {resText && (
                    <div className="api-payload-block">
                      <div className="api-payload-label">Response payload</div>
                      <pre className="api-json-pre">
                        <code>{resText}</code>
                      </pre>
                    </div>
                  )}
                  {!reqText && !resText && (
                    <p className="hint m-0">No request or response body captured.</p>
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
  return (
    <div className={top ? "mt-2" : "mt-4"}>
      <h2 className={`h2 ${top ? "mt-0" : "mt-4"}`}>Database verification</h2>
      <div className="db-evi-list">
        {checks.map((chk, idx) => {
          const cols = chk.columns.length > 0 ? chk.columns : Object.keys(chk.sample_rows[0] ?? {});
          const meta = [
            chk.engine,
            `${chk.row_count} row${chk.row_count === 1 ? "" : "s"}`,
            `${Math.round(chk.duration_ms)} ms`,
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <div key={chk.check_id || idx} className="db-evi-card">
              <div className="db-evi-head">
                <Pill tone={chk.passed ? "ok" : "bad"} icon={chk.passed ? "check" : "stop"}>
                  {chk.passed ? "PASS" : "FAIL"}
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
                    <span className="text-mute">Expected: </span>
                    <span>{chk.expected_summary || "—"}</span>
                  </div>
                  <div>
                    <span className="text-mute">Actual: </span>
                    <span>{chk.actual_summary || "—"}</span>
                  </div>
                </div>
              )}
              {chk.query && (
                <details className="db-evi-sql">
                  <summary>SQL query</summary>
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
        Evidence · <span className="mono text-[15px]">{result.test_id}</span>
      </h2>
      {result.outcome !== "test_passed" && (
        <div className={`banner ${result.outcome === "bug_detected" ? "bad" : "warn"}`}>
          <Icon name={result.outcome === "bug_detected" ? "stop" : "warn"} />
          <div className="grid gap-1">
            <span>
              <b>{result.outcome === "bug_detected" ? "Failed." : "Blocked."}</b>{" "}
              {result.failure_reason ?? result.evidence_summary}
            </span>
            {result.outcome === "agent_blocked" && result.blocker_action_needed && (
              <span>
                <b>Action needed:</b> {result.blocker_action_needed}
              </span>
            )}
          </div>
        </div>
      )}
      {"captured_vars" in result && result.captured_vars && Object.keys(result.captured_vars).length > 0 && (
        <p className="d mt-2 text-[13px]">
          <b>Passed to next tests:</b>{" "}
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
          <Screenshot path={shot} alt={`${result.test_id} step ${cur?.step ?? "final"} annotated screenshot`} />
          {steps.length > 0 && (
            <div className="film" role="group" aria-label="Steps">
              {steps.map((s, i) => (
                <button
                  key={i}
                  type="button"
                  aria-current={i === k}
                  aria-label={`Step ${s.step}: ${s.action}${s.target ? ` ${s.target}` : ""}`}
                  onClick={() => setPicked(i)}
                >
                  <Screenshot path={s.screenshot_path} alt="" />
                  <span>Step {s.step}</span>
                </button>
              ))}
            </div>
          )}
          <p className="hint mt-2">{result.evidence_summary}</p>
          {steps.length > 0 && (
            <>
              <h2 className="h2 mt-4">Action log</h2>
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
              <h2 className="h2 mt-4">UI deviations &amp; caveats</h2>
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
              <h2 className="h2 mt-4">Network activity</h2>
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
          <h2 className="h2 mt-4">Console errors</h2>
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

function outcomeExtra(res: BrowserCompletedData): string {
  const dbCount = res.db_check_results?.length ?? 0;
  const dbPassed = res.db_check_results?.filter((c) => c.passed).length ?? 0;
  const apiCount = res.api_check_results?.length ?? 0;
  const apiPassed = res.api_check_results?.filter((c) => c.passed).length ?? 0;
  if (res.worker_name.startsWith("api-verifier")) return ` · ${apiPassed}/${apiCount} API`;
  if (res.steps_taken === 0 && (dbCount > 0 || res.worker_name.startsWith("db-verifier")) && apiCount === 0) {
    return dbCount > 0 ? ` · ${dbPassed}/${dbCount} DB` : " · DB";
  }
  const parts = [`${res.steps_taken} steps`];
  if (apiCount > 0) parts.push(`${apiPassed}/${apiCount} API`);
  if (dbCount > 0) parts.push(`${dbPassed}/${dbCount} DB`);
  const tokens = usageTokens(res.token_usage);
  if (tokens > 0) parts.push(`${fmtTokens(tokens)} tok`);
  return ` · ${parts.join(" · ")}`;
}

function AutomabilitySummary({ counts }: { counts?: Record<string, number> }) {
  if (!counts) return null;
  const entries = (["ui_ready", "needs_db", "multi_role", "manual_review"] as const).filter(
    (tag) => (counts[tag] ?? 0) > 0,
  );
  if (entries.length === 0) return null;
  return (
    <>
      {entries.map((tag) => (
        <Pill key={tag} tone={TRIAGE_META[tag].tone}>
          {counts[tag]} {TRIAGE_META[tag].label}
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
          aria-label={`Select ${group.label}`}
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
            <span>
              {checkedCount}/{countInGroup} selected
            </span>
            {passedInGroup > 0 && <span className="text-ok">{passedInGroup} passed</span>}
            {issueInGroup > 0 && <span className="text-warn">{issueInGroup} failed/blocked</span>}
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
          aria-label={expanded ? `Collapse ${group.label}` : `Expand ${group.label}`}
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
                      {TRIAGE_META[triage.automability].label}
                    </Pill>
                  )}
                  {triage?.reason && <span className="sel-tc-reason">{triage.reason}</span>}
                </span>
                <span className="justify-self-end">
                  {res ? (
                    <OutcomeBadge outcome={res.outcome} />
                  ) : (
                    <span className="tag">Not run</span>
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
  const agy = run.model_pairing.provider === "agy";
  const [picked, setPicked] = useState<"1" | "2" | "3">("2");
  const concurrency = agy ? "1" : picked;
  const [ignoreHttps, setIgnoreHttps] = useState(false);
  const [fullPageShots, setFullPageShots] = useState(false);
  const [maskPii, setMaskPii] = useState(false);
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
          label: "Unlinked / General",
          subtitle: "Test cases without a linked story or requirement ID.",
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
  }, [filteredApproved, reqTitleMap]);

  // Deterministic Category groups (0 tokens)
  const categoryGroups = useMemo<TestGroup[]>(() => {
    const buckets = new Map<string, TestCase[]>();
    for (const tc of filteredApproved) {
      let bucketKey = "";
      if (categoryFacet === "category") {
        bucketKey = (tc.category || "").trim() || DIM_LABELS[tc.dimension] || tc.dimension || "General";
      } else if (categoryFacet === "dimension") {
        bucketKey = DIM_LABELS[tc.dimension] || tc.dimension || "General";
      } else if (categoryFacet === "severity") {
        bucketKey = tc.severity || "high";
      } else {
        bucketKey = (tc.persona || "").trim() || "default_user";
      }
      const list = buckets.get(bucketKey);
      if (list) list.push(tc);
      else buckets.set(bucketKey, [tc]);
    }
    const keys = Array.from(buckets.keys());
    if (categoryFacet === "severity") {
      keys.sort((a, b) => {
        const ia = SEV_ORDER.indexOf(a);
        const ib = SEV_ORDER.indexOf(b);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      });
    } else {
      keys.sort((a, b) => a.localeCompare(b));
    }
    return keys.map((k) => ({
      key: `cat:${categoryFacet}:${k}`,
      label: categoryFacet === "severity" ? k[0].toUpperCase() + k.slice(1) : k,
      cases: buckets.get(k) ?? [],
    }));
  }, [filteredApproved, categoryFacet]);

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
          <span className="t">Database target</span>
          <span className="d">
            {dbProfiles.length > 0
              ? "Use a read-only profile from backend .env or enter a transient DSN for this run."
              : "No .env profiles configured. Enter a transient read-only PostgreSQL or SQLite DSN."}
          </span>
        </div>
        <Segmented
          label="Database target"
          options={[
            ["profile", "Configured profile"],
            ["dsn", "Transient DSN"],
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
              Database profile
            </label>
            <span className="d">Configured read-only target in backend .env.</span>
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
              Read-only database DSN
            </label>
            <span className="d" id="ex-db-dsn-hint">
              Runtime only: read-only enforced, never saved or sent to the model.
            </span>
          </div>
          <input
            id="ex-db-dsn"
            className="field min-w-0 sm:w-80"
            type="password"
            autoComplete="new-password"
            aria-describedby="ex-db-dsn-hint"
            placeholder="postgresql://, mysql://, mssql://readonly@host/db or sqlite:///app.db"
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
            {testingDb ? "Testing…" : "Test connection"}
          </button>
          {dbTestResult && (
            <>
              <Pill tone={dbTestResult.ok ? "ok" : "bad"} icon={dbTestResult.ok ? "check" : "stop"}>
                {dbTestResult.ok ? "OK" : "Failed"}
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
                Failed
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
            Test selection
          </h2>
          <p className="hint m-0">
            Choose all approved cases, specific stories, a category/facet, or AI-analyzed business flows.
          </p>
        </div>
        <Segmented
          label="Test selection mode"
          options={SCOPE_OPTIONS}
          value={scopeMode}
          onChange={(nextMode) => {
            setScopeMode(nextMode);
            setExecutionOrderOverride(null);
          }}
        />
      </div>

      {/* Quick status filter */}
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter by execution status">
        <span className="text-[13px] text-mute">Status filter:</span>
        {(
          [
            ["all", `All approved (${approved.length})`],
            ["not_run", `Not run only (${notRunCount})`],
            ["failed_blocked", `Failed & blocked (${notPassed.length})`],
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
              {selectedCaseIds.length} test case{selectedCaseIds.length === 1 ? "" : "s"} queued
            </div>
            <div className="text-[13px] text-mute">
              0 analysis tokens · runs every approved case matching the active status filter.
            </div>
          </div>
          <Pill tone="acc">{selectedCaseIds.length} selected</Pill>
        </div>
      )}

      {scopeMode === "story" && (
        <div className="grid gap-2.5">
          <div className="sel-bar">
            <span className="text-[13px] text-mute">
              {storyGroups.length} stor{storyGroups.length === 1 ? "y" : "ies"} · 0 tokens (grouped from requirements /
              RTM)
            </span>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="ghost sm"
                disabled={storyGroups.length === 0}
                onClick={() => selectAllInGroups("story", storyGroups)}
              >
                Select all
              </button>
              <button
                type="button"
                className="ghost sm"
                disabled={selectedByMode.story.size === 0}
                onClick={() => clearModeSelection("story")}
              >
                Clear
              </button>
            </div>
          </div>
          {storyGroups.length === 0 ? (
            <div className="empty">No approved test cases match this status filter.</div>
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
              label="Category grouping"
              options={FACET_OPTIONS}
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
                Select all
              </button>
              <button
                type="button"
                className="ghost sm"
                disabled={selectedByMode.category.size === 0}
                onClick={() => clearModeSelection("category")}
              >
                Clear
              </button>
            </div>
          </div>
          {categoryGroups.length === 0 ? (
            <div className="empty">No approved test cases match this status filter.</div>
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
              <button type="button" className="icon-btn" aria-label="Dismiss error" onClick={() => setAnalyzeError(null)}>
                <Icon name="x" />
              </button>
            </div>
          )}

          {(!cachedFlowAnalysis || showReanalyzeConfirm) && (
            <div className="banner warn m-0" role="status">
              <Icon name="warn" />
              <div className="grid flex-1 gap-2">
                <div>
                  <b>AI Flow analysis uses CLI tokens/quota.</b>{" "}
                  {flowEstimate?.disclaimer ??
                    `Running this will call ${run.model_pairing.provider} (${run.model_pairing.reviewer_model}) over ${approved.length} approved test case(s) to group business flows, order dependencies, and tag execution readiness.`}
                </div>
                {flowEstimate && (
                  <div className="mono text-[12.5px]">
                    {flowEstimate.approved_count} approved case{flowEstimate.approved_count === 1 ? "" : "s"} ·{" "}
                    {flowEstimate.estimated_calls} AI call{flowEstimate.estimated_calls === 1 ? "" : "s"}
                    {flowEstimate.chunk_count > 1 ? ` (${flowEstimate.chunk_count} chunks + 1 merge)` : ""} ·{" "}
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
                      ? "Analyzing flows…"
                      : cachedFlowAnalysis
                        ? "Confirm & re-analyze flows"
                        : "Analyze flows with AI"}
                  </button>
                  {cachedFlowAnalysis && (
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={analyzingFlows}
                      onClick={() => setShowReanalyzeConfirm(false)}
                    >
                      Cancel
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
                    Test cases changed since the last AI flow analysis. Re-analyze to refresh flow groupings (uses
                    tokens).
                  </span>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={analyzingFlows}
                    onClick={() => setShowReanalyzeConfirm(true)}
                  >
                    Re-analyze
                  </button>
                </div>
              )}

              <div className="import-source-bar">
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-ink">
                    {flowGroups.length} AI flow{flowGroups.length === 1 ? "" : "s"} cached
                  </div>
                  <div className="text-[13px] text-mute">
                    {cachedFlowAnalysis.summary} ({cachedFlowAnalysis.provider}:{cachedFlowAnalysis.model})
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" className="ghost sm" onClick={selectUiReadyInFlows}>
                    Select UI-ready only
                  </button>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={flowGroups.length === 0}
                    onClick={() => selectAllInGroups("flow", flowGroups)}
                  >
                    Select all
                  </button>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={selectedByMode.flow.size === 0}
                    onClick={() => clearModeSelection("flow")}
                  >
                    Clear
                  </button>
                  {!showReanalyzeConfirm && (
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={analyzingFlows}
                      onClick={() => setShowReanalyzeConfirm(true)}
                    >
                      <Icon name="sparkle" size={14} />
                      Re-analyze
                    </button>
                  )}
                </div>
              </div>

              {flowGroups.length === 0 ? (
                <div className="empty">No AI flow test cases match the active status filter.</div>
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
          <span className="t">Execution order</span>
          <span className="d">
            {scopeMode === "flow"
              ? "Sequential follows the AI dependency order (default for AI Flows). Switch to Parallel if flows are independent."
              : "Parallel runs independent cases concurrently; Sequential runs one by one in list order."}
          </span>
        </div>
        <Segmented
          label="Execution order"
          options={[
            ["sequential", "Sequential"],
            ["parallel", "Parallel"],
          ] as const}
          value={effectiveOrder}
          onChange={setExecutionOrderOverride}
        />
      </div>
      {effectiveOrder === "sequential" ? (
        <div className="row">
          <div>
            <span className="t">Stop flow on failure / block</span>
            <span className="d">
              Halt remaining tests in this sequential batch if an upstream case fails or gets blocked.
            </span>
          </div>
          <Switch label="Stop flow on failure or block" checked={stopOnFailure} onChange={setStopOnFailure} />
        </div>
      ) : (
        <div className="row">
          <div>
            <span className="t">Parallel runners</span>
            <span className="d">
              {agy ? "Runs on agy use one runner at a time." : "More runners finish sooner and make more calls at once."}
            </span>
          </div>
          <Segmented
            label="Parallel runners"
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
          <span className="t">Max steps per test</span>
          <span className="d">15 fits most tests. Raise for long multi-screen forms; each step is one model call.</span>
        </div>
        <Segmented
          label="Max steps per test"
          options={STEP_BUDGETS.map((v) => [v, v] as const)}
          value={stepBudget}
          onChange={setStepBudget}
        />
      </div>
      <div className="row">
        <div>
          <span className="t">Headless</span>
          <span className="d">Hide the browser windows while tests run.</span>
        </div>
        <Switch label="Headless" checked={headless} onChange={setHeadless} />
      </div>
      <div className="row">
        <div>
          <span className="t">Read-only mode (block non-GET)</span>
          <span className="d">
            Abort POST/PUT/PATCH/DELETE mutations (login/auth stays allowed) so staging inspection creates zero test
            records.
          </span>
        </div>
        <Switch label="Read-only mode" checked={readonlyMode} onChange={setReadonlyMode} />
      </div>
      <div className="row">
        <div>
          <span className="t">Ignore HTTPS certificate errors</span>
          <span className="d">Only for internal staging/UAT servers with self-signed certificates.</span>
        </div>
        <Switch label="Ignore HTTPS certificate errors" checked={ignoreHttps} onChange={setIgnoreHttps} />
      </div>
      <div className="row">
        <div>
          <span className="t">Full-page screenshots</span>
          <span className="d">Capture the whole scrollable page in evidence (larger files).</span>
        </div>
        <Switch label="Full-page screenshots" checked={fullPageShots} onChange={setFullPageShots} />
      </div>
      <div className="row">
        <div>
          <span className="t">Mask PII in screenshots</span>
          <span className="d">Blur password, ID, account, phone, email, address and birth-date fields in evidence images.</span>
        </div>
        <Switch label="Mask PII in screenshots" checked={maskPii} onChange={setMaskPii} />
      </div>
      <details className="py-2" open={fixtures.length > 0 || undefined}>
        <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
          Upload fixtures ({fixtures.length})
        </summary>
        <p className="d mt-1 text-[13px] text-mute">
          Files the agent may attach with file inputs (max 10 MB each, 20 per run). The model only sees file names.
        </p>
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
                  aria-label={`Remove fixture ${f.name}`}
                  onClick={() => void fixtureAction(() => api.deleteFixture(run.id, f.name))}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
        <label className="mt-2 flex flex-wrap items-center gap-2 text-[13.5px]">
          <span className="sr">Add upload fixture</span>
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
                Test username
              </label>
              <span className="d">For sites that need a login. Optional.</span>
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
                Test password
              </label>
              <span className="d" id="ex-pass-hint">
                Runtime only: shown as [REDACTED] to the model and never saved.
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
                  Fills {"{{api_token}}"} in API-only checks. Runtime only, redacted in evidence.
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
              Role logins ({roleRows.length})
            </summary>
            <p className="d mt-1 text-[13px] text-mute">
              One login per persona/role. Each test logs in as its persona&apos;s account; tests that switch roles
              (maker → checker) can use the others. Passwords are runtime only and cleared after Run.
            </p>
            <div className="role-grid">
              <span className="hd">Role</span>
              <span className="hd">Username</span>
              <span className="hd">Password</span>
              {roleRows.map((role) => (
                <div key={role} className="contents">
                  <span className="role-name mono text-[13px]">{role}</span>
                  <input
                    className="field"
                    autoComplete="off"
                    placeholder="Username"
                    aria-label={`Username for ${role}`}
                    value={roleCreds[role]?.username ?? ""}
                    onChange={(e) => setRoleField(role, "username", e.target.value)}
                  />
                  <input
                    className="field"
                    type="password"
                    autoComplete="new-password"
                    placeholder="Password"
                    aria-label={`Password for ${role}`}
                    value={roleCreds[role]?.password ?? ""}
                    onChange={(e) => setRoleField(role, "password", e.target.value)}
                  />
                </div>
              ))}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <input
                className="field sm:w-48"
                placeholder="Add role (e.g. approver)"
                aria-label="New role name"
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
                Add role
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
            Database verification (optional)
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
          <OutcomeBadge outcome={res.outcome} extra={outcomeExtra(res)} />
        ) : lastStep ? (
          <OutcomeBadge outcome="in_progress" extra={` · step ${lastStep} of ${last?.max_steps ?? maxSteps}`} />
        ) : (
          <Pill icon="clock">Queued</Pill>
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
    ? "Read-only database checks only"
    : [
        `Up to ${selectedCaseIds.length * maxSteps} model calls`,
        avgCaseTokens > 0 && selectedUiCount > 0 ? `≈${fmtTokens(avgCaseTokens * selectedUiCount)} tokens` : null,
        effectiveOrder === "sequential" ? "Sequential" : `×${concurrency} parallel`,
        readonlyMode ? "Read-only" : null,
      ]
        .filter(Boolean)
        .join(" · ");

  return (
    <PageFrame
      label="Step 4 of 5"
      title="Execute"
      lede={
        allDbOnly
          ? `Run ${selectedCaseIds.length} of ${approved.length} approved database verification case${approved.length === 1 ? "" : "s"} with read-only SQL checks.`
          : `Select all tests, specific stories, a category, or AI-analyzed flows from ${approved.length} approved case${approved.length === 1 ? "" : "s"}. Every step is checked against safety limits.`
      }
      error={error}
      onDismissError={onDismissError}
      bar={
        live ? (
          <>
            <BarNote>Tests are running. You can switch pages; progress continues.</BarNote>
            <button type="button" className="ghost" onClick={onStop}>
              Stop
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
              Run {selectedCaseIds.length} selected test{selectedCaseIds.length === 1 ? "" : "s"}
            </button>
          </>
        ) : (
          <>
            <BarNote>{pickerOpenAfterResults ? barSummary : `${results.length} of ${approved.length} approved executed`}</BarNote>
            {pickerOpenAfterResults ? (
              <button
                type="button"
                className="primary"
                disabled={selectedCaseIds.length === 0}
                onClick={() => start(selectedCaseIds)}
              >
                Run {selectedCaseIds.length} selected test{selectedCaseIds.length === 1 ? "" : "s"}
              </button>
            ) : (
              <>
                {blocked.length > 0 && (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => start(blocked.map((r) => r.test_case_id), { order: "parallel", stopEarly: false })}
                  >
                    Rerun blocked ({blocked.length})
                  </button>
                )}
                {failed.length > 0 && blocked.length > 0 && (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => start(notPassed.map((r) => r.test_case_id), { order: "parallel", stopEarly: false })}
                  >
                    Rerun failed &amp; blocked ({notPassed.length})
                  </button>
                )}
                {failed.length > 0 && blocked.length === 0 && (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => start(failed.map((r) => r.test_case_id), { order: "parallel", stopEarly: false })}
                  >
                    Rerun failed ({failed.length})
                  </button>
                )}
                <button
                  type="button"
                  className="ghost"
                  onClick={() => setPickerOpenAfterResults(true)}
                >
                  Select batch to run
                </button>
                <button type="button" className="primary" onClick={onContinue}>
                  Continue to sign-off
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
          <h2 className="h2">Run settings</h2>
          {settings}
          <h2 className="h2">Results</h2>
          <div className="empty">
            <Icon name="clock" />
            <span>
              {allDbOnly
                ? "No results yet. Read-only SQL checks run directly against the selected database target."
                : `No results yet. Each browser test takes up to ${maxSteps} model calls.`}
            </span>
          </div>
        </>
      )}

      {live && (
        <>
          <div className="status-line" aria-live="polite">
            <b>Running</b>
            <span>{fmtElapsed(now - liveSince)} elapsed</span>
            <span>
              {doneLive} of {planIds.length} done
            </span>
            {liveTokens > 0 && <span>{fmtTokens(liveTokens)} tokens</span>}
            <span>
              {effectiveOrder === "sequential" ? "Sequential (×1)" : `${concurrency} runner${concurrency === "1" ? "" : "s"}`}
            </span>
          </div>
          <div
            className="prog"
            role="progressbar"
            aria-label="Execution progress"
            aria-valuemin={0}
            aria-valuemax={planIds.length}
            aria-valuenow={doneLive}
          >
            <i style={{ width: `${planIds.length ? (doneLive / planIds.length) * 100 : 0}%` }} />
          </div>
          <h2 className="h2">Results</h2>
          <div className="rows">{liveRows}</div>
        </>
      )}

      {!live && !pre && current && (
        <>
          {notRunCount > 0 && !pickerOpenAfterResults && (
            <div className="banner info" role="status">
              <Icon name="sparkle" />
              <span className="flex-1">
                {results.length} of {approved.length} approved tests have results ({notRunCount} not run yet). Pick
                another story, category, or AI flow to continue incrementally.
              </span>
              <button
                type="button"
                className="ghost sm"
                onClick={() => {
                  setStatusFilter("not_run");
                  setPickerOpenAfterResults(true);
                }}
              >
                Select next batch
              </button>
            </div>
          )}

          {pickerOpenAfterResults && (
            <div className="cov-box mb-6">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="font-semibold text-ink">Select &amp; run next batch</span>
                <button
                  type="button"
                  className="ghost sm"
                  onClick={() => setPickerOpenAfterResults(false)}
                >
                  Hide picker
                </button>
              </div>
              {selectionPanel}
              <h2 className="h2">Run settings</h2>
              {settings}
            </div>
          )}

          <div className="exec-grid">
            <section aria-labelledby="res-h">
              <h2 className="h2 mt-0" id="res-h">
                Results
              </h2>
              <p className="hint">
                {results.length - notPassed.length} of {results.length} passed. Select a test to see its evidence.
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
                      <OutcomeBadge outcome={r.outcome} extra={outcomeExtra(r)} />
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
                Run settings for reruns
              </summary>
              {settings}
            </details>
          )}
        </>
      )}
    </PageFrame>
  );
}
