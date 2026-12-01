"""Final interview report generator.

Rules:
- Aggregates stored evaluations and local metrics purely in code (averages,
  dimension scores, score trend across questions, expertise progression).
- Backfills any missing candidate evaluations at report time and persists them.
- Uses LLM calls ONLY for:
  1. Per-question `better_answer`
  2. One overall pass giving `{summary, top_improvements[3], strengths[]}`
- All LLM JSON responses are schema-validated with deterministic fallbacks.
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import settings
from app.interviewer.evaluator import evaluate_answer
from app.interviewer.metrics import aggregate_session_metrics, compute_answer_metrics
from app.interviewer.profiler import (
    LEVEL_TO_SCORE,
    recompute_expertise_from_history,
)
from app.interviewer.prompts import (
    build_better_answer_user_prompt,
    build_overall_report_user_prompt,
)
from app.llm.lfm3_client import LLMClient
from app.schemas import (
    AnswerEvaluation,
    AnswerMetrics,
    InterviewReport,
    OverallReportSummary,
    PlanItem,
    QuestionReportItem,
    ResumeProfile,
    SessionRecord,
    TrendPoint,
    TurnRecord,
)
from app.storage import Storage, parse_iso, utc_now_iso

logger = logging.getLogger("vernita.report")

BETTER_ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"better_answer": {"type": "string"}},
    "required": ["better_answer"],
    "additionalProperties": False,
}

OVERALL_REPORT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "top_improvements": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 3,
            "maxItems": 3,
        },
        "strengths": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["summary", "top_improvements", "strengths"],
    "additionalProperties": False,
}

_DIMENSIONS: tuple[str, ...] = (
    "relevance",
    "structure",
    "depth",
    "evidence",
    "clarity",
)


def _pair_qa_turns(
    turns: list[TurnRecord], session: SessionRecord
) -> list[tuple[TurnRecord | None, TurnRecord, PlanItem]]:
    """Pair each candidate answer turn with its preceding interviewer question & plan item."""
    pairs: list[tuple[TurnRecord | None, TurnRecord, PlanItem]] = []
    last_interviewer: TurnRecord | None = None

    for turn in turns:
        if turn.role == "interviewer":
            last_interviewer = turn
        elif turn.role == "candidate":
            plan_idx = turn.plan_index
            if 0 <= plan_idx < len(session.plan.items):
                plan_item = session.plan.items[plan_idx]
            elif session.plan.items:
                plan_item = session.plan.items[-1]
            else:
                plan_item = PlanItem(
                    competency="General experience",
                    angle="project background and impact",
                    priority="medium",
                )
            pairs.append((last_interviewer, turn, plan_item))
    return pairs


def _fallback_better_answer(
    *,
    interview_type: str,
    plan_item: PlanItem,
    evaluation: AnswerEvaluation,
) -> str:
    gap_hint = (
        evaluation.gaps[0]
        if evaluation.gaps
        else "concrete technical decisions, tradeoffs, and measurable outcomes"
    )
    if interview_type == "behavioral":
        return (
            f"Frame your response around {plan_item.angle} using STAR: briefly state the "
            f"Situation and Task, detail the specific Actions you personally drove, and close "
            f"with a quantified Result. Make sure to address: {gap_hint}."
        )
    return (
        f"Start with a clear summary of your role in {plan_item.angle}, walk step-by-step "
        f"through the key architecture or implementation tradeoffs you evaluated, and cite "
        f"concrete metrics or production outcomes. Specifically strengthen: {gap_hint}."
    )


async def _generate_better_answer(
    llm: LLMClient,
    *,
    session: SessionRecord,
    plan_item: PlanItem,
    question: str,
    answer: str,
    evaluation: AnswerEvaluation,
) -> str:
    prompt = build_better_answer_user_prompt(
        role=session.role,
        level=session.level,
        interview_type=session.interview_type,
        competency=plan_item.competency,
        angle=plan_item.angle,
        question=question,
        candidate_answer=answer,
        evaluation=evaluation,
    )
    try:
        raw = await llm.chat_json(
            system_prompt=session.system_prompt,
            user_prompt=prompt,
            schema_name="better_answer",
            json_schema=BETTER_ANSWER_SCHEMA,
            temperature=0.2,
            max_tokens=320,
        )
        text = " ".join(str(raw.get("better_answer") or "").split()).strip()
        if len(text) >= 25:
            return text
    except Exception as exc:
        logger.warning("better_answer LLM call failed (%s); using fallback.", exc)

    return _fallback_better_answer(
        interview_type=session.interview_type,
        plan_item=plan_item,
        evaluation=evaluation,
    )


def _validate_and_repair_overall(
    raw: dict[str, Any] | None,
    *,
    session: SessionRecord,
    overall_score: float,
    dimension_averages: dict[str, float],
    final_level: str,
    question_items: list[QuestionReportItem],
) -> OverallReportSummary:
    raw = raw or {}
    summary = " ".join(str(raw.get("summary") or "").split()).strip()

    raw_impr = raw.get("top_improvements")
    improvements: list[str] = []
    if isinstance(raw_impr, list):
        for item in raw_impr:
            s = " ".join(str(item or "").split()).strip()
            if s and s not in improvements:
                improvements.append(s[:220])

    raw_str = raw.get("strengths")
    strengths: list[str] = []
    if isinstance(raw_str, list):
        for item in raw_str:
            s = " ".join(str(item or "").split()).strip()
            if s and s not in strengths:
                strengths.append(s[:220])

    # Deterministic fallbacks derived from stored evaluations & dimension scores
    sorted_dims = sorted(dimension_averages.items(), key=lambda kv: kv[1])
    lowest_dims = [k for k, _ in sorted_dims[:3]]
    highest_dims = [k for k, _ in sorted_dims[-2:]]

    collected_gaps = [g for q in question_items for g in q.evaluation.gaps]
    collected_strengths = [s for q in question_items for s in q.evaluation.strengths]

    if not summary:
        if question_items:
            summary = (
                f"Completed {len(question_items)} answered question(s) for the "
                f"{session.level} {session.role} ({session.interview_type}) interview, "
                f"achieving an overall score of {overall_score:.2f}/5 and demonstrating "
                f"{final_level}-level proficiency."
            )
        else:
            summary = (
                f"The {session.level} {session.role} interview ended before any "
                f"candidate answers were recorded."
            )

    # Guarantee exactly 3 top_improvements
    fallback_improvements = [
        *collected_gaps,
        *(
            f"Strengthen {dim} by giving clearer structure, concrete tradeoffs, and measurable outcomes."
            for dim in lowest_dims
        ),
        "Anchor answers with quantified impact and specific personal ownership.",
        "Keep explanations structured from high-level context down to technical details.",
        "Pause briefly before answering to organize key points and reduce filler words.",
    ]
    for fb in fallback_improvements:
        if len(improvements) >= 3:
            break
        cleaned = " ".join(fb.split()).strip()
        if cleaned and cleaned not in improvements:
            improvements.append(cleaned[:220])
    improvements = improvements[:3]

    if not strengths:
        for fb in [
            *collected_strengths,
            *(f"Consistent performance on {dim}." for dim in highest_dims),
            "Engaged constructively throughout the interview.",
        ]:
            cleaned = " ".join(fb.split()).strip()
            if cleaned and cleaned not in strengths:
                strengths.append(cleaned[:220])
            if len(strengths) >= 3:
                break

    return OverallReportSummary(
        summary=summary,
        top_improvements=improvements,
        strengths=strengths[:5],
    )


async def generate_report(
    llm: LLMClient,
    storage: Storage,
    *,
    session: SessionRecord,
    resume_profile: ResumeProfile,
    turns: list[TurnRecord],
) -> InterviewReport:
    """Compute final interview report with code aggregation, missing eval backfill, and LLM summaries."""
    pairs = _pair_qa_turns(turns, session)
    backfilled = 0

    # 1. Backfill any missing evaluations & ensure metrics exist
    evaluated_pairs: list[tuple[TurnRecord | None, TurnRecord, PlanItem, AnswerEvaluation, AnswerMetrics]] = []
    running_expertise = session.expertise
    eval_history_levels = []

    for idx, (q_turn, a_turn, plan_item) in enumerate(pairs):
        question_text = (
            (q_turn.question or q_turn.text)
            if q_turn is not None
            else f"Discuss {plan_item.angle}."
        )
        metrics = a_turn.metrics or compute_answer_metrics(
            a_turn.text,
            word_timestamps=a_turn.word_timestamps,
            pause_threshold_s=settings.pause_threshold_seconds,
        )
        evaluation = a_turn.evaluation
        if evaluation is None:
            prior_turns = [t for t in turns if t.turn_index < a_turn.turn_index]
            evaluation = await evaluate_answer(
                llm,
                system_prompt=session.system_prompt,
                interview_type=session.interview_type,
                current_item=plan_item,
                question_asked=question_text,
                candidate_answer=a_turn.text,
                followups_used=1 if a_turn.is_followup else 0,
                max_followups=settings.max_followups,
                expertise=running_expertise,
                recent_turns=prior_turns,
                history_window=settings.history_turns_window,
            )
            a_turn.evaluation = evaluation
            if a_turn.turn_id is not None:
                storage.update_turn_evaluation(a_turn.turn_id, evaluation)
            backfilled += 1

        eval_history_levels.append(evaluation.demonstrated_level)
        evaluated_pairs.append((q_turn, a_turn, plan_item, evaluation, metrics))

    # 2. Pure-code aggregation: dimension scores, overall score, trend, expertise, metrics
    if evaluated_pairs:
        dimension_averages = {
            dim: round(
                sum(getattr(ev, dim) for _, _, _, ev, _ in evaluated_pairs)
                / len(evaluated_pairs),
                2,
            )
            for dim in _DIMENSIONS
        }
        overall_score = round(
            sum(dimension_averages.values()) / len(_DIMENSIONS), 2
        )
    else:
        dimension_averages = {dim: 0.0 for dim in _DIMENSIONS}
        overall_score = 0.0

    score_trend: list[TrendPoint] = []
    for q_num, (_, a_turn, plan_item, ev, _) in enumerate(evaluated_pairs, start=1):
        score_trend.append(
            TrendPoint(
                question_number=q_num,
                turn_index=a_turn.turn_index,
                plan_index=a_turn.plan_index,
                competency=plan_item.competency,
                average_score=ev.average_score,
                demonstrated_level=ev.demonstrated_level,
                level_score=LEVEL_TO_SCORE[ev.demonstrated_level],
            )
        )

    final_expertise = (
        recompute_expertise_from_history(
            eval_history_levels,
            session.level,
            recent_window=settings.expertise_recent_window,
        )
        if eval_history_levels
        else session.expertise
    )

    session_metrics = aggregate_session_metrics(
        [m for _, _, _, _, m in evaluated_pairs]
    )

    # 3. LLM calls ONLY for per-question `better_answer`
    question_items: list[QuestionReportItem] = []
    for q_turn, a_turn, plan_item, ev, metrics in evaluated_pairs:
        question_text = (
            (q_turn.question or q_turn.text)
            if q_turn is not None
            else f"Walk me through {plan_item.angle}?"
        )
        better = await _generate_better_answer(
            llm,
            session=session,
            plan_item=plan_item,
            question=question_text,
            answer=a_turn.text,
            evaluation=ev,
        )
        question_items.append(
            QuestionReportItem(
                turn_index=a_turn.turn_index,
                plan_index=a_turn.plan_index,
                competency=plan_item.competency,
                angle=plan_item.angle,
                is_followup=a_turn.is_followup,
                question=question_text,
                answer=a_turn.text,
                evaluation=ev,
                metrics=metrics,
                better_answer=better,
            )
        )

    # 4. Single overall LLM pass giving {summary, top_improvements[3], strengths[]}
    raw_overall: dict[str, Any] | None = None
    if question_items:
        digest_lines = [
            f"Q{i + 1} [{q.competency}] avg={q.evaluation.average_score}/5 "
            f"({q.evaluation.demonstrated_level}) | strengths={'; '.join(q.evaluation.strengths[:2])} "
            f"| gaps={'; '.join(q.evaluation.gaps[:2])}"
            for i, q in enumerate(question_items)
        ]
        metrics_digest = (
            f"answers={session_metrics.total_answers}, avg_words={session_metrics.avg_words_per_answer}, "
            f"avg_wpm={session_metrics.avg_wpm or 'n/a'}, fillers={session_metrics.total_fillers}, "
            f"pauses_over_2s={session_metrics.total_pauses_over_2s}"
        )
        overall_prompt = build_overall_report_user_prompt(
            role=session.role,
            level=session.level,
            interview_type=session.interview_type,
            overall_score=overall_score,
            dimension_averages=dimension_averages,
            final_level=final_expertise.current_level,
            question_digest="\n".join(digest_lines),
            metrics_digest=metrics_digest,
        )
        try:
            raw_overall = await llm.chat_json(
                system_prompt=session.system_prompt,
                user_prompt=overall_prompt,
                schema_name="overall_report",
                json_schema=OVERALL_REPORT_SCHEMA,
                temperature=0.1,
                max_tokens=420,
            )
        except Exception as exc:
            logger.warning("Overall report LLM pass failed (%s); using fallback.", exc)

    overall = _validate_and_repair_overall(
        raw_overall,
        session=session,
        overall_score=overall_score,
        dimension_averages=dimension_averages,
        final_level=final_expertise.current_level,
        question_items=question_items,
    )

    started_dt = parse_iso(session.started_at)
    ended_dt = parse_iso(session.ended_at) if session.ended_at else parse_iso(utc_now_iso())
    elapsed_seconds = round(max(0.0, (ended_dt - started_dt).total_seconds()), 1)

    report = InterviewReport(
        session_id=session.session_id,
        candidate_name=resume_profile.candidate_name,
        role=session.role,
        level=session.level,
        interview_type=session.interview_type,
        status=session.status,
        end_reason=session.end_reason,
        duration_minutes=session.duration_minutes,
        elapsed_seconds=elapsed_seconds,
        generated_at=utc_now_iso(),
        overall_score=overall_score,
        dimension_averages=dimension_averages,
        score_trend=score_trend,
        final_expertise_level=final_expertise.current_level,
        final_expertise_score=final_expertise.running_score,
        session_metrics=session_metrics,
        overall=overall,
        questions=question_items,
        evaluations_backfilled=backfilled,
    )
    storage.save_report(report)
    return report
