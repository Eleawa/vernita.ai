"""Unit tests for all modular interviewer components and Parakeet timestamp merging."""

from __future__ import annotations

import pytest

from app.audio.stt_parakeet import merge_subword_tokens_to_words
from app.interviewer.evaluator import clamp_score, validate_and_clamp_evaluation
from app.interviewer.generator import generate_next_turn
from app.interviewer.metrics import aggregate_session_metrics, compute_answer_metrics
from app.interviewer.planner import (
    compute_num_questions,
    validate_and_repair_plan,
)
from app.interviewer.policy import decide_action
from app.interviewer.profiler import (
    initial_expertise_state,
    update_expertise,
)
from app.interviewer.prompts import build_session_system_prompt
from app.interviewer.uniqueness import check_uniqueness, question_similarity
from app.interviewer.validator import repair_turn, validate_turn
from app.llm.lfm3_client import extract_json_object
from app.schemas import (
    AnswerEvaluation,
    PlanItem,
    QuestionPlan,
    ResumeProfile,
    ResumeRoleSummary,
    WordTimestamp,
)


def _sample_resume() -> ResumeProfile:
    return ResumeProfile(
        resume_id="res123",
        filename="resume.txt",
        candidate_name="Jane Doe",
        total_experience_years=8.3,
        summary="Backend engineer with 8 years building distributed Python and Go systems.",
        top_skills=["Python", "FastAPI", "Kubernetes", "PostgreSQL"],
        roles=[
            ResumeRoleSummary(
                title="Senior Software Engineer",
                company="Acme Technologies",
                dates="2021-01–present",
                highlights=[
                    "Led migration of the billing platform to Kubernetes, cutting deploy time by 60%."
                ],
            )
        ],
        compact_text="Candidate: Jane Doe | Experience: 8.3 yrs\nSkills: Python, FastAPI, Kubernetes",
    )


# ---------------------------------------------------------------------------
# Planner tests
# ---------------------------------------------------------------------------


def test_plan_validation_priority_sort_and_exact_count():
    raw = [
        {"competency": "Testing", "angle": "How did you write CI tests?", "priority": "low"},
        {"competency": "Migrations", "angle": "payments migration at Acme: tradeoffs", "priority": "high"},
        {"competency": "Migrations", "angle": "payments migration at Acme: tradeoffs", "priority": "high"},  # dup
    ]
    plan = validate_and_repair_plan(
        raw,
        num_questions=5,
        interview_type="technical",
        resume_profile=_sample_resume(),
    )
    assert len(plan.items) == 5
    # High priority sorted first
    assert plan.items[0].priority == "high"
    ranks = {"high": 0, "medium": 1, "low": 2}
    assert [ranks[i.priority] for i in plan.items] == sorted(ranks[i.priority] for i in plan.items)
    # No plan items should be questions ending in '?'
    assert all(not item.angle.endswith("?") for item in plan.items)


def test_plan_truncates_and_derives_from_duration():
    assert compute_num_questions(15, None) == 5
    assert compute_num_questions(5, None) == 3
    assert compute_num_questions(30, None) == 10
    assert compute_num_questions(15, 4) == 4

    many = [
        {"competency": f"Topic {i}", "angle": f"angle {i}: tradeoffs", "priority": "medium"}
        for i in range(10)
    ]
    plan = validate_and_repair_plan(
        many, num_questions=4, interview_type="behavioral", resume_profile=_sample_resume()
    )
    assert len(plan.items) == 4


# ---------------------------------------------------------------------------
# Static System Prompt test
# ---------------------------------------------------------------------------


def test_static_system_prompt_contains_core_fields():
    plan = QuestionPlan(
        items=[PlanItem(competency="Architecture", angle="billing migration at Acme", priority="high")]
    )
    sp = build_session_system_prompt(
        role="Staff Backend Engineer",
        level="senior",
        interview_type="system_design",
        resume_profile=_sample_resume(),
        plan=plan,
    )
    assert "Staff Backend Engineer" in sp
    assert "senior" in sp
    assert "system_design" in sp
    assert "Jane Doe" in sp
    assert "billing migration at Acme" in sp


