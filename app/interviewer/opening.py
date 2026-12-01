"""Easy resume-grounded opening warm-up question generator."""

from __future__ import annotations

import logging

from app.interviewer.generator import TURN_JSON_SCHEMA
from app.interviewer.prompts import build_opening_user_prompt
from app.interviewer.validator import compose_spoken_text, repair_turn, validate_turn
from app.llm.lfm3_client import LLMClient
from app.schemas import GeneratedTurn, PlanItem, ResumeProfile

logger = logging.getLogger("vernita.opening")


def _fallback_opening(
    resume_profile: ResumeProfile, first_item: PlanItem
) -> tuple[str, str, str, str]:
    name_part = f" {resume_profile.candidate_name.split()[0]}" if resume_profile.candidate_name else ""
    ack = f"Welcome{name_part}, thank you for joining today."
    if len(ack.split()) >= 10:
        ack = "Welcome, thank you for joining today."

    if resume_profile.roles:
        r0 = resume_profile.roles[0]
        where = " at ".join(p for p in [r0.title, r0.company] if p) or "your recent role"
        trans = "Let's start with a brief warm-up grounded in your resume."
        question = (
            f"Walk me through your work in {where}, particularly around "
            f"{first_item.angle.rstrip('.? ')}?"
        )
    else:
        trans = "Let's start with a brief warm-up based on your background."
        question = f"Walk me through your recent experience with {first_item.angle.rstrip('.? ')}?"

    justification = f"Easy resume-grounded warm-up introducing plan item 0 ({first_item.competency})."
    return ack, trans, question, justification


async def generate_opening_turn(
    llm: LLMClient,
    *,
    system_prompt: str,
    resume_profile: ResumeProfile,
    first_item: PlanItem,
    max_retries: int = 2,
) -> GeneratedTurn:
    """Generate an easy warm-up opening question grounded in the resume."""
    base_prompt = build_opening_user_prompt(
        first_item=first_item,
        candidate_name=resume_profile.candidate_name,
    )
    violations: list[str] = []
    best: tuple[int, tuple[str, str, str, str]] | None = None

    for attempt in range(1 + max(0, max_retries)):
        prompt = base_prompt
        if violations:
            prompt += "\n\nFIX THESE VIOLATIONS:\n" + "\n".join(f"- {v}" for v in violations)

        try:
            raw = await llm.chat_json(
                system_prompt=system_prompt,
                user_prompt=prompt,
                schema_name="opening_turn",
                json_schema=TURN_JSON_SCHEMA,
                temperature=0.15 + 0.2 * attempt,
                max_tokens=280,
            )
        except Exception as exc:
            logger.warning("Opening question generation attempt %d failed: %s", attempt + 1, exc)
            violations = [f"Return valid JSON ({exc})."]
            continue

        ack = str(raw.get("acknowledgment") or "").strip()
        trans = str(raw.get("transition") or "").strip()
        question = str(raw.get("question") or "").strip()
        justification = str(raw.get("justification") or "").strip()

        errs = validate_turn(ack, trans, question, action="OPENING")
        if best is None or len(errs) < best[0]:
            best = (len(errs), (ack, trans, question, justification))

        if not errs:
            return GeneratedTurn(
                acknowledgment=ack,
                transition=trans,
                question=question,
                justification=justification or "Opening warm-up grounded in resume.",
                spoken_text=compose_spoken_text(ack, trans, question),
                regeneration_count=attempt,
                validation_repairs=[],
                max_similarity=0.0,
            )
        violations = errs

    if best is not None:
        raw_ack, raw_trans, raw_q, raw_just = best[1]
    else:
        raw_ack, raw_trans, raw_q, raw_just = _fallback_opening(resume_profile, first_item)

    ack, trans, question, repairs = repair_turn(
        raw_ack, raw_trans, raw_q, action="OPENING", plan_item=first_item
    )
    return GeneratedTurn(
        acknowledgment=ack,
        transition=trans,
        question=question,
        justification=raw_just or "Opening warm-up grounded in resume.",
        spoken_text=compose_spoken_text(ack, trans, question),
        regeneration_count=max_retries,
        validation_repairs=repairs,
        max_similarity=0.0,
    )
