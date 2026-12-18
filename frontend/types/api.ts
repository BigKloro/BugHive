// Typed mirror of the FastAPI backend contract (backend/app/main.py + core/db.py + signoff/generator.py).

export type ProviderId = "claude_code" | "agy";

export interface ModelPairing {
  provider: ProviderId;
  worker_model: string;
  reviewer_model: string;
  browser_model: string;
  signoff_model: string;
}

export type RoleModelKey = Exclude<keyof ModelPairing, "provider">;

export interface ModelOption {
  id: string;
  label: string;
}

export interface ProviderInfo {
  id: ProviderId;
  label: string;
  available: boolean;
  default_models: Record<RoleModelKey, string>;
  models: ModelOption[];
}

export interface ProviderCatalog {
  default_pairing: ModelPairing;
  providers: ProviderInfo[];
}

export interface GoogleSheetsStatus {
  configured: boolean;
  connected: boolean;
  mode: "oauth" | "service_account" | null;
  can_import?: boolean;
}

export type ExecutionMode = "ui" | "ui_db" | "db_only" | "api_only";
export type DbEngine = "sqlite" | "postgresql" | "mssql" | "mysql";
export type DbAssertionType = "row_count" | "field_equals" | "field_contains" | "not_null" | "no_rows";
export type DbCompareOperator = "==" | "!=" | ">=" | "<=" | ">" | "<";

export interface DbCheckSpec {
  id?: string;
  label: string;
  query: string;
  params_template: Record<string, string>;
  assertion_type: DbAssertionType;
  column?: string | null;
  operator: DbCompareOperator;
  expected?: string | null;
}

export interface DbCheckResult {
  check_id: string;
  label: string;
  query: string;
  passed: boolean;
  engine: DbEngine | null;
  row_count: number;
  columns: string[];
  sample_rows: Record<string, unknown>[];
  expected_summary: string;
  actual_summary: string;
  error: string | null;
  duration_ms: number;
}

export type ApiMethodFilter = "ANY" | "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
export type ApiJsonOperator = "equals" | "contains" | "exists" | "not_exists" | "not_null";

export interface ApiLogEntry {
  step_number: number;
  method: string;
  path: string;
  status: number;
  ok: boolean;
  duration_ms: number;
  resource_type: string;
  content_type: string;
  request_excerpt: string | null;
  response_excerpt: string | null;
  timestamp: string;
}

export interface ApiCheckSpec {
  id?: string;
  label: string;
  method: ApiMethodFilter;
  path_pattern: string;
  expected_status?: number | null;
  json_path?: string | null;
  operator: ApiJsonOperator;
  expected_value?: string | null;
  // api_only request fields
  headers?: Record<string, string>;
  query_params?: Record<string, string>;
  json_body?: unknown;
}

export interface ApiCheckResult {
  check_id: string;
  label: string;
  passed: boolean;
  matched_method: string | null;
  matched_path: string | null;
  matched_status: number | null;
  matched_step: number | null;
  expected_summary: string;
  actual_summary: string;
  error: string | null;
}

export interface DbProfilePublic {
  name: string;
  engine: DbEngine;
  masked_target: string;
}

export interface DbConnectionTestResult {
  ok: boolean;
  engine: DbEngine | null;
  masked_target: string;
  latency_ms: number;
  detail: string;
}

export interface HealthResponse {
  status: string;
  providers: Record<ProviderId, boolean>;
  /** null = local Qdrant store unavailable */
  qdrant_points: number | null;
  default_pairing: ModelPairing;
  jira: boolean;
  google_sheets: GoogleSheetsStatus;
  db_profiles?: DbProfilePublic[];
}

// ---- Runs ----

export type Preset = "saucedemo" | "practicesoftwaretesting" | "uitestingplayground" | "custom";
export type RunStatus = "draft" | "generating" | "planned" | "executing" | "completed" | "signed_off";
export type Severity = "critical" | "high" | "medium" | "low";
/** "happy_path" | "edge_boundary" | "negative_auth" from the swarm, "manual" for human-added cases, "imported" for spreadsheet imports. */
export type Dimension = string;
export type Verdict = "GO" | "CONDITIONAL_GO" | "NO_GO";

export interface RunSummary {
  id: string;
  title: string;
  target_url: string;
  preset: Preset;
  status: RunStatus;
  model_pairing: ModelPairing;
  verdict: Verdict | null;
  test_case_count: number;
  passed_count: number;
  failed_count: number;
  blocked_count: number;
  created_at: string;
  updated_at: string;
}

