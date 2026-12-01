"""Next-turn generation (LLM Call 2 of 2) with validation retries, uniqueness checks, and repair."""

from __future__ import annotations

import logging
from typing import Any

from app.interviewer.prompts import build_generate_user_prompt
from app.interviewer.uniqueness import check_uniqueness
from app.interviewer.validator import compose_spoken_text, repair_turn, validate_turn
from app.llm.lfm3_client import LLMClient
from app.schemas import (
    AnswerEvaluation,
    ExpertiseState,
    GeneratedTurn,
    PlanItem,
    TurnAction,
    TurnRecord,
)

logger = logging.getLogger("vernita.generator")

TURN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "acknowledgment": {"type": "string"},
        "transition": {"type": "string"},
        "question": {"type": "string"},
        "justification": {"type": "string"},
    },
    "required": ["acknowledgment", "transition", "question", "justification"],
    "additionalProperties": False,
}

# Slight temperature ramp on retries so a 2B model produces fresh wording
_RETRY_TEMPERATURES: tuple[float, ...] = (0.15, 0.35, 0.55, 0.7)


async def generate_next_turn(
    llm: LLMClient,
    *,
    system_prompt: str,
    action: TurnAction,
    target_item: PlanItem,
    followups_used: int,
    max_followups: int,
    expertise: ExpertiseState,
    recent_turns: list[TurnRecord],
    asked_questions: list[str],
    evaluation: AnswerEvaluation,
    parent_question: str | None = None,
    max_retries: int = 3,
    sim_threshold: float = 0.65,
    followup_parent_threshold: float = 0.78,
    history_window: int = 6,
) -> GeneratedTurn:
    """Generate, validate, deduplicate, and deterministically repair the next turn."""
    violations: list[str] = []
    best_candidate: tuple[int, float, dict[str, str]] | None = None
    regeneration_count = 0

    total_attempts = 1 + max(0, max_retries)

    for attempt in range(total_attempts):
        user_prompt = build_generate_user_prompt(
            action=action,
            target_item=target_item,
            followups_used=followups_used,
            max_followups=max_followups,
            expertise=expertise,
            recent_turns=recent_turns,
            asked_questions=asked_questions,
            evaluation=evaluation,
            history_window=history_window,
            violations=violations if attempt > 0 else None,
        )
        temp = _RETRY_TEMPERATURES[min(attempt, len(_RETRY_TEMPERATURES) - 1)]

        try:
            raw = await llm.chat_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema_name="interviewer_turn",
                json_schema=TURN_JSON_SCHEMA,
                temperature=temp,
                max_tokens=320,
            )
        except Exception as exc:
            logger.warning("LLM generate attempt %d failed: %s", attempt + 1, exc)
            violations = [f"Previous call failed to return valid JSON ({exc})."]
            if attempt > 0:
                regeneration_count += 1
            continue

        ack = str(raw.get("acknowledgment") or "").strip()
        trans = str(raw.get("transition") or "").strip()
        question = str(raw.get("question") or "").strip()
        justification = str(raw.get("justification") or "").strip()

        rule_violations = validate_turn(ack, trans, question, action=action)

        uniq_sim = 0.0
        uniq_violations: list[str] = []
        if action != "END" and question:
            uniq = check_uniqueness(
                question,
                asked_questions,
                sim_threshold=sim_threshold,
                is_followup=(action == "FOLLOWUP"),
                parent_question=parent_question,
                followup_parent_threshold=followup_parent_threshold,
            )
            uniq_sim = uniq.max_similarity
            if not uniq.is_unique:
                uniq_violations.append(
                    f"question is too similar (similarity={uniq.max_similarity:.2f} >= "
                    f"{uniq.threshold_used:.2f}) to a previously asked question: "
                    f'"{uniq.most_similar_question}". Ask from a genuinely different angle.'
                )

        all_violations = [*rule_violations, *uniq_violations]
        candidate_data = {
            "acknowledgment": ack,
            "transition": trans,
            "question": question,
            "justification": justification,
        }

        # Rank best candidate: fewest violations first, then lowest similarity
        rank = (len(all_violations), uniq_sim)
        if best_candidate is None or rank < (best_candidate[0], best_candidate[1]):
            best_candidate = (rank[0], rank[1], candidate_data)

        if not all_violations:
            return GeneratedTurn(
                acknowledgment=ack,
                transition=trans,
                question=question,
                justification=justification,
                spoken_text=compose_spoken_text(ack, trans, question),
                regeneration_count=attempt,
                validation_repairs=[],
                max_similarity=uniq_sim,
            )

        violations = all_violations
        if attempt < total_attempts - 1:
            regeneration_count = attempt + 1

    # Retries exhausted: take best candidate and repair deterministically
    chosen = (
        best_candidate[2]
        if best_candidate is not None
        else {"acknowledgment": "", "transition": "", "question": "", "justification": "Deterministic fallback after generation failures."}
    )
    max_sim = best_candidate[1] if best_candidate is not None else 0.0

    ack, trans, question, repairs = repair_turn(
        chosen["acknowledgment"],
        chosen["transition"],
        chosen["question"],
        action=action,
        plan_item=target_item,
    )

    # Re-evaluate similarity of repaired question for debug transparency
    if action != "END" and question:
        uniq = check_uniqueness(
            question,
            asked_questions,
            sim_threshold=sim_threshold,
            is_followup=(action == "FOLLOWUP"),
            parent_question=parent_question,
            followup_parent_threshold=followup_parent_threshold,
        )
        max_sim = uniq.max_similarity

    return GeneratedTurn(
        acknowledgment=ack,
        transition=trans,
        question=question,
        justification=chosen["justification"] or f"Action={action}; plan={target_item.competency}",
        spoken_text=compose_spoken_text(ack, trans, question),
        regeneration_count=regeneration_count,
        validation_repairs=repairs,
        max_similarity=max_sim,
    )
