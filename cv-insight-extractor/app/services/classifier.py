"""Heuristic resume-vs-not-resume classification."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.schemas import ContactInfo
from app.services.experience import RANGE_RE
from app.services.sections import ResumeSections
from app.services.text import has_title_keyword, is_bullet

_CORE_SECTIONS = ("experience", "education", "skills", "summary", "projects", "certifications")

TYPE_LABELS = {
    "cover_letter": "a cover letter",
    "job_posting": "a job description",
    "invoice": "an invoice",
    "recipe": "a recipe",
    "legal": "a legal document",
}


@dataclass(frozen=True)
class _TypeRule:
    category: str
    patterns: tuple[re.Pattern[str], ...]
    threshold: int
    penalty: float
    strong: re.Pattern[str] | None = None


_TYPE_RULES = (
    _TypeRule(
        category="cover_letter",
        patterns=(
            re.compile(r"\bdear\s+(?:hiring\s+manager|hiring\s+team|sir|madam)\b", re.I),
            re.compile(r"\bi(?:'m| am)\s+writing\s+to\s+(?:apply|express)\b", re.I),
            re.compile(r"\b(?:sincerely|yours\s+faithfully|yours\s+truly)\b", re.I),
            re.compile(r"\bapplication\s+for\s+(?:the|a|an)\b", re.I),
            re.compile(r"\bthank\s+you\s+for\s+(?:your|considering)\b", re.I),
            re.compile(r"\b(?:best|kind)\s+regards\b", re.I),
        ),
        threshold=2,
        penalty=0.25,
        strong=re.compile(r"\bdear\s+(?:hiring\s+manager|hiring\s+team|sir|madam)\b", re.I),
    ),
    _TypeRule(
        category="job_posting",
        patterns=(
            re.compile(r"\bjob\s+description\b", re.I),
            re.compile(r"\bwe(?:'re|\s+are)\s+(?:looking|seeking|hiring)\b", re.I),
            re.compile(r"\b(?:responsibilities|duties)\s+(?:include|will\s+include)\b", re.I),
            re.compile(r"\bwhat\s+you(?:'ll|\s+will)\s+do\b", re.I),
            re.compile(r"\bequal\s+opportunity\s+employer\b", re.I),
            re.compile(r"\bsalary\s+range\b", re.I),
            re.compile(r"\bapply\s+(?:now|today|at)\b", re.I),
            re.compile(r"\bfull[ -]time\s+position\b", re.I),
            re.compile(r"\b(?:requirements|qualifications)\b", re.I),
            re.compile(r"\b(?:benefits|perks)\b", re.I),
        ),
        threshold=3,
        penalty=0.30,
        strong=re.compile(
            r"\b(?:job\s+description|we(?:'re|\s+are)\s+(?:looking|seeking|hiring))\b",
            re.I,
        ),
    ),
    _TypeRule(
        category="invoice",
        patterns=(
            re.compile(r"\binvoice\s*(?:#|no\.?|number)\b", re.I),
            re.compile(r"\bbill(?:ed)?\s+to\b", re.I),
            re.compile(r"\b(?:total|amount|balance)\s+due\b", re.I),
            re.compile(r"\bsubtotal\b", re.I),
            re.compile(r"\bpayment\s+terms\b", re.I),
            re.compile(r"\bdue\s+date\b", re.I),
        ),
        threshold=2,
        penalty=0.40,
    ),
    _TypeRule(
        category="recipe",
        patterns=(
            re.compile(r"\bingredients\b", re.I),
            re.compile(r"\binstructions\b", re.I),
            re.compile(r"\bpreheat\b", re.I),
            re.compile(r"\b(?:tablespoons?|teaspoons?)\b", re.I),
            re.compile(r"\bserves?\s+\d+\b", re.I),
            re.compile(r"\b(?:bake|oven)\b", re.I),
        ),
        threshold=2,
        penalty=0.40,
    ),
    _TypeRule(
        category="legal",
        patterns=(
            re.compile(r"\bterms\s+and\s+conditions\b", re.I),
            re.compile(r"\bhereby\s+agree\b", re.I),
            re.compile(r"\bparty\s+of\s+the\s+first\s+part\b", re.I),
            re.compile(r"\bgoverning\s+law\b", re.I),
        ),
        threshold=2,
        penalty=0.40,
    ),
)


@dataclass
class ResumeAssessment:
    is_resume: bool
    confidence: float
    detected_type: str | None = None
    reasons: list[str] = field(default_factory=list)
    signals: dict[str, Any] = field(default_factory=dict)


def _detect_type(text: str) -> tuple[str | None, dict[str, int], dict[str, float]]:
    hits: dict[str, int] = {}
    penalties: dict[str, float] = {}
    best_category: str | None = None
    best_strength = 0

    for rule in _TYPE_RULES:
        matched = sum(1 for pattern in rule.patterns if pattern.search(text))
        if matched == 0:
            continue
        strength = matched
        if rule.strong and rule.strong.search(text):
            strength += 1
        if strength >= rule.threshold:
            hits[rule.category] = matched
            penalties[rule.category] = rule.penalty
            if strength > best_strength:
                best_strength = strength
                best_category = rule.category

    return best_category, hits, penalties


def assess_resume(
    text: str,
    sections: ResumeSections,
    contact: ContactInfo,
    word_count: int,
) -> ResumeAssessment:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    core_sections = [section for section in _CORE_SECTIONS if sections.has(section)]
    date_ranges = sum(1 for _ in RANGE_RE.finditer(text))
    title_lines = sum(1 for line in lines if has_title_keyword(line))
    bullet_lines = sum(1 for line in lines if is_bullet(line))
    long_lines = sum(1 for line in lines if len(line) > 180)

    score = 0.0
    if contact.email:
        score += 0.15
    if contact.phone:
        score += 0.07
    if contact.links:
        score += 0.05
    score += min(len(core_sections) * 0.05, 0.20)
    score += min(date_ranges * 0.05, 0.20)
    if title_lines >= 2:
        score += 0.08
    elif title_lines == 1:
        score += 0.04
    if bullet_lines >= 3:
        score += 0.05
    if 60 <= word_count <= 5000:
        score += 0.05
    elif word_count < 30:
        score -= 0.10
    if contact.name:
        score += 0.05

    detected_type, type_hits, penalties = _detect_type(text)
    for penalty in penalties.values():
        score -= penalty

    if long_lines >= 4 and len(core_sections) <= 1:
        score -= 0.08
        penalties["prose_format"] = 0.08

    score = max(0.0, min(score, 0.99))
    confidence = round(score, 3)
    is_resume = confidence >= settings.resume_threshold

    signals: dict[str, Any] = {
        "word_count": word_count,
        "resume_sections": core_sections,
        "has_email": bool(contact.email),
        "has_phone": bool(contact.phone),
        "has_profile_links": bool(contact.links),
        "date_ranges": date_ranges,
        "job_title_lines": title_lines,
        "bullet_points": bullet_lines,
        "name_detected": bool(contact.name),
        "long_paragraph_lines": long_lines,
        "penalties": penalties,
    }
    if type_hits:
        signals["document_type_hits"] = type_hits

    if is_resume:
        return ResumeAssessment(
            is_resume=True,
            confidence=confidence,
            detected_type=detected_type,
            signals=signals,
        )

    reasons: list[str] = []
    if detected_type:
        reasons.append(
            f"The content looks like {TYPE_LABELS[detected_type]} rather than a CV."
        )
    if not core_sections:
        reasons.append(
            "No standard CV sections (Experience, Education, Skills) were found."
        )
    if not contact.email and not contact.phone:
        reasons.append("No contact details (email or phone) were found.")
    if date_ranges == 0:
        reasons.append("No employment date ranges were found.")
    if word_count < 60:
        reasons.append("The document is too short to contain a meaningful CV.")
    if "prose_format" in penalties:
        reasons.append(
            "The text reads as continuous prose rather than a structured CV."
        )
    if not reasons:
        reasons.append("The document is missing the structure expected in a CV.")

    return ResumeAssessment(
        is_resume=False,
        confidence=confidence,
        detected_type=detected_type,
        reasons=reasons[:4],
        signals=signals,
    )
