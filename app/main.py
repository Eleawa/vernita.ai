"""FastAPI application entrypoint for Vernita AI Interviewer."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response

from app.audio.stt_parakeet import ParakeetSTT, STTService
from app.config import settings
from app.cv_bridge import extract_resume
from app.interviewer.engine import InterviewEngine
from app.llm.lfm3_client import LFM3Client, LLMClient
from app.schemas import (
    CancelSessionResponse,
    CreateSessionRequest,
    EndReason,
    InterviewReport,
    ResumeProfile,
    SessionDetailResponse,
    SessionStartResponse,
    TextAnswerRequest,
    TranscriptResult,
    TurnStepResponse,
)
from app.storage import Storage
from app.ui import UI_HTML

logger = logging.getLogger("vernita.api")


def _safe_filename(raw: str | None, default: str = "upload") -> str:
    name = (raw or default).replace("\\", "/").rsplit("/", 1)[-1].strip()
    return (name or default)[:180]


def create_app(
    *,
    llm: LLMClient | None = None,
    stt: STTService | None = None,
    storage: Storage | None = None,
) -> FastAPI:
    """Create a configured FastAPI app (supports injecting fakes in tests)."""
    store = storage or Storage(settings.db_path, settings.audio_dir)
    lfm3_client: LLMClient = llm or LFM3Client()
    parakeet_stt: STTService = stt or ParakeetSTT()
    engine = InterviewEngine(llm=lfm3_client, stt=parakeet_stt, storage=store)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        close_fn = getattr(lfm3_client, "close", None)
        if callable(close_fn):
            await close_fn()

    application = FastAPI(
        title="Vernita AI Interviewer",
        version="1.0.0",
        description=(
            "Resume-grounded AI interviewer powered by cv-insight-extractor, "
            "LFM3-Omni-2B GGUF (LLM + built-in TTS), and Parakeet TDT STT."
        ),
        lifespan=lifespan,
    )
    application.state.storage = store
    application.state.llm = lfm3_client
    application.state.stt = parakeet_stt
    application.state.engine = engine

    # ------------------------------------------------------------------
    # Meta & UI
    # ------------------------------------------------------------------

    @application.get("/", include_in_schema=False)
    def ui_page() -> HTMLResponse:
        return HTMLResponse(UI_HTML)

    @application.get("/health", tags=["meta"])
    async def health() -> dict[str, Any]:
        lfm_status = await lfm3_client.health()
        stt_status = parakeet_stt.status()
        return {
            "status": "ok",
            "service": "vernita",
            "version": application.version,
            "lfm3": lfm_status,
            "stt": stt_status,
        }

    # ------------------------------------------------------------------
    # Resumes (bridged to cv-insight-extractor)
    # ------------------------------------------------------------------

    @application.post(
        "/api/v1/resumes/extract",
        response_model=ResumeProfile,
        tags=["resumes"],
        summary="Upload a resume and extract structured skills & experience",
    )
    async def upload_and_extract_resume(file: UploadFile = File(...)) -> ResumeProfile:
        filename = _safe_filename(file.filename, "resume.txt")
        try:
            data = await file.read(settings.max_resume_upload_bytes + 1)
        finally:
            await file.close()

        if len(data) > settings.max_resume_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "file_too_large",
                    "message": f"Resume exceeds {settings.max_resume_upload_bytes // (1024 * 1024)} MB limit.",
                },
            )
        if not data:
            raise HTTPException(
                status_code=400,
                detail={"code": "empty_file", "message": "Uploaded resume file is empty."},
            )

        profile = await extract_resume(filename, data)
        store.save_resume(profile)
        return profile

    @application.get(
        "/api/v1/resumes/{resume_id}",
        response_model=ResumeProfile,
        tags=["resumes"],
    )
    def get_resume(resume_id: str) -> ResumeProfile:
        profile = store.get_resume(resume_id)
        if not profile:
            raise HTTPException(
                status_code=404,
                detail={"code": "resume_not_found", "message": f"Resume '{resume_id}' not found."},
            )
        return profile

    # ------------------------------------------------------------------
    # Interview Sessions
    # ------------------------------------------------------------------

    @application.post(
        "/api/v1/sessions",
        response_model=SessionStartResponse,
        tags=["sessions"],
        summary="Start a new interview session from an extracted resume",
    )
    async def create_session(
        req: CreateSessionRequest,
        include_debug: bool = Query(default=False),
    ) -> SessionStartResponse:
        return await engine.start_session(req, include_debug=include_debug)

    @application.get("/api/v1/sessions", tags=["sessions"])
    def list_sessions(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
        sessions = store.list_sessions(limit=limit)
        out = []
        for s in sessions:
            dur_s, elapsed_s, rem_s = engine.compute_timing(s)
            out.append(
                {
                    "session_id": s.session_id,
                    "resume_id": s.resume_id,
                    "role": s.role,
                    "level": s.level,
                    "interview_type": s.interview_type,
                    "status": s.status,
                    "end_reason": s.end_reason,
                    "duration_minutes": s.duration_minutes,
                    "elapsed_seconds": elapsed_s,
                    "remaining_seconds": rem_s,
                    "duration_seconds": dur_s,
                    "num_questions": s.num_questions,
                    "created_at": s.created_at,
                }
            )
        return out

    @application.get(
        "/api/v1/sessions/{session_id}",
        response_model=SessionDetailResponse,
        tags=["sessions"],
    )
    def get_session(
        session_id: str,
        include_debug: bool = Query(default=False),
    ) -> SessionDetailResponse:
        return engine.get_session_detail(session_id, include_debug=include_debug)

    @application.post(
        "/api/v1/sessions/{session_id}/answer/text",
        response_model=TurnStepResponse,
        tags=["sessions"],
        summary="Submit a text candidate answer for the current turn",
    )
    async def submit_text_answer(
        session_id: str,
        req: TextAnswerRequest,
    ) -> TurnStepResponse:
        return await engine.process_text_answer(
            session_id,
            answer_text=req.answer_text,
            duration_s=req.duration_s,
            word_timestamps=req.word_timestamps,
            response_latency_s=req.response_latency_s,
            synthesize_audio=req.synthesize_audio,
            include_debug=req.include_debug,
        )

    @application.post(
        "/api/v1/sessions/{session_id}/answer/audio",
        response_model=TurnStepResponse,
        tags=["sessions"],
        summary="Submit a voice candidate answer (Parakeet STT -> pipeline -> LFM3 TTS)",
    )
    async def submit_audio_answer(
        session_id: str,
        file: UploadFile = File(...),
        response_latency_s: float | None = Form(default=None),
        synthesize_audio: bool = Form(default=True),
        include_debug: bool = Form(default=False),
    ) -> TurnStepResponse:
        try:
            audio_bytes = await file.read(settings.max_audio_upload_bytes + 1)
        finally:
            await file.close()

        if len(audio_bytes) > settings.max_audio_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "audio_too_large",
                    "message": f"Audio exceeds {settings.max_audio_upload_bytes // (1024 * 1024)} MB limit.",
                },
            )
        if not audio_bytes:
            raise HTTPException(
                status_code=400,
                detail={"code": "empty_audio", "message": "Uploaded audio file is empty."},
            )

        return await engine.process_audio_answer(
            session_id,
            audio_bytes=audio_bytes,
            response_latency_s=response_latency_s,
            synthesize_audio=synthesize_audio,
            include_debug=include_debug,
        )

    @application.post(
        "/api/v1/sessions/{session_id}/cancel",
        response_model=CancelSessionResponse,
        tags=["sessions"],
        summary="Cancel or end an active interview session",
    )
    def cancel_session(
        session_id: str,
        reason: EndReason = Query(default="user_cancelled"),
    ) -> CancelSessionResponse:
        resp = engine.cancel_session(session_id)
        if reason != "user_cancelled" and resp.status == "cancelled":
            session = store.get_session(session_id)
            if session and reason == "duration_elapsed":
                session.status = "completed"
                session.end_reason = "duration_elapsed"
                store.update_session(session)
                resp.status = "completed"
                resp.end_reason = "duration_elapsed"
        return resp

    @application.get(
        "/api/v1/sessions/{session_id}/report",
        response_model=InterviewReport,
        tags=["reports"],
        summary="Get or generate the final interview report",
    )
    async def get_session_report(
        session_id: str,
        force_refresh: bool = Query(default=False),
    ) -> InterviewReport:
        return await engine.get_or_generate_report(
            session_id, force_refresh=force_refresh
        )

    @application.get(
        "/api/v1/sessions/{session_id}/audio/{filename}",
        tags=["audio"],
    )
    def get_session_audio(session_id: str, filename: str) -> FileResponse:
        path = store.get_audio_path(session_id, filename)
        if not path:
            raise HTTPException(
                status_code=404,
                detail={"code": "audio_not_found", "message": "Audio file not found."},
            )
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    # ------------------------------------------------------------------
    # Standalone Audio Utilities (STT & TTS smoke endpoints)
    # ------------------------------------------------------------------

    @application.post(
        "/api/v1/stt/transcribe",
        response_model=TranscriptResult,
        tags=["audio"],
        summary="Transcribe an audio clip with Parakeet STT and return word timestamps",
    )
    async def transcribe_clip(file: UploadFile = File(...)) -> TranscriptResult:
        try:
            data = await file.read(settings.max_audio_upload_bytes + 1)
        finally:
            await file.close()
        if not data:
            raise HTTPException(
                status_code=400,
                detail={"code": "empty_audio", "message": "Empty audio file."},
            )
        return await parakeet_stt.transcribe_bytes(data)

    @application.post(
        "/api/v1/tts/speak",
        tags=["audio"],
        summary="Synthesize speech WAV using LFM3-Omni-2B built-in TTS",
    )
    async def speak_text(request: Request) -> Response:
        body = await request.json()
        text = str(body.get("text") or "").strip()
        voice = str(body.get("voice") or settings.tts_default_voice)
        if not text:
            raise HTTPException(
                status_code=400,
                detail={"code": "empty_text", "message": "Text is required."},
            )
        wav_bytes = await lfm3_client.synthesize_speech(text, voice=voice)
        return Response(content=wav_bytes, media_type="audio/wav")

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
