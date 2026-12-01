"""Prompt templates for Vernita AI Interviewer.

Design rules:
- The session system prompt is built ONCE per session from a static persona/rules
  template filled with role, level, interview type, compact resume summary, and
  question plan. It is NEVER mutated mid-session (enabling llama.cpp KV prefix caching).
- All per-turn dynamic context goes in the user message and stays compact for a 2B model.
"""

from __future__ import annotations

from app.schemas import (
    AnswerEvaluation,
    ExpertiseState,
    InterviewType,
    PlanItem,
    QuestionPlan,
    ResumeProfile,
    RoleLevel,
    TurnAction,
    TurnRecord,
)

# ---------------------------------------------------------------------------
# Static Session System Prompt (filled ONCE per session, never mutated)
# ---------------------------------------------------------------------------

_SESSION_SYSTEM_TEMPLATE = """You are Vernita, a professional, neutral AI interviewer.
Role: {role} | Level: {level} | Type: {interview_type}

Rules:
- Stay objective, concise, and grounded in the candidate's resume.
- Never praise or flatter (no great, excellent, amazing, perfect, awesome, fantastic, wonderful, good job).
- Always follow the exact JSON schema requested in the user message.
- Keep spoken responses natural, clear, and concise.

Candidate Resume Summary:
{resume_summary}

Interview Plan (topics in priority order):
{plan_lines}"""


def format_plan_lines(plan: QuestionPlan) -> str:
    lines = []
    for idx, item in enumerate(plan.items, start=1):
        lines.append(
            f"{idx}. [{item.priority.upper()}] {item.competency} — {item.angle}"
        )
    return "\n".join(lines) if lines else "1. [HIGH] Core experience — recent project walkthrough"


def build_session_system_prompt(
    *,
    role: str,
    level: RoleLevel,
    interview_type: InterviewType,
    resume_profile: ResumeProfile,
    plan: QuestionPlan,
) -> str:
    """Build the immutable session system prompt once at session start."""
    resume_summary = resume_profile.compact_text or "No detailed resume text extracted."
    return _SESSION_SYSTEM_TEMPLATE.format(
        role=role.strip(),
        level=level,
        interview_type=interview_type,
        resume_summary=resume_summary,
        plan_lines=format_plan_lines(plan),
    )


# ---------------------------------------------------------------------------
# Question Plan Prompts (one-shot before session system prompt is finalized)
# ---------------------------------------------------------------------------

PLAN_SYSTEM_PROMPT = (
    "You design concise interview topic plans grounded in a candidate's resume. "
    "Return valid JSON only. Plan items must be short topics/angles, NOT full questions."
)


def build_plan_user_prompt(
    *,
    role: str,
    level: RoleLevel,
    interview_type: InterviewType,
    resume_profile: ResumeProfile,
    num_questions: int,
) -> str:
    return (
        f"Create an interview plan of exactly {num_questions} distinct topic items.\n"
        f"Role: {role} | Level: {level} | Interview Type: {interview_type}\n\n"
        f"Resume Summary:\n{resume_profile.compact_text}\n\n"
        "Requirements:\n"
        f"- Return JSON: {{\"items\": [{{\"competency\": \"...\", \"angle\": \"...\", \"priority\": \"high|medium|low\"}}]}}\n"
        "- Ground angles in concrete resume projects, companies, or skills "
        '(e.g. "billing migration at Acme: architecture tradeoffs").\n'
        "- Items are short topics/angles, NOT question sentences (no question marks).\n"
        "- Put the highest-priority topics first."
    )


# ---------------------------------------------------------------------------
# Opening Question Prompt
# ---------------------------------------------------------------------------


def build_opening_user_prompt(
    *,
    first_item: PlanItem,
    candidate_name: str | None,
) -> str:
    name_note = f"Candidate name: {candidate_name}." if candidate_name else ""
    return (
        "TASK: GENERATE OPENING QUESTION.\n"
        f"{name_note}\n"
        f"First plan topic: {first_item.competency} — {first_item.angle}\n"
        "Difficulty: easy warm-up grounded in the candidate's resume.\n\n"
        "Return JSON with keys: acknowledgment, transition, question, justification.\n"
        "- acknowledgment: brief neutral greeting under 10 words, no '?', ends with '.'.\n"
        "- transition: brief warm-up framing, no '?', ends with '.'.\n"
        "- question: one easy open-ended question grounded in the resume, ending with '?'. "
        "Do NOT start with is/are/was/were/do/does/did/has/have/had/will.\n"
        "- justification: brief private note (never shown to candidate)."
    )


