"use client";

import type { ModelPairing, ProviderCatalog, ProviderId, RoleModelKey } from "@/types/api";

const ROLES: { key: RoleModelKey; label: string }[] = [
  { key: "worker_model", label: "Test writers" },
  { key: "reviewer_model", label: "QA reviewer" },
  { key: "browser_model", label: "Browser agent" },
  { key: "signoff_model", label: "Sign-off author" },
];

interface Props {
  catalog: ProviderCatalog;
  value: ModelPairing;
  onChange: (next: ModelPairing) => void;
  disabled?: boolean;
}

export default function ModelPairingPicker({ catalog, value, onChange, disabled }: Props) {
  const provider = catalog.providers.find((p) => p.id === value.provider);

  const switchProvider = (id: ProviderId) => {
    const next = catalog.providers.find((p) => p.id === id);
    if (next) onChange({ provider: id, ...next.default_models });
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {catalog.providers.map((p) => (
          <button
            key={p.id}
            type="button"
            disabled={disabled}
            onClick={() => switchProvider(p.id)}
            className={`rounded-md border px-3 py-2 text-left text-xs ${value.provider === p.id ? "border-zinc-300 bg-zinc-800" : "border-zinc-700 hover:border-zinc-500"}`}
          >
            <div className="font-medium text-zinc-100">{p.label}</div>
            <div className={p.available ? "text-emerald-400" : "text-amber-400"}>{p.available ? "installed" : "not found on PATH"}</div>
          </button>
        ))}
      </div>
      {value.provider === "agy" && (
        <p className="rounded-md border border-amber-900 bg-amber-950/40 px-3 py-2 text-xs text-amber-200">
          Heads up: Google may suspend Antigravity access for heavy automated use. Browser tests make up to 15 calls each,
          so runs on agy are limited to 1 browser runner at a time. Prefer Claude Code for the browser agent, keep runs
          small, and check Google&apos;s current Antigravity terms.
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {ROLES.map((r) => {
          const options = provider?.models ?? [];
          const known = options.some((m) => m.id === value[r.key]);
          return (
            <label key={r.key} className="block">
              <span className="label">{r.label}</span>
              <select
                className="input"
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
            </label>
          );
        })}
      </div>
    </div>
  );
}
