"use client";

import { useState } from "react";
import type { BrowserCompletedData, ExecuteRequest, Preset, ProviderId, Severity, TestCase, TestCaseInput } from "@/types/api";
import { OutcomeBadge, SeverityBadge } from "@/components/ui";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];

type Draft = TestCaseInput & { key: string };

let manualSeq = 0;

function toDraft(tc: TestCase): Draft {
  return { ...tc, key: tc.id };
}

function blankCase(): Draft {
  manualSeq += 1;
  return {
    key: `new-${manualSeq}`,
    dimension: "manual",
    title: "",
    severity: "medium",
    persona: "standard_user",
    preconditions: "",
    navigation_goal: "",
    expected_observable_assertion: "",
    source_req_ids: [],
    approved: true,
    review_note: "",
  };
}

function validate(cases: Draft[]): string | null {
  for (const c of cases) {
    const name = c.test_id ?? "new case";
    if (!c.title.trim()) return `${name}: title is required.`;
    if (c.navigation_goal.trim().length < 5) return `${name}: navigation goal needs at least 5 characters.`;
    if (c.expected_observable_assertion.trim().length < 5) return `${name}: expected assertion needs at least 5 characters.`;
  }
  return null;
}

interface Props {
  testCases: TestCase[];
  results: Record<string, BrowserCompletedData>;
  preset: Preset;
  provider: ProviderId;
  busy: boolean;
  onSave: (cases: TestCaseInput[]) => Promise<TestCase[] | null>;
  onExecute: (req: ExecuteRequest) => Promise<void>;
}

