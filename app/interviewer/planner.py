"""Question plan generation, validation, prioritization, and deterministic fallbacks."""

from __future__ import annotations

import logging
import re
from typing import Any

from app.config import settings
from app.interviewer.prompts import PLAN_SYSTEM_PROMPT, build_plan_user_prompt
from app.llm.lfm3_client import LLMClient
from app.schemas import (
    InterviewType,
    PlanItem,
    PriorityLevel,
    QuestionPlan,
    ResumeProfile,
    RoleLevel,
)

logger = logging.getLogger("vernita.planner")

PRIORITY_RANK: dict[PriorityLevel, int] = {"high": 0, "medium": 1, "low": 2}

PLAN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "competency": {"type": "string"},
                    "angle": {"type": "string"},
                    "priority": {
                        "type": "string",
                        "enum": ["high", "medium", "low"],
                    },
                },
                "required": ["competency", "angle", "priority"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

# Deterministic generic fallbacks per interview_type (topics/angles, never questions)
GENERIC_FALLBACKS: dict[InterviewType, list[tuple[str, str, PriorityLevel]]] = {
    "technical": [
        ("Core architecture & design", "recent system built: key technical tradeoffs", "high"),
        ("Debugging & reliability", "toughest production issue: root cause and fix", "high"),
        ("Performance optimization", "bottleneck analysis: profiling and measurable gains", "medium"),
        ("Testing & code quality", "automated testing strategy and deployment safety", "medium"),
        ("Data modeling & APIs", "schema or API evolution under backwards compatibility", "medium"),
        ("Security & observability", "monitoring, alerting, and failure recovery practices", "low"),
        ("Tooling & automation", "developer workflow improvements and CI/CD ownership", "low"),
        ("Technical debt", "refactoring legacy components while shipping features", "low"),
    ],
    "behavioral": [
        ("Ownership & impact", "high-stakes delivery: scope, obstacles, and outcome", "high"),
        ("Cross-functional collaboration", "resolving alignment or priority conflict with peers", "high"),
        ("Handling ambiguity", "navigating unclear requirements and shifting goals", "medium"),
        ("Learning from mistakes", "project setback: accountability and process change", "medium"),
        ("Mentorship & influence", "raising team standards or unblocking teammates", "medium"),
        ("Prioritization under pressure", "managing competing deadlines and scope tradeoffs", "low"),
        ("Stakeholder communication", "explaining technical risks to non-technical partners", "low"),
        ("Continuous improvement", "initiative taken beyond core role responsibilities", "low"),
    ],
    "system_design": [
        ("End-to-end architecture", "high-level service decomposition and core data flow", "high"),
        ("Scalability & bottlenecks", "handling traffic spikes, caching, and load distribution", "high"),
        ("Data storage & consistency", "database selection, partitioning, and consistency tradeoffs", "high"),
        ("Reliability & fault tolerance", "graceful degradation, retries, and disaster recovery", "medium"),
        ("API & contract design", "external interface design, versioning, and rate limiting", "medium"),
        ("Observability & operations", "SLOs, tracing, and incident mitigation design", "low"),
        ("Security & multi-tenancy", "authentication, isolation, and abuse prevention", "low"),
        ("Cost & capacity planning", "resource efficiency and scaling cost tradeoffs", "low"),
    ],
    "mixed": [
        ("Recent flagship project", "end-to-end ownership: architecture choices and impact", "high"),
        ("Technical problem solving", "complex bug or scaling challenge: investigation and resolution", "high"),
        ("Team collaboration", "working through technical disagreement or cross-team dependency", "high"),
        ("Design tradeoffs", "balancing delivery speed, maintainability, and reliability", "medium"),
        ("Execution under pressure", "handling changing priorities or tight delivery timelines", "medium"),
        ("Quality & operations", "testing, monitoring, and production readiness practices", "low"),
        ("Growth & mentorship", "sharing knowledge and improving engineering workflows", "low"),
        ("Domain depth", "core stack expertise and practical lessons learned", "low"),
    ],
}


def compute_num_questions(
    duration_minutes: int, explicit_num_questions: int | None = None
) -> int:
    """Derive target plan size from session duration when not explicitly set."""
    if explicit_num_questions is not None:
        return max(1, min(settings.max_questions, int(explicit_num_questions)))
    estimated = round(duration_minutes / max(settings.minutes_per_question, 1.0))
    return max(settings.min_questions, min(settings.max_questions, estimated))


def _clean_topic_phrase(raw: str, max_chars: int = 120) -> str:
    """Normalize a plan item into a clean topic/angle phrase (never a question sentence)."""
    text = " ".join((raw or "").split()).strip(" -•*\"'")
    if not text:
        return ""
    # Strip trailing question marks & leading interrogative question framing
    text = text.rstrip("?").strip()
    text = re.sub(
        r"^(?:can you |could you |would you |please )?"
        r"(?:tell me about |walk me through |describe |explain |how did you |what was |why did you )",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip(" :,-")
    if len(text) > max_chars:
        text = text[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."
    return text


def _normalize_priority(raw: Any) -> PriorityLevel:
    val = str(raw or "").strip().lower()
    if val in ("high", "h", "1", "p0", "p1", "critical"):
        return "high"
    if val in ("low", "l", "3", "p3"):
        return "low"
    return "medium"


def _resume_grounded_fallbacks(
    resume_profile: ResumeProfile, interview_type: InterviewType
) -> list[PlanItem]:
    """Build deterministic fallback topics grounded in the candidate's resume."""
    items: list[PlanItem] = []

    focus_suffix = {
        "technical": "implementation details and tradeoffs",
        "behavioral": "collaboration, ownership, and outcomes",
        "system_design": "architecture, scaling, and reliability tradeoffs",
        "mixed": "approach, tradeoffs, and measurable impact",
    }[interview_type]

    for idx, role in enumerate(resume_profile.roles[:3]):
        company = role.company or role.title or "recent role"
        priority: PriorityLevel = "high" if idx == 0 else "medium"
        if role.highlights:
            snippet = _clean_topic_phrase(role.highlights[0], max_chars=75)
            angle = f"{snippet} at {company}: {focus_suffix}"
        else:
            title = role.title or "Engineering work"
            angle = f"{title} at {company}: {focus_suffix}"
        items.append(
            PlanItem(
                competency=role.title or "Work experience",
                angle=_clean_topic_phrase(angle, max_chars=120),
                priority=priority,
            )
        )

    if resume_profile.top_skills:
        primary_skills = ", ".join(resume_profile.top_skills[:3])
        items.append(
            PlanItem(
                competency="Core stack mastery",
                angle=f"{primary_skills} in production: design choices and pitfalls",
                priority="medium",
            )
        )
    return items


def validate_and_repair_plan(
    raw_items: list[dict[str, Any]] | None,
    *,
    num_questions: int,
    interview_type: InterviewType,
    resume_profile: ResumeProfile,
) -> QuestionPlan:
    """Validate, deduplicate, prioritize (high first), and repair to exact num_questions."""
    cleaned: list[PlanItem] = []
    seen_keys: set[str] = set()

    def _try_add(item: PlanItem) -> None:
        comp = _clean_topic_phrase(item.competency, max_chars=60)
        angle = _clean_topic_phrase(item.angle, max_chars=120)
        if not comp or not angle:
            return
        dedupe_key = re.sub(r"[^a-z0-9]+", " ", f"{comp} {angle}".lower()).strip()
        if not dedupe_key or dedupe_key in seen_keys:
            return
        seen_keys.add(dedupe_key)
        cleaned.append(
            PlanItem(competency=comp, angle=angle, priority=item.priority)
        )

    for entry in raw_items or []:
        if not isinstance(entry, dict):
            continue
        _try_add(
            PlanItem(
                competency=str(entry.get("competency") or ""),
                angle=str(entry.get("angle") or ""),
                priority=_normalize_priority(entry.get("priority")),
            )
        )

    # Pad with resume-grounded fallbacks first, then deterministic generic fallbacks
    if len(cleaned) < num_questions:
        for fb in _resume_grounded_fallbacks(resume_profile, interview_type):
            if len(cleaned) >= num_questions:
                break
            _try_add(fb)

    generic = GENERIC_FALLBACKS.get(interview_type, GENERIC_FALLBACKS["mixed"])
    cycle = 0
    while len(cleaned) < num_questions:
        comp, angle, prio = generic[cycle % len(generic)]
        suffix = f" (part {cycle // len(generic) + 1})" if cycle >= len(generic) else ""
        _try_add(
            PlanItem(competency=comp, angle=f"{angle}{suffix}", priority=prio)
        )
        cycle += 1
        if cycle > num_questions * 4:
            cleaned.append(
                PlanItem(
                    competency=f"{interview_type.replace('_', ' ').title()} topic {len(cleaned) + 1}",
                    angle=f"practical application and tradeoffs ({len(cleaned) + 1})",
                    priority="low",
                )
            )

    # Stable sort: high -> medium -> low, then take exact num_questions
    cleaned.sort(key=lambda it: PRIORITY_RANK[it.priority])
    final_items = cleaned[:num_questions]
    return QuestionPlan(items=final_items)


async def generate_question_plan(
    llm: LLMClient,
    *,
    role: str,
    level: RoleLevel,
    interview_type: InterviewType,
    resume_profile: ResumeProfile,
    num_questions: int,
) -> QuestionPlan:
    """Make one LLM call to generate a resume-grounded question plan, then validate/repair."""
    user_prompt = build_plan_user_prompt(
        role=role,
        level=level,
        interview_type=interview_type,
        resume_profile=resume_profile,
        num_questions=num_questions,
    )

    raw_items: list[dict[str, Any]] = []
    try:
        data = await llm.chat_json(
            system_prompt=PLAN_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_name="question_plan",
            json_schema=PLAN_JSON_SCHEMA,
            temperature=0.1,
            max_tokens=min(900, 110 * num_questions + 150),
        )
        if isinstance(data.get("items"), list):
            raw_items = data["items"]
    except Exception as exc:
        logger.warning("LLM plan generation failed (%s); using deterministic fallback.", exc)

    return validate_and_repair_plan(
        raw_items,
        num_questions=num_questions,
        interview_type=interview_type,
        resume_profile=resume_profile,
    )
