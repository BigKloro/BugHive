"use client";

import { useEffect, useState } from "react";
import type {
  ApiCheckResult,
  ApiLogEntry,
  BrowserCompletedData,
  DbCheckResult,
  DbConnectionTestResult,
  DbProfilePublic,
  ExecuteRequest,
  Run,
} from "@/types/api";
import type { SwarmView } from "@/lib/swarm";
import { api } from "@/lib/api";
import { BarNote, errorMessage, fmtElapsed, Icon, OutcomeBadge, PageFrame, Pill, Screenshot, Segmented, Switch } from "@/components/ui";

const MAX_STEPS = 15;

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
                <div className="db-sample-wrap overflow-x-auto">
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
              <b>{result.outcome === "bug_detected" ? "Failed." : "Blocked."}</b> {result.failure_reason ?? result.evidence_summary}
            </span>
            {result.outcome === "agent_blocked" && result.blocker_action_needed && (
              <span>
                <b>Action needed:</b> {result.blocker_action_needed}
              </span>
            )}
          </div>
        </div>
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
                <button key={i} type="button" aria-current={i === k} aria-label={`Step ${s.step}: ${s.action}${s.target ? ` ${s.target}` : ""}`} onClick={() => setPicked(i)}>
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
  if (res.steps_taken === 0 && (dbCount > 0 || res.worker_name.startsWith("db-verifier")) && apiCount === 0) {
    return dbCount > 0 ? ` · ${dbPassed}/${dbCount} DB` : " · DB";
  }
  const parts = [`${res.steps_taken} steps`];
  if (apiCount > 0) parts.push(`${apiPassed}/${apiCount} API`);
  if (dbCount > 0) parts.push(`${dbPassed}/${dbCount} DB`);
  return ` · ${parts.join(" · ")}`;
}

