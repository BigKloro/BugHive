"""Shared pytest setup: keep every test offline (no Hugging Face downloads)."""

import os

os.environ.setdefault("HF_HUB_OFFLINE", "1")
# A developer's .env must not switch the access guard into token mode during tests.
os.environ["BUGHIVE_API_TOKEN"] = ""
os.environ["BUGHIVE_EXTRA_ORIGINS"] = ""
