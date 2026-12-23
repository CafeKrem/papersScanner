"""Paths and API keys. Keys come from the environment or the project's .env, never from code."""
from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

HOME = Path(os.environ.get("PAPERS_SCANNER_HOME") or Path(__file__).resolve().parents[2])
load_dotenv(HOME / ".env")

PROFILE_DIR = HOME / "profiles"
DATA_DIR = HOME / "data"
REPORT_DIR = HOME / "reports"
DB_PATH = DATA_DIR / "papers.db"


def openalex_key() -> str | None:
    return (os.environ.get("OPENALEX_API_KEY") or "").strip() or None


def serpapi_key() -> str | None:
    return (os.environ.get("SERPAPI_API_KEY") or "").strip() or None


def _positive(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name) or default))
    except ValueError:
        return default


def serpapi_monthly_limit() -> int:
    return _positive("SERPAPI_MONTHLY_LIMIT", 250)


def serpapi_run_limit() -> int:
    return _positive("SERPAPI_RUN_LIMIT", 10)


def redact(text: object) -> str:
    """Strip API keys from a message before it is shown or logged."""
    out = str(text)
    for key in (openalex_key(), serpapi_key()):
        if key:
            out = out.replace(key, "***")
    return re.sub(r"(api_key=)[^&\s]+", r"\1***", out)
