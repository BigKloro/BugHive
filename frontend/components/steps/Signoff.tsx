"use client";

import { useEffect, useRef, useState } from "react";
import type { ExportMeta, GoogleSheetsStatus, Run, TokenUsage, UsagePhase } from "@/types/api";
import { api, downloadBlob } from "@/lib/api";
import {
  BarNote,
  errorMessage,
  fmtTokens,
  Icon,
  PageFrame,
  RtmBadge,
  Segmented,
  SeverityBadge,
  usageTokens,
  VERDICT,
} from "@/components/ui";
import { prefs } from "@/components/ui";

interface Props {
  run: Run;
  googleSheets: GoogleSheetsStatus | null;
  busy: boolean;
  error: string | null;
  onDismissError: () => void;
  onGenerate: () => void;
  /** Jump to the Execute evidence for a test case id. */
  evidenceHref: (testId: string) => string | null;
}

const PHASE_LABEL: Record<UsagePhase, string> = {
  generate: "Test generation",
  flow_analysis: "Flow analysis",
  execute: "Execution",
  signoff: "Sign-off summary",
};

function fmtCost(usd: number): string {
  return usd > 0 ? "$" + usd.toFixed(2) : "—";
}

/** Per-run LLM spend: one row per phase plus the five costliest tests (aggregates only, any scope size). */
function ModelUsage({ run }: { run: Run }) {
  const phases = (Object.keys(PHASE_LABEL) as UsagePhase[])
    .map((p) => [p, run.token_usage?.[p]] as const)
    .filter((row): row is readonly [UsagePhase, TokenUsage] => (row[1]?.calls ?? 0) > 0);
  if (phases.length === 0) return null;
  const total = phases.reduce(
    (acc, [, u]) => ({
      calls: acc.calls + u.calls,
      tokens: acc.tokens + usageTokens(u),
      output: acc.output + u.output_tokens,
      cost: acc.cost + u.cost_usd,
    }),
    { calls: 0, tokens: 0, output: 0, cost: 0 },
  );
  const titles = new Map(run.test_cases.map((t) => [t.id, t.title]));
  const costliest = run.executions
    .filter((e) => usageTokens(e.token_usage) > 0)
    .sort((a, b) => usageTokens(b.token_usage) - usageTokens(a.token_usage))
    .slice(0, 5);
  return (
    <section aria-labelledby="usage-h">
      <h2 className="h2" id="usage-h">
        Model usage
      </h2>
      <p className="hint">
        Tokens include cache reads. Cost is the API-equivalent figure the CLI reports; on a subscription it counts
        against plan limits instead. Reruns add to the totals.
      </p>
      <div className="relative overflow-x-auto">
        <table className="tbl">
          <thead>
            <tr>
              <th>Phase</th>
              <th>Calls</th>
              <th>Tokens</th>
              <th>Output</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {phases.map(([p, u]) => (
              <tr key={p}>
                <td>{PHASE_LABEL[p]}</td>
                <td className="mono">{u.calls}</td>
                <td className="mono">{fmtTokens(usageTokens(u))}</td>
                <td className="mono">{fmtTokens(u.output_tokens)}</td>
                <td className="mono">{fmtCost(u.cost_usd)}</td>
              </tr>
            ))}
            <tr>
              <th scope="row">Total</th>
              <td className="mono">{total.calls}</td>
              <td className="mono">{fmtTokens(total.tokens)}</td>
              <td className="mono">{fmtTokens(total.output)}</td>
              <td className="mono">{fmtCost(total.cost)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {costliest.length > 0 && (
        <>
          <h3 className="mt-4 font-medium">Costliest tests</h3>
          <div className="relative overflow-x-auto">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Test</th>
                  <th>Calls</th>
                  <th>Tokens</th>
                  <th>Steps</th>
                </tr>
              </thead>
              <tbody>
                {costliest.map((e) => (
                  <tr key={e.test_case_id}>
                    <td>
                      <span className="mono">{e.test_id}</span>
                      <br />
                      {titles.get(e.test_case_id) ?? ""}
                    </td>
                    <td className="mono">{e.token_usage?.calls ?? 0}</td>
                    <td className="mono">{fmtTokens(usageTokens(e.token_usage))}</td>
                    <td className="mono">{e.steps_taken}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

export default function Signoff({ run, googleSheets, busy, error, onDismissError, onGenerate, evidenceHref }: Props) {
  const r = run.signoff;
  const [note, setNote] = useState<string | null>(null);
  const [meta, setMeta] = useState<ExportMeta>(() => prefs.exportMeta(run.title));
  const [screenshotMode, setScreenshotMode] = useState<"all" | "key">("all");
  const [exporting, setExporting] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [sheetLink, setSheetLink] = useState<{ url: string; title: string } | null>(null);
  const noteTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (noteTimer.current) clearTimeout(noteTimer.current);
    },
    [],
  );

  const flash = (msg: string) => {
    setNote(msg);
    if (noteTimer.current) clearTimeout(noteTimer.current);
    noteTimer.current = setTimeout(() => setNote(null), 2500);
  };

  const updateMeta = (patch: Partial<ExportMeta>) => {
    const next = { ...meta, ...patch };
    setMeta(next);
    prefs.setExportMeta(next);
  };

  const effectiveMeta: ExportMeta = {
    project_name: meta.project_name.trim() || run.title,
    project_no: meta.project_no.trim(),
    created_by: meta.created_by.trim(),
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

  const downloadLocalMd = () => {
    if (!r) return;
    downloadBlob(
      new Blob([r.markdown_report], { type: "text/markdown" }),
      `${run.title.replace(/[^\w.-]+/g, "-")}-signoff.md`,
    );
  };

  const runExport = async (key: string, fn: () => Promise<void>) => {
    setExporting(key);
    setExportError(null);
    try {
      await fn();
    } catch (e) {
      setExportError(errorMessage(e));
    } finally {
      setExporting(null);
    }
  };

  const exportSheet = (format: "xlsx" | "csv") =>
    runExport(`sheet:${format}`, async () => {
      const { blob, filename } = await api.exportSheet(run.id, { format, ...effectiveMeta });
      downloadBlob(blob, filename);
    });

  const exportGoogleSheets = () =>
    runExport("gsheets", async () => {
      const res = await api.exportGoogleSheets(run.id, effectiveMeta);
      setSheetLink({ url: res.url, title: res.title });
      window.open(res.url, "_blank", "noopener,noreferrer");
    });

  const exportSignoff = (format: "pdf" | "docx" | "md") =>
    runExport(`signoff:${format}`, async () => {
      const { blob, filename } = await api.exportSignoffDoc(run.id, { format, ...effectiveMeta });
      downloadBlob(blob, filename);
    });

  const exportEvidence = (format: "docx" | "pdf") =>
    runExport(`evidence:${format}`, async () => {
      const { blob, filename } = await api.exportEvidenceDoc(run.id, {
        format,
        screenshot_mode: screenshotMode,
        ...effectiveMeta,
      });
      downloadBlob(blob, filename);
    });

  const v = r ? VERDICT[r.verdict] : null;
  const gsConnected = Boolean(googleSheets?.connected);

  return (
    <PageFrame
      label="Step 5 of 5"
      title="Sign-off"
      lede="The verdict and traceability are computed from execution records. Only the summary text is written by the model."
      error={error || exportError}
      onDismissError={() => {
        onDismissError();
        setExportError(null);
      }}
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
            <button type="button" className="ghost" onClick={downloadLocalMd}>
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
          {run.status !== "signed_off" && (
            <div className="banner info" role="status">
              <Icon name="sparkle" />
              <span>Pre-generated after execution — review or click Regenerate</span>
            </div>
          )}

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
            <div className="relative overflow-x-auto">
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
          <div className="relative overflow-x-auto">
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

      <ModelUsage run={run} />

      {(r || run.executions.length > 0) && (
        <section aria-labelledby="deliv-h">
          <h2 className="h2" id="deliv-h">
            Exports &amp; Deliverables
          </h2>
          <p className="hint">Export the SIT workbook, sign-off report, or screenshot evidence pack.</p>

          <details className="mb-3">
            <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
              Document metadata &amp; screenshot detail
            </summary>
            <div className="rows mt-1">
              <div className="row">
                <label className="t" htmlFor="ex-proj-name">
                  Project name
                </label>
                <input
                  id="ex-proj-name"
                  className="field sm:w-80"
                  placeholder={run.title}
                  value={meta.project_name}
                  onChange={(e) => updateMeta({ project_name: e.target.value })}
                />
              </div>
              <div className="row">
                <label className="t" htmlFor="ex-proj-no">
                  Project no
                </label>
                <input
                  id="ex-proj-no"
                  className="field sm:w-80"
                  placeholder="e.g. PRJ-2026-01"
                  value={meta.project_no}
                  onChange={(e) => updateMeta({ project_no: e.target.value })}
                />
              </div>
              <div className="row">
                <label className="t" htmlFor="ex-created-by">
                  Created by
                </label>
                <input
                  id="ex-created-by"
                  className="field sm:w-80"
                  placeholder="e.g. QA Team"
                  value={meta.created_by}
                  onChange={(e) => updateMeta({ created_by: e.target.value })}
                />
              </div>
              <div className="row">
                <div>
                  <span className="t">Screenshot detail</span>
                  <span className="d">Controls how many step screenshots are embedded in Result Documentation.</span>
                </div>
                <Segmented
                  label="Screenshot detail"
                  options={[["all", "All steps"], ["key", "Final only"]] as const}
                  value={screenshotMode}
                  onChange={setScreenshotMode}
                />
              </div>
            </div>
          </details>

          <div className="rows">
            <div className="deliv-row">
              <div>
                <span className="t">SIT Test Script (4-sheet template)</span>
                <span className="d">RTM, Test Script, Defect List, and Notes.</span>
                {!gsConnected && (
                  <div className="mt-1 text-[13px] text-mute">
                    Google Sheets not connected —{" "}
                    <a href="#/settings" className="text-acc underline">
                      connect in Settings
                    </a>
                    .
                  </div>
                )}
                {sheetLink && (
                  <div className="mt-1.5">
                    <a href={sheetLink.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[13.5px] font-medium text-acc underline">
                      <Icon name="external" size={14} /> Open &ldquo;{sheetLink.title}&rdquo; in Google Sheets
                    </a>
                  </div>
                )}
              </div>
              <div className="deliv-actions">
                <button
                  type="button"
                  className="ghost sm"
                  disabled={!gsConnected || exporting !== null}
                  onClick={() => void exportGoogleSheets()}
                >
                  <Icon name="external" size={14} />
                  {exporting === "gsheets" ? "Uploading…" : "Export to Google Sheets"}
                </button>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportSheet("xlsx")}
                >
                  <Icon name="sheet" size={14} />
                  {exporting === "sheet:xlsx" ? "Exporting…" : "Download .xlsx"}
                </button>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportSheet("csv")}
                >
                  <Icon name="download" size={14} />
                  {exporting === "sheet:csv" ? "Exporting…" : "Download .csv"}
                </button>
              </div>
            </div>

            <div className="deliv-row">
              <div>
                <span className="t">SIT Sign-Off Summary</span>
                <span className="d">Verdict, KPI summary, RTM, defects, and approval block.</span>
              </div>
              <div className="deliv-actions">
                <button type="button" className="ghost sm" disabled={!r} onClick={() => void copy()}>
                  <Icon name="copy" size={14} /> Copy Markdown
                </button>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportSignoff("pdf")}
                >
                  <Icon name="doc" size={14} />
                  {exporting === "signoff:pdf" ? "Rendering…" : "Download .pdf"}
                </button>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportSignoff("docx")}
                >
                  <Icon name="doc" size={14} />
                  {exporting === "signoff:docx" ? "Rendering…" : "Download .docx"}
                </button>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportSignoff("md")}
                >
                  <Icon name="download" size={14} />
                  {exporting === "signoff:md" ? "Rendering…" : "Download .md"}
                </button>
              </div>
            </div>

            <div className="deliv-row">
              <div>
                <span className="t">SIT Result Documentation (with Screenshots)</span>
                <span className="d">Step-by-step browser trajectory and annotated screenshots per test case.</span>
              </div>
              <div className="deliv-actions">
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportEvidence("docx")}
                >
                  <Icon name="doc" size={14} />
                  {exporting === "evidence:docx" ? "Rendering…" : "Download .docx"}
                </button>
                <button
                  type="button"
                  className="ghost sm"
                  disabled={exporting !== null}
                  onClick={() => void exportEvidence("pdf")}
                >
                  <Icon name="doc" size={14} />
                  {exporting === "evidence:pdf" ? "Rendering…" : "Download .pdf"}
                </button>
              </div>
            </div>
          </div>
        </section>
      )}
    </PageFrame>
  );
}
