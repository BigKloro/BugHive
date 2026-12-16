"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type {
  CreateRunRequest,
  ExecuteRequest,
  FlowAnalysisResult,
  HealthResponse,
  ProviderCatalog,
  Run,
  RunSummary,
  RunUpdate,
  StreamEvent,
  TestCase,
  TestCaseInput,
} from "@/types/api";
import { api, downloadBlob } from "@/lib/api";
import { applyEvent, emptyView, SIGNOFF_AGENT, viewFromRun, type SwarmView } from "@/lib/swarm";
import { errorMessage, Icon, LanguageSwitcher, PageFrame, prefs } from "@/components/ui";
import { useI18n, type MessageKey } from "@/lib/i18n";
import Sidebar, { type StepNavItem } from "@/components/Sidebar";
import HiveDrawer from "@/components/HiveDrawer";
import TokenGate from "@/components/TokenGate";
import ImportTestCasesModal from "@/components/ImportTestCasesModal";
import NewRun from "@/components/steps/NewRun";
import Scope from "@/components/steps/Scope";
import Generate from "@/components/steps/Generate";
import Review from "@/components/steps/Review";
import Execute from "@/components/steps/Execute";
import Signoff from "@/components/steps/Signoff";
import Settings from "@/components/steps/Settings";

type Route =
  | { page: "new" }
  | { page: "settings"; googleConnected?: boolean }
  | { page: "run"; id: string; step: number | null; test: string | null };
type Live = { runId: string; kind: "generate" | "execute"; since: number; ctrl: AbortController; plan: string[] };

const STEPS = ["Scope", "Generate", "Review", "Execute", "Sign-off"] as const;
const LOCK_WHY: Record<number, MessageKey> = { 2: "shell.lock2", 3: "shell.lock3", 4: "shell.lock4", 5: "shell.lock5" };

// Labels translate; the instruction sent to the LLM stays English.
const REGEN_PRESETS: ReadonlyArray<{ label: MessageKey; instruction: string }> = [
  {
    label: "shell.regen.tighten",
    instruction: "Make the expected observable assertion concrete and unambiguously verifiable with exact visible text, URL, count, or state.",
  },
  {
    label: "shell.regen.negative",
    instruction: "Focus on an invalid input, boundary condition, or error handling path with a clear expected error state.",
  },
  {
    label: "shell.regen.persona",
    instruction: "Tailor preconditions, permissions, and navigation steps specifically for the configured test persona.",
  },
  {
    label: "shell.regen.simplify",
    instruction: "Simplify the navigation goal into fewer, clearer browser actions that complete reliably within the 15-step cap.",
  },
];