# ---------------------------------------------------------------------------
# Policy (pure code) tests
# ---------------------------------------------------------------------------


def test_policy_followup_next_and_plan_exhausted():
    # Needs followup and under cap -> FOLLOWUP
    d1 = decide_action(
        needs_followup=True,
        followups_used=0,
        max_followups=2,
        plan_pointer=0,
        total_plan_items=3,
        elapsed_seconds=120,
        duration_seconds=900,
    )
    assert d1.action == "FOLLOWUP"
    assert d1.next_plan_pointer == 0
    assert d1.next_followups_used == 1
    assert d1.end_reason is None

    # Needs followup but at cap -> NEXT (resets followups_used)
    d2 = decide_action(
        needs_followup=True,
        followups_used=2,
        max_followups=2,
        plan_pointer=0,
        total_plan_items=3,
        elapsed_seconds=240,
        duration_seconds=900,
    )
    assert d2.action == "NEXT"
    assert d2.next_plan_pointer == 1
    assert d2.next_followups_used == 0

    # Plan exhausted -> END
    d3 = decide_action(
        needs_followup=False,
        followups_used=0,
        max_followups=2,
        plan_pointer=2,
        total_plan_items=3,
        elapsed_seconds=400,
        duration_seconds=900,
    )
    assert d3.action == "END"
    assert d3.end_reason == "plan_exhausted"


def test_policy_duration_elapsed_overrides_followup_and_next():
    d = decide_action(
        needs_followup=True,
        followups_used=0,
        max_followups=2,
        plan_pointer=0,
        total_plan_items=5,
        elapsed_seconds=905.0,
        duration_seconds=900,
    )
    assert d.action == "END"
    assert d.end_reason == "duration_elapsed"


# ---------------------------------------------------------------------------
# Evaluator clamping tests
# ---------------------------------------------------------------------------


def test_evaluator_clamps_scores_1_to_5():
    assert clamp_score(-4) == 1
    assert clamp_score(99) == 5
    assert clamp_score("3.7") == 4
    ev = validate_and_clamp_evaluation(
        {
            "relevance": 10,
            "structure": 0,
            "depth": -2,
            "evidence": 5,
            "clarity": 4,
            "demonstrated_level": "invalid_level",
            "strengths": ["Clear explanation"],
            "gaps": ["Missing latency metrics"],
            "needs_followup": True,
            "followup_reason": "",
        }
    )
    assert (ev.relevance, ev.structure, ev.depth, ev.evidence, ev.clarity) == (5, 1, 1, 5, 4)
    assert ev.demonstrated_level in ("novice", "basic", "advanced", "expert")
    assert ev.needs_followup is True
    assert ev.followup_reason == "Missing latency metrics"


# ---------------------------------------------------------------------------
# Validator & deterministic repair tests
# ---------------------------------------------------------------------------


def test_validator_rejects_praise_long_ack_question_marks_and_closed_questions():
    violations = validate_turn(
        "Great job! That was an amazing and truly wonderful explanation of everything?",
        "Now shall we move forward?",
        "Did you migrate the database yourself.",
        action="NEXT",
    )
    assert len(violations) >= 5
    assert any("under 10 words" in v for v in violations)
    assert any("praise" in v for v in violations)
    assert any("transition" in v for v in violations)
    assert any("open-ended" in v for v in violations)

    plan_item = PlanItem(
        competency="Databases", angle="PostgreSQL sharding at Acme", priority="high"
    )
    ack, trans, q, repairs = repair_turn(
        "Great job! That was an amazing and truly wonderful explanation?",
        "Shall we move on?",
        "Did you migrate the database yourself.",
        action="NEXT",
        plan_item=plan_item,
    )
    assert repairs
    assert validate_turn(ack, trans, q, action="NEXT") == []
    assert q.startswith("How did you ")
    assert q.endswith("?")


