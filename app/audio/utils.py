"""Audio normalization helpers (convert browser formats to 16kHz mono PCM WAV)."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave

import numpy as np
import soundfile as sf


def is_pcm16_mono_16k_wav(data: bytes) -> bool:
    """Return True if raw bytes are already 16kHz mono 16-bit PCM WAV."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return False
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            return (
                wf.getnchannels() == 1
                and wf.getsampwidth() == 2
                and wf.getframerate() == 16000
                and wf.getcomptype() == "NONE"
            )
    except Exception:
        return False


def convert_to_wav_16k_mono(data: bytes) -> bytes:
    """Convert any browser-recorded audio (webm/ogg/mp3/wav) to 16kHz mono PCM16 WAV."""
    if not data:
        raise ValueError("Empty audio payload")

    if is_pcm16_mono_16k_wav(data):
        return data

    # Try pure-Python soundfile first for uncompressed WAV/FLAC/OGG if already 16k
    try:
        audio, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        if sr == 16000:
            mono = audio.mean(axis=1)
            out = io.BytesIO()
            sf.write(out, mono, 16000, format="WAV", subtype="PCM_16")
            return out.getvalue()
    except Exception:
        pass

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError(
            "ffmpeg is required to transcode non-16kHz/compressed audio uploads."
        )

    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            "-acodec",
            "pcm_s16le",
            "pipe:1",
        ],
        input=data,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"Could not decode audio upload: {err or 'invalid audio'}")
    return proc.stdout


def load_wav_float32(wav_bytes: bytes) -> tuple[np.ndarray, int, float]:
    """Read WAV bytes into mono float32 ndarray, sample_rate, and duration_s."""
    audio, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32", always_2d=True)
    mono = audio[:, 0] if audio.shape[1] == 1 else audio.mean(axis=1)
    duration_s = round(len(mono) / float(sr), 3) if sr > 0 else 0.0
    return np.ascontiguousarray(mono, dtype=np.float32), int(sr), duration_s
