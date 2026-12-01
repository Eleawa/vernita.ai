"""Application configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Runtime settings, overridable with environment variables."""

    max_upload_bytes: int = _int_env("CV_MAX_UPLOAD_BYTES", 8 * 1024 * 1024)
    max_text_chars: int = _int_env("CV_MAX_TEXT_CHARS", 200_000)
    resume_threshold: float = _float_env("CV_RESUME_THRESHOLD", 0.42)
    max_highlights_per_role: int = _int_env("CV_MAX_HIGHLIGHTS_PER_ROLE", 30)


settings = Settings()