def test_validator_allows_non_praise_substring_words():
    # "grateful" and "integrate" must NOT falsely trigger banned "great"
    v = validate_turn(
        "Thank you, understood how you integrate services.",
        "Let's discuss reliability next.",
        "What monitoring alerts helped catch regressions earliest?",
        action="NEXT",
    )
    assert v == []


def test_validator_end_action_requires_empty_question():
    assert (
        validate_turn(
            "Thank you for sharing those examples.",
            "That concludes our interview today.",
            "",
            action="END",
        )
        == []
    )
    v = validate_turn(
        "Thank you.",
        "That concludes our interview.",
        "How did that feel?",
        action="END",
    )
    assert any("END" in msg for msg in v)


# ---------------------------------------------------------------------------
# Uniqueness tests
# ---------------------------------------------------------------------------


def test_uniqueness_detects_near_duplicates_and_allows_distinct():
    prior = [
        "How did you handle zero-downtime migration of the billing platform to Kubernetes?"
    ]
    dup = check_uniqueness(
        "How did you manage the zero-downtime billing platform migration to Kubernetes?",
        prior,
        sim_threshold=0.65,
    )
    assert dup.is_unique is False
    assert dup.max_similarity >= 0.65

    distinct = check_uniqueness(
        "What conflict arose with product stakeholders when scoping quarterly milestones?",
        prior,
        sim_threshold=0.65,
    )
    assert distinct.is_unique is True
    assert distinct.max_similarity < 0.35


# ---------------------------------------------------------------------------
# Generator retry & best-of-retries test
# ---------------------------------------------------------------------------


class _RetryingFakeLLM:
    def __init__(self, responses: list[dict]):
        self.responses = list(responses)
        self.calls = 0
        self.prompts: list[str] = []

    async def chat_json(self, *, system_prompt, user_prompt, schema_name, json_schema=None, temperature=0.0, max_tokens=512):
        self.prompts.append(user_prompt)
        idx = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[idx]

    async def synthesize_speech(self, text: str, *, voice: str = "female") -> bytes:
        return b"RIFF"

    async def health(self) -> dict:
        return {"reachable": True}


@pytest.mark.asyncio
async def test_generator_retries_with_violations_and_succeeds():
    llm = _RetryingFakeLLM(
        [
            # Attempt 1: praise word + closed question
            {
                "acknowledgment": "Awesome work on that!",
                "transition": "Next topic.",
                "question": "Did you use Redis?",
                "justification": "Check caching",
            },
            # Attempt 2: clean & valid
            {
                "acknowledgment": "Thank you for explaining that.",
                "transition": "Let's look at your caching architecture.",
                "question": "What tradeoffs guided your caching strategy for high-traffic endpoints?",
                "justification": "Probe caching tradeoffs at advanced level.",
            },
        ]
    )
    ev = AnswerEvaluation(
        relevance=4, structure=4, depth=3, evidence=3, clarity=4,
        demonstrated_level="basic", strengths=["Clear"], gaps=["Caching depth"],
        needs_followup=False, followup_reason="",
    )
    turn = await generate_next_turn(
        llm,
        system_prompt="Static prompt",
        action="NEXT",
        target_item=PlanItem(competency="Caching", angle="Redis caching tradeoffs", priority="high"),
        followups_used=0,
        max_followups=2,
        expertise=initial_expertise_state("mid"),
        recent_turns=[],
        asked_questions=["Walk me through your billing migration at Acme?"],
        evaluation=ev,
    )
    assert llm.calls == 2
    assert "FIX THESE VIOLATIONS" in llm.prompts[1]
    assert turn.regeneration_count == 1
    assert turn.validation_repairs == []
    assert "Probe caching tradeoffs" not in turn.spoken_text
    assert turn.justification == "Probe caching tradeoffs at advanced level."


# ---------------------------------------------------------------------------
# Expertise profiling tests
# ---------------------------------------------------------------------------


