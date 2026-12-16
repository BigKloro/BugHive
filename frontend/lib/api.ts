import { useSyncExternalStore } from "react";
import type {
  CreateRunRequest,
  DbConnectionTestResult,
  DbProfilePublic,
  DriveFilesResponse,
  DriveImportPreviewRequest,
  ExecuteRequest,
  ExportMeta,
  FixtureInfo,
  FlowAnalysisResult,
  FlowEstimate,
  GoogleSheetsExportResponse,
  HealthResponse,
  ImportCommitRequest,
  ImportPreviewResponse,
  IngestDemoResponse,
  JiraIssueResponse,
  PdfImportResponse,
  ProviderCatalog,
  Run,
  RunSummary,
  RunUpdate,
  SearchRequest,
  SearchResponse,
  SignOffReport,
  SiteMemoryResponse,
  SpecUploadRequest,
  SpecUploadResponse,
  StreamEvent,
  TestCaseInput,
} from "@/types/api";

export const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

// ---- API token (only when the backend sets BUGHIVE_API_TOKEN). sessionStorage: gone when the tab closes. ----

const TOKEN_KEY = "qa.apiToken";
type AuthState = "ok" | "missing" | "rejected";
let authState: AuthState = "ok";
const authListeners = new Set<() => void>();

export function getApiToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function saveApiToken(token: string): void {
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch {
    // blocked storage: the gate simply asks again
  }
}

export function useAuthState(): AuthState {
  return useSyncExternalStore(
    (cb) => {
      authListeners.add(cb);
      return () => authListeners.delete(cb);
    },
    () => authState,
    () => "ok",
  );
}

/** fetch + bearer token; flags the token gate when the backend's own guard answers 401. */
async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const token = getApiToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(url, { ...init, headers });
  if (res.status === 401 && res.headers.get("WWW-Authenticate") === "Bearer") {
    authState = token ? "rejected" : "missing";
    authListeners.forEach((cb) => cb());
  }
  return res;
}

