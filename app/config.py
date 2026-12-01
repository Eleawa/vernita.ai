"""Application configuration driven by environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Runtime settings for Vernita."""

    # Paths
    project_root: Path = PROJECT_ROOT
    cv_extractor_dir: Path = Path(
        os.getenv("VERNITA_CV_EXTRACTOR_DIR", str(PROJECT_ROOT / "cv-insight-extractor"))
    )
    data_dir: Path = Path(os.getenv("VERNITA_DATA_DIR", str(PROJECT_ROOT / "data")))

    # Optional external CV extractor URL; if empty, invokes local cv-insight-extractor
    cv_extractor_url: str = os.getenv("CV_EXTRACTOR_URL", "").strip().rstrip("/")

    # LFM3-Omni-2B GGUF server (llama.cpp `llama serve`)
    llama_server_url: str = (
        os.getenv("VERNITA_LLAMA_SERVER_URL")
        or os.getenv("LLAMA_SERVER_URL")
        or "http://127.0.0.1:8080"
    ).rstrip("/")
    lfm3_model_id: str = os.getenv(
        "LFM3_GGUF_MODEL", "LiquidAI/LFM3-Omni-2B-GGUF:Q8_0"
    )
    llm_timeout_seconds: float = _float_env("VERNITA_LLM_TIMEOUT", 120.0)
    tts_timeout_seconds: float = _float_env("VERNITA_TTS_TIMEOUT", 120.0)
    tts_default_voice: str = os.getenv("VERNITA_TTS_VOICE", "female")
    use_json_schema_grammar: bool = _bool_env("VERNITA_USE_JSON_SCHEMA", True)

    # Parakeet STT (English-only ONNX via onnx-asr on CPU)
    parakeet_model: str = os.getenv(
        "VERNITA_PARAKEET_MODEL", "nemo-parakeet-tdt-0.6b-v2"
    )
    parakeet_quantization: str = os.getenv("VERNITA_PARAKEET_QUANTIZATION", "int8")
    parakeet_use_vad: bool = _bool_env("VERNITA_PARAKEET_USE_VAD", True)
    parakeet_vad_model: str = os.getenv("VERNITA_PARAKEET_VAD_MODEL", "silero")

    # Interviewer parameters
    default_duration_minutes: int = _int_env("VERNITA_DEFAULT_DURATION_MINUTES", 15)
    min_duration_minutes: int = _int_env("VERNITA_MIN_DURATION_MINUTES", 2)
    max_duration_minutes: int = _int_env("VERNITA_MAX_DURATION_MINUTES", 120)
    minutes_per_question: float = _float_env("VERNITA_MINUTES_PER_QUESTION", 3.0)
    min_questions: int = _int_env("VERNITA_MIN_QUESTIONS", 3)
    max_questions: int = _int_env("VERNITA_MAX_QUESTIONS", 15)
    max_followups: int = _int_env("VERNITA_MAX_FOLLOWUPS", 2)
    max_regen_attempts: int = _int_env("VERNITA_MAX_REGEN_ATTEMPTS", 3)
    sim_threshold: float = _float_env("VERNITA_SIM_THRESHOLD", 0.65)
    followup_parent_sim_threshold: float = _float_env(
        "VERNITA_FOLLOWUP_PARENT_SIM_THRESHOLD", 0.78
    )
    history_turns_window: int = _int_env("VERNITA_HISTORY_TURNS_WINDOW", 6)
    expertise_recent_window: int = _int_env("VERNITA_EXPERTISE_RECENT_WINDOW", 4)
    pause_threshold_seconds: float = _float_env("VERNITA_PAUSE_THRESHOLD_S", 2.0)

    # Upload limits
    max_resume_upload_bytes: int = _int_env("VERNITA_MAX_RESUME_BYTES", 8 * 1024 * 1024)
    max_audio_upload_bytes: int = _int_env("VERNITA_MAX_AUDIO_BYTES", 25 * 1024 * 1024)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "vernita.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"


settings = Settings()
