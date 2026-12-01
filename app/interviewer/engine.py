"""Session orchestrator connecting all modular interviewer components, STT, and TTS."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from app.audio.stt_parakeet import STTService
from app.config import settings
from app.interviewer.evaluator import evaluate_answer
from app.interviewer.generator import generate_next_turn
from app.interviewer.metrics import compute_answer_metrics
from app.interviewer.opening import generate_opening_turn
from app.interviewer.planner import compute_num_questions, generate_question_plan
from app.interviewer.policy import decide_action
from app.interviewer.profiler import initial_expertise_state, update_expertise
from app.interviewer.prompts import build_session_system_prompt
from app.interviewer.report import generate_report
from app.llm.lfm3_client import LLMClient
from app.schemas import (
    CancelSessionResponse,
    CreateSessionRequest,
    InterviewReport,
    PlanItem,
    PublicTurnView,
    SessionDetailResponse,
    SessionRecord,
    SessionStartResponse,
    TurnRecord,
    TurnStepResponse,
    WordTimestamp,
)
from app.storage import Storage, parse_iso, utc_now_iso

logger = logging.getLogger("vernita.engine")


class InterviewEngine:
    """High-level coordinator for Vernita interview sessions."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        stt: STTService,
        storage: Storage,
    ) -> None:
        self.llm = llm
        self.stt = stt
        self.storage = storage

    # ------------------------------------------------------------------
    # Time helpers
    # ------------------------------------------------------------------

    @staticmethod
    def compute_timing(
        session: SessionRecord, now: datetime | None = None
    ) -> tuple[int, float, float]:
        duration_seconds = session.duration_minutes * 60
        started_dt = parse_iso(session.started_at)
        ref_dt = (
            parse_iso(session.ended_at)
            if session.ended_at
            else (now or datetime.now(timezone.utc))
        )
        elapsed = round(max(0.0, (ref_dt - started_dt).total_seconds()), 1)
        remaining = round(max(0.0, duration_seconds - elapsed), 1)
        return duration_seconds, elapsed, remaining

    # ------------------------------------------------------------------
    # Serialization helpers (strictly hides `justification` unless debug)
    # ------------------------------------------------------------------

    @staticmethod
    def to_public_turn(
        turn: TurnRecord, *, include_debug: bool = False
    ) -> PublicTurnView:
        audio_url = (
            f"/api/v1/sessions/{turn.session_id}/audio/{turn.audio_filename}"
            if turn.audio_filename
            else None
        )
        debug_payload: dict[str, Any] | None = None
        if include_debug:
            debug_payload = {}
            if turn.justification is not None:
                debug_payload["justification"] = turn.justification
            if turn.evaluation is not None:
                debug_payload["evaluation"] = turn.evaluation.model_dump()
            if turn.validation_meta:
                debug_payload["validation"] = turn.validation_meta
            if not debug_payload:
                debug_payload = None

        return PublicTurnView(
            turn_index=turn.turn_index,
            role=turn.role,
            action=turn.action,
            plan_index=turn.plan_index,
            is_followup=turn.is_followup,
            text=turn.text,
            acknowledgment=turn.acknowledgment,
            transition=turn.transition,
            question=turn.question,
            audio_url=audio_url,
            metrics=turn.metrics,
            created_at=turn.created_at,
            debug=debug_payload,
        )

    async def _maybe_synthesize(
        self,
        *,
        session_id: str,
        turn_index: int,
        spoken_text: str,
        voice: str,
        enabled: bool,
    ) -> str | None:
        if not enabled or not spoken_text.strip():
            return None
        try:
            wav_bytes = await self.llm.synthesize_speech(spoken_text, voice=voice)
            if wav_bytes:
                return self.storage.save_audio(
                    session_id, f"turn_{turn_index}_interviewer.wav", wav_bytes
                )
        except Exception as exc:
            logger.warning(
                "TTS synthesis failed for session %s turn %d (%s); continuing text-only.",
                session_id,
                turn_index,
                exc,
            )
        return None

    # ------------------------------------------------------------------
    # Session Lifecycle
    # ------------------------------------------------------------------

    async def start_session(
        self, req: CreateSessionRequest, *, include_debug: bool = False
    ) -> SessionStartResponse:
        resume = self.storage.get_resume(req.resume_id)
        if not resume:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "resume_not_found",
                    "message": f"Resume '{req.resume_id}' was not found. Upload a resume first.",
                },
            )

        num_questions = compute_num_questions(req.duration_minutes, req.num_questions)

        # 1. Generate, validate, prioritize & repair question plan (1 LLM call)
        plan = await generate_question_plan(
            self.llm,
            role=req.role,
            level=req.level,
            interview_type=req.interview_type,
            resume_profile=resume,
            num_questions=num_questions,
        )

        # 2. Build immutable static session system prompt ONCE
        system_prompt = build_session_system_prompt(
            role=req.role,
            level=req.level,
            interview_type=req.interview_type,
            resume_profile=resume,
            plan=plan,
        )

        expertise = initial_expertise_state(req.level)

        # 3. Generate easy resume-grounded opening warm-up question
        opening = await generate_opening_turn(
            self.llm,
            system_prompt=system_prompt,
            resume_profile=resume,
            first_item=plan.items[0],
        )

        now_iso = utc_now_iso()
        session_id = uuid.uuid4().hex[:12]

        audio_filename = await self._maybe_synthesize(
            session_id=session_id,
            turn_index=0,
            spoken_text=opening.spoken_text,
            voice=req.voice,
            enabled=req.synthesize_audio,
        )

        session = SessionRecord(
            session_id=session_id,
            resume_id=resume.resume_id,
            role=req.role.strip(),
            level=req.level,
            interview_type=req.interview_type,
            voice=req.voice,
            duration_minutes=req.duration_minutes,
            num_questions=num_questions,
            status="active",
            end_reason=None,
            system_prompt=system_prompt,
            plan=plan,
            plan_pointer=0,
            followups_used=0,
            expertise=expertise,
            started_at=now_iso,
            ended_at=None,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self.storage.create_session(session)

        opening_turn = self.storage.add_turn(
            TurnRecord(
                session_id=session_id,
                turn_index=0,
                role="interviewer",
                action="OPENING",
                plan_index=0,
                is_followup=False,
                text=opening.spoken_text,
                acknowledgment=opening.acknowledgment,
                transition=opening.transition,
                question=opening.question,
                justification=opening.justification,
                audio_filename=audio_filename,
                validation_meta={
                    "regeneration_count": opening.regeneration_count,
                    "validation_repairs": opening.validation_repairs,
                },
                created_at=now_iso,
            )
        )

        duration_s, elapsed_s, remaining_s = self.compute_timing(session)
        return SessionStartResponse(
            session_id=session.session_id,
            resume_id=session.resume_id,
            role=session.role,
            level=session.level,
            interview_type=session.interview_type,
            voice=session.voice,
            status=session.status,
            duration_minutes=session.duration_minutes,
            duration_seconds=duration_s,
            elapsed_seconds=elapsed_s,
            remaining_seconds=remaining_s,
            num_questions=session.num_questions,
            plan=session.plan,
            opening_turn=self.to_public_turn(opening_turn, include_debug=include_debug),
            debug=(
                {
                    "expertise": session.expertise.model_dump(),
                    "system_prompt_chars": len(session.system_prompt),
                }
                if include_debug
                else None
            ),
        )

    async def process_audio_answer(
        self,
        session_id: str,
        *,
        audio_bytes: bytes,
        response_latency_s: float | None = None,
        synthesize_audio: bool = True,
        include_debug: bool = False,
    ) -> TurnStepResponse:
        """Transcribe audio via Parakeet STT (with word timestamps) and run the turn pipeline."""
        transcript = await self.stt.transcribe_bytes(audio_bytes)
        if not transcript.text.strip():
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "empty_transcript",
                    "message": "No speech was detected in the recording. Please try speaking again.",
                },
            )

        # If browser supplied recording start latency, include leading silence before 1st word
        effective_latency = response_latency_s
        if response_latency_s is not None and transcript.words:
            effective_latency = round(
                response_latency_s + transcript.words[0].start_s, 3
            )

        return await self.process_text_answer(
            session_id,
            answer_text=transcript.text,
            duration_s=transcript.duration_s,
            word_timestamps=transcript.words,
            response_latency_s=effective_latency,
            candidate_audio_bytes=audio_bytes,
            synthesize_audio=synthesize_audio,
            include_debug=include_debug,
        )

    async def process_text_answer(
        self,
        session_id: str,
        *,
        answer_text: str,
        duration_s: float | None = None,
        word_timestamps: list[WordTimestamp] | None = None,
        response_latency_s: float | None = None,
        candidate_audio_bytes: bytes | None = None,
        synthesize_audio: bool = True,
        include_debug: bool = False,
        elapsed_override_s: float | None = None,
    ) -> TurnStepResponse:
        """Execute the per-turn 2-call pipeline: EVALUATE -> POLICY -> GENERATE -> VALIDATE -> TTS."""
        session = self.storage.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=404,
                detail={"code": "session_not_found", "message": f"Session '{session_id}' not found."},
            )
        if session.status != "active":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "session_not_active",
                    "message": f"Session is already {session.status} ({session.end_reason}).",
                },
            )

        turns = self.storage.get_turns(session_id)
        next_idx = len(turns)

        last_interviewer = next(
            (t for t in reversed(turns) if t.role == "interviewer"), None
        )
        question_asked = (
            (last_interviewer.question or last_interviewer.text)
            if last_interviewer is not None
            else ""
        )
        asked_questions = [
            t.question for t in turns if t.role == "interviewer" and t.question
        ]

        current_plan_idx = min(session.plan_pointer, len(session.plan.items) - 1)
        current_item = session.plan.items[current_plan_idx]
        is_followup_answer = bool(
            last_interviewer and last_interviewer.action == "FOLLOWUP"
        )

        # Save candidate audio if provided
        candidate_audio_name: str | None = None
        if candidate_audio_bytes:
            candidate_audio_name = self.storage.save_audio(
                session_id, f"turn_{next_idx}_candidate.wav", candidate_audio_bytes
            )

        # Local (non-LLM) speech & text metrics
        metrics = compute_answer_metrics(
            answer_text,
            word_timestamps=word_timestamps,
            duration_s=duration_s,
            response_latency_s=response_latency_s,
            pause_threshold_s=settings.pause_threshold_seconds,
        )

        # STEP 1 (LLM Call 1 of 2): EVALUATE candidate answer
        evaluation = await evaluate_answer(
            self.llm,
            system_prompt=session.system_prompt,
            interview_type=session.interview_type,
            current_item=current_item,
            question_asked=question_asked,
            candidate_answer=answer_text,
            followups_used=session.followups_used,
            max_followups=settings.max_followups,
            expertise=session.expertise,
            recent_turns=turns,
            history_window=settings.history_turns_window,
        )

        # Update running expertise level & role-capped difficulty hint
        updated_expertise = update_expertise(
            session.expertise,
            evaluation.demonstrated_level,
            session.level,
            recent_window=settings.expertise_recent_window,
        )

        # Persist candidate turn with evaluation & local metrics
        candidate_turn = self.storage.add_turn(
            TurnRecord(
                session_id=session_id,
                turn_index=next_idx,
                role="candidate",
                action=None,
                plan_index=current_plan_idx,
                is_followup=is_followup_answer,
                text=answer_text.strip(),
                audio_filename=candidate_audio_name,
                evaluation=evaluation,
                metrics=metrics,
                word_timestamps=word_timestamps or [],
            )
        )
        turns.append(candidate_turn)

        # STEP 2 (CODE ONLY): Decide action (FOLLOWUP / NEXT / END)
        duration_s_total, elapsed_s, _ = self.compute_timing(session)
        effective_elapsed = (
            elapsed_override_s if elapsed_override_s is not None else elapsed_s
        )
        decision = decide_action(
            needs_followup=evaluation.needs_followup,
            followups_used=session.followups_used,
            max_followups=settings.max_followups,
            plan_pointer=session.plan_pointer,
            total_plan_items=len(session.plan.items),
            elapsed_seconds=effective_elapsed,
            duration_seconds=duration_s_total,
        )

        target_plan_idx = min(decision.next_plan_pointer, len(session.plan.items) - 1)
        target_item: PlanItem = session.plan.items[target_plan_idx]

        # STEP 3-5 (LLM Call 2 of 2 + VALIDATE/REPAIR + UNIQUENESS)
        generated = await generate_next_turn(
            self.llm,
            system_prompt=session.system_prompt,
            action=decision.action,
            target_item=target_item,
            followups_used=decision.next_followups_used,
            max_followups=settings.max_followups,
            expertise=updated_expertise,
            recent_turns=turns,
            asked_questions=asked_questions,
            evaluation=evaluation,
            parent_question=question_asked if decision.action == "FOLLOWUP" else None,
            max_retries=settings.max_regen_attempts,
            sim_threshold=settings.sim_threshold,
            followup_parent_threshold=settings.followup_parent_sim_threshold,
            history_window=settings.history_turns_window,
        )

        interviewer_idx = next_idx + 1
        # Speak ONLY acknowledgment + transition + question (NEVER justification)
        interviewer_audio = await self._maybe_synthesize(
            session_id=session_id,
            turn_index=interviewer_idx,
            spoken_text=generated.spoken_text,
            voice=session.voice,
            enabled=synthesize_audio,
        )

        interviewer_turn = self.storage.add_turn(
            TurnRecord(
                session_id=session_id,
                turn_index=interviewer_idx,
                role="interviewer",
                action=decision.action,
                plan_index=target_plan_idx,
                is_followup=(decision.action == "FOLLOWUP"),
                text=generated.spoken_text,
                acknowledgment=generated.acknowledgment,
                transition=generated.transition,
                question=generated.question or None,
                justification=generated.justification,
                audio_filename=interviewer_audio,
                validation_meta={
                    "regeneration_count": generated.regeneration_count,
                    "validation_repairs": generated.validation_repairs,
                    "max_similarity": generated.max_similarity,
                },
            )
        )

        # Update session state
        session.plan_pointer = decision.next_plan_pointer
        session.followups_used = decision.next_followups_used
        session.expertise = updated_expertise
        if decision.action == "END":
            session.status = "completed"
            session.end_reason = decision.end_reason
            session.ended_at = utc_now_iso()
        self.storage.update_session(session)
        self.storage.delete_report(session_id)

        duration_s_total, elapsed_s, remaining_s = self.compute_timing(session)

        return TurnStepResponse(
            session_id=session.session_id,
            status=session.status,
            end_reason=session.end_reason,
            action=decision.action,
            plan_index=session.plan_pointer,
            total_plan_items=len(session.plan.items),
            followups_used=session.followups_used,
            max_followups=settings.max_followups,
            elapsed_seconds=elapsed_s,
            remaining_seconds=remaining_s,
            duration_seconds=duration_s_total,
            candidate_turn=self.to_public_turn(
                candidate_turn, include_debug=include_debug
            ),
            interviewer_turn=self.to_public_turn(
                interviewer_turn, include_debug=include_debug
            ),
            debug=(
                {
                    "expertise": session.expertise.model_dump(),
                    "evaluation": evaluation.model_dump(),
                    "policy_action": decision.action,
                    "justification": generated.justification,
                    "regeneration_count": generated.regeneration_count,
                    "validation_repairs": generated.validation_repairs,
                    "max_similarity": generated.max_similarity,
                }
                if include_debug
                else None
            ),
        )

    def cancel_session(self, session_id: str) -> CancelSessionResponse:
        session = self.storage.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=404,
                detail={"code": "session_not_found", "message": f"Session '{session_id}' not found."},
            )
        if session.status == "active":
            session.status = "cancelled"
            session.end_reason = "user_cancelled"
            session.ended_at = utc_now_iso()
            self.storage.update_session(session)
            self.storage.delete_report(session_id)

        _, elapsed_s, _ = self.compute_timing(session)
        return CancelSessionResponse(
            session_id=session.session_id,
            status=session.status,
            end_reason=session.end_reason or "user_cancelled",
            elapsed_seconds=elapsed_s,
            message="Interview session ended. You can now generate the report.",
        )

    def get_session_detail(
        self, session_id: str, *, include_debug: bool = False
    ) -> SessionDetailResponse:
        session = self.storage.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=404,
                detail={"code": "session_not_found", "message": f"Session '{session_id}' not found."},
            )
        resume = self.storage.get_resume(session.resume_id)
        turns = self.storage.get_turns(session_id)
        duration_s, elapsed_s, remaining_s = self.compute_timing(session)

        return SessionDetailResponse(
            session_id=session.session_id,
            resume_id=session.resume_id,
            candidate_name=resume.candidate_name if resume else None,
            role=session.role,
            level=session.level,
            interview_type=session.interview_type,
            voice=session.voice,
            status=session.status,
            end_reason=session.end_reason,
            duration_minutes=session.duration_minutes,
            duration_seconds=duration_s,
            elapsed_seconds=elapsed_s,
            remaining_seconds=remaining_s,
            num_questions=session.num_questions,
            plan_pointer=session.plan_pointer,
            followups_used=session.followups_used,
            max_followups=settings.max_followups,
            plan=session.plan,
            turns=[self.to_public_turn(t, include_debug=include_debug) for t in turns],
            debug=(
                {
                    "expertise": session.expertise.model_dump(),
                    "system_prompt": session.system_prompt,
                }
                if include_debug
                else None
            ),
        )

    async def get_or_generate_report(
        self, session_id: str, *, force_refresh: bool = False
    ) -> InterviewReport:
        session = self.storage.get_session(session_id)
        if not session:
            raise HTTPException(
                status_code=404,
                detail={"code": "session_not_found", "message": f"Session '{session_id}' not found."},
            )
        if not force_refresh:
            cached = self.storage.get_report(session_id)
            if cached is not None:
                return cached

        resume = self.storage.get_resume(session.resume_id)
        if not resume:
            raise HTTPException(
                status_code=404,
                detail={"code": "resume_not_found", "message": "Associated resume profile missing."},
            )
        turns = self.storage.get_turns(session_id)
        return await generate_report(
            self.llm,
            self.storage,
            session=session,
            resume_profile=resume,
            turns=turns,
        )
