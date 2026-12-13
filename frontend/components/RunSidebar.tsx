"use client";

import type { RunSummary } from "@/types/api";
import { RunStatusPill, VerdictPill } from "@/components/ui";

interface Props {
  runs: RunSummary[];
  selectedId: string | null;
  disabled: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
}

export default function RunSidebar({ runs, selectedId, disabled, onSelect, onNew }: Props) {
  return (
    <aside className="flex w-full flex-col gap-3 lg:w-72 lg:shrink-0">
      <button type="button" className="btn w-full" onClick={onNew} disabled={disabled}>
        + New SIT run
      </button>
      <div className="label mt-2">Run history</div>
      {runs.length === 0 && <p className="text-xs text-zinc-600">No saved runs yet.</p>}
      <ul className="space-y-1">
        {runs.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onSelect(r.id)}
              className={`w-full rounded-md border p-2 text-left text-xs disabled:cursor-not-allowed ${
                r.id === selectedId ? "border-zinc-400 bg-zinc-800" : "border-zinc-800 hover:border-zinc-600"
              }`}
            >
              <div className="truncate text-sm text-zinc-100">{r.title}</div>
              <div className="truncate text-zinc-500">{r.target_url}</div>
              <div className="mt-1 flex flex-wrap items-center gap-1">
                <RunStatusPill status={r.status} />
                {r.verdict && <VerdictPill verdict={r.verdict} />}
              </div>
              <div className="mt-1 tabular-nums text-zinc-500">
                {r.test_case_count} cases · {r.passed_count} pass · {r.failed_count} fail · {r.blocked_count} blocked
              </div>
              <div className="text-zinc-600">{new Date(r.updated_at).toLocaleString()}</div>
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}
