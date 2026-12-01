"""Per-answer evaluation (LLM Call 1 of 2) with strict 1-5 clamping and fallbacks."""

from __future__ import annotations

import logging
from typing import Any

from app.interviewer.prompts import build_evaluate_user_prompt
from app.llm.lfm3_client import LLMClient
from app.schemas import (
    AnswerEvaluation,
    DemonstratedLevel,
    ExpertiseState,
    InterviewType,
    PlanItem,
    TurnRecord,
)

logger = logging.getLogger("vernita.evaluator")

VALID_LEVELS: tuple[DemonstratedLevel, ...] = ("novice", "basic", "advanced", "expert")

EVALUATE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "relevance": {"type": "integer", "minimum": 1, "maximum": 5},
        "structure": {"type": "integer", "minimum": 1, "maximum": 5},
        "depth": {"type": "integer", "minimum": 1, "maximum": 5},
        "evidence": {"type": "integer", "minimum": 1, "maximum": 5},
        "clarity": {"type": "integer", "minimum": 1, "maximum": 5},
        "demonstrated_level": {
            "type": "string",
            "enum": ["novice", "basic", "advanced", "expert"],
        },
        "strengths": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "needs_followup": {"type": "boolean"},
        "followup_reason": {"type": "string"},
    },
    "required": [
        "relevance",
        "structure",
        "depth",
        "evidence",
        "clarity",
        "demonstrated_level",
        "strengths",
        "gaps",
        "needs_followup",
        "followup_reason",
    ],
    "additionalProperties": False,
}


def clamp_score(value: Any, default: int = 3) -> int:
    """Strictly clamp any numeric score into [1, 5] in code."""
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        num = default
    return max(1, min(5, num))


def _normalize_level(raw: Any, avg_score: float) -> DemonstratedLevel:
    val = str(raw or "").strip().lower()
    if val in VALID_LEVELS:
        return val  # type: ignore[return-value]
    if avg_score < 2.0:
        return "novice"
    if avg_score < 3.2:
        return "basic"
    if avg_score < 4.3:
        return "advanced"
    return "expert"


def _clean_string_list(raw: Any, limit: int = 4) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        s = " ".join(str(item or "").split()).strip()
        if s and s not in out:
            out.append(s[:180])
        if len(out) >= limit:
            break
    return out


def _coerce_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        return raw.strip().lower() in {"true", "yes", "1"}
    return False


def validate_and_clamp_evaluation(raw: dict[str, Any]) -> AnswerEvaluation:
    """Validate and clamp raw LLM evaluation JSON into AnswerEvaluation."""
    relevance = clamp_score(raw.get("relevance"), default=3)
    structure = clamp_score(raw.get("structure"), default=3)
    depth = clamp_score(raw.get("depth"), default=3)
    evidence = clamp_score(raw.get("evidence"), default=3)
    clarity = clamp_score(raw.get("clarity"), default=3)
    avg = (relevance + structure + depth + evidence + clarity) / 5.0

    level = _normalize_level(raw.get("demonstrated_level"), avg)
    strengths = _clean_string_list(raw.get("strengths"), limit=4)
    gaps = _clean_string_list(raw.get("gaps"), limit=4)
    needs_followup = _coerce_bool(raw.get("needs_followup"))
    followup_reason = " ".join(str(raw.get("followup_reason") or "").split())[:220]

    if needs_followup and not followup_reason:
        followup_reason = gaps[0] if gaps else "Probe for more concrete detail and evidence."
    if not needs_followup:
        followup_reason = ""

    return AnswerEvaluation(
        relevance=relevance,
        structure=structure,
        depth=depth,
        evidence=evidence,
        clarity=clarity,
        demonstrated_level=level,
        strengths=strengths or ["Addressed the question directly."],
        gaps=gaps,
        needs_followup=needs_followup,
        followup_reason=followup_reason,
    )


def heuristic_fallback_evaluation(candidate_answer: str) -> AnswerEvaluation:
    """Deterministic fallback evaluation if the LLM call fails."""
    words = (candidate_answer or "").split()
    wc = len(words)
    if wc < 15:
        return AnswerEvaluation(
            relevance=2,
            structure=2,
            depth=1,
            evidence=1,
            clarity=2,
            demonstrated_level="novice",
            strengths=["Provided an initial response."],
            gaps=["Answer was very brief and lacked concrete details or examples."],
            needs_followup=True,
            followup_reason="Ask for a concrete example and technical/behavioral details.",
        )
    if wc < 50:
        return AnswerEvaluation(
            relevance=3,
            structure=3,
            depth=2,
            evidence=2,
            clarity=3,
            demonstrated_level="basic",
            strengths=["Communicated a clear high-level summary."],
            gaps=["Could provide deeper tradeoffs and measurable results."],
            needs_followup=True,
            followup_reason="Probe for specific tradeoffs and measurable impact.",
        )
    return AnswerEvaluation(
        relevance=3,
        structure=3,
        depth=3,
        evidence=3,
        clarity=3,
        demonstrated_level="basic",
        strengths=["Provided a structured, detailed response."],
        gaps=["Evaluate concrete metrics or edge-case handling if needed."],
        needs_followup=False,
        followup_reason="",
    )


async def evaluate_answer(
    llm: LLMClient,
    *,
    system_prompt: str,
    interview_type: InterviewType,
    current_item: PlanItem,
    question_asked: str,
    candidate_answer: str,
    followups_used: int,
    max_followups: int,
    expertise: ExpertiseState,
    recent_turns: list[TurnRecord],
    history_window: int = 6,
) -> AnswerEvaluation:
    """Run LLM evaluation call (1 of 2 per turn) and clamp/validate in code."""
    user_prompt = build_evaluate_user_prompt(
        interview_type=interview_type,
        current_item=current_item,
        question_asked=question_asked,
        candidate_answer=candidate_answer,
        followups_used=followups_used,
        max_followups=max_followups,
        expertise=expertise,
        recent_turns=recent_turns,
        history_window=history_window,
    )
    try:
        raw = await llm.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_name="answer_evaluation",
            json_schema=EVALUATE_JSON_SCHEMA,
            temperature=0.0,
            max_tokens=380,
        )
        return validate_and_clamp_evaluation(raw)
    except Exception as exc:
        logger.warning("LLM evaluation failed (%s); using heuristic fallback.", exc)
        return heuristic_fallback_evaluation(candidate_answer)