export default function Execute({ run, view, dbProfiles, liveSince, planIds, initialTest, error, onDismissError, onExecute, onStop, onContinue }: Props) {
  const agy = run.model_pairing.provider === "agy";
  const [picked, setPicked] = useState<"1" | "2" | "3">("2");
  const concurrency = agy ? "1" : picked;
  const [headless, setHeadless] = useState(true);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [pickedDbMode, setPickedDbMode] = useState<"profile" | "dsn" | null>(null);
  const [pickedDbProfile, setPickedDbProfile] = useState<string | null>(null);
  const [dbDsn, setDbDsn] = useState("");
  const [testingDb, setTestingDb] = useState(false);
  const [dbTestResult, setDbTestResult] = useState<DbConnectionTestResult | null>(null);
  const [dbTestError, setDbTestError] = useState<string | null>(null);
  const [sel, setSel] = useState<string | null>(initialTest);
  const [now, setNow] = useState(() => Date.now());

  const live = liveSince !== null;
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [live]);

  const approved = run.test_cases.filter((t) => t.approved);
  const needsDb = approved.some((t) => (t.execution_mode ?? "ui") !== "ui" || (t.db_checks?.length ?? 0) > 0);
  const allDbOnly = approved.length > 0 && approved.every((t) => (t.execution_mode ?? "ui") === "db_only");

  const dbMode: "profile" | "dsn" =
    pickedDbMode === "profile" && dbProfiles.length === 0
      ? "dsn"
      : (pickedDbMode ?? (dbProfiles.length > 0 ? "profile" : "dsn"));
  const dbProfile =
    pickedDbProfile !== null && dbProfiles.some((p) => p.name === pickedDbProfile)
      ? pickedDbProfile
      : (dbProfiles[0]?.name ?? "");

  const results = run.test_cases.map((t) => view.results[t.id]).filter((r): r is BrowserCompletedData => !!r);
  const pre = !live && results.length === 0;
  const failed = results.filter((r) => r.outcome === "bug_detected");
  const blocked = results.filter((r) => r.outcome === "agent_blocked");
  const notPassed = results.filter((r) => r.outcome !== "test_passed");

  const canTestDb = dbMode === "profile" ? Boolean(dbProfile) : Boolean(dbDsn.trim());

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

  const start = (ids: string[]) => {
    const req: ExecuteRequest = { test_case_ids: ids, concurrency: Number(concurrency) as 1 | 2 | 3, headless };
    if (username.trim()) req.login_username = username.trim();
    if (password) req.login_password = password;
    if (dbMode === "dsn" && dbDsn.trim()) {
      req.db_dsn = dbDsn.trim();
    } else if (dbMode === "profile" && dbProfile && (needsDb || pickedDbMode !== null || pickedDbProfile !== null)) {
      req.db_profile = dbProfile;
    }
    setPassword(""); // runtime only: never kept after the request is sent
    setDbDsn(""); // runtime only: never kept after the request is sent
    setDbTestResult(null);
    setDbTestError(null);
    setSel(null);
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
            placeholder="postgresql://readonly@host:5432/db or sqlite:///path/to/app.db"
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
                <span className={`min-w-0 max-w-full [overflow-wrap:anywhere] text-[13px] ${dbTestResult.ok ? "text-mute" : "text-bad"}`}>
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

  const settings = (
    <div className="rows">
      <div className="row">
        <div>
          <span className="t">Parallel runners</span>
          <span className="d">{agy ? "Runs on agy use one runner at a time." : "More runners finish sooner and make more calls at once."}</span>
        </div>
        <Segmented
          label="Parallel runners"
          options={[["1", "×1"], ["2", "×2"], ["3", "×3"]] as const}
          value={concurrency}
          onChange={setPicked}
          disabled={agy ? ["2", "3"] : []}
        />
      </div>
      <div className="row">
        <div>
          <span className="t">Headless</span>
          <span className="d">Hide the browser windows while tests run.</span>
        </div>
        <Switch label="Headless" checked={headless} onChange={setHeadless} />
      </div>
      {run.preset === "custom" && (
        <>
          <div className="row">
            <div>
              <label className="t" htmlFor="ex-user">
                Test username
              </label>
              <span className="d">For sites that need a login. Optional.</span>
            </div>
            <input id="ex-user" className="field sm:w-64" autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />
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
    const lastStep = view.steps.filter((s) => s.test_case_id === id).at(-1)?.step;
    return (
      <div key={id} className="res">
        <span className="mono">{tc?.test_id ?? id}</span>
        <span>{tc?.title ?? id}</span>
        {res ? (
          <OutcomeBadge outcome={res.outcome} extra={outcomeExtra(res)} />
        ) : lastStep ? (
          <OutcomeBadge outcome="in_progress" extra={` · step ${lastStep} of ${MAX_STEPS}`} />
        ) : (
          <Pill icon="clock">Queued</Pill>
        )}
      </div>
    );
  });
  const doneLive = planIds.filter((id) => view.results[id]).length;

  const current = results.find((r) => r.test_case_id === sel) ?? notPassed[0] ?? results[0];

  return (
    <PageFrame
      label="Step 4 of 5"
      title="Execute"
      lede={
        allDbOnly
          ? `Run the ${approved.length} approved database verification case${approved.length === 1 ? "" : "s"} with read-only SQL checks.`
          : `Run the ${approved.length} approved case${approved.length === 1 ? "" : "s"} in a real browser. Every step is checked against the safety limits.`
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
            <BarNote>{allDbOnly ? "Read-only database checks only" : `Up to ${approved.length * MAX_STEPS} model calls`}</BarNote>
            <button type="button" className="primary" disabled={approved.length === 0} onClick={() => start(approved.map((t) => t.id))}>
              Run {approved.length} approved test{approved.length === 1 ? "" : "s"}
            </button>
          </>
        ) : (
          <>
            <BarNote />
            {blocked.length > 0 && (
              <button type="button" className="ghost" onClick={() => start(blocked.map((r) => r.test_case_id))}>
                Rerun blocked ({blocked.length})
              </button>
            )}
            {failed.length > 0 && blocked.length > 0 && (
              <button type="button" className="ghost" onClick={() => start(notPassed.map((r) => r.test_case_id))}>
                Rerun failed &amp; blocked ({notPassed.length})
              </button>
            )}
            {failed.length > 0 && blocked.length === 0 && (
              <button type="button" className="ghost" onClick={() => start(failed.map((r) => r.test_case_id))}>
                Rerun failed ({failed.length})
              </button>
            )}
            <button type="button" className="ghost" onClick={() => start(approved.map((t) => t.id))}>
              Run all again
            </button>
            <button type="button" className="primary" onClick={onContinue}>
              Continue to sign-off
            </button>
          </>
        )
      }
    >
      {pre && (
        <>
          <h2 className="h2 mt-0">Run settings</h2>
          {settings}
          <h2 className="h2">Results</h2>
          <div className="empty">
            <Icon name="clock" />
            <span>
              {allDbOnly
                ? "No results yet. Read-only SQL checks run directly against the selected database target."
                : `No results yet. Each test takes up to ${MAX_STEPS} model calls.`}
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
            <span>
              {concurrency} runner{concurrency === "1" ? "" : "s"}
            </span>
          </div>
          <div className="prog" role="progressbar" aria-label="Execution progress" aria-valuemin={0} aria-valuemax={planIds.length} aria-valuenow={doneLive}>
            <i style={{ width: `${planIds.length ? (doneLive / planIds.length) * 100 : 0}%` }} />
          </div>
          <h2 className="h2">Results</h2>
          <div className="rows">{liveRows}</div>
        </>
      )}

      {!live && !pre && current && (
        <>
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
                    <button key={r.test_case_id} type="button" className="res" aria-current={r === current} onClick={() => setSel(r.test_case_id)}>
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
          <details className="mt-8">
            <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">Run settings for reruns</summary>
            {settings}
          </details>
        </>
      )}
    </PageFrame>
  );
}