export interface Requirement {
  req_id: string;
  title: string;
  source: "pasted" | "rag";
  version: string;
  excerpt: string;
  score: number | null;
}

export interface TestCase {
  id: string;
  test_id: string;
  dimension: Dimension;
  category?: string;
  title: string;
  severity: Severity;
  persona: string;
  preconditions: string;
  navigation_goal: string;
  expected_observable_assertion: string;
  source_req_ids: string[];
  approved: boolean;
  review_note: string;
  execution_mode?: ExecutionMode;
  db_checks?: DbCheckSpec[];
  api_checks?: ApiCheckSpec[];
}

/** Test case as sent to PUT /test-cases (omit id/test_id for new manual rows). */
export type TestCaseInput = Omit<TestCase, "id" | "test_id"> & { id?: string; test_id?: string };

export type ActionType =
  | "navigate"
  | "click"
  | "dblclick"
  | "fill"
  | "fill_form"
  | "clear"
  | "select"
  | "press_key"
  | "wait"
  | "scroll"
  | "go_back"
  | "reset_session"
  | "finish";
export type BrowserOutcome = "in_progress" | "test_passed" | "bug_detected" | "agent_blocked";
export type FinalOutcome = Exclude<BrowserOutcome, "in_progress">;

export interface StepRecord {
  step: number;
  url: string;
  action: ActionType;
  target: string | null;
  thought: string;
  goal_progress?: string | null;
  deviation_note?: string | null;
  outcome: BrowserOutcome;
  screenshot_path: string | null;
  duration_ms: number;
  warning: string | null;
}

