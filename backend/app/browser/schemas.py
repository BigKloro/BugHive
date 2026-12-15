"""Pydantic v2 contracts for the generalized Playwright Browser Agent."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import ModelPairingConfig

ActionType = Literal[
    "navigate",
    "click",
    "dblclick",
    "fill",
    "type_text",
    "upload_file",
    "fill_form",
    "clear",
    "select",
    "press_key",
    "wait",
    "scroll",
    "go_back",
    "reset_session",
    "finish",
]
BrowserOutcome = Literal["in_progress", "test_passed", "bug_detected", "agent_blocked"]
FinalBrowserOutcome = Literal["test_passed", "bug_detected", "agent_blocked"]
FailureReason = Literal[
    "max_steps_exceeded",
    "loop_detected",
    "host_blocked",
    "payment_blocked",
    "selector_error",
    "timeout",
    "navigation_error",
    "premature_verdict",
    "precondition_unmet",
    "llm_error",
    "db_connection_error",
    "db_query_blocked",
    "session_collision",
    "api_request_error",
]


class InteractiveElement(BaseModel):
    """Distilled visible interactive element tagged with data-qa-agent-id."""

    element_id: int = Field(..., ge=1)
    tag: str
    input_type: str | None = None
    dom_id: str | None = None
    data_test: str | None = None
    name: str | None = None
    placeholder: str | None = None
    aria_label: str | None = None
    text: str = ""
    value: str = ""
    options: list[dict[str, str]] = Field(default_factory=list)
    card_context: str | None = None
    bbox: dict[str, float] | None = None
    disabled: bool = False
    readonly: bool = False
    checked: bool | None = None
    validation_message: str | None = None


class NetworkEvent(BaseModel):
    """Compact path-only HTTP response summary observed during a browser run."""

    method: str
    path: str
    status: int
    ok: bool


class FormFieldInput(BaseModel):
    """Single element/value pair used inside a batched `fill_form` action."""

    element_id: int = Field(..., ge=1)
    text_value: str = ""


class PageSnapshot(BaseModel):
    """Prompt-safe DOM observation captured at the start of each Observe step."""

    url: str
    url_path: str
    title: str = ""
    dom_hash: str
    elements: list[InteractiveElement] = Field(default_factory=list)
    headings: list[str] = Field(default_factory=list)
    visible_banners: list[str] = Field(default_factory=list)
    visible_text_excerpt: str = ""
    cart_badge: str | None = None
    inventory_summary: list[dict[str, str]] = Field(default_factory=list)
    summary_totals: dict[str, str] = Field(default_factory=dict)
    console_errors: list[str] = Field(default_factory=list)
    recent_network: list[NetworkEvent] = Field(default_factory=list)
    non_get_request_count: int = 0
    loading_indicators: list[str] = Field(default_factory=list)
    untrusted_prompt_view: str = ""


class BrowserDecision(BaseModel):
    """Structured decision emitted by the browser LLM on every step."""

    thought: str = Field(..., min_length=1)
    action: ActionType
    element_id: int | None = None
    text_value: str | None = None
    fields: list[FormFieldInput] = Field(default_factory=list)
    goal_progress: str | None = None
    deviation_note: str | None = None
    blocker_action_needed: str | None = None
    outcome: BrowserOutcome = "in_progress"
    evidence_summary: str | None = None
    # On finish: short non-secret identifiers created by this test (e.g. record_id) for later tests.
    captured_vars: dict[str, str] = Field(default_factory=dict)


class StepRecord(BaseModel):
    """One recorded step in a browser execution trajectory."""

    step: int = Field(..., ge=1)
    url: str
    action: ActionType
    target: str | None = None
    thought: str
    goal_progress: str | None = None
    deviation_note: str | None = None
    outcome: BrowserOutcome
    screenshot_path: str | None = None
    duration_ms: float = 0.0
    warning: str | None = None


class RoleCredential(BaseModel):
    """Runtime-only login for one role/persona; the password never leaves process memory."""

    role: str = Field(..., min_length=1, max_length=60)
    username: str = Field(..., min_length=1, max_length=200)
    password: str = Field(default="", repr=False, exclude=True)


class BrowserRunRequest(BaseModel):
    """Execution input for running a single test case on any target URL."""

    test_case_id: str = ""
    test_id: str = "TC-01"
    title: str = ""
    persona: str = "default_user"
    navigation_goal: str = Field(..., min_length=5)
    expected_observable_assertion: str = Field(..., min_length=5)
    preconditions: str = ""
    start_url: str = Field(..., min_length=4)
    extra_allowed_hosts: list[str] = Field(default_factory=list)
    max_steps: int = Field(default=15, ge=1, le=40)
    headless: bool = True
    readonly_mode: bool = False
    ignore_https_errors: bool = False
    full_page_screenshots: bool = False
    # Opt-in (default off): blur passwords + PII-labelled fields while a screenshot is taken.
    mask_pii_screenshots: bool = False
    # Host path of staged upload fixtures; only bare filenames ever reach the LLM.
    fixtures_dir: str | None = Field(default=None, exclude=True)
    save_screenshots: bool = True
    worker_name: str = "browser-runner-1"
    model_pairing: ModelPairingConfig = Field(default_factory=ModelPairingConfig)
    site_memory_notes: list[str] = Field(default_factory=list)
    # Sequential flows: sanitized captured_vars from earlier tests in the same execution.
    upstream_context: dict[str, str] = Field(default_factory=dict)
    # Transient runtime-only credentials (never persisted to SQLite or sent to LLMs)
    login_username: str | None = None
    login_password: str | None = Field(default=None, repr=False, exclude=True)
    role_credentials: list[RoleCredential] = Field(default_factory=list, repr=False, exclude=True)

    @classmethod
    def from_test_case(
        cls,
        tc: dict[str, Any],
        *,
        start_url: str,
        extra_allowed_hosts: list[str] | None = None,
        headless: bool = True,
        readonly_mode: bool = False,
        ignore_https_errors: bool = False,
        full_page_screenshots: bool = False,
        mask_pii_screenshots: bool = False,
        fixtures_dir: str | None = None,
        max_steps: int = 15,
        worker_name: str = "browser-runner-1",
        model_pairing: ModelPairingConfig | None = None,
        login_username: str | None = None,
        login_password: str | None = None,
        role_credentials: list[RoleCredential] | None = None,
    ) -> BrowserRunRequest:
        return cls(
            test_case_id=str(tc.get("id", "")),
            test_id=str(tc.get("test_id", "TC-01")),
            title=str(tc.get("title", "")),
            persona=str(tc.get("persona", "default_user")),
            preconditions=str(tc.get("preconditions", "")),
            navigation_goal=str(tc["navigation_goal"]),
            expected_observable_assertion=str(tc["expected_observable_assertion"]),
            start_url=start_url,
            extra_allowed_hosts=list(extra_allowed_hosts or []),
            max_steps=max(1, min(max_steps, 40)),
            headless=headless,
            readonly_mode=readonly_mode,
            ignore_https_errors=ignore_https_errors,
            full_page_screenshots=full_page_screenshots,
            mask_pii_screenshots=mask_pii_screenshots,
            fixtures_dir=fixtures_dir,
            worker_name=worker_name,
            model_pairing=model_pairing or ModelPairingConfig(),
            login_username=login_username,
            login_password=login_password,
            role_credentials=list(role_credentials or []),
        )


class BrowserRunResult(BaseModel):
    """Final structured execution outcome and evidence for one test case."""

    run_id: str
    test_case_id: str = ""
    test_id: str
    worker_name: str = "browser-runner-1"
    persona: str
    outcome: FinalBrowserOutcome
    failure_reason: FailureReason | None = None
    steps_taken: int = Field(..., ge=0)
    max_steps: int = Field(..., ge=1, le=40)
    evidence_summary: str
    console_errors: list[str] = Field(default_factory=list)
    trajectory: list[StepRecord] = Field(default_factory=list)
    duration_ms: float = 0.0
    final_screenshot_path: str | None = None
    deviation_notes: list[str] = Field(default_factory=list)
    network_summary: list[str] = Field(default_factory=list)
    blocker_action_needed: str | None = None
    learned_site_notes: list[str] = Field(default_factory=list)
    db_check_results: list[dict[str, Any]] = Field(default_factory=list)
    api_logs: list[dict[str, Any]] = Field(default_factory=list)
    api_check_results: list[dict[str, Any]] = Field(default_factory=list)
    captured_vars: dict[str, str] = Field(default_factory=dict)
    token_usage: dict[str, Any] = Field(default_factory=dict)  # app.core.usage.TokenUsage dump
