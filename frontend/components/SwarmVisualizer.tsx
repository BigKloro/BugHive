"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { ModelPairing } from "@/types/api";
import { rosterCards, type SwarmView } from "@/lib/swarm";
import { OutcomeBadge, Screenshot } from "@/components/ui";
import Hive from "@/components/Hive";

const KIND_STYLE: Record<string, string> = {
  handoff: "text-sky-300",
  result: "text-emerald-300",
  review: "text-violet-300",
  warning: "text-amber-300",
};

function ActivityBoard({ view }: { view: SwarmView }) {
  const boxRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = boxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [view.messages.length]);
  return (
    <div ref={boxRef} className="h-72 overflow-y-auto rounded-md border border-zinc-800 bg-zinc-950/60 p-3 font-mono text-xs">
      {view.messages.length === 0 && <div className="text-zinc-600">No activity yet.</div>}
      {view.messages.map((m, i) => (
        <div key={i} className="py-1">
          <span className="text-zinc-600">{new Date(m.timestamp).toLocaleTimeString()} </span>
          <span className="text-zinc-200">{m.sender}</span>
          <span className="text-zinc-600"> → {m.recipient} </span>
          <span className={KIND_STYLE[m.kind] ?? "text-zinc-400"}>[{m.kind}]</span>
          <div className="pl-4 text-zinc-400">{m.text}</div>
        </div>
      ))}
    </div>
  );
}

function Filmstrip({ view }: { view: SwarmView }) {
  const [picked, setPicked] = useState<number | null>(null);
  const steps = view.steps;
  const index = picked !== null && picked < steps.length ? picked : steps.length - 1;
  const selected = index >= 0 ? steps[index] : null;
  const result = selected ? view.results[selected.test_case_id] : undefined;

  if (!selected) return <div className="text-xs text-zinc-600">No browser steps yet.</div>;

  return (
    <div className="space-y-3">
      <div className="flex gap-2 overflow-x-auto pb-2">
        {steps.map((s, i) => (
          <button
            key={`${s.test_case_id}-${s.step}-${i}`}
            type="button"
            onClick={() => setPicked(i)}
            className={`w-32 shrink-0 rounded border p-1 text-left text-[10px] ${i === index ? "border-sky-500" : "border-zinc-800 hover:border-zinc-600"}`}
          >
            {s.screenshot_path ? (
              <Screenshot path={s.screenshot_path} alt={`${s.test_id} step ${s.step}`} className="h-16 w-full rounded object-cover object-top" />
            ) : (
              <div className="flex h-16 items-center justify-center rounded bg-zinc-900 text-zinc-600">no image</div>
            )}
            <div className="mt-1 truncate text-zinc-300">
              {s.test_id} · #{s.step} {s.action}
            </div>
            <div className="truncate text-zinc-600">{s.worker_name}</div>
          </button>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div>
          {selected.screenshot_path ? (
            <Screenshot path={selected.screenshot_path} alt={`${selected.test_id} step ${selected.step} annotated screenshot`} />
          ) : (
            <div className="flex h-48 items-center justify-center rounded border border-zinc-800 text-xs text-zinc-600">
              No screenshot for this step
            </div>
          )}
        </div>
        <dl className="space-y-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm text-zinc-100">
              {selected.test_id} · step {selected.step}
            </span>
            <OutcomeBadge outcome={selected.outcome} />
            <span className="text-zinc-500">{selected.worker_name}</span>
          </div>
          <div>
            <dt className="label">Action</dt>
            <dd className="font-mono text-zinc-200">
              {selected.action}
              {selected.target ? ` → ${selected.target}` : ""}
            </dd>
          </div>
          <div>
            <dt className="label">URL</dt>
            <dd className="break-all text-zinc-400">{selected.url}</dd>
          </div>
          <div>
            <dt className="label">Thought</dt>
            <dd className="whitespace-pre-wrap text-zinc-300">{selected.thought}</dd>
          </div>
          {selected.warning && (
            <div>
              <dt className="label">Guardrail warning</dt>
              <dd className="text-amber-300">{selected.warning}</dd>
            </div>
          )}
          {result && (
            <div>
              <dt className="label">Test result</dt>
              <dd className="space-y-1 text-zinc-300">
                <div className="flex items-center gap-2">
                  <OutcomeBadge outcome={result.outcome} />
                  {result.failure_reason && <span className="text-zinc-500">{result.failure_reason}</span>}
                </div>
                <div>{result.evidence_summary}</div>
              </dd>
            </div>
          )}
          {result && result.console_errors.length > 0 && (
            <div>
              <dt className="label">Console errors</dt>
              <dd>
                <ul className="space-y-1 font-mono text-[11px] text-red-300">
                  {result.console_errors.map((e, i) => (
                    <li key={i} className="break-all">
                      {e}
                    </li>
                  ))}
                </ul>
              </dd>
            </div>
          )}
        </dl>
      </div>
    </div>
  );
}

export default function SwarmVisualizer({ view, pairing, runTitle }: { view: SwarmView; pairing: ModelPairing; runTitle?: string }) {
  const cards = useMemo(() => rosterCards(view, pairing), [view, pairing]);
  const anyLive = cards.some((c) => c.status === "working" || c.status === "revising");

  return (
    <section className="card space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-300">Swarm Visualizer</h2>
        {anyLive && <span className="animate-pulse text-xs text-sky-300">live</span>}
      </div>
      <Hive roster={cards} timeline={view.timeline} runTitle={runTitle} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div>
          <div className="label">Shared activity board</div>
          <ActivityBoard view={view} />
        </div>
        <div>
          <div className="label">Live browser filmstrip</div>
          <Filmstrip view={view} />
        </div>
      </div>
    </section>
  );
}