# ---------------------------------------------------------------------------
# Per-Turn Context Formatting (compact for 2B model)
# ---------------------------------------------------------------------------


def format_recent_turns(turns: list[TurnRecord], window: int = 6) -> str:
    recent = turns[-window:] if window > 0 else turns
    if not recent:
        return "(none yet)"
    lines = []
    for t in recent:
        speaker = "Interviewer" if t.role == "interviewer" else "Candidate"
        snippet = " ".join(t.text.split())
        if len(snippet) > 260:
            snippet = snippet[:257].rsplit(" ", 1)[0] + "..."
        lines.append(f"{speaker}: {snippet}")
    return "\n".join(lines)


def format_asked_questions(questions: list[str]) -> str:
    if not questions:
        return "(none)"
    return "\n".join(f"- {q}" for q in questions[-12:])


# ---------------------------------------------------------------------------
# Per-Turn EVALUATE Prompt (Call 1 of 2)
# ---------------------------------------------------------------------------


def build_evaluate_user_prompt(
    *,
    interview_type: InterviewType,
    current_item: PlanItem,
    question_asked: str,
    candidate_answer: str,
    followups_used: int,
    max_followups: int,
    expertise: ExpertiseState,
    recent_turns: list[TurnRecord],
    history_window: int = 6,
) -> str:
    structure_note = (
        "structure (1-5, score STAR: Situation, Task, Action, Result)"
        if interview_type == "behavioral"
        else "structure (1-5, logical organization and clarity of flow)"
    )
    return (
        "TASK: EVALUATE CANDIDATE ANSWER.\n"
        f"Current plan item: {current_item.competency} — {current_item.angle}\n"
        f"Follow-ups used on this topic: {followups_used}/{max_followups}\n"
        f"Current candidate expertise level: {expertise.current_level} "
        f"(running score {expertise.running_score:.2f}/3.0)\n\n"
        f"Recent conversation:\n{format_recent_turns(recent_turns, history_window)}\n\n"
        f"Question asked: {question_asked}\n"
        f"Candidate answer: {candidate_answer}\n\n"
        "Return JSON with exact keys:\n"
        "- relevance (int 1-5)\n"
        f"- {structure_note}\n"
        "- depth (int 1-5)\n"
        "- evidence (int 1-5, concrete examples/metrics/tradeoffs)\n"
        "- clarity (int 1-5)\n"
        "- demonstrated_level (novice|basic|advanced|expert)\n"
        "- strengths (list of 1-3 short strings)\n"
        "- gaps (list of 0-3 short strings)\n"
        "- needs_followup (boolean: true only if critical gap or vague claim needs probing)\n"
        "- followup_reason (short string, empty if needs_followup is false)"
    )


# ---------------------------------------------------------------------------
# Per-Turn GENERATE Prompt (Call 2 of 2)
# ---------------------------------------------------------------------------