async function errorDetail(res: Response): Promise<string> {
  const body: unknown = await res.json().catch(() => null);
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    return JSON.stringify(detail);
  }
  return `HTTP ${res.status}`;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await apiFetch(API_BASE + path, {
    method,
    cache: "no-store",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function filenameFromContentDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = /filename\*=UTF-8''([^;\r\n]+)/i.exec(header);
  if (star?.[1]) {
    try {
      const decoded = decodeURIComponent(star[1].trim().replace(/^["']|["']$/g, ""));
      if (decoded) return decoded.replace(/[/\\]/g, "-");
    } catch {
      // fall through to standard filename=
    }
  }
  const plain = /filename="?([^";\r\n]+)"?/i.exec(header);
  if (plain?.[1]) {
    const cleaned = plain[1].trim().replace(/[/\\]/g, "-");
    if (cleaned) return cleaned;
  }
  return fallback;
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function requestBlob(path: string, body: unknown, fallbackFilename: string): Promise<{ blob: Blob; filename: string }> {
  const res = await apiFetch(API_BASE + path, {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  const blob = await res.blob();
  const filename = filenameFromContentDisposition(res.headers.get("Content-Disposition"), fallbackFilename);
  return { blob, filename };
}

async function requestGetBlob(path: string, fallbackFilename: string): Promise<{ blob: Blob; filename: string }> {
  const res = await apiFetch(API_BASE + path, {
    method: "GET",
    cache: "no-store",
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  const blob = await res.blob();
  const filename = filenameFromContentDisposition(res.headers.get("Content-Disposition"), fallbackFilename);
  return { blob, filename };
}

async function uploadFile<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch(API_BASE + path, {
    method: "POST",
    cache: "no-store",
    body: form,
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return (await res.json()) as T;
}

async function uploadImportFile(
  runId: string,
  file: File,
  opts?: { sheet_name?: string | null; column_mapping?: Record<string, string | null> | null },
): Promise<ImportPreviewResponse> {
  const form = new FormData();
  form.append("file", file);
  if (opts?.sheet_name) form.append("sheet_name", opts.sheet_name);
  if (opts?.column_mapping) form.append("column_mapping", JSON.stringify(opts.column_mapping));
  const res = await apiFetch(`${API_BASE}/api/runs/${runId}/test-cases/import/preview-file`, {
    method: "POST",
    cache: "no-store",
    body: form,
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return (await res.json()) as ImportPreviewResponse;
}

/** POST a JSON body and read the `text/event-stream` response frame by frame. */
export async function postSSE(
  path: string,
  body: unknown,
  onEvent: (ev: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await apiFetch(API_BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) throw new Error(await errorDetail(res));

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  const flush = (frame: string) => {
    let event = "message";
    const data: string[] = [];
    for (const line of frame.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (data.length === 0) return;
    onEvent({ event, data: JSON.parse(data.join("\n")) } as StreamEvent);
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value.replace(/\r\n/g, "\n");
    let idx: number;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      flush(buf.slice(0, idx));
      buf = buf.slice(idx + 2);
    }
  }
  if (buf.trim()) {
    try {
      flush(buf);
    } catch {
      throw new Error("Connection to the backend dropped mid-event. Reload the run to see what was saved.");
    }
  }
}

/** Map a stored screenshot path (`artifacts/<run_id>/runs/<browser_run>/step_03.webp`) to its API URL. */
export function artifactUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  const normalized = path.replaceAll("\\", "/");
  const idx = normalized.lastIndexOf("artifacts/");
  if (idx < 0 || !normalized.endsWith(".webp")) return null;
  return `${API_BASE}/api/${normalized.slice(idx).split("/").map(encodeURIComponent).join("/")}`;
}

/** Screenshot bytes via fetch, because an <img> request cannot carry the token. */
export async function fetchArtifact(url: string, signal: AbortSignal): Promise<Blob> {
  const res = await apiFetch(url, { signal });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.blob();
}

export const api = {
  health: () => request<HealthResponse>("GET", "/health"),
  providers: () => request<ProviderCatalog>("GET", "/api/providers"),

  ingestDemo: (recreate = false) => request<IngestDemoResponse>("POST", "/api/rag/ingest-demo", { recreate }),
  uploadSpec: (body: SpecUploadRequest) => request<SpecUploadResponse>("POST", "/api/rag/specs", body),
  search: (body: SearchRequest) => request<SearchResponse>("POST", "/api/rag/search", body),
  importPdf: (file: File) => uploadFile<PdfImportResponse>("/api/specs/import-pdf", file),
  fetchJira: (key: string) => request<JiraIssueResponse>("GET", `/api/jira/issue?key=${encodeURIComponent(key)}`),

  listRuns: () => request<RunSummary[]>("GET", "/api/runs"),
  createRun: (body: CreateRunRequest) => request<Run>("POST", "/api/runs", body),
  getRun: (id: string) => request<Run>("GET", `/api/runs/${id}`),
  updateRun: (id: string, body: RunUpdate) => request<Run>("PATCH", `/api/runs/${id}`, body),
  deleteRun: (id: string) => request<{ deleted: boolean }>("DELETE", `/api/runs/${id}`),
  saveTestCases: (id: string, testCases: TestCaseInput[]) =>
    request<Run>("PUT", `/api/runs/${id}/test-cases`, { test_cases: testCases }),
  regenerateTestCase: (runId: string, caseId: string, instruction: string) =>
    request<Run>("POST", `/api/runs/${runId}/test-cases/${caseId}/regenerate`, { instruction }),
  listFixtures: (runId: string) => request<FixtureInfo[]>("GET", `/api/runs/${runId}/fixtures`),
  uploadFixture: (runId: string, file: File) => uploadFile<FixtureInfo[]>(`/api/runs/${runId}/fixtures`, file),
  deleteFixture: (runId: string, name: string) =>
    request<FixtureInfo[]>("DELETE", `/api/runs/${runId}/fixtures/${encodeURIComponent(name)}`),
  flowEstimate: (runId: string) => request<FlowEstimate>("GET", `/api/runs/${runId}/flows/estimate`),
  analyzeFlows: (runId: string) => request<FlowAnalysisResult>("POST", `/api/runs/${runId}/flows/analyze`),
  signoff: (id: string) => request<SignOffReport>("POST", `/api/runs/${id}/signoff`),

  exportSheet: (runId: string, body: Partial<ExportMeta> & { format: "xlsx" | "csv" }) =>
    requestBlob(`/api/runs/${runId}/export/sheet`, body, `sit-script.${body.format}`),
  exportGoogleSheets: (runId: string, body: Partial<ExportMeta>) =>
    request<GoogleSheetsExportResponse>("POST", `/api/runs/${runId}/export/google-sheets`, body),
  exportSignoffDoc: (runId: string, body: Partial<ExportMeta> & { format: "pdf" | "docx" | "md" }) =>
    requestBlob(`/api/runs/${runId}/export/signoff`, body, `sit-signoff.${body.format}`),
  exportEvidenceDoc: (runId: string, body: Partial<ExportMeta> & { format: "docx" | "pdf"; screenshot_mode: "all" | "key" }) =>
    requestBlob(`/api/runs/${runId}/export/evidence`, body, `sit-evidence.${body.format}`),

  downloadImportTemplate: () =>
    requestGetBlob("/api/test-cases/import-template", "bughive-test-cases-template.xlsx"),
  previewImportFile: (
    runId: string,
    file: File,
    opts?: { sheet_name?: string | null; column_mapping?: Record<string, string | null> | null },
  ) => uploadImportFile(runId, file, opts),
  previewImportGoogleDrive: (runId: string, body: DriveImportPreviewRequest) =>
    request<ImportPreviewResponse>("POST", `/api/runs/${runId}/test-cases/import/preview-google-drive`, body),
  commitImportTestCases: (runId: string, body: ImportCommitRequest) =>
    request<Run>("POST", `/api/runs/${runId}/test-cases/import/commit`, body),

  googleAuthUrl: () => request<{ url: string }>("GET", "/api/google/auth-url"),
  googleDisconnect: () => request<{ disconnected: boolean }>("POST", "/api/google/disconnect"),
  listGoogleDriveFiles: (q = "", limit = 25) =>
    request<DriveFilesResponse>(
      "GET",
      `/api/google/drive/files?q=${encodeURIComponent(q)}&limit=${encodeURIComponent(String(limit))}`,
    ),

  siteMemory: (origin?: string) =>
    request<SiteMemoryResponse>("GET", origin ? `/api/site-memory?origin=${encodeURIComponent(origin)}` : "/api/site-memory"),
  clearSiteMemory: (origin?: string) =>
    request<{ deleted: number }>("DELETE", origin ? `/api/site-memory?origin=${encodeURIComponent(origin)}` : "/api/site-memory"),

  dbProfiles: () => request<{ profiles: DbProfilePublic[] }>("GET", "/api/db/profiles"),
  testDbConnection: (body: { db_profile?: string; db_dsn?: string }) =>
    request<DbConnectionTestResult>("POST", "/api/db/test-connection", body),

  generate: (id: string, onEvent: (ev: StreamEvent) => void, signal?: AbortSignal) =>
    postSSE(`/api/runs/${id}/generate`, {}, onEvent, signal),
  execute: (id: string, body: ExecuteRequest, onEvent: (ev: StreamEvent) => void, signal?: AbortSignal) =>
    postSSE(`/api/runs/${id}/execute`, body, onEvent, signal),
};
