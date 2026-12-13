"use client";

import { useId } from "react";
import type { ModelPairing, ProviderCatalog, ProviderId, RoleModelKey } from "@/types/api";
import { Icon, Segmented } from "@/components/ui";

const ROLES: { key: RoleModelKey; label: string; hint: string }[] = [
  { key: "worker_model", label: "Test writers", hint: "Draft the test cases." },
  { key: "reviewer_model", label: "QA reviewer", hint: "Checks and sends cases back." },
  { key: "browser_model", label: "Browser agent", hint: "Drives the browser, up to 15 calls per test." },
  { key: "signoff_model", label: "Sign-off author", hint: "Writes the summary text only." },
];

// Effort lives in the model id: Claude Code `claude-sonnet-5-5:high` (-> --effort), agy `gemini-4-neon-high`.
const EFFORTS = ["low", "medium", "high", "xhigh", "max"] as const;
type Effort = (typeof EFFORTS)[number];
const EFFORT_LABEL: Record<Effort | "recommended", string> = { recommended: "Recommended", low: "Low", medium: "Medium", high: "High", xhigh: "XHigh", max: "Max" };

function splitEffort(provider: ProviderId, id: string): [string, Effort | null] {
  const m = provider === "claude_code" ? /^([^:]+):(\w+)$/.exec(id) : /^(.*)-(low|medium|high|xhigh|max)$/.exec(id);
  return m && (EFFORTS as readonly string[]).includes(m[2]) ? [m[1], m[2] as Effort] : [id, null];
}

/** Same model at another effort, or the current id when that model has no such level (Haiku, Orchestrator, Carbon xhigh). */
function withEffort(provider: ProviderId, id: string, effort: Effort, known: Set<string>): string {
  const [base] = splitEffort(provider, id);
  const next = provider === "claude_code" ? `${base}:${effort}` : `${base}-${effort}`;
  return known.has(next) ? next : id;
}

interface Props {
  catalog: ProviderCatalog;
  value: ModelPairing;
  onChange: (next: ModelPairing) => void;
  disabled?: boolean;
}

export default function ModelPairingPicker({ catalog, value, onChange, disabled }: Props) {
  const id = useId();
  const provider = catalog.providers.find((p) => p.id === value.provider);

  const switchProvider = (pid: ProviderId) => {
    const next = catalog.providers.find((p) => p.id === pid);
    if (next && pid !== value.provider) onChange({ provider: pid, ...next.default_models });
  };

  const knownIds = new Set((provider?.models ?? []).map((m) => m.id));
  const offered = EFFORTS.filter((e) => [...knownIds].some((mid) => splitEffort(value.provider, mid)[1] === e));
  // Recommended = the provider's suggested per-role mix (backend default_models).
  const effortOptions: (Effort | "recommended")[] = ["recommended", ...offered];
  const recommended = provider ? ROLES.every((r) => value[r.key] === provider.default_models[r.key]) : false;
  const roleEfforts = new Set(ROLES.map((r) => splitEffort(value.provider, value[r.key])[1]));
  const only = roleEfforts.size === 1 ? [...roleEfforts][0] : null;
  const currentEffort = recommended ? "recommended" : (only ?? "mixed");
  const setEffort = (e: Effort | "recommended") => {
    if (e === "recommended") {
      if (provider) onChange({ provider: value.provider, ...provider.default_models });
      return;
    }
    const next = { ...value };
    for (const r of ROLES) next[r.key] = withEffort(value.provider, value[r.key], e, knownIds);
    onChange(next);
  };

  return (
    <div className="rows">
      <div className="row">
        <div>
          <span className="t">Provider</span>
          <span className="d">
            {provider?.available ? "Local CLI found and ready." : "Not found on PATH. Install it and log in first."}
          </span>
        </div>
        <Segmented
          label="Provider"
          options={catalog.providers.map((p) => [p.id, p.label] as const)}
          value={value.provider}
          onChange={switchProvider}
          disabled={disabled ? catalog.providers.map((p) => p.id) : []}
        />
      </div>
      {value.provider === "agy" && (
        <div className="row stack">
          <div className="banner warn m-0">
            <Icon name="warn" />
            <span>
              Google may suspend Antigravity access for heavy automated use. Runs on agy use one browser runner at a time. Prefer Claude Code for
              the browser agent and keep runs small.
            </span>
          </div>
        </div>
      )}
      {effortOptions.length > 1 && (
        <div className="row">
          <div>
            <span className="t">Effort</span>
            <span className="d">
              {currentEffort === "mixed" ? "Roles use different levels. Pick one to set all four." : "Sets all four roles. Change a role below to override it."}{" "}
              Models without that level keep theirs.
            </span>
          </div>
          <Segmented
            label="Effort"
            options={effortOptions.map((e) => [e, EFFORT_LABEL[e]] as const)}
            value={currentEffort === "mixed" ? null : currentEffort}
            onChange={setEffort}
            disabled={disabled ? effortOptions : []}
          />
        </div>
      )}
      {ROLES.map((r) => {
        const options = provider?.models ?? [];
        const known = options.some((m) => m.id === value[r.key]);
        return (
          <div className="row" key={r.key}>
            <div>
              <label className="t" htmlFor={`${id}-${r.key}`}>
                {r.label}
              </label>
              <span className="d">{r.hint}</span>
            </div>
            <select
              id={`${id}-${r.key}`}
              className="pick"
              value={value[r.key]}
              disabled={disabled}
              onChange={(e) => onChange({ ...value, [r.key]: e.target.value })}
            >
              {!known && <option value={value[r.key]}>{value[r.key]}</option>}
              {options.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>
        );
      })}
    </div>
  );
}
