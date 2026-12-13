"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { CreateRunRequest, ExecuteRequest, HealthResponse, ProviderCatalog, Run, RunSummary, StreamEvent, TestCase, TestCaseInput } from "@/types/api";
import { api } from "@/lib/api";
import { applyEvent, emptyView, SIGNOFF_AGENT, viewFromRun, type SwarmView } from "@/lib/swarm";
import { errorMessage, Icon, PageFrame } from "@/components/ui";
import Sidebar, { type StepNavItem } from "@/components/Sidebar";
import HiveDrawer from "@/components/HiveDrawer";
import NewRun from "@/components/steps/NewRun";
import Scope from "@/components/steps/Scope";
import Generate from "@/components/steps/Generate";
import Review from "@/components/steps/Review";
import Execute from "@/components/steps/Execute";
import Signoff from "@/components/steps/Signoff";
import Settings from "@/components/steps/Settings";

type Route = { page: "new" } | { page: "settings" } | { page: "run"; id: string; step: number | null; test: string | null };
type Live = { runId: string; kind: "generate" | "execute"; since: number; ctrl: AbortController; plan: string[] };

const STEPS = ["Scope", "Generate", "Review", "Execute", "Sign-off"] as const;
const LOCK_WHY: Record<number, string> = {
  2: "Locked: set the scope and generate first",
  3: "Locked: generate test cases first",
  4: "Locked: approve at least one case first",
  5: "Locked: run the tests first",
};

