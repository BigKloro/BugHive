"use client";

import { useEffect, useState } from "react";
import type { BrowserCompletedData, ExecuteRequest, Run } from "@/types/api";
import type { SwarmView } from "@/lib/swarm";
import { BarNote, fmtElapsed, Icon, OutcomeBadge, PageFrame, Pill, Screenshot, Segmented, Switch } from "@/components/ui";

const MAX_STEPS = 15;

interface Props {
  run: Run;
  view: SwarmView;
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

function Evidence({ result }: { result: BrowserCompletedData }) {
  const steps = result.trajectory;
  const [picked, setPicked] = useState<number | null>(null);
  const k = picked ?? Math.max(0, steps.length - 1);
  const cur = steps[k];
  const shot = cur?.screenshot_path ?? result.final_screenshot_path;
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
      {(result.deviation_notes?.length ?? 0) > 0 && (
        <>
          <h2 className="h2 mt-4">UI deviations &amp; caveats</h2>
          <ul className="m-0 list-disc pl-5 text-[13px] text-muted">
            {result.deviation_notes!.map((d, i) => (
              <li key={i} className="py-1">
                {d}
              </li>
            ))}
          </ul>
        </>
      )}
      {(result.network_summary?.length ?? 0) > 0 && (
        <>
          <h2 className="h2 mt-4">Network activity</h2>
          <ul className="mono m-0 list-none p-0 text-[12px] text-muted">
            {result.network_summary!.map((n, i) => (
              <li key={i} className="break-all border-b border-line py-1">
                {n}
              </li>
            ))}
          </ul>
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

export default function Execute({ run, view, liveSince, planIds, initialTest, error, onDismissError, onExecute, onStop, onContinue }: Props) {
  const agy = run.model_pairing.provider === "agy";
  const [picked, setPicked] = useState<"1" | "2" | "3">("2");
  const concurrency = agy ? "1" : picked;
  const [headless, setHeadless] = useState(true);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [sel, setSel] = useState<string | null>(initialTest);
  const [now, setNow] = useState(() => Date.now());

  const live = liveSince !== null;
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [live]);

  const approved = run.test_cases.filter((t) => t.approved);
  const results = run.test_cases.map((t) => view.results[t.id]).filter((r): r is BrowserCompletedData => !!r);
  const pre = !live && results.length === 0;
  const failed = results.filter((r) => r.outcome === "bug_detected");
  const blocked = results.filter((r) => r.outcome === "agent_blocked");
  const notPassed = results.filter((r) => r.outcome !== "test_passed");

  const start = (ids: string[]) => {
    const req: ExecuteRequest = { test_case_ids: ids, concurrency: Number(concurrency) as 1 | 2 | 3, headless };
    if (username.trim()) req.login_username = username.trim();
    if (password) req.login_password = password;
    setPassword(""); // runtime only: never kept after the request is sent
    setSel(null);
    onExecute(req);
  };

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
          <OutcomeBadge outcome={res.outcome} extra={` · ${res.steps_taken} steps`} />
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
      lede={`Run the ${approved.length} approved case${approved.length === 1 ? "" : "s"} in a real browser. Every step is checked against the safety limits.`}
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
            <BarNote>Up to {approved.length * MAX_STEPS} model calls</BarNote>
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
            <span>No results yet. Each test takes up to {MAX_STEPS} model calls.</span>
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
                      <OutcomeBadge outcome={r.outcome} extra={` · ${r.steps_taken} steps`} />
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