def test_expertise_profiler_rolling_mean_and_role_ceiling():
    # Junior ceiling is "advanced"
    state = initial_expertise_state("junior")
    state = update_expertise(state, "advanced", "junior")
    state = update_expertise(state, "expert", "junior")
    # Mean of (2, 3) = 2.5 -> rounds to 2 or 3, +1 capped at junior ceiling "advanced"
    assert state.role_ceiling == "advanced"
    assert state.difficulty_hint == "advanced"

    # Senior ceiling is "expert"
    s_state = initial_expertise_state("senior")
    s_state = update_expertise(s_state, "basic", "senior")
    assert s_state.running_score == 1.0
    assert s_state.current_level == "basic"
    assert s_state.difficulty_hint == "advanced"
    s_state = update_expertise(s_state, "expert", "senior")
    s_state = update_expertise(s_state, "expert", "senior")
    assert s_state.difficulty_hint == "expert"


# ---------------------------------------------------------------------------
# Local metrics & Parakeet subword merging tests
# ---------------------------------------------------------------------------


def test_local_metrics_wpm_fillers_pauses_and_aggregation():
    words = [
        WordTimestamp(word="um", start_s=0.0, end_s=0.2),
        WordTimestamp(word="basically", start_s=0.3, end_s=0.7),
        WordTimestamp(word="we", start_s=0.8, end_s=1.0),
        WordTimestamp(word="migrated", start_s=3.5, end_s=4.0),  # 2.5s pause!
        WordTimestamp(word="you", start_s=4.1, end_s=4.2),
        WordTimestamp(word="know", start_s=4.25, end_s=4.4),
        WordTimestamp(word="everything", start_s=4.5, end_s=5.0),
    ]
    m1 = compute_answer_metrics(
        "Um, basically we migrated, you know, everything.",
        word_timestamps=words,
        response_latency_s=1.4,
    )
    assert m1.word_count == 7
    assert m1.wpm_source == "word_timestamps"
    assert m1.wpm == 84.0  # 7 words / 5.0s * 60
    assert m1.filler_counts == {"you know": 1, "um": 1, "basically": 1}
    assert m1.total_fillers == 3
    assert m1.pauses_over_2s == 1
    assert m1.longest_pause_s == 2.5
    assert m1.response_latency_s == 1.4

    # Fallback to duration_s when no timestamps
    m2 = compute_answer_metrics(
        "I mean sort of actually we scaled PostgreSQL replicas cleanly.",
        duration_s=10.0,
    )
    assert m2.wpm_source == "duration_s"
    assert m2.wpm == 60.0  # 10 words / 10s * 60
    assert m2.filler_counts == {"i mean": 1, "sort of": 1, "actually": 1}

    agg = aggregate_session_metrics([m1, m2])
    assert agg.total_answers == 2
    assert agg.total_words == 17
    assert agg.total_fillers == 6
    assert agg.total_pauses_over_2s == 1
    assert agg.avg_wpm == 72.0
    assert agg.avg_response_latency_s == 1.4


def test_parakeet_subword_merge_preserves_long_pauses():
    # SentencePiece subwords with U+2581 boundary and a 3.2s pause before "world"
    tokens = ["\u2581hel", "lo", "\u2581world", "!"]
    timestamps = [0.2, 0.32, 3.8, 3.95]
    words = merge_subword_tokens_to_words(tokens, timestamps, offset_s=1.0, segment_end_s=5.2)
    assert [w.word for w in words] == ["hello", "world"]
    assert words[0].start_s == 1.2
    # End of "hello" capped around 1.32 + 0.25 = 1.57, NOT stretched to 4.8!
    assert words[0].end_s <= 1.6
    assert words[1].start_s == 4.8
    assert words[1].start_s - words[0].end_s > 2.0


def test_extract_json_object_handles_fences_and_trailing_commas():
    raw = 'Here is the result:\n```json\n{"a": 1, "b": "ok",}\n```'
    assert extract_json_object(raw) == {"a": 1, "b": "ok"}
