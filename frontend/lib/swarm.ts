import type {
  AgentStatus,
  AgentStatusData,
  BrowserCompletedData,
  BrowserStepData,
  ModelPairing,
  Run,
  StreamEvent,
  SwarmMessageData,
} from "@/types/api";

export interface AgentCard {
  agent: string;
  role: string;
  model: string;
  status: AgentStatus;
  detail: string;
  startedAt: string | null;
  endedAt: string | null;
}

/** Events the hive replays: agent status changes and agent-to-agent messages, in arrival order. */
export type HiveEvent = Extract<StreamEvent, { event: "swarm.agent_status" | "swarm.message" }>;

export interface SwarmView {
  agents: Record<string, AgentCard>;
  timeline: HiveEvent[];
  messages: SwarmMessageData[];
  steps: BrowserStepData[];
  results: Record<string, BrowserCompletedData>;
}

export const BASE_ROSTER: ReadonlyArray<{ agent: string; role: string; modelKey: keyof ModelPairing | null }> = [
  { agent: "spec-analyst", role: "Spec Analyst", modelKey: null },
  { agent: "happy-path-writer", role: "Test Writer", modelKey: "worker_model" },
  { agent: "edge-writer", role: "Test Writer", modelKey: "worker_model" },
  { agent: "negative-auth-writer", role: "Test Writer", modelKey: "worker_model" },
  { agent: "qa-reviewer", role: "QA Reviewer", modelKey: "reviewer_model" },
];

export const SIGNOFF_AGENT = "signoff-author";

export function emptyView(): SwarmView {
  return { agents: {}, timeline: [], messages: [], steps: [], results: {} };
}

function upsertAgent(view: SwarmView, d: AgentStatusData): SwarmView {
  const prev = view.agents[d.agent];
  const active = d.status === "working" || d.status === "revising";
  const card: AgentCard = {
    agent: d.agent,
    role: d.role,
    model: d.model,
    status: d.status,
    detail: d.detail,
    startedAt: active ? (prev && !prev.endedAt ? prev.startedAt : d.timestamp) : (prev?.startedAt ?? d.timestamp),
    endedAt: active ? null : d.timestamp,
  };
  return { ...view, agents: { ...view.agents, [d.agent]: card } };
}

/** Pure fold of one SSE event into the visualizer state. */
export function applyEvent(view: SwarmView, ev: StreamEvent): SwarmView {
  switch (ev.event) {
    case "swarm.agent_status":
      return { ...upsertAgent(view, ev.data), timeline: [...view.timeline, ev] };
    case "swarm.message":
      return { ...view, messages: [...view.messages, ev.data], timeline: [...view.timeline, ev] };
    case "browser.step_completed":
      return { ...view, steps: [...view.steps, ev.data] };
    case "browser.completed":
      return { ...view, results: { ...view.results, [ev.data.test_case_id]: ev.data } };
    default:
      return view;
  }
}

/** Rebuild the visualizer from what a saved run persisted (swarm events + execution trajectories). */
export function viewFromRun(run: Run): SwarmView {
  let view = run.swarm_events.reduce(applyEvent, emptyView());
  const steps: BrowserStepData[] = [];
  const results: Record<string, BrowserCompletedData> = {};
  for (const ex of run.executions) {
    for (const s of ex.trajectory) {
      steps.push({ ...s, run_id: run.id, test_case_id: ex.test_case_id, test_id: ex.test_id, worker_name: ex.worker_name });
    }
    const tc = run.test_cases.find((t) => t.id === ex.test_case_id);
    results[ex.test_case_id] = {
      run_id: run.id,
      test_case_id: ex.test_case_id,
      test_id: ex.test_id,
      worker_name: ex.worker_name,
      persona: tc?.persona ?? "",
      outcome: ex.outcome,
      failure_reason: ex.failure_reason,
      steps_taken: ex.steps_taken,
      max_steps: ex.max_steps,
      evidence_summary: ex.evidence_summary,
      console_errors: ex.console_errors,
      trajectory: ex.trajectory,
      duration_ms: ex.duration_ms,
      final_screenshot_path: ex.final_screenshot_path,
      deviation_notes: ex.deviation_notes ?? [],
      network_summary: ex.network_summary ?? [],
      blocker_action_needed: ex.blocker_action_needed ?? null,
      db_check_results: ex.db_check_results ?? [],
      api_logs: ex.api_logs ?? [],
      api_check_results: ex.api_check_results ?? [],
      captured_vars: ex.captured_vars ?? {},
      token_usage: ex.token_usage ?? {},
    };
  }
  view = { ...view, steps, results };
  if (run.signoff) {
    view = applyEvent(view, {
      event: "swarm.agent_status",
      data: {
      agent: SIGNOFF_AGENT,
      role: "Sign-Off Author",
      model: `${run.model_pairing.provider}:${run.model_pairing.signoff_model}`,
      status: "done",
      detail: `Verdict ${run.signoff.verdict} (${run.signoff.llm_used ? "LLM narrative" : "deterministic fallback narrative"})`,
      timestamp: run.signoff.generated_at,
      },
    });
  }
  return view;
}

/** Full roster in display order: fixed swarm agents, any browser runners or DB verifiers seen, then the sign-off author. */
export function rosterCards(view: SwarmView, pairing: ModelPairing): AgentCard[] {
  const placeholder = (agent: string, role: string, model: string): AgentCard => ({
    agent,
    role,
    model,
    status: "waiting",
    detail: "",
    startedAt: null,
    endedAt: null,
  });
  const tag = (key: keyof ModelPairing | null) => (key ? `${pairing.provider}:${pairing[key]}` : "local-rag");
  const cards = BASE_ROSTER.map((r) => view.agents[r.agent] ?? placeholder(r.agent, r.role, tag(r.modelKey)));
  const runners = Object.keys(view.agents)
    .filter((a) => a.startsWith("browser-runner-"))
    .sort();
  const runnerCards = runners.length
    ? runners.map((a) => view.agents[a])
    : [placeholder("browser-runner-1", "Browser Runner", tag("browser_model"))];
  const dbVerifiers = Object.keys(view.agents)
    .filter((a) => a.startsWith("db-verifier-") || a.startsWith("api-verifier-"))
    .sort()
    .map((a) => view.agents[a]);
  const signoff =
    view.agents[SIGNOFF_AGENT] ?? placeholder(SIGNOFF_AGENT, "Sign-Off Author", tag("signoff_model"));
  return [...cards, ...runnerCards, ...dbVerifiers, signoff];
}
