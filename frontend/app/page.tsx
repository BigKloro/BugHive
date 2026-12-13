"use client";

import { useCallback, useEffect, useState } from "react";
import type {
  CreateRunRequest,
  ExecuteRequest,
  HealthResponse,
  ModelPairing,
  ProviderCatalog,
  Run,
  RunSummary,
  StreamEvent,
  TestCase,
  TestCaseInput,
} from "@/types/api";
import { api } from "@/lib/api";
import { applyEvent, emptyView, SIGNOFF_AGENT, viewFromRun, type SwarmView } from "@/lib/swarm";
import { ErrorBox, errorMessage, RunStatusPill } from "@/components/ui";
import KnowledgeBasePanel from "@/components/KnowledgeBasePanel";
import ModelPairingPicker from "@/components/ModelPairingPicker";
import NewRunForm from "@/components/NewRunForm";
import RunSidebar from "@/components/RunSidebar";
import SignOffReportView from "@/components/SignOffReportView";
import SwarmVisualizer from "@/components/SwarmVisualizer";
import TestCaseEditor from "@/components/TestCaseEditor";

type Busy = "create" | "load" | "generate" | "save" | "execute" | "signoff" | "delete" | "pairing" | null;

const STAGES = ["Scope & specs", "Generate", "Review", "Execute", "Sign-off"] as const;

function stageIndex(run: Run): number {
  if (run.signoff) return 5;
  if (run.executions.length > 0) return 4;
  if (run.test_cases.length > 0) return 2;
  return 1;
}

function StageStepper({ run }: { run: Run }) {
  const done = stageIndex(run);
  return (
    <ol className="flex flex-wrap gap-2 text-xs">
      {STAGES.map((s, i) => (
        <li
          key={s}
          className={`rounded-full border px-3 py-1 ${
            i < done ? "border-emerald-800 text-emerald-300" : i === done ? "border-zinc-300 text-zinc-100" : "border-zinc-800 text-zinc-600"
          }`}
        >
          {i + 1}. {s}
        </li>
      ))}
    </ol>
  );
}

function HealthBar({ health, offline }: { health: HealthResponse | null; offline: string | null }) {
  if (offline) {
    return <span className="text-xs text-red-300">Backend unreachable — start it with ./start.ps1</span>;
  }
  if (!health) return <span className="text-xs text-zinc-600">Checking backend…</span>;
  const dot = (ok: boolean) => (ok ? "text-emerald-400" : "text-zinc-600");
  return (
    <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-400">
      <span>
        <span className={dot(health.providers.claude_code)}>●</span> claude
      </span>
      <span>
        <span className={dot(health.providers.agy)}>●</span> agy
      </span>
      <span>Qdrant: {health.qdrant_points === null ? "unavailable" : `${health.qdrant_points} chunks`}</span>
    </div>
  );
}

