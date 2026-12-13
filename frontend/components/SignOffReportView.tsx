"use client";

import { useState } from "react";
import type { SignOffReport } from "@/types/api";
import { RtmBadge, Screenshot, SeverityBadge, VERDICT_STYLE } from "@/components/ui";

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-md border border-zinc-800 bg-zinc-950/60 p-3">
      <div className="text-[11px] uppercase tracking-wide text-zinc-500">{label}</div>
      <div className="text-xl font-semibold tabular-nums">{value}</div>
    </div>
  );
}

export default function SignOffReportView({ report, runTitle }: { report: SignOffReport; runTitle: string }) {
  const [copied, setCopied] = useState(false);
  const v = VERDICT_STYLE[report.verdict];
  const c = report.counts;

  const copy = async () => {
    await navigator.clipboard.writeText(report.markdown_report);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const download = () => {
    const blob = new Blob([report.markdown_report], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `sit-signoff-${runTitle.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "run"}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="card space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-300">SIT Sign-Off Report</h2>
        <div className="flex gap-2">
          <button type="button" className="btn-ghost" onClick={() => void copy()}>
            {copied ? "Copied" : "Copy Markdown"}
          </button>
          <button type="button" className="btn-ghost" onClick={download}>
            Download .md
          </button>
        </div>
      </div>

      <div className={`rounded-lg border p-4 ${v.box}`}>
        <div className="text-3xl font-bold tracking-tight">{v.label}</div>
        <p className="mt-1 text-sm opacity-90">{report.verdict_reason}</p>
        <p className="mt-2 text-[11px] opacity-70">
          Verdict, counts, RTM and defects are computed deterministically from execution records.{" "}
          {report.llm_used ? "Narrative written by the sign-off LLM from those facts." : "Narrative is the deterministic fallback (LLM unavailable)."}{" "}
          Generated {new Date(report.generated_at).toLocaleString()}.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
        <Stat label="Total" value={c.total_cases} />
        <Stat label="Approved" value={c.approved_cases} />
        <Stat label="Executed" value={c.executed} />
        <Stat label="Passed" value={c.passed} />
        <Stat label="Failed" value={c.failed} />
        <Stat label="Blocked" value={c.blocked} />
        <Stat label="Skipped" value={c.skipped} />
        <Stat label="Pass rate" value={`${c.pass_rate.toFixed(1)}%`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <div className="label">Executive summary</div>
          <ul className="list-disc space-y-1 pl-5 text-sm text-zinc-300">
            {report.executive_summary.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </div>
        <div>
          <div className="label">Release recommendation</div>
          <p className="text-sm text-zinc-300">{report.release_recommendation_note}</p>
        </div>
      </div>

      <div>
        <div className="label">Requirement traceability matrix</div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr>
                <th className="th">Requirement</th>
                <th className="th">Title</th>
                <th className="th">Tests</th>
                <th className="th">Status</th>
              </tr>
            </thead>
            <tbody>
              {report.rtm.length === 0 && (
                <tr>
                  <td className="td text-zinc-600" colSpan={4}>
                    No requirements recorded for this run.
                  </td>
                </tr>
              )}
              {report.rtm.map((r) => (
                <tr key={r.req_id}>
                  <td className="td font-mono text-xs">{r.req_id}</td>
                  <td className="td text-zinc-300">{r.title}</td>
                  <td className="td font-mono text-xs text-zinc-400">{r.test_ids.join(", ") || "—"}</td>
                  <td className="td">
                    <RtmBadge status={r.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <div className="label">Defect log ({report.defects.length})</div>
        {report.defects.length === 0 && <p className="text-xs text-zinc-600">No defects detected.</p>}
        <div className="space-y-3">
          {report.defects.map((d) => (
            <div key={d.test_id} className="grid gap-4 rounded-md border border-red-900/60 bg-zinc-950/60 p-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
              <div className="space-y-2 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-zinc-100">{d.test_id}</span>
                  <SeverityBadge severity={d.severity} />
                  <span className="text-xs text-zinc-500">{d.persona}</span>
                </div>
                <div className="font-medium text-zinc-200">{d.title}</div>
                <p className="text-zinc-400">{d.evidence_summary}</p>
                <div>
                  <div className="label">Repro steps</div>
                  <ol className="list-decimal space-y-0.5 pl-5 text-xs text-zinc-300">
                    {d.repro_steps.map((s, i) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ol>
                </div>
                {d.console_errors.length > 0 && (
                  <div>
                    <div className="label">Console errors</div>
                    <ul className="space-y-0.5 font-mono text-[11px] text-red-300">
                      {d.console_errors.map((e, i) => (
                        <li key={i} className="break-all">
                          {e}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
              <div>
                {d.screenshot_path ? (
                  <Screenshot path={d.screenshot_path} alt={`${d.test_id} failure screenshot`} />
                ) : (
                  <div className="flex h-32 items-center justify-center rounded border border-zinc-800 text-xs text-zinc-600">
                    No screenshot captured
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div>
        <div className="label">Coverage gaps &amp; risks ({report.coverage_gaps.length})</div>
        {report.coverage_gaps.length === 0 ? (
          <p className="text-xs text-zinc-600">No coverage gaps: every approved test executed and every requirement covered.</p>
        ) : (
          <table className="w-full text-sm">
            <tbody>
              {report.coverage_gaps.map((g) => (
                <tr key={g.test_id}>
                  <td className="td font-mono text-xs">{g.test_id}</td>
                  <td className="td text-zinc-300">{g.title}</td>
                  <td className="td">
                    <SeverityBadge severity={g.severity} />
                  </td>
                  <td className="td text-xs text-zinc-400">{g.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
