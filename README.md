# Vernita — AI Interviewer

Resume-grounded voice & text AI interviewer combining:
- **`cv-insight-extractor`** for deterministic PDF/DOCX/TXT resume parsing (skills, work history, education)
- **`LFM3-Omni-2B-GGUF`** (via `llama.cpp` `llama serve`) for structured JSON reasoning and **built-in TTS** (`/v1/audio/speech`)
- **NVIDIA Parakeet TDT 0.6B v2** (English-only `int8` ONNX via `onnx-asr` on CPU + Silero VAD) for offline **STT with word-level timestamps** (0 VRAM contention with LFM3)

## Architecture

```text
app/
├── main.py                  # FastAPI endpoints & static UI
├── ui.py                    # Offline single-page web UI
├── config.py                # Environment-driven configuration
├── schemas.py               # Pydantic data & API models
├── storage.py               # SQLite session/turn/report persistence + WAV store
├── cv_bridge.py             # Bridge to cv-insight-extractor + compact resume summary
├── llm/
│   └── lfm3_client.py       # Async llama-server client (JSON-schema + KV cache + TTS)
├── audio/
│   ├── stt_parakeet.py      # Parakeet TDT v2 ONNX STT + Silero VAD + word timestamps
│   └── utils.py             # ffmpeg normalization -> 16kHz mono PCM WAV
└── interviewer/
    ├── prompts.py           # Static immutable session system prompt + compact turn prompts
    ├── planner.py           # One-shot plan + validation, priority sort & fallbacks
    ├── opening.py           # Easy resume-grounded warm-up question
    ├── evaluator.py         # Per-answer evaluation (Call 1/2) + 1-5 clamping
    ├── policy.py            # Pure-code FOLLOWUP / NEXT / END + duration check
    ├── generator.py         # Next-turn generator (Call 2/2) + retry loop
    ├── validator.py         # Rule validation + deterministic repair
    ├── uniqueness.py        # Hybrid similarity check against all prior questions
    ├── profiler.py          # Running expertise level (0-3) + role-capped difficulty hint
    ├── metrics.py           # Local WPM, filler counts, >2s pauses, length, latency
    ├── report.py            # Code aggregation + eval backfill + better_answer + summary
    └── engine.py            # Session orchestrator
```

## Quick Start (`lotus` conda environment)

### 1. Start the LFM3-Omni-2B GGUF Server
```bash
./scripts/run_lfm3_server.sh
```
This runs `llama serve` on `http://127.0.0.1:8080` with `LiquidAI/LFM3-Omni-2B-GGUF:Q8_0` (`--reasoning off --temp 0`), serving both `/v1/chat/completions` and `/v1/audio/speech`.

### 2. Start Vernita
```bash
conda activate lotus
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Open <http://127.0.0.1:8000> for the web UI or <http://127.0.0.1:8000/docs> for Swagger API docs.

## Running Tests
```bash
conda activate lotus
pytest -q
```