export default function TestCaseEditor({ testCases, results, preset, provider, busy, onSave, onExecute }: Props) {
  const singleRunner = provider === "agy"; // backend enforces the same cap
  const [drafts, setDrafts] = useState<Draft[]>(() => testCases.map(toDraft));
  const [dirty, setDirty] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setConcurrency] = useState<1 | 2 | 3>(2);
  const concurrency = singleRunner ? 1 : picked;
  const [headless, setHeadless] = useState(true);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  const approvedCount = drafts.filter((d) => d.approved).length;

  const update = (key: string, patch: Partial<Draft>) => {
    setDrafts((prev) => prev.map((d) => (d.key === key ? { ...d, ...patch } : d)));
    setDirty(true);
  };

  const remove = (key: string) => {
    setDrafts((prev) => prev.filter((d) => d.key !== key));
    setDirty(true);
  };

  const add = () => {
    const c = blankCase();
    setDrafts((prev) => [...prev, c]);
    setOpen(c.key);
    setDirty(true);
  };

  const save = async (): Promise<TestCase[] | null> => {
    const problem = validate(drafts);
    if (problem) {
      setError(problem);
      return null;
    }
    setError(null);
    const payload: TestCaseInput[] = drafts.map((d) => {
      const tc: TestCaseInput & { key?: string } = { ...d, source_req_ids: d.source_req_ids.map((s) => s.trim()).filter(Boolean) };
      delete tc.key;
      return tc;
    });
    const saved = await onSave(payload);
    if (saved) {
      setDrafts(saved.map(toDraft));
      setDirty(false);
    }
    return saved;
  };

  const run = async () => {
    let cases: TestCase[] | null = drafts.every((d) => d.id) ? (drafts as TestCase[]) : null;
    if (dirty || !cases) cases = await save();
    if (!cases) return;
    const ids = cases.filter((c) => c.approved).map((c) => c.id);
    if (ids.length === 0) {
      setError("Approve at least one test case to run.");
      return;
    }
    const req: ExecuteRequest = { test_case_ids: ids, concurrency, headless };
    if (username.trim()) req.login_username = username.trim();
    if (password) req.login_password = password;
    try {
      await onExecute(req);
    } finally {
      setPassword("");
    }
  };

  return (
    <section className="card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-300">Test Case Review</h2>
          <p className="text-xs text-zinc-500">
            {drafts.length} case(s) · {approvedCount} approved{dirty && <span className="text-amber-300"> · unsaved changes</span>}
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" className="btn-ghost" onClick={add} disabled={busy}>
            + Add manual case
          </button>
          <button type="button" className="btn-ghost" onClick={() => void save()} disabled={busy || !dirty}>
            Save
          </button>
        </div>
      </div>

      {error && <div className="err">{error}</div>}

      <div className="space-y-2">
        {drafts.length === 0 && <div className="text-xs text-zinc-600">No test cases. Generate a suite or add one manually.</div>}
        {drafts.map((d) => {
          const result = d.id ? results[d.id] : undefined;
          const expanded = open === d.key;
          return (
            <div key={d.key} className={`rounded-md border ${d.approved ? "border-zinc-700" : "border-zinc-800 opacity-60"} bg-zinc-950/60`}>
              <div className="flex flex-wrap items-center gap-3 p-3">
                <input
                  type="checkbox"
                  checked={d.approved}
                  onChange={(e) => update(d.key, { approved: e.target.checked })}
                  disabled={busy}
                  aria-label={`Approve ${d.test_id ?? "new case"}`}
                  className="h-4 w-4 accent-emerald-500"
                />
                <span className="w-24 font-mono text-xs text-zinc-400">{d.test_id ?? "(new)"}</span>
                <span className="text-[11px] text-zinc-500">{d.dimension.replace("_", " ")}</span>
                <SeverityBadge severity={d.severity} />
                <input
                  className="input min-w-48 flex-1 py-1"
                  value={d.title}
                  placeholder="Test case title"
                  onChange={(e) => update(d.key, { title: e.target.value })}
                  disabled={busy}
                />
                {result && <OutcomeBadge outcome={result.outcome} />}
                <button type="button" className="text-xs text-zinc-400 hover:text-zinc-100" onClick={() => setOpen(expanded ? null : d.key)}>
                  {expanded ? "Collapse" : "Edit"}
                </button>
                <button type="button" className="btn-danger" onClick={() => remove(d.key)} disabled={busy}>
                  Delete
                </button>
              </div>
              {result && !expanded && <div className="px-3 pb-3 text-xs text-zinc-500">{result.evidence_summary}</div>}
              {expanded && (
                <div className="grid gap-3 border-t border-zinc-800 p-3 md:grid-cols-2">
                  <label className="block">
                    <span className="label">Severity</span>
                    <select
                      className="input"
                      value={d.severity}
                      onChange={(e) => update(d.key, { severity: e.target.value as Severity })}
                      disabled={busy}
                    >
                      {SEVERITIES.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="block">
                    <span className="label">Persona</span>
                    <input className="input" value={d.persona} onChange={(e) => update(d.key, { persona: e.target.value })} disabled={busy} />
                  </label>
                  <label className="block md:col-span-2">
                    <span className="label">Preconditions</span>
                    <input
                      className="input"
                      value={d.preconditions}
                      onChange={(e) => update(d.key, { preconditions: e.target.value })}
                      disabled={busy}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Navigation goal</span>
                    <textarea
                      className="input h-24"
                      value={d.navigation_goal}
                      onChange={(e) => update(d.key, { navigation_goal: e.target.value })}
                      disabled={busy}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Expected observable assertion</span>
                    <textarea
                      className="input h-24"
                      value={d.expected_observable_assertion}
                      onChange={(e) => update(d.key, { expected_observable_assertion: e.target.value })}
                      disabled={busy}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Source requirement IDs (comma separated)</span>
                    <input
                      className="input font-mono"
                      value={d.source_req_ids.join(", ")}
                      onChange={(e) => update(d.key, { source_req_ids: e.target.value.split(",") })}
                      disabled={busy}
                    />
                  </label>
                  {d.review_note && (
                    <div>
                      <span className="label">Reviewer note</span>
                      <p className="text-xs text-zinc-400">{d.review_note}</p>
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap items-end gap-4 border-t border-zinc-800 pt-4">
        <div>
          <span className="label">Parallel runners</span>
          <div className="flex overflow-hidden rounded-md border border-zinc-700">
            {([1, 2, 3] as const).map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => setConcurrency(n)}
                disabled={singleRunner && n > 1}
                title={singleRunner && n > 1 ? "agy runs are limited to 1 browser runner" : undefined}
                className={`px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40 ${concurrency === n ? "bg-zinc-100 text-zinc-900" : "text-zinc-300 hover:bg-zinc-800"}`}
              >
                ×{n}
              </button>
            ))}
          </div>
        </div>
        <label className="flex items-center gap-2 pb-2 text-sm text-zinc-300">
          <input type="checkbox" checked={headless} onChange={(e) => setHeadless(e.target.checked)} className="accent-zinc-200" />
          Headless
        </label>
        {preset === "custom" && (
          <>
            <label className="block">
              <span className="label">Login username (optional)</span>
              <input className="input w-44" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" />
            </label>
            <label className="block">
              <span className="label">Login password (transient)</span>
              <input
                className="input w-44"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="new-password"
              />
            </label>
          </>
        )}
        <button type="button" className="btn ml-auto" onClick={() => void run()} disabled={busy || approvedCount === 0}>
          Run approved tests ({approvedCount}) ×{concurrency} parallel
        </button>
      </div>
      {preset === "custom" && (
        <p className="text-[11px] text-zinc-600">
          Credentials are sent only with this execute request, masked as [REDACTED] in prompts and never stored.
        </p>
      )}
    </section>
  );
}