export default function Workspace() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<ProviderCatalog | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [view, setView] = useState<SwarmView>(emptyView);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [kbOpen, setKbOpen] = useState(false);
  const [pairingDraft, setPairingDraft] = useState<ModelPairing | null>(null);

  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await api.health());
      setOffline(null);
    } catch (e) {
      setOffline(errorMessage(e));
    }
  }, []);

  const refreshRuns = useCallback(async () => {
    try {
      setRuns(await api.listRuns());
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      await refreshHealth();
      try {
        const cat = await api.providers();
        if (!cancelled) setCatalog(cat);
      } catch {
        // surfaced via the health bar
      }
      if (!cancelled) await refreshRuns();
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshHealth, refreshRuns]);

  const showRun = (r: Run) => {
    setRun(r);
    setView(viewFromRun(r));
    setPairingDraft(null);
  };

  const reloadRun = async (id: string) => {
    const r = await api.getRun(id);
    setRun(r);
    return r;
  };

  const guard = async (kind: Exclude<Busy, null>, fn: () => Promise<void>) => {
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

  /** Run a stream, then always reload the run; a stream error wins over a reload error. */
  const streamThenReload = async (stream: () => Promise<void>, reload: () => Promise<void>) => {
    let failure: unknown = null;
    try {
      await stream();
    } catch (e) {
      failure = e;
    }
    try {
      await reload();
      await refreshRuns();
    } catch (e) {
      failure ??= e;
    }
    if (failure) throw failure;
  };

  const selectRun = (id: string) => guard("load", async () => showRun(await api.getRun(id)));

  const createRun = (req: CreateRunRequest) =>
    guard("create", async () => {
      showRun(await api.createRun(req));
      await refreshRuns();
    });

  const onStreamEvent = (ev: StreamEvent) => {
    setView((v) => applyEvent(v, ev));
    if (ev.event === "error") setError(ev.data.detail);
  };

  const generate = (current: Run) => {
    if (current.test_cases.length > 0 && !window.confirm("Regenerating replaces the current test cases and their results. Continue?")) return;
    return guard("generate", async () => {
      setView(emptyView());
      await streamThenReload(
        () => api.generate(current.id, onStreamEvent),
        async () => showRun(await reloadRun(current.id)),
      );
    });
  };

  const saveCases = async (current: Run, cases: TestCaseInput[]): Promise<TestCase[] | null> => {
    setBusy("save");
    setError(null);
    try {
      const updated = await api.saveTestCases(current.id, cases);
      setRun(updated);
      void refreshRuns();
      return updated.test_cases;
    } catch (e) {
      setError(errorMessage(e));
      return null;
    } finally {
      setBusy(null);
    }
  };

  const execute = (current: Run, req: ExecuteRequest) =>
    guard("execute", async () => {
      const ids = new Set(req.test_case_ids ?? []);
      setView((v) => ({
        ...v,
        steps: v.steps.filter((s) => !ids.has(s.test_case_id)),
        results: Object.fromEntries(Object.entries(v.results).filter(([k]) => !ids.has(k))),
      }));
      await streamThenReload(
        () => api.execute(current.id, req, onStreamEvent),
        async () => void (await reloadRun(current.id)),
      );
    });

  const signoff = (current: Run) =>
    guard("signoff", async () => {
      const model = `${current.model_pairing.provider}:${current.model_pairing.signoff_model}`;
      const status = (status: "working" | "done" | "failed", detail: string) =>
        setView((v) =>
          applyEvent(v, {
            event: "swarm.agent_status",
            data: { agent: SIGNOFF_AGENT, role: "Sign-Off Author", model, status, detail, timestamp: new Date().toISOString() },
          }),
        );
      status("working", "Computing verdict, RTM and defect log from execution records…");
      try {
        const report = await api.signoff(current.id);
        status("done", `Verdict ${report.verdict} (${report.llm_used ? "LLM narrative" : "deterministic fallback narrative"})`);
      } catch (e) {
        status("failed", errorMessage(e));
        throw e;
      }
      await reloadRun(current.id);
      await refreshRuns();
    });

  const deleteRun = (current: Run) => {
    if (!window.confirm(`Delete run "${current.title}" and its screenshots?`)) return;
    return guard("delete", async () => {
      await api.deleteRun(current.id);
      setRun(null);
      setView(emptyView());
      await refreshRuns();
    });
  };

  const savePairing = (current: Run, pairing: ModelPairing) =>
    guard("pairing", async () => {
      const updated = await api.updateRun(current.id, { model_pairing: pairing });
      setRun(updated);
      setPairingDraft(null);
    });

  const streaming = busy === "generate" || busy === "execute";
  const approved = run?.test_cases.filter((t) => t.approved).length ?? 0;

  return (
    <div className="min-h-screen">
      <header className="border-b border-zinc-800">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4 px-6 py-3">
          <div>
            <span className="font-semibold tracking-tight">QA-Copilot</span>
            <span className="ml-2 text-xs text-zinc-500">SIT workspace</span>
          </div>
          <div className="flex items-center gap-4">
            <HealthBar health={health} offline={offline} />
            <button type="button" className="btn-ghost" onClick={() => setKbOpen(true)}>
              Knowledge base
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-[1600px] flex-col gap-6 px-6 py-6 lg:flex-row">
        <RunSidebar
          runs={runs}
          selectedId={run?.id ?? null}
          disabled={busy !== null}
          onSelect={(id) => void selectRun(id)}
          onNew={() => {
            setRun(null);
            setView(emptyView());
            setError(null);
          }}
        />

        <main className="min-w-0 flex-1 space-y-6">
          <ErrorBox message={error} onDismiss={() => setError(null)} />

          {!run && <NewRunForm catalog={catalog} busy={busy !== null} onCreate={createRun} />}

          {run && (
            <>
              <section className="card space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h1 className="text-lg font-semibold">{run.title}</h1>
                      <RunStatusPill status={run.status} />
                    </div>
                    <p className="truncate text-xs text-zinc-500">
                      {run.preset === "saucedemo" ? "SwagLabs demo preset" : "Custom target"} · {run.target_url}
                      {run.extra_allowed_hosts.length > 0 && ` · +${run.extra_allowed_hosts.join(", ")}`} · persona {run.persona}
                    </p>
                    <p className="font-mono text-[11px] text-zinc-600">
                      {run.model_pairing.provider} · writers {run.model_pairing.worker_model} · reviewer {run.model_pairing.reviewer_model} · browser{" "}
                      {run.model_pairing.browser_model} · sign-off {run.model_pairing.signoff_model}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="btn-ghost" disabled={busy !== null || !catalog} onClick={() => setPairingDraft(pairingDraft ? null : run.model_pairing)}>
                      Models
                    </button>
                    <button type="button" className="btn-ghost" disabled={busy !== null} onClick={() => void deleteRun(run)}>
                      Delete
                    </button>
                    <button type="button" className="btn" disabled={busy !== null} onClick={() => void generate(run)}>
                      {busy === "generate" ? "Generating…" : run.test_cases.length ? "Regenerate test cases" : "Generate test cases"}
                    </button>
                  </div>
                </div>
                <StageStepper run={run} />
                {pairingDraft && catalog && (
                  <div className="space-y-3 border-t border-zinc-800 pt-3">
                    <ModelPairingPicker catalog={catalog} value={pairingDraft} onChange={setPairingDraft} disabled={busy !== null} />
                    <div className="flex justify-end gap-2">
                      <button type="button" className="btn-ghost" onClick={() => setPairingDraft(null)}>
                        Cancel
                      </button>
                      <button type="button" className="btn" disabled={busy !== null} onClick={() => void savePairing(run, pairingDraft)}>
                        Save model pairing
                      </button>
                    </div>
                  </div>
                )}
                {run.requirements.length > 0 && (
                  <details className="text-xs">
                    <summary className="cursor-pointer text-zinc-400">{run.requirements.length} requirement(s) in scope</summary>
                    <ul className="mt-2 space-y-1">
                      {run.requirements.map((r) => (
                        <li key={r.req_id}>
                          <span className="font-mono text-zinc-200">{r.req_id}</span> <span className="text-zinc-400">{r.title}</span>{" "}
                          <span className="text-zinc-600">({r.source})</span>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </section>

              <SwarmVisualizer view={view} pairing={run.model_pairing} runTitle={run.title} />

              {busy !== "generate" && (
                <TestCaseEditor
                  key={`${run.id}:${run.test_cases.map((t) => t.id).join(",")}`}
                  testCases={run.test_cases}
                  results={view.results}
                  preset={run.preset}
                  provider={run.model_pairing.provider}
                  busy={busy !== null}
                  onSave={(cases) => saveCases(run, cases)}
                  onExecute={(req) => execute(run, req)}
                />
              )}

              {run.executions.length > 0 && !streaming && (
                <section className="card flex flex-wrap items-center justify-between gap-3">
                  <div className="text-sm text-zinc-300">
                    {run.executions.length} execution record(s) · {approved} approved case(s). Sign-off verdicts are computed from these records only.
                  </div>
                  <button type="button" className="btn" disabled={busy !== null} onClick={() => void signoff(run)}>
                    {busy === "signoff" ? "Generating sign-off…" : run.signoff ? "Regenerate sign-off" : "Generate SIT sign-off"}
                  </button>
                </section>
              )}

              {run.signoff && <SignOffReportView report={run.signoff} runTitle={run.title} />}
            </>
          )}
        </main>
      </div>

      {kbOpen && (
        <KnowledgeBasePanel qdrantPoints={health?.qdrant_points ?? null} onClose={() => setKbOpen(false)} onIndexed={() => void refreshHealth()} />
      )}
    </div>
  );
}