function parseHash(hash: string): Route | null {
  const [pathPart, queryPart] = hash.replace(/^#\/?/, "").split("?");
  const [head, id, step, test] = pathPart.split("/");
  if (head === "new") return { page: "new" };
  if (head === "settings") {
    const params = new URLSearchParams(queryPart ?? "");
    return { page: "settings", googleConnected: params.get("google") === "connected" };
  }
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
  const { t } = useI18n();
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
  const [regenCount, setRegenCount] = useState(0);
  const [importCount, setImportCount] = useState(0);
  const [busy, setBusy] = useState<"create" | "signoff" | "delete" | null>(null);
  const [exportingSheet, setExportingSheet] = useState<"xlsx" | "csv" | null>(null);
  const [regenTarget, setRegenTarget] = useState<{ runId: string; tc: TestCase } | null>(null);
  const [regenInstruction, setRegenInstruction] = useState("");
  const [regeneratingId, setRegeneratingId] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hiveOpen, setHiveOpen] = useState(false);
  const [sideOpen, setSideOpen] = useState(false);
  const mobile = useSyncExternalStore(subscribeMobile, () => window.matchMedia(MOBILE).matches, () => false);
  const [announce, setAnnounce] = useState("");

  const runRef = useRef<Run | null>(null);
  const liveView = useRef<SwarmView>(emptyView());
  const hiveBtn = useRef<HTMLButtonElement>(null);
  const menuBtn = useRef<HTMLButtonElement>(null);
  const regenInputRef = useRef<HTMLTextAreaElement>(null);
  const regenReturnFocusRef = useRef<HTMLElement | null>(null);
  const importReturnFocusRef = useRef<HTMLElement | null>(null);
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
      setImportOpen(false);
      setError(null);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [refreshHealth, refreshRuns]);

  // Refresh health after returning from Google OAuth callback.
  const googleConnectedRoute = route?.page === "settings" && Boolean(route.googleConnected);
  useEffect(() => {
    if (!googleConnectedRoute) return;
    let cancelled = false;
    api.health().then(
      (h) => {
        if (cancelled) return;
        setHealth(h);
        setOffline(false);
      },
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, [googleConnectedRoute]);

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

  const reload = useCallback(
    async (id: string) => {
      const r = await api.getRun(id);
      if (runRef.current?.id === id) showRun(r);
      await refreshRuns();
    },
    [refreshRuns, showRun],
  );

  // ---- streams ----
  const onStreamEvent = (ev: StreamEvent) => {
    liveView.current = applyEvent(liveView.current, ev);
    if (runRef.current?.id === liveRunId.current) setView(liveView.current);
    if (ev.event === "error") setError(ev.data.detail);
    if (ev.event === "signoff.completed" || ev.event === "execution.completed") {
      void reload(ev.data.run_id).catch(() => undefined);
    }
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
    // Reload before clearing `live`: with live gone, the stale run (no cases yet) would cap the step
    // and the URL guard would bounce the user from Generate back to Scope.
    try {
      // Backend resets a disconnected run's status asynchronously; a short wait avoids reading a stale "generating".
      if (aborted) await new Promise((r) => setTimeout(r, 400));
      await reload(current.id);
    } catch (e) {
      setError(errorMessage(e));
    }
    liveRunId.current = null;
    setLive(null);
    if (aborted) {
      setStopped(current.id);
      setAnnounce(t(kind === "generate" ? "shell.announce.genStopped" : "shell.announce.execStopped"));
    } else setAnnounce(t(kind === "generate" ? "shell.announce.genReady" : "shell.announce.execDone"));
    if (kind === "generate") setGenCount((n) => n + 1);
  };

  const generate = (current: Run) => {
    if (live) return;
    if (current.test_cases.length > 0 && !window.confirm(t("shell.confirm.regenerate"))) return;
    go(`#/run/${current.id}/2`);
    void stream(current, "generate", [], (signal) => api.generate(current.id, onStreamEvent, signal), emptyView());
  };

  const execute = (current: Run, req: ExecuteRequest, sourceView: SwarmView = view) => {
    if (live) return;
    const ids = new Set(req.test_case_ids ?? []);
    const base: SwarmView = {
      ...sourceView,
      steps: sourceView.steps.filter((s) => !ids.has(s.test_case_id)),
      results: Object.fromEntries(Object.entries(sourceView.results).filter(([k]) => !ids.has(k))),
    };
    void stream(current, "execute", [...ids], (signal) => api.execute(current.id, req, onStreamEvent, signal), base);
  };

  const openImport = () => {
    if (live || busy) return;
    importReturnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setImportOpen(true);
  };

  const onImportCommitted = (updatedRun: Run, nextAction: "review" | "execute", execReq?: ExecuteRequest) => {
    importReturnFocusRef.current = null;
    showRun(updatedRun);
    setImportCount((n) => n + 1);
    setImportOpen(false);
    void refreshRuns();
    if (nextAction === "review") {
      go(`#/run/${updatedRun.id}/3`);
      setAnnounce(t("shell.announce.importReview"));
    } else if (execReq) {
      go(`#/run/${updatedRun.id}/4`);
      setAnnounce(t("shell.announce.importExecute"));
      execute(updatedRun, execReq, viewFromRun(updatedRun));
    }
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

  const patchRun = async (current: Run, fields: RunUpdate): Promise<boolean> => {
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

  const openRegenerate = (runId: string, tc: TestCase) => {
    regenReturnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setRegenInstruction("");
    setRegenTarget({ runId, tc });
  };

  const submitRegenerate = async () => {
    if (!regenTarget || regeneratingId) return;
    const { runId, tc } = regenTarget;
    setRegeneratingId(tc.id);
    setError(null);
    try {
      const updated = await api.regenerateTestCase(runId, tc.id, regenInstruction.trim());
      if (runRef.current?.id === runId) showRun(updated);
      setRegenCount((n) => n + 1);
      setRegenTarget(null);
      setAnnounce(t("shell.announce.regenerated", { id: tc.test_id }));
      void refreshRuns();
    } catch (e) {
      setError(errorMessage(e));
      setRegenTarget(null);
    } finally {
      setRegeneratingId(null);
    }
  };

  const exportSheet = async (current: Run, format: "xlsx" | "csv") => {
    setExportingSheet(format);
    setError(null);
    try {
      const meta = prefs.exportMeta(current.title);
      const { blob, filename } = await api.exportSheet(current.id, { format, ...meta });
      downloadBlob(blob, filename);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setExportingSheet(null);
    }
  };

  const signoff = (current: Run) =>
    guard("signoff", async () => {
      const model = `${current.model_pairing.provider}:${current.model_pairing.signoff_model}`;
      const status = (s: "working" | "done" | "failed", detail: string) =>
        setView((v) =>
          applyEvent(v, { event: "swarm.agent_status", data: { agent: SIGNOFF_AGENT, role: "Sign-Off Author", model, status: s, detail, timestamp: new Date().toISOString() } }),
        );
      status("working", t("shell.signoff.computing"));
      try {
        const report = await api.signoff(current.id);
        status("done", t("shell.signoff.verdict", { v: report.verdict }));
      } catch (e) {
        status("failed", errorMessage(e));
        throw e;
      }
      await reload(current.id);
    });

  const deleteRun = (current: Run) => {
    if (!window.confirm(t("shell.confirm.deleteRun", { title: current.title }))) return;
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
  const regenWasOpen = useRef(false);
  const importWasOpen = useRef(false);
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
    if (regenTarget) {
      regenInputRef.current?.focus();
    } else if (regenWasOpen.current) {
      regenReturnFocusRef.current?.focus();
      regenReturnFocusRef.current = null;
    }
    regenWasOpen.current = regenTarget !== null;
  }, [regenTarget]);
  useEffect(() => {
    if (!importOpen && importWasOpen.current) {
      importReturnFocusRef.current?.focus();
      importReturnFocusRef.current = null;
    }
    importWasOpen.current = importOpen;
  }, [importOpen]);
  useEffect(() => {
    if (!regenTarget && !importOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (regenTarget && !regeneratingId) setRegenTarget(null);
      else if (importOpen) setImportOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [regenTarget, regeneratingId, importOpen]);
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
    return { n, label, state, why: LOCK_WHY[n] && t(LOCK_WHY[n]) };
  });
  const liveRuns: Record<string, Live["kind"]> = live ? { [live.runId]: live.kind } : {};
  const mineLive = current && live?.runId === current.id ? live : null;
  const wide = step !== null && step >= 3;
  const modalOpen = regenTarget !== null || importOpen;

  // Keep the URL honest when the requested step is locked or missing.
  useEffect(() => {
    if (current && step !== null && route?.page === "run" && route.step !== step) {
      window.history.replaceState(null, "", `#/run/${current.id}/${step}${route.test ? `/${encodeURIComponent(route.test)}` : ""}`);
    }
  }, [current, step, route]);

  const errorProps = { error, onDismissError: () => setError(null) };
  const dbProfiles = health?.db_profiles ?? [];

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
    content = (
      <Settings
        catalog={catalog}
        qdrantPoints={health?.qdrant_points ?? null}
        googleSheets={health?.google_sheets ?? null}
        dbProfiles={dbProfiles}
        googleJustConnected={route.googleConnected}
        onIndexed={() => void refreshHealth()}
      />
    );
  } else if (route?.page === "run" && !current) {
    content = (
      <PageFrame label={t("shell.run")} title={t("shell.loadingRun")} {...errorProps}>
        <p className="hint">{t("shell.fetchingRun")}</p>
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
          jiraEnabled={Boolean(health?.jira)}
          locked={live !== null || busy !== null}
          {...errorProps}
          onPatch={(f) => patchRun(current, f)}
          onIndexed={() => void refreshHealth()}
          onOpenImport={openImport}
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
          key={`${key}:${genCount}:${regenCount}:${importCount}`}
          testCases={current.test_cases}
          requirements={current.requirements}
          specNotes={current.spec_notes ?? []}
          locked={mineLive !== null}
          regeneratingId={regeneratingId}
          exportingFormat={exportingSheet}
          {...errorProps}
          onSave={(cases) => saveCases(current, cases)}
          onPatchNotes={(notes) => patchRun(current, { spec_notes: notes })}
          onRequestRegenerate={(tc) => openRegenerate(current.id, tc)}
          onExportSheet={(format) => exportSheet(current, format)}
          onOpenImport={openImport}
          onContinue={() => go(`#/run/${current.id}/4`)}
        />
      );
    else if (step === 4)
      content = (
        <Execute
          key={key}
          run={current}
          view={view}
          dbProfiles={dbProfiles}
          liveSince={mineLive?.kind === "execute" ? mineLive.since : null}
          planIds={mineLive?.plan ?? []}
          initialTest={route?.page === "run" ? route.test : null}
          {...errorProps}
          onFlowAnalyzed={(analysis: FlowAnalysisResult) =>
            setRun((prev) => (prev && prev.id === current.id ? { ...prev, flow_analysis: analysis } : prev))
          }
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
          googleSheets={health?.google_sheets ?? null}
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
      <b>{t("shell.settings")}</b>
    ) : route?.page === "new" ? (
      <b>{t("shell.newRun")}</b>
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
          inert={(mobile && !sideOpen) || hiveOpen || modalOpen}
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

        <main className={`main ${wide ? "wide" : ""}`} inert={hiveOpen || (mobile && sideOpen) || modalOpen}>
          <div className="top">
            <div className="wrap flex min-h-14 items-center gap-3">
              <button ref={menuBtn} type="button" className="menu" aria-label={t("shell.openSidebar")} aria-controls="sidebar" aria-expanded={sideOpen} onClick={() => setSideOpen(true)}>
                <Icon name="menu" size={20} />
              </button>
              <div className="min-w-0 truncate text-[13.5px] text-mute [&_b]:font-semibold [&_b]:text-ink">{crumb}</div>
              <div className="ml-auto flex shrink-0 items-center gap-2">
                <LanguageSwitcher compact />
                <button
                  ref={hiveBtn}
                  type="button"
                  className="ghost"
                  aria-expanded={hiveOpen}
                  aria-controls="hive"
                  aria-label={live ? t("shell.hiveLive") : "Hive"}
                  onClick={() => setHiveOpen(true)}
                >
                  <Icon name="hex" />
                  Hive
                  {mineLive && <span className="live-badge">{t("shell.live")}</span>}
                </button>
              </div>
            </div>
          </div>
          {content}
        </main>
      </div>

      <div id="hive">
        <HiveDrawer open={hiveOpen} onClose={closeHive} view={view} pairing={current?.model_pairing ?? null} runTitle={current?.title ?? null} />
      </div>

      {regenTarget && (
        <>
          <div
            className="backdrop modal-backdrop"
            aria-hidden="true"
            onClick={() => !regeneratingId && setRegenTarget(null)}
          />
          <div className="modal-wrap" role="dialog" aria-modal="true" aria-labelledby="regen-title">
            <div className="modal">
              <div className="modal-head">
                <span id="regen-title">
                  {t("shell.regen.title")} <span className="mono">{regenTarget.tc.test_id}</span>
                </span>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={t("shell.regen.close")}
                  disabled={regeneratingId !== null}
                  onClick={() => setRegenTarget(null)}
                >
                  <Icon name="x" />
                </button>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void submitRegenerate();
                }}
              >
                <div className="modal-body">
                  <div className="text-[13.5px] text-mute">
                    <b className="text-ink">{regenTarget.tc.title}</b>
                  </div>
                  <div>
                    <div className="mb-1.5 text-[13px] font-medium text-mute">{t("shell.regen.presets")}</div>
                    <div className="flex flex-wrap gap-1.5">
                      {REGEN_PRESETS.map((p) => (
                        <button
                          key={p.label}
                          type="button"
                          className="chip-btn choice"
                          aria-pressed={regenInstruction.trim() === p.instruction}
                          disabled={regeneratingId !== null}
                          onClick={() => setRegenInstruction(p.instruction)}
                        >
                          {t(p.label)}
                        </button>
                      ))}
                    </div>
                  </div>
                  <label className="grid gap-1.5 text-[13.5px] text-mute">
                    <span>{t("shell.regen.instruction")}</span>
                    <textarea
                      ref={regenInputRef}
                      className="field min-h-24"
                      maxLength={500}
                      disabled={regeneratingId !== null}
                      placeholder={t("shell.regen.placeholder")}
                      value={regenInstruction}
                      onChange={(e) => setRegenInstruction(e.target.value)}
                    />
                  </label>
                </div>
                <div className="modal-foot">
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={regeneratingId !== null}
                    onClick={() => setRegenTarget(null)}
                  >
                    {t("common.cancel")}
                  </button>
                  <button type="submit" className="primary" disabled={regeneratingId !== null}>
                    <Icon name={regeneratingId ? "spin" : "sparkle"} />
                    {regeneratingId ? t("shell.regen.busy") : t("shell.regen.submit")}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </>
      )}

      {importOpen && current && (
        <ImportTestCasesModal
          key={current.id}
          run={current}
          googleSheets={health?.google_sheets ?? null}
          dbProfiles={dbProfiles}
          onClose={() => setImportOpen(false)}
          onCommitted={onImportCommitted}
        />
      )}

      <TokenGate />

      <div className="sr" aria-live="polite">
        {announce}
      </div>
    </>
  );
}
