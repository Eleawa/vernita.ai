"""Candidate expertise profiling and adaptive difficulty hinting."""

from __future__ import annotations

from app.schemas import DemonstratedLevel, ExpertiseState, RoleLevel

LEVEL_TO_SCORE: dict[DemonstratedLevel, int] = {
    "novice": 0,
    "basic": 1,
    "advanced": 2,
    "expert": 3,
}

SCORE_TO_LEVEL: dict[int, DemonstratedLevel] = {
    0: "novice",
    1: "basic",
    2: "advanced",
    3: "expert",
}

# Role level expected ceilings: junior -> advanced, mid & senior -> expert
ROLE_CEILING_SCORE: dict[RoleLevel, int] = {
    "junior": 2,
    "mid": 3,
    "senior": 3,
}

INITIAL_SCORE_BY_ROLE: dict[RoleLevel, float] = {
    "junior": 0.0,
    "mid": 1.0,
    "senior": 2.0,
}


def score_to_level(score: float) -> DemonstratedLevel:
    idx = max(0, min(3, int(round(score))))
    return SCORE_TO_LEVEL[idx]


def compute_difficulty_hint(
    running_score: float, role_level: RoleLevel
) -> DemonstratedLevel:
    """Target difficulty = candidate current level + 1 step, capped by role ceiling."""
    current_idx = max(0, min(3, int(round(running_score))))
    ceiling_idx = ROLE_CEILING_SCORE[role_level]
    hint_idx = min(current_idx + 1, ceiling_idx)
    return SCORE_TO_LEVEL[hint_idx]


def initial_expertise_state(role_level: RoleLevel) -> ExpertiseState:
    """Create initial expertise state before the first answer is evaluated."""
    start_score = INITIAL_SCORE_BY_ROLE[role_level]
    ceiling_idx = ROLE_CEILING_SCORE[role_level]
    return ExpertiseState(
        history=[],
        running_score=start_score,
        current_level=score_to_level(start_score),
        difficulty_hint=compute_difficulty_hint(start_score, role_level),
        role_ceiling=SCORE_TO_LEVEL[ceiling_idx],
    )


def update_expertise(
    state: ExpertiseState,
    demonstrated_level: DemonstratedLevel,
    role_level: RoleLevel,
    *,
    recent_window: int = 4,
) -> ExpertiseState:
    """Update running expertise level as mean of recent mapped demonstrated_levels (0-3)."""
    history = [*state.history, demonstrated_level]
    window = history[-recent_window:] if recent_window > 0 else history
    mapped = [LEVEL_TO_SCORE[lvl] for lvl in window]
    running_score = round(sum(mapped) / len(mapped), 2)
    current_level = score_to_level(running_score)
    difficulty_hint = compute_difficulty_hint(running_score, role_level)
    ceiling_level = SCORE_TO_LEVEL[ROLE_CEILING_SCORE[role_level]]

    return ExpertiseState(
        history=history,
        running_score=running_score,
        current_level=current_level,
        difficulty_hint=difficulty_hint,
        role_ceiling=ceiling_level,
    )


def recompute_expertise_from_history(
    levels: list[DemonstratedLevel],
    role_level: RoleLevel,
    *,
    recent_window: int = 4,
) -> ExpertiseState:
    """Reconstruct ExpertiseState from a sequence of evaluated levels."""
    state = initial_expertise_state(role_level)
    for lvl in levels:
        state = update_expertise(state, lvl, role_level, recent_window=recent_window)
    return state
