"""English-only Parakeet TDT STT powered by onnx-asr (CPU int8) + Silero VAD.

Runs completely on CPU (0 VRAM) so LFM3-Omni-2B-GGUF has full access to the GPU,
while producing accurate word-level timestamps across long answers via Silero VAD.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from typing import Any, Protocol

from app.audio.utils import convert_to_wav_16k_mono, load_wav_float32
from app.config import settings
from app.schemas import TranscriptResult, WordTimestamp

logger = logging.getLogger("vernita.stt")

# Estimated maximum duration of a single subword token when estimating word end time
_MAX_SINGLE_TOKEN_DURATION_S = 0.25
_CLEAN_WORD_RE = re.compile(r"^[\W_]+|[\W_]+$")


class STTService(Protocol):
    """Protocol implemented by ParakeetSTT and test fakes."""

    async def transcribe_bytes(self, audio_bytes: bytes) -> TranscriptResult: ...

    def status(self) -> dict[str, Any]: ...


def merge_subword_tokens_to_words(
    tokens: list[str],
    timestamps: list[float],
    *,
    offset_s: float = 0.0,
    segment_end_s: float | None = None,
) -> list[WordTimestamp]:
    """Merge SentencePiece subword tokens and frame timestamps into word timestamps.

    Handles both U+2581 ('▁') and leading ASCII space (' ') word-boundary markers.
    Caps individual token duration so inter-word silences (>2s pauses) are preserved.
    """
    if not tokens or not timestamps:
        return []

    n = min(len(tokens), len(timestamps))
    words: list[WordTimestamp] = []

    curr_pieces: list[str] = []
    curr_start: float | None = None
    curr_last_tok_ts: float = 0.0

    def _flush(next_tok_global_ts: float | None) -> None:
        nonlocal curr_pieces, curr_start, curr_last_tok_ts
        if not curr_pieces or curr_start is None:
            curr_pieces = []
            curr_start = None
            return

        raw_word = "".join(curr_pieces).strip()
        cleaned = _CLEAN_WORD_RE.sub("", raw_word) or raw_word
        if cleaned:
            est_end = curr_last_tok_ts + _MAX_SINGLE_TOKEN_DURATION_S
            if next_tok_global_ts is not None:
                est_end = min(est_end, next_tok_global_ts)
            if segment_end_s is not None:
                est_end = min(est_end, segment_end_s)
            est_end = max(curr_start, est_end)
            words.append(
                WordTimestamp(
                    word=cleaned,
                    start_s=round(max(0.0, curr_start), 3),
                    end_s=round(max(0.0, est_end), 3),
                )
            )
        curr_pieces = []
        curr_start = None

    for idx in range(n):
        tok = tokens[idx]
        ts = offset_s + float(timestamps[idx])
        if not tok:
            continue

        # SentencePiece word boundary markers: '▁' (U+2581) or leading whitespace
        starts_new_word = tok.startswith("\u2581") or tok.startswith(" ")
        piece = tok.lstrip("\u2581 ")
        if not piece:
            continue

        # Standalone punctuation attaches to previous word if one exists
        if not starts_new_word and curr_pieces:
            curr_pieces.append(piece)
            curr_last_tok_ts = ts
            continue

        if starts_new_word and curr_pieces:
            _flush(ts)

        if curr_start is None:
            curr_start = ts
        curr_pieces.append(piece)
        curr_last_tok_ts = ts

    _flush(segment_end_s)
    return words


class ParakeetSTT:
    """Lazy-loaded English Parakeet TDT 0.6B v2 ONNX recognizer on CPU."""

    def __init__(
        self,
        model_name: str | None = None,
        quantization: str | None = None,
        use_vad: bool | None = None,
        vad_model: str | None = None,
    ) -> None:
        self.model_name = model_name or settings.parakeet_model
        self.quantization = (
            settings.parakeet_quantization if quantization is None else quantization
        )
        self.use_vad = settings.parakeet_use_vad if use_vad is None else use_vad
        self.vad_model_name = vad_model or settings.parakeet_vad_model

        self._load_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._model_ts: Any = None
        self._model_vad_ts: Any = None
        self._loaded = False
        self._load_error: str | None = None

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._load_lock:
            if self._loaded:
                return
            try:
                import onnx_asr

                logger.info(
                    "Loading Parakeet STT model %s (quantization=%s, CPU)...",
                    self.model_name,
                    self.quantization,
                )
                base_model = onnx_asr.load_model(
                    self.model_name,
                    quantization=self.quantization or None,
                    providers=["CPUExecutionProvider"],
                )
                self._model_ts = base_model.with_timestamps()
                if self.use_vad:
                    vad = onnx_asr.load_vad(
                        self.vad_model_name,
                        providers=["CPUExecutionProvider"],
                    )
                    self._model_vad_ts = base_model.with_vad(vad).with_timestamps()
                self._loaded = True
                self._load_error = None
                logger.info("Parakeet STT model loaded successfully.")
            except Exception as exc:
                self._load_error = str(exc)
                logger.exception("Failed to load Parakeet STT model.")
                raise

    def status(self) -> dict[str, Any]:
        return {
            "loaded": self._loaded,
            "model": self.model_name,
            "quantization": self.quantization,
            "vad": self.vad_model_name if self.use_vad else None,
            "provider": "CPUExecutionProvider",
            "error": self._load_error,
        }

    def transcribe_bytes_sync(self, audio_bytes: bytes) -> TranscriptResult:
        """Normalize audio bytes to 16kHz mono WAV and transcribe with word timestamps."""
        wav_bytes = convert_to_wav_16k_mono(audio_bytes)
        waveform, sample_rate, duration_s = load_wav_float32(wav_bytes)

        if len(waveform) == 0 or duration_s < 0.05:
            return TranscriptResult(
                text="",
                words=[],
                duration_s=duration_s,
                stt_model=self.model_name,
            )

        self._ensure_loaded()

        with self._infer_lock:
            if self.use_vad and self._model_vad_ts is not None:
                segments = list(
                    self._model_vad_ts.recognize(waveform, sample_rate=sample_rate)
                )
                if segments:
                    texts: list[str] = []
                    all_words: list[WordTimestamp] = []
                    for seg in segments:
                        seg_text = (getattr(seg, "text", "") or "").strip()
                        if seg_text:
                            texts.append(seg_text)
                        tokens = getattr(seg, "tokens", None) or []
                        timestamps = getattr(seg, "timestamps", None) or []
                        seg_start = float(getattr(seg, "start", 0.0) or 0.0)
                        seg_end = float(getattr(seg, "end", duration_s) or duration_s)
                        all_words.extend(
                            merge_subword_tokens_to_words(
                                tokens,
                                timestamps,
                                offset_s=seg_start,
                                segment_end_s=seg_end,
                            )
                        )
                    return TranscriptResult(
                        text=" ".join(texts).strip(),
                        words=all_words,
                        duration_s=duration_s,
                        stt_model=self.model_name,
                    )

            # Non-VAD fallback (also covers very short clips where VAD finds 0 segments)
            res = self._model_ts.recognize(waveform, sample_rate=sample_rate)
            text = (getattr(res, "text", "") or "").strip()
            tokens = getattr(res, "tokens", None) or []
            timestamps = getattr(res, "timestamps", None) or []
            words = merge_subword_tokens_to_words(
                tokens,
                timestamps,
                offset_s=0.0,
                segment_end_s=duration_s,
            )
            return TranscriptResult(
                text=text,
                words=words,
                duration_s=duration_s,
                stt_model=self.model_name,
            )

    async def transcribe_bytes(self, audio_bytes: bytes) -> TranscriptResult:
        """Async wrapper executing ONNX CPU inference in a worker thread."""
        return await asyncio.to_thread(self.transcribe_bytes_sync, audio_bytes)