def build_generate_user_prompt(
    *,
    action: TurnAction,
    target_item: PlanItem,
    followups_used: int,
    max_followups: int,
    expertise: ExpertiseState,
    recent_turns: list[TurnRecord],
    asked_questions: list[str],
    evaluation: AnswerEvaluation,
    history_window: int = 6,
    violations: list[str] | None = None,
) -> str:
    violation_block = ""
    if violations:
        joined = "\n".join(f"- {v}" for v in violations)
        violation_block = f"\nFIX THESE VIOLATIONS FROM PREVIOUS ATTEMPT:\n{joined}\n"

    if action == "END":
        return (
            "TASK: GENERATE CLOSING TURN (ACTION = END).\n"
            f"Recent conversation:\n{format_recent_turns(recent_turns, history_window)}\n\n"
            "Return JSON with exact keys: acknowledgment, transition, question, justification.\n"
            "- acknowledgment: under 10 words, neutral (NO praise words), no '?', ends with '.'.\n"
            "- transition: polite 1-sentence closing thanking the candidate and concluding the interview, "
            "no '?', ends with '.'.\n"
            "- question: MUST be empty string \"\".\n"
            "- justification: brief private note explaining session wrap-up."
            f"{violation_block}"
        )

    action_hint = (
        f"Probe the specific gap: {evaluation.followup_reason or ', '.join(evaluation.gaps) or 'ask for deeper concrete detail'}."
        if action == "FOLLOWUP"
        else f"Move to the new topic and ask a fresh question grounded in: {target_item.competency} — {target_item.angle}."
    )

    return (
        f"TASK: GENERATE NEXT INTERVIEWER TURN (ACTION = {action}).\n"
        f"Target plan item: {target_item.competency} — {target_item.angle}\n"
        f"Guidance: {action_hint}\n"
        f"Follow-ups used: {followups_used}/{max_followups}\n"
        f"Candidate level: {expertise.current_level} | Target difficulty hint: {expertise.difficulty_hint}\n\n"
        f"Recent conversation:\n{format_recent_turns(recent_turns, history_window)}\n\n"
        f"Questions already asked (DO NOT repeat or closely paraphrase):\n"
        f"{format_asked_questions(asked_questions)}\n\n"
        "Return JSON with exact keys: acknowledgment, transition, question, justification.\n"
        "- acknowledgment: brief neutral acknowledgment of the candidate's answer (NOT a greeting or 'thank you for the interview'), under 10 words, neutral (NO praise words like great/excellent/amazing/perfect/awesome/fantastic/wonderful/good job), no '?', ends with '.'.\n"
        "- transition: 1 short bridging sentence, no '?', ends with '.'.\n"
        "- question: 1 focused open-ended question at the target difficulty, ending with '?'. "
        "MUST NOT start with is/are/was/were/do/does/did/has/have/had/will.\n"
        "- justification: brief private reasoning for this question (never shown to candidate)."
        f"{violation_block}"
    )


# ---------------------------------------------------------------------------
# Report Prompts
# ---------------------------------------------------------------------------


def build_better_answer_user_prompt(
    *,
    role: str,
    level: RoleLevel,
    interview_type: InterviewType,
    competency: str,
    angle: str,
    question: str,
    candidate_answer: str,
    evaluation: AnswerEvaluation,
) -> str:
    gaps_text = ", ".join(evaluation.gaps) if evaluation.gaps else "add more concrete detail and metrics"
    return (
        "TASK: WRITE A STRONGER MODEL ANSWER FOR THE REPORT.\n"
        f"Role: {role} ({level}, {interview_type})\n"
        f"Topic: {competency} — {angle}\n"
        f"Question: {question}\n"
        f"Candidate answer: {candidate_answer}\n"
        f"Key gaps identified: {gaps_text}\n\n"
        "Return JSON: {\"better_answer\": \"...\"}.\n"
        "Write a concise, concrete 3-5 sentence example answer tailored to the candidate's resume "
        "that fixes the gaps (use STAR structure if behavioral)."
    )


def build_overall_report_user_prompt(
    *,
    role: str,
    level: RoleLevel,
    interview_type: InterviewType,
    overall_score: float,
    dimension_averages: dict[str, float],
    final_level: str,
    question_digest: str,
    metrics_digest: str,
) -> str:
    dims = ", ".join(f"{k}={v:.2f}/5" for k, v in dimension_averages.items())
    return (
        "TASK: WRITE FINAL INTERVIEW REPORT SUMMARY.\n"
        f"Role: {role} ({level}, {interview_type})\n"
        f"Overall score: {overall_score:.2f}/5 | Dimensions: {dims}\n"
        f"Demonstrated level: {final_level}\n"
        f"Speech metrics: {metrics_digest}\n\n"
        f"Per-question highlights:\n{question_digest}\n\n"
        "Return JSON with exact keys:\n"
        "- summary: 2-4 sentence objective assessment of performance.\n"
        "- top_improvements: array of EXACTLY 3 specific, actionable improvements.\n"
        "- strengths: array of 2-4 concrete strengths observed."
    )
