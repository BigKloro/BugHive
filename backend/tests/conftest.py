"""Shared pytest setup: keep every test offline (no Hugging Face downloads)."""

import os

os.environ.setdefault("HF_HUB_OFFLINE", "1")
