"""Pure-code action policy for the interview state machine.

Action is ALWAYS decided in deterministic code, never delegated to the LLM.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas import EndReason, TurnAction


@dataclass(frozen=True)
class PolicyDecision:
    action: TurnAction
    next_plan_pointer: int
    next_followups_used: int
    end_reason: EndReason | None = None


def decide_action(
    *,
    needs_followup: bool,
    followups_used: int,
    max_followups: int,
    plan_pointer: int,
    total_plan_items: int,
    elapsed_seconds: float,
    duration_seconds: int,
) -> PolicyDecision:
    """Decide FOLLOWUP, NEXT, or END in deterministic code.

    Precedence:
    1. END if user-configured session duration has elapsed.
    2. FOLLOWUP if evaluation flagged needs_followup and followups_used < max_followups.
    3. NEXT if more plan items remain (advances plan_pointer, resets followups_used).
    4. END when the question plan is exhausted.
    """
    if duration_seconds > 0 and elapsed_seconds >= float(duration_seconds):
        return PolicyDecision(
            action="END",
            next_plan_pointer=plan_pointer,
            next_followups_used=followups_used,
            end_reason="duration_elapsed",
        )

    if needs_followup and followups_used < max_followups:
        return PolicyDecision(
            action="FOLLOWUP",
            next_plan_pointer=plan_pointer,
            next_followups_used=followups_used + 1,
            end_reason=None,
        )

    if plan_pointer + 1 < total_plan_items:
        return PolicyDecision(
            action="NEXT",
            next_plan_pointer=plan_pointer + 1,
            next_followups_used=0,
            end_reason=None,
        )

    return PolicyDecision(
        action="END",
        next_plan_pointer=plan_pointer,
        next_followups_used=followups_used,
        end_reason="plan_exhausted",
    )
