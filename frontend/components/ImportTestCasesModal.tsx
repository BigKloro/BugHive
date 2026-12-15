"use client";

import { useEffect, useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";
import type {
  DbProfilePublic,
  DriveFileItem,
  ExecuteRequest,
  GoogleSheetsStatus,
  ImportField,
  ImportPreviewResponse,
  Run,
  SpecNote,
  TestCaseInput,
} from "@/types/api";
import { api, downloadBlob } from "@/lib/api";
import { errorMessage, Icon, Pill, Segmented, SeverityBadge, Switch } from "@/components/ui";

const MAPPING_FIELDS: ReadonlyArray<readonly [ImportField, string]> = [
  ["title", "Title *"],
  ["navigation_goal", "Goal / Steps *"],
  ["expected_observable_assertion", "Expected result *"],
  ["preconditions", "Preconditions"],
  ["test_id", "Test ID"],
  ["severity", "Severity"],
  ["dimension", "Dimension / Type"],
  ["persona", "Persona"],
  ["source_req_ids", "Requirement IDs"],
  ["status", "Status / Approve"],
  ["review_note", "Notes"],
  ["execution_mode", "Execution mode"],
  ["db_query", "DB Query (SQL)"],
  ["db_expected", "DB Expected"],
  ["api_check", "API Check"],
  ["api_request", "API Request (JSON)"],
];

const AUTH_MODE_LABEL: Record<"oauth" | "service_account" | "public_link", string> = {
  oauth: "OAuth",
  service_account: "Service account",
  public_link: "Public link",
};

function driveFileBadge(file: DriveFileItem): string {
  const mime = file.mime_type.toLowerCase();
  const name = file.name.toLowerCase();
  if (mime === "application/vnd.google-apps.spreadsheet") return "Google Sheet";
  if (mime === "text/csv" || name.endsWith(".csv")) return "CSV";
  return "Excel";
}

function formatDriveDate(iso: string): string {
  if (!iso) return "";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  return new Date(ts).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function initialSelection(res: ImportPreviewResponse): Set<number> {
  const next = new Set<number>();
  res.test_cases.forEach((tc, idx) => {
    if (tc.valid && tc.approved) next.add(idx);
  });
  return next;
}

function mappingFromPreview(res: ImportPreviewResponse): Record<ImportField, string> {
  const out = {} as Record<ImportField, string>;
  for (const [field] of MAPPING_FIELDS) {
    out[field] = res.column_mapping[field] ?? "";
  }
  return out;
}

interface Props {
  run: Run;
  googleSheets: GoogleSheetsStatus | null;
  dbProfiles: DbProfilePublic[];
  onClose: () => void;
  onCommitted: (updatedRun: Run, nextAction: "review" | "execute", execReq?: ExecuteRequest) => void;
}

export default function ImportTestCasesModal({ run, googleSheets, dbProfiles, onClose, onCommitted }: Props) {
  const [tab, setTab] = useState<"file" | "drive">("file");
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);

  const [driveInput, setDriveInput] = useState("");
  const [activeDriveRef, setActiveDriveRef] = useState<string | null>(null);
  const [driveQuery, setDriveQuery] = useState("");
  const [driveFiles, setDriveFiles] = useState<DriveFileItem[] | null>(null);
  const [driveLoading, setDriveLoading] = useState(false);
  const [driveError, setDriveError] = useState<string | null>(null);

  const [preview, setPreview] = useState<ImportPreviewResponse | null>(null);
  const [selected, setSelected] = useState<Set<number>>(() => new Set());
  const [uncheckPassed, setUncheckPassed] = useState(false);
  const [mappingDraft, setMappingDraft] = useState<Record<ImportField, string>>(() => {
    const empty = {} as Record<ImportField, string>;
    for (const [field] of MAPPING_FIELDS) empty[field] = "";
    return empty;
  });
  const [mode, setMode] = useState<"replace" | "append">("replace");

  const [loadingPreview, setLoadingPreview] = useState(false);
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);
  const [committing, setCommitting] = useState<"review" | "execute" | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Execution options for direct Import & Execute
  const agy = run.model_pairing.provider === "agy";
  const [pickedConcurrency, setPickedConcurrency] = useState<"1" | "2" | "3">("2");
  const concurrency = agy ? "1" : pickedConcurrency;
  const [headless, setHeadless] = useState(true);
  const [loginUsername, setLoginUsername] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [pickedDbMode, setPickedDbMode] = useState<"profile" | "dsn" | null>(null);
  const [pickedDbProfile, setPickedDbProfile] = useState<string | null>(null);
  const [dbDsn, setDbDsn] = useState("");

  const closeBtnRef = useRef<HTMLButtonElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const mountedRef = useRef(true);
  const previewReqRef = useRef(0);
  const driveReqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    closeBtnRef.current?.focus();
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const canBrowseDrive = Boolean(googleSheets?.connected && googleSheets.can_import);
  const needsDriveReconnect = Boolean(googleSheets?.connected && !googleSheets.can_import);
  const existingCount = run.test_cases.length;
  const effectiveMode: "replace" | "append" = existingCount > 0 ? mode : "replace";
  const dbMode: "profile" | "dsn" =
    pickedDbMode === "profile" && dbProfiles.length === 0
      ? "dsn"
      : (pickedDbMode ?? (dbProfiles.length > 0 ? "profile" : "dsn"));
  const dbProfile =
    pickedDbProfile !== null && dbProfiles.some((p) => p.name === pickedDbProfile)
      ? pickedDbProfile
      : (dbProfiles[0]?.name ?? "");

  const applyPreview = (res: ImportPreviewResponse) => {
    setPreview(res);
    setSelected(initialSelection(res));
    setUncheckPassed(false);
    setMappingDraft(mappingFromPreview(res));
  };

  const loadDriveFiles = async (query: string) => {
    const reqId = ++driveReqRef.current;
    setDriveLoading(true);
    setDriveError(null);
    try {
      const res = await api.listGoogleDriveFiles(query.trim(), 25);
      if (!mountedRef.current || driveReqRef.current !== reqId) return;
      setDriveFiles(res.files);
    } catch (e) {
      if (!mountedRef.current || driveReqRef.current !== reqId) return;
      setDriveError(errorMessage(e));
    } finally {
      if (mountedRef.current && driveReqRef.current === reqId) setDriveLoading(false);
    }
  };

  const handleTabChange = (nextTab: "file" | "drive") => {
    setTab(nextTab);
    setError(null);
    if (nextTab === "drive" && canBrowseDrive && driveFiles === null && !driveLoading) {
      void loadDriveFiles("");
    }
  };

  const loadFilePreview = async (
    nextFile: File,
    opts?: { sheet_name?: string | null; column_mapping?: Record<string, string | null> | null },
  ) => {
    const reqId = ++previewReqRef.current;
    setError(null);
    setLoadingPreview(true);
    setFile(nextFile);
    setActiveDriveRef(null);
    try {
      const res = await api.previewImportFile(run.id, nextFile, opts);
      if (!mountedRef.current || previewReqRef.current !== reqId) return;
      applyPreview(res);
    } catch (e) {
      if (!mountedRef.current || previewReqRef.current !== reqId) return;
      setError(errorMessage(e));
    } finally {
      if (mountedRef.current && previewReqRef.current === reqId) setLoadingPreview(false);
    }
  };

  const loadDrivePreview = async (
    urlOrId: string,
    opts?: { sheet_name?: string | null; column_mapping?: Record<string, string | null> | null },
  ) => {
    const cleaned = urlOrId.trim();
    if (!cleaned) return;
    const reqId = ++previewReqRef.current;
    setError(null);
    setLoadingPreview(true);
    setActiveDriveRef(cleaned);
    setFile(null);
    try {
      const res = await api.previewImportGoogleDrive(run.id, {
        url_or_id: cleaned,
        sheet_name: opts?.sheet_name ?? null,
        column_mapping: opts?.column_mapping ?? null,
      });
      if (!mountedRef.current || previewReqRef.current !== reqId) return;
      applyPreview(res);
    } catch (e) {
      if (!mountedRef.current || previewReqRef.current !== reqId) return;
      setError(errorMessage(e));
    } finally {
      if (mountedRef.current && previewReqRef.current === reqId) setLoadingPreview(false);
    }
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0];
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (picked) void loadFilePreview(picked);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragOver(false);
    if (loadingPreview || committing) return;
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) void loadFilePreview(dropped);
  };

  const handleDownloadTemplate = async () => {
    setDownloadingTemplate(true);
    setError(null);
    try {
      const { blob, filename } = await api.downloadImportTemplate();
      downloadBlob(blob, filename);
    } catch (e) {
      if (mountedRef.current) setError(errorMessage(e));
    } finally {
      if (mountedRef.current) setDownloadingTemplate(false);
    }
  };

  const handleDriveSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!driveInput.trim() || loadingPreview) return;
    void loadDrivePreview(driveInput);
  };

  const handleDriveSearch = (e: FormEvent) => {
    e.preventDefault();
    void loadDriveFiles(driveQuery);
  };

  const handleSheetChange = (nextSheet: string) => {
    if (!preview || loadingPreview || committing) return;
    if (preview.source_type === "google_drive" && activeDriveRef) {
      void loadDrivePreview(activeDriveRef, { sheet_name: nextSheet });
    } else if (file) {
      void loadFilePreview(file, { sheet_name: nextSheet });
    }
  };

  const handleApplyMapping = (resetToAuto = false) => {
    if (!preview || loadingPreview || committing) return;
    const mappingPayload: Record<string, string | null> | null = resetToAuto
      ? null
      : Object.fromEntries(MAPPING_FIELDS.map(([field]) => [field, mappingDraft[field] || null]));
    if (preview.source_type === "google_drive" && activeDriveRef) {
      void loadDrivePreview(activeDriveRef, {
        sheet_name: preview.selected_sheet,
        column_mapping: mappingPayload,
      });
    } else if (file) {
      void loadFilePreview(file, {
        sheet_name: preview.selected_sheet,
        column_mapping: mappingPayload,
      });
    }
  };

  const validIndices = preview
    ? preview.test_cases.reduce<number[]>((acc, tc, idx) => {
        if (tc.valid) acc.push(idx);
        return acc;
      }, [])
    : [];
  const passedIndices = preview
    ? preview.test_cases.reduce<number[]>((acc, tc, idx) => {
        if (tc.valid && tc.imported_status === "Passed") acc.push(idx);
        return acc;
      }, [])
    : [];
  const selectedCount = validIndices.filter((idx) => selected.has(idx)).length;
  const allValidSelected = validIndices.length > 0 && selectedCount === validIndices.length;

  const toggleUncheckPassed = (checked: boolean) => {
    setUncheckPassed(checked);
    if (!preview) return;
    setSelected((prev) => {
      const next = new Set(prev);
      for (const idx of passedIndices) {
        if (checked) next.delete(idx);
        else if (preview.test_cases[idx]?.approved) next.add(idx);
      }
      return next;
    });
  };
  const selectedNeedDb = preview
    ? preview.test_cases.some(
        (tc, idx) =>
          tc.valid &&
          selected.has(idx) &&
          ((tc.execution_mode ?? "ui") !== "ui" || (tc.db_checks?.length ?? 0) > 0),
      )
    : false;

  const toggleRow = (idx: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const selectAllValid = () => setSelected(new Set(validIndices));
  const clearSelection = () => setSelected(new Set());

  const handleCommit = async (nextAction: "review" | "execute") => {
    if (!preview || selectedCount === 0 || committing || loadingPreview) return;
    setCommitting(nextAction);
    setError(null);
    const priorIds = new Set(run.test_cases.map((tc) => tc.id));
    const chosenCases: TestCaseInput[] = preview.test_cases
      .filter((tc, idx) => tc.valid && selected.has(idx))
      .map((tc) => ({
        test_id: tc.test_id || undefined,
        dimension: tc.dimension || "imported",
        category: tc.category ?? "",
        title: tc.title.trim().slice(0, 300),
        severity: tc.severity,
        persona: tc.persona.trim() || run.persona || "standard_user",
        preconditions: tc.preconditions,
        navigation_goal: tc.navigation_goal,
        expected_observable_assertion: tc.expected_observable_assertion,
        source_req_ids: tc.source_req_ids,
        approved: true,
        review_note: tc.review_note,
        execution_mode: tc.execution_mode ?? "ui",
        db_checks: tc.db_checks ?? [],
        api_checks: tc.api_checks ?? [],
      }));

    const sourceNote: SpecNote = {
      kind: "source",
      label: preview.source_type === "google_drive" ? "Google Drive" : "Spreadsheet",
      detail: preview.source_url
        ? `${preview.source_name} (${preview.selected_sheet}) — ${preview.source_url}`
        : `${preview.source_name} (${preview.selected_sheet})`,
    };

    try {
      const updatedRun = await api.commitImportTestCases(run.id, {
        mode: effectiveMode,
        test_cases: chosenCases,
        requirements: preview.requirements,
        source_note: sourceNote,
      });
      if (!mountedRef.current) return;

      if (nextAction === "execute") {
        const newlyImportedIds =
          effectiveMode === "append"
            ? updatedRun.test_cases.filter((tc) => tc.approved && !priorIds.has(tc.id)).map((tc) => tc.id)
            : updatedRun.test_cases.filter((tc) => tc.approved).map((tc) => tc.id);
        const fallbackIds = updatedRun.test_cases.filter((tc) => tc.approved).map((tc) => tc.id);
        const execReq: ExecuteRequest = {
          test_case_ids: newlyImportedIds.length > 0 ? newlyImportedIds : fallbackIds,
          concurrency: Number(concurrency) as 1 | 2 | 3,
          headless,
        };
        if (run.preset === "custom") {
          if (loginUsername.trim()) execReq.login_username = loginUsername.trim();
          if (loginPassword) execReq.login_password = loginPassword;
        }
        if (selectedNeedDb) {
          if (dbMode === "dsn" && dbDsn.trim()) execReq.db_dsn = dbDsn.trim();
          else if (dbMode === "profile" && dbProfile) execReq.db_profile = dbProfile;
        }
        setLoginPassword(""); // runtime only: cleared immediately after commit, never persisted
        setDbDsn(""); // runtime only: cleared immediately after commit, never persisted
        onCommitted(updatedRun, "execute", execReq);
      } else {
        setLoginPassword("");
        setDbDsn("");
        onCommitted(updatedRun, "review");
      }
    } catch (e) {
      if (mountedRef.current) setError(errorMessage(e));
    } finally {
      if (mountedRef.current) setCommitting(null);
    }
  };

  const mappedCount = MAPPING_FIELDS.filter(([field]) => Boolean(mappingDraft[field])).length;

  return (
    <>
      <div
        className="backdrop modal-backdrop"
        aria-hidden="true"
        onClick={() => !committing && onClose()}
      />
      <div className="modal-wrap" role="dialog" aria-modal="true" aria-labelledby="import-tc-title">
        <div className="modal modal-wide">
          <div className="modal-head">
            <span id="import-tc-title" className="inline-flex items-center gap-2">
              <Icon name="sheet" />
              Import test cases
            </span>
            <button
              ref={closeBtnRef}
              type="button"
              className="icon-btn"
              aria-label="Close import dialog"
              disabled={committing !== null}
              onClick={onClose}
            >
              <Icon name="x" />
            </button>
          </div>

          <div className="modal-body">
            {error && (
              <div className="banner bad m-0" role="alert">
                <Icon name="stop" />
                <span className="flex-1 whitespace-pre-wrap">{error}</span>
                <button type="button" className="icon-btn" aria-label="Dismiss error" onClick={() => setError(null)}>
                  <Icon name="x" />
                </button>
              </div>
            )}

            {!preview ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Segmented
                    label="Import source"
                    options={[
                      ["file", "Excel / CSV"],
                      ["drive", "Google Drive"],
                    ] as const}
                    value={tab}
                    onChange={handleTabChange}
                    disabled={loadingPreview ? ["file", "drive"] : []}
                  />
                  {loadingPreview && (
                    <span className="inline-flex items-center gap-1.5 text-[13px] text-mute" role="status">
                      <Icon name="spin" size={14} /> Parsing spreadsheet…
                    </span>
                  )}
                </div>

                {tab === "file" ? (
                  <>
                    <input
                      ref={fileInputRef}
                      type="file"
                      className="sr"
                      aria-label="Upload spreadsheet (.xlsx, .xlsm, .csv)"
                      accept=".xlsx,.xlsm,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel.sheet.macroEnabled.12,text/csv"
                      disabled={loadingPreview}
                      onChange={handleFileChange}
                    />
                    <div
                      className={`dropzone ${dragOver ? "over" : ""} ${loadingPreview ? "busy" : ""}`}
                      onDragOver={(e) => {
                        e.preventDefault();
                        if (!loadingPreview) setDragOver(true);
                      }}
                      onDragEnter={(e) => {
                        e.preventDefault();
                        if (!loadingPreview) setDragOver(true);
                      }}
                      onDragLeave={(e) => {
                        if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
                        setDragOver(false);
                      }}
                      onDrop={handleDrop}
                      onClick={() => !loadingPreview && fileInputRef.current?.click()}
                    >
                      <Icon name={loadingPreview ? "spin" : "upload"} size={22} />
                      <div className="font-medium text-ink">
                        {loadingPreview ? "Parsing spreadsheet…" : "Drop an Excel (.xlsx, .xlsm) or CSV file here"}
                      </div>
                      <p className="m-0 max-w-md text-[13px] text-mute">
                        Supports BugHive exports, custom QA test sheets, and English or Indonesian headers (up to 15 MB).
                      </p>
                      <button
                        type="button"
                        className="ghost sm mt-1"
                        disabled={loadingPreview}
                        onClick={(e) => {
                          e.stopPropagation();
                          fileInputRef.current?.click();
                        }}
                      >
                        <Icon name="upload" size={14} />
                        Choose file
                      </button>
                    </div>

                    <div className="import-source-bar">
                      <div className="min-w-0">
                        <div className="text-[13.5px] font-medium text-ink">Need a template?</div>
                        <div className="text-[13px] text-mute">
                          Download a sample Excel workbook with BugHive-ready columns and examples.
                        </div>
                      </div>
                      <button
                        type="button"
                        className="ghost sm"
                        disabled={downloadingTemplate || loadingPreview}
                        onClick={() => void handleDownloadTemplate()}
                      >
                        <Icon name={downloadingTemplate ? "spin" : "download"} size={14} />
                        {downloadingTemplate ? "Downloading…" : "Download sample template (.xlsx)"}
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <form className="grid gap-2" onSubmit={handleDriveSubmit}>
                      <label className="text-[13.5px] font-medium text-ink" htmlFor="imp-drive-url">
                        Google Sheets or Drive URL / File ID
                      </label>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          id="imp-drive-url"
                          className="field min-w-48 flex-1"
                          placeholder="https://docs.google.com/spreadsheets/d/... or Drive file ID"
                          disabled={loadingPreview}
                          value={driveInput}
                          onChange={(e) => setDriveInput(e.target.value)}
                        />
                        <button
                          type="submit"
                          className="primary"
                          disabled={loadingPreview || !driveInput.trim()}
                        >
                          <Icon name={loadingPreview ? "spin" : "sheet"} size={15} />
                          {loadingPreview ? "Fetching…" : "Fetch & Preview"}
                        </button>
                      </div>
                      <p className="hint m-0">
                        Public Google Sheets and Drive links (&ldquo;Anyone with the link&rdquo;) work immediately without signing in.
                      </p>
                    </form>

                    {canBrowseDrive ? (
                      <div className="grid gap-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[13.5px] font-medium text-ink">Your Google Drive files</span>
                          <form className="flex flex-wrap items-center gap-1.5" onSubmit={handleDriveSearch}>
                            <input
                              type="search"
                              className="search-field"
                              aria-label="Search Google Drive spreadsheets"
                              placeholder="Filter by file name…"
                              disabled={driveLoading || loadingPreview}
                              value={driveQuery}
                              onChange={(e) => setDriveQuery(e.target.value)}
                            />
                            <button
                              type="submit"
                              className="ghost sm"
                              disabled={driveLoading || loadingPreview}
                            >
                              {driveLoading ? "Searching…" : "Search"}
                            </button>
                          </form>
                        </div>

                        {driveError && (
                          <div className="banner bad m-0" role="alert">
                            <Icon name="stop" />
                            <span className="flex-1">{driveError}</span>
                          </div>
                        )}

                        {driveLoading && driveFiles === null ? (
                          <p className="hint inline-flex items-center gap-1.5">
                            <Icon name="spin" size={14} /> Loading Google Drive files…
                          </p>
                        ) : driveFiles && driveFiles.length === 0 ? (
                          <div className="empty py-4">No spreadsheets found in Google Drive matching your filter.</div>
                        ) : driveFiles ? (
                          <ul className="drive-list m-0 list-none p-0" aria-label="Google Drive spreadsheets">
                            {driveFiles.map((df) => (
                              <li key={df.id} className="drive-li">
                                <button
                                  type="button"
                                  className="drive-item"
                                  disabled={loadingPreview}
                                  onClick={() => {
                                    setDriveInput(df.web_view_link ?? df.id);
                                    void loadDrivePreview(df.id);
                                  }}
                                >
                                  <div className="min-w-0 flex-1">
                                    <div className="truncate font-medium text-ink">{df.name}</div>
                                    {df.modified_time && (
                                      <div className="text-[12.5px] text-mute">
                                        Modified {formatDriveDate(df.modified_time)}
                                      </div>
                                    )}
                                  </div>
                                  <Pill>{driveFileBadge(df)}</Pill>
                                </button>
                              </li>
                            ))}
                          </ul>
                        ) : null}
                      </div>
                    ) : needsDriveReconnect ? (
                      <div className="banner info m-0" role="status">
                        <Icon name="warn" />
                        <span>
                          Public links work now. To browse and import private Google Drive files, reconnect Google Drive in{" "}
                          <a href="#/settings" className="font-medium text-acc underline" onClick={onClose}>
                            Settings
                          </a>{" "}
                          to grant read-only Drive access.
                        </span>
                      </div>
                    ) : (
                      <div className="banner info m-0" role="status">
                        <Icon name="sheet" />
                        <span>
                          Public Google Sheets/Drive links work immediately. Connect Google Drive in{" "}
                          <a href="#/settings" className="font-medium text-acc underline" onClick={onClose}>
                            Settings
                          </a>{" "}
                          to browse and import private spreadsheets.
                        </span>
                      </div>
                    )}
                  </>
                )}
              </>
            ) : (
              <>
                <div className="import-source-bar">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <Icon name="sheet" />
                    <span className="truncate font-medium text-ink">{preview.source_name}</span>
                    {preview.selected_sheet && <span className="tag">{preview.selected_sheet}</span>}
                    {preview.auth_mode && <Pill tone="acc">{AUTH_MODE_LABEL[preview.auth_mode]}</Pill>}
                    <span className="text-[12.5px] text-mute">Header row {preview.header_row}</span>
                  </div>
                  <button
                    type="button"
                    className="ghost sm"
                    disabled={loadingPreview || committing !== null}
                    onClick={() => {
                      setPreview(null);
                      setError(null);
                    }}
                  >
                    Change source
                  </button>
                </div>

                {preview.warnings.length > 0 && (
                  <div className="banner warn m-0" role="status">
                    <Icon name="warn" />
                    <div className="grid flex-1 gap-1">
                      {preview.warnings.map((w, i) => (
                        <span key={i}>{w}</span>
                      ))}
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[13.5px] font-medium text-ink" aria-live="polite">
                    {selectedCount} of {preview.stats.valid_count} valid selected
                  </span>
                  {preview.stats.invalid_count > 0 && (
                    <Pill tone="warn" icon="warn">
                      {preview.stats.invalid_count} invalid
                    </Pill>
                  )}
                  {preview.requirements.length > 0 && (
                    <Pill>{preview.requirements.length} req{preview.requirements.length === 1 ? "" : "s"}</Pill>
                  )}

                  <div className="ml-auto flex flex-wrap items-center gap-2">
                    {preview.available_sheets.length > 1 && (
                      <label className="inline-flex items-center gap-1.5 text-[13px] text-mute">
                        Sheet
                        <select
                          className="pick"
                          aria-label="Worksheet"
                          disabled={loadingPreview || committing !== null}
                          value={preview.selected_sheet}
                          onChange={(e) => handleSheetChange(e.target.value)}
                        >
                          {preview.available_sheets.map((sh) => (
                            <option key={sh} value={sh}>
                              {sh}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    <button
                      type="button"
                      className="ghost sm"
                      disabled={validIndices.length === 0 || allValidSelected || loadingPreview || committing !== null}
                      onClick={selectAllValid}
                    >
                      Select all valid
                    </button>
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={selectedCount === 0 || loadingPreview || committing !== null}
                      onClick={clearSelection}
                    >
                      Clear all
                    </button>
                  </div>
                </div>

                {existingCount > 0 && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-bg px-3 py-2">
                    <span className="text-[13px] text-mute">Import mode</span>
                    <Segmented
                      label="Import mode"
                      options={[
                        ["replace", `Replace existing (${existingCount})`],
                        ["append", "Append to existing"],
                      ] as const}
                      value={effectiveMode}
                      onChange={setMode}
                      disabled={committing !== null || loadingPreview ? ["replace", "append"] : []}
                    />
                  </div>
                )}

                <details className="import-box">
                  <summary>
                    <span>Column mapping</span>
                    <span className="text-[12.5px] font-normal text-mute">
                      {mappedCount} of {MAPPING_FIELDS.length} fields mapped · click to adjust
                    </span>
                  </summary>
                  <div className="import-map-grid">
                    {MAPPING_FIELDS.map(([field, label]) => {
                      const val = mappingDraft[field];
                      const options =
                        val && !preview.detected_headers.includes(val)
                          ? [val, ...preview.detected_headers]
                          : preview.detected_headers;
                      return (
                        <label key={field} className="grid gap-1 text-[12.5px] text-mute">
                          <span>{label}</span>
                          <select
                            className="field min-h-9 py-1 text-[13px]"
                            disabled={loadingPreview || committing !== null}
                            value={val}
                            onChange={(e) =>
                              setMappingDraft((prev) => ({
                                ...prev,
                                [field]: e.target.value,
                              }))
                            }
                          >
                            <option value="">— Not mapped —</option>
                            {options.map((h) => (
                              <option key={h} value={h}>
                                {h}
                              </option>
                            ))}
                          </select>
                        </label>
                      );
                    })}
                  </div>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={loadingPreview || committing !== null}
                      onClick={() => handleApplyMapping(false)}
                    >
                      {loadingPreview ? "Applying…" : "Apply mapping"}
                    </button>
                    <button
                      type="button"
                      className="ghost sm"
                      disabled={loadingPreview || committing !== null}
                      onClick={() => handleApplyMapping(true)}
                    >
                      Auto-detect
                    </button>
                  </div>
                </details>

                {passedIndices.length > 0 && (
                  <div className="import-source-bar">
                    <label className="flex cursor-pointer items-center gap-2.5 text-[13.5px] text-ink">
                      <input
                        type="checkbox"
                        checked={uncheckPassed}
                        disabled={committing !== null}
                        onChange={(e) => toggleUncheckPassed(e.target.checked)}
                      />
                      <span>
                        Uncheck test cases already marked <b>Passed</b> in spreadsheet ({passedIndices.length})
                      </span>
                    </label>
                    <span className="text-[12.5px] text-mute">
                      Sign-Off verdicts always use real BugHive executions.
                    </span>
                  </div>
                )}

                <div className="import-table-wrap relative overflow-x-auto">
                  {preview.test_cases.length === 0 ? (
                    <div className="empty border-0 px-3 py-6">
                      No test cases were found in this sheet. Try switching sheets or adjusting the column mapping above.
                    </div>
                  ) : (
                    <table className="import-tbl">
                      <thead>
                        <tr>
                          <th className="w-9">
                            <input
                              type="checkbox"
                              aria-label="Select all valid test cases"
                              checked={allValidSelected}
                              disabled={validIndices.length === 0 || committing !== null}
                              ref={(el) => {
                                if (el) el.indeterminate = selectedCount > 0 && selectedCount < validIndices.length;
                              }}
                              onChange={(e) => (e.target.checked ? selectAllValid() : clearSelection())}
                            />
                          </th>
                          <th>TC ID</th>
                          <th>Title</th>
                          <th>Goal / Steps</th>
                          <th>Expected Result</th>
                          <th>Severity</th>
                          <th>Req IDs</th>
                        </tr>
                      </thead>
                      <tbody>
                        {preview.test_cases.map((tc, idx) => {
                          const checked = tc.valid && selected.has(idx);
                          const tcMode = tc.execution_mode ?? "ui";
                          const dbCount = tc.db_checks?.length ?? 0;
                          const apiCount = tc.api_checks?.length ?? 0;
                          return (
                            <tr key={`${tc.row_number}-${idx}`} className={tc.valid ? "" : "invalid"}>
                              <td>
                                <input
                                  type="checkbox"
                                  aria-label={`Select ${tc.test_id || `row ${tc.row_number}`}`}
                                  checked={checked}
                                  disabled={!tc.valid || committing !== null}
                                  onChange={() => toggleRow(idx)}
                                />
                              </td>
                              <td className="mono whitespace-nowrap">{tc.test_id || `Row ${tc.row_number}`}</td>
                              <td className="min-w-40">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="font-medium text-ink">{tc.title || "(Untitled)"}</span>
                                  {tc.category && <span className="tag">{tc.category}</span>}
                                  {tc.imported_status && (
                                    <span className="tag">Sheet: {tc.imported_status}</span>
                                  )}
                                  {(tcMode === "db_only" || tcMode === "ui_db") && (
                                    <Pill tone="acc">
                                      {tcMode === "db_only" ? "DB Only" : "UI + DB"}
                                      {dbCount > 0 ? ` · ${dbCount}` : ""}
                                    </Pill>
                                  )}
                                  {apiCount > 0 && (
                                    <Pill tone="acc">
                                      {tcMode === "api_only" ? "API Only" : "API"} · {apiCount}
                                    </Pill>
                                  )}
                                </div>
                                {!tc.valid && tc.issues.length > 0 && (
                                  <div className="mt-1 flex flex-wrap gap-1">
                                    {tc.issues.map((issue, issueIdx) => (
                                      <Pill key={issueIdx} tone="warn" icon="warn">
                                        {issue}
                                      </Pill>
                                    ))}
                                  </div>
                                )}
                                {tc.valid && !tc.approved && (
                                  <div className="mt-1">
                                    <span className="tag">Skipped by status</span>
                                  </div>
                                )}
                              </td>
                              <td className="max-w-52">
                                <div className="line-clamp-2 text-mute" title={tc.navigation_goal}>
                                  {tc.navigation_goal ||
                                    (tcMode === "db_only" ? "DB checks only" : tcMode === "api_only" ? "API checks only" : "—")}
                                </div>
                              </td>
                              <td className="max-w-52">
                                <div
                                  className="line-clamp-2 text-mute"
                                  title={tc.expected_observable_assertion || (dbCount > 0 ? tc.db_checks?.[0]?.query || "" : "")}
                                >
                                  {tc.expected_observable_assertion ||
                                    (dbCount > 0 ? tc.db_checks?.[0]?.query || "—" : "—")}
                                </div>
                              </td>
                              <td className="whitespace-nowrap">
                                <SeverityBadge severity={tc.severity} />
                              </td>
                              <td>
                                {tc.source_req_ids.length > 0 ? (
                                  <div className="flex flex-wrap gap-1">
                                    {tc.source_req_ids.map((r) => (
                                      <span key={r} className="tag">
                                        {r}
                                      </span>
                                    ))}
                                  </div>
                                ) : (
                                  <span className="text-faint">—</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>

                <details className="import-box">
                  <summary>
                    <span>Execution options (for Import &amp; Execute)</span>
                    <span className="text-[12.5px] font-normal text-mute">
                      ×{concurrency} runner{concurrency === "1" ? "" : "s"} · {headless ? "Headless" : "Visible browser"}
                      {selectedNeedDb
                        ? ` · DB: ${dbMode === "profile" && dbProfile ? dbProfile : dbDsn.trim() ? "Transient DSN" : "not set"}`
                        : ""}
                    </span>
                  </summary>
                  <div className="rows mt-2">
                    <div className="row py-2.5">
                      <div>
                        <span className="t text-[13.5px]">Parallel runners</span>
                        <span className="d text-[12.5px]">
                          {agy
                            ? "Runs on agy use one runner at a time."
                            : "More runners finish sooner and make more calls at once."}
                        </span>
                      </div>
                      <Segmented
                        label="Parallel runners"
                        options={[
                          ["1", "×1"],
                          ["2", "×2"],
                          ["3", "×3"],
                        ] as const}
                        value={concurrency}
                        onChange={setPickedConcurrency}
                        disabled={agy ? ["2", "3"] : []}
                      />
                    </div>
                    <div className="row py-2.5">
                      <div>
                        <span className="t text-[13.5px]">Headless</span>
                        <span className="d text-[12.5px]">Hide the browser windows while tests run.</span>
                      </div>
                      <Switch label="Headless" checked={headless} onChange={setHeadless} disabled={committing !== null} />
                    </div>
                    {run.preset === "custom" && (
                      <>
                        <div className="row py-2.5">
                          <div>
                            <label className="t text-[13.5px]" htmlFor="imp-exec-user">
                              Test username
                            </label>
                            <span className="d text-[12.5px]">For sites that need a login. Optional.</span>
                          </div>
                          <input
                            id="imp-exec-user"
                            className="field sm:w-64"
                            autoComplete="off"
                            disabled={committing !== null}
                            value={loginUsername}
                            onChange={(e) => setLoginUsername(e.target.value)}
                          />
                        </div>
                        <div className="row py-2.5">
                          <div>
                            <label className="t text-[13.5px]" htmlFor="imp-exec-pass">
                              Test password
                            </label>
                            <span className="d text-[12.5px]" id="imp-exec-pass-hint">
                              Runtime only: shown as [REDACTED] to the model and never saved.
                            </span>
                          </div>
                          <input
                            id="imp-exec-pass"
                            className="field sm:w-64"
                            type="password"
                            autoComplete="new-password"
                            aria-describedby="imp-exec-pass-hint"
                            disabled={committing !== null}
                            value={loginPassword}
                            onChange={(e) => setLoginPassword(e.target.value)}
                          />
                        </div>
                      </>
                    )}
                    {selectedNeedDb && (
                      <>
                        <div className="row py-2.5">
                          <div>
                            <span className="t text-[13.5px]">Database target</span>
                            <span className="d text-[12.5px]">
                              Read-only database for imported DB verification checks.
                            </span>
                          </div>
                          <Segmented
                            label="Import database target"
                            options={[
                              ["profile", "Configured profile"],
                              ["dsn", "Transient DSN"],
                            ] as const}
                            value={dbMode}
                            onChange={setPickedDbMode}
                            disabled={
                              committing !== null
                                ? ["profile", "dsn"]
                                : dbProfiles.length === 0
                                  ? ["profile"]
                                  : []
                            }
                          />
                        </div>
                        {dbMode === "profile" && dbProfiles.length > 0 ? (
                          <div className="row py-2.5">
                            <div>
                              <label className="t text-[13.5px]" htmlFor="imp-db-profile">
                                Database profile
                              </label>
                              <span className="d text-[12.5px]">Configured read-only target in backend .env.</span>
                            </div>
                            <select
                              id="imp-db-profile"
                              className="field min-w-0 sm:w-72"
                              disabled={committing !== null}
                              value={dbProfile}
                              onChange={(e) => setPickedDbProfile(e.target.value)}
                            >
                              {dbProfiles.map((p) => (
                                <option key={p.name} value={p.name}>
                                  {p.name} ({p.engine} · {p.masked_target})
                                </option>
                              ))}
                            </select>
                          </div>
                        ) : (
                          <div className="row py-2.5">
                            <div>
                              <label className="t text-[13.5px]" htmlFor="imp-db-dsn">
                                Read-only database DSN
                              </label>
                              <span className="d text-[12.5px]" id="imp-db-dsn-hint">
                                Runtime only: read-only enforced, never saved or sent to the model.
                              </span>
                            </div>
                            <input
                              id="imp-db-dsn"
                              className="field min-w-0 sm:w-72"
                              type="password"
                              autoComplete="new-password"
                              aria-describedby="imp-db-dsn-hint"
                              placeholder="postgresql://, mysql://, mssql://readonly@host/db or sqlite:///app.db"
                              disabled={committing !== null}
                              value={dbDsn}
                              onChange={(e) => setDbDsn(e.target.value)}
                            />
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </details>
              </>
            )}
          </div>

          <div className="modal-foot">
            <button
              type="button"
              className="ghost sm"
              disabled={committing !== null}
              onClick={onClose}
            >
              Cancel
            </button>
            {preview && (
              <>
                <button
                  type="button"
                  className="ghost"
                  disabled={selectedCount === 0 || committing !== null || loadingPreview}
                  onClick={() => void handleCommit("review")}
                >
                  {committing === "review" && <Icon name="spin" size={14} />}
                  {committing === "review" ? "Importing…" : `Import & Review (${selectedCount})`}
                </button>
                <button
                  type="button"
                  className="primary"
                  disabled={selectedCount === 0 || committing !== null || loadingPreview}
                  onClick={() => void handleCommit("execute")}
                >
                  <Icon name={committing === "execute" ? "spin" : "check"} size={15} />
                  {committing === "execute" ? "Starting…" : `Import & Execute (${selectedCount})`}
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
