import type {
  CreateRunRequest,
  ExecuteRequest,
  HealthResponse,
  IngestDemoResponse,
  ProviderCatalog,
  Run,
  RunSummary,
  SearchRequest,
  SearchResponse,
  SignOffReport,
  SpecUploadRequest,
  SpecUploadResponse,
  StreamEvent,
  TestCaseInput,
} from "@/types/api";

export const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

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
  const res = await fetch(API_BASE + path, {
    method,
    cache: "no-store",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** POST a JSON body and read the `text/event-stream` response frame by frame. */
export async function postSSE(
  path: string,
  body: unknown,
  onEvent: (ev: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(API_BASE + path, {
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

export const api = {
  health: () => request<HealthResponse>("GET", "/health"),
  providers: () => request<ProviderCatalog>("GET", "/api/providers"),

  ingestDemo: (recreate = false) => request<IngestDemoResponse>("POST", "/api/rag/ingest-demo", { recreate }),
  uploadSpec: (body: SpecUploadRequest) => request<SpecUploadResponse>("POST", "/api/rag/specs", body),
  search: (body: SearchRequest) => request<SearchResponse>("POST", "/api/rag/search", body),

  listRuns: () => request<RunSummary[]>("GET", "/api/runs"),
  createRun: (body: CreateRunRequest) => request<Run>("POST", "/api/runs", body),
  getRun: (id: string) => request<Run>("GET", `/api/runs/${id}`),
  updateRun: (id: string, body: Partial<CreateRunRequest>) =>
    request<Run>("PATCH", `/api/runs/${id}`, body),
  deleteRun: (id: string) => request<{ deleted: boolean }>("DELETE", `/api/runs/${id}`),
  saveTestCases: (id: string, testCases: TestCaseInput[]) =>
    request<Run>("PUT", `/api/runs/${id}/test-cases`, { test_cases: testCases }),
  signoff: (id: string) => request<SignOffReport>("POST", `/api/runs/${id}/signoff`),

  generate: (id: string, onEvent: (ev: StreamEvent) => void, signal?: AbortSignal) =>
    postSSE(`/api/runs/${id}/generate`, {}, onEvent, signal),
  execute: (id: string, body: ExecuteRequest, onEvent: (ev: StreamEvent) => void, signal?: AbortSignal) =>
    postSSE(`/api/runs/${id}/execute`, body, onEvent, signal),
};