function parseHash(hash: string): Route | null {
  const [head, id, step, test] = hash.replace(/^#\/?/, "").split("/");
  if (head === "new") return { page: "new" };
  if (head === "settings") return { page: "settings" };
  if (head === "run" && id) return { page: "run", id, step: Number(step) || null, test: test ? decodeURIComponent(test) : null };
  return null;
}
const MOBILE = "(max-width: 860px)";
const subscribeHash = (cb: () => void) => {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
};
const subscribeMobile = (cb: () => void) => {
  const mq = window.matchMedia(MOBILE);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
};
const go = (hash: string) => {
  window.location.hash = hash;
};

/** Furthest step this run can open. Steps past an in-flight stream stay locked. */
function maxStep(run: Run, live: Live | null, stopped: string | null): number {
  const mine = live?.runId === run.id ? live.kind : null;
  if (mine === "generate" || run.status === "generating") return 2;
  let m = 1;
  if (run.swarm_events.length || run.test_cases.length || stopped === run.id) m = 2;
  if (run.test_cases.length) m = 3;
  if (run.test_cases.some((t) => t.approved)) m = 4;
  if (mine === "execute" || run.status === "executing") return 4;
  if (run.executions.length) m = 5;
  return m;
}

export default function Workspace() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [offline, setOffline] = useState(false);
  const [catalog, setCatalog] = useState<ProviderCatalog | null>(null);
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const hash = useSyncExternalStore(subscribeHash, () => window.location.hash, () => "");
  const route = useMemo(() => parseHash(hash), [hash]);
  const [run, setRun] = useState<Run | null>(null);
  const [view, setView] = useState<SwarmView>(emptyView);
  const [live, setLive] = useState<Live | null>(null);
  const [stopped, setStopped] = useState<string | null>(null);
  const [genCount, setGenCount] = useState(0);
  const [busy, setBusy] = useState<"create" | "signoff" | "delete" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hiveOpen, setHiveOpen] = useState(false);
  const [sideOpen, setSideOpen] = useState(false);
  const mobile = useSyncExternalStore(subscribeMobile, () => window.matchMedia(MOBILE).matches, () => false);
  const [announce, setAnnounce] = useState("");

  const runRef = useRef<Run | null>(null);
  const liveView = useRef<SwarmView>(emptyView());
  const hiveBtn = useRef<HTMLButtonElement>(null);
  const menuBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    runRef.current = run;
  }, [run]);

  // ---- data ----
  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await api.health());
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);
  const refreshRuns = useCallback(async () => {
    try {
      setRuns(await api.listRuns());
    } catch (e) {
      setRuns((r) => r ?? []);
      setError(errorMessage(e));
    }
  }, []);

  useEffect(() => {
    void (async () => {
      await Promise.all([refreshHealth(), refreshRuns()]);
    })();
    api.providers().then(setCatalog, () => undefined);
    const onHash = () => {
      setSideOpen(false);
      setError(null);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [refreshHealth, refreshRuns]);

  // Empty hash: open the newest run, or the new-run page.
  useEffect(() => {
    if (route === null && runs !== null && !parseHash(window.location.hash)) {
      window.location.replace(runs.length ? `#/run/${runs[0].id}` : "#/new");
    }
  }, [route, runs]);

  const liveRunId = useRef<string | null>(null);
  const showRun = useCallback((r: Run) => {
    setRun(r);
    setView(r.id === liveRunId.current ? liveView.current : viewFromRun(r));
  }, []);

  const routeRunId = route?.page === "run" ? route.id : null;
  useEffect(() => {
    if (!routeRunId || runRef.current?.id === routeRunId) return;
    let cancelled = false;
    api.getRun(routeRunId).then(
      (r) => !cancelled && showRun(r),
      (e) => !cancelled && setError(errorMessage(e)),
    );
    return () => {
      cancelled = true;
    };
  }, [routeRunId, showRun]);

  const reload = async (id: string) => {
    const r = await api.getRun(id);
    if (runRef.current?.id === id) showRun(r);
    await refreshRuns();
  };

  // ---- streams ----
  const onStreamEvent = (ev: StreamEvent) => {
    liveView.current = applyEvent(liveView.current, ev);
    if (runRef.current?.id === liveRunId.current) setView(liveView.current);
    if (ev.event === "error") setError(ev.data.detail);
  };

  const stream = async (current: Run, kind: Live["kind"], plan: string[], start: (signal: AbortSignal) => Promise<void>, base: SwarmView) => {
    const ctrl = new AbortController();
    liveRunId.current = current.id;
    liveView.current = base;
    setView(base);
    setStopped(null);
    setError(null);
    setLive({ runId: current.id, kind, since: Date.now(), ctrl, plan });
    let aborted = false;
    try {
      await start(ctrl.signal);
    } catch (e) {
      if (ctrl.signal.aborted) aborted = true;
      else setError(errorMessage(e));
    }
    liveRunId.current = null;
    setLive(null);
    if (aborted) {
      setStopped(current.id);
      setAnnounce(kind === "generate" ? "Generation stopped" : "Execution stopped");
    } else setAnnounce(kind === "generate" ? "Test cases ready for review" : "All tests finished");
    if (kind === "generate") setGenCount((n) => n + 1);
    try {
      // Backend resets a disconnected run's status asynchronously; a short wait avoids reading a stale "generating".
      if (aborted) await new Promise((r) => setTimeout(r, 400));
      await reload(current.id);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const generate = (current: Run) => {
    if (live) return;
    if (current.test_cases.length > 0 && !window.confirm("Generating again replaces the current test cases and their results. Continue?")) return;
    go(`#/run/${current.id}/2`);
    void stream(current, "generate", [], (signal) => api.generate(current.id, onStreamEvent, signal), emptyView());
  };

  const execute = (current: Run, req: ExecuteRequest) => {
    if (live) return;
    const ids = new Set(req.test_case_ids ?? []);
    const base: SwarmView = {
      ...view,
      steps: view.steps.filter((s) => !ids.has(s.test_case_id)),
      results: Object.fromEntries(Object.entries(view.results).filter(([k]) => !ids.has(k))),
    };
    void stream(current, "execute", [...ids], (signal) => api.execute(current.id, req, onStreamEvent, signal), base);
  };

  // ---- other actions ----
  const guard = async (kind: NonNullable<typeof busy>, fn: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const createRun = (req: CreateRunRequest) =>
    guard("create", async () => {
      const r = await api.createRun(req);
      showRun(r);
      await refreshRuns();
      go(`#/run/${r.id}/1`);
    });

  const patchRun = async (current: Run, fields: Partial<CreateRunRequest>): Promise<boolean> => {
    try {
      const updated = await api.updateRun(current.id, fields);
      if (runRef.current?.id === current.id) setRun(updated);
      if (fields.title) void refreshRuns();
      return true;
    } catch (e) {
      setError(errorMessage(e));
      return false;
    }
  };

  const saveCases = async (current: Run, cases: TestCaseInput[]): Promise<TestCase[] | null> => {
    try {
      const updated = await api.saveTestCases(current.id, cases);
      if (runRef.current?.id === current.id) setRun(updated);
      void refreshRuns();
      return updated.test_cases;
    } catch (e) {
      setError(errorMessage(e));
      return null;
    }
  };

  const signoff = (current: Run) =>
    guard("signoff", async () => {
      const model = `${current.model_pairing.provider}:${current.model_pairing.signoff_model}`;
      const status = (s: "working" | "done" | "failed", detail: string) =>
        setView((v) =>
          applyEvent(v, { event: "swarm.agent_status", data: { agent: SIGNOFF_AGENT, role: "Sign-Off Author", model, status: s, detail, timestamp: new Date().toISOString() } }),
        );
      status("working", "Computing verdict, RTM and defect log from execution records…");
      try {
        const report = await api.signoff(current.id);
        status("done", `Verdict ${report.verdict}`);
      } catch (e) {
        status("failed", errorMessage(e));
        throw e;
      }
      await reload(current.id);
    });

  const deleteRun = (current: Run) => {
    if (!window.confirm(`Delete run "${current.title}" and its screenshots?`)) return;
    void guard("delete", async () => {
      await api.deleteRun(current.id);
      setRun(null);
      setView(emptyView());
      const rest = (runs ?? []).filter((r) => r.id !== current.id);
      await refreshRuns();
      go(rest.length ? `#/run/${rest[0].id}` : "#/new");
    });
  };

  // ---- overlays ----
  const closeHive = useCallback(() => setHiveOpen(false), []);
  // Return focus once main is no longer inert (after the close renders).
  const hiveWasOpen = useRef(false);
  const restoreMenu = useRef(false);
  useEffect(() => {
    if (!sideOpen && restoreMenu.current) {
      restoreMenu.current = false;
      menuBtn.current?.focus();
    }
  }, [sideOpen]);
  useEffect(() => {
    if (hiveWasOpen.current && !hiveOpen) hiveBtn.current?.focus();
    hiveWasOpen.current = hiveOpen;
  }, [hiveOpen]);
  useEffect(() => {
    if (!sideOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setSideOpen(false);
      restoreMenu.current = true;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sideOpen]);
  useEffect(() => {
    if (sideOpen) document.querySelector<HTMLElement>("#sidebar a, #sidebar button")?.focus();
  }, [sideOpen]);

  // ---- derived ----
  const current = route?.page === "run" && run?.id === route.id ? run : null;
  const max = current ? maxStep(current, live, stopped) : 1;
  const defaultStep = current ? (live?.runId === current.id ? (live.kind === "generate" ? 2 : 4) : max) : 1;
  const step = current && route?.page === "run" ? Math.min(route.step ?? defaultStep, max) : null;
  const allDone = !!current?.signoff;
  const navSteps: StepNavItem[] = STEPS.map((label, i) => {
    const n = i + 1;
    const state = n > max ? "locked" : n < max || allDone ? "done" : "cur";
    return { n, label, state, why: LOCK_WHY[n] };
  });
  const liveRuns: Record<string, Live["kind"]> = live ? { [live.runId]: live.kind } : {};
  const mineLive = current && live?.runId === current.id ? live : null;
  const wide = step !== null && step >= 3;

  // Keep the URL honest when the requested step is locked or missing.
  useEffect(() => {
    if (current && step !== null && route?.page === "run" && route.step !== step) {
      window.history.replaceState(null, "", `#/run/${current.id}/${step}${route.test ? `/${encodeURIComponent(route.test)}` : ""}`);
    }
  }, [current, step, route]);

  const errorProps = { error, onDismissError: () => setError(null) };

  let content: React.ReactNode = null;
  if (route?.page === "new") {
    content = (
      <NewRun
        catalog={catalog}
        busy={busy === "create"}
        {...errorProps}
        onCreate={(req) => void createRun(req)}
        onCancel={() => go(runs?.length ? `#/run/${runs[0].id}` : "#/settings")}
      />
    );
  } else if (route?.page === "settings") {
    content = <Settings catalog={catalog} qdrantPoints={health?.qdrant_points ?? null} onIndexed={() => void refreshHealth()} />;
  } else if (route?.page === "run" && !current) {
    content = (
      <PageFrame label="Run" title="Loading run…" {...errorProps}>
        <p className="hint">Fetching the run from the backend.</p>
      </PageFrame>
    );
  } else if (current && step !== null) {
    const key = `${current.id}:${step}`;
    if (step === 1)
      content = (
        <Scope
          key={key}
          run={current}
          catalog={catalog}
          locked={live !== null || busy !== null}
          {...errorProps}
          onPatch={(f) => patchRun(current, f)}
          onGenerate={() => generate(current)}
          onDelete={() => deleteRun(current)}
        />
      );
    else if (step === 2)
      content = (
        <Generate
          key={key}
          run={current}
          view={view}
          liveSince={mineLive?.kind === "generate" ? mineLive.since : null}
          stopped={stopped === current.id}
          {...errorProps}
          onStop={() => live?.ctrl.abort()}
          onContinue={() => go(`#/run/${current.id}/3`)}
          onOpenHive={() => setHiveOpen(true)}
        />
      );
    else if (step === 3)
      content = (
        <Review
          key={`${key}:${genCount}`}
          testCases={current.test_cases}
          requirementIds={current.requirements.map((r) => r.req_id)}
          locked={mineLive !== null}
          {...errorProps}
          onSave={(cases) => saveCases(current, cases)}
          onContinue={() => go(`#/run/${current.id}/4`)}
        />
      );
    else if (step === 4)
      content = (
        <Execute
          key={key}
          run={current}
          view={view}
          liveSince={mineLive?.kind === "execute" ? mineLive.since : null}
          planIds={mineLive?.plan ?? []}
          initialTest={route?.page === "run" ? route.test : null}
          {...errorProps}
          onExecute={(req) => execute(current, req)}
          onStop={() => live?.ctrl.abort()}
          onContinue={() => go(`#/run/${current.id}/5`)}
        />
      );
    else
      content = (
        <Signoff
          key={key}
          run={current}
          busy={busy === "signoff"}
          {...errorProps}
          onGenerate={() => void signoff(current)}
          evidenceHref={(testId) => {
            const tc = current.test_cases.find((t) => t.test_id === testId || t.id === testId);
            return tc && current.executions.some((e) => e.test_case_id === tc.id) ? `#/run/${current.id}/4/${encodeURIComponent(tc.id)}` : null;
          }}
        />
      );
  }

  const crumb =
    route?.page === "settings" ? (
      <b>Settings</b>
    ) : route?.page === "new" ? (
      <b>New run</b>
    ) : current && step ? (
      <>
        {current.title} <span className="text-faint">/</span>{" "}
        <b>
          {step}. {STEPS[step - 1]}
        </b>
      </>
    ) : null;

  return (
    <>
    <div className="app">
      <Sidebar
        runs={runs ?? []}
        runId={current?.id ?? null}
        runTitle={current?.title ?? null}
        step={step}
        steps={navSteps}
        liveRuns={liveRuns}
        page={route?.page ?? "run"}
        health={health}
        offline={offline}
        open={sideOpen}
        inert={(mobile && !sideOpen) || hiveOpen}
        onLocked={setAnnounce}
      />
      {sideOpen && (
        <div
          className="backdrop"
          aria-hidden="true"
          onClick={() => {
            setSideOpen(false);
            restoreMenu.current = true;
          }}
        />
      )}

      <main className={`main ${wide ? "wide" : ""}`} inert={hiveOpen || (mobile && sideOpen)}>
        <div className="top">
          <div className="wrap flex min-h-14 items-center gap-3">
            <button ref={menuBtn} type="button" className="menu" aria-label="Open sidebar" aria-controls="sidebar" aria-expanded={sideOpen} onClick={() => setSideOpen(true)}>
              <Icon name="menu" size={20} />
            </button>
            <div className="truncate text-[13.5px] text-mute [&_b]:font-semibold [&_b]:text-ink">{crumb}</div>
            <button
              ref={hiveBtn}
              type="button"
              className="ghost ml-auto"
              aria-expanded={hiveOpen}
              aria-controls="hive"
              aria-label={live ? "Hive, live activity" : "Hive"}
              onClick={() => setHiveOpen(true)}
            >
              <Icon name="hex" />
              Hive
              {mineLive && <span className="live-badge">Live</span>}
            </button>
          </div>
        </div>
        {content}
      </main>
    </div>

      <div id="hive">
        <HiveDrawer open={hiveOpen} onClose={closeHive} view={view} pairing={current?.model_pairing ?? null} runTitle={current?.title ?? null} />
      </div>
      <div className="sr" aria-live="polite">
        {announce}
      </div>
    </>
  );
}
