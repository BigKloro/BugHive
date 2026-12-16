"""Local-first application configuration for BugHive (zero Docker, zero API keys)."""

from __future__ import annotations

import json
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.db_verify.guardrails import DbGuardrailError, detect_db_engine, mask_dsn

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DB_PROFILE_ENV_RE = re.compile(r"^DB_PROFILE_([A-Za-z0-9_-]+)_URL$")

CLIProvider = Literal["claude_code", "agy"]
ModelRole = Literal["worker", "reviewer", "browser", "signoff"]
PresetId = Literal["saucedemo", "practicesoftwaretesting", "uitestingplayground", "custom"]

_CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
# "model:effort" ids become `--model model --effort effort`; a bare id keeps the CLI default effort.
CLAUDE_CODE_MODELS: tuple[dict[str, str], ...] = (
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5 (Default effort)"},
    *({"id": f"claude-sonnet-5-5:{e}", "label": f"Claude Sonnet 5.5 ({e.capitalize()})"} for e in _CLAUDE_EFFORTS),
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5 (Default effort)"},
    *({"id": f"claude-opus-5-5:{e}", "label": f"Claude Opus 5.5 ({e.capitalize()})"} for e in _CLAUDE_EFFORTS),
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5 (Fast)"},
)

# ponytail: copied from `agy models`; re-sync by hand when Antigravity adds models.
AGY_FALLBACK_MODELS: tuple[dict[str, str], ...] = (
    {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
    {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
    {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
    {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
    {"id": "gemini-4-carbon-low", "label": "Gemini 4 Carbon (Low)"},
    {"id": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
    {"id": "gemini-4-carbon-high", "label": "Gemini 4 Carbon (High)"},
    {"id": "gemini-4-hydrogen-low", "label": "Gemini 4 Hydrogen (Low)"},
    {"id": "gemini-4-hydrogen-medium", "label": "Gemini 4 Hydrogen (Medium)"},
    {"id": "gemini-4-hydrogen-high", "label": "Gemini 4 Hydrogen (High)"},
    {"id": "gemini-4-hydrogen-xhigh", "label": "Gemini 4 Hydrogen (XHigh)"},
    {"id": "gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon)"},
    {"id": "gemini-pro-orchestrator", "label": "Orchestrator (Carbon)"},
    {"id": "gemini-pro-orchestrator-argon", "label": "Orchestrator (Argon)"},
    {"id": "claude-opus-5-5-low", "label": "Claude Opus 5.5 (Low)"},
    {"id": "claude-opus-5-5-medium", "label": "Claude Opus 5.5 (Medium)"},
    {"id": "claude-opus-5-5-high", "label": "Claude Opus 5.5 (High)"},
    {"id": "claude-sonnet-5-5-low", "label": "Claude Sonnet 5.5 (Low)"},
    {"id": "claude-sonnet-5-5-medium", "label": "Claude Sonnet 5.5 (Medium)"},
    {"id": "claude-sonnet-5-5-high", "label": "Claude Sonnet 5.5 (High)"},
)


class ModelPairingConfig(BaseModel):
    """Per-run configurable CLI provider and model pairing across QA roles."""

    provider: CLIProvider = "claude_code"
    worker_model: str = "claude-sonnet-5-5:medium"
    reviewer_model: str = "claude-opus-5-5:high"
    browser_model: str = "claude-sonnet-5-5:medium"
    signoff_model: str = "claude-sonnet-5-5:low"

    def model_for_role(self, role: ModelRole) -> str:
        if role == "worker":
            return self.worker_model
        if role == "reviewer":
            return self.reviewer_model
        if role == "browser":
            return self.browser_model
        return self.signoff_model


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,  # a bad secret must not be printed in the startup error
    )

    llm_provider: CLIProvider = "claude_code"
    worker_model: str = "claude-sonnet-5-5:medium"
    reviewer_model: str = "claude-opus-5-5:high"
    browser_model: str = "claude-sonnet-5-5:medium"
    signoff_model: str = "claude-sonnet-5-5:low"

    qdrant_local_path: str = "storage/qdrant_local"
    qdrant_collection: str = "qa_copilot_specs"
    dense_embed_model: str = "BAAI/bge-small-en-v1.5"
    sparse_embed_model: str = "Qdrant/bm25"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    fastembed_cache_path: str = ".fastembed_cache"

    sqlite_db_path: str = "storage/qa_copilot.sqlite"

    saucedemo_base_url: str = "https://www.saucedemo.com"
    practicesoftwaretesting_base_url: str = "https://practicesoftwaretesting.com"
    uitestingplayground_base_url: str = "http://uitestingplayground.com"

    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: str = ""

    google_oauth_client_secrets: str = ""
    google_service_account_file: str = ""
    google_drive_folder_id: str = ""
    google_token_path: str = "storage/google_token.json"

    db_profiles_json: str = ""

    # Comma-separated extra origins (e.g. dev tunnel URLs) allowed by CORS and as API hosts.
    bughive_extra_origins: str = ""
    # When set, every API request needs `Authorization: Bearer <token>`.
    bughive_api_token: SecretStr = SecretStr("")

    @field_validator("bughive_api_token")
    @classmethod
    def _strong_token(cls, v: SecretStr) -> SecretStr:
        token = v.get_secret_value().strip()
        if token and (len(token) < 24 or not token.isascii()):
            raise ValueError("BUGHIVE_API_TOKEN must be at least 24 ASCII characters")
        return SecretStr(token)

    @property
    def extra_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.bughive_extra_origins.split(",") if o.strip()]

    @property
    def jira_enabled(self) -> bool:
        return bool(
            self.jira_base_url.strip()
            and self.jira_email.strip()
            and self.jira_api_token.strip()
        )

    @property
    def resolved_google_token_path(self) -> Path:
        path = Path(self.google_token_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT

    @property
    def artifacts_dir(self) -> Path:
        return PROJECT_ROOT / "artifacts"

    @property
    def corpus_dir(self) -> Path:
        return PROJECT_ROOT / "data" / "corpus"

    @property
    def resolved_qdrant_local_path(self) -> Path:
        path = Path(self.qdrant_local_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def fastembed_cache_dir(self) -> Path:
        path = Path(self.fastembed_cache_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def resolved_sqlite_db_path(self) -> Path:
        path = Path(self.sqlite_db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    def default_model_pairing(self) -> ModelPairingConfig:
        return ModelPairingConfig(
            provider=self.llm_provider,
            worker_model=self.worker_model,
            reviewer_model=self.reviewer_model,
            browser_model=self.browser_model,
            signoff_model=self.signoff_model,
        )

    def get_db_profiles_map(self) -> dict[str, str]:
        """Return `{profile_name: dsn}` merged from `DB_PROFILES_JSON`, `.env`, and env vars."""
        profiles: dict[str, str] = {}

        raw_json = (self.db_profiles_json or "").strip()
        if raw_json:
            try:
                parsed = json.loads(raw_json)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                for key, value in parsed.items():
                    if isinstance(key, str) and isinstance(value, str):
                        name = key.strip().lower()
                        dsn = value.strip()
                        if name and dsn:
                            profiles[name] = dsn

        env_file_path = PROJECT_ROOT / ".env"
        if env_file_path.is_file():
            for key, value in dotenv_values(env_file_path).items():
                if key in os.environ or not isinstance(value, str):
                    continue
                match = _DB_PROFILE_ENV_RE.match(key)
                if match and value.strip():
                    profiles[match.group(1).lower()] = value.strip()

        for key, value in os.environ.items():
            match = _DB_PROFILE_ENV_RE.match(key)
            if match and value.strip():
                profiles[match.group(1).lower()] = value.strip()

        return profiles

    def list_db_profiles_public(self) -> list[dict[str, str]]:
        """Return sorted public DB profile summaries (never exposing credentials)."""
        items: list[dict[str, str]] = []
        for name, dsn in sorted(self.get_db_profiles_map().items()):
            try:
                engine = detect_db_engine(dsn)
            except DbGuardrailError:
                continue
            items.append(
                {
                    "name": name,
                    "engine": engine,
                    "masked_target": mask_dsn(dsn),
                }
            )
        return items


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def get_demo_presets(settings: Settings | None = None) -> dict[str, dict[str, object]]:
    """Return built-in demo target presets with required API/CDN hosts and personas."""
    cfg = settings or get_settings()
    return {
        "saucedemo": {
            "label": "SauceDemo (SwagLabs)",
            "url": cfg.saucedemo_base_url,
            "extra_allowed_hosts": [],
            "default_persona": "standard_user",
            "personas": [
                "standard_user",
                "locked_out_user",
                "problem_user",
                "error_user",
                "performance_glitch_user",
            ],
        },
        "practicesoftwaretesting": {
            "label": "Practice Software Testing (Toolshop)",
            "url": cfg.practicesoftwaretesting_base_url,
            "extra_allowed_hosts": ["api.practicesoftwaretesting.com"],
            "default_persona": "customer@practicesoftwaretesting.com",
            "personas": [
                "customer@practicesoftwaretesting.com",
                "customer2@practicesoftwaretesting.com",
                "admin@practicesoftwaretesting.com",
                "guest",
            ],
        },
        "uitestingplayground": {
            "label": "UI Testing Playground",
            "url": cfg.uitestingplayground_base_url,
            "extra_allowed_hosts": [
                "code.jquery.com",
                "cdnjs.cloudflare.com",
                "maxcdn.bootstrapcdn.com",
            ],
            "default_persona": "default_user",
            "personas": ["default_user"],
        },
    }


def is_provider_available(provider: CLIProvider) -> bool:
    """Return True if the selected local subscription CLI is installed on PATH."""
    exe = "claude" if provider == "claude_code" else "agy"
    return shutil.which(exe) is not None


def get_provider_catalog(settings: Settings | None = None) -> dict[str, object]:
    """Return installed local CLI providers, available model options, and defaults."""
    cfg = settings or get_settings()
    return {
        "default_pairing": cfg.default_model_pairing().model_dump(mode="json"),
        "providers": [
            {
                "id": "claude_code",
                "label": "Claude Code CLI (claude -p)",
                "available": is_provider_available("claude_code"),
                "default_models": {
                    "worker_model": "claude-sonnet-5-5:medium",
                    "reviewer_model": "claude-opus-5-5:high",
                    "browser_model": "claude-sonnet-5-5:medium",
                    "signoff_model": "claude-sonnet-5-5:low",
                },
                "models": list(CLAUDE_CODE_MODELS),
            },
            {
                "id": "agy",
                "label": "Antigravity CLI (agy -p)",
                "available": is_provider_available("agy"),
                "default_models": {
                    "worker_model": "gemini-4-neon-high",
                    "reviewer_model": "gemini-4-neon-high",
                    "browser_model": "gemini-4-hydrogen-medium",
                    "signoff_model": "gemini-4-neon-medium",
                },
                "models": list(AGY_FALLBACK_MODELS),
            },
        ],
    }
