"""Async HTTP client for LFM3-Omni-2B GGUF served via llama.cpp (`llama serve`).

Provides:
- `chat_json`: structured JSON generation with native llama.cpp JSON-schema
  grammar constraining + KV prefix caching (`cache_prompt: true`) + robust fallback parsing.
- `synthesize_speech`: built-in LFM3 TTS via `/v1/audio/speech` returning WAV bytes.
- `health`: server liveness check.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Protocol

import httpx

from app.config import settings

logger = logging.getLogger("vernita.lfm3")


class LLMClient(Protocol):
    """Protocol implemented by LFM3Client and test fakes."""

    async def chat_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> dict[str, Any]: ...

    async def synthesize_speech(
        self, text: str, *, voice: str = "female"
    ) -> bytes: ...

    async def health(self) -> dict[str, Any]: ...


def extract_json_object(raw: str) -> dict[str, Any]:
    """Robustly parse a JSON object from raw LLM output."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty LLM response")

    # Strip markdown fences if present
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Locate outermost balanced JSON object
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidate = text[start : end + 1]
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            # Remove trailing commas before } or ]
            cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed

    raise ValueError(f"Could not extract JSON object from model output: {text[:240]!r}")


class LFM3Client:
    """Async client for llama.cpp `llama serve` running LFM3-Omni-2B-GGUF."""

    def __init__(
        self,
        base_url: str | None = None,
        model_id: str | None = None,
        *,
        llm_timeout: float | None = None,
        tts_timeout: float | None = None,
        use_json_schema: bool | None = None,
    ) -> None:
        self.base_url = (base_url or settings.llama_server_url).rstrip("/")
        self.model_id = model_id or settings.lfm3_model_id
        self.llm_timeout = llm_timeout or settings.llm_timeout_seconds
        self.tts_timeout = tts_timeout or settings.tts_timeout_seconds
        self.use_json_schema = (
            settings.use_json_schema_grammar
            if use_json_schema is None
            else use_json_schema
        )
        # Serialize GPU requests to llama-server to avoid slot/VRAM contention
        self._lock = asyncio.Lock()
        self._client: httpx.AsyncClient | None = None
        self._json_schema_supported = True

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(
                    connect=10.0,
                    read=max(self.llm_timeout, self.tts_timeout),
                    write=30.0,
                    pool=10.0,
                ),
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def health(self) -> dict[str, Any]:
        try:
            client = self._get_client()
            resp = await client.get("/health", timeout=3.0)
            ok = resp.status_code == 200
            body: Any = None
            try:
                body = resp.json()
            except Exception:
                body = resp.text.strip()
            return {
                "reachable": ok,
                "url": self.base_url,
                "model_id": self.model_id,
                "detail": body,
            }
        except Exception as exc:
            return {
                "reachable": False,
                "url": self.base_url,
                "model_id": self.model_id,
                "error": str(exc),
            }

    async def _post_chat(self, payload: dict[str, Any]) -> str:
        client = self._get_client()
        resp = await client.post(
            "/v1/chat/completions",
            json=payload,
            timeout=self.llm_timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        return (data["choices"][0]["message"].get("content") or "").strip()

    async def chat_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> dict[str, Any]:
        """Request a structured JSON object using static system prompt + KV caching."""
        base_payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "repeat_penalty": 1.1,
            "cache_prompt": True,
        }

        async with self._lock:
            raw: str | None = None
            if self.use_json_schema and json_schema and self._json_schema_supported:
                schema_payload = dict(base_payload)
                schema_payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema_name,
                        "strict": True,
                        "schema": json_schema,
                    },
                }
                try:
                    raw = await self._post_chat(schema_payload)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in (400, 422, 501):
                        logger.warning(
                            "llama-server rejected json_schema response_format (%s); "
                            "falling back to json_object/plain JSON.",
                            exc.response.status_code,
                        )
                        self._json_schema_supported = False
                    else:
                        raise

            if raw is None:
                fallback_payload = dict(base_payload)
                fallback_payload["response_format"] = {"type": "json_object"}
                try:
                    raw = await self._post_chat(fallback_payload)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in (400, 422, 501):
                        raw = await self._post_chat(base_payload)
                    else:
                        raise

        return extract_json_object(raw)

    async def synthesize_speech(
        self, text: str, *, voice: str | None = None
    ) -> bytes:
        """Synthesize spoken audio using LFM3-Omni-2B's built-in TTS."""
        clean_text = " ".join((text or "").split())
        if not clean_text:
            return b""
        chosen_voice = voice or settings.tts_default_voice

        async with self._lock:
            client = self._get_client()
            resp = await client.post(
                "/v1/audio/speech",
                json={
                    "model": self.model_id,
                    "input": clean_text,
                    "voice": chosen_voice,
                    "response_format": "wav",
                },
                timeout=self.tts_timeout,
            )
            if resp.status_code == 404:
                # Fallback for builds that expose /tts instead of /v1/audio/speech
                resp = await client.post(
                    "/tts",
                    json={"text": clean_text, "voice": chosen_voice},
                    timeout=self.tts_timeout,
                )
            resp.raise_for_status()
            return resp.content