/** LLM spend aggregated from CLI usage blocks (cost is the API-equivalent figure the CLI reports). */
export interface TokenUsage {
  calls: number;
  input_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export type UsagePhase = "generate" | "execute" | "signoff" | "flow_analysis";

export interface Execution {
  id: string;
  test_case_id: string;
  test_id: string;
  worker_name: string;
  outcome: FinalOutcome;
  failure_reason: string | null;
  steps_taken: number;
  max_steps: number;
  duration_ms: number;
  evidence_summary: string;
  console_errors: string[];
  trajectory: StepRecord[];
  final_screenshot_path: string | null;
  deviation_notes?: string[];
  network_summary?: string[];
  blocker_action_needed?: string | null;
  db_check_results?: DbCheckResult[];
  api_logs?: ApiLogEntry[];
  api_check_results?: ApiCheckResult[];
  captured_vars?: Record<string, string>;
  token_usage?: Partial<TokenUsage>;
  started_at: string;
  completed_at: string | null;
}

export interface SignOffCounts {
  total_cases: number;
  approved_cases: number;
  executed: number;
  passed: number;
  failed: number;
  blocked: number;
  skipped: number;
  pass_rate: number;
}

export type RtmStatus = "PASSED" | "FAILED" | "BLOCKED" | "NOT_RUN";

export interface RtmRow {
  req_id: string;
  title: string;
  test_ids: string[];
  status: RtmStatus;
}

export interface Defect {
  test_id: string;
  title: string;
  severity: Severity;
  persona: string;
  evidence_summary: string;
  repro_steps: string[];
  console_errors: string[];
  screenshot_path: string | null;
  db_check_results?: DbCheckResult[];
  api_check_results?: ApiCheckResult[];
  api_errors?: ApiLogEntry[];
}

export interface CoverageGap {
  test_id: string;
  title: string;
  severity: Severity;
  reason: string;
}

export interface SignOffReport {
  verdict: Verdict;
  verdict_reason: string;
  counts: SignOffCounts;
  rtm: RtmRow[];
  defects: Defect[];
  coverage_gaps: CoverageGap[];
  executive_summary: string[];
  release_recommendation_note: string;
  llm_used: boolean;
  generated_at: string;
  markdown_report: string;
}

export type SpecNoteKind = "assumption" | "ambiguity" | "correction" | "source";

export interface SpecNote {
  kind: SpecNoteKind;
  label: string;
  detail: string;
}

export interface JiraIssueResponse {
  story_key: string;
  story_title: string;
  story_url: string;
  markdown_spec: string;
  warnings: string[];
}

export interface PdfImportResponse {
  title: string;
  filename: string;
  page_count: number;
  image_count: number;
  char_count: number;
  markdown: string;
  detected_req_ids: string[];
  warnings: string[];
}

export interface ExportMeta {
  project_name: string;
  project_no: string;
  created_by: string;
}

export interface GoogleSheetsExportResponse {
  spreadsheet_id: string;
  url: string;
  title: string;
}

export interface DriveFileItem {
  id: string;
  name: string;
  mime_type: string;
  modified_time: string;
  web_view_link: string | null;
}

export interface DriveFilesResponse {
  files: DriveFileItem[];
}

export type ImportField =
  | "test_id"
  | "title"
  | "navigation_goal"
  | "expected_observable_assertion"
  | "preconditions"
  | "severity"
  | "dimension"
  | "persona"
  | "source_req_ids"
  | "status"
  | "review_note"
  | "execution_mode"
  | "db_query"
  | "db_expected"
  | "api_check"
  | "api_request";

export interface FixtureInfo {
  name: string;
  size: number;
}

export type AutomabilityTag = "ui_ready" | "needs_db" | "multi_role" | "manual_review";

export interface CaseTriageItem {
  test_case_id: string;
  test_id: string;
  automability: AutomabilityTag;
  reason: string;
}

export interface TestFlow {
  id: string;
  name: string;
  description: string;
  recommended_order: number;
  test_case_ids: string[];
  test_ids: string[];
  dependency_notes: string;
  automability_counts: Record<string, number>;
}

export interface FlowAnalysisResult {
  fingerprint: string;
  provider: string;
  model: string;
  analyzed_at: string;
  estimated_calls: number;
  chunk_count: number;
  summary: string;
  flows: TestFlow[];
  case_triage: Record<string, CaseTriageItem>;
}

export interface FlowEstimate {
  approved_count: number;
  chunk_count: number;
  estimated_calls: number;
  estimated_prompt_chars: number;
  provider: ProviderId;
  model: string;
  fingerprint: string;
  has_cached: boolean;
  is_stale: boolean;
  disclaimer: string;
}

export interface ImportPreviewCase {
  row_number: number;
  test_id: string;
  dimension: Dimension;
  category?: string;
  title: string;
  severity: Severity;
  persona: string;
  preconditions: string;
  navigation_goal: string;
  expected_observable_assertion: string;
  source_req_ids: string[];
  approved: boolean;
  imported_status?: string;
  review_note: string;
  execution_mode?: ExecutionMode;
  db_checks?: DbCheckSpec[];
  api_checks?: ApiCheckSpec[];
  valid: boolean;
  issues: string[];
}

export interface ImportStats {
  total_rows: number;
  valid_count: number;
  invalid_count: number;
  approved_count: number;
  skipped_count: number;
}

export interface ImportPreviewResponse {
  source_type: "excel" | "csv" | "google_drive";
  source_name: string;
  source_url: string | null;
  auth_mode: "oauth" | "service_account" | "public_link" | null;
  available_sheets: string[];
  selected_sheet: string;
  header_row: number;
  detected_headers: string[];
  column_mapping: Record<string, string | null>;
  test_cases: ImportPreviewCase[];
  requirements: Requirement[];
  warnings: string[];
  stats: ImportStats;
}

export interface DriveImportPreviewRequest {
  url_or_id: string;
  sheet_name?: string | null;
  column_mapping?: Record<string, string | null> | null;
}

export interface ImportCommitRequest {
  mode: "replace" | "append";
  test_cases: TestCaseInput[];
  requirements?: Requirement[];
  source_note?: SpecNote | null;
}

export interface Run {
  id: string;
  title: string;
  target_url: string;
  preset: Preset;
  extra_allowed_hosts: string[];
  pasted_spec: string;
  use_rag: boolean;
  feature_query: string;
  persona: string;
  model_pairing: ModelPairing;
  status: RunStatus;
  requirements: Requirement[];
  spec_notes: SpecNote[];
  swarm_events: StreamEvent[];
  signoff: SignOffReport | null;
  flow_analysis?: FlowAnalysisResult | null;
  token_usage?: Partial<Record<UsagePhase, TokenUsage>>;
  test_cases: TestCase[];
  executions: Execution[];
  created_at: string;
  updated_at: string;
}

export interface CreateRunRequest {
  title: string;
  preset: Preset;
  target_url?: string;
  extra_allowed_hosts: string[];
  pasted_spec: string;
  use_rag: boolean;
  feature_query: string;
  persona: string;
  model_pairing: ModelPairing;
  spec_notes?: SpecNote[];
}

export type RunUpdate = Partial<CreateRunRequest>;

export interface ExecuteRequest {
  test_case_ids?: string[];
  concurrency: 1 | 2 | 3;
  execution_order?: "parallel" | "sequential";
  stop_on_failure?: boolean;
  headless: boolean;
  readonly_mode?: boolean;
  max_steps?: number;
  ignore_https_errors?: boolean;
  full_page_screenshots?: boolean;
  mask_pii_screenshots?: boolean;
  mask_username?: boolean;
  login_username?: string;
  login_password?: string;
  role_credentials?: { role: string; username: string; password: string }[];
  db_profile?: string;
  db_dsn?: string;
  api_token?: string;
}

// ---- Knowledge base ----

export type RetrievalMode = "dense_only" | "hybrid_rrf" | "hybrid_rerank";

export interface IngestDemoResponse {
  docs_indexed: number;
  chunks_indexed: number;
  collection: string;
  elapsed_ms: number;
  corpus_generated: boolean;
}

export interface SpecUploadRequest {
  doc_id: string;
  title: string;
  feature_area: string;
  version: string;
  content: string;
}

export interface SpecUploadResponse {
  doc_id: string;
  chunks_indexed: number;
  collection: string;
  elapsed_ms: number;
}

export interface SearchRequest {
  query: string;
  mode: RetrievalMode;
  top_k: number;
}

export interface RetrievedChunk {
  chunk_id: string;
  doc_id: string;
  title: string;
  doc_type: string;
  feature_area: string;
  version: string;
  status: string;
  heading: string;
  text: string;
  score: number;
  rrf_rank: number;
  rerank_score: number | null;
}

export interface SearchResponse {
  query: string;
  mode: RetrievalMode;
  chunks: RetrievedChunk[];
  latency_ms: Record<string, number>;
}

// ---- SSE events ----

export type AgentStatus = "waiting" | "working" | "revising" | "done" | "failed";

export interface AgentStatusData {
  agent: string;
  role: string;
  model: string;
  status: AgentStatus;
  detail: string;
  timestamp: string;
  latency_ms?: number;
}

export interface SwarmMessageData {
  sender: string;
  recipient: string;
  kind: string;
  text: string;
  timestamp: string;
}

export interface SwarmCompletedData {
  run_id: string;
  requirements: Requirement[];
  test_cases: TestCase[];
  verdicts: Record<string, ReviewVerdict>;
  timestamp: string;
}

export interface ReviewVerdict {
  dimension: string;
  passed: boolean;
  feedback: string;
  issues: string[];
  attempt_evaluated: number;
}

export interface BrowserStartedData {
  run_id: string;
  test_case_id: string;
  test_id: string;
  worker_name: string;
  persona: string;
  start_url: string;
  allowed_hosts: string[];
  max_steps: number;
}

export interface BrowserStepData extends StepRecord {
  run_id: string;
  test_case_id: string;
  test_id: string;
  worker_name: string;
  max_steps?: number;
}

export interface BrowserCompletedData {
  run_id: string;
  test_case_id: string;
  test_id: string;
  worker_name: string;
  persona: string;
  outcome: FinalOutcome;
  failure_reason: string | null;
  steps_taken: number;
  max_steps: number;
  evidence_summary: string;
  console_errors: string[];
  trajectory: StepRecord[];
  duration_ms: number;
  final_screenshot_path: string | null;
  deviation_notes?: string[];
  network_summary?: string[];
  blocker_action_needed?: string | null;
  db_check_results?: DbCheckResult[];
  api_logs?: ApiLogEntry[];
  api_check_results?: ApiCheckResult[];
  captured_vars?: Record<string, string>;
  token_usage?: Partial<TokenUsage>;
}

export interface SiteMemoryNote {
  note: string;
  hits: number;
  updated_at: string;
}

export interface SiteMemoryOrigin {
  origin: string;
  notes: SiteMemoryNote[];
}

export interface SiteMemoryResponse {
  origins: SiteMemoryOrigin[];
}

export interface ErrorData {
  detail: string;
}

export interface ExecutionCompletedData {
  run_id: string;
  status: RunStatus;
  executed: number;
}

export interface SignoffCompletedData {
  run_id: string;
  verdict: Verdict;
}

export type StreamEvent =
  | { event: "swarm.agent_status"; data: AgentStatusData }
  | { event: "swarm.message"; data: SwarmMessageData }
  | { event: "swarm.completed"; data: SwarmCompletedData }
  | { event: "browser.started"; data: BrowserStartedData }
  | { event: "browser.step_completed"; data: BrowserStepData }
  | { event: "browser.completed"; data: BrowserCompletedData }
  | { event: "signoff.completed"; data: SignoffCompletedData }
  | { event: "execution.completed"; data: ExecutionCompletedData }
  | { event: "error"; data: ErrorData };

export type StreamEventName = StreamEvent["event"];
