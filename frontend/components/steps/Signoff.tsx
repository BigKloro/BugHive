"use client";

import { useState } from "react";
import type { Run } from "@/types/api";
import { BarNote, Icon, PageFrame, RtmBadge, SeverityBadge, VERDICT } from "@/components/ui";

interface Props {
  run: Run;
  busy: boolean;
  error: string | null;
  onDismissError: () => void;
  onGenerate: () => void;
  /** Jump to the Execute evidence for a test case id. */
  evidenceHref: (testId: string) => string | null;
}

export default function Signoff({ run, busy, error, onDismissError, onGenerate, evidenceHref }: Props) {
  const r = run.signoff;
  const [note, setNote] = useState<string | null>(null);

  const flash = (msg: string) => {
    setNote(msg);
    setTimeout(() => setNote(null), 2500);
  };
  const copy = async () => {
    if (!r) return;
    try {
      await navigator.clipboard.writeText(r.markdown_report);
      flash("Copied!");
    } catch {
      flash("Copy was blocked by the browser. Use Download instead.");
    }
  };
  const download = () => {
    if (!r) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([r.markdown_report], { type: "text/markdown" }));
    a.download = `${run.title.replace(/[^\w.-]+/g, "-")}-signoff.md`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const v = r ? VERDICT[r.verdict] : null;

  return (
    <PageFrame
      label="Step 5 of 5"
      title="Sign-off"
      lede="The verdict and traceability are computed from execution records. Only the summary text is written by the model."
      error={error}
      onDismissError={onDismissError}
      bar={
        r ? (
          <>
            <BarNote>
              {note ? (
                <span className={note === "Copied!" ? "saved" : "text-warn"}>
                  {note === "Copied!" && <Icon name="check" />} {note}
                </span>
              ) : (
                "Paste-ready for Slack, Jira or Confluence."
              )}
            </BarNote>
            <button type="button" className="ghost" disabled={busy} onClick={onGenerate}>
              {busy ? "Regenerating…" : "Regenerate"}
            </button>
            <button type="button" className="ghost" onClick={download}>
              Download .md
            </button>
            <button type="button" className="primary" onClick={() => void copy()}>
              Copy Markdown
            </button>
          </>
        ) : (
          <>
            <BarNote>{busy ? "Computing verdict and writing the summary…" : `${run.executions.length} execution records ready.`}</BarNote>
            <button type="button" className="primary" disabled={busy} onClick={onGenerate}>
              {busy ? "Generating…" : "Generate sign-off"}
            </button>
          </>
        )
      }
    >
      {!r || !v ? (
        <div className="empty">
          <Icon name="clock" />
          <span>No sign-off yet. Generate it to get the verdict, defect log and traceability matrix.</span>
        </div>
      ) : (
        <>
          <div className={`verdict ${r.verdict}`} role="status">
            <Icon name={v.icon} size={34} />
            <div>
              <b>{v.label}</b>
              <span className="why">{r.verdict_reason}</span>
            </div>
          </div>
          <div className="stats">
            <div>
              <strong>{r.counts.executed}</strong>Executed
            </div>
            <div>
              <strong>{r.counts.passed}</strong>Passed
            </div>
            <div>
              <strong>{r.counts.failed}</strong>Failed
            </div>
            <div>
              <strong>{r.counts.blocked}</strong>Blocked
            </div>
            <div>
              <strong>{Math.round(r.counts.pass_rate)}%</strong>Pass rate
            </div>
          </div>

          <h2 className="h2">Summary</h2>
          <ul className="m-0 list-disc pl-5">
            {r.executive_summary.map((s, i) => (
              <li key={i} className="my-1.5">
                {s}
              </li>
            ))}
          </ul>
          {r.release_recommendation_note && <p className="hint mt-3">{r.release_recommendation_note}</p>}

          <h2 className="h2">Defect log</h2>
          {r.defects.length === 0 && r.coverage_gaps.length === 0 ? (
            <p className="hint">No defects and no coverage gaps.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Severity</th>
                    <th>Test</th>
                    <th>What happened</th>
                    <th>
                      <span className="sr">Evidence</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    ...r.defects.map((d) => ({ id: d.test_id, title: d.title, severity: d.severity, kind: "Failed", reason: d.evidence_summary })),
                    ...r.coverage_gaps.map((g) => ({ id: g.test_id, title: g.title, severity: g.severity, kind: "Gap", reason: g.reason })),
                  ].map((row, i) => {
                    const href = evidenceHref(row.id);
                    return (
                      <tr key={i}>
                        <td>
                          <SeverityBadge severity={row.severity} />
                        </td>
                        <td>
                          <span className="mono">{row.id}</span>
                          <br />
                          {row.title}
                        </td>
                        <td>
                          <span className={`pill ${row.kind === "Failed" ? "bad" : "warn"}`}>
                            <Icon name={row.kind === "Failed" ? "stop" : "warn"} size={14} />
                            {row.kind === "Failed" ? "Failed" : "Coverage gap"}
                          </span>
                          <div className="mt-1 text-[13.5px] text-mute">{row.reason}</div>
                        </td>
                        <td>
                          {href && (
                            <a className="ghost sm" href={href}>
                              View evidence
                            </a>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          <h2 className="h2">Traceability</h2>
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Requirement</th>
                  <th>Tests</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {r.rtm.map((row) => (
                  <tr key={row.req_id}>
                    <td>
                      <span className="mono">{row.req_id}</span>
                      <br />
                      {row.title}
                    </td>
                    <td className="mono">{row.test_ids.join(", ") || "—"}</td>
                    <td>
                      <RtmBadge status={row.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="hint mt-6">
            Generated {new Date(r.generated_at).toLocaleString()} · {r.llm_used ? "summary written by the model" : "deterministic fallback summary"}
          </p>
        </>
      )}
    </PageFrame>
  );
}
